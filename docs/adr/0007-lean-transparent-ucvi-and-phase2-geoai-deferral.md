# ADR 0007: Lean Transparent `UCVI` Scope, Strict Study-Area Clip, 37-Point Interior Simplex, and Phase 2 Deferral of Geo-AI / Spillover / SDSS

* **Status**: Accepted (2026-12-26)
* **Amends**: Amends [ADR 0006](0006-urban-climate-vulnerability-index-mpi-and-spillover-gbdt.md) (`feat/urban-vulnerability-pivot`). Preserves ADR 0006's 12 vetted open-EO indicators, H3 Resolution 8 grid, unified `MPI+` composite rule, held-out `Pergub 90` / `KOTAKU` climate-justice audit, and independent multi-regime observed flood check (`GFD` + `BPBD DKI`).

## Context

Completing Tickets `01–05` under ADR 0006 surfaced four scoping and methodological issues that risked diluting the core empirical paper:

1. **Two competing stories in one paper:** Mapping *where Urban Climate Vulnerability is high and which burdens drive each hotspot* is a distinct question from *whether neighboring blocks improve predictive accuracy or respond to counterfactual depaving*. Predictive gain from spatial-lag GBDT models measures **predictive information**, not physical heat or flood spillover across boundaries, and `TreeSHAP` explains the GBDT predictions rather than the `UCVI` formula itself.
2. **Equal-weight vulnerability critique:** Local `±20%` Dirichlet perturbations around `(1/3, 1/3, 1/3)` do not answer a planner's core objection: *"What right do we have to assume equal weights, and which neighborhoods remain top priorities if our agency emphasizes heat, flooding, air quality, exposure, or housing morphology?"*
3. **Outer bounding-box leakage (`1,529` non-study-area cells):** The `9,248`-cell H3 Res-8 table inherited `1,497` cells outside Jabodetabek and Karawang (Purwakarta/Subang, Cianjur, Lebak, Serang, Bandung Barat, Sukabumi) plus `32` coastal edge cells outside the municipal polygon, distorting percentile ranks and re-centering the index away from the stated study area.
4. **Terminology drift & unnecessary scale-audit bloat:** Alternating between *Built Sensitivity*, *Physical Vulnerability*, and *Neighborhood Morphology and Green Buffering* confused non-specialist readers, while the H3 Res-8 vs. Res-7 roll-up audit added length without advancing the core research questions.

## Decision

We lock five binding refinements for **Phase 1 (Core Empirical Paper)** while cleanly parking ML/Geo-AI extensions in **Phase 2 (End of Research)**:

1. **Strict Jabodetabek + Karawang Administrative Clip (`7,719` Modelled Cells):**
   * Clip `is_modelled` strictly to `municipality_group != "other"` across the six study-area groups (`dki_jakarta`, `tangerang`, `bekasi`, `depok`, `bogor`, `karawang`), using `assign_municipalities()` with the enclosed-city polygon priority fix (Kota Depok).
   * Drop all `1,529` non-study-area cells (`9,248 -> 7,719` modelled cells) and re-run Tickets `02–04` offline so percentile ranks and `UCVI` (`mean = 100.0`, `SD = 10.0`) are calibrated exclusively over Jabodetabek and Karawang.
   * **Retain transparently** the `102` coastal fishpond / low-building cells (`jrc_water_occurrence > 0.70` or `residential_building_count < 10`) that lie strictly inside Jabodetabek and Karawang, documenting them explicitly as known anomalies rather than silently dropping them.
2. **Unified Third Pillar Terminology:**
   * Standardize the umbrella construct as **Urban Climate Vulnerability** (composite score: **UCVI**) and the three IPCC AR6 pillars as:
     * **Environmental Hazard ($H$)**
     * **Residential Exposure ($E$)**
     * **Neighborhood Morphology and Green Buffering ($V$)** *(compact form: "Morphology & Green Buffering" inside tight table headers and Figure 1 only)*, retiring *Built Sensitivity* and *Physical Vulnerability*.
