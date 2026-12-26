"""
Observed Flood Validation Ingestion & Empirical Hazard Check (ADR 0006, Ticket 04):
- Cache-first ingestion of Global Flood Database (`GLOBAL_FLOOD_DB/MODIS_EVENTS/V1`, 250 m)
  across Jabodetabek + Karawang H3 Res-8 cells (`data/validation/gfd_flood_h3_res8.parquet`)
- Cache-first ingestion & area-weighted `EPSG:32748` spatial join of BPBD DKI Jakarta
  observed historical RT flood records (`BPBD/Agregat_Histori_Banjir_Jakarta`, 2021-2024)
  onto DKI Jakarta H3 Res-8 cells (`data/validation/bpbd_dki_flood_h3_res8.parquet`)
- Empirical non-circular validation (`validate_flood_hazard`) reporting PR-AUC (with
  base-rate lift), ROC-AUC, Brier Score, and Spearman rho for individual hydro-topographic
  indicators and the composite flood-runoff sub-index
- Explicit anti-circularity guard verifying `inaRISK` modeled rasters are never ingested
"""

from __future__ import annotations

import argparse
import json
import logging
import ssl
import urllib.parse
import urllib.request
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

import h3
import numpy as np
import pandas as pd
from scipy.stats import fisher_exact, mannwhitneyu, spearmanr
from shapely.geometry import Polygon
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score
from sklearn.model_selection import StratifiedKFold

from ..data.gee import initialize_ee, reduce_image_over_cells, write_table_with_provenance
from ..data.gee_layers import GLOBAL_FLOOD_DB, global_flood_db_image
from .data import load_ucvi_config
from .justice import _compute_polygon_overlap, compute_cliffs_delta

if TYPE_CHECKING:
    import geopandas as gpd

logger = logging.getLogger(__name__)

BPBD_JAKARTA_ARCGIS_URL = (
    "https://jakartasatu.jakarta.go.id/server/rest/services/"
    "BPBD/Agregat_Histori_Banjir_Jakarta/MapServer/0"
)
INARISK_FORBIDDEN_TOKENS = ("inarisk", "bnpb_hazard_model", "kajian_risiko")

# Default hydro-topographic indicators evaluated alongside the composite flood sub-index.
# Tuple format: (column_name, polarity) where lower_is_worse is inverted before scoring.
DEFAULT_FLOOD_INDICATOR_SPECS: tuple[tuple[str, str], ...] = (
    ("jrc_water_occurrence", "higher_is_worse"),
    ("water", "higher_is_worse"),
    ("hand_mean_m", "lower_is_worse"),
    ("hand_p10_m", "lower_is_worse"),
    ("hand_share_lt2m", "higher_is_worse"),
    ("hand", "lower_is_worse"),
    ("lecz_share_lt5m", "higher_is_worse"),
    ("lecz", "higher_is_worse"),
    ("hazard_slope_share", "higher_is_worse"),
    ("slope", "higher_is_worse"),
    ("wc_impervious_share", "higher_is_worse"),
)

DKI_COASTAL_POLDER_KOTA: frozenset[str] = frozenset({"Jakarta Utara", "Jakarta Pusat"})
DKI_INLAND_RIVER_KOTA: frozenset[str] = frozenset({"Jakarta Selatan", "Jakarta Timur", "Jakarta Barat"})


def assert_no_inarisk_layers(
    df: pd.DataFrame,
    extra_paths: Sequence[str | Path] | None = None,
) -> dict[str, Any]:
    """
    Explicit anti-circularity verification confirming no `inaRISK` modeled hazard layers
    appear in DataFrame columns or referenced input paths.
    """
    flagged_cols = [
        str(col)
        for col in df.columns
        if any(tok in str(col).lower() for tok in INARISK_FORBIDDEN_TOKENS)
    ]
    flagged_paths = [
        str(p)
        for p in (extra_paths or ())
        if any(tok in str(p).lower() for tok in INARISK_FORBIDDEN_TOKENS)
    ]
    if flagged_cols or flagged_paths:
        raise ValueError(
            "Anti-circularity violation: inaRISK modeled layers detected "
            f"(columns={flagged_cols}, paths={flagged_paths})"
        )
    return {
        "inarisk_ingested": False,
        "inarisk_required": False,
        "checked_columns": len(df.columns),
        "checked_paths": len(extra_paths or ()),
    }


# -----------------------------------------------------------------------------
# 1. Global Flood Database (250 m MODIS, 2000-2018) ingestion
# -----------------------------------------------------------------------------


def build_gfd_flood_layer(
    cells: Sequence[str],
    ucvi_cfg: dict[str, Any],
    *,
    scale_m: float = 250.0,
    batch_size: int = 500,
) -> tuple[pd.DataFrame, dict[str, Any]]:
    """
    Aggregates Global Flood Database (`GLOBAL_FLOOD_DB/MODIS_EVENTS/V1`, 250 m) observed
    historical flood extent and event counts onto H3 Res-8 cells via GEE.
    """
    import ee

    spatial = ucvi_cfg["spatial"]
    bbox = list(spatial["bbox"])
    utm_crs = str(spatial.get("utm_crs", "EPSG:32748"))

    roi = ee.Geometry.Rectangle(bbox, proj="EPSG:4326", geodesic=False)
    n_events = int(ee.ImageCollection(GLOBAL_FLOOD_DB).filterBounds(roi).size().getInfo())

    image = global_flood_db_image(bbox)
    reduced = reduce_image_over_cells(
        image,
        cells,
        bands=["gfd_flooded_ever", "gfd_event_count", "gfd_duration_sum"],
        scale=float(scale_m),
        reducer="mean",
        extra_stats=("max", "count"),
        crs=utm_crs,
        batch_size=int(batch_size),
    )

    flood_frac = reduced["gfd_flooded_ever_mean"].fillna(0.0).clip(0.0, 1.0)
    event_count_max = reduced["gfd_event_count_max"].fillna(0.0).clip(lower=0.0)
    event_count_mean = reduced["gfd_event_count_mean"].fillna(0.0).clip(lower=0.0)
    duration_mean = reduced["gfd_duration_sum_mean"].fillna(0.0).clip(lower=0.0)

    out = pd.DataFrame(
        {
            "gfd_flooded_any": (flood_frac > 0.0).astype(bool),
            "gfd_flood_frac": flood_frac.astype(float),
            "gfd_event_count": event_count_max.astype(float),
            "gfd_event_count_mean": event_count_mean.astype(float),
            "gfd_duration_mean": duration_mean.astype(float),
        },
        index=reduced.index,
    )
    out.index.name = "h3_index"

    provenance = {
        "layer": "gfd_flood",
        "asset": GLOBAL_FLOOD_DB,
        "scale_m": float(scale_m),
        "crs": utm_crs,
        "bbox": bbox,
        "dfo_events_intersecting_bbox": n_events,
        "n_cells": int(len(out)),
        "flooded_cells": int(out["gfd_flooded_any"].sum()),
    }
    return out, provenance


