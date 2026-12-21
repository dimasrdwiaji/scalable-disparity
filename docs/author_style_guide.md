# Author Writing Style Guide (Dimas Rizqi Dwiaji)

> **Source Calibration:** Distilled from *Job Accessibility in Greater Jakarta Multimodal Public Transport Network* (MSc Thesis, ITC University of Twente, 2026) and *Modelling Parking Pressure across the Netherlands* (Internship Paper Draft, Amsterdam UMC), refined for interdisciplinary readability outside GIS and machine learning.
> **Purpose:** Keep all reports, technical notes, and manuscript drafts in the author's grounded academic voice—clear to non-specialists, free of wordiness (*berbelit-belit*), and consistent in terminology.

---

## 1. Core Voice & Strengths to Preserve

1. **Problem-First, Policy-Oriented Framing:**
   - Lead with the real urban or societal problem, not the algorithm. Frame technical metrics as spatial indicators for decision-makers.
   - Keep tone sober, analytical, and free of hype or buzzwords.
2. **Interdisciplinary Accessibility (Readable Outside GIS/ML):**
   - **Intuition before jargon:** State the everyday physical or human idea first, then put the technical term in parentheses (e.g., *"height above the nearest river channel (HAND)"*, *"training on five municipalities and testing on the sixth held-out city (municipality-grouped spatial block cross-validation)"*).
   - **Acronym diet:** Keep only the small core set of recurring acronyms (`UCVI`, `PM2.5`, `MPI+`, `DKI Jakarta`, `Pergub 90`, `KOTAKU`). Write one-off or technical terms in plain English rather than stacking 20+ GIS/ML acronyms (`DGGS`, `MAUP`, `VIIRS`, `GHS-SMOD`, `2SFCA`, `LISA`, `OWA`, etc.) in prose.
   - **Clear narrative bridges:** Open major sections with one crisp sentence linking the section back to the paper's four-step flow (*problem → measurement → ground-truth findings → planning action*).
3. **Locked Umbrella Terminology (Zero Synonym Cycling):**
   - Use **Urban Climate Vulnerability** as the single overarching concept and **UCVI** (*Urban Climate Vulnerability Index*) as its composite score, defined once in Section 1 and kept unchanged throughout.
   - Name the three pillars distinctly so the *part* is never confused with the *whole*: **Environmental Hazard ($H$)**, **Residential Exposure ($E$)**, and **Built Sensitivity ($V$, operationalizing IPCC AR6 Vulnerability)**.
   - Do **not** cycle through near-synonyms (*living vulnerability, urban living vulnerability, compound living vulnerability, structural vulnerability, physical vulnerability, rural vulnerability*).
4. **Transparent Trade-Off Reasoning:**
   - Explicitly explain *why* each data, scale, or modeling choice was made, what the alternative was, and what limitation remains.
   - Treat open-data proxies honestly as *relative spatial indicators*, never overclaiming direct household measurement.
5. **Plain, Concrete Academic English:**
   - Prefer direct verbs and plain nouns over bloated jargon (avoid *utilize, elucidate, plethora, multifaceted, paradigm, leverage, delve, showcase, underscore*).
   - Avoid raw code variable names (`hand_mean_m`, `res_nn_p25`) and library/tool names in manuscript prose.
6. **"Pattern → Mechanism → Implication" Results Flow:**
   - Tell a flowing geographic story rather than bombarding prose with numbers: state the headline spatial pattern, explain the physical or spatial mechanism behind it (including anomalies), and close with the planning takeaway. Offload dense tables of statistics to compact tables and maps.
7. **Visual Style Standard:**
   - **Conceptual / explanatory diagrams:** Draw directly in **inline LaTeX TikZ** (matching body serif typography) using minimal black-and-white shapes, 1–2 word labels, thin arrows, and `(a)`/`(b)`/`(c)` sublabels—no internal banner titles, no prose callout boxes, and no heavy raster files. Put all explanation in the figure caption.
   - **Real spatial data maps:** Keep clean colorblind-safe color ramps (not grayscale) at compact file size (~150 DPI).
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
