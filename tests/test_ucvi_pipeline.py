"""
Offline end-to-end integration tests for Ticket 07 (`run_ucvi_pipeline`, `ucvi_tables`, `ucvi_maps`):
- Runs `run_ucvi_pipeline()` on synthetic cached H3 Res-8 layers, admin boundaries (Jakarta Pusat +
  Jakarta Selatan + Kabupaten Karawang + out-of-study Cianjur), Pergub 90, Karawang KOTAKU, and
  GFD/BPBD flood parquets
- Verifies strict study-area clipping, exact 37-row simplex CSVs, JSON report schemas, Tables 2-7
  (both CSV and LaTeX .tex with locked terminology and zero raw code variable names), and Figures 3-6
  (valid non-empty PNGs rendered in EPSG:32748)
"""

import re
from pathlib import Path

import geopandas as gpd
import h3
import numpy as np
import pandas as pd
import yaml
from PIL import Image
from shapely.geometry import Polygon

from phys_living_index.pipeline.ucvi import run_ucvi_pipeline
from phys_living_index.viz.ucvi_tables import _tex_escape

REPO_ROOT = Path(__file__).resolve().parents[1]


def _build_synthetic_pipeline_inputs(tmp_path: Path) -> dict[str, Path]:
    layer_dir = tmp_path / "layers"
    layer_dir.mkdir(parents=True, exist_ok=True)

    # 3 study-area pockets (Jakarta Utara, Jakarta Selatan, Karawang) + 1 out-of-study pocket (Cianjur)
    c_utara = h3.latlng_to_cell(-6.12, 106.85, 8)
    c_selatan = h3.latlng_to_cell(-6.27, 106.83, 8)
    c_krw = h3.latlng_to_cell(-6.31, 107.30, 8)
    c_out = h3.latlng_to_cell(-6.82, 107.14, 8)

    utara = sorted(list(h3.grid_disk(c_utara, 2)))[:14]
    selatan = sorted(list(h3.grid_disk(c_selatan, 2)))[:14]
    krw = sorted(list(h3.grid_disk(c_krw, 2)))[:14]
    outside = sorted(list(h3.grid_disk(c_out, 1)))[:7]

    cells = utara + selatan + krw + outside
    idx = pd.Index(cells, name="h3_index")
    n = len(cells)
    rng = np.random.default_rng(19)
    grad = np.linspace(0.05, 0.95, n)

    pd.DataFrame({"smod_code": np.where(grad > 0.3, 30, 22)}, index=idx).to_parquet(
        layer_dir / "settlement_class.parquet"
    )
    pd.DataFrame(
        {
            "building_count": (120 + 2500 * grad).astype(int),
            "residential_building_count": (100 + 2200 * grad).astype(int),
            "res_share_lt50": np.clip(0.15 + 0.70 * grad, 0.0, 1.0),
            "res_nn_p25": 15.0 - 10.0 * grad,
            "building_compactness": np.full(n, 0.78),
        },
        index=idx,
    ).to_parquet(layer_dir / "buildings.parquet")
    pd.DataFrame(
        {
            "lst_k": 304.0 + 11.0 * grad + rng.normal(0, 0.2, n),
            "lst_n_clear": np.full(n, 10.0),
            "lst_valid_frac": np.full(n, 0.98),
            "lst_tier": np.ones(n, dtype=int),
        },
        index=idx,
    ).to_parquet(layer_dir / "landsat.parquet")
    pd.DataFrame(
        {
            "ndvi": 0.55 - 0.45 * grad,
            "s2_n_clear": np.full(n, 12.0),
            "s2_valid_frac": np.full(n, 0.99),
            "s2_tier": np.ones(n, dtype=int),
        },
        index=idx,
    ).to_parquet(layer_dir / "sentinel2.parquet")
    pd.DataFrame(
        {
            "jrc_water_occurrence": np.clip(0.35 * grad, 0.0, 1.0),
            "jrc_water_seasonality": np.clip(4.0 * grad, 0.0, 12.0),
            "jrc_water_recurrence": np.clip(0.40 * grad, 0.0, 1.0),
        },
        index=idx,
    ).to_parquet(layer_dir / "jrc_water.parquet")
    pd.DataFrame({"pm25": 24.0 + 22.0 * grad}, index=idx).to_parquet(layer_dir / "pm25.parquet")
    pd.DataFrame(
        {
            "hand_mean_m": 18.0 - 16.0 * grad,
            "hand_p10_m": 12.0 - 11.0 * grad,
            "hand_share_lt2m": np.clip(grad, 0.0, 1.0),
        },
        index=idx,
    ).to_parquet(layer_dir / "hand.parquet")
    pd.DataFrame(
        {
            "elev_mean_m": np.concatenate([np.full(14, 3.0), np.full(14, 22.0), np.full(14, 15.0), np.full(7, 80.0)]),
            "lecz_share_lt5m": np.concatenate([np.full(14, 0.85), np.full(14, 0.0), np.full(14, 0.35), np.full(7, 0.0)]),
            "dist_coast_km": np.linspace(1.0, 40.0, n),
        },
        index=idx,
    ).to_parquet(layer_dir / "lecz.parquet")
    pd.DataFrame(
        {
            "wc_impervious_share": np.clip(0.20 + 0.72 * grad, 0.0, 1.0),
            "wc_veg_share": np.clip(0.65 - 0.55 * grad, 0.0, 1.0),
            "wc_water_share": np.full(n, 0.03),
        },
        index=idx,
    ).to_parquet(layer_dir / "worldcover.parquet")

    def _union_cells(cell_list: list[str]):
        return gpd.GeoSeries(
            [Polygon([(lng, lat) for lat, lng in h3.cell_to_boundary(c)]) for c in cell_list],
            crs="EPSG:4326",
        ).union_all()

    admin_gdf = gpd.GeoDataFrame(
        {
            "clean_name": ["Jakarta Utara", "Jakarta Selatan", "Kabupaten Karawang", "Cianjur"],
            "geometry": [_union_cells(utara), _union_cells(selatan), _union_cells(krw), _union_cells(outside)],
        },
        crs="EPSG:4326",
    )
    admin_path = tmp_path / "admin.geojson"
    admin_gdf.to_file(admin_path, driver="GeoJSON")

    # Held-out settlement polygons
    p90_cells = utara[:5] + selatan[:5]
    p90_gdf = gpd.GeoDataFrame(
        {"rw_id": list(range(len(p90_cells))), "KAT_NUM": [3, 4, 2, 3, 4, 3, 2, 4, 3, 2]},
        geometry=[Polygon([(lng, lat) for lat, lng in h3.cell_to_boundary(c)]) for c in p90_cells],
        crs="EPSG:4326",
    )
    p90_path = tmp_path / "pergub90.geojson"
    p90_gdf.to_file(p90_path, driver="GeoJSON")

    krw_inf = krw[-5:]
    krw_gdf = gpd.GeoDataFrame(
        {"rt_id": list(range(len(krw_inf)))},
        geometry=[Polygon([(lng, lat) for lat, lng in h3.cell_to_boundary(c)]) for c in krw_inf],
        crs="EPSG:4326",
    )
    krw_path = tmp_path / "kotaku_krw.geojson"
    krw_gdf.to_file(krw_path, driver="GeoJSON")

    # Synthetic GFD & BPBD flood caches
    gfd_flooded = [i % 4 == 0 for i in range(n)]
    gfd_df = pd.DataFrame(
        {
            "gfd_flooded_any": gfd_flooded,
            "gfd_flood_frac": [0.35 if f else 0.0 for f in gfd_flooded],
            "gfd_event_count": [2.0 if f else 0.0 for f in gfd_flooded],
        },
        index=idx,
    )
    gfd_path = tmp_path / "gfd.parquet"
    gfd_df.to_parquet(gfd_path)

    in_dki = [c in set(utara + selatan) for c in cells]
    bpbd_flood = [in_dki[i] and (i % 2 == 0) for i in range(n)]
    bpbd_days = [6.0 if (in_dki[i] and i % 4 == 0) else (2.0 if bpbd_flood[i] else 0.0) for i in range(n)]
    bpbd_df = pd.DataFrame(
        {
            "bpbd_in_coverage": in_dki,
            "bpbd_flood_any": bpbd_flood,
            "bpbd_flood_share": [0.18 if f else 0.0 for f in bpbd_flood],
            "bpbd_event_count": bpbd_days,
            "bpbd_event_count_max": bpbd_days,
        },
        index=idx,
    )
    bpbd_path = tmp_path / "bpbd.parquet"
    bpbd_df.to_parquet(bpbd_path)

    return {
        "layer_dir": layer_dir,
        "admin": admin_path,
        "pergub90": p90_path,
        "kotaku_krw": krw_path,
        "gfd": gfd_path,
        "bpbd": bpbd_path,
    }