def load_or_build_gfd_flood(
    cells: Sequence[str],
    ucvi_cfg: dict[str, Any],
    cache_path: str | Path = "data/validation/gfd_flood_h3_res8.parquet",
    *,
    force: bool = False,
) -> pd.DataFrame:
    """Cache-first loader for Global Flood Database H3 Res-8 validation table."""
    cache_file = Path(cache_path)
    if cache_file.exists() and not force:
        logger.info("Loading cached GFD flood layer from %s", cache_file)
        df = pd.read_parquet(cache_file)
        if df.index.name != "h3_index" and "h3_index" in df.columns:
            df = df.set_index("h3_index")
        return df

    initialize_ee()
    df, prov = build_gfd_flood_layer(cells, ucvi_cfg)
    write_table_with_provenance(df, cache_file, prov)
    logger.info(
        "Wrote GFD flood layer (%d cells, %d flooded) -> %s",
        len(df),
        int(df["gfd_flooded_any"].sum()),
        cache_file,
    )
    return df


# -----------------------------------------------------------------------------
# 2. BPBD DKI Jakarta (`Satu Data Jakarta` / `Jakarta Satu`) ingestion & join
# -----------------------------------------------------------------------------


def fetch_bpbd_dki_flood_geojson(
    output_path: str | Path = "data/validation/bpbd_dki_histori_banjir_2021_2024.geojson",
    *,
    service_url: str = BPBD_JAKARTA_ARCGIS_URL,
    where: str = "TOTAL > 0 OR TOTALH > 0",
    page_size: int = 1000,
    force: bool = False,
) -> Path:
    """
    Cache-first downloader for official BPBD DKI Jakarta multi-year observed RT flood
    history polygons (`BPBD/Agregat_Histori_Banjir_Jakarta/MapServer/0`, 2021-2024).
    """
    out = Path(output_path)
    if out.exists() and not force:
        logger.info("Using cached BPBD DKI GeoJSON: %s", out)
        return out

    out.parent.mkdir(parents=True, exist_ok=True)
    ctx = ssl.create_default_context()
    features: list[dict[str, Any]] = []
    offset = 0

    while True:
        params = urllib.parse.urlencode(
            {
                "where": where,
                "outFields": (
                    "OBJECTID,WADMRT,WADMRW,WADMKD,WADMKC,WADMKK,"
                    "BANJIR21,BANJIR22,BANJIR23,BANJIR24,TOTAL,KELAS,"
                    "BANJIR21H,BANJIR22H,BANJIR23H,BANJIR24H,TOTALH,KELASH"
                ),
                "outSR": "4326",
                "returnGeometry": "true",
                "resultOffset": str(offset),
                "resultRecordCount": str(page_size),
                "f": "geojson",
            }
        )
        req = urllib.request.Request(
            f"{service_url}/query?{params}",
            headers={"User-Agent": "phys-living-index-ucvi/1.0"},
        )
        with urllib.request.urlopen(req, timeout=60, context=ctx) as resp:
            payload = json.loads(resp.read().decode("utf-8"))

        if "error" in payload:
            raise RuntimeError(f"BPBD ArcGIS query failed: {payload['error']}")

        batch = payload.get("features", [])
        features.extend(batch)
        logger.info("Fetched %d BPBD flood RT polygons (total=%d)", len(batch), len(features))
        if len(batch) < page_size:
            break
        offset += page_size

    geojson = {
        "type": "FeatureCollection",
        "name": "bpbd_dki_histori_banjir_2021_2024",
        "source_url": service_url,
        "where": where,
        "features": features,
    }
    out.write_text(json.dumps(geojson), encoding="utf-8")
    logger.info("Saved %d BPBD DKI flood polygons -> %s", len(features), out)
    return out


