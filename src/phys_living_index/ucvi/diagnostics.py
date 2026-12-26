"""
Transparent Zero-ML UCVI Diagnostics (ADR 0007, Component 3):
- Pillar overlap & divergence summary across Environmental Hazard (H), Residential Exposure (E),
  and Neighborhood Morphology and Green Buffering (V) (RQ1)
- Leave-one-out (LOO) index influence across all 12 indicators, 3 hazard subdomains, and 3 pillars,
  explicitly tagged `index_sensitivity_not_causation` (RQ2)
- Exact 37-point interior simplex priority persistence (w >= 0.1, step 0.1, no zeros, plus exact
  (1/3, 1/3, 1/3)) across pillars and hazard subdomains, paired with held-out Pergub 90 and
  Karawang KOTAKU disparity stability sweeps (RQ2 & RQ3)
- Deterministic zero-ML hotspot typologies with external ground-truth cross-tabulations (RQ2)
- Post-UCVI municipal and administrative summary bridge across 6 groups & 14 admin units
"""

from __future__ import annotations

import argparse
import json
import logging
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

import numpy as np
import pandas as pd
from scipy.stats import mannwhitneyu, spearmanr

from ..data.gee import write_table_with_provenance
from .composite import compute_mpi_plus, generate_interior_simplex_weights
from .data import iter_ucvi_indicators, load_ucvi_config
from .justice import (
    MAINLAND_DKI_NAMES,
    _compute_polygon_overlap,
    _verify_anti_leakage,
    compute_cliffs_delta,
)
from .validation import assert_no_inarisk_layers

if TYPE_CHECKING:
    import geopandas as gpd

logger = logging.getLogger(__name__)

LOO_INTERPRETATION_TAG = "index_sensitivity_not_causation"

PILLAR_COLS: dict[str, str] = {
    "hazard": "ucvi_hazard",
    "exposure": "ucvi_exposure",
    "vulnerability": "ucvi_vulnerability",
}

PILLAR_DISPLAY_NAMES: dict[str, str] = {
    "hazard": "Environmental Hazard",
    "exposure": "Residential Exposure",
    "vulnerability": "Neighborhood Morphology and Green Buffering",
}

HAZARD_SUBDOMAIN_COLS: dict[str, str] = {
    "thermal": "ucvi_sub_thermal",
    "flood_runoff": "ucvi_sub_flood_runoff",
    "air_quality": "ucvi_sub_air_quality",
}


def _priority_status_from_count(count: int, n_combos: int) -> str:
    """Maps simplex top-decile hit count (0..37) to locked ADR 0007 persistence tier."""
    mostly_cutoff = int(np.ceil(0.75 * n_combos))
    if count >= n_combos:
        return "always_top10"
    if count >= mostly_cutoff:
        return "mostly_top10"
    if count >= 1:
        return "priority_sensitive"
    return "never_top10"


def _top_quantile_mask(series: pd.Series, q: float) -> pd.Series:
    """Boolean mask for values >= q-th quantile (using strict > if tied at the minimum)."""
    thr = float(series.quantile(q))
    if thr == float(series.min()):
        return series > thr
    return series >= thr


def _compare_rank_vectors(ref: pd.Series, alt: pd.Series) -> dict[str, float | None]:
    """Computes Spearman rho, top-10%/top-20% Jaccard overlap, and absolute rank/percentile shifts."""
    valid = np.isfinite(ref) & np.isfinite(alt)
    a = ref[valid].astype(float)
    b = alt[valid].astype(float)
    n = len(a)
    if n == 0:
        return {
            "spearman_rho": None,
            "top10_jaccard": None,
            "top20_jaccard": None,
            "median_abs_rank_shift": None,
            "max_abs_rank_shift": None,
            "median_abs_pct_shift": None,
            "max_abs_pct_shift": None,
        }

    if a.nunique() > 1 and b.nunique() > 1:
        rho, _ = spearmanr(a, b)
        rho_val = float(rho)
    else:
        rho_val = float("nan")

    top10_a = set(a[a >= a.quantile(0.90)].index)
    top10_b = set(b[b >= b.quantile(0.90)].index)
    j10 = len(top10_a & top10_b) / max(len(top10_a | top10_b), 1)

    top20_a = set(a[a >= a.quantile(0.80)].index)
    top20_b = set(b[b >= b.quantile(0.80)].index)
    j20 = len(top20_a & top20_b) / max(len(top20_a | top20_b), 1)

    # Descending rank (1 = worst risk)
    rank_a = a.rank(ascending=False, method="average")
    rank_b = b.rank(ascending=False, method="average")
    abs_shift = (rank_a - rank_b).abs()
    pct_shift = (abs_shift / max(n, 1)) * 100.0

    return {
        "spearman_rho": round(rho_val, 4) if np.isfinite(rho_val) else None,
        "top10_jaccard": round(float(j10), 4),
        "top20_jaccard": round(float(j20), 4),
        "median_abs_rank_shift": round(float(abs_shift.median()), 1),
        "max_abs_rank_shift": round(float(abs_shift.max()), 1),
        "median_abs_pct_shift": round(float(pct_shift.median()), 3),
        "max_abs_pct_shift": round(float(pct_shift.max()), 3),
    }


# -----------------------------------------------------------------------------
# 1. Pillar overlap & divergence summary (RQ1)
# -----------------------------------------------------------------------------


