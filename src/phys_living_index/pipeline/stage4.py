"""
Stage 4 pipeline: Domain composites (M_i vs. MPI_i^+), unweighted H3 hexagonal inequality,
SpatialGATAutoencoder (D -> d=2), post-hoc domain friction, HDBSCAN typologies, and
LISA / Euclidean spatial baselines on the identical is_modelled subgraph.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import geopandas as gpd
import numpy as np
import pandas as pd
import torch

from ..analysis.disparity_metrics import (
    compute_gini_coefficient,
    compute_lorenz_curve,
    compute_pairwise_euclidean_edges,
    compute_palma_ratio,
    compute_univariate_local_moran,
)
from ..analysis.typologies import discover_neighborhood_typologies
from ..features.build_features import benchmark_path, load_benchmarks
from ..models.ablation import run_bottleneck_ablation
from ..models.gnn_autoencoder import SpatialGATAutoencoder, build_h3_geometric_graph
from ..models.train import train_gat_autoencoder
from .stage3 import h3_polygons, load_region_config

logger = logging.getLogger(__name__)


def _resolve_domain_columns(
    feature_cols: dict[str, Sequence[str]] | None,
    config: dict[str, Any] | None,
    config_path: Path | None,
    active_channels: Sequence[str] | None,
) -> dict[str, list[str]]:
    """Resolves explicit `built_form` and `micro_env` channel lists without legacy 7D/10D defaults."""
    if feature_cols is not None:
        bf = [str(c) for c in feature_cols.get("built_form", ())]
        me = [str(c) for c in feature_cols.get("micro_env", ())]
    else:
        if config is None or config_path is None:
            raise ValueError("Provide either explicit `feature_cols` or `config_path` to resolve ADR 0005 domains.")
        benchmarks = load_benchmarks(benchmark_path(config["benchmarks_version"], config_path.parent))
        selected = active_channels if active_channels is not None else config.get("features", {}).get("active_channels")
        benchmarks = benchmarks.with_active_channels(selected)
        bf = [c.name for c in benchmarks.channels if c.friction_group == "built_form"]
        me = [c.name for c in benchmarks.channels if c.friction_group == "micro_env"]

    if not bf or not me:
        raise ValueError(f"Both 'built_form' and 'micro_env' domain columns must be non-empty; got {feature_cols!r}")
    all_cols = [*bf, *me]
    if len(set(all_cols)) != len(all_cols):
        raise ValueError(f"Duplicate features across domain groups: {all_cols}")
    if len(all_cols) < 3:
        raise ValueError(f"Expected D >= 3 channels for d=2 bottleneck; got D={len(all_cols)}")
    return {"built_form": bf, "micro_env": me}


def _load_stage3_table(
    stage3_data: gpd.GeoDataFrame | pd.DataFrame | str | Path | None,
    root: Path | None,
    ordered_cols: Sequence[str],
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Loads Stage 3 outputs and extracts scaled feature columns (`*_scaled` or direct)."""
    if stage3_data is None:
        if root is None:
            raise ValueError("Provide `stage3_data` or `root` pointing to processed Stage 3 outputs.")
        hex_path = root / "data" / "processed" / "h3_hexagons.parquet"
        mat_path = root / "data" / "processed" / f"feature_matrix_{len(ordered_cols)}d.parquet"
        source_path = hex_path if hex_path.exists() else mat_path
        df = gpd.read_parquet(source_path) if source_path == hex_path else pd.read_parquet(source_path)
    elif isinstance(stage3_data, (str, Path)):
        p = Path(stage3_data)
        try:
            df = gpd.read_parquet(p)
        except Exception:
            df = pd.read_parquet(p)
    else:
        df = stage3_data.copy()

    if "h3_index" in df.columns and df.index.name != "h3_index":
        df = df.set_index("h3_index", drop=False)
    elif df.index.name != "h3_index":
        df.index.name = "h3_index"

    scaled_data: dict[str, np.ndarray] = {}
    for col in ordered_cols:
        scaled_col = f"{col}_scaled"
        src_col = scaled_col if scaled_col in df.columns else col
        if src_col not in df.columns:
            raise KeyError(f"Stage 3 table lacks required feature column {col!r} (or {scaled_col!r}).")
        scaled_data[col] = df[src_col].to_numpy(dtype=np.float64)

    scaled_df = pd.DataFrame(scaled_data, index=df.index)
    return df, scaled_df


