"""
Urban Climate Justice & Hexagonal Spatial Inequality Audit (ADR 0006, Ticket 03):
- Reuses exact (0,0)-anchored Gini, Spatial Palma Ratio, and univariate LISA from
  `analysis/disparity_metrics.py` across urban-masked H3 Res-8 cells
- Evaluates held-out DKI Pergub 90 (strictly inside Mainland DKI Jakarta) and Karawang
  KOTAKU (strictly inside Karawang Regency, excluding whole-city Depok)
- Computes Mann-Whitney U, exact Cliff's delta, top-decile concentration ratio,
  LISA High-High overlap odds ratio, and Pergub 90 severity-tier Spearman rho
- Enforces strict anti-leakage verification confirming settlement labels never enter inputs
"""

from __future__ import annotations

import argparse
import json
import logging
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

import h3
import numpy as np
import pandas as pd
from scipy.stats import fisher_exact, mannwhitneyu, spearmanr
from shapely.geometry import Point, Polygon

from ..analysis.disparity_metrics import (
    compute_gini_coefficient,
    compute_palma_ratio,
    compute_univariate_local_moran,
)
from .data import iter_ucvi_indicators, load_ucvi_config

if TYPE_CHECKING:
    import geopandas as gpd

logger = logging.getLogger(__name__)

LEAKAGE_TOKENS = ("pergub", "kotaku", "slum", "kumuh", "kat_num", "kat_text")

MAINLAND_DKI_NAMES = frozenset(
    {"Jakarta Pusat", "Jakarta Utara", "Jakarta Barat", "Jakarta Selatan", "Jakarta Timur"}
)

MUNICIPALITY_GROUP_MAP: dict[str, str] = {
    "Jakarta Pusat": "dki_jakarta",
    "Jakarta Utara": "dki_jakarta",
    "Jakarta Barat": "dki_jakarta",
    "Jakarta Selatan": "dki_jakarta",
    "Jakarta Timur": "dki_jakarta",
    "Tangerang": "tangerang",
    "South Tangerang City": "tangerang",
    "Kabupaten Tangerang": "tangerang",
    "Kota Bekasi": "bekasi",
    "Kabupaten Bekasi": "bekasi",
    "Kota Depok": "depok",
    "Kota Bogor": "bogor",
    "Kabupaten Bogor": "bogor",
    "Kabupaten Karawang": "karawang",
}


def build_h3_k1_edge_index(cells: Sequence[str]) -> np.ndarray:
    """Builds a directed k=1 H3 adjacency edge_index of shape (2, E) over `cells`."""
    idx_map = {str(c): i for i, c in enumerate(cells)}
    src: list[int] = []
    dst: list[int] = []
    for i, cell in enumerate(cells):
        for nbr in h3.grid_disk(str(cell), 1):
            if nbr != cell and nbr in idx_map:
                src.append(i)
                dst.append(idx_map[nbr])
    if not src:
        return np.empty((2, 0), dtype=np.int64)
    return np.asarray([src, dst], dtype=np.int64)


def compute_cliffs_delta(group_a: np.ndarray, group_b: np.ndarray) -> float:
    """
    Exact non-parametric Cliff's delta in [-1, 1]: P(A > B) - P(A < B).
    Positive values mean group_a (e.g. informal settlements) tends to exceed group_b.
    """
    a = np.asarray(group_a, dtype=np.float64)
    b = np.asarray(group_b, dtype=np.float64)
    a = a[np.isfinite(a)]
    b = b[np.isfinite(b)]
    if a.size == 0 or b.size == 0:
        return float("nan")
    u_stat, _ = mannwhitneyu(a, b, alternative="two-sided")
    return float((2.0 * float(u_stat)) / (a.size * b.size) - 1.0)


def assign_municipalities(
    cells: Sequence[str],
    admin_gdf: gpd.GeoDataFrame,
    *,
    name_col: str = "clean_name",
) -> pd.DataFrame:
    """
    Maps each H3 cell centroid to its `admin_name` (`clean_name`) and 6-fold
    `municipality_group` (`dki_jakarta`, `tangerang`, `bekasi`, `depok`, `bogor`, `karawang`).
    """
    import geopandas as gpd

    cell_list = [str(c) for c in cells]
    pts = [Point(lng, lat) for lat, lng in (h3.cell_to_latlng(c) for c in cell_list)]
    pts_gdf = gpd.GeoDataFrame(index=pd.Index(cell_list, name="h3_index"), geometry=pts, crs="EPSG:4326")
    adm = admin_gdf[[name_col, "geometry"]].to_crs("EPSG:4326").copy()
    # Smaller enclosed cities (e.g. Kota Depok inside Kabupaten Bogor's un-punched polygon)
    # must take priority over their enclosing regency when polygons overlap.
    adm["_poly_area"] = adm.to_crs("EPSG:32748").geometry.area
    joined = gpd.sjoin(pts_gdf, adm, how="left", predicate="intersects")
    joined = joined.sort_values("_poly_area", ascending=True, na_position="last")
    joined = joined[~joined.index.duplicated(keep="first")]

    admin_name = joined[name_col].reindex(cell_list)
    group = admin_name.map(MUNICIPALITY_GROUP_MAP).fillna("other")
    return pd.DataFrame(
        {"admin_name": admin_name.to_numpy(), "municipality_group": group.to_numpy()},
        index=pd.Index(cell_list, name="h3_index"),
    )


