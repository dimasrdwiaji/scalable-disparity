"""
Phase 1 Peer-Review Diagnostic Re-Analyses (Addressing EIC, R1, R2, R3 & DA Findings):
Runs cleanly offline on frozen cached tables under `EPSG:32748` (zero GEE, zero ML):
  1. Missing-LST / incomplete-cell attrition audit (`424` dropped in-area tiles) +
     spatial kNN thermal-imputation sensitivity check (`R1 W2`, `R2 W3`, `DA C1`)
  2. Cross-pillar collinearity (12x12 Spearman, linear VIF, PCA effective rank) +
     "beyond density" single-proxy baselines (`R1 W6`, `EIC W2`, `R2 W1`, `DA C3`)
  3. Variance-based effective weights (OECD/JRC), MPI+ vs. arithmetic/nested-mean comparison,
     re-standardized tier sensitivity, and `hand_p10_m` inland riverbank check (`R1 W1/W5`, `R3 W7`, `DA M2/M3`)
  4. Urban-matched Karawang KOTAKU (`SMOD=30`) & unified overlap-threshold matrix
     (`>0%, 1%, 5%, 10%, 25%`) for both DKI Pergub 90 and Karawang KOTAKU (`R1 W3`, `R2 W4`, `R3 W5`, `DA M1`)
  5. Spatially adjusted equity inference (`Global Moran's I`, effective-N adjusted p-values,
     within-DKI-centered LISA with `999` permutations + Benjamini-Hochberg FDR) (`R1 W3`, `DA M4`)
  6. Within-municipality (local APBD) rankings, `priority_sensitive` activating-pillar tags,
     and clean QA hygiene fixes (`positive_pct` on signed `dlst_local_ring_k5`, overlap-both count,
     consistent admin display labels) (`R3 W2/W8`, `R2 W7`, `DA m1/m2`)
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
from scipy.stats import fisher_exact, mannwhitneyu, norm, spearmanr

from ..analysis.disparity_metrics import compute_univariate_local_moran
from .composite import compute_mpi_plus, compute_ucvi_composite, generate_interior_simplex_weights
from .data import iter_ucvi_indicators, load_ucvi_config
from .justice import (
    MAINLAND_DKI_NAMES,
    _compute_polygon_overlap,
    build_h3_k1_edge_index,
    compute_cliffs_delta,
)

if TYPE_CHECKING:
    import geopandas as gpd

logger = logging.getLogger(__name__)

ADMIN_DISPLAY_MAP: dict[str, str] = {
    "Tangerang": "Kota Tangerang",
    "South Tangerang City": "Kota Tangerang Selatan",
}

STUDY_GROUPS = ("dki_jakarta", "tangerang", "bekasi", "depok", "bogor", "karawang")


def standardize_admin_display(name: str) -> str:
    return ADMIN_DISPLAY_MAP.get(str(name), str(name))


def _global_morans_i(values: np.ndarray, edge_index: np.ndarray) -> float | None:
    """Computes row-standardized Global Moran's I on directed k=1 H3 edge_index."""
    x = np.asarray(values, dtype=np.float64)
    n = x.size
    if n < 3 or edge_index.size == 0:
        return None
    mu = float(np.mean(x))
    xc = x - mu
    denom = float(np.sum(xc * xc))
    if denom <= 0.0:
        return None

    src, dst = edge_index[0], edge_index[1]
    deg = np.bincount(src, minlength=n).astype(np.float64)
    valid_deg = deg > 0.0
    if not valid_deg.any():
        return None
    w_sum = float(np.sum(valid_deg))
    lag_sum = np.bincount(src, weights=xc[dst], minlength=n)
    lag_mean = np.where(valid_deg, lag_sum / np.where(valid_deg, deg, 1.0), 0.0)
    num = float(np.sum(xc * lag_mean))
    return float((n / w_sum) * (num / denom))


def _effective_n_from_moran(n: int, moran_i: float | None) -> float:
    """Conservative lag-1 spatial effective sample size: n_eff = n * (1 - rho) / (1 + rho)."""
    if n <= 2 or moran_i is None or not np.isfinite(moran_i):
        return float(n)
    rho = float(np.clip(moran_i, 0.0, 0.995))
    return float(max(2.0, n * (1.0 - rho) / (1.0 + rho)))


def _effective_n_p_value(group_a: np.ndarray, group_b: np.ndarray, moran_i: float | None) -> dict[str, Any]:
    """Computes naive Mann-Whitney p plus conservative spatial effective-N adjusted normal p."""
    a = np.asarray(group_a, dtype=np.float64)
    b = np.asarray(group_b, dtype=np.float64)
    a = a[np.isfinite(a)]
    b = b[np.isfinite(b)]
    if a.size < 2 or b.size < 2:
        return {"naive_p": None, "eff_p": None, "n_eff_total": None, "morans_i": None}

    u_stat, naive_p = mannwhitneyu(a, b, alternative="two-sided")
    n_tot = int(a.size + b.size)
    n_eff = _effective_n_from_moran(n_tot, moran_i)
    scale = float(np.sqrt(n_eff / n_tot))

    mu_u = 0.5 * a.size * b.size
    sd_u = float(np.sqrt(a.size * b.size * (n_tot + 1.0) / 12.0))
    if sd_u <= 0.0:
        eff_p = 1.0
    else:
        z_naive = (float(u_stat) - mu_u) / sd_u
        z_eff = z_naive * scale
        eff_p = float(2.0 * norm.sf(abs(z_eff)))

    return {
        "morans_i": round(float(moran_i), 4) if moran_i is not None else None,
        "n_naive": n_tot,
        "n_eff": round(n_eff, 1),
        "naive_p": float(f"{naive_p:.3e}"),
        "eff_p": float(f"{eff_p:.3e}"),
    }


def _bh_fdr(pvals: np.ndarray) -> np.ndarray:
    """Benjamini-Hochberg false-discovery-rate adjusted q-values."""
    p = np.asarray(pvals, dtype=np.float64)
    n = p.size
    if n == 0:
        return p
    order = np.argsort(p)
    ranked = p[order]
    q = ranked * n / np.arange(1, n + 1, dtype=np.float64)
    q = np.minimum.accumulate(q[::-1])[::-1]
    out = np.empty(n, dtype=np.float64)
    out[order] = np.clip(q, 0.0, 1.0)
    return out


# -----------------------------------------------------------------------------
# 1. Missing-LST / incomplete-cell attrition & spatial-imputation sensitivity
# -----------------------------------------------------------------------------


