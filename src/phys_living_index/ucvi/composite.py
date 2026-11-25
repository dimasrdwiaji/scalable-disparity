"""
UCVI Composite Engine & Sensitivity Suite (ADR 0006, Ticket 02):
- Empirical percentile-rank normalization rescaled to exact mean 100.0, SD 10.0 (higher = worse risk)
- Unified non-compensatory penalty-added Mazziotta-Pareto Index: MPI+_i = M_i + S_i * cv_i
- Equal normative weights across IPCC AR6 sub-domains and pillars (H, E, V -> UCVI)
- Automated sensitivity suite: winsorized min-max, Arithmetic Mean, Geometric Mean,
  Ordered Weighted Averaging (risk-averse & risk-neutral), 1,000 Dirichlet weight draws,
  H3 Res-8 vs. Res-7 composite roll-up stability, and top-quintile co-occurrence matrix.
"""

from __future__ import annotations

import argparse
import json
import logging
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import h3
import numpy as np
import pandas as pd
from scipy.stats import spearmanr

from ..data.gee import write_table_with_provenance
from .data import iter_ucvi_indicators, load_ucvi_config

logger = logging.getLogger(__name__)


def normalize_percentile_mpi(
    series: pd.Series,
    *,
    higher_is_worse: bool = True,
    mean: float = 100.0,
    std: float = 10.0,
) -> pd.Series:
    """
    Transforms a raw indicator to empirical percentile ranks over finite entries,
    oriented so higher values always indicate worse vulnerability, and linearly
    rescales to exact population mean (`100.0`) and SD (`10.0`).
    """
    vals = series.astype(float)
    valid = np.isfinite(vals)
    out = pd.Series(np.nan, index=series.index, dtype=float)
    if not valid.any():
        return out

    oriented = vals[valid] if higher_is_worse else -vals[valid]
    pct_rank = oriented.rank(method="average", pct=True)
    r_mean = float(pct_rank.mean())
    r_std = float(pct_rank.std(ddof=0))
    if r_std <= 0.0:
        out.loc[valid] = mean
    else:
        out.loc[valid] = mean + std * (pct_rank - r_mean) / r_std
    return out


def compute_mpi_plus(
    df: pd.DataFrame,
    cols: Sequence[str],
    weights: Sequence[float] | None = None,
) -> pd.Series:
    """
    Computes the penalty-added Mazziotta-Pareto Index (higher = worse risk):
        MPI+_i = M_i + S_i * (S_i / M_i)
    where M_i and S_i are the (weighted) mean and population standard deviation across `cols`.
    """
    if not cols:
        raise ValueError("compute_mpi_plus requires at least one column")
    mat = df[list(cols)].to_numpy(dtype=np.float64)
    k = mat.shape[1]
    if weights is None:
        w = np.full(k, 1.0 / k, dtype=np.float64)
    else:
        w = np.asarray(weights, dtype=np.float64)
        if w.shape != (k,) or np.any(w < 0) or float(w.sum()) <= 0.0:
            raise ValueError("weights must match len(cols), be non-negative, and sum > 0")
        w = w / float(w.sum())

    if k == 1:
        return pd.Series(mat[:, 0], index=df.index, dtype=float)

    mean_i = mat @ w
    var_i = ((mat - mean_i[:, None]) ** 2) @ w
    std_i = np.sqrt(np.clip(var_i, 0.0, None))
    with np.errstate(divide="ignore", invalid="ignore"):
        penalty = np.where(mean_i > 0.0, (std_i**2) / mean_i, np.nan)
    mpi = mean_i + penalty
    return pd.Series(mpi, index=df.index, dtype=float)