def compute_pillar_overlap_summary(
    df: pd.DataFrame,
    *,
    top_q: float = 0.80,
) -> dict[str, Any]:
    """
    Quantifies where Environmental Hazard (H), Residential Exposure (E), and
    Neighborhood Morphology and Green Buffering (V) overlap or diverge across
    `is_modelled` cells: pairwise Spearman correlations, top-quantile overlap &
    lift vs. independence, Venn overlap counts, raw-indicator uniformity/spread,
    and municipal top-quantile prevalence shares.
    """
    mod = df[df["is_modelled"].fillna(False).astype(bool)].copy()
    if mod.empty:
        raise ValueError("Cannot compute pillar overlap on empty modelled DataFrame")
    n = int(len(mod))
    tail_prob = 1.0 - top_q

    def _safe_spearman(s1: pd.Series, s2: pd.Series) -> dict[str, float | None]:
        v1 = s1.astype(float).to_numpy()
        v2 = s2.astype(float).to_numpy()
        mask = np.isfinite(v1) & np.isfinite(v2)
        a, b = v1[mask], v2[mask]
        if a.size < 3 or np.unique(a).size < 2 or np.unique(b).size < 2:
            return {"spearman_rho": None, "p_value": None}
        rho, pval = spearmanr(a, b)
        return {
            "spearman_rho": round(float(rho), 4) if np.isfinite(rho) else None,
            "p_value": float(f"{pval:.3e}") if np.isfinite(pval) else None,
        }

    # Pairwise Spearman correlations across pillars, UCVI, and hazard subdomains
    corr_pairs: dict[str, dict[str, Any]] = {}
    p_keys = list(PILLAR_COLS.keys())
    for i, k1 in enumerate(p_keys):
        for k2 in p_keys[i + 1 :]:
            corr_pairs[f"{k1}__vs__{k2}"] = _safe_spearman(mod[PILLAR_COLS[k1]], mod[PILLAR_COLS[k2]])
        corr_pairs[f"{k1}__vs__ucvi_score"] = _safe_spearman(mod[PILLAR_COLS[k1]], mod["ucvi_score"])

    h_keys = [k for k, c in HAZARD_SUBDOMAIN_COLS.items() if c in mod.columns]
    for i, k1 in enumerate(h_keys):
        for k2 in h_keys[i + 1 :]:
            corr_pairs[f"hazard_{k1}__vs__hazard_{k2}"] = _safe_spearman(
                mod[HAZARD_SUBDOMAIN_COLS[k1]], mod[HAZARD_SUBDOMAIN_COLS[k2]]
            )

    # Top-quantile (default top 20%) pillar overlap and Venn decomposition
    p_flags = {k: _top_quantile_mask(mod[col], top_q) for k, col in PILLAR_COLS.items()}
    h_flags = {k: _top_quantile_mask(mod[HAZARD_SUBDOMAIN_COLS[k]], top_q) for k in h_keys}

    pairwise_top: dict[str, dict[str, Any]] = {}
    expected_pair = (tail_prob**2) * n
    for i, k1 in enumerate(p_keys):
        for k2 in p_keys[i + 1 :]:
            both = int((p_flags[k1] & p_flags[k2]).sum())
            union = int((p_flags[k1] | p_flags[k2]).sum())
            pairwise_top[f"{k1}__x__{k2}"] = {
                "overlap_cells": both,
                "overlap_pct": round(100.0 * both / n, 2),
                "jaccard": round(both / max(union, 1), 4),
                "lift_vs_independence": round(both / expected_pair, 3) if expected_pair > 0 else None,
            }

    h_flag, e_flag, v_flag = p_flags["hazard"], p_flags["exposure"], p_flags["vulnerability"]
    n_pillars_high = h_flag.astype(int) + e_flag.astype(int) + v_flag.astype(int)
    expected_triple = (tail_prob**3) * n
    triple_n = int((n_pillars_high == 3).sum())

    venn_counts = {
        "none": int((n_pillars_high == 0).sum()),
        "only_hazard": int((h_flag & ~e_flag & ~v_flag).sum()),
        "only_exposure": int((~h_flag & e_flag & ~v_flag).sum()),
        "only_vulnerability": int((~h_flag & ~e_flag & v_flag).sum()),
        "hazard_and_exposure_only": int((h_flag & e_flag & ~v_flag).sum()),
        "hazard_and_vulnerability_only": int((h_flag & ~e_flag & v_flag).sum()),
        "exposure_and_vulnerability_only": int((~h_flag & e_flag & v_flag).sum()),
        "all_three_pillars": triple_n,
        "all_three_pillars_pct": round(100.0 * triple_n / n, 2),
        "all_three_lift_vs_independence": round(triple_n / expected_triple, 3) if expected_triple > 0 else None,
    }

    # Raw indicator uniformity vs. localization summary
    spread_cols = [
        "lst_k",
        "dlst_local_ring_k5",
        "jrc_water_occurrence",
        "hand_mean_m",
        "lecz_share_lt5m",
        "wc_impervious_share",
        "pm25",
        "res_building_density_km2",
        "smod_code",
        "res_share_lt50",
        "res_nn_p25",
        "ndvi",
    ]
    indicator_spread: dict[str, dict[str, Any]] = {}
    for col in spread_cols:
        if col not in mod.columns:
            continue
        s = mod[col].astype(float)
        mean_v = float(s.mean())
        std_v = float(s.std(ddof=0))
        entry: dict[str, Any] = {
            "p10": round(float(s.quantile(0.10)), 3),
            "median": round(float(s.median()), 3),
            "p90": round(float(s.quantile(0.90)), 3),
            "iqr": round(float(s.quantile(0.75) - s.quantile(0.25)), 3),
            "cv": (
                round(std_v / abs(mean_v), 4)
                if col not in ("dlst_local_ring_k5", "lst_k") and abs(mean_v) > 1e-9
                else None
            ),
            "nonzero_pct": round(100.0 * float((s != 0).mean()), 2),
            "positive_pct": round(100.0 * float((s > 0).mean()), 2),
        }
        if col == "pm25":
            entry["above_who_aqg_15_pct"] = round(100.0 * float((s > 15.0).mean()), 2)
            entry["above_who_it1_35_pct"] = round(100.0 * float((s > 35.0).mean()), 2)
        elif col == "lst_k":
            c_vals = s - 273.15
            entry["min_c"] = round(float(c_vals.min()), 2)
            entry["median_c"] = round(float(c_vals.median()), 2)
            entry["p10_c"] = round(float(c_vals.quantile(0.10)), 2)
            entry["p90_c"] = round(float(c_vals.quantile(0.90)), 2)
            entry["max_c"] = round(float(c_vals.max()), 2)
        indicator_spread[col] = entry

    # Municipal top-20% prevalence shares
    muni_prevalence: dict[str, dict[str, Any]] = {}
    if "municipality_group" in mod.columns:
        ucvi_top = _top_quantile_mask(mod["ucvi_score"], top_q)
        for m_name, grp in mod.groupby("municipality_group", sort=True):
            idx = grp.index
            m_entry: dict[str, Any] = {
                "cells": int(len(grp)),
                "ucvi_top20_pct": round(100.0 * float(ucvi_top.loc[idx].mean()), 2),
                "hazard_top20_pct": round(100.0 * float(h_flag.loc[idx].mean()), 2),
                "exposure_top20_pct": round(100.0 * float(e_flag.loc[idx].mean()), 2),
                "vulnerability_top20_pct": round(100.0 * float(v_flag.loc[idx].mean()), 2),
                "all_three_pillars_top20_pct": round(100.0 * float((n_pillars_high.loc[idx] == 3).mean()), 2),
            }
            for hk in h_keys:
                m_entry[f"hazard_{hk}_top20_pct"] = round(100.0 * float(h_flags[hk].loc[idx].mean()), 2)
            muni_prevalence[str(m_name)] = m_entry

    return {
        "n_modelled": n,
        "top_q": top_q,
        "pillar_display_names": PILLAR_DISPLAY_NAMES,
        "pairwise_spearman": corr_pairs,
        "pillar_top_overlap_pairwise": pairwise_top,
        "pillar_top_venn_counts": venn_counts,
        "indicator_uniformity_and_spread": indicator_spread,
        "municipality_top_prevalence": muni_prevalence,
    }


# -----------------------------------------------------------------------------
# 2. Leave-one-out (LOO) index influence (RQ2 — non-causal sensitivity)
# -----------------------------------------------------------------------------