def compute_missing_lst_attrition_audit(
    df_scored: pd.DataFrame,
    ucvi_cfg: dict[str, Any],
    *,
    gfd_df: pd.DataFrame | None = None,
    pergub90_gdf: gpd.GeoDataFrame | None = None,
    crs: str = "EPSG:32748",
) -> dict[str, Any]:
    """
    Audits all dropped incomplete urban tiles strictly inside Jabodetabek + Karawang
    (`424` tiles; `406` missing `lst_k`), quantifies coastal/elevation/Pergub 90 attrition
    bias, and runs a spatial nearest-neighbor LST imputation sensitivity check.
    """
    in_area = df_scored["municipality_group"].isin(STUDY_GROUPS)
    u_in = df_scored[df_scored["is_urban_built_up"].fillna(False).astype(bool) & in_area].copy()
    mod = u_in[u_in["is_modelled"].fillna(False).astype(bool)]
    dropped = u_in[~u_in["is_modelled"].fillna(False).astype(bool)]

    gfd_al = gfd_df.reindex(u_in.index) if gfd_df is not None else None
    p90_inside: pd.Series | None = None
    if pergub90_gdf is not None and not pergub90_gdf.empty:
        dki_idx = u_in.index[u_in["admin_name"].isin(MAINLAND_DKI_NAMES)]
        if len(dki_idx) > 0:
            ov = _compute_polygon_overlap(list(dki_idx), pergub90_gdf, crs=crs)
            p90_inside = pd.Series(pd.NA, index=u_in.index, dtype="boolean")
            p90_inside.loc[ov.index] = ov["overlap_share"] >= 0.05

    def _profile_subset(sub: pd.DataFrame) -> dict[str, Any]:
        out: dict[str, Any] = {
            "cells": int(len(sub)),
            "median_elev_m": round(float(sub["elev_mean_m"].median()), 2) if "elev_mean_m" in sub.columns and len(sub) else None,
            "lecz_nonzero_pct": round(100.0 * float((sub["lecz_share_lt5m"] > 0).mean()), 2) if "lecz_share_lt5m" in sub.columns and len(sub) else None,
            "lecz_median": round(float(sub["lecz_share_lt5m"].median()), 3) if "lecz_share_lt5m" in sub.columns and len(sub) else None,
            "jrc_nonzero_pct": round(100.0 * float((sub["jrc_water_occurrence"] > 0).mean()), 2) if "jrc_water_occurrence" in sub.columns and len(sub) else None,
            "median_ndvi": round(float(sub["ndvi"].median()), 3) if "ndvi" in sub.columns and len(sub) else None,
        }
        if gfd_al is not None and len(sub):
            gf = gfd_al.loc[sub.index, "gfd_flooded_any"].dropna()
            out["gfd_flood_pct"] = round(100.0 * float(gf.astype(bool).mean()), 2) if len(gf) else None
        if p90_inside is not None and len(sub):
            dki_sub = p90_inside.loc[sub.index].dropna()
            if len(dki_sub):
                out["dki_pergub90_n"] = int(len(dki_sub))
                out["dki_pergub90_pct"] = round(100.0 * float(dki_sub.astype(bool).mean()), 2)
        return out

    by_admin: list[dict[str, Any]] = []
    for admin, grp in u_in.groupby("admin_name", sort=True):
        dr = grp[~grp["is_modelled"].fillna(False).astype(bool)]
        miss_lst = int(grp["lst_k"].isna().sum())
        miss_dlst = int(grp["dlst_local_ring_k5"].isna().sum()) if "dlst_local_ring_k5" in grp.columns else 0
        by_admin.append(
            {
                "admin_name": str(admin),
                "display_name": standardize_admin_display(str(admin)),
                "municipality_group": str(grp["municipality_group"].iloc[0]),
                "urban_cells": int(len(grp)),
                "dropped_cells": int(len(dr)),
                "dropped_pct": round(100.0 * len(dr) / max(len(grp), 1), 2),
                "missing_lst_cells": miss_lst,
                "missing_lst_pct": round(100.0 * miss_lst / max(len(grp), 1), 2),
                "missing_dlst_cells": miss_dlst,
            }
        )
    by_admin.sort(key=lambda r: -r["dropped_pct"])

    dki_dropped = dropped[dropped["admin_name"].isin(MAINLAND_DKI_NAMES)]
    dki_kept = mod[mod["admin_name"].isin(MAINLAND_DKI_NAMES)]

    # Spatial kNN (k=6 nearest modelled H3 cells in EPSG:32748) imputation sensitivity for missing LST/indicators
    from scipy.spatial import cKDTree

    active_cols = [ind["column"] for ind in iter_ucvi_indicators(ucvi_cfg)]
    df_imp = u_in.copy()
    valid_coords = np.array(
        [h3.cell_to_latlng(str(c)) for c in mod.index],
        dtype=np.float64,
    )
    # Approximate local metric scale (km) for fast neighbor lookup inside Jabodetabek
    lat0 = float(np.mean(valid_coords[:, 0]))
    km_y = 110.574
    km_x = 111.320 * np.cos(np.radians(lat0))
    xy_mod = np.column_stack([valid_coords[:, 1] * km_x, valid_coords[:, 0] * km_y])
    tree = cKDTree(xy_mod)

    drop_coords = np.array([h3.cell_to_latlng(str(c)) for c in dropped.index], dtype=np.float64)
    xy_drop = np.column_stack([drop_coords[:, 1] * km_x, drop_coords[:, 0] * km_y]) if len(dropped) else np.empty((0, 2))
    if len(dropped):
        _, nbr_idx = tree.query(xy_drop, k=min(6, len(mod)))
        if nbr_idx.ndim == 1:
            nbr_idx = nbr_idx[:, None]
        for col in active_cols:
            miss_mask = df_imp.loc[dropped.index, col].isna()
            if bool(miss_mask.any()):
                miss_cells = df_imp.loc[dropped.index].index[miss_mask]
                pos = [dropped.index.get_loc(c) for c in miss_cells]
                mod_vals = mod[col].to_numpy(dtype=np.float64)
                df_imp.loc[miss_cells, col] = [float(np.nanmedian(mod_vals[nbr_idx[i]])) for i in pos]

    df_imp["is_modelled"] = True
    scored_imp = compute_ucvi_composite(df_imp, ucvi_cfg)
    common_idx = mod.index
    rho_imp, _ = spearmanr(mod["ucvi_score"], scored_imp.loc[common_idx, "ucvi_score"])
    top10_base = set(mod[mod["ucvi_score"] >= mod["ucvi_score"].quantile(0.90)].index)
    top10_imp_common = set(
        scored_imp.loc[common_idx][
            scored_imp.loc[common_idx, "ucvi_score"] >= scored_imp["ucvi_score"].quantile(0.90)
        ].index
    )
    top10_imp_all = set(scored_imp[scored_imp["ucvi_score"] >= scored_imp["ucvi_score"].quantile(0.90)].index)
    dropped_entering_top10 = len(top10_imp_all & set(dropped.index))
    j10_imp = len(top10_base & top10_imp_common) / max(len(top10_base | top10_imp_common), 1)

    p90_imp_delta = None
    if p90_inside is not None:
        dki_imp = scored_imp[scored_imp["admin_name"].isin(MAINLAND_DKI_NAMES)]
        in_d = p90_inside.loc[dki_imp.index].astype(bool)
        p90_imp_delta = round(
            compute_cliffs_delta(
                dki_imp.loc[in_d, "ucvi_score"].to_numpy(),
                dki_imp.loc[~in_d, "ucvi_score"].to_numpy(),
            ),
            4,
        )

    return {
        "in_area_urban_cells": int(len(u_in)),
        "kept_modelled_cells": int(len(mod)),
        "dropped_in_area_cells": int(len(dropped)),
        "dropped_missing_lst_cells": int(u_in["lst_k"].isna().sum()),
        "profile_kept_all": _profile_subset(mod),
        "profile_dropped_all": _profile_subset(dropped),
        "profile_kept_dki": _profile_subset(dki_kept),
        "profile_dropped_dki": _profile_subset(dki_dropped),
        "by_admin_name": by_admin,
        "knn_imputation_sensitivity": {
            "method": "k=6 nearest modelled H3 cell median imputation",
            "imputed_total_cells": int(len(scored_imp)),
            "spearman_rho_on_original_7719": round(float(rho_imp), 4),
            "top10_jaccard_on_original_7719": round(float(j10_imp), 4),
            "dropped_cells_entering_top10": int(dropped_entering_top10),
            "dropped_cells_entering_top10_pct": round(100.0 * dropped_entering_top10 / max(len(dropped), 1), 2),
            "dki_pergub90_cliffs_delta_imputed": p90_imp_delta,
        },
    }