def compute_hexagonal_inequality(
    df_scored: pd.DataFrame,
    score_cols: Sequence[str],
    *,
    lisa_col: str = "ucvi_score",
    weight_col: str = "residential_building_count",
    permutations: int = 199,
    seed: int = 42,
) -> tuple[dict[str, dict[str, Any]], pd.DataFrame]:
    """
    Computes unweighted and building-count-weighted Gini & Spatial Palma Ratio across
    `is_modelled` H3 cells, plus univariate Local Moran's I (LISA) on `lisa_col`.
    """
    mod = df_scored[df_scored["is_modelled"]].copy()
    cells = list(mod.index)
    bldg_w = (
        mod[weight_col].fillna(0.0).to_numpy(dtype=np.float64)
        if weight_col in mod.columns
        else None
    )

    summary: dict[str, dict[str, Any]] = {}
    for col in score_cols:
        vals = mod[col].to_numpy(dtype=np.float64)
        # Shifted >=0 surface preserves full spread for MPI+ indices centered at 100
        min_v = float(np.nanmin(vals)) if np.isfinite(vals).any() else 0.0
        shifted = vals - min_v
        entry: dict[str, Any] = {
            "gini_unweighted": round(compute_gini_coefficient(vals), 4),
            "palma_unweighted": round(compute_palma_ratio(vals), 4),
            "gini_min_shifted": round(compute_gini_coefficient(shifted), 4),
            "palma_min_shifted": round(compute_palma_ratio(shifted), 4),
        }
        if bldg_w is not None and float(np.sum(bldg_w)) > 0.0:
            entry["gini_bldg_weighted"] = round(compute_gini_coefficient(vals, weights=bldg_w), 4)
            entry["palma_bldg_weighted"] = round(compute_palma_ratio(vals, weights=bldg_w), 4)
            entry["gini_min_shifted_bldg_weighted"] = round(
                compute_gini_coefficient(shifted, weights=bldg_w), 4
            )
        summary[col] = entry

    edge_index = build_h3_k1_edge_index(cells)
    lisa_vals = mod[lisa_col].to_numpy(dtype=np.float64)
    lisa = compute_univariate_local_moran(lisa_vals, edge_index, permutations=permutations, seed=seed)

    lisa_df = pd.DataFrame(
        {
            "lisa_ucvi_I": lisa["Is"],
            "lisa_ucvi_q": lisa["q"],
            "lisa_ucvi_p": lisa["p_sim"],
            "lisa_ucvi_hh": (lisa["p_sim"] < 0.05) & (lisa["q"] == 1),
            "lisa_ucvi_ll": (lisa["p_sim"] < 0.05) & (lisa["q"] == 3),
        },
        index=mod.index,
    )
    return summary, lisa_df


def _verify_anti_leakage(ucvi_cfg: dict[str, Any]) -> None:
    active_cols = [ind["column"].lower() for ind in iter_ucvi_indicators(ucvi_cfg)]
    leaked = [c for c in active_cols if any(tok in c for tok in LEAKAGE_TOKENS)]
    if leaked:
        raise ValueError(f"Anti-leakage violation: settlement label column(s) in UCVI config: {leaked}")


