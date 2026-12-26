# Author Writing Style Guide (Dimas Rizqi Dwiaji)

> **Source Calibration:** Distilled from *Job Accessibility in Greater Jakarta Multimodal Public Transport Network* (MSc Thesis, ITC University of Twente, 2026) and *Modelling Parking Pressure across the Netherlands* (Internship Paper Draft, Amsterdam UMC), refined for interdisciplinary readability outside GIS and urban analytics.
> **Purpose:** Keep all reports, technical notes, and manuscript drafts in the author's grounded academic voice—clear to non-specialists, free of wordiness (*berbelit-belit*), and consistent with [ADR 0007](adr/0007-lean-transparent-ucvi-and-phase2-geoai-deferral.md).

---

## 1. Core Voice & Strengths to Preserve

1. **Problem-First, Policy-Oriented Framing:**
   - Lead with the real urban or societal problem, not the method. Frame technical metrics as transparent spatial screening indicators for decision-makers.
   - Keep tone sober, analytical, and free of hype or buzzwords.
2. **Interdisciplinary Accessibility (Readable Outside GIS/ML):**
   - **Intuition before jargon:** State the everyday physical or human idea first, then put the technical term in parentheses if needed (e.g., *"height above the nearest river channel"*, *"testing every valid combination of pillar weights from 10% to 80% (the 37-point interior weight grid)"*).
   - **Acronym diet:** Keep strictly to the small core set of recurring acronyms: **`UCVI`**, **`PM2.5`**, **`MPI+`**, **`DKI Jakarta`**, **`Pergub 90`**, and **`KOTAKU`**. Spell out one-off or technical terms (`HAND`, `LECZ`, `NDVI`, `LST`, `LISA`, `OWA`, `DGGS`, `MAUP`, `SDSS`, `Geo-AI`) in plain English in prose.
   - **Clear narrative bridges:** Open major sections with one crisp sentence linking the section back to the paper's four-step flow (*problem -> measurement -> ground-truth findings -> planning action*).
3. **Locked Umbrella Terminology (Zero Synonym Cycling):**
   - Use **Urban Climate Vulnerability** as the single overarching concept and **UCVI** (*Urban Climate Vulnerability Index*) as its composite score, defined once in Section 1 and kept unchanged throughout.
   - Name the three pillars distinctly so the *part* is never confused with the *whole*:
     - **Environmental Hazard ($H$)**
     - **Residential Exposure ($E$)**
     - **Neighborhood Morphology and Green Buffering ($V$)** *(define full name once in Section 1 and Table 1; compact form "Morphology & Green Buffering" is allowed inside tight table headers and Figure 1 boxes only)*.
   - Do **not** cycle through retired or near-synonymous terms (*Built Sensitivity, Physical Vulnerability, living vulnerability, urban living vulnerability, compound living vulnerability, structural vulnerability, rural vulnerability*).
4. **Transparent Trade-Off & Non-Causal Reasoning:**
   - Explicitly explain *why* each data, scale, or scoring choice was made, what the alternative was, and what limitation remains.
   - Treat equal weights honestly as a **transparent starting baseline, not an objective truth**, backed by the 37-point interior weight grid (`10–80%`, step `10%`, no zeros, plus exact `1/3–1/3–1/3`) and leave-one-out checks.
   - Explicitly label leave-one-out checks as **index sensitivity, not physical causation**, and treat open-data indicators as *relative spatial screening indicators*, never direct household measurements.
   - Keep **Geo-AI, predictive spillover modeling (`LightGBM`/`XGBoost`), `TreeSHAP`, unsupervised clustering, coupled adaptation scenarios (`S1–S4`), and interactive SDSS** strictly marked as **deferred Phase 2 future work**—never claim them as Phase 1 results.
5. **Plain, Concrete Academic English:**
   - Prefer direct verbs and plain nouns over bloated jargon (avoid *utilize, elucidate, plethora, multifaceted, paradigm, leverage, delve, showcase, underscore*).
   - Never put raw code variable names (`hand_mean_m`, `hand_p10_m`, `res_nn_p25`, `wc_impervious_share`) or library/tool names (`h3.cell_to_parent`, `geopandas`, `sklearn`) in manuscript prose.
6. **"Pattern -> Mechanism -> Implication" Results Flow:**
   - Tell a flowing geographic story rather than bombarding prose with numbers: state the headline spatial pattern, explain the physical or spatial mechanism behind it (including anomalies such as the 102 coastal/low-building tiles, *Karangligar*, and *Muara Gembong*), and close with the planning takeaway. Offload dense numbers to compact tables and maps.
7. **Visual Style Standard:**
   - **Conceptual workflow diagram (Figure 1 in Section 2.5 only):** Draw directly in **inline LaTeX TikZ** (matching body serif typography) using minimal black-and-white shapes, short 2–3 word labels, and thin arrows—no internal banner titles, no prose callout boxes, and no heavy raster cartoons. Put all explanation in the figure caption.
   - **Section 3 (Materials and Methodology):** **Zero** conceptual figures or raster cartoons; include only the real study-area map (`study_area_map.png`).
   - **Real spatial data maps & simplex plots (Figures 2–6):** Use clean colorblind-safe **color** palettes (not grayscale) at compact file size (~150 DPI), with legible legends and crisp administrative boundaries.
8. **Third-Person, Study-Anchored Perspective:**
   - Use *"This study..."*, *"The results show..."*, and *"Figure X indicates..."* in formal manuscripts; use active voice for findings and concise passive voice where natural in methods.

---

## 2. Anti-*Berbelit-Belit* Guardrails (What to Cut)

1. **One Claim, One Sentence — No Echo Restatements:**
   - Never restate the same conclusion twice in slightly different words within the same paragraph. State the point once with its evidence, then move forward.
2. **Define Once, Reference Briefly:**
   - Introduce the study area context (Jabodetabek + Karawang) cleanly once, then refer back in half a clause.
3. **Cut Throat-Clearing & Filler Signposts:**
   - Trim phrases like *"The following subsection deals with..."*, *"It should be noted that..."*, *"This is due to the fact that..."*, *"As mentioned previously..."*, *"In order to..."*. Start directly with the substantive claim.
4. **Tighten Long Sentences & Fix Comma Splices:**
   - Split 35+ word sentences chaining multiple *"which"*, *"where"*, and *"therefore"* clauses into two crisp sentences.
5. **Paragraph Discipline:**
   - Target 3–5 focused sentences per paragraph, each owning one distinct idea.