def test_run_ucvi_pipeline_end_to_end_tables_and_maps(tmp_path):
    inputs = _build_synthetic_pipeline_inputs(tmp_path)
    out = run_ucvi_pipeline(
        config_path=REPO_ROOT / "configs" / "ucvi.yaml",
        layer_dir=inputs["layer_dir"],
        admin_geojson=inputs["admin"],
        pergub90_geojson=inputs["pergub90"],
        kotaku_karawang_geojson=inputs["kotaku_krw"],
        gfd_parquet=inputs["gfd"],
        bpbd_parquet=inputs["bpbd"],
        processed_dir=tmp_path / "processed",
        reports_dir=tmp_path / "reports",
        render_tables=True,
        render_figures=True,
        dpi=90,
        ring_k=2,
        min_ring_cells=4,
    )

    # Strict clip drops the 7 outside Cianjur cells -> exact 42 modelled cells
    assert out["modelled_cells"] == 42

    # Verify all core artifacts exist
    for key, p_str in out["artifacts"].items():
        assert Path(p_str).exists(), f"Missing artifact {key}: {p_str}"

    # Verify both simplex CSVs have exact 37 rows
    for csv_key in ("pillars_simplex_csv", "hazards_simplex_csv"):
        sdf = pd.read_csv(out["artifacts"][csv_key])
        assert len(sdf) == 37

    # Verify Tables 2-8 (both CSV & LaTeX .tex) + plain-English / ADR 0007 rules
    assert set(out["tables"].keys()) == {"table2", "table3", "table4", "table5", "table6", "table7", "table8"}
    raw_code_tokens = ("hand_mean_m", "hand_p10_m", "wc_impervious_share", "res_nn_p25", "dlst_local_ring_k5")
    for t_key, t_info in out["tables"].items():
        csv_p = Path(t_info["csv"])
        tex_p = Path(t_info["tex"])
        assert csv_p.exists() and csv_p.stat().st_size > 0
        assert tex_p.exists() and tex_p.stat().st_size > 0
        tex_txt = tex_p.read_text(encoding="utf-8")
        for bad_tok in raw_code_tokens:
            assert bad_tok not in tex_txt, f"Raw code token {bad_tok} leaked into {t_key}"
        assert "Built Sensitivity" not in tex_txt
        assert "Physical Vulnerability" not in tex_txt
        assert "†" not in tex_txt, f"Unescaped raw Unicode dagger in {t_key}"
        assert "ug/m3" not in tex_txt, f"Unformatted ASCII ug/m3 in {t_key}"
        assert "\r" not in tex_txt
        # Balanced LaTeX braces check
        depth = 0
        for ch in tex_txt:
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                assert depth >= 0, f"Unbalanced braces in {t_key}"
        assert depth == 0, f"Unbalanced braces in {t_key}"

    t3_txt = Path(out["tables"]["table3"]["tex"]).read_text(encoding="utf-8")
    assert "not statistical significance or physical causation" in t3_txt
    assert r"\textasciicircum" not in t3_txt

    t5_csv = pd.read_csv(out["tables"]["table5"]["csv"])
    expected_t5_cols = [
        "Benchmark & Regime",
        "Tiles (Flooded)",
        "Flood & Runoff",
        "Mean River Ht.",
        "Low River Ht. (p10)",
        "Impervious %",
        "Bldg. Density",
        "Composite UCVI",
    ]
    assert list(t5_csv.columns) == expected_t5_cols
    assert "Predictor Tested" not in t5_csv.columns
    bpbd_rows = t5_csv[t5_csv["Benchmark & Regime"].str.contains("BPBD", regex=False)]
    assert len(bpbd_rows) == 4
    assert (bpbd_rows["Flood & Runoff"].astype(str) != "--").all()
    assert (bpbd_rows["Composite UCVI"].astype(str) != "--").all()

    t8_txt = Path(out["tables"]["table8"]["tex"]).read_text(encoding="utf-8")
    assert "Effective Wt." in t8_txt
    assert "Local APBD Priorities" in t8_txt
    assert "(k=7)" in t8_txt

    # Strict RFC-8259 JSON check (zero bare NaN/Infinity tokens across emitted JSON reports)
    for j_key in ("flood_validation_json", "review_fixes_json", "diagnostics_json"):
        j_txt = Path(out["artifacts"][j_key]).read_text(encoding="utf-8")
        assert re.search(r":\s*(NaN|Infinity|-Infinity)\b", j_txt) is None, f"Invalid JSON token in {j_key}"

    t7_txt = Path(out["tables"]["table7"]["tex"]).read_text(encoding="utf-8")
    assert "42-tile study clip" in t7_txt
    assert r"$\text{km}^2$" in t7_txt

    # Verify Figures 3-6 exist, are valid non-empty PNGs, and carry expected DPI metadata
    assert set(out["figures"].keys()) == {"fig3", "fig4", "fig5", "fig6"}
    for f_key, f_str in out["figures"].items():
        fp = Path(f_str)
        assert fp.exists() and fp.stat().st_size > 5000, f"Invalid figure {f_key}: {fp}"
        assert fp.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
        with Image.open(fp) as im:
            dpi_x, dpi_y = im.info.get("dpi", (0, 0))
            assert abs(dpi_x - 90.0) < 1.0 and abs(dpi_y - 90.0) < 1.0