def _compute_polygon_overlap(
    cells: Sequence[str],
    polygons: gpd.GeoDataFrame,
    *,
    crs: str = "EPSG:32748",
    severity_col: str | None = None,
) -> pd.DataFrame:
    """Computes exact fractional area overlap of each H3 cell with `polygons` in metric `crs`."""
    import geopandas as gpd

    cell_list = [str(c) for c in cells]
    hex_polys = [Polygon([(lng, lat) for lat, lng in h3.cell_to_boundary(c)]) for c in cell_list]
    hex_gdf = gpd.GeoDataFrame(
        {"h3_index": cell_list},
        geometry=hex_polys,
        crs="EPSG:4326",
    ).to_crs(crs)
    hex_gdf["hex_area_m2"] = hex_gdf.geometry.area

    poly_cols = ["geometry"] + ([severity_col] if severity_col and severity_col in polygons.columns else [])
    poly_proj = polygons[poly_cols].to_crs(crs).copy()
    poly_proj = poly_proj[poly_proj.geometry.notna() & ~poly_proj.geometry.is_empty].copy()
    poly_proj["geometry"] = poly_proj.geometry.make_valid()
    poly_proj = poly_proj[~poly_proj.geometry.is_empty]

    # Dissolved union overlap avoids double-counting adjacent RW/RT polygons inside one hexagon
    union_geom = poly_proj.geometry.union_all()
    inter_area = hex_gdf.geometry.intersection(union_geom).area
    overlap_share = (inter_area / hex_gdf["hex_area_m2"]).clip(0.0, 1.0).to_numpy(dtype=np.float64)

    out = pd.DataFrame({"overlap_share": overlap_share}, index=pd.Index(cell_list, name="h3_index"))
    if severity_col and severity_col in poly_proj.columns:
        inter = gpd.overlay(
            hex_gdf[["h3_index", "geometry"]],
            poly_proj,
            how="intersection",
            keep_geom_type=False,
        )
        if not inter.empty:
            inter = inter[inter.geometry.geom_type.isin(["Polygon", "MultiPolygon"])].copy()
        if not inter.empty:
            inter["piece_area"] = inter.geometry.area
            inter = inter[inter["piece_area"] > 0.0]
            inter[severity_col] = pd.to_numeric(inter[severity_col], errors="coerce")
            # Area-weighted mean and max severity grade per overlapping hexagon
            valid_sev = inter.dropna(subset=[severity_col])
            if not valid_sev.empty:
                w_sev = (
                    valid_sev.groupby("h3_index")
                    .apply(lambda g: float(np.average(g[severity_col], weights=g["piece_area"])), include_groups=False)
                )
                out["severity_weighted"] = out.index.map(w_sev)
                out["severity_max"] = out.index.map(valid_sev.groupby("h3_index")[severity_col].max())
    return out