def aggregate_bpbd_flood_to_h3(
    cells: Sequence[str],
    bpbd_gdf: gpd.GeoDataFrame,
    *,
    dki_cells: Sequence[str] | None = None,
    utm_crs: str = "EPSG:32748",
    event_col: str = "TOTALH",
    fallback_event_col: str = "TOTAL",
) -> pd.DataFrame:
    """
    Area-weighted spatial join of BPBD DKI observed flood polygons onto H3 Res-8 cells
    strictly in metric CRS (`EPSG:32748`).

    Cells inside `dki_cells` (or all `cells` when `dki_cells` is None) receive exact
    `bpbd_flood_any` (bool), `bpbd_flood_share` in `[0, 1]`, area-weighted
    `bpbd_event_count`, peak `bpbd_event_count_max`, and overlapping `bpbd_rt_count`.
    Cells outside `dki_cells` receive `pd.NA` / `NaN` so non-DKI regions are never
    confused with zero-flood DKI observations.
    """
    import geopandas as gpd

    cell_list = [str(c) for c in cells]
    dki_set = set(str(c) for c in (dki_cells if dki_cells is not None else cell_list))
    dki_ordered = [c for c in cell_list if c in dki_set]

    out = pd.DataFrame(
        {
            "bpbd_in_coverage": [c in dki_set for c in cell_list],
            "bpbd_flood_any": pd.Series(pd.NA, index=cell_list, dtype="boolean"),
            "bpbd_flood_share": np.nan,
            "bpbd_event_count": np.nan,
            "bpbd_event_count_max": np.nan,
            "bpbd_rt_count": np.nan,
        },
        index=pd.Index(cell_list, name="h3_index"),
    )
    if not dki_ordered:
        return out

    # Initialize covered DKI cells to zero flood before applying polygon intersections
    out.loc[dki_ordered, "bpbd_flood_any"] = False
    out.loc[dki_ordered, "bpbd_flood_share"] = 0.0
    out.loc[dki_ordered, "bpbd_event_count"] = 0.0
    out.loc[dki_ordered, "bpbd_event_count_max"] = 0.0
    out.loc[dki_ordered, "bpbd_rt_count"] = 0.0

    if bpbd_gdf.empty:
        return out
    if bpbd_gdf.crs is None:
        raise ValueError("bpbd_gdf must define a valid CRS")

    # Resolve per-polygon observed event count column cleanly
    poly = bpbd_gdf.copy()
    if event_col in poly.columns:
        ev = pd.to_numeric(poly[event_col], errors="coerce")
        if fallback_event_col in poly.columns:
            ev = ev.fillna(pd.to_numeric(poly[fallback_event_col], errors="coerce"))
        poly["_events"] = ev.fillna(1.0).clip(lower=0.0)
    elif fallback_event_col in poly.columns:
        poly["_events"] = pd.to_numeric(poly[fallback_event_col], errors="coerce").fillna(1.0).clip(lower=0.0)
    else:
        poly["_events"] = 1.0

    poly = poly[poly["_events"] > 0.0].copy()
    if poly.empty:
        return out

    poly_proj = poly[["_events", "geometry"]].to_crs(utm_crs).copy()
    poly_proj["geometry"] = poly_proj.geometry.make_valid()
    poly_proj = poly_proj[~poly_proj.geometry.is_empty & poly_proj.geometry.notna()].copy()
    if poly_proj.empty:
        return out

    hex_polys = [Polygon([(lng, lat) for lat, lng in h3.cell_to_boundary(c)]) for c in dki_ordered]
    hex_gdf = gpd.GeoDataFrame(
        {"h3_index": dki_ordered},
        geometry=hex_polys,
        crs="EPSG:4326",
    ).to_crs(utm_crs)
    hex_gdf["_cell_area"] = hex_gdf.geometry.area
    area_map = hex_gdf.set_index("h3_index")["_cell_area"]

    # 1. Exact union overlap share (avoids double-counting if any RT polygons slightly overlap)
    flood_union = gpd.GeoDataFrame(
        geometry=[poly_proj.geometry.union_all()],
        crs=utm_crs,
    )
    inter_union = gpd.overlay(
        hex_gdf[["h3_index", "_cell_area", "geometry"]],
        flood_union,
        how="intersection",
        keep_geom_type=False,
    )
    if not inter_union.empty:
        inter_union = inter_union[inter_union.geometry.geom_type.isin(["Polygon", "MultiPolygon"])].copy()
        inter_union["_piece_area"] = inter_union.geometry.area
        inter_union = inter_union[inter_union["_piece_area"] > 0.0]
        if not inter_union.empty:
            union_share = (
                inter_union.groupby("h3_index")["_piece_area"].sum() / area_map
            ).dropna().clip(0.0, 1.0)
            out.loc[union_share.index, "bpbd_flood_share"] = union_share.to_numpy(dtype=float)
            out.loc[union_share.index, "bpbd_flood_any"] = (union_share > 0.0).to_numpy()

    # 2. Per-polygon intersection for area-weighted event intensity, peak event count, and RT count
    inter_poly = gpd.overlay(
        hex_gdf[["h3_index", "_cell_area", "geometry"]],
        poly_proj[["_events", "geometry"]],
        how="intersection",
        keep_geom_type=False,
    )
    if not inter_poly.empty:
        inter_poly = inter_poly[inter_poly.geometry.geom_type.isin(["Polygon", "MultiPolygon"])].copy()
        inter_poly["_piece_area"] = inter_poly.geometry.area
        inter_poly = inter_poly[inter_poly["_piece_area"] > 0.0]
        if not inter_poly.empty:
            inter_poly["_weighted_ev"] = inter_poly["_events"] * (
                inter_poly["_piece_area"] / inter_poly["_cell_area"]
            )
            agg = inter_poly.groupby("h3_index").agg(
                event_weighted=("_weighted_ev", "sum"),
                event_max=("_events", "max"),
                rt_count=("_events", "count"),
            )
            out.loc[agg.index, "bpbd_event_count"] = agg["event_weighted"].to_numpy(dtype=float)
            out.loc[agg.index, "bpbd_event_count_max"] = agg["event_max"].to_numpy(dtype=float)
            out.loc[agg.index, "bpbd_rt_count"] = agg["rt_count"].to_numpy(dtype=float)

    return out


def load_or_build_bpbd_flood(
    cells: Sequence[str],
    dki_cells: Sequence[str],
    *,
    geojson_path: str | Path = "data/validation/bpbd_dki_histori_banjir_2021_2024.geojson",
    cache_path: str | Path = "data/validation/bpbd_dki_flood_h3_res8.parquet",
    utm_crs: str = "EPSG:32748",
    force: bool = False,
) -> pd.DataFrame:
    """Cache-first loader for BPBD DKI Jakarta H3 Res-8 flood validation table."""
    cache_file = Path(cache_path)
    if cache_file.exists() and not force:
        logger.info("Loading cached BPBD DKI flood layer from %s", cache_file)
        df = pd.read_parquet(cache_file)
        if df.index.name != "h3_index" and "h3_index" in df.columns:
            df = df.set_index("h3_index")
        return df

    import geopandas as gpd

    gj = fetch_bpbd_dki_flood_geojson(geojson_path, force=force)
    bpbd_gdf = gpd.read_file(gj)
    df = aggregate_bpbd_flood_to_h3(cells, bpbd_gdf, dki_cells=dki_cells, utm_crs=utm_crs)
    prov = {
        "layer": "bpbd_dki_flood",
        "source_url": BPBD_JAKARTA_ARCGIS_URL,
        "raw_geojson": str(gj),
        "raw_polygon_count": int(len(bpbd_gdf)),
        "crs": utm_crs,
        "dki_cells_covered": int(df["bpbd_in_coverage"].sum()),
        "dki_cells_flooded": int(df["bpbd_flood_any"].fillna(False).sum()),
    }
    write_table_with_provenance(df, cache_file, prov)
    logger.info(
        "Wrote BPBD DKI flood layer (%d DKI cells, %d flooded) -> %s",
        int(df["bpbd_in_coverage"].sum()),
        int(df["bpbd_flood_any"].fillna(False).sum()),
        cache_file,
    )
    return df


# -----------------------------------------------------------------------------
# 3. Empirical Validation Metrics (PR-AUC + lift, ROC-AUC, Brier, Spearman rho)
# -----------------------------------------------------------------------------


