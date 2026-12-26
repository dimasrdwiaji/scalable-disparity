"""
Publication-Ready CSV & LaTeX Table Generator for UCVI Phase 1 (ADR 0007 + Review Fixes):
Generates Tables 2-8 strictly from frozen JSON/CSV/Parquet outputs under `reports/tables/`:
  - Table 2: Pillar overlap, UCVI municipal gradient, local top-10% & WHO threshold notes (RQ1)
  - Table 3: Sensitivity summary — alternative aggregations, re-standardized tiers,
             hand_p10_m swap, k=6 missing-LST imputation, LOO (non-causal), and 37-pt simplex (RQ2)
  - Table 4: Deterministic zero-ML hotspot typologies & external ground-truth overlap (RQ2)
  - Table 5: Symmetric fixed-predictor multi-regime observed flood check (ZERO predictor
             switching; exposes all inversions side by side) (Section 4.3)
  - Table 6: Environmental justice audit across DKI Pergub 90 & Karawang KOTAKU (full +
             SMOD=30 urban-matched), spatially adjusted p_eff (n_eff), 37-weight stability,
             within-DKI FDR LISA, and observed chronic BPBD floods (RQ3)
  - Table 7: Known physical, missing-LST attrition (424 dropped in-area tiles), and anomaly forensics
  - Table 8: Compact peer-review diagnostic summary (effective weights, VIF/single-proxy baselines,
             overlap-threshold matrix, and within-municipality local APBD priority tiers)

Follows `docs/author_style_guide.md`: plain-English labels (zero raw variable/tool names in
LaTeX prose), locked third pillar "Neighborhood Morphology and Green Buffering (V)" (compact
"Morphology & Green Buffering" inside tight column headers), consistent half-up rounding, and
clean LF line endings.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
from collections.abc import Sequence
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

import pandas as pd

from ..ucvi.review_diagnostics import standardize_admin_display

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
    "hand_p10_m": "Lowest river height in tile (p10)",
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

TABLE5_SYMMETRIC_COLS: tuple[tuple[str, str], ...] = (
    ("ucvi_sub_flood_runoff", "Flood & Runoff"),
    ("hand_mean_m", "Mean River Ht."),
    ("hand_p10_m", "Low River Ht. (p10)"),
    ("wc_impervious_share", "Impervious %"),
    ("res_building_density_km2", "Bldg. Density"),
    ("ucvi_score", "Composite UCVI"),
)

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
    """Single-pass LaTeX escaping with clean math formatting for PM2.5, MPI+, m^2, km^2, ug/m3, degC, dagger, and em-dash."""
    s = str(text)
    placeholders = [
        ("PM2.5", "\x00PM25\x00"),
        ("MPI+", "\x00MPIP\x00"),
        ("km^2", "\x00KM2\x00"),
        ("m^2", "\x00M2\x00"),
        ("ug/m3", "\x00UGM3\x00"),
        ("°C", "\x00DEGC\x00"),
        ("†", "\x00DAGGER\x00"),
        ("—", "\x00EMDASH\x00"),
    ]
    for tok, ph in placeholders:
        s = s.replace(tok, ph)

    s = _TEX_SPECIAL_RE.sub(lambda m: _TEX_SPECIAL_MAP[m.group(1)], s)

    s = s.replace("\x00PM25\x00", r"$\text{PM}_{2.5}$")
    s = s.replace("\x00MPIP\x00", r"$\text{MPI}^+$")
    s = s.replace("\x00KM2\x00", r"$\text{km}^2$")
    s = s.replace("\x00M2\x00", r"$\text{m}^2$")
    s = s.replace("\x00UGM3\x00", r"$\mu\text{g/m}^3$")
    s = s.replace("\x00DEGC\x00", r"$^\circ\text{C}$")
    s = s.replace("\x00DAGGER\x00", r"$\dagger$")
    s = s.replace("\x00EMDASH\x00", "---")
    return s


def _round_half_up(val: float | None, decimals: int = 2) -> str:
    """Deterministic half-up rounding avoiding Python banker's rounding discrepancies."""
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return "--"
    q = Decimal("1") if decimals <= 0 else Decimal("1").scaleb(-decimals)
    return str(Decimal(str(val)).quantize(q, rounding=ROUND_HALF_UP))


def _fmt(val: Any, decimals: int = 2, suffix: str = "", signed: bool = False) -> str:
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return "--"
    if isinstance(val, int):
        return f"{val:+,}{suffix}" if signed else f"{val:,}{suffix}"
    if isinstance(val, float):
        txt = _round_half_up(val, decimals)
        if signed and float(txt) > 0:
            txt = f"+{txt}"
        return f"{txt}{suffix}"
    return str(val)