def _normalize_winsorized_mpi(
    series: pd.Series,
    *,
    higher_is_worse: bool = True,
    mean: float = 100.0,
    std: float = 10.0,
) -> pd.Series:
    """Winsorized (1st-99th percentile) min-max rescaled to mean 100, SD 10 for sensitivity check."""
    vals = series.astype(float)
    valid = np.isfinite(vals)
    out = pd.Series(np.nan, index=series.index, dtype=float)
    if not valid.any():
        return out
    oriented = vals[valid] if higher_is_worse else -vals[valid]
    lo, hi = float(oriented.quantile(0.01)), float(oriented.quantile(0.99))
    clipped = oriented.clip(lower=lo, upper=hi)
    c_std = float(clipped.std(ddof=0))
    if c_std <= 0.0:
        out.loc[valid] = mean
    else:
        out.loc[valid] = mean + std * (clipped - float(clipped.mean())) / c_std
    return out


def compute_ucvi_composite(
    df: pd.DataFrame,
    ucvi_cfg: dict[str, Any],
    *,
    norm_mode: str = "percentile_mpi",
) -> pd.DataFrame:
    """
    Computes normalized indicators, IPCC AR6 sub-domains, pillars (`ucvi_hazard`,
    `ucvi_exposure`, `ucvi_vulnerability`), unified `MPI+` (`ucvi_score`), plain
    pillar mean (`ucvi_mean`), imbalance penalty (`ucvi_penalty`), and 0-100 display
    percentile (`ucvi_pct`) strictly on `is_modelled` cells.
    """
    comp_cfg = ucvi_cfg["composite"]
    mpi_mean = float(comp_cfg.get("mpi_mean", 100.0))
    mpi_std = float(comp_cfg.get("mpi_std", 10.0))

    out = df.copy()
    mod_mask = out["is_modelled"].fillna(False).astype(bool)
    mod_idx = out.index[mod_mask]
    if len(mod_idx) == 0:
        raise ValueError("Cannot compute UCVI composite with zero is_modelled cells")

    norm_fn = normalize_percentile_mpi if norm_mode == "percentile_mpi" else _normalize_winsorized_mpi

    # Step 1: Normalize all active indicators strictly over modelled cells
    for ind in iter_ucvi_indicators(ucvi_cfg):
        col = ind["column"]
        higher_is_worse = str(ind["polarity"]) == "higher_is_worse"
        z_col = f"z_{col}"
        out[z_col] = np.nan
        out.loc[mod_idx, z_col] = norm_fn(
            out.loc[mod_idx, col],
            higher_is_worse=higher_is_worse,
            mean=mpi_mean,
            std=mpi_std,
        ).to_numpy()

    # Step 2: Aggregate indicators -> subdomains -> pillars via unified MPI+
    pillar_cols: list[str] = []
    pillar_weights: list[float] = []
    for pillar_name, pillar_cfg in ucvi_cfg["pillars"].items():
        sub_cols: list[str] = []
        sub_weights: list[float] = []
        for sub_name, sub_cfg in pillar_cfg["subdomains"].items():
            ind_z_cols = [f"z_{ind['column']}" for ind in sub_cfg["indicators"]]
            sub_col = f"ucvi_sub_{sub_name}"
            out[sub_col] = np.nan
            out.loc[mod_idx, sub_col] = compute_mpi_plus(out.loc[mod_idx], ind_z_cols).to_numpy()
            sub_cols.append(sub_col)
            sub_weights.append(float(sub_cfg.get("weight", 1.0)))

        p_col = f"ucvi_{pillar_name}"
        out[p_col] = np.nan
        out.loc[mod_idx, p_col] = compute_mpi_plus(out.loc[mod_idx], sub_cols, weights=sub_weights).to_numpy()
        pillar_cols.append(p_col)
        pillar_weights.append(float(pillar_cfg.get("weight", 1.0)))

    # Step 3: Combine (H, E, V) -> UCVI via unified MPI+
    w_arr = np.asarray(pillar_weights, dtype=np.float64)
    w_arr = w_arr / float(w_arr.sum())
    p_mat = out.loc[mod_idx, pillar_cols].to_numpy(dtype=np.float64)
    p_mean = p_mat @ w_arr
    ucvi_vals = compute_mpi_plus(out.loc[mod_idx], pillar_cols, weights=pillar_weights).to_numpy()

    out["ucvi_mean"] = np.nan
    out["ucvi_score"] = np.nan
    out["ucvi_penalty"] = np.nan
    out["ucvi_pct"] = np.nan

    out.loc[mod_idx, "ucvi_mean"] = p_mean
    out.loc[mod_idx, "ucvi_score"] = ucvi_vals
    out.loc[mod_idx, "ucvi_penalty"] = ucvi_vals - p_mean
    out.loc[mod_idx, "ucvi_pct"] = (
        pd.Series(ucvi_vals, index=mod_idx).rank(method="average", pct=True).to_numpy() * 100.0
    )
    return out


