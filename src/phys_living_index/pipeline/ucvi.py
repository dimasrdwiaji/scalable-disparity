"""
Unified Offline UCVI Phase 1 Pipeline Entrypoint (ADR 0007, Ticket 07):
Orchestrates the entire zero-ML Phase 1 workflow deterministically from cached files:
  1. Strictly clipped Jabodetabek + Karawang feature assembly (`assemble_ucvi_features`)
  2. Unified `MPI+` composite + 37-point interior simplex sensitivity (`compute_ucvi_composite` / `run_composite_sensitivity`)
  3. Hexagonal inequality, LISA, and held-out DKI Pergub 90 & Karawang KOTAKU audit (`justice`)
  4. Independent multi-regime observed flood check (`GFD 250 m` + `BPBD DKI`, no `inaRISK`)
  5. Transparent zero-ML diagnostics (pillar overlap, LOO tagged `index_sensitivity_not_causation`,
     37-point simplex persistence + equity sweep, deterministic typologies, municipality summary)
  6. Paper-ready CSV & LaTeX tables (Tables 2-7) and colorblind-safe ~150 DPI maps (Figures 3-6)
"""

from __future__ import annotations

import argparse
import json
import logging
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import geopandas as gpd
import numpy as np
import pandas as pd

from ..data.gee import write_table_with_provenance
from ..ucvi.composite import compute_ucvi_composite, run_composite_sensitivity
from ..ucvi.data import assemble_ucvi_features, load_ucvi_config
from ..ucvi.diagnostics import run_diagnostics_pipeline
from ..ucvi.justice import (
    MAINLAND_DKI_NAMES,
    assign_municipalities,
    compute_hexagonal_inequality,
    run_climate_justice_audit,
)
from ..ucvi.review_diagnostics import run_review_diagnostics_pipeline
from ..ucvi.validation import validate_flood_hazard
from ..viz.ucvi_maps import DEFAULT_DPI, generate_all_ucvi_maps
from ..viz.ucvi_tables import generate_all_ucvi_tables

logger = logging.getLogger(__name__)


def _write_json_lf(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(payload, indent=2, allow_nan=False) + "\n")