def _recompute_ucvi_from_z(
    mod: pd.DataFrame,
    ucvi_cfg: dict[str, Any],
    *,
    drop_indicator: str | None = None,
    drop_subdomain: tuple[str, str] | None = None,
    drop_pillar: str | None = None,
) -> tuple[pd.Series, bool]:
    """
    Recomputes UCVI via identical hierarchical MPI+ rules from pre-normalized `z_<col>`
    columns after dropping one indicator, one subdomain, or one pillar.
    Returns `(alt_ucvi_series, dropped_empty_subdomain_flag)`.
    """
    pillar_scores: dict[str, pd.Series] = {}
    pillar_weights: list[float] = []
    dropped_empty_sub = False

    for pillar_name, pillar_cfg in ucvi_cfg["pillars"].items():
        if drop_pillar == pillar_name:
            continue

        sub_scores: dict[str, pd.Series] = {}
        sub_weights: list[float] = []
        for sub_name, sub_cfg in pillar_cfg["subdomains"].items():
            if drop_subdomain == (pillar_name, sub_name):
                continue

            z_cols = [
                f"z_{ind['column']}"
                for ind in sub_cfg["indicators"]
                if ind["column"] != drop_indicator
            ]
            if not z_cols:
                # Single-indicator subdomain (e.g., pm25 inside air_quality): omit empty subdomain cleanly
                dropped_empty_sub = True
                continue
            sub_scores[sub_name] = compute_mpi_plus(mod, z_cols)
            sub_weights.append(float(sub_cfg.get("weight", 1.0)))

        if not sub_scores:
            continue
        sub_df = pd.DataFrame(sub_scores, index=mod.index)
        pillar_scores[pillar_name] = compute_mpi_plus(sub_df, list(sub_scores.keys()), weights=sub_weights)
        pillar_weights.append(float(pillar_cfg.get("weight", 1.0)))

    if not pillar_scores:
        raise ValueError("LOO omission removed all pillars")
    p_df = pd.DataFrame(pillar_scores, index=mod.index)
    return compute_mpi_plus(p_df, list(pillar_scores.keys()), weights=pillar_weights), dropped_empty_sub


def compute_leave_one_out_influence(
    df: pd.DataFrame,
    ucvi_cfg: dict[str, Any],
) -> dict[str, Any]:
    """
    Drops each of the 12 indicators, 3 hazard sub-domains, and 3 pillars one at a time,
    recomputing UCVI via identical hierarchical MPI+ rules (gracefully omitting single-indicator
    sub-domains such as `pm25` when dropped).

    Explicitly tagged `index_sensitivity_not_causation`.
    """
    mod = df[df["is_modelled"].fillna(False).astype(bool)].copy()
    if mod.empty:
        raise ValueError("Cannot compute LOO influence on empty modelled DataFrame")
    ref = mod["ucvi_score"]

    by_indicator: list[dict[str, Any]] = []
    for ind in iter_ucvi_indicators(ucvi_cfg):
        col = str(ind["column"])
        alt, dropped_empty_sub = _recompute_ucvi_from_z(mod, ucvi_cfg, drop_indicator=col)
        metrics = _compare_rank_vectors(ref, alt)
        by_indicator.append(
            {
                "dropped": col,
                "pillar": str(ind["pillar"]),
                "subdomain": str(ind["subdomain"]),
                "dropped_empty_subdomain": dropped_empty_sub,
                "interpretation_tag": LOO_INTERPRETATION_TAG,
                **metrics,
            }
        )
    def _loo_sort_key(r: dict[str, Any]) -> tuple[float, float]:
        j10 = r["top10_jaccard"] if r["top10_jaccard"] is not None else 2.0
        rho = r["spearman_rho"] if r["spearman_rho"] is not None else 2.0
        return (float(j10), float(rho))

    by_indicator.sort(key=_loo_sort_key)

    by_hazard_subdomain: list[dict[str, Any]] = []
    for sub_name in ucvi_cfg["pillars"]["hazard"]["subdomains"]:
        alt, _ = _recompute_ucvi_from_z(mod, ucvi_cfg, drop_subdomain=("hazard", str(sub_name)))
        metrics = _compare_rank_vectors(ref, alt)
        by_hazard_subdomain.append(
            {
                "dropped": str(sub_name),
                "pillar": "hazard",
                "interpretation_tag": LOO_INTERPRETATION_TAG,
                **metrics,
            }
        )
    by_hazard_subdomain.sort(key=_loo_sort_key)

    by_pillar: list[dict[str, Any]] = []
    for pillar_name in ucvi_cfg["pillars"]:
        alt, _ = _recompute_ucvi_from_z(mod, ucvi_cfg, drop_pillar=str(pillar_name))
        metrics = _compare_rank_vectors(ref, alt)
        by_pillar.append(
            {
                "dropped": str(pillar_name),
                "display_name": PILLAR_DISPLAY_NAMES.get(str(pillar_name), str(pillar_name)),
                "interpretation_tag": LOO_INTERPRETATION_TAG,
                **metrics,
            }
        )
    by_pillar.sort(key=_loo_sort_key)

    return {
        "interpretation_tag": LOO_INTERPRETATION_TAG,
        "note": (
            "Leave-one-out omission measures sensitivity of the UCVI composite formula to each "
            "component, not statistical significance or physical causation."
        ),
        "n_modelled": int(len(mod)),
        "by_indicator": by_indicator,
        "by_hazard_subdomain": by_hazard_subdomain,
        "by_pillar": by_pillar,
        "most_influential_indicator_top10": by_indicator[0]["dropped"] if by_indicator else None,
        "most_influential_hazard_subdomain_top10": by_hazard_subdomain[0]["dropped"] if by_hazard_subdomain else None,
        "most_influential_pillar_top10": by_pillar[0]["dropped"] if by_pillar else None,
    }


# -----------------------------------------------------------------------------
# 3. 37-point interior simplex priority persistence & equity sweep (RQ2 & RQ3)
# -----------------------------------------------------------------------------


def _eval_settlement_disparity(
    scores: pd.Series,
    region_mask: pd.Series,
    inside_mask: pd.Series,
) -> dict[str, float | None]:
    """Computes Cliff's delta, Mann-Whitney p, and top-10% concentration ratio inside a region."""
    sub = scores[region_mask].dropna()
    in_m = inside_mask.reindex(sub.index).fillna(False).astype(bool)
    a = sub[in_m].to_numpy(dtype=np.float64)
    b = sub[~in_m].to_numpy(dtype=np.float64)
    if a.size == 0 or b.size == 0:
        return {"cliffs_delta": None, "top10_conc_ratio": None, "mw_p": None}

    delta = compute_cliffs_delta(a, b)
    _, p_val = mannwhitneyu(a, b, alternative="two-sided")
    reg_q90 = float(sub.quantile(0.90))
    in_top10 = float((a >= reg_q90).mean())
    base_top10 = float((sub >= reg_q90).mean())
    conc = in_top10 / base_top10 if base_top10 > 0.0 else float("nan")
    return {
        "cliffs_delta": round(float(delta), 4),
        "top10_conc_ratio": round(float(conc), 3) if np.isfinite(conc) else None,
        "mw_p": float(f"{p_val:.3e}"),
    }


