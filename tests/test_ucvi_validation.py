"""Offline unit tests for Ticket 04 observed flood validation (`ucvi/validation.py`)."""

from __future__ import annotations

import geopandas as gpd
import h3
import numpy as np
import pandas as pd
import pytest
from shapely.geometry import Polygon

from phys_living_index.ucvi.validation import (
    aggregate_bpbd_flood_to_h3,
    assert_no_inarisk_layers,
    validate_flood_hazard,
)


def _cell_polygon_wgs84(cell: str) -> Polygon:
    return Polygon([(lng, lat) for lat, lng in h3.cell_to_boundary(cell)])


def _synthetic_h3_grid(n_rings: int = 3) -> list[str]:
    center = h3.latlng_to_cell(-6.18, 106.83, 8)
    return sorted(h3.grid_disk(center, n_rings))


def test_aggregate_bpbd_flood_area_weighted_accuracy_and_dki_only_coverage():
    cells = _synthetic_h3_grid(n_rings=2)
    dki_cells = cells[:10]
    non_dki_cells = cells[10:]

    # Build two synthetic BPBD flood polygons:
    # 1) Full coverage of dki_cells[0] with TOTALH=12
    # 2) Exact half-coverage (western half in EPSG:32748) of dki_cells[1] with TOTALH=6
    poly_full = _cell_polygon_wgs84(dki_cells[0])

    hex1_proj = gpd.GeoSeries([_cell_polygon_wgs84(dki_cells[1])], crs="EPSG:4326").to_crs("EPSG:32748").iloc[0]
    minx, miny, maxx, maxy = hex1_proj.bounds
    midx = 0.5 * (minx + maxx)
    west_clip = Polygon([(minx - 10, miny - 10), (midx, miny - 10), (midx, maxy + 10), (minx - 10, maxy + 10)])
    poly_half_proj = hex1_proj.intersection(west_clip)
    poly_half_wgs84 = gpd.GeoSeries([poly_half_proj], crs="EPSG:32748").to_crs("EPSG:4326").iloc[0]

    # Add a third polygon sitting strictly over a non-DKI cell (must remain NA outside dki_cells)
    poly_outside = _cell_polygon_wgs84(non_dki_cells[0])

    bpbd_gdf = gpd.GeoDataFrame(
        {"TOTALH": [12, 6, 9], "TOTAL": [20, 10, 15]},
        geometry=[poly_full, poly_half_wgs84, poly_outside],
        crs="EPSG:4326",
    )

    out = aggregate_bpbd_flood_to_h3(cells, bpbd_gdf, dki_cells=dki_cells, utm_crs="EPSG:32748")

    # Full-coverage DKI cell
    assert bool(out.loc[dki_cells[0], "bpbd_flood_any"]) is True
    assert out.loc[dki_cells[0], "bpbd_flood_share"] == pytest.approx(1.0, abs=1e-3)
    assert out.loc[dki_cells[0], "bpbd_event_count"] == pytest.approx(12.0, abs=0.05)
    assert out.loc[dki_cells[0], "bpbd_event_count_max"] == pytest.approx(12.0)

    # Half-coverage DKI cell
    assert bool(out.loc[dki_cells[1], "bpbd_flood_any"]) is True
    assert out.loc[dki_cells[1], "bpbd_flood_share"] == pytest.approx(0.5, abs=0.02)
    assert out.loc[dki_cells[1], "bpbd_event_count"] == pytest.approx(3.0, abs=0.15)
    assert out.loc[dki_cells[1], "bpbd_event_count_max"] == pytest.approx(6.0)

    # Unflooded DKI cell
    assert bool(out.loc[dki_cells[2], "bpbd_flood_any"]) is False
    assert out.loc[dki_cells[2], "bpbd_flood_share"] == pytest.approx(0.0)
    assert out.loc[dki_cells[2], "bpbd_event_count"] == pytest.approx(0.0)

    # Non-DKI cells gracefully stay NA (distinct from zero-flood DKI)
    assert bool(out.loc[non_dki_cells[0], "bpbd_in_coverage"]) is False
    assert pd.isna(out.loc[non_dki_cells[0], "bpbd_flood_any"])
    assert pd.isna(out.loc[non_dki_cells[0], "bpbd_flood_share"])