# -----------------------------------------------------------------------------
# 2. Collinearity (VIF / PCA effective rank) & "beyond density" check
# -----------------------------------------------------------------------------


def compute_collinearity_and_beyond_density_audit(
    df_scored: pd.DataFrame,
    ucvi_cfg: dict[str, Any],
    *,
    pergub90_gdf: gpd.GeoDataFrame | None = None,
    crs: str = "EPSG:32748",
) -> dict[str, Any]:
    """Computes 12x12 Spearman matrix, linear VIFs, PCA effective rank, and single-proxy baselines."""
    mod = df_scored[df_scored["is_modelled"].fillna(False).astype(bool)].copy()
    ind_cols = [ind["column"] for ind in iter_ucvi_indicators(ucvi_cfg)]
    z_cols = [f"z_{c}" for c in ind_cols]
    Z = mod[z_cols].to_numpy(dtype=np.float64)
    Zc = Z - Z.mean(axis=0, keepdims=True)
    Zstd = Zc / np.where(Zc.std(axis=0, keepdims=True) > 0, Zc.std(axis=0, keepdims=True), 1.0)

    # Linear VIF via diagonal of inverse correlation matrix
    corr_lin = np.corrcoef(Zstd, rowvar=False)
    try:
        inv_corr = np.linalg.inv(corr_lin)
        vifs = np.diag(inv_corr)
    except np.linalg.LinAlgError:
        vifs = np.full(len(z_cols), np.nan)
    vif_table = [
        {"indicator": c, "vif": round(float(v), 2) if np.isfinite(v) else None}
        for c, v in sorted(zip(ind_cols, vifs, strict=True), key=lambda kv: -float(kv[1]))
    ]

    # PCA explained variance & effective rank (Shannon entropy of eigenvalues)
    eigvals = np.linalg.eigvalsh(corr_lin)[::-1]
    eigvals = np.clip(eigvals, 0.0, None)
    evr = eigvals / float(np.sum(eigvals))
    cum_evr = np.cumsum(evr)
    pos_evr = evr[evr > 1e-12]
    eff_rank = float(np.exp(-np.sum(pos_evr * np.log(pos_evr))))

    # Spearman correlations across standardized indicators & single-proxy baselines vs UCVI
    sp_df = mod[z_cols].corr(method="spearman")
    spearman_matrix_12x12 = {
        ind_cols[i]: {ind_cols[j]: round(float(sp_df.iloc[i, j]), 4) for j in range(len(ind_cols))}
        for i in range(len(ind_cols))
    }
    top_pairs = []
    for i in range(len(ind_cols)):
        for j in range(i + 1, len(ind_cols)):
            r = float(sp_df.iloc[i, j])
            if abs(r) >= 0.55:
                top_pairs.append({"pair": f"{ind_cols[i]}__vs__{ind_cols[j]}", "spearman_rho": round(r, 4)})
    top_pairs.sort(key=lambda r: -abs(r["spearman_rho"]))

    ref_top10 = set(mod[mod["ucvi_score"] >= mod["ucvi_score"].quantile(0.90)].index)
    single_proxy: dict[str, dict[str, float]] = {}
    for col in ("wc_impervious_share", "res_building_density_km2", "smod_code", "ndvi", "lst_k", "pm25"):
        sign = -1.0 if col == "ndvi" else 1.0
        s = mod[col].astype(float) * sign
        rho, _ = spearmanr(s, mod["ucvi_score"])
        t10 = set(s[s >= s.quantile(0.90)].index)
        jac = len(ref_top10 & t10) / max(len(ref_top10 | t10), 1)
        single_proxy[col] = {"spearman_vs_ucvi": round(float(rho), 4), "top10_jaccard_vs_ucvi": round(float(jac), 4)}

    # SMOD discrete tie shares
    smod_shares = {
        str(int(k)): round(100.0 * float(v), 2)
        for k, v in mod["smod_code"].value_counts(normalize=True).sort_index().items()
    }

    # "Beyond density" proof inside Mainland DKI (both Pergub 90 & formal DKI are 100% SMOD=30)
    beyond_density_dki: dict[str, Any] = {}
    if pergub90_gdf is not None and not pergub90_gdf.empty:
        dki = mod[mod["admin_name"].isin(MAINLAND_DKI_NAMES)].copy()
        ov = _compute_polygon_overlap(list(dki.index), pergub90_gdf, crs=crs)
        ins = (ov["overlap_share"] >= 0.05).to_numpy(dtype=bool)
        beyond_density_dki = {
            "dki_n_inside": int(ins.sum()),
            "dki_n_outside": int((~ins).sum()),
            "smod30_pct_inside": round(100.0 * float((dki.loc[ins, "smod_code"] == 30).mean()), 2),
            "smod30_pct_outside": round(100.0 * float((dki.loc[~ins, "smod_code"] == 30).mean()), 2),
            "median_res_bldg_inside": int(round(float(dki.loc[ins, "residential_building_count"].median()))),
            "median_res_bldg_outside": int(round(float(dki.loc[~ins, "residential_building_count"].median()))),
            "exposure_cliffs_delta": round(
                compute_cliffs_delta(
                    dki.loc[ins, "ucvi_exposure"].to_numpy(),
                    dki.loc[~ins, "ucvi_exposure"].to_numpy(),
                ),
                4,
            ),
            "vulnerability_cliffs_delta": round(
                compute_cliffs_delta(
                    dki.loc[ins, "ucvi_vulnerability"].to_numpy(),
                    dki.loc[~ins, "ucvi_vulnerability"].to_numpy(),
                ),
                4,
            ),
            "hazard_cliffs_delta": round(
                compute_cliffs_delta(
                    dki.loc[ins, "ucvi_hazard"].to_numpy(),
                    dki.loc[~ins, "ucvi_hazard"].to_numpy(),
                ),
                4,
            ),
            "density_top10_overlap_with_pergub90_pct": round(
                100.0 * float(ins[dki["res_building_density_km2"].to_numpy() >= dki["res_building_density_km2"].quantile(0.90)].mean()),
                2,
            ),
            "ucvi_top10_overlap_with_pergub90_pct": round(
                100.0 * float(ins[dki["ucvi_score"].to_numpy() >= dki["ucvi_score"].quantile(0.90)].mean()),
                2,
            ),
        }

    return {
        "vif_table": vif_table,
        "pca_explained_variance_ratio": [round(float(x), 4) for x in evr[:6]],
        "pca_cumulative_variance_ratio": [round(float(x), 4) for x in cum_evr[:6]],
        "pca_effective_rank": round(eff_rank, 2),
        "spearman_matrix_12x12": spearman_matrix_12x12,
        "high_collinearity_pairs_abs_ge_055": top_pairs,
        "smod_code_shares_pct": smod_shares,
        "single_proxy_baselines": single_proxy,
        "beyond_density_dki_proof": beyond_density_dki,
    }


# -----------------------------------------------------------------------------
# 3. Effective variance weights, MPI+ honesty, re-std tier & hand_p10_m checks
# -----------------------------------------------------------------------------


