"""
Lean Phase 1 Open-Data Evaluation Paper Assets (`feat/ucvi-lean-open-data-paper`):
Generates strictly from existing frozen offline outputs (zero GEE calls, zero ML, zero
sensitivity bloat):
  - `latex/tables/lean_table2_municipal_and_density.tex` (Table 2: Regional + local top-10%
    municipal summary & 1-layer density/imperviousness comparison)
  - `latex/tables/lean_table3_flood_correspondence.tex` (Table 3: Symmetric 6-predictor
    observed flood correspondence matrix across GFD and BPBD regimes)
  - `latex/tables/lean_table4_policy_alignment.tex` (Table 4: Core vs. periphery policy
    and equity alignment with spatially adjusted p_eff and Karawang urban-core matching)
  - `latex/tables/lean_table5_hotspot_profiles.tex` (Table 5: 5 deterministic hotspot
    profiles and initial field-inspection focus)
  - `latex/figures/fig3_equity_core_vs_periphery.png` (Figure 3: 2-panel equity chart —
    DKI density-blind Pergub 90 contrast vs. Karawang urban-matching attenuation)
  - `latex/figures/fig4_typologies_and_local_triage.png` (Figure 4: 2-panel triage figure —
    5-profile Hotspot Typology Map + within-municipality top-10% stacked bar by profile)

Follows `docs/author_style_guide.md` and `academic_writing_style.md` (plain English,
colorblind-safe palettes, ~150 DPI, metric CRS `EPSG:32748`, LF line endings).
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")

import matplotlib.patches as mpatches
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.gridspec import GridSpec

from ..ucvi.review_diagnostics import standardize_admin_display
from .ucvi_maps import (
    DEFAULT_DPI,
    MUNI_DISPLAY,
    STUDY_GROUPS,
    TYPOLOGY_COLORS,
    UTM_CRS,
    _add_north_arrow,
    _add_scale_bar,
    _build_hex_gdf,
    _configure_matplotlib,
    _label_municipalities,
    _load_study_admin,
    _plot_dropped_tiles,
    _style_map_axis,
)
from .ucvi_tables import (
    MUNI_LABELS,
    TABLE5_SYMMETRIC_COLS,
    _fmt,
    _fmt_p,
    _round_half_up,
    _write_table_pair,
)

logger = logging.getLogger(__name__)

TYPOLOGY_SHORT: dict[str, str] = {
    "Multi-Hazard Compound Core": "Multi-Hazard Compound Core",
    "Multi-Hazard (Non-Core)": "Multi-Hazard (Non-Core)",
    "Dense Core (0-1 Top Hazard)": "Dense Core (0-1 Top Hazard)",
    "Morphology-and-Green-Deficit-Led": "Morphology & Green Deficit-Led",
    "Exposure-Led": "Exposure-Led",
}

TYPOLOGY_TRIAGE_FOCUS: dict[str, str] = {
    "Multi-Hazard Compound Core": "Coordinated drainage, cooling, air-quality, and in-situ upgrading review",
    "Multi-Hazard (Non-Core)": "Local flood/drainage and heat/air-quality hazard verification",
    "Dense Core (0-1 Top Hazard)": "Compact housing density and local micro-drainage verification",
    "Morphology-and-Green-Deficit-Led": "Tree canopy, shading, and permeable-surface upgrading check",
    "Exposure-Led": "Densification monitoring and early green-buffer protection",
}


def build_lean_tables(
    *,
    diag: dict[str, Any],
    justice: dict[str, Any],
    sens: dict[str, Any],
    val: dict[str, Any],
    review: dict[str, Any],
    df_diag: pd.DataFrame,
    out_dir: Path,
) -> dict[str, dict[str, str]]:
    """Generates the 4 compact empirical LaTeX/CSV tables (Tables 2-5) for the lean paper."""
    out_dir.mkdir(parents=True, exist_ok=True)
    mod = df_diag[df_diag["is_modelled"].fillna(False).astype(bool)].copy()
    n_mod = int(len(mod))
    q90_reg = float(mod["ucvi_score"].quantile(0.90))

    # --- Lean Table 2: Municipal regional + local summary & 1-layer density benchmark ---
    t2_rows: list[dict[str, Any]] = []
    for m in diag["municipality_summary"]["by_municipality_group"]:
        key = str(m["municipality_group"])
        sub = mod[mod["municipality_group"] == key]
        loc_q90 = float(sub["ucvi_score"].quantile(0.90))
        loc_n = int((sub["ucvi_score"] >= loc_q90).sum())
        reg_n = int((sub["ucvi_score"] >= q90_reg).sum())
        t2_rows.append(
            {
                "Municipality / Baseline": MUNI_LABELS.get(key, key),
                "Urban Tiles": f"{len(sub):,}",
                "Median UCVI": _fmt(float(sub["ucvi_score"].median()), 2),
                "Median H / E / V": (
                    f"{_round_half_up(float(sub['ucvi_hazard'].median()), 1)} / "
                    f"{_round_half_up(float(sub['ucvi_exposure'].median()), 1)} / "
                    f"{_round_half_up(float(sub['ucvi_vulnerability'].median()), 1)}"
                ),
                "Regional Top-10%": f"{reg_n:,} ({_round_half_up(100.0 * reg_n / len(sub), 1)}%)",
                "Local Top-10% (Cutoff)": f"{loc_n:,} (>={_round_half_up(loc_q90, 2)})",
            }
        )

    u_sum = sens["ucvi_summary"]
    t2_rows.append(
        {
            "Municipality / Baseline": "Study Area Total",
            "Urban Tiles": f"{n_mod:,}",
            "Median UCVI": _fmt(u_sum["median"], 2),
            "Median H / E / V": "--",
            "Regional Top-10%": f"{int((mod['ucvi_score'] >= q90_reg).sum()):,} (10.0%)",
            "Local Top-10% (Cutoff)": f"{sum(int((mod[mod['municipality_group'] == k]['ucvi_score'] >= mod[mod['municipality_group'] == k]['ucvi_score'].quantile(0.90)).sum()) for k in MUNI_LABELS):,} (by city)",
        }
    )

    sp_base = review["collinearity_and_beyond_density"]["single_proxy_baselines"]
    t2_rows.append(
        {
            "Municipality / Baseline": "  Single-Layer Check: Impervious Cover",
            "Urban Tiles": f"{n_mod:,}",
            "Median UCVI": f"rho = {_round_half_up(sp_base['wc_impervious_share']['spearman_vs_ucvi'], 3)}",
            "Median H / E / V": "vs. 12-layer UCVI",
            "Regional Top-10%": f"Overlap {_round_half_up(sp_base['wc_impervious_share']['top10_jaccard_vs_ucvi'], 3)}",
            "Local Top-10% (Cutoff)": "Tracks urban core",
        }
    )
    t2_rows.append(
        {
            "Municipality / Baseline": "  Single-Layer Check: Building Density",
            "Urban Tiles": f"{n_mod:,}",
            "Median UCVI": f"rho = {_round_half_up(sp_base['res_building_density_km2']['spearman_vs_ucvi'], 3)}",
            "Median H / E / V": "vs. 12-layer UCVI",
            "Regional Top-10%": f"Overlap {_round_half_up(sp_base['res_building_density_km2']['top10_jaccard_vs_ucvi'], 3)}",
            "Local Top-10% (Cutoff)": "Tracks urban core",
        }
    )

    ind_sp = diag["pillar_overlap"]["indicator_uniformity_and_spread"]
    lst_sp = ind_sp["lst_k"]
    sp_p = diag["pillar_overlap"]["pairwise_spearman"]
    att = review["missing_lst_attrition"]
    t2_note = (
        f"Computed across {n_mod:,} complete urban tiles clipped strictly to Jabodetabek and Karawang "
        f"(excluding {att['dropped_in_area_cells']:,} incomplete tiles, {att['dropped_missing_lst_cells']:,} missing dry-season surface temperature). "
        "Pillars are Environmental Hazard (H), Residential Exposure (E), and Neighborhood Morphology and Green Buffering (V). "
        f"Inter-pillar Spearman rho: H-E = {_round_half_up(sp_p['hazard__vs__exposure']['spearman_rho'], 2)}, "
        f"H-V = {_round_half_up(sp_p['hazard__vs__vulnerability']['spearman_rho'], 2)}, "
        f"E-V = {_round_half_up(sp_p['exposure__vs__vulnerability']['spearman_rho'], 2)}; "
        "within Hazard, flood susceptibility correlates weakly with daytime heat (0.19) and PM2.5 (0.11). "
        "Single-layer checks report Spearman rank correlation and top-decile Jaccard overlap (shared top-10% tiles divided by union) against composite UCVI. "
        f"Absolute physical context: 100% of tiles exceed the WHO annual PM2.5 guideline of 15 ug/m3 (17.6-65.3 ug/m3, median 29.6 ug/m3); "
        f"dry-season daytime surface temperature spans {_round_half_up(lst_sp['min_c'], 1)}-{_round_half_up(lst_sp['max_c'], 1)} °C "
        f"(median {_round_half_up(lst_sp['median_c'], 1)} °C, 90th percentile {_round_half_up(lst_sp['p90_c'], 1)} °C)."
    )
    t2 = _write_table_pair(
        pd.DataFrame(t2_rows),
        csv_path=out_dir / "lean_table2_municipal_and_density.csv",
        tex_path=out_dir / "lean_table2_municipal_and_density.tex",
        caption="Regional and within-municipality UCVI screening summaries across Jabodetabek and Karawang, alongside single-layer imperviousness and building-density comparisons.",
        label="tab:lean_municipal_summary",
        col_spec="lrrccc",
        footnote=t2_note,
    )

    # --- Lean Table 3: Symmetric 6-predictor flood correspondence matrix ---
    t3_rows: list[dict[str, Any]] = []

    def _add_flood_row(label: str, n_c: int, n_p: int, prev: float, m_map: dict[str, Any]) -> None:
        rec: dict[str, Any] = {
            "Observed Flood Record & Regime": label,
            "Tiles (Flooded)": f"{n_c:,} ({n_p:,}; {_round_half_up(100.0 * prev, 1)}%)",
        }
        for col_key, col_hdr in TABLE5_SYMMETRIC_COLS:
            m = m_map.get(col_key)
            rec[col_hdr] = _round_half_up(m["roc_auc"], 3) if (m and m.get("roc_auc") is not None) else "--"
        t3_rows.append(rec)

    gfd = val["benchmarks"]["gfd_regional"]
    _add_flood_row(
        "Satellite Floods (GFD 250 m) — Full Region",
        int(gfd["n_covered_cells"]),
        int(gfd["n_flooded_cells"]),
        float(gfd["prevalence"]),
        gfd["metrics"],
    )
    for mk in ("tangerang", "bekasi", "karawang", "dki_jakarta", "bogor", "depok"):
        mv = gfd["by_municipality"][mk]
        tag = "*" if mk == "depok" else ""
        _add_flood_row(
            f"  Within {MUNI_LABELS[mk]}{tag}",
            int(mv["n_cells"]),
            int(mv["n_flooded"]),
            float(mv["prevalence"]),
            mv["metrics"],
        )

    bpbd = val["benchmarks"]["bpbd_dki"]
    _add_flood_row(
        "Municipal Logs (BPBD DKI, 2021-2024) — All DKI",
        int(bpbd["n_covered_cells"]),
        int(bpbd["n_flooded_cells"]),
        float(bpbd["prevalence"]),
        bpbd["metrics"],
    )
    for r_key, r_lbl in (
        ("coastal_polder_zone", "  Coastal Polder Zone (North + Central)"),
        ("inland_river_zone", "  Inland River Zone (South + East + West)"),
    ):
        rg = bpbd["by_regime"][r_key]
        _add_flood_row(r_lbl, int(rg["n_cells"]), int(rg["n_flooded"]), float(rg["prevalence"]), rg["metrics"])
    chr_t = bpbd["severity_tiers"]["chronic_ge5_days"]
    _add_flood_row(
        "  Chronic Recurring Floods (>=5 days)",
        int(chr_t["n_cells"]),
        int(chr_t["n_positive"]),
        float(chr_t["prevalence"]),
        chr_t["metrics"],
    )

    cross = val["cross_benchmark_agreement_dki"]
    dep_m = gfd["by_municipality"]["depok"]["metrics"]["ucvi_sub_flood_runoff"]
    t3_note = (
        "Values are symmetric ROC-AUC discrimination scores (0.50 = random chance; <0.50 = inverted ranking) evaluated identically across all six predictors without predictor switching. "
        "Modeled national hazard rasters (inaRISK) were excluded to avoid circular validation. "
        f"Selected 95% confidence intervals: GFD Full Flood & Runoff = 0.886 (0.874-0.899), Impervious % = 0.249 (0.237-0.262), Composite UCVI = 0.346 (0.330-0.361); "
        f"BPBD All Flood & Runoff = 0.374 (0.335-0.413), Bldg. Density = 0.601 (0.560-0.642), Composite UCVI = 0.561 (0.519-0.602). "
        f"Inside mainland DKI Jakarta ({cross['n_dki_cells']} tiles), GFD (n={cross['gfd_flooded_cells']}) and BPBD (n={cross['bpbd_flooded_cells']}) "
        f"overlap on only {cross['both_flooded_cells']} tiles (Jaccard overlap = {_round_half_up(cross['jaccard_overlap'], 3)}). "
        f"*Depok recorded only 2 flooded tiles out of 275 in GFD (Mann-Whitney U = {_round_half_up(dep_m['mw_u'], 1)}, p = {_fmt_p(dep_m['mw_p'])}). "
        "Low routine BPBD prevalence in North Jakarta reflects active pumping and seawalls rather than low coastal subsidence or levee risk."
    )
    t3 = _write_table_pair(
        pd.DataFrame(t3_rows),
        csv_path=out_dir / "lean_table3_flood_correspondence.csv",
        tex_path=out_dir / "lean_table3_flood_correspondence.tex",
        caption="Symmetric six-predictor correspondence (ROC-AUC) with observed regional satellite floods (GFD, 2000-2018) and municipal Jakarta flood logs (BPBD, 2021-2024).",
        label="tab:lean_flood_correspondence",
        col_spec="lcrrrrrr",
        footnote=t3_note,
    )

    # --- Lean Table 4: Policy & Equity Alignment (DKI Pergub 90 + Karawang full & urban-core matched) ---
    sem = review["spatial_equity_and_urban_matching"]
    dki_eff = sem["dki_pergub90_pillar_eff_p"]
    krw_eff = sem["karawang_kotaku_pillar_eff_p"]
    krw30 = sem["karawang_kotaku_smod30_matched"]

    t4_rows: list[dict[str, Any]] = []
    for bench_lbl, j_key, eff_map in (
        ("DKI Jakarta (Pergub 90, >=5% overlap)", "dki_pergub90_audit", dki_eff),
        ("Karawang All (KOTAKU, >=1% overlap)", "karawang_kotaku_audit", krw_eff),
    ):
        aud = justice[j_key]
        for col, name in (
            ("ucvi_score", f"{bench_lbl}: Composite UCVI"),
            ("ucvi_hazard", "  Environmental Hazard (H)"),
            ("ucvi_exposure", "  Residential Exposure (E)"),
            ("ucvi_vulnerability", "  Morphology & Green Buffering (V)"),
        ):
            st = aud["metrics"][col]
            ep = eff_map[col]
            t4_rows.append(
                {
                    "Jurisdiction & Dimension": name,
                    "Inside / Outside": f"{aud['n_inside']} / {aud['n_outside']}",
                    "Median Diff": _fmt(st["median_diff"], 2, signed=True),
                    "Effect Size": f"delta {_fmt(st['cliffs_delta'], 3, signed=True)}",
                    "p (naive)": _fmt_p(st["mannwhitney_p"]),
                    "p_eff (n_eff)": f"{_fmt_p(ep['eff_p'])} ({_round_half_up(ep['n_eff'], 0)})",
                    "Top-10% Conc.": f"{_round_half_up(st['top10_concentration_ratio'], 2)}x",
                }
            )

    for col, name in (
        ("ucvi_score", "Karawang Urban-Core Matched: Composite UCVI"),
        ("ucvi_hazard", "  Urban-Matched Hazard (H)"),
        ("ucvi_exposure", "  Urban-Matched Exposure (E)"),
        ("ucvi_vulnerability", "  Urban-Matched Morphology & Green (V)"),
    ):
        km = krw30["metrics"][col]
        t4_rows.append(
            {
                "Jurisdiction & Dimension": name,
                "Inside / Outside": f"{krw30['n_inside']} / {krw30['n_outside']}",
                "Median Diff": _fmt(km["median_diff"], 2, signed=True),
                "Effect Size": f"delta {_fmt(km['cliffs_delta'], 3, signed=True)}",
                "p (naive)": _fmt_p(km["naive_p"]),
                "p_eff (n_eff)": f"{_fmt_p(km['eff_p'])} ({_round_half_up(km['n_eff'], 0)})",
                "Top-10% Conc.": "--",
            }
        )

    obs = val["pergub90_observed_flood_audit"]["bpbd_binary"]
    for o_key, o_lbl in (
        ("any_flood", "DKI Observed BPBD Flood (>=1 day, 2021-2024)"),
        ("chronic_ge5_days", "DKI Observed BPBD Chronic Flood (>=5 days)"),
    ):
        o = obs[o_key]
        t4_rows.append(
            {
                "Jurisdiction & Dimension": o_lbl,
                "Inside / Outside": f"{o['flooded_inside']}/{o['n_inside']} vs. {o['flooded_outside']}/{o['n_outside']}",
                "Median Diff": f"{_fmt(100.0 * (o['rate_inside'] - o['rate_outside']), 1, signed=True)} pp",
                "Effect Size": f"RR {_round_half_up(o['risk_ratio'], 2)}x",
                "p (naive)": _fmt_p(o["fisher_p"]),
                "p_eff (n_eff)": "--",
                "Top-10% Conc.": f"OR {_round_half_up(o['odds_ratio'], 2)}",
            }
        )

    sev = val["pergub90_observed_flood_audit"]["severity_tier_monotonicity"]["bpbd_event_count_max"]
    t4_note = (
        "Settlement inventories were held strictly outside UCVI inputs and serve as politically mediated administrative policy benchmarks "
        "(whole-city Depok KOTAKU was excluded; Bekasi, Tangerang, Bogor, and Depok currently lack sub-ward audits). "
        "Cliff's delta measures non-parametric dominance (-1 to +1); RR and OR denote risk ratio and odds ratio. "
        "p_eff adjusts Mann-Whitney inference for hexagonal spatial clustering via lag-1 effective sample size n_eff = n(1-I)/(1+I) using Global Moran's I. "
        "Inside DKI Jakarta, both groups occupy 100% urban-core tiles with virtually equal residential counts (median 2,194 vs. 2,187 homes/tile), "
        "and UCVI top-decile capture of Pergub 90 reaches 73.8% compared with 65.0% for building density alone. "
        f"Official Pergub 90 severity tiers (n=449 overlapping tiles) showed negligible correlation with observed chronic flood days (Spearman rho = {_round_half_up(sev['spearman_rho'], 3)}, p = {_fmt_p(sev['spearman_p'])})."
    )
    t4 = _write_table_pair(
        pd.DataFrame(t4_rows),
        csv_path=out_dir / "lean_table4_policy_alignment.csv",
        tex_path=out_dir / "lean_table4_policy_alignment.tex",
        caption="Policy and equity alignment of open-data UCVI scores against held-out settlement inventories in DKI Jakarta (Pergub 90) and Karawang (KOTAKU, full and urban-core matched), with spatially adjusted inference and observed flooding.",
        label="tab:lean_policy_alignment",
        col_spec="lcrrrrr",
        footnote=t4_note,
    )

    # --- Lean Table 5: Compact 5-row Hotspot Profiles & Initial Field-Inspection Focus ---
    top_rows = diag["hotspot_typologies"]["top10_baseline_hotspots"]["typologies"]
    n_top = int(diag["hotspot_typologies"]["top10_baseline_hotspots"]["n_cells"])
    top_mod = mod[mod["ucvi_score"] >= q90_reg]
    example_map: dict[str, str] = {}
    for typ, grp in top_mod.groupby("hotspot_typology"):
        admins = [standardize_admin_display(a) for a in grp["admin_name"].value_counts().head(2).index.tolist()]
        example_map[str(typ)] = ", ".join(admins)

    def _ov_fmt(r_d: dict[str, Any], nk: str, dk: str, pk: str) -> str:
        den = int(r_d[dk])
        flag = "†" if den < 15 else ""
        return f"{r_d[nk]}/{den} ({_round_half_up(r_d[pk], 1)}%){flag}"

    t5_rows = []
    for r in top_rows:
        typ = str(r["typology"])
        t5_rows.append(
            {
                "Hotspot Profile": TYPOLOGY_SHORT.get(typ, typ),
                "Top-10%": f"{r['cells']:,} ({_round_half_up(100.0 * r['cells'] / n_top, 1)}%)",
                "Med. H/E/V": (
                    f"{_round_half_up(r['hazard_median'], 1)}/"
                    f"{_round_half_up(r['exposure_median'], 1)}/"
                    f"{_round_half_up(r['vulnerability_median'], 1)}"
                ),
                "Pergub 90": _ov_fmt(r, "pergub90_inside_n", "pergub90_inside_denom", "pergub90_inside_pct"),
                "BPBD Chronic": _ov_fmt(r, "bpbd_chronic_5d_n", "bpbd_chronic_5d_denom", "bpbd_chronic_5d_pct"),
                "Primary Areas": example_map.get(typ, "--"),
                "Initial Field-Inspection Focus": TYPOLOGY_TRIAGE_FOCUS.get(typ, "--"),
            }
        )

    t5_note = (
        f"Deterministic, rule-based profiles for all {n_top:,} regional top-decile UCVI tiles (zero machine learning). "
        "DKI Pergub 90 and BPBD chronic (>=5 flood-days, 2021-2024) denominators reflect tiles inside mainland DKI Jakarta; "
        "† indicates small denominator (n < 15). "
        "Inspection focus denotes first-stage field verification triage only, not prescribed architectural or engineering designs."
    )
    t5 = _write_table_pair(
        pd.DataFrame(t5_rows),
        csv_path=out_dir / "lean_table5_hotspot_profiles.csv",
        tex_path=out_dir / "lean_table5_hotspot_profiles.tex",
        caption="Five deterministic physical vulnerability profiles among regional top-decile UCVI tiles (n = 772), external record overlap, and initial field-inspection focus.",
        label="tab:lean_hotspot_profiles",
        col_spec="lrcclll",
        footnote=t5_note,
    )

    # Upgrade math typography in generated lean .tex tables cleanly without altering CSVs
    for tbl in (t2, t3, t4, t5):
        tex_p = Path(tbl["tex"])
        txt = tex_p.read_text(encoding="utf-8")
        for old, new in (
            (r"p\_eff (n\_eff)", r"$p_{\text{eff}}$ ($n_{\text{eff}}$)"),
            (r"p\_eff", r"$p_{\text{eff}}$"),
            (r"n\_eff", r"$n_{\text{eff}}$"),
            ("rho =", r"$\rho$ ="),
            ("Spearman rho", r"Spearman $\rho$"),
            ("delta +", r"$\delta = +$"),
            ("delta -", r"$\delta = -$"),
            ("Cliff's delta", r"Cliff's $\delta$"),
            (">=", r"$\ge$"),
        ):
            txt = txt.replace(old, new)
        tex_p.write_text(txt, encoding="utf-8", newline="\n")

    return {"table2": t2, "table3": t3, "table4": t4, "table5": t5}


def render_lean_fig3_equity_comparison(
    *,
    justice: dict[str, Any],
    val: dict[str, Any],
    review: dict[str, Any],
    out_path: Path,
    dpi: int = DEFAULT_DPI,
) -> Path:
    """Renders crisp 2-panel Figure 3: (a) DKI density-blind contrast & chronic floods; (b) Karawang urban-core matching."""
    _configure_matplotlib()
    fig = plt.figure(figsize=(12.4, 6.3))
    gs = GridSpec(2, 2, figure=fig, height_ratios=[1.45, 0.95], left=0.14, right=0.97, top=0.83, bottom=0.17, wspace=0.34, hspace=0.44)

    ax_dki = fig.add_subplot(gs[0, 0])
    ax_fl = fig.add_subplot(gs[1, 0])
    ax_krw = fig.add_subplot(gs[:, 1])

    dims = [
        ("ucvi_score", "Composite UCVI"),
        ("ucvi_hazard", "Hazard (H)"),
        ("ucvi_exposure", "Exposure (E)"),
        ("ucvi_vulnerability", "Morphology &\nGreen (V)"),
    ]
    dki_m = justice["dki_pergub90_audit"]["metrics"]
    dki_eff = review["spatial_equity_and_urban_matching"]["dki_pergub90_pillar_eff_p"]
    krw_m = justice["karawang_kotaku_audit"]["metrics"]
    krw_eff = review["spatial_equity_and_urban_matching"]["karawang_kotaku_pillar_eff_p"]
    krw30 = review["spatial_equity_and_urban_matching"]["karawang_kotaku_smod30_matched"]["metrics"]

    # Panel (a-top): DKI Pergub 90 Cliff's delta (showing flat Exposure vs strong V & H)
    y = np.arange(len(dims))[::-1]
    dki_vals = [float(dki_m[k]["cliffs_delta"]) for k, _ in dims]
    dki_colors = ["#0072b2" if k != "ucvi_exposure" else "#9aa5b1" for k, _ in dims]
    ax_dki.set_facecolor("white")
    ax_dki.axvline(0.0, color="#333333", lw=0.9, zorder=1)
    ax_dki.barh(y, dki_vals, height=0.58, color=dki_colors, edgecolor="#222222", lw=0.6, zorder=3)
    for yp, (k, _), dv in zip(y, dims, dki_vals, strict=True):
        pe = dki_eff[k]["eff_p"]
        ptxt = "p_eff < 0.001" if pe < 0.001 else f"p_eff = {pe:.3f}"
        note = " (flat: ~2,190 homes)" if k == "ucvi_exposure" else ""
        ax_dki.text(dv + 0.015, yp, f"+{dv:.3f} ({ptxt}){note}", va="center", ha="left", fontsize=7.3, color="#1f242b")
    ax_dki.set_yticks(y)
    ax_dki.set_yticklabels([lbl for _, lbl in dims], fontsize=8.0)
    ax_dki.set_xlim(-0.02, 0.72)
    ax_dki.set_xlabel("Cliff's delta (+ = Higher Burden Inside Pergub 90)", fontsize=7.8)
    ax_dki.set_title("(a) DKI Jakarta: Pergub 90 vs. Non-Designated (n = 368 / 429)", pad=6, fontsize=9.2)
    ax_dki.grid(axis="x", linestyle="--", alpha=0.35, color="#888888")
    ax_dki.spines["top"].set_visible(False)
    ax_dki.spines["right"].set_visible(False)

    # Panel (a-bottom): DKI Observed BPBD Occasional vs Chronic Flooding
    obs = val["pergub90_observed_flood_audit"]["bpbd_binary"]
    cats = ["Occasional Flood\n(>=1 day, p = 0.422)", "Chronic Flood\n(>=5 days, p = 0.0002)"]
    in_rates = [100.0 * obs["any_flood"]["rate_inside"], 100.0 * obs["chronic_ge5_days"]["rate_inside"]]
    out_rates = [100.0 * obs["any_flood"]["rate_outside"], 100.0 * obs["chronic_ge5_days"]["rate_outside"]]
    x_f = np.arange(len(cats))
    w_f = 0.34
    ax_fl.set_facecolor("white")
    ax_fl.bar(x_f - w_f / 2, in_rates, width=w_f, color="#d55e00", edgecolor="#222222", lw=0.6, label="Inside Pergub 90 (n=368)")
    ax_fl.bar(x_f + w_f / 2, out_rates, width=w_f, color="#cfd6de", edgecolor="#222222", lw=0.6, label="Outside Pergub 90 (n=429)")
    for xi, (ri, ro) in enumerate(zip(in_rates, out_rates, strict=True)):
        ax_fl.text(xi - w_f / 2, ri + 1.2, f"{ri:.1f}%", ha="center", va="bottom", fontsize=7.5, fontweight="bold", color="#8c3b00")
        ax_fl.text(xi + w_f / 2, ro + 1.2, f"{ro:.1f}%", ha="center", va="bottom", fontsize=7.5, color="#333333")
    ax_fl.text(1.0, 29.0, "2.15x chronic rate\n(official KAT_NUM vs. chronic rho = -0.04)", ha="center", va="center", fontsize=7.1,
               bbox={"boxstyle": "round,pad=0.25", "fc": "#fff8e1", "ec": "#b26a00", "lw": 0.7})
    ax_fl.set_xticks(x_f)
    ax_fl.set_xticklabels(cats, fontsize=7.8)
    ax_fl.set_ylim(0, 50)
    ax_fl.set_ylabel("Flooded Tiles (%)", fontsize=7.8)
    ax_fl.set_title("Observed Municipal Flooding Inside DKI Jakarta (BPBD, 2021-2024)", pad=5, fontsize=8.4)
    ax_fl.grid(axis="y", linestyle="--", alpha=0.35, color="#888888")
    ax_fl.spines["top"].set_visible(False)
    ax_fl.spines["right"].set_visible(False)
    ax_fl.legend(loc="upper right", frameon=True, facecolor="white", edgecolor="#cccccc", fontsize=7.0)

    # Panel (b): Karawang KOTAKU Full Regency vs Urban-Core Matched
    yk = np.arange(len(dims))[::-1]
    h_bar = 0.34
    full_vals = [float(krw_m[k]["cliffs_delta"]) for k, _ in dims]
    match_vals = [float(krw30[k]["cliffs_delta"]) for k, _ in dims]
    ax_krw.set_facecolor("white")
    ax_krw.axvline(0.0, color="#333333", lw=0.9, zorder=1)
    ax_krw.barh(yk + h_bar / 2, full_vals, height=h_bar, color="#009e73", edgecolor="#222222", lw=0.6, label="Full Regency (n = 41 / 1,299)")
    ax_krw.barh(yk - h_bar / 2, match_vals, height=h_bar, color="#e69f00", edgecolor="#222222", lw=0.6, label="Urban-Core Matched (n = 30 / 387)")
    for yp, (k, _), fv, mv in zip(yk, dims, full_vals, match_vals, strict=True):
        pe_f = krw_eff[k]["eff_p"]
        pe_m = krw30[k]["eff_p"]
        ax_krw.text(fv + 0.015, yp + h_bar / 2, f"+{_round_half_up(fv, 3)} (p_eff={pe_f:.3f})", va="center", ha="left", fontsize=7.2, color="#005a42")
        ax_krw.text(mv + 0.015, yp - h_bar / 2, f"+{_round_half_up(mv, 3)} (p_eff={pe_m:.3f})", va="center", ha="left", fontsize=7.2, color="#8a5a00")
    ax_krw.set_yticks(yk)
    ax_krw.set_yticklabels([lbl for _, lbl in dims], fontsize=8.2)
    ax_krw.set_xlim(-0.02, 0.96)
    ax_krw.set_xlabel("Cliff's delta (+ = Higher Burden Inside KOTAKU)", fontsize=8.0)
    ax_krw.set_title("(b) Karawang: Effect of Controlling Urban-vs.-Rural Location", pad=6, fontsize=9.2)
    ax_krw.grid(axis="x", linestyle="--", alpha=0.35, color="#888888")
    ax_krw.spines["top"].set_visible(False)
    ax_krw.spines["right"].set_visible(False)
    ax_krw.legend(loc="lower right", frameon=True, facecolor="white", edgecolor="#cccccc", fontsize=7.5)
    ax_krw.text(
        0.50,
        -0.14,
        "Matching urban-core tiles attenuates the median UCVI gap by 70%\n(+5.96 -> +1.79) and removes the V difference (p_eff = 0.677).",
        transform=ax_krw.transAxes,
        ha="center",
        va="top",
        fontsize=7.3,
        color="#333333",
        bbox={"boxstyle": "round,pad=0.28", "fc": "#f8f9fb", "ec": "#b8bec7", "lw": 0.7},
    )

    fig.suptitle(
        "Policy and Equity Alignment Across Core and Periphery: DKI Jakarta (Pergub 90) vs. Karawang (KOTAKU)",
        fontsize=10.8,
        fontweight="bold",
        y=0.96,
    )
    fig.text(
        0.50,
        0.905,
        "Spatial clustering adjusted via lag-1 effective sample size (p_eff); official settlement inventories were held strictly outside UCVI inputs.",
        ha="center",
        fontsize=8.0,
        color="#4a515a",
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=dpi)
    plt.close(fig)
    logger.info("Rendered Lean Figure 3 -> %s", out_path)
    return out_path


def render_lean_fig4_typologies_and_local_triage(
    *,
    df_diag: pd.DataFrame,
    admin_geojson: str | Path,
    out_path: Path,
    dpi: int = DEFAULT_DPI,
) -> Path:
    """Renders clean 2-panel Figure 4: (a) 5-profile Hotspot Typology Map; (b) Within-Municipality Top-10% by Profile."""
    _configure_matplotlib()
    mod = df_diag[df_diag["is_modelled"].fillna(False).astype(bool)].copy()
    hex_mod = _build_hex_gdf(mod, crs=UTM_CRS)

    dropped_df = df_diag[
        df_diag["is_urban_built_up"].fillna(False).astype(bool)
        & (~df_diag["is_modelled"].fillna(False).astype(bool))
        & df_diag["municipality_group"].isin(STUDY_GROUPS)
    ].copy()
    hex_dropped = _build_hex_gdf(dropped_df, crs=UTM_CRS) if not dropped_df.empty else None
    _, muni_groups = _load_study_admin(admin_geojson, crs=UTM_CRS)

    fig = plt.figure(figsize=(12.4, 6.7))
    gs = GridSpec(1, 2, figure=fig, width_ratios=[1.22, 1.0], left=0.02, right=0.97, top=0.86, bottom=0.22, wspace=0.22)
    ax_map = fig.add_subplot(gs[0, 0])
    ax_bar = fig.add_subplot(gs[0, 1])

    bounds = tuple(muni_groups.total_bounds)
    q90 = float(hex_mod["ucvi_score"].quantile(0.90))
    non_top = hex_mod[hex_mod["ucvi_score"] < q90]
    top_hex = hex_mod[hex_mod["ucvi_score"] >= q90]

    # Panel (a): Regional Top-10% Deterministic Hotspot Profiles
    muni_groups.plot(ax=ax_map, facecolor="#f1f2f5", edgecolor="#808892", linewidth=0.7, zorder=1)
    if not non_top.empty:
        non_top.plot(ax=ax_map, color="#e4e6ea", linewidth=0.0, zorder=2)

    typ_order = [
        "Multi-Hazard Compound Core",
        "Multi-Hazard (Non-Core)",
        "Dense Core (0-1 Top Hazard)",
        "Morphology-and-Green-Deficit-Led",
        "Exposure-Led",
    ]
    handles = []
    for z, t_name in enumerate(typ_order, start=3):
        sub = top_hex[top_hex["hotspot_typology"] == t_name]
        color = TYPOLOGY_COLORS[t_name]
        if not sub.empty:
            sub.plot(ax=ax_map, color=color, linewidth=0.0, zorder=z)
        handles.append(
            mpatches.Patch(facecolor=color, edgecolor="#444444", lw=0.4, label=f"{TYPOLOGY_SHORT[t_name]} (n={len(sub):,})")
        )
    handles.append(mpatches.Patch(facecolor="#e4e6ea", edgecolor="#888888", lw=0.4, label="Other 90% urban tiles"))
    n_drop = _plot_dropped_tiles(ax_map, hex_dropped, zorder=8)
    if n_drop > 0:
        handles.append(
            mpatches.Patch(
                facecolor="#cfd6de",
                edgecolor="#52606d",
                hatch="////",
                lw=0.4,
                label=f"Missing data — not safe (n={n_drop:,})",
            )
        )
    muni_groups.boundary.plot(ax=ax_map, color="#2f353d", linewidth=0.75, zorder=9)
    _style_map_axis(ax_map, bounds)
    _add_north_arrow(ax_map)
    _add_scale_bar(ax_map, length_km=20.0, loc=(0.04, 0.08))
    _label_municipalities(ax_map, muni_groups, fontsize=6.4)
    ax_map.set_title(f"(a) Regional Top-10% Hotspot Profiles (n = {len(top_hex):,} Tiles)", pad=6, fontsize=9.2)
    ax_map.legend(
        handles=handles,
        loc="upper center",
        bbox_to_anchor=(0.5, -0.03),
        ncol=2,
        frameon=True,
        facecolor="white",
        edgecolor="#cccccc",
        fontsize=6.6,
    )

    # Panel (b): Within-Municipality Top-10% Stacked by Profile (showing each city's distinct problem)
    muni_order = ["bogor", "tangerang", "bekasi", "karawang", "dki_jakarta", "depok"]
    rows = []
    for mk in muni_order:
        sub = mod[mod["municipality_group"] == mk]
        loc_top = sub[sub["ucvi_score"] >= float(sub["ucvi_score"].quantile(0.90))]
        reg_share = 100.0 * float((sub["ucvi_score"] >= q90).mean())
        rec: dict[str, Any] = {
            "label": f"{MUNI_DISPLAY[mk]}\n(reg. {reg_share:.1f}%)",
            "total": int(len(loc_top)),
        }
        for t_name in typ_order:
            rec[t_name] = int((loc_top["hotspot_typology"] == t_name).sum())
        rec["other_profile"] = max(0, int(len(loc_top)) - sum(rec[t] for t in typ_order))
        rows.append(rec)
    bdf = pd.DataFrame(rows).iloc[::-1]
    yp = np.arange(len(bdf))

    ax_bar.set_facecolor("white")
    left = np.zeros(len(bdf), dtype=float)
    bar_handles = []
    for t_name in typ_order:
        vals = bdf[t_name].to_numpy(dtype=float)
        ax_bar.barh(yp, vals, left=left, height=0.58, color=TYPOLOGY_COLORS[t_name], edgecolor="#222222", lw=0.4)
        bar_handles.append(mpatches.Patch(facecolor=TYPOLOGY_COLORS[t_name], edgecolor="#333333", lw=0.4, label=TYPOLOGY_SHORT[t_name]))
        left += vals
    other_vals = bdf["other_profile"].to_numpy(dtype=float)
    if other_vals.sum() > 0:
        ax_bar.barh(yp, other_vals, left=left, height=0.58, color="#bdbdbd", edgecolor="#222222", lw=0.4)
        bar_handles.append(mpatches.Patch(facecolor="#bdbdbd", edgecolor="#333333", lw=0.4, label="Other / single-hazard profile"))
        left += other_vals

    for y_i, (_, r) in zip(yp, bdf.iterrows(), strict=True):
        ax_bar.text(r["total"] + 4.5, y_i, f"n = {int(r['total'])}", va="center", ha="left", fontsize=7.6, fontweight="bold", color="#222222")

    ax_bar.set_yticks(yp)
    ax_bar.set_yticklabels(bdf["label"], fontsize=7.8)
    ax_bar.set_xlim(0, float(bdf["total"].max()) * 1.24)
    ax_bar.set_xlabel("Within-Municipality Top-10% Tiles (Local Screening Cutoff)", fontsize=8.0)
    ax_bar.set_title("(b) Local Top-10% Profiles by Municipality (Regional Share in Parentheses)", pad=6, fontsize=9.0)
    ax_bar.grid(axis="x", linestyle="--", alpha=0.35, color="#888888")
    ax_bar.spines["top"].set_visible(False)
    ax_bar.spines["right"].set_visible(False)
    ax_bar.legend(
        handles=bar_handles,
        loc="upper center",
        bbox_to_anchor=(0.48, -0.14),
        ncol=2,
        frameon=True,
        facecolor="white",
        edgecolor="#cccccc",
        fontsize=6.6,
    )

    fig.suptitle(
        "Hotspot Profiles and Differentiated Municipal Screening Across Jabodetabek and Karawang",
        fontsize=10.8,
        fontweight="bold",
        y=0.96,
    )
    fig.text(
        0.50,
        0.91,
        "Within-municipality cutoffs expose distinct local profiles (100% compound core in DKI vs. 89.5% exposure/green deficits in Bogor) hidden under one regional cutoff.",
        ha="center",
        fontsize=7.9,
        color="#4a515a",
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=dpi)
    plt.close(fig)
    logger.info("Rendered Lean Figure 4 -> %s", out_path)
    return out_path


def generate_lean_paper_assets(
    *,
    diagnostics_parquet: str | Path = "data/processed/ucvi_diagnostics_h3_res8.parquet",
    admin_geojson: str | Path = "data/interim/admin_boundaries_study_area.geojson",
    diagnostics_json: str | Path = "reports/ucvi_diagnostics.json",
    justice_json: str | Path = "reports/ucvi_justice_audit.json",
    sensitivity_json: str | Path = "reports/ucvi_sensitivity.json",
    validation_json: str | Path = "reports/ucvi_flood_validation.json",
    review_json: str | Path = "reports/ucvi_review_fixes.json",
    tables_dir: str | Path = "latex/tables",
    figures_dir: str | Path = "latex/figures",
    dpi: int = DEFAULT_DPI,
) -> dict[str, Any]:
    """Builds all lean tables (2-5) and new/remade figures (3-4) offline from frozen reports."""
    df_diag = pd.read_parquet(diagnostics_parquet)
    if df_diag.index.name != "h3_index" and "h3_index" in df_diag.columns:
        df_diag = df_diag.set_index("h3_index")
    diag = json.loads(Path(diagnostics_json).read_text(encoding="utf-8"))
    justice = json.loads(Path(justice_json).read_text(encoding="utf-8"))
    sens = json.loads(Path(sensitivity_json).read_text(encoding="utf-8"))
    val = json.loads(Path(validation_json).read_text(encoding="utf-8"))
    review = json.loads(Path(review_json).read_text(encoding="utf-8"))

    tables = build_lean_tables(
        diag=diag,
        justice=justice,
        sens=sens,
        val=val,
        review=review,
        df_diag=df_diag,
        out_dir=Path(tables_dir),
    )
    fig3 = render_lean_fig3_equity_comparison(
        justice=justice,
        val=val,
        review=review,
        out_path=Path(figures_dir) / "fig3_equity_core_vs_periphery.png",
        dpi=dpi,
    )
    fig4 = render_lean_fig4_typologies_and_local_triage(
        df_diag=df_diag,
        admin_geojson=admin_geojson,
        out_path=Path(figures_dir) / "fig4_typologies_and_local_triage.png",
        dpi=dpi,
    )
    return {"tables": tables, "fig3": str(fig3), "fig4": str(fig4)}


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    generate_lean_paper_assets()