def run_climate_justice_audit(
    df_scored: pd.DataFrame,
    settlement_polygons: gpd.GeoDataFrame,
    *,
    region_mask: pd.Series,
    score_cols: Sequence[str],
    ucvi_cfg: dict[str, Any],
    overlap_threshold: float = 0.05,
    severity_col: str | None = None,
    crs: str = "EPSG:32748",
) -> dict[str, Any]:
    """
    Audits disproportionate compound vulnerability inside vs. outside held-out
    informal-settlement polygons strictly within `region_mask & is_modelled`.
    """
    _verify_anti_leakage(ucvi_cfg)

    active_mask = df_scored["is_modelled"].fillna(False).astype(bool) & region_mask.reindex(
        df_scored.index
    ).fillna(False).astype(bool)
    sub = df_scored[active_mask].copy()
    if sub.empty:
        raise ValueError("Empty region subset in run_climate_justice_audit")

    ov = _compute_polygon_overlap(list(sub.index), settlement_polygons, crs=crs, severity_col=severity_col)
    inside = ov["overlap_share"] >= overlap_threshold
    n_in = int(inside.sum())
    n_out = int((~inside).sum())

    metrics: dict[str, dict[str, Any]] = {}
    for col in score_cols:
        a = sub.loc[inside, col].dropna().to_numpy(dtype=np.float64)
        b = sub.loc[~inside, col].dropna().to_numpy(dtype=np.float64)
        if a.size == 0 or b.size == 0:
            continue
        u_stat, p_val = mannwhitneyu(a, b, alternative="two-sided")
        delta = compute_cliffs_delta(a, b)
        u_out = round(float(u_stat), 1) if np.isfinite(u_stat) else None
        p_out = float(f"{p_val:.3e}") if np.isfinite(p_val) else None
        d_out = round(delta, 4) if np.isfinite(delta) else None

        reg_q90 = float(sub[col].quantile(0.90))
        in_top10_rate = float((a >= reg_q90).mean())
        base_top10_rate = float((sub[col] >= reg_q90).mean())
        conc_ratio = in_top10_rate / base_top10_rate if base_top10_rate > 0 else float("nan")

        entry: dict[str, Any] = {
            "median_inside": round(float(np.median(a)), 3),
            "iqr_inside": round(float(np.quantile(a, 0.75) - np.quantile(a, 0.25)), 3),
            "median_outside": round(float(np.median(b)), 3),
            "iqr_outside": round(float(np.quantile(b, 0.75) - np.quantile(b, 0.25)), 3),
            "median_diff": round(float(np.median(a) - np.median(b)), 3),
            "mannwhitney_u": u_out,
            "mannwhitney_p": p_out,
            "cliffs_delta": d_out,
            "top10_share_inside": round(in_top10_rate, 4),
            "top10_concentration_ratio": round(conc_ratio, 3) if np.isfinite(conc_ratio) else None,
        }

        if severity_col and "severity_weighted" in ov.columns:
            sev_df = pd.DataFrame({"val": sub[col], "sev": ov["severity_weighted"]}).dropna()
            if len(sev_df) >= 5 and sev_df["sev"].nunique() > 1 and sev_df["val"].nunique() > 1:
                rho_s, p_s = spearmanr(sev_df["sev"], sev_df["val"])
                entry["severity_spearman_rho"] = round(float(rho_s), 4)
                entry["severity_spearman_p"] = float(f"{p_s:.3e}")

        metrics[col] = entry

    lisa_report: dict[str, Any] = {}
    if "lisa_ucvi_hh" in sub.columns:
        hh = sub["lisa_ucvi_hh"].fillna(False).astype(bool)
        a_hh = int((inside & hh).sum())
        b_hh = int((inside & ~hh).sum())
        c_hh = int((~inside & hh).sum())
        d_hh = int((~inside & ~hh).sum())
        odds_ratio, p_fisher = fisher_exact([[a_hh, b_hh], [c_hh, d_hh]])
        haldane_or = ((a_hh + 0.5) * (d_hh + 0.5)) / ((b_hh + 0.5) * (c_hh + 0.5))
        lisa_report = {
            "inside_hh_cells": a_hh,
            "inside_hh_share": round(a_hh / max(n_in, 1), 4),
            "outside_hh_cells": c_hh,
            "outside_hh_share": round(c_hh / max(n_out, 1), 4),
            "odds_ratio": round(float(odds_ratio), 3) if np.isfinite(odds_ratio) else None,
            "odds_ratio_haldane": round(float(haldane_or), 3),
            "fisher_p": float(f"{p_fisher:.3e}"),
        }

    return {
        "anti_leakage_verified": True,
        "region_modelled_cells": int(len(sub)),
        "overlap_threshold": overlap_threshold,
        "n_inside": n_in,
        "n_outside": n_out,
        "metrics": metrics,
        "lisa_hh_overlap": lisa_report,
    }