def compute_stage4_composites(
    scaled_df: pd.DataFrame,
    built_form_cols: Sequence[str],
    micro_env_cols: Sequence[str],
    positive_offset: float = 1.0,
    orient_to_deprivation: bool = True,
) -> pd.DataFrame:
    """
    Computes domain sub-indices (`built_form_index`, `micro_env_index`), equal-weight domain mean (M_i),
    and positive-offset Mazziotta-Pareto penalized composite (MPI_i^+ = M_i + S_i^2 / M_i).
    """
    if positive_offset <= 0.0:
        raise ValueError(f"positive_offset must be strictly positive; got {positive_offset}")

    dep_df = 1.0 - scaled_df if orient_to_deprivation else scaled_df.copy()
    bf_idx = dep_df[list(built_form_cols)].mean(axis=1).to_numpy(dtype=np.float64)
    me_idx = dep_df[list(micro_env_cols)].mean(axis=1).to_numpy(dtype=np.float64)

    b_pos = positive_offset + bf_idx
    e_pos = positive_offset + me_idx
    domain_mat = np.column_stack([b_pos, e_pos])

    m_i = np.mean(domain_mat, axis=1)
    s_i = np.std(domain_mat, axis=1, ddof=0)
    mpi_penalty = (s_i**2) / m_i
    mpi_plus = m_i + mpi_penalty

    return pd.DataFrame(
        {
            "built_form_index": bf_idx,
            "micro_env_index": me_idx,
            "m_i": m_i,
            "mpi_plus": mpi_plus,
            "mpi_penalty": mpi_penalty,
        },
        index=scaled_df.index,
    )


def compute_stage4_inequality(
    scaled_mod: pd.DataFrame,
    composites_mod: pd.DataFrame,
    building_counts: np.ndarray | None = None,
    positive_offset: float = 1.0,
    orient_to_deprivation: bool = True,
    max_lorenz_points: int = 200,
) -> dict[str, Any]:
    """
    Computes unweighted equal-area H3 Gini, Lorenz curve coordinates, and Spatial Palma Ratio
    for individual vetted indicators, M_i, and MPI_i^+ (plus building-count-weighted sensitivity).
    Zero population-grid datasets are used.
    """
    dep_mod = 1.0 - scaled_mod if orient_to_deprivation else scaled_mod
    targets: dict[str, np.ndarray] = {
        col: np.clip(dep_mod[col].to_numpy(dtype=np.float64), 0.0, None)
        for col in scaled_mod.columns
    }
    targets["m_i"] = np.clip(composites_mod["m_i"].to_numpy(dtype=np.float64) - positive_offset, 0.0, None)
    targets["mpi_plus"] = np.clip(composites_mod["mpi_plus"].to_numpy(dtype=np.float64) - positive_offset, 0.0, None)

    def _summarize_regime(weights: np.ndarray | None) -> dict[str, dict[str, Any]]:
        out: dict[str, dict[str, Any]] = {}
        for name, vals in targets.items():
            curve = compute_lorenz_curve(vals, weights=weights)
            if len(curve) > max_lorenz_points:
                idx = np.unique(np.linspace(0, len(curve) - 1, max_lorenz_points, dtype=int))
                curve = curve.iloc[idx]
            out[name] = {
                "gini": compute_gini_coefficient(vals, weights=weights),
                "palma_ratio": compute_palma_ratio(vals, weights=weights),
                "lorenz": {
                    "cum_unit_share": curve["cum_unit_share"].round(6).tolist(),
                    "cum_value_share": curve["cum_value_share"].round(6).tolist(),
                },
            }
        return out

    result: dict[str, Any] = {"unweighted": _summarize_regime(None)}
    if building_counts is not None:
        bc = np.asarray(building_counts, dtype=np.float64)
        valid_bc = np.where(np.isfinite(bc) & (bc > 0), bc, np.nan)
        if np.nansum(valid_bc) > 0.0:
            result["building_count_weighted"] = _summarize_regime(valid_bc)
    return result