def _variance_effective_weights(mat: np.ndarray, names: Sequence[str]) -> dict[str, Any]:
    """OECD/JRC covariance-based effective variance contribution of each component to the sum."""
    cov = np.cov(mat, rowvar=False, ddof=0)
    total_var = float(np.sum(cov))
    sds = np.std(mat, axis=0, ddof=0)
    row_cov_sums = np.sum(cov, axis=1)
    shares = row_cov_sums / total_var if total_var > 0.0 else np.full(len(names), 1.0 / len(names))
    return {
        name: {
            "sd": round(float(sd), 3),
            "variance": round(float(sd * sd), 3),
            "nominal_weight_pct": round(100.0 / len(names), 2),
            "effective_var_share_pct": round(100.0 * float(sh), 2),
            "pure_var_share_pct": round(100.0 * float((sd * sd) / np.sum(sds * sds)), 2),
        }
        for name, sd, sh in zip(names, sds, shares, strict=True)
    }


def compute_effective_weights_and_tier_restd_check(
    df_scored: pd.DataFrame,
    ucvi_cfg: dict[str, Any],
    *,
    pergub90_gdf: gpd.GeoDataFrame | None = None,
    bpbd_df: pd.DataFrame | None = None,
    crs: str = "EPSG:32748",
) -> dict[str, Any]:
    """Quantifies implicit hierarchy variance weights, MPI+ vs. arithmetic/nested means, and hand_p10_m swap."""
    mod = df_scored[df_scored["is_modelled"].fillna(False).astype(bool)].copy()
    p_cols = ["ucvi_hazard", "ucvi_exposure", "ucvi_vulnerability"]
    h_cols = ["ucvi_sub_thermal", "ucvi_sub_flood_runoff", "ucvi_sub_air_quality"]

    pillar_eff = _variance_effective_weights(mod[p_cols].to_numpy(dtype=np.float64), ("hazard", "exposure", "vulnerability"))
    hazard_eff = _variance_effective_weights(mod[h_cols].to_numpy(dtype=np.float64), ("thermal", "flood_runoff", "air_quality"))
    # Explicit nested indicator counts (`1` vs `2` vs `4` inside Hazard; `7` vs `2` vs `3` across Pillars)
    pillar_ind_counts = {"hazard": 7, "exposure": 2, "vulnerability": 3}
    hazard_ind_counts = {"thermal": 2, "flood_runoff": 4, "air_quality": 1}
    for k, cnt in pillar_ind_counts.items():
        pillar_eff[k]["indicator_count"] = cnt
    for k, cnt in hazard_ind_counts.items():
        hazard_eff[k]["indicator_count"] = cnt

    # 3-tier nested arithmetic mean vs MPI+
    def _restd(s: pd.Series) -> pd.Series:
        sd = float(s.std(ddof=0))
        return 100.0 + 10.0 * (s - float(s.mean())) / (sd if sd > 0 else 1.0)

    ref = mod["ucvi_score"]
    ref_top10 = set(ref[ref >= ref.quantile(0.90)].index)

    t_arith = mod[["z_lst_k", "z_dlst_local_ring_k5"]].mean(axis=1)
    f_arith = mod[["z_jrc_water_occurrence", "z_hand_mean_m", "z_lecz_share_lt5m", "z_wc_impervious_share"]].mean(axis=1)
    a_arith = mod["z_pm25"]
    h_arith = pd.concat([t_arith, f_arith, a_arith], axis=1).mean(axis=1)
    e_arith = mod[["z_res_building_density_km2", "z_smod_code"]].mean(axis=1)
    v_arith = mod[["z_res_share_lt50", "z_res_nn_p25", "z_ndvi"]].mean(axis=1)
    nested_arith = pd.concat([h_arith, e_arith, v_arith], axis=1).mean(axis=1)
    rho_na, _ = spearmanr(ref, nested_arith)
    na_top10 = set(nested_arith[nested_arith >= nested_arith.quantile(0.90)].index)
    j10_na = len(ref_top10 & na_top10) / max(len(ref_top10 | na_top10), 1)

    # Re-standardized sub-domain & pillar MPI+ (forces exact SD=10 at every tier)
    t_rs = _restd(compute_mpi_plus(mod, ["z_lst_k", "z_dlst_local_ring_k5"]))
    f_rs = _restd(compute_mpi_plus(mod, ["z_jrc_water_occurrence", "z_hand_mean_m", "z_lecz_share_lt5m", "z_wc_impervious_share"]))
    a_rs = _restd(mod["z_pm25"])
    h_rs = _restd(compute_mpi_plus(pd.DataFrame({"t": t_rs, "f": f_rs, "a": a_rs}), ["t", "f", "a"]))
    e_rs = _restd(compute_mpi_plus(mod, ["z_res_building_density_km2", "z_smod_code"]))
    v_rs = _restd(compute_mpi_plus(mod, ["z_res_share_lt50", "z_res_nn_p25", "z_ndvi"]))
    ucvi_rs = compute_mpi_plus(pd.DataFrame({"h": h_rs, "e": e_rs, "v": v_rs}), ["h", "e", "v"])
    rho_rs, _ = spearmanr(ref, ucvi_rs)
    rs_top10 = set(ucvi_rs[ucvi_rs >= ucvi_rs.quantile(0.90)].index)
    j10_rs = len(ref_top10 & rs_top10) / max(len(ref_top10 | rs_top10), 1)

    # Swapped tiles vs simple top-level arithmetic mean
    top_arith = mod[p_cols].mean(axis=1)
    ta_top10 = set(top_arith[top_arith >= top_arith.quantile(0.90)].index)
    top_swaps = len(ref_top10 - ta_top10)
    rs_swaps = len(ref_top10 - rs_top10)

    # Check how many tiles survive 37/37 under re-standardized pillars
    weights = generate_interior_simplex_weights(0.1, 0.1, True)
    rs_df = pd.DataFrame({"ucvi_hazard": h_rs, "ucvi_exposure": e_rs, "ucvi_vulnerability": v_rs}, index=mod.index)
    rs_counts = pd.Series(0, index=mod.index, dtype=int)
    for w in weights:
        alt = compute_mpi_plus(rs_df, p_cols, weights=w)
        rs_counts += (alt >= alt.quantile(0.90)).astype(int)

    # hand_p10_m (valley-bottom river height) sensitivity check
    hand_p10_check: dict[str, Any] = {}
    if "hand_p10_m" in mod.columns:
        from .composite import normalize_percentile_mpi

        mod_hp = mod.copy()
        mod_hp["z_hand_p10_m"] = normalize_percentile_mpi(mod_hp["hand_p10_m"], higher_is_worse=False)
        f_hp = compute_mpi_plus(mod_hp, ["z_jrc_water_occurrence", "z_hand_p10_m", "z_lecz_share_lt5m", "z_wc_impervious_share"])
        h_hp = compute_mpi_plus(
            pd.DataFrame({"t": mod_hp["ucvi_sub_thermal"], "f": f_hp, "a": mod_hp["ucvi_sub_air_quality"]}),
            ["t", "f", "a"],
        )
        u_hp = compute_mpi_plus(
            pd.DataFrame({"h": h_hp, "e": mod_hp["ucvi_exposure"], "v": mod_hp["ucvi_vulnerability"]}),
            ["h", "e", "v"],
        )
        rho_hp, _ = spearmanr(ref, u_hp)
        hp_top10 = set(u_hp[u_hp >= u_hp.quantile(0.90)].index)
        entered_top10 = hp_top10 - ref_top10
        exited_top10 = ref_top10 - hp_top10
        inland_kota = {"Jakarta Selatan", "Jakarta Timur", "Jakarta Barat"}
        inland_entered = int(mod.loc[list(entered_top10), "admin_name"].isin(inland_kota).sum()) if entered_top10 and "admin_name" in mod.columns else 0
        inland_exited = int(mod.loc[list(exited_top10), "admin_name"].isin(inland_kota).sum()) if exited_top10 and "admin_name" in mod.columns else 0
        hand_p10_check = {
            "spearman_rho_vs_baseline": round(float(rho_hp), 4),
            "top10_jaccard_vs_baseline": round(len(ref_top10 & hp_top10) / max(len(ref_top10 | hp_top10), 1), 4),
            "swapped_top10_tiles": int(len(exited_top10)),
            "inland_dki_entered_top10": inland_entered,
            "inland_dki_exited_top10": inland_exited,
        }
        if pergub90_gdf is not None and not pergub90_gdf.empty and "admin_name" in mod.columns:
            dki_sub = mod[mod["admin_name"].isin(MAINLAND_DKI_NAMES)]
            if len(dki_sub):
                ov_p90 = _compute_polygon_overlap(list(dki_sub.index), pergub90_gdf, crs=crs)["overlap_share"] >= 0.05
                p90_set = set(ov_p90[ov_p90].index)
                hand_p10_check["pergub90_entered_top10"] = int(len(entered_top10 & p90_set))
                hand_p10_check["pergub90_exited_top10"] = int(len(exited_top10 & p90_set))
        if bpbd_df is not None and not bpbd_df.empty:
            bp_al = bpbd_df.reindex(mod.index)
            bp_any_set = set(bp_al[bp_al["bpbd_flood_any"].fillna(False).astype(bool)].index)
            hand_p10_check["bpbd_flooded_entered_top10"] = int(len(entered_top10 & bp_any_set))
            hand_p10_check["bpbd_flooded_exited_top10"] = int(len(exited_top10 & bp_any_set))

    # Sub-domain tie / zero-inflation summary
    tie_stats = {}
    for col in ("lecz_share_lt5m", "jrc_water_occurrence", "smod_code", "res_nn_p25"):
        s = mod[col].astype(float)
        tie_stats[col] = {
            "unique_values": int(s.nunique()),
            "exact_zero_pct": round(100.0 * float((s == 0.0).mean()), 2),
            "z_min": round(float(mod[f"z_{col}"].min()), 2),
            "z_max": round(float(mod[f"z_{col}"].max()), 2),
            "raw_max": round(float(s.max()), 3),
        }

    return {
        "pillar_effective_weights": pillar_eff,
        "hazard_subdomain_effective_weights": hazard_eff,
        "top_level_arithmetic_swapped_top10_tiles": int(top_swaps),
        "nested_3tier_arithmetic_mean": {
            "spearman_rho": round(float(rho_na), 4),
            "top10_jaccard": round(float(j10_na), 4),
            "swapped_top10_tiles": int(len(ref_top10 - na_top10)),
        },
        "restandardized_tiers_mpi_plus": {
            "spearman_rho": round(float(rho_rs), 4),
            "top10_jaccard": round(float(j10_rs), 4),
            "swapped_top10_tiles": int(rs_swaps),
            "always_top10_cells_37_weights": int((rs_counts == 37).sum()),
        },
        "hand_p10_m_swap_sensitivity": hand_p10_check,
        "zero_inflation_and_tie_stats": tie_stats,
    }