def test_validate_flood_hazard_metrics_ranges_and_partial_bpbd_coverage():
    rng = np.random.default_rng(42)
    cells = _synthetic_h3_grid(n_rings=4)  # 61 cells
    n = len(cells)

    # Plant a strong physical flood gradient: higher water/lecz/impervious, lower hand -> flooded
    latent_risk = np.linspace(-2.0, 2.5, n)
    prob = 1.0 / (1.0 + np.exp(-2.2 * latent_risk))
    gfd_any = (latent_risk > 0.7) | (rng.random(n) < 0.05 * prob)
    gfd_frac = np.where(gfd_any, np.clip(0.1 + 0.7 * prob, 0.01, 1.0), 0.0)
    gfd_events = np.where(gfd_any, np.round(1 + 5 * prob), 0.0)

    ucvi_df = pd.DataFrame(
        {
            "is_modelled": True,
            "jrc_water_occurrence": np.clip(0.02 + 0.4 * prob + rng.normal(0, 0.03, n), 0.0, 1.0),
            "hand_mean_m": np.clip(18.0 - 15.0 * prob + rng.normal(0, 1.0, n), 0.1, 40.0),
            "lecz_share_lt5m": np.clip(prob + rng.normal(0, 0.08, n), 0.0, 1.0),
            "wc_impervious_share": np.clip(0.2 + 0.6 * prob + rng.normal(0, 0.05, n), 0.0, 1.0),
            "ucvi_sub_flood_runoff": 90.0 + 25.0 * prob + rng.normal(0, 1.5, n),
            "ucvi_hazard": 92.0 + 20.0 * prob + rng.normal(0, 2.0, n),
            "ucvi_score": 95.0 + 15.0 * prob + rng.normal(0, 2.5, n),
        },
        index=pd.Index(cells, name="h3_index"),
    )

    gfd_df = pd.DataFrame(
        {
            "gfd_flooded_any": gfd_any,
            "gfd_flood_frac": gfd_frac,
            "gfd_event_count": gfd_events,
        },
        index=ucvi_df.index,
    )

    # DKI-only BPBD covers only the first 30 cells
    dki_mask = np.arange(n) < 30
    bpbd_any = pd.Series(pd.NA, index=ucvi_df.index, dtype="boolean")
    bpbd_any.iloc[:30] = latent_risk[:30] > -0.3
    bpbd_share = np.where(dki_mask, np.where(bpbd_any.fillna(False), np.clip(0.15 + 0.5 * prob, 0, 1), 0.0), np.nan)
    bpbd_events = np.where(dki_mask, np.where(bpbd_any.fillna(False), np.round(1 + 4 * prob), 0.0), np.nan)
    bpbd_df = pd.DataFrame(
        {
            "bpbd_in_coverage": dki_mask,
            "bpbd_flood_any": bpbd_any,
            "bpbd_flood_share": bpbd_share,
            "bpbd_event_count": bpbd_events,
        },
        index=ucvi_df.index,
    )

    report = validate_flood_hazard(ucvi_df, gfd_df, bpbd_df)
    assert report["anti_circularity"]["inarisk_ingested"] is False
    assert report["benchmarks"]["gfd_regional"]["n_covered_cells"] == n
    assert report["benchmarks"]["bpbd_dki"]["n_covered_cells"] == 30

    for bench_key in ("gfd_regional", "bpbd_dki"):
        metrics = report["benchmarks"][bench_key]["metrics"]
        assert "ucvi_sub_flood_runoff" in metrics
        assert "hand_mean_m" in metrics
        for col, m in metrics.items():
            assert 0.0 <= m["pr_auc"] <= 1.0, f"{bench_key}.{col} pr_auc out of range"
            assert 0.0 <= m["roc_auc"] <= 1.0, f"{bench_key}.{col} roc_auc out of range"
            assert 0.0 <= m["brier_score"] <= 1.0, f"{bench_key}.{col} brier out of range"
            assert -1.0 <= m["spearman_rho_frac"] <= 1.0, f"{bench_key}.{col} rho out of range"
            assert m["pr_auc_lift"] > 1.0, f"{bench_key}.{col} expected lift > 1 on planted signal"

        # Composite flood sub-index should strongly detect planted flood pattern
        assert metrics["ucvi_sub_flood_runoff"]["roc_auc"] > 0.85
        # Lower HAND = higher flood risk -> positive oriented Spearman rho
        assert metrics["hand_mean_m"]["spearman_rho_frac"] > 0.5


def test_assert_no_inarisk_layers_rejects_circular_inputs():
    df_bad = pd.DataFrame({"ucvi_sub_flood_runoff": [100.0], "inaRISK_flood_index": [0.8]})
    with pytest.raises(ValueError, match="inaRISK"):
        assert_no_inarisk_layers(df_bad)

    df_ok = pd.DataFrame({"ucvi_sub_flood_runoff": [100.0], "hand_mean_m": [2.5]})
    res = assert_no_inarisk_layers(df_ok)
    assert res["inarisk_ingested"] is False
    assert res["inarisk_required"] is False