def _rank_comparison(ref: pd.Series, alt: pd.Series, top_q: float = 0.90) -> dict[str, float]:
    """Computes Spearman rho and top-quantile Jaccard overlap between two score series."""
    valid = np.isfinite(ref) & np.isfinite(alt)
    a, b = ref[valid], alt[valid]
    rho, _ = spearmanr(a, b)
    top_a = set(a[a >= a.quantile(top_q)].index)
    top_b = set(b[b >= b.quantile(top_q)].index)
    union_n = len(top_a | top_b)
    jaccard = float(len(top_a & top_b) / union_n) if union_n else float("nan")
    return {
        "spearman_rho": round(float(rho), 4),
        "top10_jaccard": round(jaccard, 4),
    }


def _compute_cooccurrence_summary(mod: pd.DataFrame) -> dict[str, Any]:
    """Top-quintile co-occurrence across the 3 Hazard sub-domains, Exposure, and Vulnerability."""
    domains = {
        "thermal": "ucvi_sub_thermal",
        "flood_runoff": "ucvi_sub_flood_runoff",
        "air_quality": "ucvi_sub_air_quality",
        "exposure": "ucvi_exposure",
        "vulnerability": "ucvi_vulnerability",
    }
    present = {k: v for k, v in domains.items() if v in mod.columns}
    flags = {k: (mod[col] >= mod[col].quantile(0.80)) for k, col in present.items()}

    n = len(mod)
    pairwise: dict[str, dict[str, Any]] = {}
    keys = list(present.keys())
    for i, k1 in enumerate(keys):
        for k2 in keys[i + 1 :]:
            both = int((flags[k1] & flags[k2]).sum())
            expected = 0.20 * 0.20 * n
            pairwise[f"{k1}__x__{k2}"] = {
                "overlap_cells": both,
                "overlap_pct": round(100.0 * both / n, 2),
                "lift_vs_independence": round(both / expected, 3) if expected > 0 else None,
            }

    haz_keys = [k for k in ("thermal", "flood_runoff", "air_quality") if k in flags]
    n_haz = sum(flags[k].astype(int) for k in haz_keys)
    counts = {
        "n_modelled": int(n),
        "zero_top20_hazards": int((n_haz == 0).sum()),
        "single_top20_hazard": int((n_haz == 1).sum()),
        "double_top20_hazards": int((n_haz == 2).sum()),
        "triple_top20_hazards": int((n_haz == 3).sum()),
    }
    if "vulnerability" in flags:
        counts["ge2_hazards_and_top20_vulnerability"] = int(((n_haz >= 2) & flags["vulnerability"]).sum())
        counts["triple_hazard_and_top20_vulnerability"] = int(((n_haz == 3) & flags["vulnerability"]).sum())
    return {"hazard_overlap_counts": counts, "pairwise_top20": pairwise}


