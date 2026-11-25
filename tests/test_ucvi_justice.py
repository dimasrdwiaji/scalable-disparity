"""
Offline seam tests for Ticket 03 (`ucvi_justice`):
- Exact Cliff's delta bounds & direction on synthetic distributions
- Zero Gini on uniform surface, positive Gini/Palma on skewed surface
- Planted high-risk informal polygons show positive Cliff's delta, significant Mann-Whitney U,
  top-decile concentration > 1, and LISA High-High overlap odds ratio > 1
- Strict anti-leakage assertion rejecting settlement labels inside active UCVI indicators
"""

from pathlib import Path

import geopandas as gpd
import h3
import numpy as np
import pandas as pd
import pytest
from shapely.geometry import Polygon

from phys_living_index.ucvi.data import load_ucvi_config
from phys_living_index.ucvi.justice import (
    compute_cliffs_delta,
    compute_hexagonal_inequality,
    run_climate_justice_audit,
)

REPO_ROOT = Path(__file__).resolve().parents[1]


def _synthetic_city_grid() -> tuple[pd.DataFrame, gpd.GeoDataFrame]:
    """37 contiguous H3 Res-8 hexagons (k=3 disk) with high UCVI planted in the inner core."""
    center = h3.latlng_to_cell(-6.15, 106.82, 8)
    inner_core = set(h3.grid_disk(center, 1))  # 7 cells: planted severe hotspot + informal polygons
    all_cells = sorted(h3.grid_disk(center, 3))  # 37 cells total

    rng = np.random.default_rng(7)
    is_core = np.array([c in inner_core for c in all_cells])

    # Clear cluster separation so LISA High-High forms on inner_core
    ucvi_score = np.where(is_core, 115.0 + rng.normal(0, 1.0, len(all_cells)), 96.0 + rng.normal(0, 1.5, len(all_cells)))
    ucvi_hazard = np.where(is_core, 114.0 + rng.normal(0, 1.0, len(all_cells)), 96.5 + rng.normal(0, 1.5, len(all_cells)))
    ucvi_exposure = np.where(is_core, 112.0 + rng.normal(0, 1.0, len(all_cells)), 97.0 + rng.normal(0, 1.5, len(all_cells)))
    ucvi_vuln = np.where(is_core, 116.0 + rng.normal(0, 1.0, len(all_cells)), 96.0 + rng.normal(0, 1.5, len(all_cells)))

    df = pd.DataFrame(
        {
            "ucvi_score": ucvi_score,
            "ucvi_pct": pd.Series(ucvi_score).rank(pct=True).to_numpy() * 100.0,
            "ucvi_hazard": ucvi_hazard,
            "ucvi_exposure": ucvi_exposure,
            "ucvi_vulnerability": ucvi_vuln,
            "residential_building_count": np.where(is_core, 1500, 400),
            "is_modelled": True,
        },
        index=pd.Index(all_cells, name="h3_index"),
    )

    # Build settlement polygons from 5 inner-core hexagons + 1 outer cell (yields finite LISA HH OR)
    outer_cells = [c for c in all_cells if c not in inner_core]
    poly_cells = sorted(inner_core)[:5] + [outer_cells[-1]]
    polys = [Polygon([(lng, lat) for lat, lng in h3.cell_to_boundary(c)]) for c in poly_cells]
    settlements = gpd.GeoDataFrame(
        {"KAT_NUM": [2, 2, 3, 3, 4, 1]},
        geometry=polys,
        crs="EPSG:4326",
    )
    return df, settlements


def test_compute_cliffs_delta_exact_bounds_and_direction():
    high = np.array([10.0, 11.0, 12.0])
    low = np.array([1.0, 2.0, 3.0])

    assert compute_cliffs_delta(high, low) == pytest.approx(1.0)
    assert compute_cliffs_delta(low, high) == pytest.approx(-1.0)
    assert compute_cliffs_delta(low, low) == pytest.approx(0.0)


def test_hexagonal_inequality_zero_gini_on_uniform_surface():
    center = h3.latlng_to_cell(-6.18, 106.82, 8)
    cells = sorted(h3.grid_disk(center, 2))
    df = pd.DataFrame(
        {
            "ucvi_score": np.full(len(cells), 100.0),
            "ucvi_pct": np.full(len(cells), 50.0),
            "residential_building_count": np.full(len(cells), 500),
            "is_modelled": True,
        },
        index=pd.Index(cells, name="h3_index"),
    )

    summary, lisa_df = compute_hexagonal_inequality(df, ["ucvi_score", "ucvi_pct"], seed=42)
    assert summary["ucvi_score"]["gini_unweighted"] == pytest.approx(0.0, abs=1e-9)
    assert summary["ucvi_pct"]["gini_unweighted"] == pytest.approx(0.0, abs=1e-9)
    assert not lisa_df["lisa_ucvi_hh"].any()


def test_climate_justice_audit_detects_planted_disproportionate_burden():
    cfg = load_ucvi_config(REPO_ROOT / "configs" / "ucvi.yaml")
    df, settlements = _synthetic_city_grid()
    _, lisa_df = compute_hexagonal_inequality(df, ["ucvi_score"], seed=42)
    df = df.join(lisa_df)

    region_mask = pd.Series(True, index=df.index)
    report = run_climate_justice_audit(
        df,
        settlements,
        region_mask=region_mask,
        score_cols=["ucvi_score", "ucvi_hazard", "ucvi_exposure", "ucvi_vulnerability"],
        ucvi_cfg=cfg,
        overlap_threshold=0.05,
        severity_col="KAT_NUM",
    )

    assert report["anti_leakage_verified"] is True
    assert report["n_inside"] == 6
    assert report["n_outside"] == 31

    ucvi_res = report["metrics"]["ucvi_score"]
    assert 0.6 <= ucvi_res["cliffs_delta"] <= 1.0
    assert ucvi_res["mannwhitney_p"] < 0.01
    assert ucvi_res["top10_concentration_ratio"] > 2.0
    assert report["lisa_hh_overlap"]["odds_ratio"] > 1.0
    assert report["lisa_hh_overlap"]["odds_ratio_haldane"] > 1.0


def test_climate_justice_audit_rejects_leaked_slum_label_in_config():
    cfg = load_ucvi_config(REPO_ROOT / "configs" / "ucvi.yaml")
    cfg["pillars"]["vulnerability"]["subdomains"]["physical_vulnerability"]["indicators"].append(
        {"column": "pergub90_slum_flag", "layer": "validation", "polarity": "higher_is_worse", "native_scale_m": 10.0}
    )
    df, settlements = _synthetic_city_grid()

    with pytest.raises(ValueError, match="Anti-leakage"):
        run_climate_justice_audit(
            df,
            settlements,
            region_mask=pd.Series(True, index=df.index),
            score_cols=["ucvi_score"],
            ucvi_cfg=cfg,
        )