# -----------------------------------------------------------------------------
# 4. Urban-matched Karawang KOTAKU & unified overlap-threshold matrix
# -----------------------------------------------------------------------------


def compute_urban_matched_and_overlap_equity_audit(
    df_scored: pd.DataFrame,
    pergub90_gdf: gpd.GeoDataFrame,
    kotaku_krw_gdf: gpd.GeoDataFrame,
    *,
    bpbd_df: pd.DataFrame | None = None,
    crs: str = "EPSG:32748",
) -> dict[str, Any]:
    """
    Separates urbanicity from informal-settlement status in Karawang (SMOD = 30 matched control)
    and tests a unified overlap-threshold matrix (>0%, >=1%, >=5%, >=10%, >=25%) for both
    DKI Pergub 90 and Karawang KOTAKU, plus spatially adjusted effective-N p-values.
    """
    mod = df_scored[df_scored["is_modelled"].fillna(False).astype(bool)].copy()
    thresholds = (0.0, 0.01, 0.05, 0.10, 0.25)

    def _run_region(sub: pd.DataFrame, polys: gpd.GeoDataFrame, name: str) -> dict[str, Any]:
        edge_idx = build_h3_k1_edge_index(list(sub.index))
        moran_u = _global_morans_i(sub["ucvi_score"].to_numpy(dtype=np.float64), edge_idx)
        moran_h = _global_morans_i(sub["ucvi_hazard"].to_numpy(dtype=np.float64), edge_idx)
        moran_e = _global_morans_i(sub["ucvi_exposure"].to_numpy(dtype=np.float64), edge_idx)
        moran_v = _global_morans_i(sub["ucvi_vulnerability"].to_numpy(dtype=np.float64), edge_idx)
        moran_pm = _global_morans_i(sub["pm25"].to_numpy(dtype=np.float64), edge_idx)

        ov = _compute_polygon_overlap(list(sub.index), polys, crs=crs)["overlap_share"]
        bp_chr: pd.Series | None = None
        if bpbd_df is not None and name == "dki_pergub90":
            bp_al = bpbd_df.reindex(sub.index)
            ev_col = "bpbd_event_count_max" if "bpbd_event_count_max" in bp_al.columns else "bpbd_event_count"
            if ev_col in bp_al.columns:
                bp_chr = bp_al[ev_col].fillna(0.0) >= 5.0

        matrix = []
        max_ov_pct = round(100.0 * float(ov.max()), 1) if len(ov) else 0.0
        for thr in thresholds:
            ins = (ov > 0.0) if thr == 0.0 else (ov >= thr)
            n_in, n_out = int(ins.sum()), int((~ins).sum())
            thr_lbl = ">0%" if thr == 0.0 else f">={int(thr * 100)}%"
            if n_in < 3 or n_out < 3:
                matrix.append(
                    {
                        "threshold_label": thr_lbl,
                        "n_inside": n_in,
                        "n_outside": n_out,
                        "underpowered": True,
                        "note": f"underpowered (n={n_in} < 3; max overlap {max_ov_pct}%)",
                    }
                )
                continue
            a = sub.loc[ins, "ucvi_score"].to_numpy()
            b = sub.loc[~ins, "ucvi_score"].to_numpy()
            q90 = float(sub["ucvi_score"].quantile(0.90))
            conc = float((a >= q90).mean()) / max(float((sub["ucvi_score"] >= q90).mean()), 1e-9)
            eff_res = _effective_n_p_value(a, b, moran_u)
            row: dict[str, Any] = {
                "threshold_label": thr_lbl,
                "n_inside": n_in,
                "n_outside": n_out,
                "underpowered": False,
                "median_diff_ucvi": round(float(np.median(a) - np.median(b)), 3),
                "cliffs_delta_ucvi": round(compute_cliffs_delta(a, b), 4),
                "top10_conc_ratio": round(conc, 3),
                "naive_p": eff_res["naive_p"],
                "eff_p": eff_res["eff_p"],
                "n_eff": eff_res["n_eff"],
            }
            if bp_chr is not None:
                c_in = int((ins & bp_chr).sum())
                c_out = int((~ins & bp_chr).sum())
                r_in = c_in / max(n_in, 1)
                r_out = c_out / max(n_out, 1)
                _, f_p = fisher_exact([[c_in, n_in - c_in], [c_out, n_out - c_out]])
                row["bpbd_chronic_rr"] = round(r_in / r_out, 3) if r_out > 0 else None
                row["bpbd_chronic_fisher_p"] = float(f"{f_p:.3e}")
            matrix.append(row)

        return {
            "n_region": int(len(sub)),
            "morans_i": {
                "ucvi_score": round(moran_u, 4) if moran_u is not None else None,
                "hazard": round(moran_h, 4) if moran_h is not None else None,
                "exposure": round(moran_e, 4) if moran_e is not None else None,
                "vulnerability": round(moran_v, 4) if moran_v is not None else None,
                "pm25": round(moran_pm, 4) if moran_pm is not None else None,
            },
            "threshold_matrix": matrix,
        }

    dki = mod[mod["admin_name"].isin(MAINLAND_DKI_NAMES)].copy()
    krw = mod[mod["admin_name"] == "Kabupaten Karawang"].copy()
    krw_smod30 = krw[krw["smod_code"] == 30].copy()

    # Karawang SMOD=30 urban-matched pillar breakdown
    ov_krw_all = _compute_polygon_overlap(list(krw.index), kotaku_krw_gdf, crs=crs)["overlap_share"]
    ins_krw_all = ov_krw_all >= 0.01
    n_krw_in_all = max(int(ins_krw_all.sum()), 1)
    n_krw_out_all = max(int((~ins_krw_all).sum()), 1)
    ov_krw30 = _compute_polygon_overlap(list(krw_smod30.index), kotaku_krw_gdf, crs=crs)["overlap_share"]
    ins30 = ov_krw30 >= 0.01
    krw30_pillars = {}
    edge30 = build_h3_k1_edge_index(list(krw_smod30.index))
    for col in ("ucvi_score", "ucvi_hazard", "ucvi_exposure", "ucvi_vulnerability", "pm25", "lst_k", "ndvi"):
        mi = _global_morans_i(krw_smod30[col].to_numpy(dtype=np.float64), edge30)
        va = krw_smod30.loc[ins30, col].to_numpy()
        vb = krw_smod30.loc[~ins30, col].to_numpy()
        ep = _effective_n_p_value(va, vb, mi)
        krw30_pillars[col] = {
            "median_inside": round(float(np.median(va)), 3),
            "median_outside": round(float(np.median(vb)), 3),
            "median_diff": round(float(np.median(va) - np.median(vb)), 3),
            "cliffs_delta": round(compute_cliffs_delta(va, vb), 4),
            "naive_p": ep["naive_p"],
            "eff_p": ep["eff_p"],
            "n_eff": ep["n_eff"],
            "morans_i": ep["morans_i"],
        }

    # Study-wide Moran's I + within-DKI-centered LISA (999 perms + Benjamini-Hochberg FDR)
    all_edge = build_h3_k1_edge_index(list(mod.index))
    global_moran_all = {
        c: round(_global_morans_i(mod[c].to_numpy(dtype=np.float64), all_edge) or 0.0, 4)
        for c in ("ucvi_score", "ucvi_hazard", "ucvi_exposure", "ucvi_vulnerability", "pm25", "lst_k")
    }

    dki_edge = build_h3_k1_edge_index(list(dki.index))
    lisa_dki = compute_univariate_local_moran(dki["ucvi_score"].to_numpy(dtype=np.float64), dki_edge, permutations=999, seed=42)
    q_fdr = _bh_fdr(lisa_dki["p_sim"])
    ov_dki = _compute_polygon_overlap(list(dki.index), pergub90_gdf, crs=crs)["overlap_share"]
    ins_dki = (ov_dki >= 0.05).to_numpy(dtype=bool)
    hh_raw = (lisa_dki["p_sim"] < 0.05) & (lisa_dki["q"] == 1)
    hh_fdr = (q_fdr < 0.05) & (lisa_dki["q"] == 1)

    a1, b1 = int((ins_dki & hh_raw).sum()), int((ins_dki & ~hh_raw).sum())
    c1, d1 = int((~ins_dki & hh_raw).sum()), int((~ins_dki & ~hh_raw).sum())
    or_raw, p_raw = fisher_exact([[a1, b1], [c1, d1]])

    a2, b2 = int((ins_dki & hh_fdr).sum()), int((ins_dki & ~hh_fdr).sum())
    c2, d2 = int((~ins_dki & hh_fdr).sum()), int((~ins_dki & ~hh_fdr).sum())
    or_fdr, p_fdr = fisher_exact([[a2, b2], [c2, d2]])

    # Also compute primary DKI Pergub 90 & Full-Karawang KOTAKU effective-N p-values per pillar
    dki_pillar_eff = {}
    for col in ("ucvi_score", "ucvi_hazard", "ucvi_exposure", "ucvi_vulnerability"):
        mi = _global_morans_i(dki[col].to_numpy(dtype=np.float64), dki_edge)
        dki_pillar_eff[col] = _effective_n_p_value(
            dki.loc[ins_dki, col].to_numpy(),
            dki.loc[~ins_dki, col].to_numpy(),
            mi,
        )

    krw_edge = build_h3_k1_edge_index(list(krw.index))
    ins_krw_arr = ins_krw_all.to_numpy(dtype=bool)
    krw_pillar_eff = {}
    for col in ("ucvi_score", "ucvi_hazard", "ucvi_exposure", "ucvi_vulnerability"):
        mi = _global_morans_i(krw[col].to_numpy(dtype=np.float64), krw_edge)
        krw_pillar_eff[col] = _effective_n_p_value(
            krw.loc[ins_krw_arr, col].to_numpy(),
            krw.loc[~ins_krw_arr, col].to_numpy(),
            mi,
        )

    return {
        "global_morans_i_all_7719": global_moran_all,
        "dki_pergub90_threshold_matrix": _run_region(dki, pergub90_gdf, "dki_pergub90"),
        "dki_pergub90_pillar_eff_p": dki_pillar_eff,
        "karawang_kotaku_threshold_matrix": _run_region(krw, kotaku_krw_gdf, "karawang_kotaku"),
        "karawang_kotaku_pillar_eff_p": krw_pillar_eff,
        "karawang_kotaku_smod30_matched": {
            "n_inside": int(ins30.sum()),
            "n_outside": int((~ins30).sum()),
            "smod30_share_of_kotaku_pct": round(100.0 * float(ins30.sum()) / n_krw_in_all, 2),
            "smod30_share_of_controls_pct": round(100.0 * float((~ins30).sum()) / n_krw_out_all, 2),
            "metrics": krw30_pillars,
        },
        "within_dki_lisa_999perms": {
            "n_dki": int(len(dki)),
            "hh_unadjusted_p05": int(hh_raw.sum()),
            "hh_unadjusted_inside": a1,
            "hh_unadjusted_outside": c1,
            "hh_unadjusted_or": round(float(or_raw), 3) if np.isfinite(or_raw) else None,
            "hh_unadjusted_fisher_p": float(f"{p_raw:.3e}"),
            "hh_bh_fdr05": int(hh_fdr.sum()),
            "hh_bh_fdr05_inside": a2,
            "hh_bh_fdr05_outside": c2,
            "hh_bh_fdr05_or": round(float(or_fdr), 3) if np.isfinite(or_fdr) else None,
            "hh_bh_fdr05_fisher_p": float(f"{p_fdr:.3e}"),
        },
    }


