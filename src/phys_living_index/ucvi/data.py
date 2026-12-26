"""
UCVI data seam (ADR 0006 & ADR 0007, Ticket 01):
- Declarative config loader with explicit NO2 exclusion check
- Metric-CRS coastline distance calculation (EPSG:32748, zero geographic-CRS warnings)
- Cache-first GEE layer builders for HAND (MERIT Hydro), LECZ (Copernicus GLO-30), and
  ESA WorldCover 10 m impervious/vegetation/water fractions
- Strict Jabodetabek + Karawang administrative clip (`municipality_group != "other"`)
- IPCC AR6 feature assembly on the urban-masked H3 Res-8 grid (`is_modelled`)
- Dormant H3 Res-8 vs. Res-7 helper retained for backward compatibility (retired from active CLI per ADR 0007)
"""

from __future__ import annotations

import argparse
import json
import logging
import time
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

import h3
import numpy as np
import pandas as pd
import yaml
from scipy.stats import spearmanr
from shapely.geometry import Point, Polygon

from ..data.gee import initialize_ee, reduce_image_over_cells, write_table_with_provenance
from ..data.gee_layers import (
    COPERNICUS_DEM_GLO30,
    ESA_WORLDCOVER,
    JRC_SURFACE_WATER,
    MERIT_HYDRO,
    copernicus_lecz_image,
    jrc_surface_water_image,
    merit_hydro_hand_image,
    worldcover_land_fractions_image,
)
from ..features.build_features import compute_local_urban_ring_dlst
from ..features.residential import cell_areas_km2, urban_built_up_mask

if TYPE_CHECKING:
    import geopandas as gpd

logger = logging.getLogger(__name__)

REQUIRED_PILLARS = ("hazard", "exposure", "vulnerability")
REQUIRED_CACHED_LAYERS = (
    "landsat",
    "sentinel2",
    "pm25",
    "buildings",
    "settlement_class",
    "jrc_water",
    "hand",
    "lecz",
    "worldcover",
)


def load_ucvi_config(path: str | Path = "configs/ucvi.yaml") -> dict[str, Any]:
    """Loads and validates `configs/ucvi.yaml`, enforcing explicit NO2 exclusion."""
    with open(path, encoding="utf-8") as fh:
        cfg: dict[str, Any] = yaml.safe_load(fh)

    pillars = cfg.get("pillars", {})
    missing_pillars = [p for p in REQUIRED_PILLARS if p not in pillars]
    if missing_pillars:
        raise ValueError(f"UCVI config missing required IPCC pillars: {missing_pillars}")

    excluded = {str(x).lower() for x in cfg.get("excluded_layers", [])}
    if "no2" not in excluded:
        raise ValueError("ADR 0006 requires 'no2' to be explicitly listed in excluded_layers")

    active_cols = {ind["column"].lower() for ind in iter_ucvi_indicators(cfg)}
    overlap = active_cols & excluded
    if overlap:
        raise ValueError(f"Excluded layers appear in active UCVI indicators: {sorted(overlap)}")

    return cfg


def iter_ucvi_indicators(ucvi_cfg: dict[str, Any]) -> list[dict[str, Any]]:
    """Flattens all active indicator specs across pillars and subdomains."""
    rows: list[dict[str, Any]] = []
    for pillar_name, pillar_cfg in ucvi_cfg["pillars"].items():
        for sub_name, sub_cfg in pillar_cfg["subdomains"].items():
            for ind in sub_cfg["indicators"]:
                rows.append(
                    {
                        "pillar": pillar_name,
                        "subdomain": sub_name,
                        **ind,
                    }
                )
    return rows


def compute_dist_coast_km(
    cells: Sequence[str],
    coastline: gpd.GeoDataFrame,
    crs: str = "EPSG:32748",
) -> pd.Series:
    """
    Computes planar Euclidean distance (km) from each H3 cell centroid to `coastline`
    strictly in a projected metric CRS (`EPSG:32748`), avoiding geographic-CRS distortion.
    """
    if coastline.crs is None:
        raise ValueError("coastline GeoDataFrame must define a CRS")
    if len(cells) == 0:
        return pd.Series(dtype=float, index=pd.Index([], name="h3_index"), name="dist_coast_km")

    import geopandas as gpd

    centroids = [Point(lng, lat) for lat, lng in (h3.cell_to_latlng(c) for c in cells)]
    pts_gdf = gpd.GeoDataFrame(index=pd.Index(list(cells), name="h3_index"), geometry=centroids, crs="EPSG:4326")
    pts_proj = pts_gdf.to_crs(crs)
    coast_proj = coastline.to_crs(crs)
    coast_union = coast_proj.geometry.union_all()

    dists_m = pts_proj.geometry.distance(coast_union)
    return (dists_m / 1000.0).astype(float).rename("dist_coast_km")