def run_composite_sensitivity(
    df_scored: pd.DataFrame,
    ucvi_cfg: dict[str, Any],
    *,
    seed: int = 42,
    dirichlet_draws: int | None = None,
) -> dict[str, Any]:
    """
    Audits `ucvi_score` (unified MPI+) rank stability against:
    1. Winsorized (1st-99th) min-max + MPI+
    2. Arithmetic Mean across (H, E, V)
    3. Geometric Mean (H * E * V)^(1/3) on positive 1-100 percentile ranks
    4. Ordered Weighted Averaging (OWA): risk-averse [0.6, 0.3, 0.1] & risk-neutral [1/3, 1/3, 1/3]
    5. Monte Carlo Dirichlet weight perturbations (+/-20% around equal weights)
    6. Cross-scale H3 Res-7 parent composite roll-up
    """
    mod = df_scored[df_scored["is_modelled"]].copy()
    ref = mod["ucvi_score"]
    p_cols = ["ucvi_hazard", "ucvi_exposure", "ucvi_vulnerability"]
    p_mat = mod[p_cols].to_numpy(dtype=np.float64)

    # 1. Winsorized min-max normalization + MPI+
    wins_scored = compute_ucvi_composite(df_scored, ucvi_cfg, norm_mode="winsorized_minmax")
    wins_alt = wins_scored.loc[mod.index, "ucvi_score"]

    # 2. Arithmetic Mean (plain equal mean across H, E, V)
    arith_alt = pd.Series(p_mat.mean(axis=1), index=mod.index)

    # 3. Geometric Mean on positive [1, 100] pillar percentile ranks
    pct_pillars = pd.DataFrame(
        {c: mod[c].rank(method="average", pct=True) * 99.0 + 1.0 for c in p_cols},
        index=mod.index,
    )
    geom_alt = pd.Series(np.prod(pct_pillars.to_numpy(), axis=1) ** (1.0 / 3.0), index=mod.index)

    # 4. OWA: sort pillar scores descending per cell, then dot with order weights
    p_desc = np.sort(p_mat, axis=1)[:, ::-1]
    owa_averse = pd.Series(p_desc @ np.array([0.6, 0.3, 0.1]), index=mod.index)
    owa_neutral = pd.Series(p_desc @ np.array([1.0 / 3.0, 1.0 / 3.0, 1.0 / 3.0]), index=mod.index)

    alt_methods = {
        "winsorized_minmax_mpi": _rank_comparison(ref, wins_alt),
        "arithmetic_mean": _rank_comparison(ref, arith_alt),
        "geometric_mean": _rank_comparison(ref, geom_alt),
        "owa_risk_averse": _rank_comparison(ref, owa_averse),
        "owa_risk_neutral": _rank_comparison(ref, owa_neutral),
    }

    # 5. Monte Carlo Dirichlet weight draws (+/-20% around equal 1/3 weights)
    n_draws = int(
        dirichlet_draws if dirichlet_draws is not None else ucvi_cfg["composite"].get("dirichlet_draws", 1000)
    )
    rng = np.random.default_rng(seed)
    # Alpha = 25 per pillar yields weight SD ~ 0.054 (~16% relative spread around 1/3)
    w_draws = rng.dirichlet(np.array([25.0, 25.0, 25.0]), size=n_draws)
    rhos = np.empty(n_draws, dtype=np.float64)
    jaccards = np.empty(n_draws, dtype=np.float64)
    ref_top10 = set(ref[ref >= ref.quantile(0.90)].index)
    for i, w in enumerate(w_draws):
        alt_i = compute_mpi_plus(mod, p_cols, weights=w)
        r_i, _ = spearmanr(ref, alt_i)
        rhos[i] = float(r_i)
        top_i = set(alt_i[alt_i >= alt_i.quantile(0.90)].index)
        jaccards[i] = len(ref_top10 & top_i) / max(len(ref_top10 | top_i), 1)

    dirichlet_summary = {
        "draws": n_draws,
        "spearman_rho_median": round(float(np.median(rhos)), 4),
        "spearman_rho_p05": round(float(np.quantile(rhos, 0.05)), 4),
        "spearman_rho_p95": round(float(np.quantile(rhos, 0.95)), 4),
        "top10_jaccard_median": round(float(np.median(jaccards)), 4),
        "top10_jaccard_p05": round(float(np.quantile(jaccards, 0.05)), 4),
        "top10_jaccard_p95": round(float(np.quantile(jaccards, 0.95)), 4),
    }

    # 6. Cross-scale H3 Res-7 parent composite roll-up
    parent_res = int(ucvi_cfg["spatial"].get("parent_res", 7))
    raw_cols = [ind["column"] for ind in iter_ucvi_indicators(ucvi_cfg)]
    parents = pd.Series([h3.cell_to_parent(str(c), parent_res) for c in mod.index], index=mod.index)
    df_r7 = mod[raw_cols].groupby(parents).mean()
    df_r7["is_modelled"] = True
    df_r7.index.name = "h3_index"
    scored_r7 = compute_ucvi_composite(df_r7, ucvi_cfg)
    mapped_r7_score = parents.map(scored_r7["ucvi_score"])

    r8_r7_rho, _ = spearmanr(ref, mapped_r7_score)
    top20_r8 = set(ref[ref >= ref.quantile(0.80)].index)
    top20_r7 = set(mapped_r7_score[mapped_r7_score >= mapped_r7_score.quantile(0.80)].index)
    top20_j = len(top20_r8 & top20_r7) / max(len(top20_r8 | top20_r7), 1)

    return {
        "modelled_cells": int(len(mod)),
        "ucvi_summary": {
            "mean": round(float(ref.mean()), 3),
            "std": round(float(ref.std(ddof=0)), 3),
            "median": round(float(ref.median()), 3),
            "p10": round(float(ref.quantile(0.10)), 3),
            "p90": round(float(ref.quantile(0.90)), 3),
            "min": round(float(ref.min()), 3),
            "max": round(float(ref.max()), 3),
            "median_mpi_penalty": round(float(mod["ucvi_penalty"].median()), 3),
            "p90_mpi_penalty": round(float(mod["ucvi_penalty"].quantile(0.90)), 3),
        },
        "alternative_methods": alt_methods,
        "dirichlet_mc": dirichlet_summary,
        "res8_vs_res7": {
            "res7_parent_cells": int(len(scored_r7)),
            "spearman_rho": round(float(r8_r7_rho), 4),
            "top20_hotspot_jaccard": round(float(top20_j), 4),
        },
        "cooccurrence": _compute_cooccurrence_summary(mod),
    }