def run_ucvi_pipeline(
    config_path: str | Path = "configs/ucvi.yaml",
    *,
    layer_dir: str | Path = "data/interim/layers",
    admin_geojson: str | Path | None = None,
    pergub90_geojson: str | Path = "data/validation/dki_rw_kumuh_pergub90.geojson",
    kotaku_karawang_geojson: str | Path = "data/validation/kotaku_sk_kumuh_karawang.geojson",
    gfd_parquet: str | Path = "data/validation/gfd_flood_h3_res8.parquet",
    bpbd_parquet: str | Path = "data/validation/bpbd_dki_flood_h3_res8.parquet",
    processed_dir: str | Path = "data/processed",
    reports_dir: str | Path = "reports",
    render_tables: bool = True,
    render_figures: bool = True,
    dpi: int = DEFAULT_DPI,
    ring_k: int | None = None,
    min_ring_cells: int | None = None,
) -> dict[str, Any]:
    """
    Runs the complete Phase 1 UCVI offline pipeline end-to-end from cached files.
    Zero Earth Engine calls; zero ML; never modifies `latex/` or `docs/manuscript/`.
    """
    ucvi_cfg = load_ucvi_config(config_path)
    processed_dir = Path(processed_dir)
    reports_dir = Path(reports_dir)
    processed_dir.mkdir(parents=True, exist_ok=True)
    reports_dir.mkdir(parents=True, exist_ok=True)

    # 1. Assemble features & apply strict Jabodetabek + Karawang administrative clip
    adm_path = Path(
        admin_geojson
        if admin_geojson is not None
        else ucvi_cfg["spatial"].get("admin_boundaries_geojson", "data/interim/admin_boundaries_study_area.geojson")
    )
    admin_gdf = gpd.read_file(adm_path)
    df_feat, qa = assemble_ucvi_features(
        layer_dir,
        ucvi_cfg,
        ring_k=ring_k,
        min_ring_cells=min_ring_cells,
        admin_gdf=admin_gdf if bool(ucvi_cfg["spatial"].get("strict_admin_clip", True)) else None,
    )
    if "admin_name" not in df_feat.columns or "municipality_group" not in df_feat.columns:
        muni_df = assign_municipalities(list(df_feat.index), admin_gdf)
        df_feat["admin_name"] = muni_df["admin_name"]
        df_feat["municipality_group"] = muni_df["municipality_group"]
    feat_parquet = processed_dir / "ucvi_features_h3_res8.parquet"
    qa_json = reports_dir / "ucvi_feature_qa.json"
    write_table_with_provenance(df_feat, feat_parquet, {"pipeline": "run_ucvi_pipeline", "adr": "0007", "qa": qa})
    _write_json_lf(qa_json, {"qa": qa})

    # 2. Compute unified MPI+ composite & 37-point interior simplex sensitivity
    df_scored = compute_ucvi_composite(df_feat, ucvi_cfg)
    sens = run_composite_sensitivity(df_scored, ucvi_cfg)
    sens_json = reports_dir / "ucvi_sensitivity.json"
    _write_json_lf(sens_json, sens)

    # 3. Hexagonal inequality, LISA, and held-out Pergub 90 + Karawang KOTAKU audit
    score_cols = [
        "ucvi_score",
        "ucvi_pct",
        "ucvi_hazard",
        "ucvi_exposure",
        "ucvi_vulnerability",
        "ucvi_sub_thermal",
        "ucvi_sub_flood_runoff",
        "ucvi_sub_air_quality",
    ]
    ineq_summary, lisa_df = compute_hexagonal_inequality(df_scored, score_cols, lisa_col="ucvi_score", seed=42)
    for col in lisa_df.columns:
        if pd.api.types.is_bool_dtype(lisa_df[col]):
            df_scored[col] = pd.Series(pd.NA, index=df_scored.index, dtype="boolean")
        else:
            df_scored[col] = np.nan
        df_scored.loc[lisa_df.index, col] = lisa_df[col]

    scored_parquet = processed_dir / "ucvi_scored_h3_res8.parquet"
    write_table_with_provenance(
        df_scored,
        scored_parquet,
        {"pipeline": "run_ucvi_pipeline", "adr": "0007", "modelled_cells": sens["modelled_cells"]},
    )

    audit_cols = [
        "ucvi_score",
        "ucvi_hazard",
        "ucvi_exposure",
        "ucvi_vulnerability",
        "ucvi_sub_thermal",
        "ucvi_sub_flood_runoff",
        "ucvi_sub_air_quality",
        "lst_k",
        "dlst_local_ring_k5",
        "hand_mean_m",
        "lecz_share_lt5m",
        "wc_impervious_share",
        "pm25",
        "res_share_lt50",
        "res_nn_p25",
        "ndvi",
    ]
    crs = str(ucvi_cfg["spatial"].get("utm_crs", "EPSG:32748"))
    p90_gdf = gpd.read_file(pergub90_geojson)
    krw_gdf = gpd.read_file(kotaku_karawang_geojson)

    dki_mask = df_scored["admin_name"].isin(MAINLAND_DKI_NAMES)
    krw_mask = df_scored["admin_name"] == "Kabupaten Karawang"
    dki_audit = run_climate_justice_audit(
        df_scored,
        p90_gdf,
        region_mask=dki_mask,
        score_cols=audit_cols,
        ucvi_cfg=ucvi_cfg,
        overlap_threshold=0.05,
        severity_col="KAT_NUM" if "KAT_NUM" in p90_gdf.columns else None,
        crs=crs,
    )
    krw_audit = run_climate_justice_audit(
        df_scored,
        krw_gdf,
        region_mask=krw_mask,
        score_cols=audit_cols,
        ucvi_cfg=ucvi_cfg,
        overlap_threshold=0.01,
        crs=crs,
    )
    krw_audit_5pct = run_climate_justice_audit(
        df_scored,
        krw_gdf,
        region_mask=krw_mask,
        score_cols=["ucvi_score", "ucvi_hazard", "ucvi_exposure", "ucvi_vulnerability"],
        ucvi_cfg=ucvi_cfg,
        overlap_threshold=0.05,
        crs=crs,
    )

    mod = df_scored[df_scored["is_modelled"].fillna(False).astype(bool)]
    muni_breakdown = {}
    for m_name, grp in mod.groupby("municipality_group"):
        muni_breakdown[str(m_name)] = {
            "cells": int(len(grp)),
            "ucvi_median": round(float(grp["ucvi_score"].median()), 2),
            "ucvi_p90": round(float(grp["ucvi_score"].quantile(0.90)), 2),
            "hazard_median": round(float(grp["ucvi_hazard"].median()), 2),
            "exposure_median": round(float(grp["ucvi_exposure"].median()), 2),
            "vulnerability_median": round(float(grp["ucvi_vulnerability"].median()), 2),
            "top10_global_cells": int((grp["ucvi_score"] >= mod["ucvi_score"].quantile(0.90)).sum()),
            "lisa_hh_cells": int(grp["lisa_ucvi_hh"].fillna(False).sum()),
        }

    justice_payload = {
        "hexagonal_inequality": ineq_summary,
        "lisa_ucvi_summary": {
            "modelled_cells": int(len(mod)),
            "hh_cells": int(mod["lisa_ucvi_hh"].fillna(False).sum()),
            "ll_cells": int(mod["lisa_ucvi_ll"].fillna(False).sum()),
        },
        "municipality_breakdown": muni_breakdown,
        "dki_pergub90_audit": dki_audit,
        "karawang_kotaku_audit": krw_audit,
        "karawang_kotaku_audit_5pct_sensitivity": krw_audit_5pct,
    }
    justice_json = reports_dir / "ucvi_justice_audit.json"
    justice_csv = reports_dir / "ucvi_justice_summary.csv"
    _write_json_lf(justice_json, justice_payload)
    j_rows = []
    for bench_name, audit_obj in [("dki_pergub90", dki_audit), ("karawang_kotaku", krw_audit)]:
        for col, stats in audit_obj["metrics"].items():
            j_rows.append({"benchmark": bench_name, "metric": col, **stats})
    pd.DataFrame(j_rows).to_csv(justice_csv, index=False, lineterminator="\n")

    # 4. Independent multi-regime observed flood check (offline from cached GFD & BPBD parquets)
    gfd_df = pd.read_parquet(gfd_parquet)
    if gfd_df.index.name != "h3_index" and "h3_index" in gfd_df.columns:
        gfd_df = gfd_df.set_index("h3_index")
    bpbd_df = pd.read_parquet(bpbd_parquet)
    if bpbd_df.index.name != "h3_index" and "h3_index" in bpbd_df.columns:
        bpbd_df = bpbd_df.set_index("h3_index")
    val_report = validate_flood_hazard(df_scored, gfd_df, bpbd_df, pergub90_gdf=p90_gdf)
    val_report["artifacts"] = {
        "gfd_parquet": str(gfd_parquet),
        "bpbd_parquet": str(bpbd_parquet),
        "pergub90_geojson": str(pergub90_geojson),
    }
    val_json = reports_dir / "ucvi_flood_validation.json"
    _write_json_lf(val_json, val_report)

    # 5. Transparent zero-ML diagnostics
    diag_parquet = processed_dir / "ucvi_diagnostics_h3_res8.parquet"
    diag_json = reports_dir / "ucvi_diagnostics.json"
    pillars_csv = reports_dir / "ucvi_weight_simplex_pillars.csv"
    hazards_csv = reports_dir / "ucvi_weight_simplex_hazards.csv"
    diag_payload = run_diagnostics_pipeline(
        ucvi_config_path=config_path,
        scored_path=scored_parquet,
        pergub90_path=pergub90_geojson,
        kotaku_karawang_path=kotaku_karawang_geojson,
        gfd_cache_path=gfd_parquet,
        bpbd_cache_path=bpbd_parquet,
        output_parquet=diag_parquet,
        diagnostics_json=diag_json,
        pillars_simplex_csv=pillars_csv,
        hazards_simplex_csv=hazards_csv,
    )

    # 5b. Peer-review diagnostic re-analyses (missing-LST attrition, VIF/beyond-density,
    # effective variance weights, urban-matched Karawang, spatial p_eff, local APBD rankings)
    review_json = reports_dir / "ucvi_review_fixes.json"
    spotcheck_csv = reports_dir / "ucvi_industrial_roof_spotcheck_30tiles.csv"
    run_review_diagnostics_pipeline(
        ucvi_config_path=config_path,
        diagnostics_parquet=diag_parquet,
        pergub90_path=pergub90_geojson,
        kotaku_karawang_path=kotaku_karawang_geojson,
        gfd_parquet=gfd_parquet,
        bpbd_parquet=bpbd_parquet,
        buildings_parquet=Path(layer_dir) / "buildings.parquet",
        spotcheck_csv=spotcheck_csv,
        output_json=review_json,
    )

    # 6. Paper-ready tables (Tables 2-8) & colorblind-safe data maps (Figures 3-6)
    tables_manifest: dict[str, dict[str, str]] = {}
    if render_tables:
        tables_manifest = generate_all_ucvi_tables(
            sensitivity_json=sens_json,
            justice_json=justice_json,
            validation_json=val_json,
            diagnostics_json=diag_json,
            diagnostics_parquet=diag_parquet,
            review_json=review_json,
            output_dir=reports_dir / "tables",
        )

    figures_manifest: dict[str, str] = {}
    if render_figures:
        figures_manifest = generate_all_ucvi_maps(
            diagnostics_parquet=diag_parquet,
            admin_geojson=adm_path,
            pillars_simplex_csv=pillars_csv,
            hazards_simplex_csv=hazards_csv,
            gfd_parquet=gfd_parquet,
            bpbd_parquet=bpbd_parquet,
            pergub90_geojson=pergub90_geojson,
            output_dir=reports_dir / "figures",
            dpi=dpi,
        )

    return {
        "modelled_cells": int(diag_payload["modelled_cells"]),
        "artifacts": {
            "features_parquet": str(feat_parquet),
            "scored_parquet": str(scored_parquet),
            "diagnostics_parquet": str(diag_parquet),
            "feature_qa_json": str(qa_json),
            "sensitivity_json": str(sens_json),
            "justice_json": str(justice_json),
            "justice_csv": str(justice_csv),
            "flood_validation_json": str(val_json),
            "diagnostics_json": str(diag_json),
            "review_fixes_json": str(review_json),
            "pillars_simplex_csv": str(pillars_csv),
            "hazards_simplex_csv": str(hazards_csv),
        },
        "tables": tables_manifest,
        "figures": figures_manifest,
    }