# -----------------------------------------------------------------------------
# Cache-first GEE layer builders (HAND, LECZ, ESA WorldCover)
# -----------------------------------------------------------------------------


def build_jrc_water_layer(
    cells: Sequence[str],
    ucvi_cfg: dict[str, Any],
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Extracts 38-year 30 m JRC Global Surface Water occurrence, seasonality, and recurrence."""
    spatial = ucvi_cfg["spatial"]
    jcfg = ucvi_cfg["hydro_impervious"]["jrc_water"]
    batch_size = int(ucvi_cfg["hydro_impervious"].get("gee_batch_size", 250))

    image = jrc_surface_water_image(spatial["bbox"])
    reduced = reduce_image_over_cells(
        image,
        cells,
        bands=["jrc_water_occurrence", "jrc_water_seasonality", "jrc_water_recurrence"],
        scale=float(jcfg["scale_m"]),
        reducer="mean",
        extra_stats=("count",),
        crs=spatial["utm_crs"],
        batch_size=batch_size,
    )
    out = pd.DataFrame(
        {
            "jrc_water_occurrence": reduced["jrc_water_occurrence_mean"].clip(0.0, 1.0),
            "jrc_water_seasonality": reduced["jrc_water_seasonality_mean"].clip(0.0, 12.0),
            "jrc_water_recurrence": reduced["jrc_water_recurrence_mean"].clip(0.0, 1.0),
        },
        index=reduced.index,
    )
    out.index.name = "h3_index"
    provenance = {
        "layer": "jrc_water",
        "asset": JRC_SURFACE_WATER,
        "scale_m": float(jcfg["scale_m"]),
        "crs": spatial["utm_crs"],
    }
    return out, provenance


def build_hand_layer(
    cells: Sequence[str],
    ucvi_cfg: dict[str, Any],
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Extracts MERIT Hydro HAND (`hand_mean_m`, `hand_p10_m`, `hand_share_lt2m`) via GEE."""
    spatial = ucvi_cfg["spatial"]
    hcfg = ucvi_cfg["hydro_impervious"]["hand"]
    batch_size = int(ucvi_cfg["hydro_impervious"].get("gee_batch_size", 250))

    image = merit_hydro_hand_image(spatial["bbox"], low_threshold_m=float(hcfg["low_threshold_m"]))
    reduced = reduce_image_over_cells(
        image,
        cells,
        bands=["hand_m", "hand_lt2m"],
        scale=float(hcfg["scale_m"]),
        reducer="mean",
        extra_stats=("p10", "count"),
        crs=spatial["utm_crs"],
        batch_size=batch_size,
    )
    out = pd.DataFrame(
        {
            "hand_mean_m": reduced["hand_m_mean"],
            "hand_p10_m": reduced["hand_m_p10"],
            "hand_share_lt2m": reduced["hand_lt2m_mean"].clip(0.0, 1.0),
        },
        index=reduced.index,
    )
    out.index.name = "h3_index"
    provenance = {
        "layer": "hand",
        "asset": MERIT_HYDRO,
        "scale_m": float(hcfg["scale_m"]),
        "low_threshold_m": float(hcfg["low_threshold_m"]),
        "crs": spatial["utm_crs"],
    }
    return out, provenance


def build_lecz_layer(
    cells: Sequence[str],
    ucvi_cfg: dict[str, Any],
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """
    Extracts Copernicus GLO-30 LECZ (`elev_mean_m`, `lecz_share_lt5m`, `ocean_share`,
    and exact planar `dist_coast_km` in metric CRS `EPSG:32748` against `WBM == 1` ocean cells).
    """
    spatial = ucvi_cfg["spatial"]
    lcfg = ucvi_cfg["hydro_impervious"]["lecz"]
    batch_size = int(ucvi_cfg["hydro_impervious"].get("gee_batch_size", 250))

    image = copernicus_lecz_image(
        spatial["bbox"],
        lecz_threshold_m=float(lcfg["lecz_threshold_m"]),
    )
    reduced = reduce_image_over_cells(
        image,
        cells,
        bands=["elev_m", "lecz_lt5m", "ocean_share"],
        scale=float(lcfg["scale_m"]),
        reducer="mean",
        extra_stats=("count",),
        crs=spatial["utm_crs"],
        batch_size=batch_size,
    )
    ocean_share = reduced["ocean_share_mean"].fillna(0.0).clip(0.0, 1.0)
    ocean_cells = list(ocean_share[ocean_share >= 0.5].index)
    if ocean_cells:
        import geopandas as gpd

        ocean_polys = [Polygon([(lng, lat) for lat, lng in h3.cell_to_boundary(c)]) for c in ocean_cells]
        ocean_gdf = gpd.GeoDataFrame(geometry=ocean_polys, crs="EPSG:4326")
        dist_coast = compute_dist_coast_km(list(reduced.index), ocean_gdf, crs=spatial["utm_crs"])
    else:
        logger.warning("No ocean cells (ocean_share >= 0.5) in cell subset; dist_coast_km set to NaN.")
        dist_coast = pd.Series(np.nan, index=reduced.index, name="dist_coast_km", dtype=float)

    out = pd.DataFrame(
        {
            "elev_mean_m": reduced["elev_m_mean"],
            "lecz_share_lt5m": reduced["lecz_lt5m_mean"].clip(0.0, 1.0),
            "ocean_share": ocean_share,
            "dist_coast_km": dist_coast,
        },
        index=reduced.index,
    )
    out.index.name = "h3_index"
    provenance = {
        "layer": "lecz",
        "asset": COPERNICUS_DEM_GLO30,
        "scale_m": float(lcfg["scale_m"]),
        "lecz_threshold_m": float(lcfg["lecz_threshold_m"]),
        "ocean_cells_count": len(ocean_cells),
        "crs": spatial["utm_crs"],
    }
    return out, provenance


def build_worldcover_layer(
    cells: Sequence[str],
    ucvi_cfg: dict[str, Any],
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Extracts ESA WorldCover 10 m fractions (`wc_impervious_share`, `wc_veg_share`, `wc_water_share`)."""
    spatial = ucvi_cfg["spatial"]
    wcfg = ucvi_cfg["hydro_impervious"]["worldcover"]
    batch_size = int(ucvi_cfg["hydro_impervious"].get("gee_batch_size", 250))

    image = worldcover_land_fractions_image(
        spatial["bbox"],
        impervious_class=int(wcfg["impervious_class"]),
        veg_classes=tuple(int(c) for c in wcfg["veg_classes"]),
        water_class=int(wcfg["water_class"]),
    )
    reduced = reduce_image_over_cells(
        image,
        cells,
        bands=["wc_impervious_share", "wc_veg_share", "wc_water_share"],
        scale=float(wcfg["scale_m"]),
        reducer="mean",
        extra_stats=("count",),
        crs=spatial["utm_crs"],
        batch_size=batch_size,
    )
    out = pd.DataFrame(
        {
            "wc_impervious_share": reduced["wc_impervious_share_mean"].clip(0.0, 1.0),
            "wc_veg_share": reduced["wc_veg_share_mean"].clip(0.0, 1.0),
            "wc_water_share": reduced["wc_water_share_mean"].clip(0.0, 1.0),
        },
        index=reduced.index,
    )
    out.index.name = "h3_index"
    provenance = {
        "layer": "worldcover",
        "asset": ESA_WORLDCOVER,
        "scale_m": float(wcfg["scale_m"]),
        "impervious_class": int(wcfg["impervious_class"]),
        "veg_classes": [int(c) for c in wcfg["veg_classes"]],
        "water_class": int(wcfg["water_class"]),
        "crs": spatial["utm_crs"],
    }
    return out, provenance


def ensure_ucvi_hydro_impervious_layers(
    layer_dir: str | Path,
    cells: Sequence[str],
    ucvi_cfg: dict[str, Any],
    *,
    fetch_missing: bool = False,
    ee_project: str | None = None,
) -> dict[str, pd.DataFrame]:
    """
    Loads cached `jrc_water.parquet`, `hand.parquet`, `lecz.parquet`, and `worldcover.parquet`
    from `layer_dir`. Only initializes Earth Engine and pulls missing layers when `fetch_missing=True`.
    """
    layer_dir = Path(layer_dir)
    builders = {
        "jrc_water": build_jrc_water_layer,
        "hand": build_hand_layer,
        "lecz": build_lecz_layer,
        "worldcover": build_worldcover_layer,
    }
    cell_list = list(cells)
    ee_initialized = False
    tables: dict[str, pd.DataFrame] = {}

    for name, builder in builders.items():
        path = layer_dir / f"{name}.parquet"
        if path.exists():
            df = pd.read_parquet(path)
            if list(df.index) == cell_list:
                logger.info("UCVI layer %s: loaded from cache (%d rows).", name, len(df))
                tables[name] = df
                continue
            logger.warning("UCVI layer %s cache index mismatch; will rebuild if fetch_missing=True.", name)

        if not fetch_missing:
            raise FileNotFoundError(
                f"Missing cached UCVI layer {path}. Run with fetch_missing=True (live GEE) to build it."
            )

        if not ee_initialized:
            initialize_ee(project=ee_project)
            ee_initialized = True

        logger.info("UCVI layer %s: fetching via Earth Engine for %d cells...", name, len(cell_list))
        t0 = time.time()
        df, provenance = builder(cell_list, ucvi_cfg)
        df = df.reindex(cell_list)
        df.index.name = "h3_index"
        provenance["elapsed_s"] = round(time.time() - t0, 1)
        write_table_with_provenance(df, path, provenance)
        tables[name] = df
        logger.info("UCVI layer %s: cached to %s in %.1fs.", name, path, provenance["elapsed_s"])

    return tables


# -----------------------------------------------------------------------------
# UCVI feature table assembly (offline, cache-first)
# -----------------------------------------------------------------------------


def apply_strict_admin_clip(
    df: pd.DataFrame,
    admin_gdf: gpd.GeoDataFrame,
    *,
    study_area_groups: Sequence[str] | None = None,
    name_col: str = "clean_name",
) -> pd.DataFrame:
    """
    Assigns `admin_name` and `municipality_group` via `assign_municipalities()`
    (preserving enclosed-city polygon priority for Kota Depok) and clips `is_modelled`
    strictly to Jabodetabek + Karawang (`municipality_group in study_area_groups`).

    Coastal fishpond / low-building cells inside the administrative boundary are
    intentionally retained and documented rather than silently dropped (ADR 0007).
    """
    from .justice import assign_municipalities

    allowed = set(
        study_area_groups
        if study_area_groups is not None
        else ("dki_jakarta", "tangerang", "bekasi", "depok", "bogor", "karawang")
    )
    out = df.copy()
    muni_df = assign_municipalities(list(out.index), admin_gdf, name_col=name_col)
    out["admin_name"] = muni_df["admin_name"]
    out["municipality_group"] = muni_df["municipality_group"]
    out["is_in_study_area"] = out["municipality_group"].isin(allowed)
    if "is_urban_built_up" in out.columns and "has_complete_ucvi_features" in out.columns:
        out["is_modelled"] = (
            out["is_urban_built_up"].fillna(False).astype(bool)
            & out["has_complete_ucvi_features"].fillna(False).astype(bool)
            & out["is_in_study_area"]
        )
    elif "is_modelled" in out.columns:
        out["is_modelled"] = out["is_modelled"].fillna(False).astype(bool) & out["is_in_study_area"]
    else:
        out["is_modelled"] = out["is_in_study_area"]
    return out


def assemble_ucvi_features(
    layer_dir: str | Path,
    ucvi_cfg: dict[str, Any],
    *,
    cells: Sequence[str] | None = None,
    ring_k: int | None = None,
    min_ring_cells: int | None = None,
    admin_gdf: gpd.GeoDataFrame | None = None,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """
    Assembles `ucvi_features_h3_res8` from cached Parquet layers under `layer_dir`.

    Explicitly excludes `no2` (never reads `no2.parquet`), applies the pure physical
    Urban Built-Up Mask (`GHS-SMOD in {21, 22, 23, 30}` & `residential_building_count >= 1`),
    computes `dlst_local_ring_k5` and `res_building_density_km2`, optionally applies the
    strict Jabodetabek + Karawang administrative clip when `admin_gdf` is provided, and
    returns a structured missing-value QA report.
    """
    layer_dir = Path(layer_dir)
    loaded: dict[str, pd.DataFrame] = {}
    for layer_name in REQUIRED_CACHED_LAYERS:
        if layer_name in {str(x).lower() for x in ucvi_cfg.get("excluded_layers", [])}:
            raise RuntimeError(f"Attempted to load excluded layer {layer_name!r}")
        path = layer_dir / f"{layer_name}.parquet"
        if not path.exists():
            raise FileNotFoundError(f"Required UCVI cached layer not found: {path}")
        loaded[layer_name] = pd.read_parquet(path)

    base_index = pd.Index(list(cells), name="h3_index") if cells is not None else loaded["settlement_class"].index
    base_index.name = "h3_index"

    selected_cols: dict[str, list[str]] = {
        "landsat": ["lst_k", "lst_n_clear", "lst_valid_frac", "lst_tier"],
        "sentinel2": ["ndvi", "s2_n_clear", "s2_valid_frac", "s2_tier"],
        "pm25": ["pm25"],
        "buildings": [
            "building_count",
            "residential_building_count",
            "res_share_lt50",
            "res_nn_p25",
            "building_compactness",
        ],
        "settlement_class": ["smod_code"],
        "jrc_water": ["jrc_water_occurrence", "jrc_water_seasonality", "jrc_water_recurrence"],
        "hand": ["hand_mean_m", "hand_p10_m", "hand_share_lt2m"],
        "lecz": ["elev_mean_m", "lecz_share_lt5m", "dist_coast_km"],
        "worldcover": ["wc_impervious_share", "wc_veg_share", "wc_water_share"],
    }

    frames = []
    for layer_name, cols in selected_cols.items():
        tbl = loaded[layer_name].reindex(base_index)
        keep = [c for c in cols if c in tbl.columns]
        frames.append(tbl[keep])

    df = pd.concat(frames, axis=1)
    df.index.name = "h3_index"

    if "no2" in df.columns:
        raise AssertionError("Retired NO2 column leaked into UCVI feature table")

    # Derived spatial & exposure columns
    df["cell_area_km2"] = cell_areas_km2(df.index).to_numpy()
    df["res_building_density_km2"] = df["residential_building_count"].fillna(0.0) / df["cell_area_km2"]

    spatial = ucvi_cfg["spatial"]
    urban_mask = urban_built_up_mask(
        df["smod_code"],
        df["residential_building_count"],
        urban_smod_codes=spatial["urban_smod_codes"],
        min_building_count=int(spatial["min_building_count"]),
    )
    df["is_urban_built_up"] = urban_mask

    k = int(ring_k if ring_k is not None else spatial.get("dlst_ring_k", 5))
    min_n = int(min_ring_cells if min_ring_cells is not None else spatial.get("dlst_min_ring_cells", 10))
    df["dlst_local_ring_k5"] = compute_local_urban_ring_dlst(
        df["lst_k"],
        urban_mask=urban_mask,
        ring_k=k,
        min_ring_cells=min_n,
    )

    active_indicator_cols = [ind["column"] for ind in iter_ucvi_indicators(ucvi_cfg)]
    missing_cols = [c for c in active_indicator_cols if c not in df.columns]
    if missing_cols:
        raise KeyError(f"Active UCVI indicator columns missing after assembly: {missing_cols}")

    finite_mask = pd.Series(True, index=df.index)
    for col in active_indicator_cols:
        vals = df[col].astype(float)
        finite_mask &= np.isfinite(vals)

    df["has_complete_ucvi_features"] = finite_mask
    pre_clip_modelled = df["is_urban_built_up"] & df["has_complete_ucvi_features"]
    df["is_modelled"] = pre_clip_modelled

    strict_clip_applied = False
    dropped_outside_study_area = 0
    if bool(spatial.get("strict_admin_clip", True)):
        if admin_gdf is not None:
            study_groups = spatial.get(
                "study_area_groups",
                ["dki_jakarta", "tangerang", "bekasi", "depok", "bogor", "karawang"],
            )
            df = apply_strict_admin_clip(df, admin_gdf, study_area_groups=study_groups)
            strict_clip_applied = True
            dropped_outside_study_area = int((pre_clip_modelled & ~df["is_in_study_area"]).sum())
        else:
            logger.warning(
                "strict_admin_clip=True in config, but admin_gdf=None; skipping administrative clip."
            )

    # Missing-value QA per indicator (active + auxiliary physical columns)
    urban_df = df[df["is_urban_built_up"]]
    modelled_df = df[df["is_modelled"]]
    coastal_or_low_bldg = int(
        (
            (modelled_df["jrc_water_occurrence"].astype(float) > 0.70)
            | (modelled_df["residential_building_count"].astype(float) < 10)
        ).sum()
    ) if len(modelled_df) else 0
    aux_cols = [
        c
        for c in (
            "jrc_water_seasonality",
            "jrc_water_recurrence",
            "hand_p10_m",
            "hand_share_lt2m",
            "elev_mean_m",
            "dist_coast_km",
            "wc_veg_share",
            "wc_water_share",
        )
        if c in df.columns and c not in active_indicator_cols
    ]
    missing_qa: dict[str, dict[str, Any]] = {}
    for col in [*active_indicator_cols, *aux_cols]:
        n_miss_urban = int((~np.isfinite(urban_df[col].astype(float))).sum())
        n_miss_modelled = int((~np.isfinite(modelled_df[col].astype(float))).sum())
        pct_urban = round(100.0 * n_miss_urban / max(len(urban_df), 1), 3)
        missing_qa[col] = {
            "role": "active" if col in active_indicator_cols else "auxiliary",
            "missing_in_urban_mask": n_miss_urban,
            "missing_pct_urban_mask": pct_urban,
            "missing_in_modelled": n_miss_modelled,
            "median_modelled": float(modelled_df[col].median()) if len(modelled_df) else float("nan"),
            "p10_modelled": float(modelled_df[col].quantile(0.10)) if len(modelled_df) else float("nan"),
            "p90_modelled": float(modelled_df[col].quantile(0.90)) if len(modelled_df) else float("nan"),
        }
        if n_miss_urban > 0:
            logger.info("QA missing %s: %d / %d urban cells (%.2f%%)", col, n_miss_urban, len(urban_df), pct_urban)

    qa = {
        "total_grid_cells": int(len(df)),
        "urban_built_up_cells": int(df["is_urban_built_up"].sum()),
        "modelled_cells_pre_clip": int(pre_clip_modelled.sum()),
        "strict_admin_clip_applied": strict_clip_applied,
        "dropped_outside_study_area_cells": dropped_outside_study_area,
        "modelled_cells": int(df["is_modelled"].sum()),
        "retained_coastal_or_low_building_anomaly_cells": coastal_or_low_bldg,
        "dropped_incomplete_urban_cells": int((df["is_urban_built_up"] & ~df["has_complete_ucvi_features"]).sum()),
        "no2_excluded": True,
        "active_indicator_count": len(active_indicator_cols),
        "missing_qa": missing_qa,
    }
    logger.info(
        "Assembled UCVI table: %d total cells, %d urban built-up, %d modelled "
        "(%d incomplete dropped, %d outside study area dropped, %d coastal/low-building retained).",
        qa["total_grid_cells"],
        qa["urban_built_up_cells"],
        qa["modelled_cells"],
        qa["dropped_incomplete_urban_cells"],
        qa["dropped_outside_study_area_cells"],
        qa["retained_coastal_or_low_building_anomaly_cells"],
    )
    return df, qa


# -----------------------------------------------------------------------------
# Dormant H3 Res-8 vs. Res-7 helper (retired from active pipeline per ADR 0007)
# -----------------------------------------------------------------------------

_DEFAULT_RESOLUTION_AUDIT_CFG: dict[str, Any] = {
    "res8_area_km2": 0.7373,
    "res7_area_km2": 5.1613,
    "retired_reference": {
        "no2": {
            "native_pixel_area_km2": 19.25,
            "native_scale_m": 4387.0,
            "reason": "Dropped per ADR 0006 due to severe Change-of-Support mismatch on H3 Res-8",
        }
    },
}


def assess_hex_resolution(
    df_res8: pd.DataFrame,
    ucvi_cfg: dict[str, Any],
) -> dict[str, Any]:
    """
    [Dormant / retired from active pipeline per ADR 0007]
    Rolls up `is_modelled` H3 Res-8 cells to their H3 Res-7 parents (`h3.cell_to_parent(..., 7)`)
    and quantifies support ratios, between-parent ICC, dispersion, and top-quintile overlap.
    """
    parent_res = int(ucvi_cfg["spatial"].get("parent_res", 7))
    audit_cfg = ucvi_cfg.get("resolution_audit", _DEFAULT_RESOLUTION_AUDIT_CFG)
    res8_area_km2 = float(audit_cfg["res8_area_km2"])
    res7_area_km2 = float(audit_cfg["res7_area_km2"])

    mod = df_res8[df_res8["is_modelled"]].copy()
    if mod.empty:
        raise ValueError("Cannot run resolution audit on empty modelled DataFrame")

    parents = pd.Series([h3.cell_to_parent(str(c), parent_res) for c in mod.index], index=mod.index, name="h3_parent")
    mod["_h3_parent"] = parents
    n_parents = int(parents.nunique())
    children_per_parent = mod.groupby("_h3_parent").size()

    indicator_stats: dict[str, dict[str, Any]] = {}
    for ind in iter_ucvi_indicators(ucvi_cfg):
        col = ind["column"]
        scale_m = float(ind["native_scale_m"])
        pixel_area_km2 = (scale_m / 1000.0) ** 2
        polarity = str(ind["polarity"])

        vals = mod[col].astype(float)
        parent_means = mod.groupby("_h3_parent")[col].mean()
        mapped_parent = mod["_h3_parent"].map(parent_means).astype(float)

        # Exact law-of-total-variance decomposition across Res-8 cells grouped by Res-7 parent
        total_ss = float(((vals - vals.mean()) ** 2).sum())
        between_ss = float(((mapped_parent - vals.mean()) ** 2).sum())
        if total_ss > 0.0:
            icc = float(np.clip(between_ss / total_ss, 0.0, 1.0))
            var_lost = float(np.clip(1.0 - icc, 0.0, 1.0))
        else:
            icc = float("nan")
            var_lost = float("nan")

        # Rank correlation & top-quintile hotspot Jaccard (oriented so worst risk is top 20%)
        oriented_r8 = -vals if polarity == "lower_is_worse" else vals
        oriented_r7 = -mapped_parent if polarity == "lower_is_worse" else mapped_parent
        if oriented_r8.nunique() > 1 and oriented_r7.nunique() > 1:
            rho, _ = spearmanr(oriented_r8, oriented_r7)
        else:
            rho = float("nan")
        # Top-quintile hotspot Jaccard (strict > when 80th percentile ties at minimum, e.g. zero-inflated LECZ)
        q80_r8 = float(oriented_r8.quantile(0.80))
        q80_r7 = float(oriented_r7.quantile(0.80))
        top20_r8 = set(oriented_r8[oriented_r8 > q80_r8].index if q80_r8 == float(oriented_r8.min()) else oriented_r8[oriented_r8 >= q80_r8].index)
        top20_r7 = set(oriented_r7[oriented_r7 > q80_r7].index if q80_r7 == float(oriented_r7.min()) else oriented_r7[oriented_r7 >= q80_r7].index)
        union_n = len(top20_r8 | top20_r7)
        top20_jaccard = float(len(top20_r8 & top20_r7) / union_n) if union_n else float("nan")

        indicator_stats[col] = {
            "pillar": ind["pillar"],
            "subdomain": ind["subdomain"],
            "native_scale_m": scale_m,
            "pixels_per_hex_res8": round(res8_area_km2 / pixel_area_km2, 3),
            "pixels_per_hex_res7": round(res7_area_km2 / pixel_area_km2, 3),
            "hexes_per_pixel_res8": round(pixel_area_km2 / res8_area_km2, 4),
            "icc_between_parent": round(icc, 4) if np.isfinite(icc) else None,
            "within_parent_var_lost_share": round(var_lost, 4) if np.isfinite(var_lost) else None,
            "res8_std": round(float(vals.std(ddof=0)), 4),
            "res7_std": round(float(mapped_parent.std(ddof=0)), 4),
            "res8_iqr": round(float(vals.quantile(0.75) - vals.quantile(0.25)), 4),
            "res7_iqr": round(float(mapped_parent.quantile(0.75) - mapped_parent.quantile(0.25)), 4),
            "spearman_res8_vs_res7": round(float(rho), 4) if np.isfinite(rho) else None,
            "top20_hotspot_jaccard": round(top20_jaccard, 4) if np.isfinite(top20_jaccard) else None,
        }

    retired_ref: dict[str, dict[str, Any]] = {}
    for name, rcfg in audit_cfg.get("retired_reference", {}).items():
        pix_km2 = float(rcfg["native_pixel_area_km2"])
        retired_ref[name] = {
            "native_pixel_area_km2": pix_km2,
            "pixels_per_hex_res8": round(res8_area_km2 / pix_km2, 4),
            "hexes_per_pixel_res8": round(pix_km2 / res8_area_km2, 2),
            "pixels_per_hex_res7": round(res7_area_km2 / pix_km2, 4),
            "hexes_per_pixel_res7": round(pix_km2 / res7_area_km2, 2),
            "reason": rcfg["reason"],
        }

    var_lost_vals = [
        v["within_parent_var_lost_share"]
        for v in indicator_stats.values()
        if v["within_parent_var_lost_share"] is not None
    ]
    return {
        "active_resolution": int(ucvi_cfg["spatial"]["h3_res"]),
        "parent_resolution": parent_res,
        "res8_modelled_cells": int(len(mod)),
        "res7_parent_cells": n_parents,
        "mean_children_per_parent": round(float(children_per_parent.mean()), 2),
        "median_within_parent_var_lost_share": round(float(np.median(var_lost_vals)), 4) if var_lost_vals else None,
        "indicators": indicator_stats,
        "retired_reference": retired_ref,
    }


def run_ticket01_cli(argv: Sequence[str] | None = None) -> dict[str, Any]:
    """CLI entry point to assemble strictly clipped UCVI H3 Res-8 feature table from cached layers."""
    import geopandas as gpd

    parser = argparse.ArgumentParser(
        description="UCVI Ticket 01: Hydro-impervious layers & strictly clipped H3 Res-8 assembly (ADR 0007)"
    )
    parser.add_argument("--ucvi-config", default="configs/ucvi.yaml")
    parser.add_argument("--layer-dir", default="data/interim/layers")
    parser.add_argument("--admin-geojson", default=None)
    parser.add_argument("--output-parquet", default="data/processed/ucvi_features_h3_res8.parquet")
    parser.add_argument("--qa-json", default="reports/ucvi_feature_qa.json")
    parser.add_argument(
        "--fetch-missing",
        action="store_true",
        help="Pull missing JRC water/HAND/LECZ/WorldCover from live GEE",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    ucvi_cfg = load_ucvi_config(args.ucvi_config)
    layer_dir = Path(args.layer_dir)

    base_cells = list(pd.read_parquet(layer_dir / "settlement_class.parquet").index)
    ensure_ucvi_hydro_impervious_layers(layer_dir, base_cells, ucvi_cfg, fetch_missing=args.fetch_missing)

    admin_path = args.admin_geojson or ucvi_cfg["spatial"].get(
        "admin_boundaries_geojson", "data/interim/admin_boundaries_study_area.geojson"
    )
    admin_gdf = gpd.read_file(admin_path) if ucvi_cfg["spatial"].get("strict_admin_clip", True) else None

    df, qa = assemble_ucvi_features(layer_dir, ucvi_cfg, cells=base_cells, admin_gdf=admin_gdf)
    out_parquet = Path(args.output_parquet)
    write_table_with_provenance(df, out_parquet, {"ticket": "01", "adr": "0007", "qa": qa})

    qa_path = Path(args.qa_json)
    qa_path.parent.mkdir(parents=True, exist_ok=True)
    with open(qa_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps({"qa": qa}, indent=2) + "\n")
    logger.info("Wrote %s and %s", out_parquet, qa_path)
    return {"qa": qa}


if __name__ == "__main__":
    run_ticket01_cli()