def test_tex_escape_single_pass_and_strict_clip_false_pipeline(tmp_path):
    assert _tex_escape(r"a\b & 50% <50 m^2 0.74 km^2 PM2.5 MPI+ — ok") == (
        r"a\textbackslash{}b \& 50\% <50 $\text{m}^2$ 0.74 $\text{km}^2$ $\text{PM}_{2.5}$ $\text{MPI}^+$ --- ok"
    )
    assert re.search(r"\\textbackslash\\\{", _tex_escape(r"a\b")) is None

    inputs = _build_synthetic_pipeline_inputs(tmp_path)
    cfg = yaml.safe_load((REPO_ROOT / "configs" / "ucvi.yaml").read_text(encoding="utf-8"))
    cfg["spatial"]["strict_admin_clip"] = False
    cfg_path = tmp_path / "ucvi_unclipped.yaml"
    cfg_path.write_text(yaml.safe_dump(cfg), encoding="utf-8")

    out = run_ucvi_pipeline(
        config_path=cfg_path,
        layer_dir=inputs["layer_dir"],
        admin_geojson=inputs["admin"],
        pergub90_geojson=inputs["pergub90"],
        kotaku_karawang_geojson=inputs["kotaku_krw"],
        gfd_parquet=inputs["gfd"],
        bpbd_parquet=inputs["bpbd"],
        processed_dir=tmp_path / "processed_u",
        reports_dir=tmp_path / "reports_u",
        render_tables=True,
        render_figures=False,
        ring_k=2,
        min_ring_cells=4,
    )
    # Without strict clip, all 49 urban cells (including 7 Cianjur) remain modelled without crashing
    assert out["modelled_cells"] == 49