def run_ticket03_cli(argv: Sequence[str] | None = None) -> dict[str, Any]:
    """CLI entry point for Ticket 03: hexagonal inequality + DKI Pergub 90 & Karawang KOTAKU justice audit."""
    import geopandas as gpd

    from ..data.gee import write_table_with_provenance

    parser = argparse.ArgumentParser(description="UCVI Ticket 03: Climate justice & hexagonal inequality audit")
    parser.add_argument("--ucvi-config", default="configs/ucvi.yaml")
    parser.add_argument("--scored-parquet", default="data/processed/ucvi_scored_h3_res8.parquet")
    parser.add_argument("--admin-geojson", default="data/interim/admin_boundaries_study_area.geojson")
    parser.add_argument("--pergub90-geojson", default="data/validation/dki_rw_kumuh_pergub90.geojson")
    parser.add_argument("--kotaku-karawang-geojson", default="data/validation/kotaku_sk_kumuh_karawang.geojson")
    parser.add_argument("--audit-json", default="reports/ucvi_justice_audit.json")
    parser.add_argument("--summary-csv", default="reports/ucvi_justice_summary.csv")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    ucvi_cfg = load_ucvi_config(args.ucvi_config)
    df = pd.read_parquet(args.scored_parquet)
    admin_gdf = gpd.read_file(args.admin_geojson)
    muni_df = assign_municipalities(list(df.index), admin_gdf)
    for c in muni_df.columns:
        df[c] = muni_df[c]

    score_cols = [
        "ucvi_score",
        "ucvi_pct",
        "ucvi_hazard",
        "ucvi_exposure",
        "ucvi_vulnerability",
        "ucvi_sub_thermal",
        "ucvi_sub_flood_runoff",
        "ucvi_sub_air_quality",
    ]
    ineq_summary, lisa_df = compute_hexagonal_inequality(df, score_cols, lisa_col="ucvi_score", seed=42)
    for c in lisa_df.columns:
        if pd.api.types.is_bool_dtype(lisa_df[c]):
            df[c] = pd.Series(pd.NA, index=df.index, dtype="boolean")
        else:
            df[c] = np.nan
        df.loc[lisa_df.index, c] = lisa_df[c]

    # Save enriched scored table (now carrying municipality + LISA columns)
    write_table_with_provenance(df, args.scored_parquet, {"ticket": "03", "includes_lisa_and_muni": True})

    audit_cols = [
        "ucvi_score",
        "ucvi_hazard",
        "ucvi_exposure",
        "ucvi_vulnerability",
        "ucvi_sub_thermal",
        "ucvi_sub_flood_runoff",
        "ucvi_sub_air_quality",
        "lst_k",
        "dlst_local_ring_k5",
        "hand_mean_m",
        "lecz_share_lt5m",
        "wc_impervious_share",
        "pm25",
        "res_share_lt50",
        "res_nn_p25",
        "ndvi",
    ]

    p90_gdf = gpd.read_file(args.pergub90_geojson)
    dki_mask = df["admin_name"].isin(MAINLAND_DKI_NAMES)
    dki_audit = run_climate_justice_audit(
        df,
        p90_gdf,
        region_mask=dki_mask,
        score_cols=audit_cols,
        ucvi_cfg=ucvi_cfg,
        overlap_threshold=0.05,
        severity_col="KAT_NUM",
        crs=ucvi_cfg["spatial"]["utm_crs"],
    )

    krw_gdf = gpd.read_file(args.kotaku_karawang_geojson)
    krw_mask = df["admin_name"] == "Kabupaten Karawang"
    # Karawang KOTAKU RTs are tiny pockets (~2.6 ha inside 73.7 ha H3 cell -> ~3.5% overlap);
    # test at 0.01 overlap threshold (plus 0.05 sensitivity)
    krw_audit = run_climate_justice_audit(
        df,
        krw_gdf,
        region_mask=krw_mask,
        score_cols=audit_cols,
        ucvi_cfg=ucvi_cfg,
        overlap_threshold=0.01,
        crs=ucvi_cfg["spatial"]["utm_crs"],
    )
    krw_audit_5pct = run_climate_justice_audit(
        df,
        krw_gdf,
        region_mask=krw_mask,
        score_cols=["ucvi_score", "ucvi_hazard", "ucvi_exposure", "ucvi_vulnerability"],
        ucvi_cfg=ucvi_cfg,
        overlap_threshold=0.05,
        crs=ucvi_cfg["spatial"]["utm_crs"],
    )

    # Municipality breakdown table (RQ1 regional contrast)
    mod = df[df["is_modelled"]]
    muni_summary = {}
    for m_name, grp in mod.groupby("municipality_group"):
        muni_summary[str(m_name)] = {
            "cells": int(len(grp)),
            "ucvi_median": round(float(grp["ucvi_score"].median()), 2),
            "ucvi_p90": round(float(grp["ucvi_score"].quantile(0.90)), 2),
            "hazard_median": round(float(grp["ucvi_hazard"].median()), 2),
            "exposure_median": round(float(grp["ucvi_exposure"].median()), 2),
            "vulnerability_median": round(float(grp["ucvi_vulnerability"].median()), 2),
            "top10_global_cells": int((grp["ucvi_score"] >= mod["ucvi_score"].quantile(0.90)).sum()),
            "lisa_hh_cells": int(grp["lisa_ucvi_hh"].fillna(False).sum()),
        }

    payload = {
        "hexagonal_inequality": ineq_summary,
        "lisa_ucvi_summary": {
            "modelled_cells": int(len(mod)),
            "hh_cells": int(mod["lisa_ucvi_hh"].fillna(False).sum()),
            "ll_cells": int(mod["lisa_ucvi_ll"].fillna(False).sum()),
        },
        "municipality_breakdown": muni_summary,
        "dki_pergub90_audit": dki_audit,
        "karawang_kotaku_audit": krw_audit,
        "karawang_kotaku_audit_5pct_sensitivity": krw_audit_5pct,
    }

    out_json = Path(args.audit_json)
    out_json.parent.mkdir(parents=True, exist_ok=True)
    with open(out_json, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(payload, indent=2) + "\n")

    # Compact per-group CSV summary
    rows = []
    for bench_name, audit_obj in [("dki_pergub90", dki_audit), ("karawang_kotaku", krw_audit)]:
        for col, stats in audit_obj["metrics"].items():
            rows.append({"benchmark": bench_name, "metric": col, **stats})
    pd.DataFrame(rows).to_csv(args.summary_csv, index=False, lineterminator="\n")
    logger.info("Wrote %s and %s", out_json, args.summary_csv)
    return payload


if __name__ == "__main__":
    run_ticket03_cli()