def _hanley_mcneil_ci(auc: float, n_pos: int, n_neg: int, z: float = 1.959964) -> tuple[float, float] | None:
    """Hanley-McNeil (1982) approximate 95% confidence interval for ROC-AUC."""
    if n_pos <= 0 or n_neg <= 0 or not np.isfinite(auc):
        return None
    q1 = auc / (2.0 - auc)
    q2 = (2.0 * auc * auc) / (1.0 + auc)
    var = (
        auc * (1.0 - auc)
        + (n_pos - 1) * (q1 - auc * auc)
        + (n_neg - 1) * (q2 - auc * auc)
    ) / (n_pos * n_neg)
    se = float(np.sqrt(max(var, 0.0)))
    lo = float(np.clip(auc - z * se, 0.0, 1.0))
    hi = float(np.clip(auc + z * se, 0.0, 1.0))
    return (round(lo, 4), round(hi, 4))


def _calibrated_oof_probabilities(
    scores: np.ndarray,
    y_bin: np.ndarray,
    *,
    n_splits: int = 5,
    seed: int = 42,
    clamp_negative_slope: bool = True,
) -> np.ndarray:
    """Out-of-fold 1D Platt-logistic calibration (optionally clamping negative slopes to base rate)."""
    n_pos = int(np.sum(y_bin == 1))
    n_neg = int(len(y_bin) - n_pos)
    base = float(np.mean(y_bin))
    k = min(n_splits, n_pos, n_neg)
    if k < 2 or np.nanstd(scores) == 0.0:
        return np.full(len(y_bin), base, dtype=np.float64)

    mu = float(np.mean(scores))
    sd = float(np.std(scores))
    z = (scores - mu) / sd

    skf = StratifiedKFold(n_splits=k, shuffle=True, random_state=seed)
    probs = np.empty(len(y_bin), dtype=np.float64)
    X = z.reshape(-1, 1)
    for tr, va in skf.split(X, y_bin):
        clf = LogisticRegression(solver="lbfgs", C=1.0)
        clf.fit(X[tr], y_bin[tr])
        if clamp_negative_slope and float(clf.coef_[0, 0]) < 0.0:
            probs[va] = float(np.mean(y_bin[tr]))
        else:
            probs[va] = clf.predict_proba(X[va])[:, 1]
    return np.clip(probs, 0.0, 1.0)


def _evaluate_predictor_against_target(
    score_series: pd.Series,
    y_any: pd.Series,
    y_frac: pd.Series | None,
    y_events: pd.Series | None,
    *,
    polarity: str = "higher_is_worse",
    seed: int = 42,
) -> dict[str, Any]:
    """Evaluates one risk indicator/composite against binary & continuous flood targets."""
    valid = score_series.notna() & y_any.notna()
    s_raw = score_series[valid].to_numpy(dtype=np.float64)
    y_bin = y_any[valid].astype(bool).astype(int).to_numpy()
    s = -s_raw if polarity == "lower_is_worse" else s_raw

    n = int(len(y_bin))
    n_pos = int(np.sum(y_bin == 1))
    base_rate = float(n_pos / n) if n > 0 else float("nan")

    if n == 0 or n_pos == 0 or n_pos == n:
        return {
            "n_cells": n,
            "n_flooded": n_pos,
            "base_rate": round(base_rate, 6) if np.isfinite(base_rate) else None,
            "pr_auc": None,
            "pr_auc_lift": None,
            "roc_auc": None,
            "brier_score": None,
            "brier_climatology": None,
            "brier_skill_score": None,
            "spearman_rho_frac": None,
            "spearman_p_frac": None,
            "spearman_rho_events": None,
            "spearman_p_events": None,
        }

    pr_auc = float(average_precision_score(y_bin, s))
    roc_auc = float(roc_auc_score(y_bin, s))
    n_neg = int(n - n_pos)
    auc_ci = _hanley_mcneil_ci(roc_auc, n_pos, n_neg)
    mw_u_out: float | None = None
    mw_p_out: float | None = None
    if np.unique(s).size > 1:
        mw_u_stat, mw_p_val = mannwhitneyu(s[y_bin == 1], s[y_bin == 0], alternative="two-sided")
        if np.isfinite(mw_u_stat) and np.isfinite(mw_p_val):
            mw_u_out = round(float(mw_u_stat), 1)
            mw_p_out = float(mw_p_val)

    probs = _calibrated_oof_probabilities(s, y_bin, seed=seed, clamp_negative_slope=True)
    brier = float(brier_score_loss(y_bin, probs))
    brier_clim = float(base_rate * (1.0 - base_rate))
    bss = float(1.0 - brier / brier_clim) if brier_clim > 0.0 else 0.0

    probs_raw = _calibrated_oof_probabilities(s, y_bin, seed=seed, clamp_negative_slope=False)
    brier_raw = float(brier_score_loss(y_bin, probs_raw))
    bss_raw = float(1.0 - brier_raw / brier_clim) if brier_clim > 0.0 else 0.0

    rho_frac, p_frac = None, None
    if y_frac is not None:
        v_f = valid & y_frac.notna()
        if int(v_f.sum()) >= 3:
            sf = -score_series[v_f].to_numpy(dtype=np.float64) if polarity == "lower_is_worse" else score_series[v_f].to_numpy(dtype=np.float64)
            yf = y_frac[v_f].to_numpy(dtype=np.float64)
            if np.unique(sf).size > 1 and np.unique(yf).size > 1:
                res_f = spearmanr(sf, yf)
                rho_frac = round(float(res_f.statistic), 4)
                p_frac = float(res_f.pvalue)

    rho_ev, p_ev = None, None
    if y_events is not None:
        v_e = valid & y_events.notna()
        if int(v_e.sum()) >= 3:
            se = -score_series[v_e].to_numpy(dtype=np.float64) if polarity == "lower_is_worse" else score_series[v_e].to_numpy(dtype=np.float64)
            ye = y_events[v_e].to_numpy(dtype=np.float64)
            if np.unique(se).size > 1 and np.unique(ye).size > 1:
                res_e = spearmanr(se, ye)
                rho_ev = round(float(res_e.statistic), 4)
                p_ev = float(res_e.pvalue)

    return {
        "polarity": polarity,
        "n_cells": n,
        "n_flooded": n_pos,
        "base_rate": round(base_rate, 6),
        "pr_auc": round(pr_auc, 4),
        "pr_auc_lift": round(pr_auc / base_rate, 4) if base_rate > 0.0 else None,
        "roc_auc": round(roc_auc, 4),
        "roc_auc_ci95_low": auc_ci[0] if auc_ci is not None else None,
        "roc_auc_ci95_high": auc_ci[1] if auc_ci is not None else None,
        "mw_u": mw_u_out,
        "mw_p": mw_p_out,
        "brier_score": round(brier, 4),
        "brier_climatology": round(brier_clim, 4),
        "brier_skill_score": round(bss, 4),
        "brier_skill_score_unclamped": round(bss_raw, 4),
        "spearman_rho_frac": rho_frac,
        "spearman_p_frac": p_frac,
        "spearman_rho_events": rho_ev,
        "spearman_p_events": p_ev,
    }