def run_ucvi_pipeline_cli(argv: Sequence[str] | None = None) -> dict[str, Any]:
    parser = argparse.ArgumentParser(description="Run unified offline UCVI Phase 1 pipeline (ADR 0007)")
    parser.add_argument("--config", default="configs/ucvi.yaml")
    parser.add_argument("--layer-dir", default="data/interim/layers")
    parser.add_argument("--admin-geojson", default=None)
    parser.add_argument("--pergub90-geojson", default="data/validation/dki_rw_kumuh_pergub90.geojson")
    parser.add_argument("--kotaku-karawang-geojson", default="data/validation/kotaku_sk_kumuh_karawang.geojson")
    parser.add_argument("--gfd-parquet", default="data/validation/gfd_flood_h3_res8.parquet")
    parser.add_argument("--bpbd-parquet", default="data/validation/bpbd_dki_flood_h3_res8.parquet")
    parser.add_argument("--processed-dir", default="data/processed")
    parser.add_argument("--reports-dir", default="reports")
    parser.add_argument("--skip-tables", action="store_true")
    parser.add_argument("--skip-figures", action="store_true")
    parser.add_argument("--dpi", type=int, default=DEFAULT_DPI)
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    return run_ucvi_pipeline(
        config_path=args.config,
        layer_dir=args.layer_dir,
        admin_geojson=args.admin_geojson,
        pergub90_geojson=args.pergub90_geojson,
        kotaku_karawang_geojson=args.kotaku_karawang_geojson,
        gfd_parquet=args.gfd_parquet,
        bpbd_parquet=args.bpbd_parquet,
        processed_dir=args.processed_dir,
        reports_dir=args.reports_dir,
        render_tables=not args.skip_tables,
        render_figures=not args.skip_figures,
        dpi=args.dpi,
    )


if __name__ == "__main__":
    run_ucvi_pipeline_cli()