def _summarize_equity_sweep(rows: list[dict[str, Any]], prefix: str) -> dict[str, Any]:
    """Summarizes min/median/max Cliff's delta and top-10% concentration across all 37 weights."""
    d_key = f"{prefix}_cliffs_delta"
    c_key = f"{prefix}_top10_conc_ratio"
    p_key = f"{prefix}_mw_p"

    deltas = [r[d_key] for r in rows if r.get(d_key) is not None]
    concs = [r[c_key] for r in rows if r.get(c_key) is not None]
    pvals = [r[p_key] for r in rows if r.get(p_key) is not None]
    eq_rows = [r for r in rows if r.get("is_exact_equal")]
    eq_row = eq_rows[0] if eq_rows else {}

    if not deltas:
        return {"evaluated": False}
    return {
        "evaluated": True,
        "n_weights": len(deltas),
        "cliffs_delta_baseline_equal": eq_row.get(d_key),
        "cliffs_delta_min": round(float(np.min(deltas)), 4),
        "cliffs_delta_median": round(float(np.median(deltas)), 4),
        "cliffs_delta_max": round(float(np.max(deltas)), 4),
        "all_weights_positive_delta": bool(all(d > 0.0 for d in deltas)),
        "all_weights_p_lt_005": bool(all(p < 0.05 for p in pvals)) if pvals else None,
        "top10_conc_ratio_baseline_equal": eq_row.get(c_key),
        "top10_conc_ratio_min": round(float(np.min(concs)), 3) if concs else None,
        "top10_conc_ratio_median": round(float(np.median(concs)), 3) if concs else None,
        "top10_conc_ratio_max": round(float(np.max(concs)), 3) if concs else None,
        "all_weights_conc_gt_1": bool(all(c > 1.0 for c in concs)) if concs else None,
    }