def _binary_exposure_audit(
    inside_mask: np.ndarray,
    outcome_bin: np.ndarray,
) -> dict[str, Any]:
    """Computes prevalence inside vs. outside, risk ratio, and Fisher exact odds ratio."""
    ins = inside_mask.astype(bool)
    out = ~ins
    a = int(np.sum(ins & outcome_bin))
    b = int(np.sum(ins & ~outcome_bin))
    c = int(np.sum(out & outcome_bin))
    d = int(np.sum(out & ~outcome_bin))
    rate_in = float(a / (a + b)) if (a + b) > 0 else float("nan")
    rate_out = float(c / (c + d)) if (c + d) > 0 else float("nan")
    or_raw, p_val = fisher_exact([[a, b], [c, d]], alternative="two-sided")
    or_haldane = float(((a + 0.5) * (d + 0.5)) / ((b + 0.5) * (c + 0.5)))
    return {
        "n_inside": int(a + b),
        "n_outside": int(c + d),
        "flooded_inside": a,
        "flooded_outside": c,
        "rate_inside": round(rate_in, 4) if np.isfinite(rate_in) else None,
        "rate_outside": round(rate_out, 4) if np.isfinite(rate_out) else None,
        "risk_ratio": round(rate_in / rate_out, 4) if np.isfinite(rate_in) and np.isfinite(rate_out) and rate_out > 0 else None,
        "odds_ratio": round(float(or_raw), 4) if np.isfinite(or_raw) else None,
        "odds_ratio_haldane": round(or_haldane, 4),
        "fisher_p": float(p_val),
    }


def audit_observed_floods_by_settlement(
    df_dki: pd.DataFrame,
    bpbd_dki: pd.DataFrame,
    settlement_polygons: gpd.GeoDataFrame,
    *,
    gfd_dki: pd.DataFrame | None = None,
    overlap_threshold: float = 0.05,
    severity_col: str | None = "KAT_NUM",
    chronic_days_threshold: float = 5.0,
    material_share_threshold: float = 0.05,
    crs: str = "EPSG:32748",
) -> dict[str, Any]:
    """
    Upgrade 2: Links Ticket 03 held-out informal settlement boundaries (e.g. DKI Pergub 90)
    directly to observed BPBD (2021-2024) and GFD (2000-2018) flood records inside DKI Jakarta.
    """
    cells = list(df_dki.index)
    ov = _compute_polygon_overlap(cells, settlement_polygons, crs=crs, severity_col=severity_col)
    inside = (ov["overlap_share"] >= overlap_threshold).to_numpy(dtype=bool)

    bp = bpbd_dki.reindex(df_dki.index)
    bp_any = bp["bpbd_flood_any"].fillna(False).astype(bool).to_numpy()
    bp_share = bp["bpbd_flood_share"].fillna(0.0).to_numpy(dtype=np.float64)
    bp_ev = bp["bpbd_event_count"].fillna(0.0).to_numpy(dtype=np.float64)
    bp_max = (
        bp["bpbd_event_count_max"].fillna(0.0).to_numpy(dtype=np.float64)
        if "bpbd_event_count_max" in bp.columns
        else bp_ev
    )
    bp_chronic = bp_max >= chronic_days_threshold
    bp_mat_share = bp_share >= material_share_threshold

    def _continuous_audit(vals: np.ndarray) -> dict[str, Any]:
        va = vals[inside]
        vb = vals[~inside]
        u_stat, u_p = mannwhitneyu(va, vb, alternative="two-sided") if (va.size > 0 and vb.size > 0) else (float("nan"), float("nan"))
        delta = compute_cliffs_delta(va, vb)
        return {
            "median_inside": round(float(np.median(va)), 4) if va.size else None,
            "median_outside": round(float(np.median(vb)), 4) if vb.size else None,
            "mean_inside": round(float(np.mean(va)), 4) if va.size else None,
            "mean_outside": round(float(np.mean(vb)), 4) if vb.size else None,
            "cliffs_delta": round(float(delta), 4) if np.isfinite(delta) else None,
            "mannwhitney_u": round(float(u_stat), 2) if np.isfinite(u_stat) else None,
            "mannwhitney_p": float(u_p) if np.isfinite(u_p) else None,
        }

    result: dict[str, Any] = {
        "n_dki_cells": int(len(df_dki)),
        "overlap_threshold": float(overlap_threshold),
        "n_inside": int(np.sum(inside)),
        "n_outside": int(np.sum(~inside)),
        "bpbd_binary": {
            "any_flood": _binary_exposure_audit(inside, bp_any),
            "chronic_ge5_days": _binary_exposure_audit(inside, bp_chronic),
            "material_share_ge5pct": _binary_exposure_audit(inside, bp_mat_share),
        },
        "bpbd_continuous": {
            "bpbd_flood_share": _continuous_audit(bp_share),
            "bpbd_event_count": _continuous_audit(bp_ev),
            "bpbd_event_count_max": _continuous_audit(bp_max),
        },
    }

    # Severity-tier monotonicity inside overlapping Pergub 90 cells (e.g. KAT_NUM 1..4)
    if "severity_weighted" in ov.columns:
        sev = ov["severity_weighted"].to_numpy(dtype=np.float64)
        valid_sev = np.isfinite(sev)
        if int(np.sum(valid_sev)) >= 5 and np.nanstd(sev[valid_sev]) > 0.0:
            sev_out: dict[str, Any] = {"n_overlapping_cells": int(np.sum(valid_sev))}
            for name, arr in (
                ("bpbd_flood_share", bp_share),
                ("bpbd_event_count", bp_ev),
                ("bpbd_event_count_max", bp_max),
            ):
                if np.nanstd(arr[valid_sev]) > 0.0:
                    sp = spearmanr(sev[valid_sev], arr[valid_sev])
                    sev_out[name] = {
                        "spearman_rho": round(float(sp.statistic), 4),
                        "spearman_p": float(sp.pvalue),
                    }
            result["severity_tier_monotonicity"] = sev_out

    if gfd_dki is not None and not gfd_dki.empty:
        gf = gfd_dki.reindex(df_dki.index)
        gf_any = gf["gfd_flooded_any"].fillna(False).astype(bool).to_numpy()
        gf_frac = gf["gfd_flood_frac"].fillna(0.0).to_numpy(dtype=np.float64)
        result["gfd_dki_binary"] = {"any_flood": _binary_exposure_audit(inside, gf_any)}
        result["gfd_dki_continuous"] = {"gfd_flood_frac": _continuous_audit(gf_frac)}

    return result