def test_upgrades_stratified_regimes_severity_tiers_and_pergub90_observed_audit():
    cells = _synthetic_h3_grid(n_rings=3)  # 37 cells
    n = len(cells)
    # First 18 cells: DKI Jakarta (9 coastal_polder_zone + 9 inland_river_zone)
    # Remaining 19 cells: Bekasi
    muni_groups = ["dki_jakarta"] * 18 + ["bekasi"] * (n - 18)
    admin_names = ["Jakarta Utara"] * 9 + ["Jakarta Selatan"] * 9 + ["Kota Bekasi"] * (n - 18)

    # Plant stronger chronic flooding in cells 9..14 (inland river zone + inside Pergub 90)
    bpbd_any = pd.Series(pd.NA, index=cells, dtype="boolean")
    bpbd_any.iloc[:18] = [
        True, True, False, False, False, False, False, False, False,  # North DKI (2/9)
        True, True, True, True, True, True, False, False, False,      # South DKI (6/9)
    ]
    bpbd_max = np.full(n, np.nan)
    bpbd_max[:18] = [6, 2, 0, 0, 0, 0, 0, 0, 0, 12, 10, 8, 7, 3, 2, 0, 0, 0]
    bpbd_share = np.full(n, np.nan)
    bpbd_share[:18] = np.where(bpbd_max[:18] > 0, np.clip(0.02 + 0.04 * bpbd_max[:18], 0, 1), 0.0)

    ucvi_df = pd.DataFrame(
        {
            "is_modelled": True,
            "municipality_group": muni_groups,
            "admin_name": admin_names,
            "elev_mean_m": [3.0] * 9 + [25.0] * 9 + [10.0] * (n - 18),
            "hand_mean_m": [1.0] * 9 + [8.0] * 9 + list(np.linspace(1.0, 20.0, n - 18)),
            "hand_p10_m": [0.5] * 9 + [0.4, 0.5, 0.6, 0.7, 0.8, 1.0, 5.0, 6.0, 7.0] + [1.0] * (n - 18),
            "lecz_share_lt5m": [0.9] * 9 + [0.0] * 9 + list(np.linspace(0.9, 0.0, n - 18)),
            "jrc_water_occurrence": [0.2] * 9 + [0.0] * 9 + list(np.linspace(0.4, 0.0, n - 18)),
            "wc_impervious_share": [0.7] * n,
            "ucvi_sub_flood_runoff": [112.0] * 9 + [102.0] * 9 + list(np.linspace(115.0, 92.0, n - 18)),
            "ucvi_score": [111, 109, 100, 99, 98, 97, 96, 95, 94, 114, 113, 112, 110, 108, 107, 99, 98, 97]
            + [100.0] * (n - 18),
        },
        index=pd.Index(cells, name="h3_index"),
    )

    gfd_df = pd.DataFrame(
        {
            "gfd_flooded_any": [True, True, True, False, False, False, False, False, False]
            + [False] * 9
            + [i < 8 for i in range(n - 18)],
            "gfd_flood_frac": [0.4, 0.3, 0.2, 0, 0, 0, 0, 0, 0]
            + [0.0] * 9
            + [0.5 if i < 8 else 0.0 for i in range(n - 18)],
            "gfd_event_count": [3, 2, 1, 0, 0, 0, 0, 0, 0]
            + [0.0] * 9
            + [2.0 if i < 8 else 0.0 for i in range(n - 18)],
        },
        index=ucvi_df.index,
    )

    bpbd_df = pd.DataFrame(
        {
            "bpbd_in_coverage": [i < 18 for i in range(n)],
            "bpbd_flood_any": bpbd_any,
            "bpbd_flood_share": bpbd_share,
            "bpbd_event_count": bpbd_max * 0.5,
            "bpbd_event_count_max": bpbd_max,
        },
        index=ucvi_df.index,
    )

    # Plant Pergub 90 polygons over the heavily flooded cells (0, 9, 10, 11, 12)
    pergub_cells = [cells[0], cells[9], cells[10], cells[11], cells[12]]
    pergub_gdf = gpd.GeoDataFrame(
        {"KAT_NUM": [2, 4, 4, 3, 2]},
        geometry=[_cell_polygon_wgs84(c) for c in pergub_cells],
        crs="EPSG:4326",
    )

    rep = validate_flood_hazard(ucvi_df, gfd_df, bpbd_df, pergub90_gdf=pergub_gdf)

    # Upgrade 1 checks: within-municipality GFD, BPBD severity tiers, BPBD regimes, cross-benchmark
    assert "bekasi" in rep["benchmarks"]["gfd_regional"]["by_municipality"]
    assert rep["benchmarks"]["gfd_regional"]["by_municipality"]["bekasi"]["metrics"]["ucvi_sub_flood_runoff"]["roc_auc"] > 0.95
    assert "chronic_ge5_days" in rep["benchmarks"]["bpbd_dki"]["severity_tiers"]
    assert "material_share_ge5pct" in rep["benchmarks"]["bpbd_dki"]["severity_tiers"]
    assert "coastal_polder_zone" in rep["benchmarks"]["bpbd_dki"]["by_regime"]
    assert "inland_river_zone" in rep["benchmarks"]["bpbd_dki"]["by_regime"]
    assert rep["benchmarks"]["bpbd_dki"]["by_regime"]["inland_river_zone"]["metrics"]["hand_p10_m"]["roc_auc"] > 0.95
    assert rep["cross_benchmark_agreement_dki"]["both_flooded_cells"] == 2

    # Upgrade 2 checks: Pergub 90 observed flood burden
    p90 = rep["pergub90_observed_flood_audit"]
    assert p90["n_inside"] == 5
    assert p90["bpbd_binary"]["any_flood"]["rate_inside"] == pytest.approx(1.0)
    assert p90["bpbd_binary"]["chronic_ge5_days"]["rate_inside"] == pytest.approx(1.0)
    assert p90["bpbd_continuous"]["bpbd_event_count_max"]["cliffs_delta"] > 0.8
    assert "severity_tier_monotonicity" in p90