3. **Retire H3 Res-8 vs. Res-7 Scale-Sensitivity Audit from Active Pipeline:**
   * Remove Res-7 roll-up evaluation from the active pipeline, research questions, and robustness suite (keeping `assess_hex_resolution()` dormant rather than running it in the active CLI). Retain a single-sentence justification of H3 Res-8 (`~0.92 km` flat-to-flat diameter matching neighborhood block scale and `~1.1 km` `PM2.5`).
4. **Zero-ML Transparent Diagnostics (Replacing Spillover GBDT, `TreeSHAP`, Clustering & Dirichlet `±20%`):**
   * **Exhaustive 37-Point Interior Simplex Weight Grid:** Evaluate all `36` integer-tenth weight triples with `w >= 0.1`, step `0.1`, summing to `1.0` (no zeros; testing tilts up to `(0.8, 0.1, 0.1)`) **plus** the exact equal baseline `(1/3, 1/3, 1/3)` (`37` combinations total). Apply separately across (a) the three pillars `(H, E, V)` and (b) the three hazard sub-domains `(thermal, flood_runoff, air_quality)` while holding `H = E = V = 1/3`. Classify cells by top-decile persistence: `always_top10` (`37/37`, "no-regrets"), `mostly_top10` (`28–36/37`, `>= 75%`), `priority_sensitive` (`1–27/37`), and `never_top10` (`0/37`). Test *Pergub 90* and *KOTAKU* equity disparities across all `37` pillar weights.
   * **Leave-One-Out (LOO) Influence:** Recompute `UCVI` dropping each of the 12 indicators, 3 hazard sub-domains, and 3 pillars one at a time, reporting Spearman `ρ`, top-10% and top-20% Jaccard overlap, and median/max absolute rank shifts. Tag explicitly as `index_sensitivity_not_causation`.
   * **Deterministic Hotspot Typologies:** Assign dominant pillar, dominant hazard sub-domain, top-20% hazard overlap (`zero` / `single` / `double` / `triple_compound`), `MPI+` imbalance-spike flag, and readable typology labels directly from exact component scores (explicitly shelving unsupervised clustering).
   * **Balanced 3-RQ Structure & Independent Audits:** Keep observed flood validation (`GFD 250 m` within-municipality + `BPBD DKI 2021–2024` coastal-polder vs. inland-river and chronic `>= 5` days) as an independent empirical hazard check without skewing the RQs solely toward flooding. Maintain strict exclusions of whole-city / whole-*kelurahan* `Depok KOTAKU` and modeled `inaRISK` validation.
5. **Defer Geo-AI, Spillover Modeling, Coupled Scenarios & SDSS to Phase 2 (End of Research):**
   * Park predictive spatial-lag GBDT (`LightGBM`/`XGBoost`), `TreeSHAP` local-vs-spillover attribution, unsupervised clustering, coupled NBS adaptation scenarios (`S1–S4`), and interactive agency-facing SDSS in Phase 2.
   * **Do not delete** `src/phys_living_index/ucvi/spatial_lags.py`, its unit tests (`tests/test_ucvi_spatial_lags.py`), or any cached GEE / validation Parquet files—keep them intact and tested for Phase 2 follow-up work.

## Consequences

* **Single coherent empirical story:** Phase 1 delivers a zero-ML, fully auditable, policy-transparent screening framework answering where vulnerability compounds (RQ1), what profiles drive hotspots and which priorities stay invariant across 10–80% weights (RQ2), and whether marginalized settlements bear disproportionate modeled and observed burdens regardless of weighting (RQ3).
* **Exact geographic fidelity:** Re-centering percentile ranks strictly on the `7,719` Jabodetabek + Karawang cells removes `1,529` external buffer cells while transparently retaining and reporting the `102` internal coastal/low-building anomalies.
* **Clean Phase 2 runway:** Parking `spatial_lags.py` and Tickets `06`/`08` preserves all prior engineering investment for the follow-up Geo-AI, spillover, and SDSS track without bloating the core manuscript.