def validate_flood_hazard(
    ucvi_df: pd.DataFrame,
    gfd_df: pd.DataFrame | None = None,
    bpbd_df: pd.DataFrame | None = None,
    *,
    pergub90_gdf: gpd.GeoDataFrame | None = None,
    composite_col: str | None = None,
    indicator_specs: Sequence[tuple[str, str]] | None = None,
    modelled_only: bool = True,
    chronic_days_threshold: float = 5.0,
    material_share_threshold: float = 0.05,
    seed: int = 42,
) -> dict[str, Any]:
    """
    Empirical non-circular evaluation of UCVI hydro-topographic indicators and the
    composite flood-runoff sub-index against observed flood benchmarks:
    - Global Flood Database (250 m, full study region + within-municipality checks)
    - BPBD DKI Jakarta observed RT flood records (citywide, regime-stratified coastal
      polder vs. inland river corridor, and chronic/area severity thresholds)
    - Cross-benchmark GFD vs. BPBD agreement inside DKI Jakarta
    - Optional observed-flood climate-justice check against held-out Pergub 90 settlements
    """
    anti_circ = assert_no_inarisk_layers(ucvi_df)

    df = ucvi_df.copy()
    if modelled_only and "is_modelled" in df.columns:
        df = df[df["is_modelled"].astype(bool)].copy()

    # Resolve primary composite flood column (`ucvi_sub_flood_runoff` or `ucvi_hydro_hazard`)
    resolved_composite = composite_col
    if resolved_composite is None:
        for cand in ("ucvi_sub_flood_runoff", "ucvi_hydro_hazard"):
            if cand in df.columns:
                resolved_composite = cand
                break

    specs: list[tuple[str, str]] = []
    if resolved_composite is not None and resolved_composite in df.columns:
        specs.append((resolved_composite, "higher_is_worse"))
    for col, pol in (indicator_specs or DEFAULT_FLOOD_INDICATOR_SPECS):
        if col in df.columns and all(c != col for c, _ in specs):
            specs.append((col, pol))
    for ctx_col in ("res_building_density_km2", "ucvi_vulnerability", "ucvi_hazard", "ucvi_score"):
        if ctx_col in df.columns and all(c != ctx_col for c, _ in specs):
            specs.append((ctx_col, "higher_is_worse"))

    report: dict[str, Any] = {
        "anti_circularity": anti_circ,
        "n_evaluated_ucvi_cells": int(len(df)),
        "composite_flood_column": resolved_composite,
        "benchmarks": {},
    }

    # --- Benchmark 1: Global Flood Database (full region + within-municipality check) ---
    gfd_aligned = gfd_df.reindex(df.index) if (gfd_df is not None and not gfd_df.empty) else None
    if gfd_aligned is not None:
        valid_gfd = gfd_aligned["gfd_flooded_any"].notna()
        n_cov = int(valid_gfd.sum())
        n_pos = int(gfd_aligned.loc[valid_gfd, "gfd_flooded_any"].astype(bool).sum())
        gfd_metrics: dict[str, Any] = {}
        for col, pol in specs:
            gfd_metrics[col] = _evaluate_predictor_against_target(
                df[col],
                gfd_aligned["gfd_flooded_any"],
                gfd_aligned["gfd_flood_frac"] if "gfd_flood_frac" in gfd_aligned.columns else None,
                gfd_aligned["gfd_event_count"] if "gfd_event_count" in gfd_aligned.columns else None,
                polarity=pol,
                seed=seed,
            )

        # Within-municipality stratification refutes "just coast vs. mountain gradient"
        by_muni: dict[str, Any] = {}
        if "municipality_group" in df.columns:
            muni_specs = [
                (c, p)
                for c, p in specs
                if c in {
                    resolved_composite,
                    "hand_mean_m",
                    "hand_p10_m",
                    "hand_share_lt2m",
                    "lecz_share_lt5m",
                    "jrc_water_occurrence",
                    "wc_impervious_share",
                    "res_building_density_km2",
                    "ucvi_score",
                }
            ]
            for grp, sub_df in df.groupby("municipality_group", sort=True):
                sub_gfd = gfd_aligned.reindex(sub_df.index)
                v_sub = sub_gfd["gfd_flooded_any"].notna()
                n_sub = int(v_sub.sum())
                n_sub_pos = int(sub_gfd.loc[v_sub, "gfd_flooded_any"].astype(bool).sum())
                m_metrics: dict[str, Any] = {}
                for col, pol in muni_specs:
                    m_metrics[col] = _evaluate_predictor_against_target(
                        sub_df[col],
                        sub_gfd["gfd_flooded_any"],
                        sub_gfd["gfd_flood_frac"] if "gfd_flood_frac" in sub_gfd.columns else None,
                        sub_gfd["gfd_event_count"] if "gfd_event_count" in sub_gfd.columns else None,
                        polarity=pol,
                        seed=seed,
                    )
                by_muni[str(grp)] = {
                    "n_cells": n_sub,
                    "n_flooded": n_sub_pos,
                    "prevalence": round(n_sub_pos / n_sub, 6) if n_sub > 0 else None,
                    "metrics": m_metrics,
                }

        report["benchmarks"]["gfd_regional"] = {
            "scope": "full_study_region",
            "n_covered_cells": n_cov,
            "coverage_share": round(n_cov / len(df), 4) if len(df) > 0 else 0.0,
            "n_flooded_cells": n_pos,
            "prevalence": round(n_pos / n_cov, 6) if n_cov > 0 else None,
            "mean_flood_frac_all": round(float(gfd_aligned.loc[valid_gfd, "gfd_flood_frac"].mean()), 4)
            if "gfd_flood_frac" in gfd_aligned.columns and n_cov > 0
            else None,
            "max_event_count": float(gfd_aligned.loc[valid_gfd, "gfd_event_count"].max())
            if "gfd_event_count" in gfd_aligned.columns and n_cov > 0
            else None,
            "metrics": gfd_metrics,
            "by_municipality": by_muni,
        }

    # --- Benchmark 2: BPBD DKI Jakarta (citywide, severity tiers, regime split) ---
    bpbd_aligned = bpbd_df.reindex(df.index) if (bpbd_df is not None and not bpbd_df.empty) else None
    if bpbd_aligned is not None:
        if "bpbd_in_coverage" in bpbd_aligned.columns:
            cov_mask = bpbd_aligned["bpbd_in_coverage"].fillna(False).astype(bool) & bpbd_aligned["bpbd_flood_any"].notna()
        else:
            cov_mask = bpbd_aligned["bpbd_flood_any"].notna()
        n_cov = int(cov_mask.sum())
        n_pos = int(bpbd_aligned.loc[cov_mask, "bpbd_flood_any"].astype(bool).sum()) if n_cov > 0 else 0
        df_dki = df.loc[cov_mask]
        bpbd_dki = bpbd_aligned.loc[cov_mask]

        bpbd_metrics: dict[str, Any] = {}
        for col, pol in specs:
            bpbd_metrics[col] = _evaluate_predictor_against_target(
                df_dki[col],
                bpbd_dki["bpbd_flood_any"],
                bpbd_dki["bpbd_flood_share"] if "bpbd_flood_share" in bpbd_dki.columns else None,
                bpbd_dki["bpbd_event_count"] if "bpbd_event_count" in bpbd_dki.columns else None,
                polarity=pol,
                seed=seed,
            )

        # Severity-tier binary outcomes: chronic >= 5 days and material flood share >= 5%
        ev_max_series = (
            bpbd_dki["bpbd_event_count_max"]
            if "bpbd_event_count_max" in bpbd_dki.columns
            else bpbd_dki["bpbd_event_count"]
        )
        chronic_target = (ev_max_series.fillna(0.0) >= chronic_days_threshold).astype(bool)
        share_target = (
            (bpbd_dki["bpbd_flood_share"].fillna(0.0) >= material_share_threshold).astype(bool)
            if "bpbd_flood_share" in bpbd_dki.columns
            else bpbd_dki["bpbd_flood_any"].astype(bool)
        )
        severity_tiers: dict[str, Any] = {}
        for tier_name, y_tier in (
            ("chronic_ge5_days", chronic_target),
            ("material_share_ge5pct", share_target),
        ):
            t_metrics: dict[str, Any] = {}
            for col, pol in specs:
                # Pass None for continuous targets so un-thresholded all-BPBD rho is NOT copied into tier rows
                t_metrics[col] = _evaluate_predictor_against_target(
                    df_dki[col],
                    y_tier,
                    None,
                    None,
                    polarity=pol,
                    seed=seed,
                )
            severity_tiers[tier_name] = {
                "n_cells": int(len(df_dki)),
                "n_positive": int(y_tier.sum()),
                "prevalence": round(float(y_tier.mean()), 6) if len(df_dki) > 0 else None,
                "metrics": t_metrics,
            }

        # Physical regime stratification (Coastal Polder Zone vs. Inland River Corridor Zone)
        by_regime: dict[str, Any] = {}
        if "admin_name" in df_dki.columns:
            for regime_name, kota_set in (
                ("coastal_polder_zone", DKI_COASTAL_POLDER_KOTA),
                ("inland_river_zone", DKI_INLAND_RIVER_KOTA),
            ):
                rmask = df_dki["admin_name"].isin(kota_set)
                if int(rmask.sum()) == 0:
                    continue
                sub_df = df_dki.loc[rmask]
                sub_bp = bpbd_dki.loc[rmask]
                r_metrics: dict[str, Any] = {}
                for col, pol in specs:
                    r_metrics[col] = _evaluate_predictor_against_target(
                        sub_df[col],
                        sub_bp["bpbd_flood_any"],
                        sub_bp["bpbd_flood_share"] if "bpbd_flood_share" in sub_bp.columns else None,
                        sub_bp["bpbd_event_count"] if "bpbd_event_count" in sub_bp.columns else None,
                        polarity=pol,
                        seed=seed,
                    )
                by_regime[regime_name] = {
                    "kota_included": sorted(kota_set),
                    "n_cells": int(len(sub_df)),
                    "n_flooded": int(sub_bp["bpbd_flood_any"].astype(bool).sum()),
                    "prevalence": round(float(sub_bp["bpbd_flood_any"].astype(bool).mean()), 6),
                    "median_elev_m": round(float(sub_df["elev_mean_m"].median()), 2)
                    if "elev_mean_m" in sub_df.columns
                    else None,
                    "metrics": r_metrics,
                }

        report["benchmarks"]["bpbd_dki"] = {
            "scope": "dki_jakarta_only",
            "n_covered_cells": n_cov,
            "coverage_share_of_region": round(n_cov / len(df), 4) if len(df) > 0 else 0.0,
            "n_flooded_cells": n_pos,
            "prevalence": round(n_pos / n_cov, 6) if n_cov > 0 else None,
            "mean_flood_share_dki": round(float(bpbd_dki["bpbd_flood_share"].mean()), 4)
            if "bpbd_flood_share" in bpbd_dki.columns and n_cov > 0
            else None,
            "max_event_count_dki": float(bpbd_dki["bpbd_event_count_max"].max())
            if "bpbd_event_count_max" in bpbd_dki.columns and n_cov > 0
            else (
                float(bpbd_dki["bpbd_event_count"].max())
                if "bpbd_event_count" in bpbd_dki.columns and n_cov > 0
                else None
            ),
            "metrics": bpbd_metrics,
            "severity_tiers": severity_tiers,
            "by_regime": by_regime,
        }

        # Cross-benchmark agreement inside DKI Jakarta (GFD 250m MODIS vs. BPBD RT logs)
        if gfd_aligned is not None and n_cov > 0:
            gfd_dki = gfd_aligned.loc[cov_mask]
            g_any = gfd_dki["gfd_flooded_any"].fillna(False).astype(bool).to_numpy()
            b_any = bpbd_dki["bpbd_flood_any"].fillna(False).astype(bool).to_numpy()
            both = int(np.sum(g_any & b_any))
            union_n = int(np.sum(g_any | b_any))
            cross: dict[str, Any] = {
                "n_dki_cells": n_cov,
                "gfd_flooded_cells": int(np.sum(g_any)),
                "gfd_prevalence": round(float(np.mean(g_any)), 4),
                "bpbd_flooded_cells": int(np.sum(b_any)),
                "bpbd_prevalence": round(float(np.mean(b_any)), 4),
                "both_flooded_cells": both,
                "gfd_only_cells": int(np.sum(g_any & ~b_any)),
                "bpbd_only_cells": int(np.sum(~g_any & b_any)),
                "jaccard_overlap": round(both / union_n, 4) if union_n > 0 else 0.0,
            }
            if "gfd_flood_frac" in gfd_dki.columns and len(np.unique(b_any)) == 2:
                cross["roc_auc_gfd_predicting_bpbd"] = round(
                    float(roc_auc_score(b_any.astype(int), gfd_dki["gfd_flood_frac"].fillna(0.0))),
                    4,
                )
            if "gfd_flood_frac" in gfd_dki.columns and "bpbd_flood_share" in bpbd_dki.columns:
                gf_v = gfd_dki["gfd_flood_frac"].fillna(0.0).to_numpy(dtype=np.float64)
                bp_v = bpbd_dki["bpbd_flood_share"].fillna(0.0).to_numpy(dtype=np.float64)
                if np.nanstd(gf_v) > 0.0 and np.nanstd(bp_v) > 0.0:
                    sp = spearmanr(gf_v, bp_v)
                    cross["spearman_rho_gfd_vs_bpbd_share"] = round(float(sp.statistic), 4)
                    cross["spearman_p_gfd_vs_bpbd_share"] = float(sp.pvalue)

            if "admin_name" in df_dki.columns:
                kota_breakdown: dict[str, Any] = {}
                for kota, sub_idx in df_dki.groupby("admin_name", sort=True).groups.items():
                    gk = gfd_dki.loc[sub_idx, "gfd_flooded_any"].fillna(False).astype(bool)
                    bk = bpbd_dki.loc[sub_idx, "bpbd_flood_any"].fillna(False).astype(bool)
                    kota_breakdown[str(kota)] = {
                        "n_cells": int(len(sub_idx)),
                        "gfd_flood_rate": round(float(gk.mean()), 4),
                        "bpbd_flood_rate": round(float(bk.mean()), 4),
                        "median_elev_m": round(float(df_dki.loc[sub_idx, "elev_mean_m"].median()), 2)
                        if "elev_mean_m" in df_dki.columns
                        else None,
                    }
                cross["by_kota"] = kota_breakdown

            report["cross_benchmark_agreement_dki"] = cross

        # Upgrade 2: Observed flood burden inside vs. outside held-out Pergub 90 settlements
        if pergub90_gdf is not None and not pergub90_gdf.empty and n_cov > 0:
            report["pergub90_observed_flood_audit"] = audit_observed_floods_by_settlement(
                df_dki,
                bpbd_dki,
                pergub90_gdf,
                gfd_dki=gfd_aligned.loc[cov_mask] if gfd_aligned is not None else None,
                chronic_days_threshold=chronic_days_threshold,
                material_share_threshold=material_share_threshold,
            )

    return report