# -----------------------------------------------------------------------------
# 5. Within-municipality (local APBD) rankings & activating-pillar tags
# -----------------------------------------------------------------------------


def compute_within_municipality_rankings(df_diag: pd.DataFrame) -> dict[str, Any]:
    """
    Computes within-municipality (local APBD) percentile ranks & top-10% priority tiles
    across all 6 groups so outer cities receive actionable local screening lists alongside
    the metropolitan benchmark, and tags `priority_sensitive` tiles with their activating pillar.
    """
    mod = df_diag[df_diag["is_modelled"].fillna(False).astype(bool)].copy()
    p_cols = ["ucvi_hazard", "ucvi_exposure", "ucvi_vulnerability"]
    weights = generate_interior_simplex_weights(0.1, 0.1, True)

    local_rows = []
    for m_name, grp in mod.groupby("municipality_group", sort=True):
        # Local top-10% under equal baseline + local 37-weight simplex persistence
        q90_loc = float(grp["ucvi_score"].quantile(0.90))
        counts = pd.Series(0, index=grp.index, dtype=int)
        for w in weights:
            alt = compute_mpi_plus(grp, p_cols, weights=w)
            counts += (alt >= alt.quantile(0.90)).astype(int)
        local_rows.append(
            {
                "municipality_group": str(m_name),
                "cells": int(len(grp)),
                "regional_always_top10": int((grp["pillar_priority_status"] == "always_top10").sum()) if "pillar_priority_status" in grp.columns else 0,
                "local_baseline_top10": int((grp["ucvi_score"] >= q90_loc).sum()),
                "local_always_top10_37": int((counts == 37).sum()),
                "local_mostly_top10_28_36": int(((counts >= 28) & (counts < 37)).sum()),
                "local_sensitive_1_27": int(((counts >= 1) & (counts < 28)).sum()),
            }
        )

    # Which pillar tilt activates regional `priority_sensitive` tiles (n=968)?
    activating_counts: dict[str, int] = {"hazard_heavy": 0, "exposure_heavy": 0, "vulnerability_heavy": 0, "balanced_mixed": 0}
    if "pillar_priority_status" in mod.columns:
        sens_idx = mod.index[mod["pillar_priority_status"] == "priority_sensitive"]
        if len(sens_idx) > 0:
            # Count which of the three (0.6+, ...) corners pulls each sensitive tile into top-10%
            h_alt = compute_mpi_plus(mod, p_cols, weights=(0.8, 0.1, 0.1))
            e_alt = compute_mpi_plus(mod, p_cols, weights=(0.1, 0.8, 0.1))
            v_alt = compute_mpi_plus(mod, p_cols, weights=(0.1, 0.1, 0.8))
            h_top = h_alt >= h_alt.quantile(0.90)
            e_top = e_alt >= e_alt.quantile(0.90)
            v_top = v_alt >= v_alt.quantile(0.90)
            for c in sens_idx:
                flags = (bool(h_top.loc[c]), bool(e_top.loc[c]), bool(v_top.loc[c]))
                if sum(flags) == 1:
                    if flags[0]:
                        activating_counts["hazard_heavy"] += 1
                    elif flags[1]:
                        activating_counts["exposure_heavy"] += 1
                    else:
                        activating_counts["vulnerability_heavy"] += 1
                else:
                    activating_counts["balanced_mixed"] += 1

    # Clean QA fix notes (signed dlst positive_pct, anomaly overlap_both, res_nn_p25 max)
    qa_hygiene = {
        "dlst_local_ring_k5_positive_pct": round(100.0 * float((mod["dlst_local_ring_k5"] > 0.0).mean()), 2),
        "dlst_local_ring_k5_exact_zero_pct": round(100.0 * float((mod["dlst_local_ring_k5"] == 0.0).mean()), 2),
        "anomaly_jrc_gt_070": int((mod["jrc_water_occurrence"] > 0.70).sum()),
        "anomaly_res_bldg_lt_10": int((mod["residential_building_count"] < 10).sum()),
        "anomaly_both_criteria": int(((mod["jrc_water_occurrence"] > 0.70) & (mod["residential_building_count"] < 10)).sum()),
        "anomaly_unique_total": int(((mod["jrc_water_occurrence"] > 0.70) | (mod["residential_building_count"] < 10)).sum()),
        "res_nn_p25_median_m": round(float(mod["res_nn_p25"].median()), 2),
        "res_nn_p25_p99_m": round(float(mod["res_nn_p25"].quantile(0.99)), 2),
        "res_nn_p25_max_m": round(float(mod["res_nn_p25"].max()), 2),
        "bpbd_event_count_max_unit": "maximum flooded-day count across intersecting RT polygons inside hexagon (2021-2024)",
    }

    return {
        "local_apbd_tiers": local_rows,
        "priority_sensitive_activating_corner": activating_counts,
        "qa_hygiene_notes": qa_hygiene,
    }


