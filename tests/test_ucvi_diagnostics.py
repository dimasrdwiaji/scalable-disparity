"""
Offline unit tests for ADR 0007 Component 3 (`ucvi/diagnostics.py`):
- Pillar overlap & divergence summary (Spearman, top-20% Venn, municipal prevalence)
- Leave-one-out (LOO) influence across 12 indicators, 3 hazard subdomains, and 3 pillars
  (explicitly handling single-indicator `pm25` subdomain & tagged `index_sensitivity_not_causation`)
- Exact 37-point interior simplex priority persistence (`always_top10` vs. `priority_sensitive`),
  exact `(1/3, 1/3, 1/3)` match to baseline `ucvi_score`, and held-out Pergub 90 / KOTAKU
  disparity stability sweep across all 37 weights
- Deterministic zero-ML hotspot typologies (100% coverage, zero missing labels) & municipality summary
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
    LOO_INTERPRETATION_TAG,
    _recompute_ucvi_from_z,
    assign_hotspot_typologies,
    compute_leave_one_out_influence,
    compute_pillar_overlap_summary,
    compute_simplex_priority_persistence,
    run_diagnostics_pipeline,
    summarize_by_municipality,
)
from phys_living_index.ucvi.justice import MAINLAND_DKI_NAMES, run_climate_justice_audit

REPO_ROOT = Path(__file__).resolve().parents[1]


def _synthetic_scored_ucvi() -> tuple[pd.DataFrame, dict, gpd.GeoDataFrame, gpd.GeoDataFrame]:
    """42 synthetic H3 Res-8 cells split across Jakarta Pusat (21) and Kabupaten Karawang (21)."""
    cfg = load_ucvi_config(REPO_ROOT / "configs" / "ucvi.yaml")
    c_dki = h3.latlng_to_cell(-6.18, 106.82, 8)
    c_krw = h3.latlng_to_cell(-6.31, 107.30, 8)
    dki_cells = sorted(list(h3.grid_disk(c_dki, 3)))[:21]
    krw_cells = sorted(list(h3.grid_disk(c_krw, 3)))[:21]
    cells = dki_cells + krw_cells
    n = len(cells)

    rng = np.random.default_rng(7)
    grad = np.linspace(0.05, 0.95, n)
    grad_e = np.roll(grad, 12)
    grad_v = np.roll(grad, 24)

    df = pd.DataFrame(
        {
            "lst_k": 304.0 + 10.0 * grad + rng.normal(0, 0.2, n),
            "dlst_local_ring_k5": -1.5 + 4.0 * grad + rng.normal(0, 0.15, n),
            "jrc_water_occurrence": np.clip(0.30 * grad, 0.0, 1.0),
            "hand_mean_m": 18.0 - 16.0 * grad,
            "lecz_share_lt5m": np.clip(grad**2, 0.0, 1.0),
            "wc_impervious_share": np.clip(0.20 + 0.70 * grad, 0.0, 1.0),
            "pm25": 25.0 + 22.0 * grad,
            "res_building_density_km2": 300.0 + 3500.0 * grad_e,
            "smod_code": np.where(grad_e > 0.35, 30, 22),
            "res_share_lt50": np.clip(0.15 + 0.70 * grad_v, 0.0, 1.0),
            "res_nn_p25": 14.0 - 10.0 * grad_v,
            "ndvi": 0.55 - 0.45 * grad_v,
            "residential_building_count": (100 + 2000 * grad_e).astype(int),
            "admin_name": ["Jakarta Pusat"] * 21 + ["Kabupaten Karawang"] * 21,
            "municipality_group": ["dki_jakarta"] * 21 + ["karawang"] * 21,
            "is_urban_built_up": [True] * (n - 2) + [False, False],
            "is_modelled": [True] * (n - 2) + [False, False],
        },
        index=pd.Index(cells, name="h3_index"),
    )

    # Plant cell 0 as extreme all-high across every indicator (must be 37/37 always_top10)
    all_high = cells[0]
    df.loc[all_high, "lst_k"] = 320.0
    df.loc[all_high, "dlst_local_ring_k5"] = 6.0
    df.loc[all_high, "jrc_water_occurrence"] = 0.90
    df.loc[all_high, "hand_mean_m"] = 0.1
    df.loc[all_high, "lecz_share_lt5m"] = 1.0
    df.loc[all_high, "wc_impervious_share"] = 0.99
    df.loc[all_high, "pm25"] = 60.0
    df.loc[all_high, "res_building_density_km2"] = 6000.0
    df.loc[all_high, "smod_code"] = 30
    df.loc[all_high, "res_share_lt50"] = 0.95
    df.loc[all_high, "res_nn_p25"] = 2.0
    df.loc[all_high, "ndvi"] = 0.02

    # Plant cell 1 as single-pillar spike (extreme hazard #1, moderate exposure & morphology deficit)
    spike = cells[1]
    df.loc[spike, "lst_k"] = 321.0
    df.loc[spike, "dlst_local_ring_k5"] = 6.5
    df.loc[spike, "jrc_water_occurrence"] = 0.95
    df.loc[spike, "hand_mean_m"] = 0.05
    df.loc[spike, "lecz_share_lt5m"] = 1.0
    df.loc[spike, "wc_impervious_share"] = 0.995
    df.loc[spike, "pm25"] = 62.0
    df.loc[spike, "res_building_density_km2"] = 1800.0
    df.loc[spike, "smod_code"] = 22
    df.loc[spike, "res_share_lt50"] = 0.40
    df.loc[spike, "res_nn_p25"] = 10.0
    df.loc[spike, "ndvi"] = 0.40

    # Plant high-risk informal settlements on 6 DKI cells (indices 2..7) and 6 Karawang cells (indices 21..26)
    dki_top = cells[2:8]
    krw_top = cells[21:27]
    for c_inf in [*dki_top, *krw_top]:
        df.loc[c_inf, "lst_k"] = 315.5
        df.loc[c_inf, "dlst_local_ring_k5"] = 3.5
        df.loc[c_inf, "jrc_water_occurrence"] = 0.45
        df.loc[c_inf, "hand_mean_m"] = 2.0
        df.loc[c_inf, "lecz_share_lt5m"] = 0.85
        df.loc[c_inf, "wc_impervious_share"] = 0.90
        df.loc[c_inf, "pm25"] = 49.0
        df.loc[c_inf, "res_building_density_km2"] = 4200.0
        df.loc[c_inf, "smod_code"] = 30
        df.loc[c_inf, "res_share_lt50"] = 0.82
        df.loc[c_inf, "res_nn_p25"] = 3.5
        df.loc[c_inf, "ndvi"] = 0.12

    scored = compute_ucvi_composite(df, cfg)

    p90_gdf = gpd.GeoDataFrame(
        {"rw_id": list(range(len(dki_top)))},
        geometry=[Polygon([(lng, lat) for lat, lng in h3.cell_to_boundary(c)]) for c in dki_top],
        crs="EPSG:4326",
    )
    krw_gdf = gpd.GeoDataFrame(
        {"rt_id": list(range(len(krw_top)))},
        geometry=[Polygon([(lng, lat) for lat, lng in h3.cell_to_boundary(c)]) for c in krw_top],
        crs="EPSG:4326",
    )
    return scored, cfg, p90_gdf, krw_gdf


def test_pillar_overlap_summary_structure_and_bounds():
    scored, _, _, _ = _synthetic_scored_ucvi()
    ov = compute_pillar_overlap_summary(scored, top_q=0.80)

    assert ov["n_modelled"] == 40
    assert ov["pillar_display_names"]["vulnerability"] == "Neighborhood Morphology and Green Buffering"
    venn = ov["pillar_top_venn_counts"]
    venn_sum = (
        venn["none"]
        + venn["only_hazard"]
        + venn["only_exposure"]
        + venn["only_vulnerability"]
        + venn["hazard_and_exposure_only"]
        + venn["hazard_and_vulnerability_only"]
        + venn["exposure_and_vulnerability_only"]
        + venn["all_three_pillars"]
    )
    assert venn_sum == 40
    assert set(ov["municipality_top_prevalence"].keys()) == {"dki_jakarta", "karawang"}
    assert "pm25" in ov["indicator_uniformity_and_spread"]


def test_leave_one_out_influence_handles_single_indicator_subdomain_and_tags_non_causal():
    scored, cfg, _, _ = _synthetic_scored_ucvi()
    loo = compute_leave_one_out_influence(scored, cfg)

    assert loo["interpretation_tag"] == LOO_INTERPRETATION_TAG
    assert len(loo["by_indicator"]) == 12
    assert len(loo["by_hazard_subdomain"]) == 3
    assert len(loo["by_pillar"]) == 3

    pm25_rows = [r for r in loo["by_indicator"] if r["dropped"] == "pm25"]
    assert len(pm25_rows) == 1
    assert pm25_rows[0]["dropped_empty_subdomain"] is True
    assert pm25_rows[0]["interpretation_tag"] == LOO_INTERPRETATION_TAG
    assert -1.0 <= pm25_rows[0]["spearman_rho"] <= 1.0
    assert 0.0 <= pm25_rows[0]["top10_jaccard"] <= 1.0

    for row in [*loo["by_indicator"], *loo["by_hazard_subdomain"], *loo["by_pillar"]]:
        assert row["interpretation_tag"] == LOO_INTERPRETATION_TAG
        assert 0.0 <= row["top10_jaccard"] <= 1.0
        assert 0.0 <= row["top20_jaccard"] <= 1.0
        assert row["median_abs_rank_shift"] >= 0.0


def test_simplex_priority_persistence_37_rows_planted_cells_and_equity_sweep():
    scored, cfg, p90_gdf, krw_gdf = _synthetic_scored_ucvi()
    pillars_df, hazards_df, cell_df, summary = compute_simplex_priority_persistence(
        scored,
        cfg,
        min_weight=0.1,
        step=0.1,
        top_q=0.90,
        pergub90_gdf=p90_gdf,
        kotaku_krw_gdf=krw_gdf,
    )

    assert len(pillars_df) == 37
    assert len(hazards_df) == 37
    assert int(pillars_df["is_exact_equal"].sum()) == 1
    assert int(hazards_df["is_exact_equal"].sum()) == 1
    assert float(pillars_df.loc[pillars_df["is_exact_equal"], "max_abs_diff_vs_baseline"].iloc[0]) < 1e-9
    assert float(hazards_df.loc[hazards_df["is_exact_equal"], "max_abs_diff_vs_baseline"].iloc[0]) < 1e-9

    # Planted all-high cell must stay top-10% across all 37/37 pillar and hazard weights
    all_high = scored.index[0]
    spike = scored.index[1]
    assert cell_df.loc[all_high, "pillar_top10_count"] == 37
    assert cell_df.loc[all_high, "pillar_priority_status"] == "always_top10"
    assert cell_df.loc[all_high, "hazard_top10_count"] == 37
    assert cell_df.loc[all_high, "hazard_priority_status"] == "always_top10"

    # Single-pillar spike enters top-10% only under heavy hazard tilt -> priority_sensitive
    assert cell_df.loc[spike, "pillar_priority_status"] == "priority_sensitive"
    assert 1 <= int(cell_df.loc[spike, "pillar_top10_count"]) < 28

    # Equity disparity stability sweep across all 37 pillar weights
    p_eq = summary["pillars"]["equity_disparity_stability"]
    assert p_eq["dki_pergub90"]["evaluated"] is True
    assert p_eq["dki_pergub90"]["n_weights"] == 37
    assert p_eq["dki_pergub90"]["cliffs_delta_min"] <= p_eq["dki_pergub90"]["cliffs_delta_median"] <= p_eq["dki_pergub90"]["cliffs_delta_max"]
    assert p_eq["dki_pergub90"]["all_weights_positive_delta"] is True

    assert p_eq["karawang_kotaku"]["evaluated"] is True
    assert p_eq["karawang_kotaku"]["n_weights"] == 37
    assert p_eq["karawang_kotaku"]["all_weights_positive_delta"] is True


def test_deterministic_typologies_100pct_coverage_and_municipality_summary():
    scored, cfg, p90_gdf, krw_gdf = _synthetic_scored_ucvi()
    _, _, pers_df, _ = compute_simplex_priority_persistence(
        scored, cfg, pergub90_gdf=p90_gdf, kotaku_krw_gdf=krw_gdf
    )
    df_diag = scored.join(pers_df)

    typ_df, typ_summary = assign_hotspot_typologies(
        df_diag,
        top_q=0.80,
        external_flags=df_diag[["pergub90_inside", "kotaku_karawang_inside"]],
    )
    mod_idx = df_diag.index[df_diag["is_modelled"]]
    non_mod_idx = df_diag.index[~df_diag["is_modelled"]]

    assert typ_df.loc[mod_idx, "hotspot_typology"].notna().all()
    assert typ_df.loc[non_mod_idx, "hotspot_typology"].isna().all()
    assert typ_summary["method"] == "deterministic_zero_ml"
    assert typ_summary["all_modelled"]["n_cells"] == 40
    assert sum(r["cells"] for r in typ_summary["all_modelled"]["typologies"]) == 40
    assert typ_df.loc[scored.index[0], "hotspot_typology"] == "Multi-Hazard Compound Core"

    df_diag = df_diag.join(typ_df)
    muni = summarize_by_municipality(df_diag)
    assert muni["n_modelled"] == 40
    assert len(muni["by_municipality_group"]) == 2
    assert len(muni["by_admin_name"]) == 2
    assert sum(r["cells"] for r in muni["by_municipality_group"]) == 40
    assert all(r["dominant_typology_all"] is not None for r in muni["by_municipality_group"])


def test_diagnostics_rejects_empty_modelled_frame():
    scored, cfg, _, _ = _synthetic_scored_ucvi()
    empty_mod = scored.copy()
    empty_mod["is_modelled"] = False
    with pytest.raises(ValueError):
        compute_pillar_overlap_summary(empty_mod)
    with pytest.raises(ValueError):
        compute_leave_one_out_influence(empty_mod, cfg)
    with pytest.raises(ValueError):
        compute_simplex_priority_persistence(empty_mod, cfg)
    with pytest.raises(ValueError):
        assign_hotspot_typologies(empty_mod)
    with pytest.raises(ValueError):
        summarize_by_municipality(empty_mod)


def test_recompute_from_z_parity_and_equity_parity_and_nan_safety():
    scored, cfg, p90_gdf, krw_gdf = _synthetic_scored_ucvi()
    mod = scored[scored["is_modelled"]]

    # Exact MPI+ equivalence when nothing is dropped
    recomp, dropped_empty = _recompute_ucvi_from_z(mod, cfg)
    assert dropped_empty is False
    assert float(np.max(np.abs(recomp.to_numpy() - mod["ucvi_score"].to_numpy()))) < 1e-12

    # Exact equity parity at (1/3, 1/3, 1/3) vs run_climate_justice_audit
    pillars_df, _, _, _ = compute_simplex_priority_persistence(
        scored, cfg, pergub90_gdf=p90_gdf, kotaku_krw_gdf=krw_gdf
    )
    eq_row = pillars_df[pillars_df["is_exact_equal"]].iloc[0]
    dki_audit = run_climate_justice_audit(
        scored,
        p90_gdf,
        region_mask=scored["admin_name"].isin(MAINLAND_DKI_NAMES),
        score_cols=["ucvi_score"],
        ucvi_cfg=cfg,
        overlap_threshold=0.05,
    )
    assert float(eq_row["pergub90_cliffs_delta"]) == pytest.approx(
        dki_audit["metrics"]["ucvi_score"]["cliffs_delta"], abs=1e-4
    )
    assert float(eq_row["pergub90_top10_conc_ratio"]) == pytest.approx(
        dki_audit["metrics"]["ucvi_score"]["top10_concentration_ratio"], abs=1e-3
    )

    # NaN safety in argmax (assign_hotspot_typologies) and spearman (compute_pillar_overlap_summary)
    nan_df = scored.copy()
    nan_df.loc[scored.index[2], "ucvi_hazard"] = np.nan
    typ_nan, _ = assign_hotspot_typologies(nan_df)
    assert typ_nan.loc[scored.index[2], "dominant_pillar"] in ("exposure", "vulnerability")
    ov_nan = compute_pillar_overlap_summary(nan_df)
    assert np.isfinite(ov_nan["pairwise_spearman"]["hazard__vs__exposure"]["spearman_rho"])


def test_run_diagnostics_pipeline_populates_bpbd_in_coverage_and_blocks_inarisk(tmp_path):
    scored, _, p90_gdf, krw_gdf = _synthetic_scored_ucvi()
    scored_path = tmp_path / "scored.parquet"
    scored.to_parquet(scored_path)

    p90_path = tmp_path / "p90.geojson"
    krw_path = tmp_path / "krw.geojson"
    p90_gdf.to_file(p90_path, driver="GeoJSON")
    krw_gdf.to_file(krw_path, driver="GeoJSON")

    # Synthetic GFD & BPBD parquets matching exact validation.py schema (`bpbd_in_coverage`)
    gfd_df = pd.DataFrame(
        {"gfd_flooded_any": [i % 3 == 0 for i in range(len(scored))]},
        index=scored.index,
    )
    bpbd_df = pd.DataFrame(
        {
            "bpbd_in_coverage": [m == "dki_jakarta" for m in scored["municipality_group"]],
            "bpbd_flood_any": [i < 10 for i in range(len(scored))],
            "bpbd_event_count_max": [7.0 if i < 5 else (2.0 if i < 10 else 0.0) for i in range(len(scored))],
        },
        index=scored.index,
    )
    gfd_path = tmp_path / "gfd.parquet"
    bpbd_path = tmp_path / "bpbd.parquet"
    gfd_df.to_parquet(gfd_path)
    bpbd_df.to_parquet(bpbd_path)

    payload = run_diagnostics_pipeline(
        ucvi_config_path=REPO_ROOT / "configs" / "ucvi.yaml",
        scored_path=scored_path,
        pergub90_path=p90_path,
        kotaku_karawang_path=krw_path,
        gfd_cache_path=gfd_path,
        bpbd_cache_path=bpbd_path,
        output_parquet=tmp_path / "diag.parquet",
        diagnostics_json=tmp_path / "diag.json",
        pillars_simplex_csv=tmp_path / "pillars.csv",
        hazards_simplex_csv=tmp_path / "hazards.csv",
    )

    # Confirm BPBD flood and chronic >= 5 days cross-tabs were populated (not silently skipped)
    all_typs = payload["hotspot_typologies"]["all_modelled"]["typologies"]
    assert any("bpbd_flood_any_n" in row for row in all_typs)
    assert any("bpbd_chronic_5d_n" in row for row in all_typs)
    assert sum(row.get("bpbd_chronic_5d_n", 0) for row in all_typs) == 5

    # Anti-circularity: inaRISK column in scored table must be rejected
    bad_df = scored.copy()
    bad_df["inarisk_flood_index"] = 0.5
    bad_path = tmp_path / "bad_inarisk.parquet"
    bad_df.to_parquet(bad_path)
    with pytest.raises(ValueError, match="inaRISK"):
        run_diagnostics_pipeline(
            ucvi_config_path=REPO_ROOT / "configs" / "ucvi.yaml",
            scored_path=bad_path,
            pergub90_path=None,
            kotaku_karawang_path=None,
            gfd_cache_path=None,
            bpbd_cache_path=None,
            output_parquet=tmp_path / "bad_diag.parquet",
            diagnostics_json=tmp_path / "bad_diag.json",
            pillars_simplex_csv=tmp_path / "bad_p.csv",
            hazards_simplex_csv=tmp_path / "bad_h.csv",
        )