def run_flood_validation_pipeline(
    *,
    ucvi_config_path: str | Path = "configs/ucvi.yaml",
    scored_path: str | Path = "data/processed/ucvi_scored_h3_res8.parquet",
    gfd_cache_path: str | Path = "data/validation/gfd_flood_h3_res8.parquet",
    bpbd_geojson_path: str | Path = "data/validation/bpbd_dki_histori_banjir_2021_2024.geojson",
    bpbd_cache_path: str | Path = "data/validation/bpbd_dki_flood_h3_res8.parquet",
    pergub90_path: str | Path | None = "data/validation/dki_rw_kumuh_pergub90.geojson",
    report_path: str | Path = "reports/ucvi_flood_validation.json",
    force: bool = False,
) -> dict[str, Any]:
    """End-to-end Ticket 04 runner: ingest/cache GFD + BPBD DKI and emit validation JSON."""
    ucvi_cfg = load_ucvi_config(ucvi_config_path)
    df_scored = pd.read_parquet(scored_path)
    if df_scored.index.name != "h3_index" and "h3_index" in df_scored.columns:
        df_scored = df_scored.set_index("h3_index")

    all_cells = list(df_scored.index)
    if "municipality_group" in df_scored.columns:
        dki_cells = list(df_scored.index[df_scored["municipality_group"] == "dki_jakarta"])
    else:
        raise ValueError("Scored parquet must contain 'municipality_group' (run Ticket 03 first)")

    gfd_df = load_or_build_gfd_flood(all_cells, ucvi_cfg, cache_path=gfd_cache_path, force=force)
    bpbd_df = load_or_build_bpbd_flood(
        all_cells,
        dki_cells,
        geojson_path=bpbd_geojson_path,
        cache_path=bpbd_cache_path,
        utm_crs=str(ucvi_cfg["spatial"].get("utm_crs", "EPSG:32748")),
        force=force,
    )

    pergub_gdf = None
    if pergub90_path is not None and Path(pergub90_path).exists():
        import geopandas as gpd

        pergub_gdf = gpd.read_file(pergub90_path)

    report = validate_flood_hazard(df_scored, gfd_df, bpbd_df, pergub90_gdf=pergub_gdf)
    report["artifacts"] = {
        "gfd_parquet": str(gfd_cache_path),
        "bpbd_geojson": str(bpbd_geojson_path),
        "bpbd_parquet": str(bpbd_cache_path),
        "pergub90_geojson": str(pergub90_path) if pergub_gdf is not None else None,
    }

    out = Path(report_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(report, indent=2, allow_nan=False) + "\n")
    logger.info("Wrote flood validation report -> %s", out)
    return report


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    parser = argparse.ArgumentParser(description="Run Ticket 04 observed flood validation pipeline.")
    parser.add_argument("--config", default="configs/ucvi.yaml")
    parser.add_argument("--scored", default="data/processed/ucvi_scored_h3_res8.parquet")
    parser.add_argument("--report", default="reports/ucvi_flood_validation.json")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()

    run_flood_validation_pipeline(
        ucvi_config_path=args.config,
        scored_path=args.scored,
        report_path=args.report,
        force=args.force,
    )


if __name__ == "__main__":
    main()
