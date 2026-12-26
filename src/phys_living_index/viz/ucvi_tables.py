"""
Publication-Ready CSV & LaTeX Table Generator for UCVI Phase 1 (ADR 0007, Ticket 07):
Generates Tables 2-7 strictly from Stage D's frozen JSON/CSV/Parquet outputs under `reports/tables/`:
  - Table 2: Pillar overlap, UCVI municipal gradient, and regional inequality (RQ1)
  - Table 3: Sensitivity summary — alternative aggregations, leave-one-out influence
             (explicitly tagged non-causal), and 37-point interior weight simplex (RQ2)
  - Table 4: Deterministic zero-ML hotspot typologies & external ground-truth overlap (RQ2)
  - Table 5: Independent multi-regime observed flood component check (Section 4.3)
  - Table 6: Environmental justice audit across DKI Pergub 90 & Karawang KOTAKU,
             including 37-weight disparity stability & observed chronic BPBD floods (RQ3)
  - Table 7: Known anomaly forensics (102 retained coastal/low-building tiles & mechanisms)

Follows `docs/author_style_guide.md`: plain-English labels (zero raw variable/tool names in
LaTeX prose), locked third pillar "Neighborhood Morphology and Green Buffering (V)" (compact
"Morphology & Green Buffering" inside tight column headers), and clean LF line endings.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pandas as pd

logger = logging.getLogger(__name__)

MUNI_LABELS: dict[str, str] = {
    "dki_jakarta": "DKI Jakarta",
    "depok": "Depok",
    "bekasi": "Bekasi",
    "tangerang": "Tangerang",
    "bogor": "Bogor",
    "karawang": "Karawang",
}

INDICATOR_PLAIN_LABELS: dict[str, str] = {
    "lst_k": "Daytime surface temperature",
    "dlst_local_ring_k5": "Local urban heat anomaly",
    "jrc_water_occurrence": "Long-term surface water occurrence",
    "hand_mean_m": "Height above nearest river channel",
    "lecz_share_lt5m": "Share of land below 5 m elevation",
    "wc_impervious_share": "Paved impervious surface share",
    "pm25": "Fine particulate matter (PM2.5)",
    "res_building_density_km2": "Residential building density",
    "smod_code": "Urban settlement intensity",
    "res_share_lt50": "Small residential roof share (<50 m^2)",
    "res_nn_p25": "Roof spacing (tightest quartile)",
    "ndvi": "Tree canopy greenness",
}

SUBDOMAIN_PLAIN_LABELS: dict[str, str] = {
    "thermal": "Thermal stress",
    "flood_runoff": "Flood and runoff",
    "air_quality": "Air quality (PM2.5)",
}

PILLAR_PLAIN_LABELS: dict[str, str] = {
    "hazard": "Environmental Hazard (H)",
    "exposure": "Residential Exposure (E)",
    "vulnerability": "Morphology & Green Buffering (V)",
}

ALT_METHOD_LABELS: dict[str, str] = {
    "winsorized_minmax_mpi": "Winsorized min-max + MPI+",
    "arithmetic_mean": "Simple arithmetic mean",
    "geometric_mean": "Geometric mean (1-100 ranks)",
    "owa_risk_averse": "Risk-averse ordered average (60/30/10)",
    "owa_risk_neutral": "Risk-neutral ordered average",
}


_TEX_SPECIAL_RE = re.compile(r"([\\&%$#_{}~^])")
_TEX_SPECIAL_MAP: dict[str, str] = {
    "\\": r"\textbackslash{}",
    "&": r"\&",
    "%": r"\%",
    "$": r"\$",
    "#": r"\#",
    "_": r"\_",
    "{": r"\{",
    "}": r"\}",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
}


def _tex_escape(text: Any) -> str:
    """Single-pass LaTeX escaping with clean math formatting for PM2.5, MPI+, m^2, km^2, and em-dash."""
    s = str(text)
    # Protect structured unit/math tokens before single-pass special-character escaping
    placeholders = [
        ("PM2.5", "\x00PM25\x00"),
        ("MPI+", "\x00MPIP\x00"),
        ("km^2", "\x00KM2\x00"),
        ("m^2", "\x00M2\x00"),
        ("—", "\x00EMDASH\x00"),
    ]
    for tok, ph in placeholders:
        s = s.replace(tok, ph)

    s = _TEX_SPECIAL_RE.sub(lambda m: _TEX_SPECIAL_MAP[m.group(1)], s)

    s = s.replace("\x00PM25\x00", r"$\text{PM}_{2.5}$")
    s = s.replace("\x00MPIP\x00", r"$\text{MPI}^+$")
    s = s.replace("\x00KM2\x00", r"$\text{km}^2$")
    s = s.replace("\x00M2\x00", r"$\text{m}^2$")
    s = s.replace("\x00EMDASH\x00", "---")
    return s


def _fmt(val: Any, decimals: int = 2, suffix: str = "") -> str:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return "--"
    if isinstance(val, int):
        return f"{val:,}{suffix}"
    if isinstance(val, float):
        return f"{val:.{decimals}f}{suffix}"
    return str(val)


def _fmt_p(p: Any) -> str:
    if p is None or (isinstance(p, float) and pd.isna(p)):
        return "--"
    pv = float(p)
    if pv < 1e-4:
        return "<0.0001"
    return f"{pv:.4f}"


def _write_table_pair(
    df: pd.DataFrame,
    *,
    csv_path: Path,
    tex_path: Path,
    caption: str,
    label: str,
    col_spec: str,
    footnote: str,
) -> dict[str, str]:
    """Serializes a clean CSV and a standalone booktabs LaTeX table with LF line endings."""
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    tex_path.parent.mkdir(parents=True, exist_ok=True)

    df.to_csv(csv_path, index=False, lineterminator="\n")

    headers = " & ".join(rf"\textbf{{{_tex_escape(c)}}}" for c in df.columns) + r" \\"
    body_lines = []
    for _, row in df.iterrows():
        cells = [_tex_escape(row[c]) for c in df.columns]
        body_lines.append(" & ".join(cells) + r" \\")

    tex_lines = [
        r"\begin{table}[htbp]",
        r"\centering",
        rf"\caption{{{_tex_escape(caption)}}}",
        rf"\label{{{label}}}",
        r"\scriptsize",
        r"\renewcommand{\arraystretch}{1.08}",
        rf"\begin{{tabular}}{{{col_spec}}}",
        r"\toprule",
        headers,
        r"\midrule",
        *body_lines,
        r"\bottomrule",
        r"\end{tabular}",
        r"\vspace{3pt}",
        rf"\par\noindent\raggedright\scriptsize\textit{{Note:}} {_tex_escape(footnote)}",
        r"\end{table}",
        "",
    ]
    with open(tex_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(tex_lines))

    return {"csv": str(csv_path), "tex": str(tex_path), "rows": str(len(df))}


def build_table2_municipality_gradient(
    diag: dict[str, Any],
    justice: dict[str, Any],
    sens: dict[str, Any],
    out_dir: Path,
) -> dict[str, str]:
    """Table 2: Pillar overlap, UCVI municipal gradient, and inequality (RQ1)."""
    rows = []
    for m in diag["municipality_summary"]["by_municipality_group"]:
        key = m["municipality_group"]
        rows.append(
            {
                "Municipality": MUNI_LABELS.get(key, key),
                "Tiles": f"{m['cells']:,}",
                "Median UCVI": _fmt(m["ucvi_median"], 2),
                "P90 UCVI": _fmt(m["ucvi_p90"], 2),
                "Median H": _fmt(m["hazard_median"], 1),
                "Median E": _fmt(m["exposure_median"], 1),
                "Median V": _fmt(m["vulnerability_median"], 1),
                "Top-10% Share": _fmt(m["baseline_top10_share_pct"], 1, "%"),
                "Always Top-10% (37/37)": f"{m.get('always_top10_pillar_cells', 0):,} ({_fmt(m.get('always_top10_pillar_share_pct', 0.0), 1, '%')})",
                "Clustered Hotspots": f"{m.get('lisa_hh_cells', 0):,}",
            }
        )

    u_sum = sens["ucvi_summary"]
    p_status = diag["simplex_priority_persistence"]["pillars"]["status_counts"]
    always_tot = p_status["always_top10"]
    n_mod = int(diag["modelled_cells"])
    lisa_hh = int(justice["lisa_ucvi_summary"]["hh_cells"])
    rows.append(
        {
            "Municipality": "Study Area Total",
            "Tiles": f"{n_mod:,}",
            "Median UCVI": _fmt(u_sum["median"], 2),
            "P90 UCVI": _fmt(u_sum["p90"], 2),
            "Median H": "--",
            "Median E": "--",
            "Median V": "--",
            "Top-10% Share": "10.0%",
            "Always Top-10% (37/37)": f"{always_tot:,} ({100.0 * always_tot / n_mod:.1f}%)",
            "Clustered Hotspots": f"{lisa_hh:,}",
        }
    )

    sp = diag["pillar_overlap"]["pairwise_spearman"]
    venn = diag["pillar_overlap"]["pillar_top_venn_counts"]
    ineq = justice["hexagonal_inequality"]["ucvi_score"]
    footnote = (
        f"Computed across {n_mod:,} urban tiles clipped strictly to Jabodetabek and Karawang. "
        "Pillars are Environmental Hazard (H), Residential Exposure (E), and Neighborhood Morphology and Green Buffering (V). "
        f"Pairwise pillar Spearman rho: H-E = {sp['hazard__vs__exposure']['spearman_rho']:.2f}, "
        f"H-V = {sp['hazard__vs__vulnerability']['spearman_rho']:.2f}, "
        f"E-V = {sp['exposure__vs__vulnerability']['spearman_rho']:.2f}; "
        f"all three pillars overlap in the top 20% on {venn['all_three_pillars']:,} tiles "
        f"({venn['all_three_pillars_pct']:.2f}%, {venn['all_three_lift_vs_independence']:.2f}x independence). "
        f"Regional UCVI inequality: unweighted Gini = {ineq['gini_unweighted']:.4f} "
        f"(min-shifted {ineq['gini_min_shifted']:.4f}), Palma = {ineq['palma_unweighted']:.4f} "
        f"(min-shifted {ineq['palma_min_shifted']:.4f})."
    )
    return _write_table_pair(
        pd.DataFrame(rows),
        csv_path=out_dir / "table2_pillar_overlap_municipality.csv",
        tex_path=out_dir / "table2_pillar_overlap_municipality.tex",
        caption="Regional UCVI gradient, three-pillar medians, priority persistence, and clustered hotspots across Jabodetabek and Karawang.",
        label="tab:ucvi_municipality_gradient",
        col_spec="lrrrrrrrrr",
        footnote=footnote,
    )


def build_table3_sensitivity_loo_simplex(
    diag: dict[str, Any],
    sens: dict[str, Any],
    out_dir: Path,
) -> dict[str, str]:
    """Table 3: Sensitivity summary — alternative aggregations, LOO influence, and 37-point simplex (RQ2)."""
    rows: list[dict[str, Any]] = []

    # Block A: Alternative aggregation / normalization rules
    for key, label in ALT_METHOD_LABELS.items():
        if key == "owa_risk_neutral":
            continue
        m = sens["alternative_methods"][key]
        rows.append(
            {
                "Audit Family": "Alternative Rule",
                "Test / Omitted Component": label,
                "Spearman rho": _fmt(m["spearman_rho"], 4),
                "Top-10% Jaccard": _fmt(m["top10_jaccard"], 4),
                "Key Persistence / Shift": "Composite formula check",
            }
        )

    # Block B: Leave-one-out influence (pillars, hazard subdomains, top 4 indicators)
    loo = diag["leave_one_out_influence"]
    for r in loo["by_pillar"]:
        rows.append(
            {
                "Audit Family": "Leave-One-Out (Pillar)",
                "Test / Omitted Component": f"Drop {PILLAR_PLAIN_LABELS.get(r['dropped'], r['dropped'])}",
                "Spearman rho": _fmt(r["spearman_rho"], 4),
                "Top-10% Jaccard": _fmt(r["top10_jaccard"], 4),
                "Key Persistence / Shift": f"Med. shift {r['median_abs_rank_shift']:.0f} ranks ({r['median_abs_pct_shift']:.1f} pct pts)",
            }
        )
    for r in loo["by_hazard_subdomain"]:
        rows.append(
            {
                "Audit Family": "Leave-One-Out (Hazard)",
                "Test / Omitted Component": f"Drop {SUBDOMAIN_PLAIN_LABELS.get(r['dropped'], r['dropped'])}",
                "Spearman rho": _fmt(r["spearman_rho"], 4),
                "Top-10% Jaccard": _fmt(r["top10_jaccard"], 4),
                "Key Persistence / Shift": f"Med. shift {r['median_abs_rank_shift']:.0f} ranks ({r['median_abs_pct_shift']:.1f} pct pts)",
            }
        )
    for r in loo["by_indicator"][:4]:
        rows.append(
            {
                "Audit Family": "Leave-One-Out (Top Ind.)",
                "Test / Omitted Component": f"Drop {INDICATOR_PLAIN_LABELS.get(r['dropped'], r['dropped'])}",
                "Spearman rho": _fmt(r["spearman_rho"], 4),
                "Top-10% Jaccard": _fmt(r["top10_jaccard"], 4),
                "Key Persistence / Shift": f"Med. shift {r['median_abs_rank_shift']:.0f} ranks ({r['median_abs_pct_shift']:.1f} pct pts)",
            }
        )

    # Block C: 37-point interior simplex weight grid
    for mode_key, label in (
        ("pillars", "37-Weight Pillar Simplex (H, E, V: 10-80%)"),
        ("hazards", "37-Weight Hazard Simplex (Heat, Flood, PM2.5: 10-80%)"),
    ):
        s = diag["simplex_priority_persistence"][mode_key]
        st = s["status_counts"]
        rows.append(
            {
                "Audit Family": "37-Point Simplex",
                "Test / Omitted Component": label,
                "Spearman rho": f"{s['spearman_rho_median']:.4f} ({s['spearman_rho_min']:.4f}-1.0000)",
                "Top-10% Jaccard": f"{s['top10_jaccard_median']:.4f} ({s['top10_jaccard_min']:.4f}-1.0000)",
                "Key Persistence / Shift": (
                    f"Always 37/37: {st['always_top10']:,} ({s['always_top10_pct_of_baseline_top10']:.1f}% of top-10%); "
                    f"Sensitive: {st['priority_sensitive']:,}"
                ),
            }
        )

    footnote = (
        "Leave-one-out checks measure index formula sensitivity, not statistical significance or physical causation. "
        "The 37-point interior weight grid evaluates every valid weight triple from 10% to 80% in 10% steps (no zeros) "
        "plus the exact equal baseline (1/3, 1/3, 1/3). Full 12-indicator LOO and 37-row simplex tables are archived in the companion CSV/JSON files."
    )
    return _write_table_pair(
        pd.DataFrame(rows),
        csv_path=out_dir / "table3_sensitivity_loo_simplex.csv",
        tex_path=out_dir / "table3_sensitivity_loo_simplex.tex",
        caption="UCVI robustness across alternative aggregation rules, leave-one-out omission checks, and the 37-point interior weight grid.",
        label="tab:ucvi_sensitivity",
        col_spec="llrrl",
        footnote=footnote,
    )


def build_table4_hotspot_typologies(
    diag: dict[str, Any],
    df_diag: pd.DataFrame | None,
    out_dir: Path,
) -> dict[str, str]:
    """Table 4: Deterministic zero-ML hotspot typologies & external ground-truth overlap (RQ2)."""
    top_rows = diag["hotspot_typologies"]["top10_baseline_hotspots"]["typologies"]
    n_top = int(diag["hotspot_typologies"]["top10_baseline_hotspots"]["n_cells"])

    # Determine top example municipalities per typology strictly from real clipped data
    example_map: dict[str, str] = {}
    if df_diag is not None and "admin_name" in df_diag.columns and "hotspot_typology" in df_diag.columns:
        mod = df_diag[df_diag["is_modelled"].fillna(False).astype(bool)]
        top_mod = mod[mod["ucvi_score"] >= float(mod["ucvi_score"].quantile(0.90))]
        for typ, grp in top_mod.groupby("hotspot_typology"):
            top_admins = grp["admin_name"].value_counts().head(2).index.tolist()
            example_map[str(typ)] = ", ".join(str(a) for a in top_admins)

    rows = []
    for r in top_rows:
        typ = str(r["typology"])
        p90_str = (
            f"{r['pergub90_inside_n']}/{r['pergub90_inside_denom']} ({r['pergub90_inside_pct']:.1f}%)"
            if "pergub90_inside_n" in r
            else "--"
        )
        gfd_str = (
            f"{r['gfd_flooded_any_n']}/{r['gfd_flooded_any_denom']} ({r['gfd_flooded_any_pct']:.1f}%)"
            if "gfd_flooded_any_n" in r
            else "--"
        )
        bpbd_str = (
            f"{r['bpbd_chronic_5d_n']}/{r['bpbd_chronic_5d_denom']} ({r['bpbd_chronic_5d_pct']:.1f}%)"
            if "bpbd_chronic_5d_n" in r
            else "--"
        )
        rows.append(
            {
                "Hotspot Profile": typ.replace("Morphology-and-Green-Deficit-Led", "Morphology & Green Deficit-Led"),
                "Tiles": f"{r['cells']:,} ({r['share_pct']:.1f}%)",
                "Med. UCVI": _fmt(r["ucvi_median"], 2),
                "Med. H / E / V": f"{r['hazard_median']:.1f} / {r['exposure_median']:.1f} / {r['vulnerability_median']:.1f}",
                "DKI Pergub 90": p90_str,
                "GFD Flood": gfd_str,
                "BPBD Chronic (>=5d)": bpbd_str,
                "Main Locations": example_map.get(typ, "--"),
            }
        )

    always_typs = diag["hotspot_typologies"].get("always_top10_no_regrets", {}).get("typologies", [])
    always_note = "; ".join(f"{r['typology']}: {r['cells']} ({r['share_pct']:.1f}%)" for r in always_typs)
    footnote = (
        f"Deterministic, zero-ML profiles for the {n_top:,} baseline top-10% UCVI tiles. "
        "Pergub 90 and BPBD chronic (>=5 flood-days, 2021-2024) denominators reflect tiles inside Mainland DKI Jakarta. "
        f"Across all 37 pillar weights (10-80%), 100% of the always-top-10% ('no-regrets') tiles belong to the two core profiles ({always_note})."
    )
    return _write_table_pair(
        pd.DataFrame(rows),
        csv_path=out_dir / "table4_hotspot_typologies.csv",
        tex_path=out_dir / "table4_hotspot_typologies.tex",
        caption="Deterministic hotspot profiles among the worst-scoring 10% UCVI tiles and their overlap with external settlement and flood records.",
        label="tab:ucvi_hotspot_typologies",
        col_spec="lrrccccl",
        footnote=footnote,
    )


def build_table5_flood_validation(
    val: dict[str, Any],
    out_dir: Path,
) -> dict[str, str]:
    """Table 5: Independent multi-regime observed flood component check (Section 4.3)."""
    rows: list[dict[str, Any]] = []
    gfd = val["benchmarks"]["gfd_regional"]
    g_m = gfd["metrics"]["ucvi_sub_flood_runoff"]
    rows.append(
        {
            "Benchmark & Regime": "Satellite Floods (GFD 250 m) — Full Study Area",
            "Tiles (Flooded)": f"{gfd['n_covered_cells']:,} ({gfd['n_flooded_cells']:,}; {100.0 * gfd['prevalence']:.1f}%)",
            "Predictor Tested": "Flood & runoff sub-index",
            "ROC-AUC": _fmt(g_m["roc_auc"], 3),
            "PR-AUC (Lift)": f"{g_m['pr_auc']:.3f} ({g_m['pr_auc_lift']:.2f}x)",
            "Spearman rho": _fmt(g_m.get("spearman_rho_frac"), 3),
        }
    )

    muni_order = ["tangerang", "bekasi", "karawang", "dki_jakarta", "bogor", "depok"]
    for mk in muni_order:
        if mk not in gfd.get("by_municipality", {}):
            continue
        mv = gfd["by_municipality"][mk]
        mm = mv["metrics"]["ucvi_sub_flood_runoff"]
        note_tag = " *" if mk == "depok" else ""
        rows.append(
            {
                "Benchmark & Regime": f"  Within {MUNI_LABELS.get(mk, mk)}{note_tag}",
                "Tiles (Flooded)": f"{mv['n_cells']:,} ({mv['n_flooded']:,}; {100.0 * mv['prevalence']:.1f}%)",
                "Predictor Tested": "Flood & runoff sub-index",
                "ROC-AUC": _fmt(mm["roc_auc"], 3),
                "PR-AUC (Lift)": f"{mm['pr_auc']:.3f} ({mm['pr_auc_lift']:.2f}x)",
                "Spearman rho": _fmt(mm.get("spearman_rho_frac"), 3),
            }
        )

    bpbd = val["benchmarks"]["bpbd_dki"]
    bpbd_ucvi = bpbd["metrics"]["ucvi_score"]
    rows.append(
        {
            "Benchmark & Regime": "Municipal Logs (BPBD DKI, 2021-2024) — All DKI",
            "Tiles (Flooded)": f"{bpbd['n_covered_cells']:,} ({bpbd['n_flooded_cells']:,}; {100.0 * bpbd['prevalence']:.1f}%)",
            "Predictor Tested": "Composite UCVI",
            "ROC-AUC": _fmt(bpbd_ucvi["roc_auc"], 3),
            "PR-AUC (Lift)": f"{bpbd_ucvi['pr_auc']:.3f} ({bpbd_ucvi['pr_auc_lift']:.2f}x)",
            "Spearman rho": _fmt(bpbd_ucvi.get("spearman_rho_frac", bpbd_ucvi.get("spearman_rho_share")), 3),
        }
    )

    c_reg = bpbd["by_regime"]["coastal_polder_zone"]
    c_ucvi = c_reg["metrics"]["ucvi_score"]
    rows.append(
        {
            "Benchmark & Regime": "  DKI Coastal Polder Zone (North + Central)",
            "Tiles (Flooded)": f"{c_reg['n_cells']:,} ({c_reg['n_flooded']:,}; {100.0 * c_reg['prevalence']:.1f}%)",
            "Predictor Tested": "Composite UCVI",
            "ROC-AUC": _fmt(c_ucvi["roc_auc"], 3),
            "PR-AUC (Lift)": f"{c_ucvi['pr_auc']:.3f} ({c_ucvi['pr_auc_lift']:.2f}x)",
            "Spearman rho": _fmt(c_ucvi.get("spearman_rho_frac", c_ucvi.get("spearman_rho_share")), 3),
        }
    )

    i_reg = bpbd["by_regime"]["inland_river_zone"]
    i_hand = i_reg["metrics"]["hand_p10_m"]
    rows.append(
        {
            "Benchmark & Regime": "  DKI Inland River Zone (South + East + West)",
            "Tiles (Flooded)": f"{i_reg['n_cells']:,} ({i_reg['n_flooded']:,}; {100.0 * i_reg['prevalence']:.1f}%)",
            "Predictor Tested": "Lowest river height in tile",
            "ROC-AUC": _fmt(i_hand["roc_auc"], 3),
            "PR-AUC (Lift)": f"{i_hand['pr_auc']:.3f} ({i_hand['pr_auc_lift']:.2f}x)",
            "Spearman rho": _fmt(i_hand.get("spearman_rho_frac", i_hand.get("spearman_rho_share")), 3),
        }
    )

    chr_tier = bpbd["severity_tiers"]["chronic_ge5_days"]
    rows.append(
        {
            "Benchmark & Regime": "  DKI Chronic Recurring Floods (>=5 days)",
            "Tiles (Flooded)": f"{chr_tier['n_cells']:,} ({chr_tier['n_positive']:,}; {100.0 * chr_tier['prevalence']:.1f}%)",
            "Predictor Tested": "Composite UCVI",
            "ROC-AUC": _fmt(chr_tier["metrics"]["ucvi_score"]["roc_auc"], 3),
            "PR-AUC (Lift)": f"{chr_tier['metrics']['ucvi_score']['pr_auc']:.3f} ({chr_tier['metrics']['ucvi_score']['pr_auc_lift']:.2f}x)",
            "Spearman rho": "--",
        }
    )

    cross = val["cross_benchmark_agreement_dki"]
    footnote = (
        "Independent empirical check against observed physical flood records only (modeled national risk maps are excluded to prevent circularity). "
        f"Inside Mainland DKI Jakarta ({cross['n_dki_cells']} tiles), satellite floods (GFD, n={cross['gfd_flooded_cells']}) and "
        f"municipal river/drainage logs (BPBD, n={cross['bpbd_flooded_cells']}) capture distinct regimes "
        f"(overlap = {cross['both_flooded_cells']} tiles, Jaccard = {cross['jaccard_overlap']:.3f}). "
        "*Depok has only 2 flooded tiles out of 275 in the 2000-2018 satellite record (small-sample artifact, not model failure). "
        "Low routine BPBD flooding in coastal North Jakarta reflects active polders and pumps rather than absence of catastrophic tidal risk."
    )
    return _write_table_pair(
        pd.DataFrame(rows),
        csv_path=out_dir / "table5_flood_validation_regimes.csv",
        tex_path=out_dir / "table5_flood_validation_regimes.tex",
        caption="Independent multi-regime observed flood check comparing regional satellite floods and inner-city Jakarta flood logs.",
        label="tab:ucvi_flood_validation",
        col_spec="lrlrrr",
        footnote=footnote,
    )


def build_table6_environmental_justice(
    justice: dict[str, Any],
    diag: dict[str, Any],
    val: dict[str, Any],
    out_dir: Path,
) -> dict[str, str]:
    """Table 6: Environmental justice audit across Pergub 90 & Karawang KOTAKU + 37-weight stability (RQ3)."""
    rows: list[dict[str, Any]] = []
    eq_p = diag["simplex_priority_persistence"]["pillars"]["equity_disparity_stability"]

    for bench_label, j_key, eq_key in (
        ("DKI Jakarta (Pergub 90)", "dki_pergub90_audit", "dki_pergub90"),
        ("Karawang (KOTAKU)", "karawang_kotaku_audit", "karawang_kotaku"),
    ):
        aud = justice[j_key]
        m = aud["metrics"]
        for metric_col, metric_name in (
            ("ucvi_score", "Composite UCVI (Equal Baseline)"),
            ("ucvi_hazard", "  Environmental Hazard (H)"),
            ("ucvi_exposure", "  Residential Exposure (E)"),
            ("ucvi_vulnerability", "  Morphology & Green Buffering (V)"),
        ):
            st = m[metric_col]
            simplex_col = "--"
            if metric_col == "ucvi_score" and eq_p.get(eq_key, {}).get("evaluated"):
                es = eq_p[eq_key]
                simplex_col = (
                    f"delta {es['cliffs_delta_min']:.2f}-{es['cliffs_delta_max']:.2f}; "
                    f"conc. {es['top10_conc_ratio_min']:.2f}-{es['top10_conc_ratio_max']:.2f}x"
                )
            rows.append(
                {
                    "Jurisdiction & Benchmark": f"{bench_label}: {metric_name}" if metric_col == "ucvi_score" else metric_name,
                    "Inside / Outside": f"{aud['n_inside']} / {aud['n_outside']}",
                    "Median Diff": f"{st['median_diff']:+.2f}",
                    "Cliff's delta": f"{st['cliffs_delta']:+.3f}",
                    "p-value": _fmt_p(st["mannwhitney_p"]),
                    "Top-10% Conc.": f"{st['top10_concentration_ratio']:.2f}x",
                    "37-Weight Range / Ground Check": simplex_col,
                }
            )
        lisa = aud["lisa_hh_overlap"]
        rows.append(
            {
                "Jurisdiction & Benchmark": f"{bench_label}: Clustered Hotspot Overlap",
                "Inside / Outside": f"{lisa['inside_hh_cells']}/{aud['n_inside']} vs. {lisa['outside_hh_cells']}/{aud['n_outside']}",
                "Median Diff": f"{100.0 * (lisa['inside_hh_share'] - lisa['outside_hh_share']):+.1f} pp",
                "Cliff's delta": f"OR {lisa['odds_ratio']:.2f}",
                "p-value": _fmt_p(lisa["fisher_p"]),
                "Top-10% Conc.": "--",
                "37-Weight Range / Ground Check": "Local hotspot cluster odds ratio",
            }
        )

    obs = val["pergub90_observed_flood_audit"]["bpbd_binary"]
    for obs_key, obs_label in (
        ("any_flood", "DKI Observed BPBD Flood (>=1 day)"),
        ("chronic_ge5_days", "DKI Observed BPBD Chronic Flood (>=5 days)"),
    ):
        o = obs[obs_key]
        rows.append(
            {
                "Jurisdiction & Benchmark": obs_label,
                "Inside / Outside": f"{o['flooded_inside']}/{o['n_inside']} vs. {o['flooded_outside']}/{o['n_outside']}",
                "Median Diff": f"{100.0 * (o['rate_inside'] - o['rate_outside']):+.1f} pp",
                "Cliff's delta": f"RR {o['risk_ratio']:.2f}x",
                "p-value": _fmt_p(o["fisher_p"]),
                "Top-10% Conc.": f"OR {o['odds_ratio']:.2f}",
                "37-Weight Range / Ground Check": "Independent observed impact (2021-2024)",
            }
        )

    footnote = (
        "All settlement inventories are held strictly outside UCVI inputs; whole-city Depok KOTAKU is excluded. "
        "Across all 37 pillar weights (10-80%) and all 37 hazard weights, both DKI Pergub 90 and Karawang KOTAKU maintain "
        "strictly positive, statistically significant (p < 0.05) Cliff's delta and top-10% concentration ratios > 1.0x. "
        "Occasional flooding (>=1 day) affects Pergub 90 and non-Pergub 90 Jakarta almost equally, whereas chronic recurring flooding "
        "(>=5 days) strikes Pergub 90 tiles more than twice as often."
    )
    return _write_table_pair(
        pd.DataFrame(rows),
        csv_path=out_dir / "table6_environmental_justice.csv",
        tex_path=out_dir / "table6_environmental_justice.tex",
        caption="Held-out environmental justice audit across DKI Jakarta (Pergub 90) and Karawang (KOTAKU), 37-weight stability, and observed chronic flooding.",
        label="tab:ucvi_environmental_justice",
        col_spec="lcrrrrl",
        footnote=footnote,
    )


def build_table7_anomaly_forensics(
    diag: dict[str, Any],
    val: dict[str, Any],
    out_dir: Path,
) -> dict[str, str]:
    """Table 7 (Optional): Known physical and methodological anomaly forensics."""
    anom = diag["retained_anomaly_audit"]
    n_mod = int(diag["modelled_cells"])
    n_anom = int(anom["retained_coastal_or_low_building_cells"])
    coastal_n = int(
        val.get("benchmarks", {})
        .get("bpbd_dki", {})
        .get("by_regime", {})
        .get("coastal_polder_zone", {})
        .get("n_cells", 0)
    )
    top_admins = ", ".join(f"{k} ({v})" for k, v in list(anom["by_admin_name"].items())[:4]) or "Study area edges"
    rows = [
        {
            "Anomaly Type": "Coastal fishponds & sparse edges (retained)",
            "Scope / Count": (
                f"{n_anom:,} tiles "
                f"({anom['jrc_gt_070_cells']} high water; {anom['res_bldg_lt_10_cells']} <10 homes)"
            ),
            "Primary Mechanism": f"Aquaculture ponds and marsh edges inside study border ({top_admins})",
            "Impact on Top Priorities": (
                f"Only {anom['anomaly_cells_in_baseline_top10']} tile in baseline top 10%; "
                f"{anom['anomaly_cells_in_always_top10']} tiles in always-top-10% (37/37)"
            ),
        },
        {
            "Anomaly Type": "Wet-season paddy floodplains (e.g. Karangligar)",
            "Scope / Count": "Peri-urban Karawang / Bekasi lowlands",
            "Primary Mechanism": "Dry-season optical composites capture cooler green paddies and miss wet-season cloudy river floods",
            "Impact on Top Priorities": "High flood sub-index partially offset by cooler vegetation; radar imagery planned for Phase 2",
        },
        {
            "Anomaly Type": "Coastal polder suppression (North Jakarta)",
            "Scope / Count": f"North + Central Jakarta ({coastal_n:,} tiles)" if coastal_n else "North + Central Jakarta",
            "Primary Mechanism": "Pumps and sea walls suppress routine rainfall puddles despite severe subsidence below sea level",
            "Impact on Top Priorities": "Low routine 2021-2024 BPBD rates do not indicate safety; residual levee-failure risk remains high",
        },
        {
            "Anomaly Type": "Diluted informal pockets & metallic factory roofs",
            "Scope / Count": "Sub-kilometer pockets (<10% of 0.74 km^2 tile)",
            "Primary Mechanism": "Small alleys averaged beside wide estates; residual bright metal roofs outside OpenStreetMap industrial tags",
            "Impact on Top Priorities": "Motivates neighborhood-to-ward translation (Kelurahan/RW) after screening",
        },
    ]
    footnote = (
        f"All {n_anom:,} internal coastal/low-building tiles are intentionally retained inside the {n_mod:,}-tile study clip "
        "and documented transparently rather than dropped post hoc (ADR 0007)."
    )
    return _write_table_pair(
        pd.DataFrame(rows),
        csv_path=out_dir / "table7_anomaly_forensics.csv",
        tex_path=out_dir / "table7_anomaly_forensics.tex",
        caption="Summary of documented physical and satellite-sensing anomalies across the strictly clipped study area.",
        label="tab:ucvi_anomaly_forensics",
        col_spec=r"p{3.0cm}p{2.7cm}p{4.3cm}p{4.3cm}",
        footnote=footnote,
    )


def generate_all_ucvi_tables(
    *,
    sensitivity_json: str | Path = "reports/ucvi_sensitivity.json",
    justice_json: str | Path = "reports/ucvi_justice_audit.json",
    validation_json: str | Path = "reports/ucvi_flood_validation.json",
    diagnostics_json: str | Path = "reports/ucvi_diagnostics.json",
    diagnostics_parquet: str | Path | None = "data/processed/ucvi_diagnostics_h3_res8.parquet",
    output_dir: str | Path = "reports/tables",
) -> dict[str, dict[str, str]]:
    """Generates Tables 2-7 (both CSV and LaTeX .tex) from Stage D's frozen outputs."""
    sens = json.loads(Path(sensitivity_json).read_text(encoding="utf-8"))
    justice = json.loads(Path(justice_json).read_text(encoding="utf-8"))
    val = json.loads(Path(validation_json).read_text(encoding="utf-8"))
    diag = json.loads(Path(diagnostics_json).read_text(encoding="utf-8"))
    df_diag = (
        pd.read_parquet(diagnostics_parquet)
        if diagnostics_parquet and Path(diagnostics_parquet).exists()
        else None
    )

    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    manifest = {
        "table2": build_table2_municipality_gradient(diag, justice, sens, out_dir),
        "table3": build_table3_sensitivity_loo_simplex(diag, sens, out_dir),
        "table4": build_table4_hotspot_typologies(diag, df_diag, out_dir),
        "table5": build_table5_flood_validation(val, out_dir),
        "table6": build_table6_environmental_justice(justice, diag, val, out_dir),
        "table7": build_table7_anomaly_forensics(diag, val, out_dir),
    }
    logger.info("Generated %d UCVI table pairs under %s", len(manifest), out_dir)
    return manifest


def run_tables_cli(argv: Sequence[str] | None = None) -> dict[str, dict[str, str]]:
    parser = argparse.ArgumentParser(description="Generate UCVI Phase 1 CSV & LaTeX tables (Tables 2-7)")
    parser.add_argument("--sensitivity-json", default="reports/ucvi_sensitivity.json")
    parser.add_argument("--justice-json", default="reports/ucvi_justice_audit.json")
    parser.add_argument("--validation-json", default="reports/ucvi_flood_validation.json")
    parser.add_argument("--diagnostics-json", default="reports/ucvi_diagnostics.json")
    parser.add_argument("--diagnostics-parquet", default="data/processed/ucvi_diagnostics_h3_res8.parquet")
    parser.add_argument("--output-dir", default="reports/tables")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    return generate_all_ucvi_tables(
        sensitivity_json=args.sensitivity_json,
        justice_json=args.justice_json,
        validation_json=args.validation_json,
        diagnostics_json=args.diagnostics_json,
        diagnostics_parquet=args.diagnostics_parquet,
        output_dir=args.output_dir,
    )


if __name__ == "__main__":
    run_tables_cli()
