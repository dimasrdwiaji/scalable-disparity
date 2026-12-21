"""Unit tests for Ticket 05 spatial-lag feature generator and municipality spatial block CV."""

from __future__ import annotations

import h3
import numpy as np
import pandas as pd
import pytest

from phys_living_index.ucvi.spatial_lags import (
    assert_no_raw_coordinates,
    build_spatial_lag_features,
    municipality_spatial_block_cv,
)


def _make_synthetic_h3_grid(n_rings: int = 4) -> list[str]:
    center = h3.latlng_to_cell(-6.22, 106.82, 8)
    return sorted(h3.grid_disk(center, n_rings))


def test_ring_lags_strictly_exclude_self_and_unmodelled_cells():
    center = h3.latlng_to_cell(-6.22, 106.82, 8)
    ring1 = sorted(c for c in h3.grid_ring(center, 1))
    ring2 = sorted(c for c in h3.grid_ring(center, 2))
    cells = [center] + ring1 + ring2

    # Plant an extreme value on `center` (999.0) so any self-inclusion immediately fails.
    # Also mark one ring1 cell as is_modelled=False with value 777.0 to confirm exclusion.
    vals = {center: 999.0}
    modelled = {center: True}
    for idx, c in enumerate(ring1):
        if idx == 0:
            vals[c] = 777.0
            modelled[c] = False
        else:
            vals[c] = float(10 * idx)  # 10, 20, 30, 40, 50 -> mean=30, max=50
            modelled[c] = True
    for c in ring2:
        vals[c] = 2.0
        modelled[c] = True

    df = pd.DataFrame(
        {
            "is_modelled": [modelled[c] for c in cells],
            "wc_impervious_share": [vals[c] for c in cells],
            "elev_mean_m": [10.0 for _ in cells],
        },
        index=pd.Index(cells, name="h3_index"),
    )

    feat_df, groups = build_spatial_lag_features(df, lag_cols=["wc_impervious_share"])

    assert feat_df.loc[center, "ring1_wc_impervious_share_mean"] == pytest.approx(30.0)
    assert feat_df.loc[center, "ring1_wc_impervious_share_max"] == pytest.approx(50.0)
    assert feat_df.loc[center, "ring2_wc_impervious_share_mean"] == pytest.approx(2.0)

    # Verify explicit local vs spillover metadata tags
    assert groups["wc_impervious_share"] == "local"
    assert groups["elev_mean_m"] == "local"
    assert groups["ring1_wc_impervious_share_mean"] == "spillover"
    assert groups["ring1_wc_impervious_share_max"] == "spillover"
    assert groups["ring2_wc_impervious_share_mean"] == "spillover"
    assert groups["upstream_impervious_mean"] == "spillover"
    assert groups["upstream_elev_diff_max"] == "spillover"