def compute_industrial_roof_spotcheck(
    df_diag: pd.DataFrame,
    *,
    buildings_parquet: str | Path | None = "data/interim/layers/buildings.parquet",
    per_city_top_n: int = 10,
    output_csv: str | Path | None = None,
) -> dict[str, Any]:
    """
    Reproducible 30-tile industrial/metallic-roof audit (`R10`): selects the top `per_city_top_n`
    highest-UCVI top-10% tiles in Bekasi, Tangerang, and Karawang (up to 30 tiles total),
    merges OSM non-residential wall/footprint removal diagnostics from `buildings.parquet`,
    and flags tiles with high non-residential building share (>=20%) or suspected unmasked
    large-roof thermal anomalies (mean residential roof >=150 m^2 or dLST >=+3.0 C with <300 homes).
    """
    mod = df_diag[df_diag["is_modelled"].fillna(False).astype(bool)].copy()
    q90 = float(mod["ucvi_score"].quantile(0.90))
    top_mod = mod[mod["ucvi_score"] >= q90].copy()

    bldg_extra: pd.DataFrame | None = None
    if buildings_parquet and Path(buildings_parquet).exists():
        b_df = pd.read_parquet(buildings_parquet)
        if b_df.index.name != "h3_index" and "h3_index" in b_df.columns:
            b_df = b_df.set_index("h3_index")
        keep_cols = [
            c
            for c in ("footprint_area_m2", "net_res_footprint_m2", "removed_nonres_wall_m2")
            if c in b_df.columns
        ]
        if keep_cols:
            bldg_extra = b_df[keep_cols]

    selected_parts = []
    for muni in ("bekasi", "tangerang", "karawang"):
        sub = top_mod[top_mod["municipality_group"] == muni].sort_values("ucvi_score", ascending=False).head(per_city_top_n)
        if not sub.empty:
            selected_parts.append(sub)
    if not selected_parts:
        return {"n_audited": 0, "flagged_suspected_industrial": 0, "by_municipality": {}, "tiles": []}

    sel = pd.concat(selected_parts)
    if bldg_extra is not None:
        sel = sel.join(bldg_extra, how="left")

    records = []
    for h3_id, row in sel.iterrows():
        lat, lon = h3.cell_to_latlng(str(h3_id))
        b_tot = float(row.get("building_count", np.nan))
        b_res = float(row.get("residential_building_count", np.nan))
        non_res_cnt_pct = round(100.0 * max(0.0, 1.0 - b_res / max(b_tot, 1.0)), 2) if np.isfinite(b_tot) and b_tot > 0 else 0.0
        fp_tot = float(row.get("footprint_area_m2", np.nan))
        rem_wall = float(row.get("removed_nonres_wall_m2", np.nan))
        net_res_fp = float(row.get("net_res_footprint_m2", np.nan))
        mean_res_fp = round(net_res_fp / max(b_res, 1.0), 1) if (np.isfinite(net_res_fp) and np.isfinite(b_res) and b_res > 0) else None
        osm_removed_area_pct = round(100.0 * rem_wall / max(fp_tot, 1.0), 2) if (np.isfinite(rem_wall) and np.isfinite(fp_tot) and fp_tot > 0) else None
        lst_c = round(float(row["lst_k"]) - 273.15, 2)
        dlst = round(float(row["dlst_local_ring_k5"]), 2)
        ndvi = round(float(row["ndvi"]), 3)
        res_lt50 = round(100.0 * float(row["res_share_lt50"]), 1)

        flag_reasons = []
        if non_res_cnt_pct >= 20.0:
            flag_reasons.append("high_osm_nonres_count")
        if osm_removed_area_pct is not None and osm_removed_area_pct >= 20.0:
            flag_reasons.append("high_osm_nonres_area")
        if mean_res_fp is not None and mean_res_fp >= 150.0:
            flag_reasons.append("large_mean_roof_ge150m2")
        if dlst >= 3.0 and (np.isfinite(b_res) and b_res < 300):
            flag_reasons.append("hot_sparse_residential_outlier")

        records.append(
            {
                "h3_index": str(h3_id),
                "municipality_group": str(row["municipality_group"]),
                "admin_display": standardize_admin_display(str(row.get("admin_name", ""))),
                "lat": round(float(lat), 5),
                "lon": round(float(lon), 5),
                "ucvi_score": round(float(row["ucvi_score"]), 2),
                "hotspot_typology": str(row.get("hotspot_typology", "")),
                "lst_c": lst_c,
                "dlst_c": dlst,
                "ndvi": ndvi,
                "res_buildings": int(round(b_res)) if np.isfinite(b_res) else None,
                "nonres_count_pct": non_res_cnt_pct,
                "osm_removed_area_pct": osm_removed_area_pct,
                "mean_res_roof_m2": mean_res_fp,
                "small_roof_lt50_pct": res_lt50,
                "suspected_industrial_roof_flag": bool(len(flag_reasons) > 0),
                "flag_reasons": ";".join(flag_reasons) if flag_reasons else "none",
            }
        )

    rec_df = pd.DataFrame(records)
    if output_csv is not None:
        out_p = Path(output_csv)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        rec_df.to_csv(out_p, index=False, lineterminator="\n")

    by_muni = {}
    for mk, grp in rec_df.groupby("municipality_group"):
        by_muni[str(mk)] = {
            "n_audited": int(len(grp)),
            "n_flagged": int(grp["suspected_industrial_roof_flag"].sum()),
            "median_res_buildings": int(round(float(grp["res_buildings"].median()))),
            "median_lst_c": round(float(grp["lst_c"].median()), 2),
            "median_mean_roof_m2": round(float(grp["mean_res_roof_m2"].dropna().median()), 1)
            if grp["mean_res_roof_m2"].notna().any()
            else None,
        }

    return {
        "n_audited": int(len(rec_df)),
        "flagged_suspected_industrial": int(rec_df["suspected_industrial_roof_flag"].sum()),
        "flagged_share_pct": round(100.0 * float(rec_df["suspected_industrial_roof_flag"].mean()), 1),
        "by_municipality": by_muni,
        "spotcheck_csv": str(output_csv) if output_csv is not None else None,
        "tiles": records,
    }


