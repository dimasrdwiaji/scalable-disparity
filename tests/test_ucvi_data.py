"""
Offline seam tests for Ticket 01 (`ucvi_data`):
- `configs/ucvi.yaml` validation & explicit NO2 exclusion
- Metric-CRS coastline distance (`EPSG:32748`, zero geographic-CRS warnings)
- Cache-first UCVI feature assembly on synthetic H3 Res-8 layers
- H3 Res-8 -> Res-7 parent roll-up & variance-decomposition invariants
"""

from pathlib import Path

import geopandas as gpd
import h3
import numpy as np
import pandas as pd
import pytest
from shapely.geometry import LineString

from phys_living_index.ucvi.data import (
    assemble_ucvi_features,
    assess_hex_resolution,
    compute_dist_coast_km,
    ensure_ucvi_hydro_impervious_layers,
    load_ucvi_config,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def _synthetic_res8_grid() -> list[str]:
    """Two adjacent H3 Res-7 parents expanded to 14 Res-8 children inside Jakarta."""
    center_r7 = h3.latlng_to_cell(-6.18, 106.82, 7)
    neighbor_r7 = [c for c in h3.grid_disk(center_r7, 1) if c != center_r7][0]
    cells = sorted(
        list(h3.cell_to_children(center_r7, 8)) + list(h3.cell_to_children(neighbor_r7, 8))
    )
    assert len(cells) == 14
    return cells


def _write_synthetic_layer_cache(layer_dir: Path, cells: list[str]) -> None:
    """Writes minimal realistic Parquet caches for all Ticket 01 layers + a trap no2.parquet."""
    layer_dir.mkdir(parents=True, exist_ok=True)
    idx = pd.Index(cells, name="h3_index")
    n = len(cells)

    # First 12 cells are urban built-up; cell 12 is rural SMOD=11; cell 13 has 0 res buildings
    smod = [30] * 7 + [23] * 5 + [11, 30]
    res_bldg = [120 + i * 10 for i in range(13)] + [0]

    pd.DataFrame({"smod_code": smod}, index=idx).to_parquet(layer_dir / "settlement_class.parquet")
    pd.DataFrame(
        {
            "building_count": [b + 5 for b in res_bldg],
            "residential_building_count": res_bldg,
            "res_share_lt50": np.linspace(0.15, 0.85, n),
            "res_nn_p25": np.linspace(14.0, 4.0, n),
            "building_compactness": np.full(n, 0.78),
        },
        index=idx,
    ).to_parquet(layer_dir / "buildings.parquet")

    # Known LST values (K) so local ring dLST is well-defined across the 12 urban cells
    pd.DataFrame(
        {
            "lst_k": np.linspace(305.0, 311.5, n),
            "lst_n_clear": np.full(n, 10.0),
            "lst_valid_frac": np.full(n, 0.98),
            "lst_median_doy": np.full(n, 210.0),
            "lst_tier": np.ones(n, dtype=int),
        },
        index=idx,
    ).to_parquet(layer_dir / "landsat.parquet")

    pd.DataFrame(
        {
            "ndvi": np.linspace(0.45, 0.08, n),
            "s2_n_clear": np.full(n, 12.0),
            "s2_valid_frac": np.full(n, 0.99),
            "s2_median_doy": np.full(n, 215.0),
            "s2_tier": np.ones(n, dtype=int),
        },
        index=idx,
    ).to_parquet(layer_dir / "sentinel2.parquet")

    pd.DataFrame(
        {
            "jrc_water_occurrence": np.linspace(0.0, 0.25, n),
            "jrc_water_seasonality": np.linspace(0.0, 4.0, n),
            "jrc_water_recurrence": np.linspace(0.0, 0.30, n),
        },
        index=idx,
    ).to_parquet(layer_dir / "jrc_water.parquet")

    pd.DataFrame({"pm25": np.linspace(32.0, 45.0, n)}, index=idx).to_parquet(
        layer_dir / "pm25.parquet"
    )

    # New Ticket 01 hydro-impervious layers
    pd.DataFrame(
        {
            "hand_mean_m": np.linspace(1.0, 15.0, n),
            "hand_p10_m": np.linspace(0.2, 10.0, n),
            "hand_share_lt2m": np.linspace(0.85, 0.0, n),
        },
        index=idx,
    ).to_parquet(layer_dir / "hand.parquet")

    pd.DataFrame(
        {
            "elev_mean_m": np.linspace(1.5, 40.0, n),
            "lecz_share_lt5m": np.linspace(0.95, 0.0, n),
            "dist_coast_km": np.linspace(0.5, 25.0, n),
        },
        index=idx,
    ).to_parquet(layer_dir / "lecz.parquet")

    pd.DataFrame(
        {
            "wc_impervious_share": np.linspace(0.20, 0.90, n),
            "wc_veg_share": np.linspace(0.65, 0.05, n),
            "wc_water_share": np.linspace(0.05, 0.02, n),
        },
        index=idx,
    ).to_parquet(layer_dir / "worldcover.parquet")

    # Retired NO2 file present on disk — assembly MUST ignore it
    pd.DataFrame({"no2": np.full(n, 0.0002)}, index=idx).to_parquet(layer_dir / "no2.parquet")


def test_load_ucvi_config_declares_three_pillars_and_excludes_no2():
    cfg = load_ucvi_config(REPO_ROOT / "configs" / "ucvi.yaml")

    assert cfg["spatial"]["h3_res"] == 8
    assert cfg["spatial"]["parent_res"] == 7
    assert cfg["spatial"]["utm_crs"] == "EPSG:32748"
    assert "no2" in cfg["excluded_layers"]
    assert set(cfg["pillars"].keys()) == {"hazard", "exposure", "vulnerability"}

    # Verify NO2 does not appear in any active pillar indicator
    active_cols = [
        ind["column"]
        for pillar in cfg["pillars"].values()
        for sub in pillar["subdomains"].values()
        for ind in sub["indicators"]
    ]
    assert "no2" not in active_cols
    assert "hazard_slope_share" not in active_cols
    assert "pm25" in active_cols
    assert "jrc_water_occurrence" in active_cols
    assert "hand_mean_m" in active_cols
    assert "lecz_share_lt5m" in active_cols
    assert "wc_impervious_share" in active_cols
    # Flat 1/3 Vulnerability pillar: single subdomain holding all 3 indicators
    v_subs = cfg["pillars"]["vulnerability"]["subdomains"]
    assert len(v_subs) == 1
    assert [i["column"] for i in next(iter(v_subs.values()))["indicators"]] == [
        "res_share_lt50",
        "res_nn_p25",
        "ndvi",
    ]


def test_compute_dist_coast_km_uses_metric_crs_without_geographic_warnings():
    # Two Jakarta cells: northern coastal (~-6.11, 106.82) vs inland (~-6.29, 106.82)
    north_cell = h3.latlng_to_cell(-6.11, 106.82, 8)
    south_cell = h3.latlng_to_cell(-6.29, 106.82, 8)
    # Synthetic straight east-west coastline along latitude -6.10
    coast = gpd.GeoDataFrame(
        {"name": ["jakarta_bay"]},
        geometry=[LineString([(106.4, -6.10), (107.4, -6.10)])],
        crs="EPSG:4326",
    )

    # pyproject.toml treats "Geometry is in a geographic CRS" UserWarning as an error
    dists = compute_dist_coast_km([north_cell, south_cell], coast, crs="EPSG:32748")

    assert list(dists.index) == [north_cell, south_cell]
    # ~0.01 deg latitude ~= 1.1 km; ~0.19 deg latitude ~= 21 km
    assert 0.3 < dists.loc[north_cell] < 2.5
    assert 19.0 < dists.loc[south_cell] < 23.0
    assert dists.loc[south_cell] > dists.loc[north_cell]


def test_assemble_ucvi_features_excludes_no2_and_builds_finite_modelled_table(tmp_path):
    cells = _synthetic_res8_grid()
    _write_synthetic_layer_cache(tmp_path, cells)
    cfg = load_ucvi_config(REPO_ROOT / "configs" / "ucvi.yaml")

    df, qa = assemble_ucvi_features(tmp_path, cfg, ring_k=3, min_ring_cells=5)

    assert len(df) == 14
    assert "no2" not in df.columns
    assert qa["no2_excluded"] is True
    # Cells 0..11 pass GHS-SMOD in {21,22,23,30} and residential_building_count >= 1
    assert int(df["is_urban_built_up"].sum()) == 12
    assert int(df["is_modelled"].sum()) == 12

    modelled = df[df["is_modelled"]]
    required = [
        "lst_k",
        "dlst_local_ring_k5",
        "jrc_water_occurrence",
        "hand_mean_m",
        "hand_p10_m",
        "hand_share_lt2m",
        "elev_mean_m",
        "lecz_share_lt5m",
        "dist_coast_km",
        "wc_impervious_share",
        "pm25",
        "residential_building_count",
        "res_building_density_km2",
        "smod_code",
        "res_share_lt50",
        "res_nn_p25",
        "ndvi",
    ]
    for col in required:
        assert col in modelled.columns
        assert np.isfinite(modelled[col]).all(), f"Non-finite values in {col}"


def test_assess_hex_resolution_exact_parent_rollup_and_icc_invariants(tmp_path):
    cells = _synthetic_res8_grid()
    _write_synthetic_layer_cache(tmp_path, cells)
    cfg = load_ucvi_config(REPO_ROOT / "configs" / "ucvi.yaml")
    df, _ = assemble_ucvi_features(tmp_path, cfg, ring_k=3, min_ring_cells=5)

    # Plant two exact analytical indicators on modelled cells:
    # 1. Constant within each Res-7 parent (different across the 2 parents) => ICC == 1.0, var_lost == 0.0
    # 2. Zero between-parent difference (same mean per parent, varying within) => ICC == 0.0, var_lost == 1.0
    parents = pd.Series([h3.cell_to_parent(c, 7) for c in df.index], index=df.index)
    unique_parents = sorted(parents[df["is_modelled"]].unique())
    assert len(unique_parents) == 2

    df.loc[df["is_modelled"], "pm25"] = parents[df["is_modelled"]].map(
        {unique_parents[0]: 30.0, unique_parents[1]: 50.0}
    )
    for p in unique_parents:
        p_mask = df["is_modelled"] & (parents == p)
        k = int(p_mask.sum())
        df.loc[p_mask, "ndvi"] = np.linspace(0.10, 0.50, k)

    audit = assess_hex_resolution(df, cfg)

    assert audit["res8_modelled_cells"] == 12
    assert audit["res7_parent_cells"] == 2
    assert audit["indicators"]["pm25"]["icc_between_parent"] == pytest.approx(1.0, abs=1e-6)
    assert audit["indicators"]["pm25"]["within_parent_var_lost_share"] == pytest.approx(0.0, abs=1e-6)
    assert audit["indicators"]["ndvi"]["icc_between_parent"] == pytest.approx(0.0, abs=1e-6)
    assert audit["indicators"]["ndvi"]["within_parent_var_lost_share"] == pytest.approx(1.0, abs=1e-6)
    # Scale support ratio checks: NO2 reference is documented as severely coarse vs PM2.5
    assert audit["retired_reference"]["no2"]["hexes_per_pixel_res8"] > 20.0
    assert audit["indicators"]["pm25"]["pixels_per_hex_res7"] > audit["indicators"]["pm25"]["pixels_per_hex_res8"]


def test_load_ucvi_config_rejects_no2_in_active_indicators(tmp_path):
    import yaml

    cfg = load_ucvi_config(REPO_ROOT / "configs" / "ucvi.yaml")
    cfg["pillars"]["hazard"]["subdomains"]["air_quality"]["indicators"].append(
        {"column": "no2", "layer": "no2", "polarity": "higher_is_worse", "native_scale_m": 4387.0}
    )
    bad_cfg = tmp_path / "bad_ucvi.yaml"
    bad_cfg.write_text(yaml.safe_dump(cfg), encoding="utf-8")

    with pytest.raises(ValueError, match="Excluded layers"):
        load_ucvi_config(bad_cfg)


def test_ensure_layers_raises_offline_when_cache_missing(tmp_path):
    cells = _synthetic_res8_grid()
    cfg = load_ucvi_config(REPO_ROOT / "configs" / "ucvi.yaml")

    with pytest.raises(FileNotFoundError, match="jrc_water.parquet"):
        ensure_ucvi_hydro_impervious_layers(tmp_path, cells, cfg, fetch_missing=False)