def test_directional_upstream_lags_strictly_ignore_downhill_and_equal_neighbors():
    center = h3.latlng_to_cell(-6.22, 106.82, 8)
    ring1 = sorted(h3.grid_ring(center, 1))
    ring2 = sorted(h3.grid_ring(center, 2))
    cells = [center] + ring1 + ring2

    # Center elevation = 10 m
    # Two uphill neighbors (z > 10):
    #   ring1[0]: z=16 (dz=+6), imp=0.80
    #   ring2[0]: z=22 (dz=+12), imp=0.40
    # Equal neighbor (z == 10): ring1[1] with imp=0.99 (must be ignored!)
    # Downhill neighbors (z < 10): all remaining with z=2, imp=1.00 (must be ignored!)
    elev = {c: 2.0 for c in cells}
    imp = {c: 1.0 for c in cells}

    elev[center] = 10.0
    imp[center] = 0.50

    elev[ring1[0]] = 16.0
    imp[ring1[0]] = 0.80

    elev[ring2[0]] = 22.0
    imp[ring2[0]] = 0.40

    elev[ring1[1]] = 10.0
    imp[ring1[1]] = 0.99

    df = pd.DataFrame(
        {
            "is_modelled": True,
            "elev_mean_m": [elev[c] for c in cells],
            "wc_impervious_share": [imp[c] for c in cells],
        },
        index=pd.Index(cells, name="h3_index"),
    )

    feat_df, _ = build_spatial_lag_features(df, lag_cols=["wc_impervious_share"])

    assert feat_df.loc[center, "upstream_neighbor_count"] == pytest.approx(2.0)
    assert feat_df.loc[center, "upstream_impervious_mean"] == pytest.approx(0.60)
    assert feat_df.loc[center, "upstream_elev_diff_max"] == pytest.approx(12.0)
    assert feat_df.loc[center, "upstream_elev_diff_mean"] == pytest.approx(9.0)

    # Highest cell (`ring2[0]` at 22 m) has zero uphill neighbors -> zero uphill flow
    assert feat_df.loc[ring2[0], "upstream_neighbor_count"] == pytest.approx(0.0)
    assert feat_df.loc[ring2[0], "upstream_impervious_mean"] == pytest.approx(0.0)
    assert feat_df.loc[ring2[0], "upstream_elev_diff_max"] == pytest.approx(0.0)


def test_raw_coordinates_are_strictly_rejected():
    center = h3.latlng_to_cell(-6.22, 106.82, 8)
    df = pd.DataFrame(
        {"is_modelled": [True], "wc_impervious_share": [0.5], "lat": [-6.22], "lon": [106.82]},
        index=pd.Index([center], name="h3_index"),
    )
    with pytest.raises(ValueError, match="Raw geographic coordinates"):
        build_spatial_lag_features(df, lag_cols=["wc_impervious_share"], local_cols=["wc_impervious_share", "lat"])

    with pytest.raises(ValueError, match="Raw geographic coordinates"):
        assert_no_raw_coordinates(["wc_impervious_share", "longitude"])


def test_municipality_spatial_block_cv_buffer_and_determinism():
    cells = _make_synthetic_h3_grid(n_rings=4)  # 61 cells
    coords = [h3.cell_to_latlng(c) for c in cells]
    lats = np.array([pt[0] for pt in coords])
    lngs = np.array([pt[1] for pt in coords])

    # Partition into 4 deterministic quadrants representing 4 municipalities
    lat_med = float(np.median(lats))
    lng_med = float(np.median(lngs))
    munis = []
    for lat, lng in coords:
        if lat >= lat_med and lng < lng_med:
            munis.append("dki_jakarta")
        elif lat >= lat_med and lng >= lng_med:
            munis.append("bekasi")
        elif lat < lat_med and lng < lng_med:
            munis.append("tangerang")
        else:
            munis.append("depok")

    df = pd.DataFrame(
        {"is_modelled": True, "municipality": munis},
        index=pd.Index(cells, name="h3_index"),
    )

    folds_a = municipality_spatial_block_cv(df, muni_col="municipality", buffer_rings=1)
    folds_b = municipality_spatial_block_cv(df, muni_col="municipality", buffer_rings=1)

    assert [f.fold_name for f in folds_a] == ["dki_jakarta", "tangerang", "bekasi", "depok"]
    assert len(folds_a) == len(folds_b)

    for fa, fb in zip(folds_a, folds_b, strict=True):
        # Deterministic across repeated calls
        np.testing.assert_array_equal(fa.train_idx, fb.train_idx)
        np.testing.assert_array_equal(fa.val_idx, fb.val_idx)

        val_cells = set(df.index[fa.val_idx])
        train_cells = set(df.index[fa.train_idx])

        # Zero overlap between train and val
        assert val_cells.isdisjoint(train_cells)

        # Zero 1-ring border hexagons in train_idx
        border_cells = set()
        for vc in val_cells:
            border_cells.update(h3.grid_disk(vc, 1))
        assert border_cells.isdisjoint(train_cells)
        assert fa.n_buffer_dropped > 0