def run_review_diagnostics_pipeline(
    *,
    ucvi_config_path: str | Path = "configs/ucvi.yaml",
    diagnostics_parquet: str | Path = "data/processed/ucvi_diagnostics_h3_res8.parquet",
    pergub90_path: str | Path = "data/validation/dki_rw_kumuh_pergub90.geojson",
    kotaku_karawang_path: str | Path = "data/validation/kotaku_sk_kumuh_karawang.geojson",
    gfd_parquet: str | Path = "data/validation/gfd_flood_h3_res8.parquet",
    bpbd_parquet: str | Path = "data/validation/bpbd_dki_flood_h3_res8.parquet",
    buildings_parquet: str | Path | None = "data/interim/layers/buildings.parquet",
    spotcheck_csv: str | Path | None = "reports/ucvi_industrial_roof_spotcheck_30tiles.csv",
    output_json: str | Path = "reports/ucvi_review_fixes.json",
) -> dict[str, Any]:
    """Runs all Phase 1 review-fix diagnostic re-analyses offline and writes LF JSON report."""
    import geopandas as gpd

    ucvi_cfg = load_ucvi_config(ucvi_config_path)
    df = pd.read_parquet(diagnostics_parquet)
    if df.index.name != "h3_index" and "h3_index" in df.columns:
        df = df.set_index("h3_index")

    p90 = gpd.read_file(pergub90_path) if Path(pergub90_path).exists() else None
    krw = gpd.read_file(kotaku_karawang_path) if Path(kotaku_karawang_path).exists() else None
    gfd_df = pd.read_parquet(gfd_parquet) if Path(gfd_parquet).exists() else None
    if gfd_df is not None and gfd_df.index.name != "h3_index" and "h3_index" in gfd_df.columns:
        gfd_df = gfd_df.set_index("h3_index")
    bpbd_df = pd.read_parquet(bpbd_parquet) if Path(bpbd_parquet).exists() else None
    if bpbd_df is not None and bpbd_df.index.name != "h3_index" and "h3_index" in bpbd_df.columns:
        bpbd_df = bpbd_df.set_index("h3_index")

    crs = str(ucvi_cfg["spatial"].get("utm_crs", "EPSG:32748"))
    payload = {
        "adr": "0007-review-fixes",
        "missing_lst_attrition": compute_missing_lst_attrition_audit(
            df, ucvi_cfg, gfd_df=gfd_df, pergub90_gdf=p90, crs=crs
        ),
        "collinearity_and_beyond_density": compute_collinearity_and_beyond_density_audit(
            df, ucvi_cfg, pergub90_gdf=p90, crs=crs
        ),
        "effective_weights_and_tier_restd": compute_effective_weights_and_tier_restd_check(
            df, ucvi_cfg, pergub90_gdf=p90, bpbd_df=bpbd_df, crs=crs
        ),
        "spatial_equity_and_urban_matching": compute_urban_matched_and_overlap_equity_audit(
            df, p90, krw, bpbd_df=bpbd_df, crs=crs
        )
        if (p90 is not None and krw is not None)
        else {},
        "local_apbd_and_qa_hygiene": compute_within_municipality_rankings(df),
        "industrial_roof_spotcheck_30tiles": compute_industrial_roof_spotcheck(
            df,
            buildings_parquet=buildings_parquet,
            output_csv=spotcheck_csv,
        ),
    }

    out = Path(output_json)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(payload, indent=2, allow_nan=False) + "\n")
    logger.info("Wrote review-fix diagnostics -> %s", out)
    return payload


def run_review_diagnostics_cli(argv: Sequence[str] | None = None) -> dict[str, Any]:
    parser = argparse.ArgumentParser(description="Run UCVI Phase 1 peer-review diagnostic re-analyses")
    parser.add_argument("--ucvi-config", default="configs/ucvi.yaml")
    parser.add_argument("--diagnostics-parquet", default="data/processed/ucvi_diagnostics_h3_res8.parquet")
    parser.add_argument("--output-json", default="reports/ucvi_review_fixes.json")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    return run_review_diagnostics_pipeline(
        ucvi_config_path=args.ucvi_config,
        diagnostics_parquet=args.diagnostics_parquet,
        output_json=args.output_json,
    )


if __name__ == "__main__":
    run_review_diagnostics_cli()