def _fmt_p(p: Any) -> str:
    if p is None or (isinstance(p, float) and pd.isna(p)):
        return "--"
    pv = float(p)
    if pv < 1e-4:
        return "<0.0001"
    return _round_half_up(pv, 4)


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
        cells = []
        for c in df.columns:
            raw_v = str(row[c])
            if raw_v.startswith("  "):
                cells.append(r"\quad " + _tex_escape(raw_v[2:]))
            else:
                cells.append(_tex_escape(raw_v))
        body_lines.append(" & ".join(cells) + r" \\")

    use_resize = "p{" not in col_spec
    tab_open = [r"\resizebox{\textwidth}{!}{%", rf"\begin{{tabular}}{{{col_spec}}}"] if use_resize else [rf"\begin{{tabular}}{{{col_spec}}}"]
    tab_close = [r"\end{tabular}", r"}"] if use_resize else [r"\end{tabular}"]

    tex_lines = [
        r"\begin{table}[htbp]",
        r"\centering",
        rf"\caption{{{_tex_escape(caption)}}}",
        rf"\label{{{label}}}",
        r"\scriptsize",
        r"\renewcommand{\arraystretch}{1.08}",
        *tab_open,
        r"\toprule",
        headers,
        r"\midrule",
        *body_lines,
        r"\bottomrule",
        *tab_close,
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
    review: dict[str, Any] | None = None,
) -> dict[str, str]:
    """Table 2: Pillar overlap, UCVI municipal gradient, local top-10%, and context thresholds (RQ1)."""
    local_map: dict[str, dict[str, Any]] = {}
    if review and "local_apbd_and_qa_hygiene" in review:
        for r in review["local_apbd_and_qa_hygiene"].get("local_apbd_tiers", []):
            local_map[str(r["municipality_group"])] = r

    rows = []
    for m in diag["municipality_summary"]["by_municipality_group"]:
        key = m["municipality_group"]
        loc_info = local_map.get(key)
        local_col = (
            f"{loc_info['local_always_top10_37']:,} / {loc_info['local_baseline_top10']:,}"
            if loc_info
            else "--"
        )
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
                "Local Always / Top-10%": local_col,
                "Clustered Hotspots": f"{m.get('lisa_hh_cells', 0):,}",
            }
        )

    u_sum = sens["ucvi_summary"]
    p_status = diag["simplex_priority_persistence"]["pillars"]["status_counts"]
    always_tot = p_status["always_top10"]
    n_mod = int(diag["modelled_cells"])
    lisa_hh = int(justice["lisa_ucvi_summary"]["hh_cells"])
    tot_loc_always = sum(int(v["local_always_top10_37"]) for v in local_map.values()) if local_map else 0
    tot_loc_top = sum(int(v["local_baseline_top10"]) for v in local_map.values()) if local_map else 0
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
            "Always Top-10% (37/37)": f"{always_tot:,} ({_round_half_up(100.0 * always_tot / n_mod, 1)}%)",
            "Local Always / Top-10%": f"{tot_loc_always:,} / {tot_loc_top:,}" if local_map else "--",
            "Clustered Hotspots": f"{lisa_hh:,}",
        }
    )

    sp = diag["pillar_overlap"]["pairwise_spearman"]
    venn = diag["pillar_overlap"]["pillar_top_venn_counts"]
    ineq = justice["hexagonal_inequality"]["ucvi_score"]
    eff_note = ""
    if review and "effective_weights_and_tier_restd" in review:
        pe = review["effective_weights_and_tier_restd"]["pillar_effective_weights"]
        he = review["effective_weights_and_tier_restd"]["hazard_subdomain_effective_weights"]
        eff_note = (
            f" Effective variance weights (nominal 33.3% each): E={_round_half_up(pe['exposure']['effective_var_share_pct'], 1)}%, "
            f"V={_round_half_up(pe['vulnerability']['effective_var_share_pct'], 1)}%, "
            f"H={_round_half_up(pe['hazard']['effective_var_share_pct'], 1)}% "
            f"(inside H: PM2.5={_round_half_up(he['air_quality']['effective_var_share_pct'], 1)}%, "
            f"thermal={_round_half_up(he['thermal']['effective_var_share_pct'], 1)}%, "
            f"flood={_round_half_up(he['flood_runoff']['effective_var_share_pct'], 1)}%)."
        )
    ind_sp = diag.get("pillar_overlap", {}).get("indicator_uniformity_and_spread", {})
    lst_sp = ind_sp.get("lst_k", {})
    lst_note = (
        f"; daytime surface temperature spans {_round_half_up(lst_sp['min_c'], 1)}-{_round_half_up(lst_sp['max_c'], 1)} °C "
        f"(median {_round_half_up(lst_sp['median_c'], 1)} °C, P90 {_round_half_up(lst_sp['p90_c'], 1)} °C)"
        if lst_sp.get("min_c") is not None and lst_sp.get("max_c") is not None
        else (
            f"; daytime surface temperature median {_round_half_up(lst_sp['median_c'], 1)} °C "
            f"(P10-P90: {_round_half_up(lst_sp['p10_c'], 1)}-{_round_half_up(lst_sp['p90_c'], 1)} °C)"
            if lst_sp.get("median_c") is not None
            else ""
        )
    )
    footnote = (
        f"Computed across {n_mod:,} urban tiles clipped strictly to Jabodetabek and Karawang "
        "(first-stage physical screening only; excludes household adaptive capacity and land subsidence). "
        "Pillars are Environmental Hazard (H), Residential Exposure (E), and Neighborhood Morphology and Green Buffering (V). "
        f"Pairwise pillar Spearman rho: H-E = {_round_half_up(sp['hazard__vs__exposure']['spearman_rho'], 2)}, "
        f"H-V = {_round_half_up(sp['hazard__vs__vulnerability']['spearman_rho'], 2)}, "
        f"E-V = {_round_half_up(sp['exposure__vs__vulnerability']['spearman_rho'], 2)}; "
        f"all three pillars overlap in the top 20% on {venn['all_three_pillars']:,} tiles "
        f"({_round_half_up(venn['all_three_pillars_pct'], 2)}%, {_round_half_up(venn['all_three_lift_vs_independence'], 2)}x independence, reflecting shared urban-core co-location)."
        f"{eff_note} "
        "Local Always / Top-10% reports each city's own 37-weight priority list alongside the regional benchmark. "
        f"Note on absolute thresholds: percentiles obscure region-wide exposure (100% of tiles exceed the WHO PM2.5 guideline of 15 ug/m3{lst_note}). "
        f"For archive parity only, unweighted Gini = {_round_half_up(ineq['gini_unweighted'], 4)} and Palma = {_round_half_up(ineq['palma_unweighted'], 4)}, "
        "though ratio-scale Gini/Palma are not directly interpretable on a mean-100 interval index; use top-10% concentration ratios instead."
    )
    return _write_table_pair(
        pd.DataFrame(rows),
        csv_path=out_dir / "table2_pillar_overlap_municipality.csv",
        tex_path=out_dir / "table2_pillar_overlap_municipality.tex",
        caption="Regional UCVI gradient, three-pillar medians, regional and local priority persistence, and clustered hotspots across Jabodetabek and Karawang.",
        label="tab:ucvi_municipality_gradient",
        col_spec="lrrrrrrrrrr",
        footnote=footnote,
    )