def _compute_channel_weights(x_np: np.ndarray, strategy: str) -> torch.Tensor | None:
    if strategy == "uniform":
        return None
    if strategy == "inverse_variance":
        vars_k = np.var(x_np, axis=0)
        inv = np.where(vars_k > 1e-8, 1.0 / np.maximum(vars_k, 1e-8), 1.0)
        inv = inv / np.mean(inv)
        return torch.tensor(inv, dtype=torch.float32)
    raise ValueError(f"Unknown channel_weighting strategy: {strategy!r}")


def run_stage4(
    stage3_data: gpd.GeoDataFrame | pd.DataFrame | str | Path | None = None,
    feature_cols: dict[str, Sequence[str]] | None = None,
    *,
    config_path: str | Path | None = None,
    root: str | Path | None = None,
    output_dir: str | Path | None = None,
    active_channels: Sequence[str] | None = None,
    positive_offset: float = 1.0,
    orient_to_deprivation: bool = True,
    building_count_col: str = "residential_building_count",
    epochs: int | None = None,
    hidden_dim: int | None = None,
    latent_dim: int = 2,
    heads: int | None = None,
    dropout: float | None = None,
    lr: float | None = None,
    weight_decay: float | None = None,
    loss_weights: dict[str, float] | None = None,
    channel_weighting: str | None = None,
    run_ablation: bool = True,
    lisa_permutations: int = 199,
    min_cluster_size: int | None = None,
    min_samples: int | None = None,
    seed: int = 42,
) -> dict[str, Any]:
    """
    Executes Stage 4: composites, unweighted hexagonal inequality, SpatialGATAutoencoder (D -> d=2),
    post-hoc domain friction decomposition, HDBSCAN typologies, and LISA/Euclidean baselines.
    """
    root_path = Path(root) if root is not None else None
    cfg_path = Path(config_path) if config_path is not None else (
        root_path / "configs" / "default.yaml" if root_path is not None and (root_path / "configs" / "default.yaml").exists() else None
    )
    config = load_region_config(cfg_path) if cfg_path is not None else {}

    domains = _resolve_domain_columns(feature_cols, config, cfg_path, active_channels)
    bf_cols = domains["built_form"]
    me_cols = domains["micro_env"]
    ordered_cols = [*bf_cols, *me_cols]
    n_dim = len(ordered_cols)

    if latent_dim >= n_dim or latent_dim != 2:
        raise ValueError(
            f"Stage 4 requires strict bottleneck latent_dim=2 with latent_dim < D; got latent_dim={latent_dim}, D={n_dim}."
        )

    df, scaled_df = _load_stage3_table(stage3_data, root_path, ordered_cols)

    # Validate is_modelled finite coverage cleanly without legacy 7D/10D assumptions
    if "is_modelled" in df.columns:
        is_modelled = df["is_modelled"].astype(bool).to_numpy()
    else:
        is_modelled = scaled_df.notna().all(axis=1).to_numpy()

    if not np.any(is_modelled):
        raise ValueError("No `is_modelled` cells found in Stage 3 inputs.")

    mod_values = scaled_df.loc[is_modelled, ordered_cols].to_numpy(dtype=np.float64)
    if not np.all(np.isfinite(mod_values)):
        bad_cols = [c for c in ordered_cols if not np.all(np.isfinite(scaled_df.loc[is_modelled, c]))]
        raise ValueError(f"Non-finite feature values found on `is_modelled` cells in columns: {bad_cols}")

    # 1. Domain composites (M_i vs. MPI_i^+)
    comp_mod = compute_stage4_composites(
        scaled_df.loc[is_modelled, ordered_cols],
        built_form_cols=bf_cols,
        micro_env_cols=me_cols,
        positive_offset=positive_offset,
        orient_to_deprivation=orient_to_deprivation,
    )

    # 2. Equal-area H3 inequality suite (unweighted + building_count sensitivity)
    bc_mod = df.loc[is_modelled, building_count_col].to_numpy(dtype=np.float64) if building_count_col in df.columns else None
    inequality = compute_stage4_inequality(
        scaled_df.loc[is_modelled, ordered_cols],
        comp_mod,
        building_counts=bc_mod,
        positive_offset=positive_offset,
        orient_to_deprivation=orient_to_deprivation,
    )

    # 3. Identical is_modelled k=1 H3 subgraph
    mod_hexes = df.index[is_modelled].astype(str).tolist()
    edge_index, _ = build_h3_geometric_graph(mod_hexes)
    edge_index_np = edge_index.cpu().numpy()

    # 4. SpatialGATAutoencoder (in_channels=D -> d=2)
    m_cfg = config.get("model", {})
    t_cfg = config.get("typologies", {})
    eff_epochs = int(epochs if epochs is not None else m_cfg.get("epochs", 150))
    eff_hidden = int(hidden_dim if hidden_dim is not None else m_cfg.get("hidden_dim", 16))
    eff_heads = int(heads if heads is not None else m_cfg.get("heads", 2))
    eff_dropout = float(dropout if dropout is not None else m_cfg.get("dropout", 0.0))
    eff_lr = float(lr if lr is not None else m_cfg.get("learning_rate", 0.005))
    eff_wd = float(weight_decay if weight_decay is not None else m_cfg.get("weight_decay", 1e-4))
    eff_loss_weights = dict(loss_weights if loss_weights is not None else m_cfg.get("loss_weights", {"reconstruction": 1.0, "smoothness": 0.2}))
    eff_cw_mode = str(channel_weighting if channel_weighting is not None else m_cfg.get("channel_weighting", "uniform"))

    x_mod_t = torch.tensor(mod_values, dtype=torch.float32)
    cw_t = _compute_channel_weights(mod_values, eff_cw_mode)
    mod_mask_t = torch.ones(len(mod_hexes), dtype=torch.bool)

    torch.manual_seed(seed)
    model = SpatialGATAutoencoder(
        in_channels=n_dim,
        hidden_dim=eff_hidden,
        latent_dim=latent_dim,
        heads=eff_heads,
        dropout=eff_dropout,
    )
    history, z_t, x_hat_t = train_gat_autoencoder(
        model=model,
        x=x_mod_t,
        edge_index=edge_index,
        epochs=eff_epochs,
        lr=eff_lr,
        weight_decay=eff_wd,
        loss_weights=eff_loss_weights,
        mask=mod_mask_t,
        channel_weights=cw_t,
    )

    model.eval()
    with torch.no_grad():
        z_t, x_hat_t, (att_edge_index, alpha1) = model(x_mod_t, edge_index)

    bf_indices = list(range(len(bf_cols)))
    me_indices = list(range(len(bf_cols), n_dim))
    decomp = model.compute_attributed_friction(
        x_mod_t,
        x_hat_t,
        built_form_indices=bf_indices,
        micro_env_indices=me_indices,
        channel_weights=cw_t,
    )

    non_self_edges, edge_fric_t = model.compute_edge_boundary_friction(
        att_edge_index, alpha1, exclude_self_loops=True
    )

    # Conditional bottleneck ablation: d=3 strictly when D >= 5 (never d=D)
    ablation_dims = [2, 3] if n_dim >= 5 else [2]
    ablation_results: list[dict[str, Any]] = []
    if run_ablation:
        ablation_results = run_bottleneck_ablation(
            x=x_mod_t,
            edge_index=edge_index,
            latent_dims=ablation_dims,
            epochs=min(eff_epochs, 60),
            lr=eff_lr,
            mask=mod_mask_t,
            channel_weights=cw_t,
            seed=seed,
        )

    # 5. HDBSCAN Typologies on 2D latent space
    z_np = z_t.detach().cpu().numpy()
    if not np.all(np.isfinite(z_np)):
        raise ValueError("Non-finite GAT-AE latent embeddings produced on `is_modelled` cells.")
    eff_min_cluster = int(min_cluster_size if min_cluster_size is not None else t_cfg.get("min_cluster_size", 25))
    eff_min_samples = int(min_samples if min_samples is not None else t_cfg.get("min_samples", 10))
    typ_labels, typ_stats = discover_neighborhood_typologies(
        z_np, min_cluster_size=eff_min_cluster, min_samples=eff_min_samples
    )

    # 6. Classical spatial baselines on the identical is_modelled subgraph
    lisa = compute_univariate_local_moran(
        comp_mod["m_i"].to_numpy(dtype=np.float64),
        edge_index_np,
        permutations=lisa_permutations,
        seed=seed,
    )
    euc = compute_pairwise_euclidean_edges(mod_values, edge_index_np)

    # Align GAT-AE edge attention friction cleanly onto canonical edge_index pairs
    att_src = non_self_edges[0].cpu().numpy()
    att_dst = non_self_edges[1].cpu().numpy()
    att_fric_np = edge_fric_t.detach().cpu().numpy()
    att_lookup = {(int(u), int(v)): float(f) for u, v, f in zip(att_src, att_dst, att_fric_np)}

    src_np = edge_index_np[0]
    dst_np = edge_index_np[1]
    aligned_fric = np.array([att_lookup[(int(u), int(v))] for u, v in zip(src_np, dst_np)], dtype=np.float64)

    q_u = lisa["q"][src_np]
    q_v = lisa["q"][dst_np]
    sig_u = lisa["is_significant"][src_np]
    sig_v = lisa["is_significant"][dst_np]
    out_u = lisa["is_outlier"][src_np]
    out_v = lisa["is_outlier"][dst_np]
    lisa_boundary_flag = out_u | out_v | (sig_u & sig_v & (q_u != q_v))
    lisa_boundary_score = np.where(
        lisa_boundary_flag,
        0.5 * (np.abs(lisa["Is"][src_np]) + np.abs(lisa["Is"][dst_np])),
        0.0,
    )

    edges_df = pd.DataFrame({
        "u_hex": [mod_hexes[int(u)] for u in src_np],
        "v_hex": [mod_hexes[int(v)] for v in dst_np],
        "edge_friction": aligned_fric,
        "attention_alpha": 1.0 - aligned_fric,
        "euclidean_diff": euc["edge_euclidean_diff"],
        "lisa_is_boundary": lisa_boundary_flag,
        "lisa_boundary_score": lisa_boundary_score,
        "lisa_Is_u": lisa["Is"][src_np],
        "lisa_Is_v": lisa["Is"][dst_np],
        "lisa_q_u": q_u,
        "lisa_q_v": q_v,
    })

    # Populate Stage 4 columns back onto full table (NaN / -1 on non-modelled cells)
    stage4_cols: dict[str, np.ndarray] = {}
    n_total = len(df)
    for col_name, vals in (
        ("built_form_index", comp_mod["built_form_index"].to_numpy()),
        ("micro_env_index", comp_mod["micro_env_index"].to_numpy()),
        ("m_i", comp_mod["m_i"].to_numpy()),
        ("mpi_plus", comp_mod["mpi_plus"].to_numpy()),
        ("mpi_penalty", comp_mod["mpi_penalty"].to_numpy()),
        ("latent_z0", z_np[:, 0]),
        ("latent_z1", z_np[:, 1]),
        ("friction_total", decomp["friction_total"].detach().cpu().numpy()),
        ("friction_built_form", decomp["friction_built_form"].detach().cpu().numpy()),
        ("friction_micro_env", decomp["friction_micro_env"].detach().cpu().numpy()),
        ("lisa_Is", lisa["Is"]),
        ("lisa_p_sim", lisa["p_sim"]),
        ("euclidean_diff_mean", euc["node_euclidean_mean"]),
        ("euclidean_diff_max", euc["node_euclidean_max"]),
    ):
        arr = np.full(n_total, np.nan, dtype=np.float64)
        arr[is_modelled] = vals
        stage4_cols[col_name] = arr

    for col_name, vals in (
        ("typology_cluster", typ_labels),
        ("lisa_q", lisa["q"]),
    ):
        arr_i = np.full(n_total, -1, dtype=np.int64)
        arr_i[is_modelled] = vals
        stage4_cols[col_name] = arr_i

    lisa_out_full = np.zeros(n_total, dtype=bool)
    lisa_out_full[is_modelled] = lisa["is_outlier"]
    stage4_cols["lisa_is_outlier"] = lisa_out_full

    out_df = df.copy()
    out_df["is_modelled"] = is_modelled
    for k, v in stage4_cols.items():
        out_df[k] = v
    if "geometry" not in out_df.columns:
        try:
            out_df = gpd.GeoDataFrame(out_df, geometry=h3_polygons(out_df.index.astype(str)), crs="EPSG:4326")
        except Exception:
            pass

    summary: dict[str, Any] = {
        "dimensions": n_dim,
        "domains": domains,
        "modelled_cells": int(np.sum(is_modelled)),
        "subgraph_edges": int(len(edges_df)),
        "positive_offset": float(positive_offset),
        "orient_to_deprivation": bool(orient_to_deprivation),
        "channel_weighting": eff_cw_mode,
        "final_loss": history[-1] if history else {},
        "ablation": ablation_results,
        "typologies": typ_stats,
        "inequality_headline": {
            regime: {
                k: {"gini": round(v["gini"], 6), "palma_ratio": round(v["palma_ratio"], 6)}
                for k, v in metrics.items()
            }
            for regime, metrics in inequality.items()
        },
        "lisa_outliers": int(np.sum(lisa["is_outlier"])),
        "mean_edge_friction": float(np.mean(aligned_fric)) if len(aligned_fric) else 0.0,
        "mean_euclidean_diff": float(np.mean(euc["edge_euclidean_diff"])) if len(euc["edge_euclidean_diff"]) else 0.0,
    }

    paths: dict[str, Path] = {}
    out_dir = Path(output_dir) if output_dir is not None else (root_path / "data" / "processed" if root_path is not None else None)
    if out_dir is not None:
        out_dir.mkdir(parents=True, exist_ok=True)
        hex_out = out_dir / "stage4_hexagons.parquet"
        edges_out = out_dir / "stage4_edges.parquet"
        ineq_out = out_dir / "stage4_inequality.json"
        sum_out = out_dir / "stage4_summary.json"

        out_df.to_parquet(hex_out)
        edges_df.to_parquet(edges_out)
        with open(ineq_out, "w", encoding="utf-8") as f:
            json.dump(inequality, f, indent=2)
        with open(sum_out, "w", encoding="utf-8") as f:
            json.dump(summary, f, indent=2, default=str)

        paths = {
            "hexagons": hex_out,
            "edges": edges_out,
            "inequality": ineq_out,
            "summary": sum_out,
        }

    logger.info(
        "Stage 4 complete: D=%d -> d=%d, %d modelled cells, %d subgraph edges, %d typology clusters.",
        n_dim,
        latent_dim,
        int(np.sum(is_modelled)),
        len(edges_df),
        typ_stats.get("num_clusters", 0),
    )
    return {
        "paths": paths,
        "cells": out_df,
        "edges": edges_df,
        "inequality": inequality,
        "ablation": ablation_results,
        "summary": summary,
    }
