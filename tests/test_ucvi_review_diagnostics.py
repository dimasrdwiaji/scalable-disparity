"""
Offline unit tests for `ucvi/review_diagnostics.py` (Phase 1 Peer-Review Fixes):
- Global Moran's I & spatial effective-N adjustment
- Missing-LST attrition & k=6 spatial imputation sensitivity
- Collinearity VIFs, PCA effective rank & single-proxy baselines
- Variance-based effective weights summing to 100%, re-standardized tiers & hand_p10_m swap
- Within-municipality (local APBD) rankings & QA hygiene invariants
"""

from pathlib import Path

import geopandas as gpd
import h3
import numpy as np
import pandas as pd
import pytest
from shapely.geometry import Polygon

from phys_living_index.ucvi.composite import compute_ucvi_composite
from phys_living_index.ucvi.data import load_ucvi_config
from phys_living_index.ucvi.diagnostics import (
    assign_hotspot_typologies,
    compute_simplex_priority_persistence,
)
from phys_living_index.ucvi.review_diagnostics import (
    _bh_fdr,
    _effective_n_from_moran,
    _global_morans_i,
    compute_collinearity_and_beyond_density_audit,
    compute_effective_weights_and_tier_restd_check,
    compute_missing_lst_attrition_audit,
    compute_urban_matched_and_overlap_equity_audit,
    compute_within_municipality_rankings,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def _synthetic_review_df() -> tuple[pd.DataFrame, dict, gpd.GeoDataFrame, gpd.GeoDataFrame]:
    cfg = load_ucvi_config(REPO_ROOT / "configs" / "ucvi.yaml")
    c_dki = h3.latlng_to_cell(-6.18, 106.82, 8)
    c_krw = h3.latlng_to_cell(-6.31, 107.30, 8)
    dki = sorted(list(h3.grid_disk(c_dki, 3)))[:24]
    krw = sorted(list(h3.grid_disk(c_krw, 3)))[:24]
    cells = dki + krw
    n = len(cells)
    rng = np.random.default_rng(11)
    g = np.linspace(0.05, 0.95, n)

    df = pd.DataFrame(
        {
            "lst_k": 304.0 + 10.0 * g + rng.normal(0, 0.3, n),
            "dlst_local_ring_k5": -1.5 + 3.0 * g + rng.normal(0, 0.2, n),
            "jrc_water_occurrence": np.clip(0.30 * g, 0.0, 1.0),
            "hand_mean_m": 15.0 - 13.0 * g,
            "hand_p10_m": 10.0 - 9.0 * g,
            "elev_mean_m": 30.0 - 25.0 * g,
            "lecz_share_lt5m": np.where(g > 0.6, (g - 0.6) * 2.0, 0.0),
            "wc_impervious_share": np.clip(0.15 + 0.78 * g, 0.0, 1.0),
            "pm25": 24.0 + 20.0 * g,
            "res_building_density_km2": 200.0 + 3000.0 * g + rng.normal(0, 50.0, n),
            "smod_code": np.where(g > 0.35, 30, 21),
            "res_share_lt50": np.clip(0.18 + 0.60 * g, 0.0, 1.0),
            "res_nn_p25": 13.0 - 7.0 * g,
            "ndvi": 0.58 - 0.45 * g,
            "residential_building_count": (100 + 2000 * g).astype(int),
            "admin_name": ["Jakarta Utara"] * 24 + ["Kabupaten Karawang"] * 24,
            "municipality_group": ["dki_jakarta"] * 24 + ["karawang"] * 24,
            "is_urban_built_up": True,
            "is_modelled": True,
        },
        index=pd.Index(cells, name="h3_index"),
    )
    # Plant 3 missing LST coastal cells inside Jakarta Utara
    for c in dki[-3:]:
        df.loc[c, "lst_k"] = np.nan
        df.loc[c, "is_modelled"] = False

    scored = compute_ucvi_composite(df, cfg)
    _, _, pers_df, _ = compute_simplex_priority_persistence(scored, cfg)
    typ_df, _ = assign_hotspot_typologies(scored.join(pers_df))
    scored = scored.join(pers_df).join(typ_df)

    p90 = gpd.GeoDataFrame(
        {"rw_id": list(range(8))},
        geometry=[Polygon([(lng, lat) for lat, lng in h3.cell_to_boundary(c)]) for c in dki[:8]],
        crs="EPSG:4326",
    )
    krw_g = gpd.GeoDataFrame(
        {"rt_id": list(range(6))},
        geometry=[Polygon([(lng, lat) for lat, lng in h3.cell_to_boundary(c)]) for c in krw[-6:]],
        crs="EPSG:4326",
    )
    return scored, cfg, p90, krw_g


def test_review_diagnostics_modules_end_to_end():
    df, cfg, p90, krw_g = _synthetic_review_df()

    # 1. Missing-LST attrition + k=6 imputation sensitivity
    attr = compute_missing_lst_attrition_audit(df, cfg, pergub90_gdf=p90)
    assert attr["dropped_in_area_cells"] == 3
    assert attr["dropped_missing_lst_cells"] == 3
    assert attr["knn_imputation_sensitivity"]["imputed_total_cells"] == 48
    assert -1.0 <= attr["knn_imputation_sensitivity"]["spearman_rho_on_original_7719"] <= 1.0

    # 2. Collinearity & beyond density
    col = compute_collinearity_and_beyond_density_audit(df, cfg, pergub90_gdf=p90)
    assert len(col["vif_table"]) == 12
    assert 1.0 <= col["pca_effective_rank"] <= 12.0
    assert "wc_impervious_share" in col["single_proxy_baselines"]

    # 3. Effective variance weights sum cleanly to ~100%
    eff = compute_effective_weights_and_tier_restd_check(df, cfg)
    p_sum = sum(v["effective_var_share_pct"] for v in eff["pillar_effective_weights"].values())
    h_sum = sum(v["effective_var_share_pct"] for v in eff["hazard_subdomain_effective_weights"].values())
    assert p_sum == pytest.approx(100.0, abs=0.1)
    assert h_sum == pytest.approx(100.0, abs=0.1)
    assert "hand_p10_m_swap_sensitivity" in eff

    # 4. Spatial equity & urban matching
    eq = compute_urban_matched_and_overlap_equity_audit(df, p90, krw_g)
    assert "dki_pergub90_threshold_matrix" in eq
    assert "karawang_kotaku_smod30_matched" in eq
    assert "within_dki_lisa_999perms" in eq

    # 5. Within-municipality local APBD rankings
    loc = compute_within_municipality_rankings(df)
    assert len(loc["local_apbd_tiers"]) == 2
    assert "dlst_local_ring_k5_positive_pct" in loc["qa_hygiene_notes"]


def test_moran_effective_n_and_bh_fdr_invariants():
    assert _effective_n_from_moran(100, 0.0) == pytest.approx(100.0)
    assert _effective_n_from_moran(100, 0.5) == pytest.approx(100.0 * 0.5 / 1.5)
    assert _global_morans_i(np.array([5.0, 5.0, 5.0]), np.array([[0, 1], [1, 0]])) is None
    q = _bh_fdr(np.array([0.001, 0.02, 0.5]))
    assert np.all((q >= 0.0) & (q <= 1.0))
    assert q[0] <= q[1] <= q[2]