def compute_simplex_priority_persistence(
    df: pd.DataFrame,
    ucvi_cfg: dict[str, Any],
    *,
    min_weight: float = 0.1,
    step: float = 0.1,
    top_q: float = 0.90,
    pergub90_gdf: gpd.GeoDataFrame | None = None,
    kotaku_krw_gdf: gpd.GeoDataFrame | None = None,
    pergub90_overlap_threshold: float = 0.05,
    kotaku_overlap_threshold: float = 0.01,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    """
    Evaluates all 37 interior simplex weight triples (`w >= 0.1`, step `0.1`, no zeros,
    plus exact `(1/3, 1/3, 1/3)`) across:
      (a) the three pillars `(H, E, V)`, and
      (b) the three hazard sub-domains `(Thermal, Flood/Runoff, PM2.5)` holding `H=E=V=1/3`.

    Optionally sweeps held-out DKI Pergub 90 (Mainland DKI Jakarta) and Karawang KOTAKU
    (Kabupaten Karawang only — never Depok KOTAKU) across all 37 weights to verify
    environmental-justice disparity stability (RQ3).

    Returns:
      - `pillars_simplex_df`: 37-row DataFrame for pillars simplex CSV / ternary plotting
      - `hazards_simplex_df`: 37-row DataFrame for hazard subdomains simplex CSV / ternary plotting
      - `cell_persistence_df`: per-cell persistence counts and ADR 0007 status labels (aligned to `df.index`)
      - `summary`: structured JSON-ready summary dictionary
    """
    _verify_anti_leakage(ucvi_cfg)

    mod_mask = df["is_modelled"].fillna(False).astype(bool)
    mod = df[mod_mask].copy()
    if mod.empty:
        raise ValueError("Cannot compute simplex persistence on empty modelled DataFrame")
    ref = mod["ucvi_score"]
    crs = str(ucvi_cfg["spatial"].get("utm_crs", "EPSG:32748"))

    weights = generate_interior_simplex_weights(
        min_weight=min_weight,
        step=step,
        include_exact_equal=True,
    )
    n_combos = len(weights)

    # Precompute held-out informal-settlement masks once (strictly within their legal jurisdictions)
    p90_region: pd.Series | None = None
    p90_inside: pd.Series | None = None
    if pergub90_gdf is not None and not pergub90_gdf.empty and "admin_name" in mod.columns:
        p90_region = mod["admin_name"].isin(MAINLAND_DKI_NAMES)
        if bool(p90_region.any()):
            ov_p90 = _compute_polygon_overlap(list(mod.index[p90_region]), pergub90_gdf, crs=crs)
            p90_inside = pd.Series(False, index=mod.index, dtype=bool)
            p90_inside.loc[ov_p90.index] = ov_p90["overlap_share"] >= pergub90_overlap_threshold

    krw_region: pd.Series | None = None
    krw_inside: pd.Series | None = None
    if kotaku_krw_gdf is not None and not kotaku_krw_gdf.empty and "admin_name" in mod.columns:
        krw_region = mod["admin_name"] == "Kabupaten Karawang"
        if bool(krw_region.any()):
            ov_krw = _compute_polygon_overlap(list(mod.index[krw_region]), kotaku_krw_gdf, crs=crs)
            krw_inside = pd.Series(False, index=mod.index, dtype=bool)
            krw_inside.loc[ov_krw.index] = ov_krw["overlap_share"] >= kotaku_overlap_threshold

    p_cols = ["ucvi_hazard", "ucvi_exposure", "ucvi_vulnerability"]
    haz_cols = ["ucvi_sub_thermal", "ucvi_sub_flood_runoff", "ucvi_sub_air_quality"]

    def _run_mode(mode: str) -> tuple[pd.DataFrame, pd.Series, pd.Series, dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        top10_counts = pd.Series(0, index=mod.index, dtype=int)
        top20_counts = pd.Series(0, index=mod.index, dtype=int)
        ref_top10 = set(ref[ref >= ref.quantile(top_q)].index)
        ref_top20 = set(ref[ref >= ref.quantile(0.80)].index)
        exact_equal_diff: float | None = None

        for idx_w, w in enumerate(weights):
            is_eq = all(abs(wi - 1.0 / 3.0) < 1e-9 for wi in w)
            if mode == "pillars":
                alt = compute_mpi_plus(mod, p_cols, weights=w)
                w_fields = {
                    "w_hazard": round(w[0], 6),
                    "w_exposure": round(w[1], 6),
                    "w_vulnerability": round(w[2], 6),
                }
            else:
                haz_alt = compute_mpi_plus(mod, haz_cols, weights=w)
                tmp_df = pd.DataFrame(
                    {
                        "ucvi_hazard": haz_alt,
                        "ucvi_exposure": mod["ucvi_exposure"],
                        "ucvi_vulnerability": mod["ucvi_vulnerability"],
                    },
                    index=mod.index,
                )
                alt = compute_mpi_plus(tmp_df, p_cols, weights=(1.0 / 3.0, 1.0 / 3.0, 1.0 / 3.0))
                w_fields = {
                    "w_thermal": round(w[0], 6),
                    "w_flood_runoff": round(w[1], 6),
                    "w_air_quality": round(w[2], 6),
                }

            max_diff = float(np.max(np.abs(alt.to_numpy() - ref.to_numpy())))
            if is_eq:
                exact_equal_diff = max_diff

            rho, _ = spearmanr(ref, alt)
            alt_top10_mask = alt >= alt.quantile(top_q)
            alt_top20_mask = alt >= alt.quantile(0.80)
            top10_counts += alt_top10_mask.astype(int)
            top20_counts += alt_top20_mask.astype(int)

            alt_top10 = set(alt[alt_top10_mask].index)
            alt_top20 = set(alt[alt_top20_mask].index)
            j10 = len(ref_top10 & alt_top10) / max(len(ref_top10 | alt_top10), 1)
            j20 = len(ref_top20 & alt_top20) / max(len(ref_top20 | alt_top20), 1)

            row: dict[str, Any] = {
                "combo_id": idx_w,
                "is_exact_equal": is_eq,
                **w_fields,
                "spearman_rho": round(float(rho), 4),
                "top10_jaccard": round(float(j10), 4),
                "top20_jaccard": round(float(j20), 4),
                "top10_cells": int(alt_top10_mask.sum()),
                "ucvi_mean": round(float(alt.mean()), 3),
                "ucvi_std": round(float(alt.std(ddof=0)), 3),
                "ucvi_p90": round(float(alt.quantile(0.90)), 3),
                "max_abs_diff_vs_baseline": round(max_diff, 12),
            }
            if p90_region is not None and p90_inside is not None:
                p90_res = _eval_settlement_disparity(alt, p90_region, p90_inside)
                row["pergub90_cliffs_delta"] = p90_res["cliffs_delta"]
                row["pergub90_top10_conc_ratio"] = p90_res["top10_conc_ratio"]
                row["pergub90_mw_p"] = p90_res["mw_p"]
            if krw_region is not None and krw_inside is not None:
                krw_res = _eval_settlement_disparity(alt, krw_region, krw_inside)
                row["kotaku_cliffs_delta"] = krw_res["cliffs_delta"]
                row["kotaku_top10_conc_ratio"] = krw_res["top10_conc_ratio"]
                row["kotaku_mw_p"] = krw_res["mw_p"]
            rows.append(row)

        simplex_df = pd.DataFrame(rows)
        statuses = top10_counts.map(lambda c: _priority_status_from_count(int(c), n_combos))
        status_counts = {
            tier: int((statuses == tier).sum())
            for tier in ("always_top10", "mostly_top10", "priority_sensitive", "never_top10")
        }
        top20_always = int((top20_counts == n_combos).sum())
        mode_summary = {
            "combinations": n_combos,
            "min_weight": round(min(min(w) for w in weights), 4),
            "max_weight": round(max(max(w) for w in weights), 4),
            "exact_equal_max_abs_diff": round(exact_equal_diff, 12) if exact_equal_diff is not None else None,
            "top_q": top_q,
            "baseline_top10_cells": len(ref_top10),
            "baseline_top20_cells": len(ref_top20),
            "spearman_rho_min": round(float(simplex_df["spearman_rho"].min()), 4),
            "spearman_rho_median": round(float(simplex_df["spearman_rho"].median()), 4),
            "spearman_rho_max": round(float(simplex_df["spearman_rho"].max()), 4),
            "top10_jaccard_min": round(float(simplex_df["top10_jaccard"].min()), 4),
            "top10_jaccard_median": round(float(simplex_df["top10_jaccard"].median()), 4),
            "top10_jaccard_max": round(float(simplex_df["top10_jaccard"].max()), 4),
            "top20_jaccard_min": round(float(simplex_df["top20_jaccard"].min()), 4),
            "top20_jaccard_median": round(float(simplex_df["top20_jaccard"].median()), 4),
            "top20_always_cells": top20_always,
            "top20_always_pct_of_baseline_top20": round(100.0 * top20_always / max(len(ref_top20), 1), 2),
            "status_counts": status_counts,
            "always_top10_pct_of_baseline_top10": round(
                100.0 * status_counts["always_top10"] / max(len(ref_top10), 1), 2
            ),
            "equity_disparity_stability": {
                "dki_pergub90": _summarize_equity_sweep(rows, "pergub90"),
                "karawang_kotaku": _summarize_equity_sweep(rows, "kotaku"),
            },
        }
        return simplex_df, top10_counts, top20_counts, mode_summary

    pillars_df, p_top10, p_top20, pillars_summary = _run_mode("pillars")
    hazards_df, h_top10, h_top20, hazards_summary = _run_mode("hazards")

    cell_df = pd.DataFrame(index=df.index)
    cell_df["pillar_top10_count"] = np.nan
    cell_df["pillar_persistence_pct"] = np.nan
    cell_df["pillar_priority_status"] = pd.Series(pd.NA, index=df.index, dtype="object")
    cell_df["pillar_top20_count"] = np.nan

    cell_df["hazard_top10_count"] = np.nan
    cell_df["hazard_persistence_pct"] = np.nan
    cell_df["hazard_priority_status"] = pd.Series(pd.NA, index=df.index, dtype="object")
    cell_df["hazard_top20_count"] = np.nan

    cell_df.loc[mod.index, "pillar_top10_count"] = p_top10.astype(float)
    cell_df.loc[mod.index, "pillar_persistence_pct"] = (100.0 * p_top10 / n_combos).round(2)
    cell_df.loc[mod.index, "pillar_priority_status"] = p_top10.map(
        lambda c: _priority_status_from_count(int(c), n_combos)
    )
    cell_df.loc[mod.index, "pillar_top20_count"] = p_top20.astype(float)

    cell_df.loc[mod.index, "hazard_top10_count"] = h_top10.astype(float)
    cell_df.loc[mod.index, "hazard_persistence_pct"] = (100.0 * h_top10 / n_combos).round(2)
    cell_df.loc[mod.index, "hazard_priority_status"] = h_top10.map(
        lambda c: _priority_status_from_count(int(c), n_combos)
    )
    cell_df.loc[mod.index, "hazard_top20_count"] = h_top20.astype(float)

    if p90_inside is not None:
        cell_df["pergub90_inside"] = pd.Series(pd.NA, index=df.index, dtype="boolean")
        cell_df.loc[mod.index[p90_region], "pergub90_inside"] = p90_inside.loc[mod.index[p90_region]]
    if krw_inside is not None:
        cell_df["kotaku_karawang_inside"] = pd.Series(pd.NA, index=df.index, dtype="boolean")
        cell_df.loc[mod.index[krw_region], "kotaku_karawang_inside"] = krw_inside.loc[mod.index[krw_region]]

    summary = {
        "n_modelled": int(len(mod)),
        "pillars": pillars_summary,
        "hazards": hazards_summary,
    }
    return pillars_df, hazards_df, cell_df, summary


# -----------------------------------------------------------------------------
# 4. Deterministic zero-ML hotspot typologies (RQ2)
# -----------------------------------------------------------------------------


def assign_hotspot_typologies(
    df: pd.DataFrame,
    *,
    top_q: float = 0.80,
    external_flags: pd.DataFrame | None = None,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """
    Deterministic, zero-ML hotspot profile classification derived directly from exact
    component scores on 100% of `is_modelled` cells (zero missing labels):
      - `dominant_pillar` (`hazard` / `exposure` / `vulnerability`)
      - `dominant_hazard_subdomain` (`thermal` / `flood_runoff` / `air_quality`)
      - `top20_hazard_count` (`0..3`) and `hazard_overlap_tier` (`zero`/`single`/`double`/`triple_compound`)
      - `top20_pillar_count` (`0..3`)
      - `mpi_penalty_spike` (`ucvi_penalty >= p90`)
      - `hotspot_typology` (8 deterministic, mutually exclusive readable profiles)

    Optionally cross-tabulates typologies externally against held-out Pergub 90,
    Karawang KOTAKU, GFD satellite floods, and BPBD DKI chronic floods.
    """
    mod_mask = df["is_modelled"].fillna(False).astype(bool)
    mod = df[mod_mask].copy()
    if mod.empty:
        raise ValueError("Cannot assign hotspot typologies on empty modelled DataFrame")

    # Safe argmax guarding against NaN (deterministic tie-break order: p_order / h_order)
    p_order = ["hazard", "exposure", "vulnerability"]
    p_mat = mod[[PILLAR_COLS[k] for k in p_order]].to_numpy(dtype=np.float64)
    p_finite = np.isfinite(p_mat)
    p_safe = np.where(p_finite, p_mat, -np.inf)
    p_arg = np.argmax(p_safe, axis=1)
    dom_pillar = pd.Series(
        [p_order[i] if has_any else pd.NA for i, has_any in zip(p_arg, p_finite.any(axis=1), strict=True)],
        index=mod.index,
        dtype="object",
    )

    h_order = ["thermal", "flood_runoff", "air_quality"]
    h_mat = mod[[HAZARD_SUBDOMAIN_COLS[k] for k in h_order]].to_numpy(dtype=np.float64)
    h_finite = np.isfinite(h_mat)
    h_safe = np.where(h_finite, h_mat, -np.inf)
    h_arg = np.argmax(h_safe, axis=1)
    dom_haz = pd.Series(
        [h_order[i] if has_any else pd.NA for i, has_any in zip(h_arg, h_finite.any(axis=1), strict=True)],
        index=mod.index,
        dtype="object",
    )

    p_top = {k: _top_quantile_mask(mod[PILLAR_COLS[k]], top_q) for k in p_order}
    h_top = {k: _top_quantile_mask(mod[HAZARD_SUBDOMAIN_COLS[k]], top_q) for k in h_order}

    top_p_cnt = sum(p_top[k].astype(int) for k in p_order)
    top_h_cnt = sum(h_top[k].astype(int) for k in h_order)

    overlap_map = {0: "zero", 1: "single", 2: "double", 3: "triple_compound"}
    haz_overlap_tier = top_h_cnt.map(overlap_map)

    pen_p90 = float(mod["ucvi_penalty"].quantile(0.90))
    penalty_spike = mod["ucvi_penalty"] >= pen_p90

    haz_label_map = {
        "thermal": "Heat-Led",
        "flood_runoff": "Flood-and-Runoff-Led",
        "air_quality": "Air-Quality-Led",
    }
    typologies: list[Any] = []
    for dp, dh, pc, hc in zip(dom_pillar, dom_haz, top_p_cnt, top_h_cnt, strict=True):
        if pd.isna(dp):
            typologies.append(pd.NA)
        elif pc == 3 and hc >= 2:
            typologies.append("Multi-Hazard Compound Core")
        elif pc == 3:
            typologies.append("Dense Core (0-1 Top Hazard)")
        elif hc >= 2:
            typologies.append("Multi-Hazard (Non-Core)")
        elif dp == "hazard":
            typologies.append(haz_label_map[dh] if not pd.isna(dh) else "Hazard-Led")
        elif dp == "exposure":
            typologies.append("Exposure-Led")
        else:
            typologies.append("Morphology-and-Green-Deficit-Led")

    typ_series = pd.Series(typologies, index=mod.index, dtype="object")

    out = pd.DataFrame(index=df.index)
    out["dominant_pillar"] = pd.Series(pd.NA, index=df.index, dtype="object")
    out["dominant_hazard_subdomain"] = pd.Series(pd.NA, index=df.index, dtype="object")
    out["top20_pillar_count"] = np.nan
    out["top20_hazard_count"] = np.nan
    out["hazard_overlap_tier"] = pd.Series(pd.NA, index=df.index, dtype="object")
    out["mpi_penalty_spike"] = pd.Series(pd.NA, index=df.index, dtype="boolean")
    out["hotspot_typology"] = pd.Series(pd.NA, index=df.index, dtype="object")

    out.loc[mod.index, "dominant_pillar"] = dom_pillar
    out.loc[mod.index, "dominant_hazard_subdomain"] = dom_haz
    out.loc[mod.index, "top20_pillar_count"] = top_p_cnt.astype(float)
    out.loc[mod.index, "top20_hazard_count"] = top_h_cnt.astype(float)
    out.loc[mod.index, "hazard_overlap_tier"] = haz_overlap_tier
    out.loc[mod.index, "mpi_penalty_spike"] = penalty_spike.astype("boolean")
    out.loc[mod.index, "hotspot_typology"] = typ_series

    # Build summary across all modelled cells and specifically inside top-10% baseline hotspots
    top10_mask = mod["ucvi_score"] >= float(mod["ucvi_score"].quantile(0.90))
    ext_aligned = external_flags.reindex(mod.index) if external_flags is not None else None

    def _summarize_subset(sub_mask: pd.Series) -> dict[str, Any]:
        sub_idx = mod.index[sub_mask]
        n_sub = int(len(sub_idx))
        rows: list[dict[str, Any]] = []
        for label, grp_idx in typ_series.loc[sub_idx].groupby(typ_series.loc[sub_idx]).groups.items():
            g = mod.loc[grp_idx]
            entry: dict[str, Any] = {
                "typology": str(label),
                "cells": int(len(g)),
                "share_pct": round(100.0 * len(g) / max(n_sub, 1), 2),
                "ucvi_median": round(float(g["ucvi_score"].median()), 2),
                "hazard_median": round(float(g["ucvi_hazard"].median()), 2),
                "exposure_median": round(float(g["ucvi_exposure"].median()), 2),
                "vulnerability_median": round(float(g["ucvi_vulnerability"].median()), 2),
                "mpi_penalty_spike_pct": round(100.0 * float(penalty_spike.loc[grp_idx].mean()), 2),
            }
            if ext_aligned is not None:
                for flag_col in ext_aligned.columns:
                    vals = ext_aligned.loc[grp_idx, flag_col].dropna()
                    if len(vals) > 0:
                        b_vals = vals.astype(bool)
                        entry[f"{flag_col}_n"] = int(b_vals.sum())
                        entry[f"{flag_col}_denom"] = int(len(b_vals))
                        entry[f"{flag_col}_pct"] = round(100.0 * float(b_vals.mean()), 2)
            rows.append(entry)
        rows.sort(key=lambda r: (-r["cells"], r["typology"]))
        return {"n_cells": n_sub, "typologies": rows}

    summary: dict[str, Any] = {
        "method": "deterministic_zero_ml",
        "top_q": top_q,
        "mpi_penalty_p90_threshold": round(pen_p90, 4),
        "dominant_pillar_counts": {k: int((dom_pillar == k).sum()) for k in p_order},
        "dominant_hazard_counts": {k: int((dom_haz == k).sum()) for k in h_order},
        "hazard_overlap_tier_counts": {
            tier: int((haz_overlap_tier == tier).sum())
            for tier in ("zero", "single", "double", "triple_compound")
        },
        "all_modelled": _summarize_subset(pd.Series(True, index=mod.index)),
        "top10_baseline_hotspots": _summarize_subset(top10_mask),
    }

    if "pillar_priority_status" in df.columns:
        always_mask = df.loc[mod.index, "pillar_priority_status"] == "always_top10"
        if bool(always_mask.any()):
            summary["always_top10_no_regrets"] = _summarize_subset(always_mask)

    return out, summary


# -----------------------------------------------------------------------------
# 5. Post-UCVI municipality & administrative bridge
# -----------------------------------------------------------------------------


def summarize_by_municipality(df_diag: pd.DataFrame) -> dict[str, Any]:
    """
    Summarizes UCVI, 37-weight priority persistence, LISA High-High clusters, and
    dominant deterministic hotspot typologies across the 6 municipality groups and
    14 individual administrative units.
    """
    mod = df_diag[df_diag["is_modelled"].fillna(False).astype(bool)].copy()
    if mod.empty:
        raise ValueError("Cannot summarize municipalities on empty modelled DataFrame")
    n_tot = int(len(mod))
    q90 = float(mod["ucvi_score"].quantile(0.90))

    def _agg_group(group_col: str) -> list[dict[str, Any]]:
        if group_col not in mod.columns:
            return []
        rows: list[dict[str, Any]] = []
        for g_name, grp in mod.groupby(group_col, sort=True):
            top10_g = grp[grp["ucvi_score"] >= q90]
            dom_all = (
                str(grp["hotspot_typology"].mode().iloc[0])
                if "hotspot_typology" in grp.columns and grp["hotspot_typology"].notna().any()
                else None
            )
            dom_top10 = (
                str(top10_g["hotspot_typology"].mode().iloc[0])
                if "hotspot_typology" in top10_g.columns and top10_g["hotspot_typology"].notna().any()
                else None
            )
            entry: dict[str, Any] = {
                group_col: str(g_name),
                "cells": int(len(grp)),
                "share_of_study_area_pct": round(100.0 * len(grp) / n_tot, 2),
                "ucvi_median": round(float(grp["ucvi_score"].median()), 2),
                "ucvi_p90": round(float(grp["ucvi_score"].quantile(0.90)), 2),
                "hazard_median": round(float(grp["ucvi_hazard"].median()), 2),
                "exposure_median": round(float(grp["ucvi_exposure"].median()), 2),
                "vulnerability_median": round(float(grp["ucvi_vulnerability"].median()), 2),
                "baseline_top10_cells": int(len(top10_g)),
                "baseline_top10_share_pct": round(100.0 * len(top10_g) / max(len(grp), 1), 2),
                "dominant_typology_all": dom_all,
                "dominant_typology_top10": dom_top10,
            }
            if "pillar_priority_status" in grp.columns:
                always_p = int((grp["pillar_priority_status"] == "always_top10").sum())
                mostly_p = int((grp["pillar_priority_status"] == "mostly_top10").sum())
                sens_p = int((grp["pillar_priority_status"] == "priority_sensitive").sum())
                entry["always_top10_pillar_cells"] = always_p
                entry["always_top10_pillar_share_pct"] = round(100.0 * always_p / max(len(grp), 1), 2)
                entry["mostly_top10_pillar_cells"] = mostly_p
                entry["priority_sensitive_pillar_cells"] = sens_p
            if "hazard_priority_status" in grp.columns:
                always_h = int((grp["hazard_priority_status"] == "always_top10").sum())
                entry["always_top10_hazard_cells"] = always_h
                entry["always_top10_hazard_share_pct"] = round(100.0 * always_h / max(len(grp), 1), 2)
            if "lisa_ucvi_hh" in grp.columns:
                entry["lisa_hh_cells"] = int(grp["lisa_ucvi_hh"].fillna(False).sum())
            rows.append(entry)
        rows.sort(key=lambda r: -r["ucvi_median"])
        return rows

    return {
        "n_modelled": n_tot,
        "by_municipality_group": _agg_group("municipality_group"),
        "by_admin_name": _agg_group("admin_name"),
    }


# -----------------------------------------------------------------------------
# End-to-end offline diagnostics runner & CLI
# -----------------------------------------------------------------------------


def run_diagnostics_pipeline(
    *,
    ucvi_config_path: str | Path = "configs/ucvi.yaml",
    scored_path: str | Path = "data/processed/ucvi_scored_h3_res8.parquet",
    pergub90_path: str | Path | None = "data/validation/dki_rw_kumuh_pergub90.geojson",
    kotaku_karawang_path: str | Path | None = "data/validation/kotaku_sk_kumuh_karawang.geojson",
    gfd_cache_path: str | Path | None = "data/validation/gfd_flood_h3_res8.parquet",
    bpbd_cache_path: str | Path | None = "data/validation/bpbd_dki_flood_h3_res8.parquet",
    output_parquet: str | Path = "data/processed/ucvi_diagnostics_h3_res8.parquet",
    diagnostics_json: str | Path = "reports/ucvi_diagnostics.json",
    pillars_simplex_csv: str | Path = "reports/ucvi_weight_simplex_pillars.csv",
    hazards_simplex_csv: str | Path = "reports/ucvi_weight_simplex_hazards.csv",
    chronic_days_threshold: float = 5.0,
) -> dict[str, Any]:
    """Runs all ADR 0007 Component 3 diagnostics offline on the strictly clipped scored table."""
    import geopandas as gpd

    ucvi_cfg = load_ucvi_config(ucvi_config_path)
    _verify_anti_leakage(ucvi_cfg)
    assert_no_inarisk_layers(
        pd.DataFrame(columns=[ind["column"] for ind in iter_ucvi_indicators(ucvi_cfg)])
    )

    df = pd.read_parquet(scored_path)
    if df.index.name != "h3_index" and "h3_index" in df.columns:
        df = df.set_index("h3_index")
    assert_no_inarisk_layers(df)

    pergub_gdf = gpd.read_file(pergub90_path) if pergub90_path and Path(pergub90_path).exists() else None
    kotaku_gdf = (
        gpd.read_file(kotaku_karawang_path)
        if kotaku_karawang_path and Path(kotaku_karawang_path).exists()
        else None
    )

    # 1. Pillar overlap & divergence (RQ1)
    pillar_overlap = compute_pillar_overlap_summary(df, top_q=0.80)

    # 2. Leave-one-out influence (RQ2 — non-causal)
    loo = compute_leave_one_out_influence(df, ucvi_cfg)

    # 3. 37-point interior simplex priority persistence + equity stability sweep (RQ2 & RQ3)
    simplex_cfg = ucvi_cfg["composite"].get("weight_simplex", {})
    pillars_csv_df, hazards_csv_df, pers_df, simplex_summary = compute_simplex_priority_persistence(
        df,
        ucvi_cfg,
        min_weight=float(simplex_cfg.get("min_weight", 0.1)),
        step=float(simplex_cfg.get("step", 0.1)),
        top_q=float(simplex_cfg.get("no_regrets_top_q", 0.90)),
        pergub90_gdf=pergub_gdf,
        kotaku_krw_gdf=kotaku_gdf,
    )

    df_diag = df.copy()
    for col in pers_df.columns:
        df_diag[col] = pers_df[col]

    # Build external ground-truth flags for deterministic typology cross-tabulation
    ext_flags = pd.DataFrame(index=df_diag.index)
    if "pergub90_inside" in df_diag.columns:
        ext_flags["pergub90_inside"] = df_diag["pergub90_inside"]
    if "kotaku_karawang_inside" in df_diag.columns:
        ext_flags["kotaku_karawang_inside"] = df_diag["kotaku_karawang_inside"]
    if gfd_cache_path and Path(gfd_cache_path).exists():
        gfd_df = pd.read_parquet(gfd_cache_path).reindex(df_diag.index)
        if "gfd_flooded_any" in gfd_df.columns:
            ext_flags["gfd_flooded_any"] = gfd_df["gfd_flooded_any"].fillna(False).astype("boolean")
    if bpbd_cache_path and Path(bpbd_cache_path).exists():
        bpbd_df = pd.read_parquet(bpbd_cache_path).reindex(df_diag.index)
        cov_col = (
            "bpbd_in_coverage"
            if "bpbd_in_coverage" in bpbd_df.columns
            else ("bpbd_covered" if "bpbd_covered" in bpbd_df.columns else None)
        )
        if cov_col is not None:
            cov = bpbd_df[cov_col].fillna(False).astype(bool)
        elif "bpbd_flood_any" in bpbd_df.columns:
            cov = bpbd_df["bpbd_flood_any"].notna()
        else:
            cov = pd.Series(False, index=df_diag.index, dtype=bool)
        if bool(cov.any()) and "bpbd_flood_any" in bpbd_df.columns:
            bpbd_any = pd.Series(pd.NA, index=df_diag.index, dtype="boolean")
            bpbd_any.loc[cov] = bpbd_df.loc[cov, "bpbd_flood_any"].fillna(False).astype(bool)
            ext_flags["bpbd_flood_any"] = bpbd_any
            ev_col = "bpbd_event_count_max" if "bpbd_event_count_max" in bpbd_df.columns else "bpbd_event_count"
            if ev_col in bpbd_df.columns:
                bpbd_chr = pd.Series(pd.NA, index=df_diag.index, dtype="boolean")
                bpbd_chr.loc[cov] = bpbd_df.loc[cov, ev_col].fillna(0.0) >= chronic_days_threshold
                ext_flags["bpbd_chronic_5d"] = bpbd_chr

    # 4. Deterministic zero-ML hotspot typologies (RQ2)
    typ_df, typ_summary = assign_hotspot_typologies(
        df_diag,
        top_q=0.80,
        external_flags=ext_flags if not ext_flags.empty else None,
    )
    for col in typ_df.columns:
        df_diag[col] = typ_df[col]

    # 5. Post-UCVI municipal & administrative summary bridge
    muni_summary = summarize_by_municipality(df_diag)

    # Known internal anomalies summary (102 coastal fishpond / low-building cells)
    mod = df_diag[df_diag["is_modelled"].fillna(False).astype(bool)]
    coastal_low = (mod["jrc_water_occurrence"].astype(float) > 0.70) | (
        mod["residential_building_count"].astype(float) < 10
    )
    anomaly_summary = {
        "retained_coastal_or_low_building_cells": int(coastal_low.sum()),
        "jrc_gt_070_cells": int((mod["jrc_water_occurrence"].astype(float) > 0.70).sum()),
        "res_bldg_lt_10_cells": int((mod["residential_building_count"].astype(float) < 10).sum()),
        "by_admin_name": {
            str(k): int(v) for k, v in mod.loc[coastal_low, "admin_name"].value_counts().items()
        }
        if "admin_name" in mod.columns
        else {},
        "anomaly_cells_in_baseline_top10": int(
            (coastal_low & (mod["ucvi_score"] >= float(mod["ucvi_score"].quantile(0.90)))).sum()
        ),
        "anomaly_cells_in_always_top10": int(
            (coastal_low & (mod["pillar_priority_status"] == "always_top10")).sum()
        ),
    }

    payload = {
        "adr": "0007",
        "modelled_cells": int(len(mod)),
        "depok_kotaku_excluded": True,
        "inarisk_validation_excluded": True,
        "pillar_overlap": pillar_overlap,
        "leave_one_out_influence": loo,
        "simplex_priority_persistence": simplex_summary,
        "hotspot_typologies": typ_summary,
        "municipality_summary": muni_summary,
        "retained_anomaly_audit": anomaly_summary,
    }

    # Write outputs with clean LF line endings
    for csv_path, csv_df in ((pillars_simplex_csv, pillars_csv_df), (hazards_simplex_csv, hazards_csv_df)):
        p = Path(csv_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        csv_df.to_csv(p, index=False, lineterminator="\n")

    out_json = Path(diagnostics_json)
    out_json.parent.mkdir(parents=True, exist_ok=True)
    with open(out_json, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(payload, indent=2) + "\n")

    write_table_with_provenance(
        df_diag,
        output_parquet,
        {"component": "diagnostics", "adr": "0007", "modelled_cells": int(len(mod))},
    )
    logger.info(
        "Wrote diagnostics: %s, %s (%d rows), %s (%d rows), %s",
        out_json,
        pillars_simplex_csv,
        len(pillars_csv_df),
        hazards_simplex_csv,
        len(hazards_csv_df),
        output_parquet,
    )
    return payload


def run_diagnostics_cli(argv: Sequence[str] | None = None) -> dict[str, Any]:
    """CLI entry point for ADR 0007 transparent diagnostics."""
    parser = argparse.ArgumentParser(description="UCVI Transparent Zero-ML Diagnostics (ADR 0007)")
    parser.add_argument("--ucvi-config", default="configs/ucvi.yaml")
    parser.add_argument("--scored-parquet", default="data/processed/ucvi_scored_h3_res8.parquet")
    parser.add_argument("--pergub90-geojson", default="data/validation/dki_rw_kumuh_pergub90.geojson")
    parser.add_argument("--kotaku-karawang-geojson", default="data/validation/kotaku_sk_kumuh_karawang.geojson")
    parser.add_argument("--gfd-parquet", default="data/validation/gfd_flood_h3_res8.parquet")
    parser.add_argument("--bpbd-parquet", default="data/validation/bpbd_dki_flood_h3_res8.parquet")
    parser.add_argument("--output-parquet", default="data/processed/ucvi_diagnostics_h3_res8.parquet")
    parser.add_argument("--diagnostics-json", default="reports/ucvi_diagnostics.json")
    parser.add_argument("--pillars-simplex-csv", default="reports/ucvi_weight_simplex_pillars.csv")
    parser.add_argument("--hazards-simplex-csv", default="reports/ucvi_weight_simplex_hazards.csv")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    return run_diagnostics_pipeline(
        ucvi_config_path=args.ucvi_config,
        scored_path=args.scored_parquet,
        pergub90_path=args.pergub90_geojson,
        kotaku_karawang_path=args.kotaku_karawang_geojson,
        gfd_cache_path=args.gfd_parquet,
        bpbd_cache_path=args.bpbd_parquet,
        output_parquet=args.output_parquet,
        diagnostics_json=args.diagnostics_json,
        pillars_simplex_csv=args.pillars_simplex_csv,
        hazards_simplex_csv=args.hazards_simplex_csv,
    )


if __name__ == "__main__":
    run_diagnostics_cli()
