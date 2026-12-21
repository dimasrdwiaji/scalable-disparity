"""
Spatial-Lag Feature Matrix & Municipality-Grouped Spatial Block CV (ADR 0006, Ticket 05):
- Builds H3 Res-8 1-ring (`ring1_<col>_mean`, `ring1_<col>_max`) and 2-ring
  (`ring2_<col>_mean`) neighbor spillover features strictly excluding self (j != i)
- Builds directional hydrological upstream lags (`upstream_impervious_mean`,
  `upstream_elev_diff_max`, plus supporting upstream stats) strictly over 1-ring and
  2-ring neighbors with higher elevation (`z_j > z_i`)
- Tags every model predictor column as `"local"` vs. `"spillover"` and enforces strict
  exclusion of raw geographic coordinates `(lat, lon)` from predictors
- Implements deterministic Municipality-Grouped Spatial Block CV with configurable
  H3 k-ring border exclusion buffer (`buffer_rings=1`) to eliminate spatial leakage
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

import h3
import numpy as np
import pandas as pd

FeatureGroup = Literal["local", "spillover"]

DEFAULT_CV_MUNICIPALITIES: tuple[str, ...] = (
    "dki_jakarta",
    "tangerang",
    "bekasi",
    "depok",
    "bogor",
    "karawang",
)

FORBIDDEN_COORDINATE_COLUMNS: frozenset[str] = frozenset(
    {
        "lat",
        "lon",
        "lng",
        "latitude",
        "longitude",
        "centroid_lat",
        "centroid_lon",
        "centroid_lng",
        "x",
        "y",
        "utm_x",
        "utm_y",
        "easting",
        "northing",
    }
)


@dataclass(frozen=True)
class SpatialBlockFold:
    """Single deterministic leave-one-municipality-out fold with border exclusion buffer."""

    fold_name: str
    train_idx: np.ndarray
    val_idx: np.ndarray
    n_train: int
    n_val: int
    n_buffer_dropped: int


def assert_no_raw_coordinates(columns: Sequence[str]) -> None:
    """Raises ValueError if any raw coordinate column appears in model predictors."""
    flagged = [str(c) for c in columns if str(c).strip().lower() in FORBIDDEN_COORDINATE_COLUMNS]
    if flagged:
        raise ValueError(
            "Raw geographic coordinates are strictly prohibited in spillover GBDT predictors "
            f"(ADR 0006): {flagged}"
        )


def build_spatial_lag_features(
    df: pd.DataFrame,
    lag_cols: Sequence[str],
    *,
    local_cols: Sequence[str] | None = None,
    elev_col: str = "elev_mean_m",
    impervious_col: str = "wc_impervious_share",
    valid_mask_col: str | None = "is_modelled",
    include_upstream: bool = True,
) -> tuple[pd.DataFrame, dict[str, FeatureGroup]]:
    """
    Constructs a leak-free spatial-lag feature matrix on H3 Res-8 cells plus explicit
    `"local"` vs. `"spillover"` feature-group metadata.

    Parameters
    ----------
    df : pd.DataFrame
        Input table indexed by `h3_index` (or containing an `h3_index` column).
    lag_cols : Sequence[str]
        Columns for which 1-ring mean/max and 2-ring mean neighbor lags are computed.
    local_cols : Sequence[str] | None, optional
        Local predictor columns to include in the output matrix. Defaults to `lag_cols`
        plus `elev_col` (if present and not already included).
    elev_col : str, default "elev_mean_m"
        Surface elevation column (m) used for directional upstream elevation contrast
        `delta_z = z_j - z_i > 0`.
    impervious_col : str, default "wc_impervious_share"
        Impervious surface fraction column aggregated over strictly uphill neighbors.
    valid_mask_col : str | None, default "is_modelled"
        Boolean column restricting neighbor aggregation to valid/modelled cells. When
        `None` or absent from `df`, all cells present in `df` are treated as valid.
    include_upstream : bool, default True
        Whether to compute directional upstream (`z_j > z_i`) features.

    Returns
    -------
    tuple[pd.DataFrame, dict[str, Literal["local", "spillover"]]]
        `(feature_df, feature_groups)` indexed by `h3_index`.
    """
    work = df.set_index("h3_index") if df.index.name != "h3_index" and "h3_index" in df.columns else df
    lag_list = [str(c) for c in lag_cols]
    missing_lag = [c for c in lag_list if c not in work.columns]
    if missing_lag:
        raise KeyError(f"Missing lag columns in DataFrame: {missing_lag}")

    if local_cols is None:
        local_list = list(lag_list)
        if elev_col in work.columns and elev_col not in local_list:
            local_list.append(elev_col)
    else:
        local_list = [str(c) for c in local_cols]
        missing_local = [c for c in local_list if c not in work.columns]
        if missing_local:
            raise KeyError(f"Missing local columns in DataFrame: {missing_local}")

    assert_no_raw_coordinates(local_list)
    assert_no_raw_coordinates(lag_list)

    cells = [str(c) for c in work.index]
    n_cells = len(cells)
    cell_to_pos = {c: i for i, c in enumerate(cells)}

    if valid_mask_col is not None and valid_mask_col in work.columns:
        valid_mask = work[valid_mask_col].fillna(False).astype(bool).to_numpy()
    else:
        valid_mask = np.ones(n_cells, dtype=bool)
    valid_cell_set = {c for c, ok in zip(cells, valid_mask, strict=True) if ok}

    # Pre-extract numeric arrays for fast O(N * 18) ring lookups
    lag_arrays: dict[str, np.ndarray] = {
        col: work[col].to_numpy(dtype=np.float64) for col in lag_list
    }
    has_upstream = include_upstream and (elev_col in work.columns) and (impervious_col in work.columns)
    elev_arr = work[elev_col].to_numpy(dtype=np.float64) if elev_col in work.columns else None
    imp_arr = work[impervious_col].to_numpy(dtype=np.float64) if impervious_col in work.columns else None

    out_arrays: dict[str, np.ndarray] = {}
    feature_groups: dict[str, FeatureGroup] = {}

    for col in local_list:
        out_arrays[col] = work[col].to_numpy(dtype=np.float64)
        feature_groups[col] = "local"

    for col in lag_list:
        out_arrays[f"ring1_{col}_mean"] = np.full(n_cells, np.nan, dtype=np.float64)
        out_arrays[f"ring1_{col}_max"] = np.full(n_cells, np.nan, dtype=np.float64)
        out_arrays[f"ring2_{col}_mean"] = np.full(n_cells, np.nan, dtype=np.float64)
        feature_groups[f"ring1_{col}_mean"] = "spillover"
        feature_groups[f"ring1_{col}_max"] = "spillover"
        feature_groups[f"ring2_{col}_mean"] = "spillover"

    if has_upstream:
        out_arrays["upstream_impervious_mean"] = np.full(n_cells, np.nan, dtype=np.float64)
        out_arrays["upstream_elev_diff_max"] = np.full(n_cells, np.nan, dtype=np.float64)
        out_arrays["upstream_elev_diff_mean"] = np.full(n_cells, np.nan, dtype=np.float64)
        out_arrays["upstream_neighbor_count"] = np.full(n_cells, np.nan, dtype=np.float64)
        feature_groups["upstream_impervious_mean"] = "spillover"
        feature_groups["upstream_elev_diff_max"] = "spillover"
        feature_groups["upstream_elev_diff_mean"] = "spillover"
        feature_groups["upstream_neighbor_count"] = "spillover"

    for i, cell in enumerate(cells):
        # Strictly exclude self (j != i) and non-valid/unmodelled neighbors
        r1_pos = [
            cell_to_pos[nbr]
            for nbr in h3.grid_ring(cell, 1)
            if nbr != cell and nbr in valid_cell_set
        ]
        r2_pos = [
            cell_to_pos[nbr]
            for nbr in h3.grid_ring(cell, 2)
            if nbr != cell and nbr in valid_cell_set
        ]

        for col in lag_list:
            arr = lag_arrays[col]
            if r1_pos:
                vals1 = arr[r1_pos]
                vals1 = vals1[np.isfinite(vals1)]
                if vals1.size > 0:
                    out_arrays[f"ring1_{col}_mean"][i] = float(np.mean(vals1))
                    out_arrays[f"ring1_{col}_max"][i] = float(np.max(vals1))
            if r2_pos:
                vals2 = arr[r2_pos]
                vals2 = vals2[np.isfinite(vals2)]
                if vals2.size > 0:
                    out_arrays[f"ring2_{col}_mean"][i] = float(np.mean(vals2))

        if has_upstream and elev_arr is not None and imp_arr is not None:
            z_i = elev_arr[i]
            if np.isfinite(z_i):
                nbr_12 = r1_pos + r2_pos
                if nbr_12:
                    dz = elev_arr[nbr_12] - z_i
                    up_mask = np.isfinite(dz) & (dz > 0.0)
                    if np.any(up_mask):
                        up_pos = np.asarray(nbr_12, dtype=np.int64)[up_mask]
                        up_dz = dz[up_mask]
                        up_imp = imp_arr[up_pos]
                        finite_imp = up_imp[np.isfinite(up_imp)]
                        out_arrays["upstream_elev_diff_max"][i] = float(np.max(up_dz))
                        out_arrays["upstream_elev_diff_mean"][i] = float(np.mean(up_dz))
                        out_arrays["upstream_neighbor_count"][i] = float(up_pos.size)
                        out_arrays["upstream_impervious_mean"][i] = (
                            float(np.mean(finite_imp)) if finite_imp.size > 0 else 0.0
                        )
                    else:
                        # Local hilltop / no strictly higher neighbors -> zero uphill contributing flow
                        out_arrays["upstream_elev_diff_max"][i] = 0.0
                        out_arrays["upstream_elev_diff_mean"][i] = 0.0
                        out_arrays["upstream_neighbor_count"][i] = 0.0
                        out_arrays["upstream_impervious_mean"][i] = 0.0
                else:
                    out_arrays["upstream_elev_diff_max"][i] = 0.0
                    out_arrays["upstream_elev_diff_mean"][i] = 0.0
                    out_arrays["upstream_neighbor_count"][i] = 0.0
                    out_arrays["upstream_impervious_mean"][i] = 0.0

    feature_df = pd.DataFrame(out_arrays, index=pd.Index(cells, name="h3_index"))
    assert_no_raw_coordinates(list(feature_df.columns))
    return feature_df, feature_groups


def municipality_spatial_block_cv(
    df: pd.DataFrame,
    *,
    muni_col: str = "municipality_group",
    groups: Sequence[str] | None = None,
    buffer_rings: int = 1,
    valid_mask_col: str | None = "is_modelled",
    include_other_in_train: bool = False,
) -> list[SpatialBlockFold]:
    """
    Deterministic Municipality-Grouped Spatial Block Cross-Validation with an H3 k-ring
    border exclusion buffer around every held-out validation hexagon.

    For each validation fold `g`, every hexagon in `val` AND every hexagon within
    `buffer_rings` H3 steps of `val` is excluded from `train_idx` to eliminate
    cross-border spatial autocorrelation leakage.

    Parameters
    ----------
    df : pd.DataFrame
        Table indexed by `h3_index` (or containing an `h3_index` column).
    muni_col : str, default "municipality_group"
        Column containing municipality / spatial block labels. Automatically falls back
        to `"municipality"` if `"municipality_group"` is absent and `"municipality"` exists.
    groups : Sequence[str] | None, optional
        Ordered list of validation folds. If None, uses the canonical 6 study groups
        (`dki_jakarta`, `tangerang`, `bekasi`, `depok`, `bogor`, `karawang`) when present,
        otherwise sorted unique non-null labels excluding `"other"`.
    buffer_rings : int, default 1
        Number of H3 neighbor rings around the validation fold dropped from training.
    valid_mask_col : str | None, default "is_modelled"
        Boolean column restricting folds to modelled/valid rows.
    include_other_in_train : bool, default False
        Whether rows labelled `"other"` (outside the target study groups) may enter training.

    Returns
    -------
    list[SpatialBlockFold]
        Deterministic list of folds with sorted positional integer indices (`train_idx`, `val_idx`).
    """
    if buffer_rings < 0:
        raise ValueError("buffer_rings must be >= 0")

    work = df.set_index("h3_index") if df.index.name != "h3_index" and "h3_index" in df.columns else df
    col = muni_col
    if col not in work.columns and col == "municipality_group" and "municipality" in work.columns:
        col = "municipality"
    elif col not in work.columns and col == "municipality" and "municipality_group" in work.columns:
        col = "municipality_group"
    if col not in work.columns:
        raise KeyError(f"Municipality column '{muni_col}' not found in DataFrame")

    cells = np.asarray([str(c) for c in work.index], dtype=object)
    muni_vals = work[col].astype("object").to_numpy()
    if valid_mask_col is not None and valid_mask_col in work.columns:
        valid_mask = work[valid_mask_col].fillna(False).astype(bool).to_numpy()
    else:
        valid_mask = np.ones(len(work), dtype=bool)

    present_groups = {
        str(v)
        for v, ok in zip(muni_vals, valid_mask, strict=True)
        if ok and pd.notna(v) and str(v) != "other"
    }

    if groups is not None:
        ordered_groups = [str(g) for g in groups if str(g) in present_groups]
    else:
        canonical_present = [g for g in DEFAULT_CV_MUNICIPALITIES if g in present_groups]
        ordered_groups = canonical_present if canonical_present else sorted(present_groups)

    if not ordered_groups:
        raise ValueError("No valid municipality groups found to build spatial block CV folds")

    allowed_train_groups = set(ordered_groups)
    folds: list[SpatialBlockFold] = []

    for g in ordered_groups:
        val_mask = valid_mask & np.asarray([pd.notna(v) and str(v) == g for v in muni_vals], dtype=bool)
        val_idx = np.flatnonzero(val_mask).astype(np.int64)
        val_cells = set(cells[val_idx].tolist())

        # Expand validation cells by buffer_rings H3 steps to exclude boundary neighbors
        excluded_cells: set[str] = set(val_cells)
        if buffer_rings > 0:
            for c in val_cells:
                excluded_cells.update(h3.grid_disk(c, buffer_rings))

        if include_other_in_train:
            eligible_train = valid_mask & ~val_mask
        else:
            eligible_train = (
                valid_mask
                & ~val_mask
                & np.asarray([pd.notna(v) and str(v) in allowed_train_groups for v in muni_vals], dtype=bool)
            )

        not_in_buffer = np.asarray([c not in excluded_cells for c in cells], dtype=bool)
        train_idx = np.flatnonzero(eligible_train & not_in_buffer).astype(np.int64)
        n_buffer_dropped = int(np.sum(eligible_train & ~not_in_buffer))

        folds.append(
            SpatialBlockFold(
                fold_name=g,
                train_idx=train_idx,
                val_idx=val_idx,
                n_train=int(train_idx.size),
                n_val=int(val_idx.size),
                n_buffer_dropped=n_buffer_dropped,
            )
        )

    return folds


def summarize_spatial_block_cv(folds: Sequence[SpatialBlockFold]) -> list[dict[str, Any]]:
    """Serializes CV fold counts cleanly for JSON reports and QA diagnostics."""
    return [
        {
            "fold_name": f.fold_name,
            "n_train": f.n_train,
            "n_val": f.n_val,
            "n_buffer_dropped": f.n_buffer_dropped,
        }
        for f in folds
    ]