def build_table3_sensitivity_loo_simplex(
    diag: dict[str, Any],
    sens: dict[str, Any],
    out_dir: Path,
    review: dict[str, Any] | None = None,
) -> dict[str, str]:
    """Table 3: Sensitivity summary — alternative aggregations, re-std tiers, imputation, LOO, and 37-pt simplex (RQ2)."""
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

    # Review-fix robustness checks (nested arithmetic mean, re-standardized tiers, hand_p10_m swap, k=6 LST imputation)
    if review:
        ew = review.get("effective_weights_and_tier_restd", {})
        if "nested_3tier_arithmetic_mean" in ew:
            nm = ew["nested_3tier_arithmetic_mean"]
            rows.append(
                {
                    "Audit Family": "Alternative Rule",
                    "Test / Omitted Component": "3-tier nested arithmetic mean (no MPI+ penalty)",
                    "Spearman rho": _fmt(nm["spearman_rho"], 4),
                    "Top-10% Jaccard": _fmt(nm["top10_jaccard"], 4),
                    "Key Persistence / Shift": f"{nm['swapped_top10_tiles']} top-10% tiles swapped",
                }
            )
        if "restandardized_tiers_mpi_plus" in ew:
            rs = ew["restandardized_tiers_mpi_plus"]
            rows.append(
                {
                    "Audit Family": "Tier Re-std.",
                    "Test / Omitted Component": "Re-standardized sub-domain & pillar MPI+ (SD=10)",
                    "Spearman rho": _fmt(rs["spearman_rho"], 4),
                    "Top-10% Jaccard": _fmt(rs["top10_jaccard"], 4),
                    "Key Persistence / Shift": (
                        f"{rs['swapped_top10_tiles']} swaps; always 37/37: {rs['always_top10_cells_37_weights']}"
                    ),
                }
            )
        if ew.get("hand_p10_m_swap_sensitivity"):
            hp = ew["hand_p10_m_swap_sensitivity"]
            rows.append(
                {
                    "Audit Family": "Indicator Swap",
                    "Test / Omitted Component": "Swap mean river height for lowest river height (p10)",
                    "Spearman rho": _fmt(hp["spearman_rho_vs_baseline"], 4),
                    "Top-10% Jaccard": _fmt(hp["top10_jaccard_vs_baseline"], 4),
                    "Key Persistence / Shift": f"{hp['swapped_top10_tiles']} top-10% tiles swapped",
                }
            )
        att = review.get("missing_lst_attrition", {})
        if att.get("knn_imputation_sensitivity"):
            ki = att["knn_imputation_sensitivity"]
            rows.append(
                {
                    "Audit Family": "Missing-Data Check",
                    "Test / Omitted Component": f"k=6 spatial imputation of {att['dropped_in_area_cells']} dropped tiles",
                    "Spearman rho": _fmt(ki["spearman_rho_on_original_7719"], 4),
                    "Top-10% Jaccard": _fmt(ki["top10_jaccard_on_original_7719"], 4),
                    "Key Persistence / Shift": (
                        f"{ki['dropped_cells_entering_top10']}/{att['dropped_in_area_cells']} "
                        f"({_round_half_up(ki['dropped_cells_entering_top10_pct'], 1)}%) enter top-10%; "
                        f"DKI delta={_round_half_up(ki['dki_pergub90_cliffs_delta_imputed'], 3)}"
                    ),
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
                "Key Persistence / Shift": f"Med. shift {_round_half_up(r['median_abs_rank_shift'], 0)} ranks ({_round_half_up(r['median_abs_pct_shift'], 1)} pct pts)",
            }
        )
    for r in loo["by_hazard_subdomain"]:
        rows.append(
            {
                "Audit Family": "Leave-One-Out (Hazard)",
                "Test / Omitted Component": f"Drop {SUBDOMAIN_PLAIN_LABELS.get(r['dropped'], r['dropped'])}",
                "Spearman rho": _fmt(r["spearman_rho"], 4),
                "Top-10% Jaccard": _fmt(r["top10_jaccard"], 4),
                "Key Persistence / Shift": f"Med. shift {_round_half_up(r['median_abs_rank_shift'], 0)} ranks ({_round_half_up(r['median_abs_pct_shift'], 1)} pct pts)",
            }
        )
    for r in loo["by_indicator"][:4]:
        rows.append(
            {
                "Audit Family": "Leave-One-Out (Top Ind.)",
                "Test / Omitted Component": f"Drop {INDICATOR_PLAIN_LABELS.get(r['dropped'], r['dropped'])}",
                "Spearman rho": _fmt(r["spearman_rho"], 4),
                "Top-10% Jaccard": _fmt(r["top10_jaccard"], 4),
                "Key Persistence / Shift": f"Med. shift {_round_half_up(r['median_abs_rank_shift'], 0)} ranks ({_round_half_up(r['median_abs_pct_shift'], 1)} pct pts)",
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
                "Spearman rho": f"{_round_half_up(s['spearman_rho_median'], 4)} ({_round_half_up(s['spearman_rho_min'], 4)}-1.0000)",
                "Top-10% Jaccard": f"{_round_half_up(s['top10_jaccard_median'], 4)} ({_round_half_up(s['top10_jaccard_min'], 4)}-1.0000)",
                "Key Persistence / Shift": (
                    f"Always 37/37: {st['always_top10']:,} ({_round_half_up(s['always_top10_pct_of_baseline_top10'], 1)}% of top-10%); "
                    f"Sensitive: {st['priority_sensitive']:,}"
                ),
            }
        )

    footnote = (
        "Leave-one-out checks measure index formula sensitivity, not statistical significance or physical causation. "
        "Top-10% Jaccard is the overlap share (shared top-10% tiles divided by the combined union of both top-10% sets; 1.00 = identical lists). "
        "Note that the top-level MPI+ penalty behaves nearly identically to a simple arithmetic mean of the three pillars (9/772 swaps); "
        "it is therefore framed as weakly non-compensatory rather than strongly penalizing single-pillar spikes. "
        "The 37-point interior weight grid evaluates every valid weight triple from 10% to 80% in 10% steps (no zeros) plus the exact equal baseline (1/3, 1/3, 1/3)."
    )
    return _write_table_pair(
        pd.DataFrame(rows),
        csv_path=out_dir / "table3_sensitivity_loo_simplex.csv",
        tex_path=out_dir / "table3_sensitivity_loo_simplex.tex",
        caption="UCVI robustness across alternative aggregation rules, tier re-standardization, missing-data imputation, leave-one-out omission checks, and the 37-point interior weight grid.",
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

    example_map: dict[str, str] = {}
    if df_diag is not None and "admin_name" in df_diag.columns and "hotspot_typology" in df_diag.columns:
        mod = df_diag[df_diag["is_modelled"].fillna(False).astype(bool)]
        top_mod = mod[mod["ucvi_score"] >= float(mod["ucvi_score"].quantile(0.90))]
        for typ, grp in top_mod.groupby("hotspot_typology"):
            top_admins = [standardize_admin_display(a) for a in grp["admin_name"].value_counts().head(2).index.tolist()]
            example_map[str(typ)] = ", ".join(top_admins)

    def _fmt_ov(row_d: dict[str, Any], n_key: str, d_key: str, pct_key: str) -> str:
        if n_key not in row_d:
            return "--"
        den = int(row_d[d_key])
        flag = "†" if den < 15 else ""
        return f"{row_d[n_key]}/{den} ({_round_half_up(row_d[pct_key], 1)}%){flag}"

    rows = []
    for r in top_rows:
        typ = str(r["typology"])
        rows.append(
            {
                "Hotspot Profile": typ.replace("Morphology-and-Green-Deficit-Led", "Morphology & Green Deficit-Led"),
                "Tiles": f"{r['cells']:,} ({_round_half_up(r['share_pct'], 1)}%)",
                "Med. UCVI": _fmt(r["ucvi_median"], 2),
                "Med. H / E / V": f"{_round_half_up(r['hazard_median'], 1)} / {_round_half_up(r['exposure_median'], 1)} / {_round_half_up(r['vulnerability_median'], 1)}",
                "DKI Pergub 90": _fmt_ov(r, "pergub90_inside_n", "pergub90_inside_denom", "pergub90_inside_pct"),
                "GFD Flood": _fmt_ov(r, "gfd_flooded_any_n", "gfd_flooded_any_denom", "gfd_flooded_any_pct"),
                "BPBD Chronic (>=5d)": _fmt_ov(r, "bpbd_chronic_5d_n", "bpbd_chronic_5d_denom", "bpbd_chronic_5d_pct"),
                "Main Locations": example_map.get(typ, "--"),
            }
        )

    share_sum = sum(float(_round_half_up(100.0 * r["cells"] / max(n_top, 1), 1)) for r in top_rows)
    always_typs = diag["hotspot_typologies"].get("always_top10_no_regrets", {}).get("typologies", [])
    always_tot = max(sum(int(r["cells"]) for r in always_typs), 1)
    always_note = "; ".join(
        f"{r['typology']}: {r['cells']} ({_round_half_up(100.0 * r['cells'] / always_tot, 1)}%)"
        for r in always_typs
    )
    footnote = (
        f"Deterministic, zero-ML profiles for the {n_top:,} baseline top-10% UCVI tiles "
        f"(displayed profile percentages sum to {_round_half_up(share_sum, 1)}% due to rounding). "
        "Pergub 90 and BPBD chronic (>=5 flood-days, 2021-2024) denominators reflect tiles inside Mainland DKI Jakarta. "
        "†Denotes small denominator (n < 15); interpret percentage cautiously. "
        f"Across all 37 pillar weights (10-80%), all always-top-10% tiles fall inside the two three-high-pillar core profiles ({always_note}) — "
        "an algebraic consequence of staying above the 90th percentile under every extreme 80% single-pillar tilt."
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
    """
    Table 5: SYMMETRIC fixed-predictor multi-regime observed flood check (Section 4.3).
    Reports ROC-AUC for ALL six core predictors on EVERY row with ZERO predictor switching,
    transparently exposing both successes and inversions (e.g. BPBD flood sub-index = 0.374,
    GFD impervious = 0.249, GFD UCVI = 0.346, BPBD building density = 0.601).
    """
    rows: list[dict[str, Any]] = []

    def _add_symmetric_row(label: str, n_cells: int, n_pos: int, prev: float, metrics_map: dict[str, Any]) -> None:
        rec: dict[str, Any] = {
            "Benchmark & Regime": label,
            "Tiles (Flooded)": f"{n_cells:,} ({n_pos:,}; {_round_half_up(100.0 * prev, 1)}%)",
        }
        for col_key, col_hdr in TABLE5_SYMMETRIC_COLS:
            m = metrics_map.get(col_key)
            rec[col_hdr] = _round_half_up(m["roc_auc"], 3) if (m and m.get("roc_auc") is not None) else "--"
        rows.append(rec)

    gfd = val["benchmarks"]["gfd_regional"]
    _add_symmetric_row(
        "GFD 250 m — Full Study Area",
        int(gfd["n_covered_cells"]),
        int(gfd["n_flooded_cells"]),
        float(gfd["prevalence"]),
        gfd["metrics"],
    )
    for mk in ("tangerang", "bekasi", "karawang", "dki_jakarta", "bogor", "depok"):
        if mk not in gfd.get("by_municipality", {}):
            continue
        mv = gfd["by_municipality"][mk]
        tag = "*" if mk == "depok" else ""
        _add_symmetric_row(
            f"  GFD — {MUNI_LABELS.get(mk, mk)}{tag}",
            int(mv["n_cells"]),
            int(mv["n_flooded"]),
            float(mv["prevalence"]),
            mv["metrics"],
        )

    bpbd = val["benchmarks"]["bpbd_dki"]
    _add_symmetric_row(
        "BPBD DKI (2021-2024) — All DKI",
        int(bpbd["n_covered_cells"]),
        int(bpbd["n_flooded_cells"]),
        float(bpbd["prevalence"]),
        bpbd["metrics"],
    )
    c_reg = bpbd["by_regime"]["coastal_polder_zone"]
    _add_symmetric_row(
        "  BPBD — Coastal Polder (N+C)",
        int(c_reg["n_cells"]),
        int(c_reg["n_flooded"]),
        float(c_reg["prevalence"]),
        c_reg["metrics"],
    )
    i_reg = bpbd["by_regime"]["inland_river_zone"]
    _add_symmetric_row(
        "  BPBD — Inland River (S+E+W)",
        int(i_reg["n_cells"]),
        int(i_reg["n_flooded"]),
        float(i_reg["prevalence"]),
        i_reg["metrics"],
    )
    chr_tier = bpbd["severity_tiers"]["chronic_ge5_days"]
    _add_symmetric_row(
        "  BPBD — Chronic (>=5 days)",
        int(chr_tier["n_cells"]),
        int(chr_tier["n_positive"]),
        float(chr_tier["prevalence"]),
        chr_tier["metrics"],
    )

    cross = val["cross_benchmark_agreement_dki"]
    def _ci_txt(d: dict[str, Any], key: str) -> str:
        m = d.get(key, {})
        if m.get("roc_auc_ci95_low") is None or m.get("roc_auc_ci95_high") is None:
            return _round_half_up(m["roc_auc"], 3) if m.get("roc_auc") is not None else "--"
        return f"{_round_half_up(m['roc_auc'], 3)} [95% CI {_round_half_up(m['roc_auc_ci95_low'], 3)}-{_round_half_up(m['roc_auc_ci95_high'], 3)}]"

    dep_m = gfd.get("by_municipality", {}).get("depok", {}).get("metrics", {}).get("ucvi_sub_flood_runoff", {})
    dep_note = (
        f"*Depok has only 2 flooded tiles out of 275 in 2000-2018 GFD (Mann-Whitney U={_round_half_up(dep_m['mw_u'], 1)}, p={_fmt_p(dep_m['mw_p'])})."
        if dep_m.get("mw_u") is not None
        else "*Depok has only 2 flooded tiles out of 275 in 2000-2018 GFD."
    )
    footnote = (
        "Symmetric fixed-predictor ROC-AUC matrix: zero predictor switching across rows (modeled national risk maps such as inaRISK are excluded). "
        "AUC < 0.50 reveals an inverted ranking — explicitly separating regional floodplain/coastal terrain (GFD) from dense inner-city drainage/river logs (BPBD). "
        f"Key Hanley-McNeil 95% CIs: GFD Full Flood & Runoff = {_ci_txt(gfd['metrics'], 'ucvi_sub_flood_runoff')}, "
        f"GFD Impervious % = {_ci_txt(gfd['metrics'], 'wc_impervious_share')}, "
        f"GFD UCVI = {_ci_txt(gfd['metrics'], 'ucvi_score')}; "
        f"BPBD All Flood & Runoff = {_ci_txt(bpbd['metrics'], 'ucvi_sub_flood_runoff')}, "
        f"BPBD Bldg. Density = {_ci_txt(bpbd['metrics'], 'res_building_density_km2')}, "
        f"BPBD UCVI = {_ci_txt(bpbd['metrics'], 'ucvi_score')}. "
        "Unclamped out-of-fold logistic Brier Skill Scores (positive even for inverted predictors) are archived in the JSON report alongside clamped scores. "
        f"Inside Mainland DKI ({cross['n_dki_cells']} tiles), GFD (n={cross['gfd_flooded_cells']}) and BPBD (n={cross['bpbd_flooded_cells']}) overlap on only "
        f"{cross['both_flooded_cells']} tiles (Jaccard = {_round_half_up(cross['jaccard_overlap'], 3)}). "
        f"{dep_note} Low routine BPBD rates in coastal North Jakarta reflect pumped polders rather than safety from subsidence or levee failure."
    )
    return _write_table_pair(
        pd.DataFrame(rows),
        csv_path=out_dir / "table5_flood_validation_regimes.csv",
        tex_path=out_dir / "table5_flood_validation_regimes.tex",
        caption="Symmetric multi-regime observed flood check (ROC-AUC across all six core predictors) contrasting regional satellite floods and inner-city Jakarta logs.",
        label="tab:ucvi_flood_validation",
        col_spec="lcrrrrrr",
        footnote=footnote,
    )


def build_table6_environmental_justice(
    justice: dict[str, Any],
    diag: dict[str, Any],
    val: dict[str, Any],
    out_dir: Path,
    review: dict[str, Any] | None = None,
) -> dict[str, str]:
    """Table 6: Equity audit across Pergub 90 & Karawang KOTAKU (full + SMOD=30) with spatial p_eff (RQ3)."""
    rows: list[dict[str, Any]] = []
    eq_p = diag["simplex_priority_persistence"]["pillars"]["equity_disparity_stability"]

    dki_eff_map: dict[str, Any] = {}
    krw_eff_map: dict[str, Any] = {}
    krw_mat_p: dict[str, Any] = {}
    krw_smod30: dict[str, Any] = {}
    lisa_fdr: dict[str, Any] = {}
    if review and "spatial_equity_and_urban_matching" in review:
        sem = review["spatial_equity_and_urban_matching"]
        dki_eff_map = sem.get("dki_pergub90_pillar_eff_p", {})
        krw_eff_map = sem.get("karawang_kotaku_pillar_eff_p", {})
        for r in sem.get("karawang_kotaku_threshold_matrix", {}).get("threshold_matrix", []):
            if r.get("threshold_label") == ">=1%":
                krw_mat_p = r
        krw_smod30 = sem.get("karawang_kotaku_smod30_matched", {})
        lisa_fdr = sem.get("within_dki_lisa_999perms", {})

    for bench_label, j_key, eq_key in (
        ("DKI Jakarta (Pergub 90, >=5%)", "dki_pergub90_audit", "dki_pergub90"),
        ("Karawang All (KOTAKU, >=1%)", "karawang_kotaku_audit", "karawang_kotaku"),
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
                    f"delta {_round_half_up(es['cliffs_delta_min'], 2)}-{_round_half_up(es['cliffs_delta_max'], 2)}; "
                    f"conc. {_round_half_up(es['top10_conc_ratio_min'], 2)}-{_round_half_up(es['top10_conc_ratio_max'], 2)}x"
                )
            p_eff_txt = "--"
            if j_key == "dki_pergub90_audit" and metric_col in dki_eff_map:
                ep = dki_eff_map[metric_col]
                p_eff_txt = f"{_fmt_p(ep['eff_p'])} ({_round_half_up(ep['n_eff'], 0)})"
            elif j_key == "karawang_kotaku_audit" and metric_col in krw_eff_map:
                ep = krw_eff_map[metric_col]
                p_eff_txt = f"{_fmt_p(ep['eff_p'])} ({_round_half_up(ep['n_eff'], 0)})"
            elif j_key == "karawang_kotaku_audit" and metric_col == "ucvi_score" and krw_mat_p:
                p_eff_txt = f"{_fmt_p(krw_mat_p['eff_p'])} ({_round_half_up(krw_mat_p['n_eff'], 0)})"

            rows.append(
                {
                    "Jurisdiction & Benchmark": f"{bench_label}: {metric_name}" if metric_col == "ucvi_score" else metric_name,
                    "Inside / Outside": f"{aud['n_inside']} / {aud['n_outside']}",
                    "Median Diff": _fmt(st["median_diff"], 2, signed=True),
                    "Cliff's delta": _fmt(st["cliffs_delta"], 3, signed=True),
                    "p (naive)": _fmt_p(st["mannwhitney_p"]),
                    "p_eff (n_eff)": p_eff_txt,
                    "Top-10% Conc.": f"{_round_half_up(st['top10_concentration_ratio'], 2)}x",
                    "37-Weight Range / Note": simplex_col,
                }
            )
        lisa = aud["lisa_hh_overlap"]
        rows.append(
            {
                "Jurisdiction & Benchmark": f"{bench_label}: Regional Cluster Overlap",
                "Inside / Outside": f"{lisa['inside_hh_cells']}/{aud['n_inside']} vs. {lisa['outside_hh_cells']}/{aud['n_outside']}",
                "Median Diff": f"{_fmt(100.0 * (lisa['inside_hh_share'] - lisa['outside_hh_share']), 1, signed=True)} pp",
                "Cliff's delta": f"OR {_round_half_up(lisa['odds_ratio'], 2)}",
                "p (naive)": _fmt_p(lisa["fisher_p"]),
                "p_eff (n_eff)": "--",
                "Top-10% Conc.": "--",
                "37-Weight Range / Note": "Local hotspot cluster odds ratio",
            }
        )
        if j_key == "karawang_kotaku_audit" and krw_smod30.get("metrics"):
            for mcol, mname in (
                ("ucvi_score", "Karawang Urban-Matched (SMOD=30): UCVI"),
                ("ucvi_hazard", "  Urban-Matched Hazard (H)"),
                ("ucvi_exposure", "  Urban-Matched Exposure (E)"),
                ("ucvi_vulnerability", "  Urban-Matched Morphology & Green (V)"),
            ):
                km = krw_smod30["metrics"][mcol]
                rows.append(
                    {
                        "Jurisdiction & Benchmark": mname,
                        "Inside / Outside": f"{krw_smod30['n_inside']} / {krw_smod30['n_outside']}",
                        "Median Diff": _fmt(km["median_diff"], 2, signed=True),
                        "Cliff's delta": _fmt(km["cliffs_delta"], 3, signed=True),
                        "p (naive)": _fmt_p(km["naive_p"]),
                        "p_eff (n_eff)": f"{_fmt_p(km['eff_p'])} ({_round_half_up(km['n_eff'], 0)})",
                        "Top-10% Conc.": "--",
                        "37-Weight Range / Note": "Controls urban vs. rural plain",
                    }
                )

    if lisa_fdr:
        rows.append(
            {
                "Jurisdiction & Benchmark": "DKI Within-City LISA (999 perms, BH-FDR)",
                "Inside / Outside": (
                    f"{lisa_fdr['hh_bh_fdr05_inside']}/{lisa_fdr['hh_bh_fdr05']} HH"
                ),
                "Median Diff": "--",
                "Cliff's delta": f"OR {_round_half_up(lisa_fdr['hh_bh_fdr05_or'], 2)}",
                "p (naive)": _fmt_p(lisa_fdr["hh_bh_fdr05_fisher_p"]),
                "p_eff (n_eff)": "BH q<0.05",
                "Top-10% Conc.": "--",
                "37-Weight Range / Note": "Centered within DKI (non-saturated)",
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
                "Median Diff": f"{_fmt(100.0 * (o['rate_inside'] - o['rate_outside']), 1, signed=True)} pp",
                "Cliff's delta": f"RR {_round_half_up(o['risk_ratio'], 2)}x",
                "p (naive)": _fmt_p(o["fisher_p"]),
                "p_eff (n_eff)": "--",
                "Top-10% Conc.": f"OR {_round_half_up(o['odds_ratio'], 2)}",
                "37-Weight Range / Note": "Independent observed impact (2021-2024)",
            }
        )

    sev_n = val.get("pergub90_observed_flood_audit", {}).get("severity_tier_monotonicity", {}).get("n_overlapping_cells")
    sev_note = f" Note: severity-tier correlation uses all overlapping Pergub 90 tiles (n={sev_n} vs. 368 at >=5% overlap)." if sev_n else ""
    footnote = (
        "Settlement inventories are held strictly outside UCVI inputs and represent politically mediated administrative proxies "
        "(whole-city Depok KOTAKU excluded; Bekasi, Tangerang, Bogor, and Depok remain unaudited). "
        "p_eff adjusts Mann-Whitney inference for lag-1 spatial autocorrelation via effective sample size n_eff = n(1-I)/(1+I). "
        "DKI Pergub 90 remains strongly significant after spatial adjustment and within-DKI FDR LISA correction (note: regional LISA marks 87.2% of DKI as saturated HH). "
        "In contrast, matching Karawang KOTAKU strictly to urban-core tiles (SMOD=30) shrinks the UCVI median gap by ~70% and eliminates the Morphology & Green gap, "
        "demonstrating that full-Karawang disparity mixes informal status with urban-vs.-rural-plain contrast."
        f"{sev_note}"
    )
    return _write_table_pair(
        pd.DataFrame(rows),
        csv_path=out_dir / "table6_environmental_justice.csv",
        tex_path=out_dir / "table6_environmental_justice.tex",
        caption="Held-out environmental justice audit across DKI Jakarta (Pergub 90) and Karawang (KOTAKU, full and urban-matched), spatially adjusted inference, and observed chronic flooding.",
        label="tab:ucvi_environmental_justice",
        col_spec="lcrrrrrl",
        footnote=footnote,
    )


def build_table7_anomaly_forensics(
    diag: dict[str, Any],
    val: dict[str, Any],
    out_dir: Path,
    review: dict[str, Any] | None = None,
) -> dict[str, str]:
    """Table 7: Known physical, missing-LST attrition (424 dropped in-area tiles), and anomaly forensics."""
    anom = diag["retained_anomaly_audit"]
    n_mod = int(diag["modelled_cells"])
    n_anom = int(anom["retained_coastal_or_low_building_cells"])
    both_n = 0
    nn_note = ""
    if review and "local_apbd_and_qa_hygiene" in review:
        qh = review["local_apbd_and_qa_hygiene"].get("qa_hygiene_notes", {})
        both_n = int(qh.get("anomaly_both_criteria", 0))
        nn_note = (
            f" Roof-spacing tail: median {_round_half_up(qh['res_nn_p25_median_m'], 2)} m, "
            f"P99 {_round_half_up(qh['res_nn_p25_p99_m'], 2)} m, max {_round_half_up(qh['res_nn_p25_max_m'], 1)} m."
        )
    coastal_n = int(
        val.get("benchmarks", {})
        .get("bpbd_dki", {})
        .get("by_regime", {})
        .get("coastal_polder_zone", {})
        .get("n_cells", 0)
    )
    top_admins = (
        ", ".join(f"{standardize_admin_display(k)} ({v})" for k, v in list(anom["by_admin_name"].items())[:4])
        or "Study area edges"
    )
    rows = []
    if review and "missing_lst_attrition" in review:
        att = review["missing_lst_attrition"]
        dk_d = att.get("profile_dropped_dki", {})
        dk_k = att.get("profile_kept_dki", {})
        ut = next((r for r in att.get("by_admin_name", []) if r["admin_name"] == "Jakarta Utara"), None)
        jb = next((r for r in att.get("by_admin_name", []) if r["admin_name"] == "Jakarta Barat"), None)
        ut_txt = f"North Jakarta {ut['dropped_cells']}/{ut['urban_cells']} dropped ({ut['missing_lst_cells']} missing LST)" if ut else ""
        jb_txt = f"West Jakarta {jb['dropped_cells']}/{jb['urban_cells']}" if jb else ""
        ki = att.get("knn_imputation_sensitivity", {})
        dki_drop_detail = ""
        if (
            dk_d.get("cells", 0) > 0
            and dk_d.get("median_elev_m") is not None
            and dk_k.get("median_elev_m") is not None
        ):
            p90_cmp = ""
            if dk_d.get("dki_pergub90_pct") is not None and dk_k.get("dki_pergub90_pct") is not None:
                p90_cmp = (
                    f" and overlap Pergub 90 more ({_round_half_up(dk_d['dki_pergub90_pct'], 1)}% "
                    f"vs. {_round_half_up(dk_k['dki_pergub90_pct'], 1)}%)"
                )
            dki_drop_detail = (
                f" Dropped DKI tiles sit lower ({_round_half_up(dk_d['median_elev_m'], 1)} "
                f"vs. {_round_half_up(dk_k['median_elev_m'], 1)} m){p90_cmp}"
            )
        rows.append(
            {
                "Anomaly Type": "Cloud-gap / missing thermal data (dropped)",
                "Scope / Count": f"{att['dropped_in_area_cells']:,} in-area tiles ({att['dropped_missing_lst_cells']:,} missing LST)",
                "Primary Mechanism": (
                    f"Dry-season coastal cloud cover ({', '.join(x for x in [ut_txt, jb_txt] if x)}).{dki_drop_detail}"
                ),
                "Impact on Top Priorities": (
                    f"Shown as hatched gaps on maps (not safe). k=6 spatial imputation keeps rank rho={_round_half_up(ki.get('spearman_rho_on_original_7719', 1.0), 4)} "
                    f"and {ki.get('dropped_cells_entering_top10', 0)}/{att['dropped_in_area_cells']} enter top-10%"
                ),
            }
        )

    overlap_detail = f"; {both_n} meet both" if both_n > 0 else ""
    rows.extend(
        [
            {
                "Anomaly Type": "Coastal fishponds & sparse edges (retained)",
                "Scope / Count": (
                    f"{n_anom:,} tiles "
                    f"({anom['jrc_gt_070_cells']} high water; {anom['res_bldg_lt_10_cells']} <10 homes{overlap_detail})"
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
                "Impact on Top Priorities": "Motivates neighborhood-to-ward translation (Kelurahan/RW) and manual spot-checks after screening",
            },
        ]
    )
    footnote = (
        f"All {n_anom:,} internal coastal/low-building tiles are intentionally retained inside the {n_mod:,}-tile study clip "
        "and documented transparently rather than dropped post hoc (ADR 0007). "
        "Multi-decadal input layers span 2000-2025 (satellite floods 2000-2018; BPBD logs 2021-2024; daytime dry-season thermal/greenness composites exclude humid nighttime heat stress)."
        f"{nn_note}"
    )
    return _write_table_pair(
        pd.DataFrame(rows),
        csv_path=out_dir / "table7_anomaly_forensics.csv",
        tex_path=out_dir / "table7_anomaly_forensics.tex",
        caption="Summary of documented physical anomalies, coastal thermal data gaps, and satellite-sensing limitations across the strictly clipped study area.",
        label="tab:ucvi_anomaly_forensics",
        col_spec=r"p{3.0cm}p{2.7cm}p{4.4cm}p{4.2cm}",
        footnote=footnote,
    )


def build_table8_review_diagnostics(
    review: dict[str, Any],
    out_dir: Path,
) -> dict[str, str]:
    """Table 8: Compact peer-review diagnostic summary (effective weights, VIF/single-proxy, overlap matrix, local APBD)."""
    rows: list[dict[str, Any]] = []

    ew = review.get("effective_weights_and_tier_restd", {})
    for tier_lbl, src in (
        ("Effective Wt. (Pillar)", ew.get("pillar_effective_weights", {})),
        ("Effective Wt. (Hazard)", ew.get("hazard_subdomain_effective_weights", {})),
    ):
        for k, v in src.items():
            lbl = PILLAR_PLAIN_LABELS.get(k, SUBDOMAIN_PLAIN_LABELS.get(k, k))
            k_cnt = v.get("indicator_count")
            lbl_with_k = f"{lbl} (k={k_cnt})" if k_cnt is not None else lbl
            rows.append(
                {
                    "Diagnostic Block": tier_lbl,
                    "Item / Threshold / City": lbl_with_k,
                    "Metric 1": f"Nom. {_round_half_up(v['nominal_weight_pct'], 1)}%",
                    "Metric 2": f"Eff. {_round_half_up(v['effective_var_share_pct'], 1)}%",
                    "Metric 3": f"SD {_round_half_up(v['sd'], 2)}",
                }
            )

    col = review.get("collinearity_and_beyond_density", {})
    sp_base = col.get("single_proxy_baselines", {})
    for vif_row in col.get("vif_table", []):
        ind_key = vif_row["indicator"]
        sp = sp_base.get(ind_key)
        rows.append(
            {
                "Diagnostic Block": "Collinearity & VIF (All 12)",
                "Item / Threshold / City": INDICATOR_PLAIN_LABELS.get(ind_key, ind_key),
                "Metric 1": f"VIF {_round_half_up(vif_row.get('vif'), 2)}",
                "Metric 2": f"rho vs. UCVI {_round_half_up(sp['spearman_vs_ucvi'], 3)}" if sp else "Full 12x12 in JSON",
                "Metric 3": f"Top-10% J {_round_half_up(sp['top10_jaccard_vs_ucvi'], 3)}" if sp else "--",
            }
        )

    bd = col.get("beyond_density_dki_proof", {})
    if bd:
        rows.append(
            {
                "Diagnostic Block": "Beyond Density (DKI)",
                "Item / Threshold / City": "Pergub 90 inside top-10% (both 100% urban-core)",
                "Metric 1": f"Density {_round_half_up(bd['density_top10_overlap_with_pergub90_pct'], 1)}%",
                "Metric 2": f"UCVI {_round_half_up(bd['ucvi_top10_overlap_with_pergub90_pct'], 1)}%",
                "Metric 3": f"E delta {_round_half_up(bd['exposure_cliffs_delta'], 3)} vs V {_round_half_up(bd['vulnerability_cliffs_delta'], 3)}",
            }
        )

    sem = review.get("spatial_equity_and_urban_matching", {})
    for blk_lbl, blk_key in (
        ("Overlap Matrix (DKI P90)", "dki_pergub90_threshold_matrix"),
        ("Overlap Matrix (Karawang)", "karawang_kotaku_threshold_matrix"),
    ):
        for r in sem.get(blk_key, {}).get("threshold_matrix", []):
            if r.get("underpowered"):
                rows.append(
                    {
                        "Diagnostic Block": blk_lbl,
                        "Item / Threshold / City": f"{r['threshold_label']} (n={r['n_inside']}/{r['n_outside']})",
                        "Metric 1": "Underpowered",
                        "Metric 2": "n < 3",
                        "Metric 3": r.get("note", "Underpowered"),
                    }
                )
                continue
            extra = (
                f"BPBD chr RR {_round_half_up(r['bpbd_chronic_rr'], 2)}x"
                if r.get("bpbd_chronic_rr") is not None
                else f"Top-10% {_round_half_up(r['top10_conc_ratio'], 2)}x"
            )
            rows.append(
                {
                    "Diagnostic Block": blk_lbl,
                    "Item / Threshold / City": f"{r['threshold_label']} (n={r['n_inside']}/{r['n_outside']})",
                    "Metric 1": f"delta {_fmt(r['cliffs_delta_ucvi'], 3, signed=True)}",
                    "Metric 2": f"p_eff {_fmt_p(r['eff_p'])}",
                    "Metric 3": extra,
                }
            )

    sc = review.get("industrial_roof_spotcheck_30tiles", {})
    if sc.get("n_audited", 0) > 0:
        rows.append(
            {
                "Diagnostic Block": "Industrial Roof Spot-Check",
                "Item / Threshold / City": f"Top {sc['n_audited']} Bekasi/Tangerang/Karawang tiles",
                "Metric 1": f"Flagged: {sc['flagged_suspected_industrial']}/{sc['n_audited']}",
                "Metric 2": f"Share: {_round_half_up(sc['flagged_share_pct'], 1)}%",
                "Metric 3": "Audit CSV archived",
            }
        )

    for r in review.get("local_apbd_and_qa_hygiene", {}).get("local_apbd_tiers", []):
        mk = r["municipality_group"]
        rows.append(
            {
                "Diagnostic Block": "Local APBD Priorities",
                "Item / Threshold / City": f"{MUNI_LABELS.get(mk, mk)} (n={r['cells']:,})",
                "Metric 1": f"Reg. 37/37: {r['regional_always_top10']}",
                "Metric 2": f"Local 37/37: {r['local_always_top10_37']}",
                "Metric 3": f"Local Top-10%: {r['local_baseline_top10']}",
            }
        )

    pca_er = col.get("pca_effective_rank")
    pc1 = (col.get("pca_explained_variance_ratio") or [None])[0]
    act = review.get("local_apbd_and_qa_hygiene", {}).get("priority_sensitive_activating_corner", {})
    footnote = (
        f"Compact diagnostic appendix resolving peer-review robustness checks. "
        f"Effective variance weights use the covariance matrix of standardized components. "
        f"PCA across all 12 indicators yields effective rank = {pca_er} (PC1 explains {_round_half_up(100.0 * pc1, 1) if pc1 else '--'}% of variance). "
        f"Activating 80%-weight corner among regional priority-sensitive tiles (n={sum(act.values())}): "
        f"V-heavy={act.get('vulnerability_heavy', 0)}, H-heavy={act.get('hazard_heavy', 0)}, "
        f"E-heavy={act.get('exposure_heavy', 0)}, mixed={act.get('balanced_mixed', 0)}."
    )
    return _write_table_pair(
        pd.DataFrame(rows),
        csv_path=out_dir / "table8_review_diagnostics.csv",
        tex_path=out_dir / "table8_review_diagnostics.tex",
        caption="Summary of peer-review diagnostics: effective variance weights, collinearity and single-proxy baselines, overlap-threshold equity stability, and local municipal priorities.",
        label="tab:ucvi_review_diagnostics",
        col_spec="llccc",
        footnote=footnote,
    )


def generate_all_ucvi_tables(
    *,
    sensitivity_json: str | Path = "reports/ucvi_sensitivity.json",
    justice_json: str | Path = "reports/ucvi_justice_audit.json",
    validation_json: str | Path = "reports/ucvi_flood_validation.json",
    diagnostics_json: str | Path = "reports/ucvi_diagnostics.json",
    diagnostics_parquet: str | Path | None = "data/processed/ucvi_diagnostics_h3_res8.parquet",
    review_json: str | Path | None = "reports/ucvi_review_fixes.json",
    output_dir: str | Path = "reports/tables",
) -> dict[str, dict[str, str]]:
    """Generates Tables 2-7 (plus Table 8 when `review_json` exists) from frozen outputs."""
    sens = json.loads(Path(sensitivity_json).read_text(encoding="utf-8"))
    justice = json.loads(Path(justice_json).read_text(encoding="utf-8"))
    val = json.loads(Path(validation_json).read_text(encoding="utf-8"))
    diag = json.loads(Path(diagnostics_json).read_text(encoding="utf-8"))
    df_diag = (
        pd.read_parquet(diagnostics_parquet)
        if diagnostics_parquet and Path(diagnostics_parquet).exists()
        else None
    )
    review = (
        json.loads(Path(review_json).read_text(encoding="utf-8"))
        if review_json and Path(review_json).exists()
        else None
    )

    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    manifest = {
        "table2": build_table2_municipality_gradient(diag, justice, sens, out_dir, review=review),
        "table3": build_table3_sensitivity_loo_simplex(diag, sens, out_dir, review=review),
        "table4": build_table4_hotspot_typologies(diag, df_diag, out_dir),
        "table5": build_table5_flood_validation(val, out_dir),
        "table6": build_table6_environmental_justice(justice, diag, val, out_dir, review=review),
        "table7": build_table7_anomaly_forensics(diag, val, out_dir, review=review),
    }
    if review is not None:
        manifest["table8"] = build_table8_review_diagnostics(review, out_dir)
    logger.info("Generated %d UCVI table pairs under %s", len(manifest), out_dir)
    return manifest


def run_tables_cli(argv: Sequence[str] | None = None) -> dict[str, dict[str, str]]:
    parser = argparse.ArgumentParser(description="Generate UCVI Phase 1 CSV & LaTeX tables (Tables 2-8)")
    parser.add_argument("--sensitivity-json", default="reports/ucvi_sensitivity.json")
    parser.add_argument("--justice-json", default="reports/ucvi_justice_audit.json")
    parser.add_argument("--validation-json", default="reports/ucvi_flood_validation.json")
    parser.add_argument("--diagnostics-json", default="reports/ucvi_diagnostics.json")
    parser.add_argument("--diagnostics-parquet", default="data/processed/ucvi_diagnostics_h3_res8.parquet")
    parser.add_argument("--review-json", default="reports/ucvi_review_fixes.json")
    parser.add_argument("--output-dir", default="reports/tables")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    return generate_all_ucvi_tables(
        sensitivity_json=args.sensitivity_json,
        justice_json=args.justice_json,
        validation_json=args.validation_json,
        diagnostics_json=args.diagnostics_json,
        diagnostics_parquet=args.diagnostics_parquet,
        review_json=args.review_json,
        output_dir=args.output_dir,
    )


if __name__ == "__main__":
    run_tables_cli()