def run_ticket02_cli(argv: Sequence[str] | None = None) -> dict[str, Any]:
    """CLI entry point for Ticket 02: computes unified MPI+ UCVI and sensitivity suite."""
    parser = argparse.ArgumentParser(description="UCVI Ticket 02: Unified MPI+ composite & sensitivity")
    parser.add_argument("--ucvi-config", default="configs/ucvi.yaml")
    parser.add_argument("--input-parquet", default="data/processed/ucvi_features_h3_res8.parquet")
    parser.add_argument("--output-parquet", default="data/processed/ucvi_scored_h3_res8.parquet")
    parser.add_argument("--sensitivity-json", default="reports/ucvi_sensitivity.json")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    ucvi_cfg = load_ucvi_config(args.ucvi_config)
    df = pd.read_parquet(args.input_parquet)
    scored = compute_ucvi_composite(df, ucvi_cfg)
    sens = run_composite_sensitivity(scored, ucvi_cfg)

    write_table_with_provenance(scored, args.output_parquet, {"ticket": "02", "ucvi_summary": sens["ucvi_summary"]})
    out_json = Path(args.sensitivity_json)
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(sens, indent=2), encoding="utf-8")
    logger.info("Wrote %s and %s", args.output_parquet, out_json)
    return sens


if __name__ == "__main__":
    run_ticket02_cli()
