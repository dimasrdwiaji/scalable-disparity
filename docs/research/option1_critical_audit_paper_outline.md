# Option 1 Paper Reframing Outline: Critical Open-EO Audit & GeoAI Complexity Benchmark

**Working Title:** *What Open Earth Observation Can—and Cannot—Measure in Intra-Urban Deprivation: Systematic Proxy Vetting, Morphological Confounders, and Deep vs. Classical Boundary Benchmarks in Indonesia*

**Target Venues (Q1 / Top Q2):** *Computers, Environment and Urban Systems (CEUS)*, *Habitat International*, *Applied Geography*, *ISPRS International Journal of Geo-Information*.

**Core Positioning Shift:**
- **Old framing (vulnerable to rejection):** *"We created a novel 4-indicator Physical Living Standard Index and applied a SOTA Spatial GAT-AE to map living-condition disparity."*
- **Reframed Option 1 thesis (defensible & high-value):** *"Open global Earth Observation (EO) is widely stacked into black-box GeoAI deprivation models without construct vetting. Testing 19 candidate proxies across 9,252 urban H3 hexagons (8.7M building footprints) in Greater Jakarta, Karawang, and an external Indonesian hold-out city, we show that 15 popular indicators fail through five repeatable mechanisms—leaving a minimal 4-channel physical core bounded by both modern compact formal housing (*perumahan*) and statutory EO-observability ceilings (~31–36%). Furthermore, under spatially blocked cross-validation, a deep Spatial GAT-AE offers minimal gain over classical `LISA` and pairwise Euclidean contrast because graph attention collapses toward hexagon degree (`1 - 1/(d+1)`)."*

---

## Reframed Research Questions

- **RQ1 (Proxy Failure Taxonomy):** Which widely used open EO and crowdsourced urban indicators survive empirical vetting for spatial resolution, population-grid circularity, gross density confounding, cross-region sign stability, and construct validity—and through what repeatable mechanisms do the rest fail?
- **RQ2 (Minimal Physical Core, Aggregation & Ceiling Effects):** How well does the surviving minimal physical core (`D = 4`: small roofs, building spacing, canopy greenness, local-ring excess heat) discriminate official multi-grade slum inventories (*DKI Pergub 90/2018*, *Karawang KOTAKU*), does non-compensatory Mazziotta–Pareto aggregation (`MPI_i^+`) empirically outperform simple domain averaging (`M_i`), and what ceilings arise from compact formal *perumahan* and EO-invisible statutory criteria?
- **RQ3 (GeoAI Complexity Audit & Cross-City Transfer):** Does an unsupervised Spatial Graph Attention Autoencoder (`GAT-AE`) detect formal–informal boundaries more accurately than classical spatial statistics (`Local Moran's I` and pairwise Euclidean neighbor differences) under spatially blocked cross-validation, and how consistently do both minimal composites and boundary detectors transfer across regimes and an external Indonesian city?

---

## Proposed Manuscript Structure

### Abstract (200–250 words)
- Problem: Global South urban disparity models routinely combine unvetted open EO datasets and complex GeoAI architectures without testing proxy validity or simpler baselines.
- Method: Systematic multi-gate screening of 19 physical/environmental/VGI candidates across Jabodetabek + Karawang (`9,252` modelled H3 Res-8 cells, `8.7M` building footprints) + external Indonesian hold-out city; head-to-head test of `M_i` vs. `MPI_i^+`; spatially blocked CV benchmark of `GAT-AE` vs. `LISA` and Euclidean contrast.
- Headline Findings: 15 of 19 indicator families fail via 5 documented failure modes; the locked `D = 4` core achieves strong severe-slum separation (`0.7935` CV AUC on DKI *Berat/Sedang*) while hitting structural ceilings from compact townhouses and ~31–36% EO observability in statutory rubrics; raw GAT-AE edge attention tracks hexagon degree rather than feature jumps, demonstrating when classical baselines suffice.

### 1. Introduction (Reuse & Tighten [`01_introduction.tex`](file:///C:/Users/Dimas%20RD/Documents/projects/phys_living_index/latex/sections/01_introduction.tex))
- **1.1 The Open-Data Promise—and Unchecked Proxy Stacking:** Why Global South planners rely on open EO ([Kuffer et al., 2016](#ref-kuffer2016); [Thomson et al., 2020](#ref-thomson2020)), and why adding unvetted layers + deep models creates fragile indices.
- **1.2 Scope & Core Contributions:** Explicitly position the study as a **critical methodological audit and honest benchmark** rather than a total living-standard index:
  1. Empirical 5-mode failure taxonomy across 15 rejected open-EO/VGI indicator families.
  2. Transparent `D = 4` universal frozen-bound physical baseline testing `M_i` vs. `MPI_i^+` without population-grid circularity.
  3. Identification of the modern compact *perumahan* confuser and statutory EO-observability ceiling (`KOTAKU` / `Pergub 90`).
  4. Candid spatially blocked benchmark of `GAT-AE` against `LISA` and Euclidean baselines.
- **1.3 Research Questions (RQ1–RQ3).**

### 2. Literature Review: Theoretical & Empirical Vetting Criteria (Reuse [`02_literature_review.tex`](file:///C:/Users/Dimas%20RD/Documents/projects/phys_living_index/latex/sections/02_literature_review.tex))
- **2.1 Area-Level Physical Form vs. Multidimensional Poverty:** IDEAMAPS / Domains of Deprivation ([Abascal et al., 2022a](#ref-abascal2022a)), gradual *kampung* consolidation ([Dovey et al., 2020](#ref-dovey2020)), and statutory EO observability of Indonesian slum frameworks (`Permen PUPR 14/2018` = `31.25%` EO-observable; `DKI Pergub 90/2018` = `36%`).
- **2.2 Five Structural Pitfalls of Open Geospatial Proxies:**
  - Resolution & sensor limits (`10 m` Sentinel-2 vs. VHR GLCM, `1 km` MODIS, `2.2–7 m` height error).
  - Dasymetric circularity (`GHS-BUILT-V / GHS-POP`; [Schiavina et al., 2023](#ref-schiavina2023)).
  - Macro-density confounding (`VIIRS`, raw `BCR`, `NDBI`, orientation alignment).
  - Cross-regime sign flips & VGI bias (`15-min` walkability in central *kampungs*, OSM completeness bias; [Herfort et al., 2023](#ref-herfort2023); `10 m` imperviousness products).
  - Hazard vs. housing construct drift (slope, flooding).
- **2.3 Non-Compensatory Compositing & Unsupervised Boundary Detection:** Arithmetic mean vs. Mazziotta–Pareto ([Mazziotta & Pareto, 2016](#ref-mazziotta2016); [OECD, 2008](#ref-oecd2008)), equal-area hexagonal inequality ([Mahajan, 2024](#ref-mahajan2024); [Rey & Smith, 2013](#ref-rey2013)), and `GAT-AE` ([Veličković et al., 2018](#ref-velickovic2018); [Salehi & Davulcu, 2020](#ref-salehi2020); [Ding et al., 2019](#ref-ding2019)) vs. `LISA` ([Anselin, 1995](#ref-anselin1995)).

### 3. Study Areas, Open Data & Screening Protocol (Reuse [`03_data_and_feature_engineering.tex`](file:///C:/Users/Dimas%20RD/Documents/projects/phys_living_index/latex/sections/03_data_and_feature_engineering.tex))
- **3.1 Multi-Regime Indonesian Study Design:** Mainland DKI Jakarta (megacity core, 4-tier *Pergub 90*), Bodetabek fringe (compact *perumahan* confuser zone), Karawang Regency (industrial–agrarian corridor, RT-scale *KOTAKU*), plus external hold-out city (Bandung or Surabaya). Note Depok whole-*kelurahan* polygon exclusion as a data-hygiene lesson.
- **3.2 Pure Physical Urban Mask & Local `k = 5` Thermal Reference:** `GHS-SMOD` $\in \{21, 22, 23, 30\}$ + OSM-masked residential footprints (zero population cutoff); multi-year `100 m` Landsat 8/9 Tier-1 `dlst_local_ring_k5` vs. `dlst_city_median`.
- **3.3 Three-Gate Candidate Screening & Universal Frozen Bounds (`benchmarks_v2.yaml`):** Gate 1 separation ($p < 0.01$), Gate 2 density independence ($|\rho| < 0.35$), Gate 3 cross-fold/cross-region sign consistency.

### 4. Analytical & Benchmarking Methodology (Tighten [`04_methodology.tex`](file:///C:/Users/Dimas%20RD/Documents/projects/phys_living_index/latex/sections/04_methodology.tex))
- **4.1 Standalone Indicator Evaluation & Construct Diagnostics:** Binary ROC-AUC / PR-AUC, 4-tier *Pergub 90* severity concordance, `overlap_pct` purity sensitivity, Karawang sub-criteria (`k1_a_p`, `k2_b_p`, `k3_p`, `k4_p`), and hard-negative compact *perumahan* audit.
- **4.2 Empirical Composite & Equal-Area Inequality Test:** `M_i` vs. positive-offset `MPI_i^+` (`offset = 1.0`), unweighted H3 `Gini`, `Lorenz`, and `Spatial Palma Ratio` + `residential_building_count` sensitivity.
- **4.3 Spatially Blocked Boundary Benchmark (`GAT-AE` vs. `LISA` vs. `Euclidean`):** Strict `d = 2` bottleneck on identical `is_modelled` `k = 1` subgraph, post-hoc Built-Form vs. Micro-Environment friction decomposition, edge attention (`1 - α_ij`), HDBSCAN typologies, and spatially blocked CV ([Roberts et al., 2017](#ref-roberts2017)) along verified formal–informal borders.

### 5. Results (Populate from Stage 3 Audit + Stage 4 Outputs + Tickets 08–09)
- **5.1 Outcome of 19-Indicator Screening (RQ1):** Summary table of the 15 rejected indicator families across the 5 failure modes (`Table 1` derived from [`rejected_indicators_discussion_summary.md`](file:///C:/Users/Dimas%20RD/Documents/projects/phys_living_index/docs/research/rejected_indicators_discussion_summary.md)) + proof of why `D = 4` survives.
- **5.2 Single-Indicator Performance, `M_i` vs. `MPI_i^+`, and Hexagonal Inequality (RQ2):**
  - Per-indicator & composite DKI *Pergub 90* discrimination + 4-tier severity ladder (`Ticket 08`).
  - Unweighted vs. building-weighted Gini/Palma (`vegetation_ndvi 0.219`, `dlst 0.215`, `res_share_lt50 0.190`, `res_nn_p25 0.055`, `M_i 0.095`, `MPI_i^+ 0.091` — already verified in Stage 4).
  - Compact *perumahan* false-positive audit (quantifying suburban compact aligned cells `< 2.5°` vs. dense *kampungs*).
- **5.3 Boundary Benchmark (`GAT-AE` vs. `LISA` vs. `Euclidean`) & Cross-City Transfer (RQ3):**
  - Spatially blocked CV border-edge ROC-AUC / PR-AUC / F1 (`Ticket 09`).
  - Post-hoc friction split (`55.95%` Built Form vs. `44.05%` Micro-Environment) and **explicit diagnosis of raw edge attention degree confounding** (`median 1 - α_ij = 0.8571 ≈ 1 - 1/7`, `ρ = -0.0291` vs. Euclidean diff) + HDBSCAN manifold continuity (`69.7%` core, `27.6%` high-friction border noise).
  - Karawang `T1–T3` & external hold-out city transfer results (`Ticket 09`).

### 6. Discussion (Direct Integration of [`rejected_indicators_discussion_summary.md`](file:///C:/Users/Dimas%20RD/Documents/projects/phys_living_index/docs/research/rejected_indicators_discussion_summary.md))
- **6.1 Why Less Is More in Open-EO Deprivation Indices:** Practical screening checklist for Global South GeoAI researchers.
- **6.2 The Morphological Ceiling of Compact Formal Housing (*Perumahan*):** Why satellite footprints alone can no longer separate low-income *kampungs* from starter formal townhouses without streetscape or socioeconomic fusion.
- **6.3 When Deep Graph Learning Is Unnecessary:** Honest reflection on `GAT-AE` vs. `LISA`/Euclidean on low-dimensional vetted tabular grids—and what data modalities (high-D foundation embeddings, micro-scale building graphs, or sparse street-view propagation) actually warrant GNNs.
- **6.4 Policy & Validation Implications:** Interpreting KOTAKU/Pergub 90 validation given 31–36% EO observability and RT-vs-H3 scale mismatch.

### 7. Conclusion
- Concise synthesis of the 4 vetted dimensions, the 5 proxy failure modes, the honest boundary benchmark, and concrete guidance for scalable Global South monitoring.

---

## Minimal Remaining Engineering Work to Complete Option 1
1. Commit Stage 4 (`Tickets 06–07`) code & tests.
2. Execute **Ticket 08** (`run_stage5` standalone indicators + `M_i` vs. `MPI_i^+` on Mainland DKI & Karawang + LaTeX tables).
3. Source 1 external city slum polygon dataset (**Bandung** or **Surabaya**) and execute **Ticket 09** (spatially blocked CV benchmarking `GAT-AE` node/edge scores vs. `LISA` & `Euclidean` + external transfer).
4. Surgically align [`01_introduction.tex`](file:///C:/Users/Dimas%20RD/Documents/projects/phys_living_index/latex/sections/01_introduction.tex) and [`04_methodology.tex`](file:///C:/Users/Dimas%20RD/Documents/projects/phys_living_index/latex/sections/04_methodology.tex) to the critical-audit framing, then draft Sections 5–7 & Abstract strictly from verified outputs.

---

## References

- <a id="ref-abascal2022a"></a>Abascal, Á., Rothwell, N., Shonowo, A., Thomson, D. R., Elias, P., Elsey, H., Yeboah, G., & Kuffer, M. (2022). "Domains of deprivation framework" for mapping slums, informal settlements, and other deprived areas in LMICs to improve urban planning and policy. *Computers, Environment and Urban Systems*, 93, 101770. [https://doi.org/10.1016/j.compenvurbsys.2022.101770](https://doi.org/10.1016/j.compenvurbsys.2022.101770)
- <a id="ref-anselin1995"></a>Anselin, L. (1995). Local indicators of spatial association—LISA. *Geographical Analysis*, 27(2), 93–115. [https://doi.org/10.1111/j.1538-4632.1995.tb00338.x](https://doi.org/10.1111/j.1538-4632.1995.tb00338.x)
- <a id="ref-ding2019"></a>Ding, K., Li, J., Bhanushali, R., & Liu, H. (2019). Deep anomaly detection on attributed networks. *Proceedings of SIAM SDM 2019*, 594–602. [https://doi.org/10.1137/1.9781611975673.67](https://doi.org/10.1137/1.9781611975673.67)
- <a id="ref-dovey2020"></a>Dovey, K., van Oostrum, M., Chatterjee, I., & Titus, T. (2020). Towards a morphogenesis of informal settlements. *Habitat International*, 108, 102324. [https://doi.org/10.1016/j.habitatint.2020.102324](https://doi.org/10.1016/j.habitatint.2020.102324)
- <a id="ref-herfort2023"></a>Herfort, B., Lautenbach, S., Porto de Albuquerque, J., Anderson, J., & Zipf, A. (2023). A spatio-temporal analysis investigating completeness and inequalities of global urban building data in OpenStreetMap. *Nature Communications*, 14, 3985. [https://doi.org/10.1038/s41467-023-39698-6](https://doi.org/10.1038/s41467-023-39698-6)
- <a id="ref-kuffer2016"></a>Kuffer, M., Pfeffer, K., & Sliuzas, R. (2016). Slums from space—15 years of slum mapping using remote sensing. *Remote Sensing*, 8(6), 455. [https://doi.org/10.3390/rs8060455](https://doi.org/10.3390/rs8060455)
- <a id="ref-mahajan2024"></a>Mahajan, S. (2024). greenR: An open-source framework for quantifying urban greenness. *Ecological Indicators*, 163, 112108. [https://doi.org/10.1016/j.ecolind.2024.112108](https://doi.org/10.1016/j.ecolind.2024.112108)
- <a id="ref-mazziotta2016"></a>Mazziotta, M., & Pareto, A. (2016). On a generalized non-compensatory composite index for measuring socio-economic phenomena. *Social Indicators Research*, 127(3), 983–1003. [https://doi.org/10.1007/s11205-015-0998-2](https://doi.org/10.1007/s11205-015-0998-2)
- <a id="ref-oecd2008"></a>OECD, European Union, & EC-JRC. (2008). *Handbook on Constructing Composite Indicators*. OECD Publishing. [https://doi.org/10.1787/9789264043466-en](https://doi.org/10.1787/9789264043466-en)
- <a id="ref-rey2013"></a>Rey, S. J., & Smith, R. J. (2013). A spatial decomposition of the Gini coefficient. *Letters in Spatial and Resource Sciences*, 6(2), 55–82. [https://doi.org/10.1007/s12076-012-0086-z](https://doi.org/10.1007/s12076-012-0086-z)
- <a id="ref-roberts2017"></a>Roberts, D. R., Bahn, V., Ciuti, S., et al. (2017). Cross-validation strategies for data with temporal, spatial, hierarchical, or phylogenetic structure. *Ecography*, 40(8), 913–929. [https://doi.org/10.1111/ecog.02881](https://doi.org/10.1111/ecog.02881)
- <a id="ref-salehi2020"></a>Salehi, A., & Davulcu, H. (2020). Graph Attention Auto-Encoders (GATE). *IEEE ICTAI 2020*. [https://doi.org/10.1109/ICTAI50040.2020.00154](https://doi.org/10.1109/ICTAI50040.2020.00154)
- <a id="ref-schiavina2023"></a>Schiavina, M., Freire, S., Carioli, A., & MacManus, K. (2023). *GHS-POP R2023A*. European Commission, JRC. [https://doi.org/10.2905/2FF68A52-5B5B-4A22-8F40-C41DA8332CFE](https://doi.org/10.2905/2FF68A52-5B5B-4A22-8F40-C41DA8332CFE)
- <a id="ref-thomson2020"></a>Thomson, D. R., Kuffer, M., Boo, G., et al. (2020). Need for an Integrated Deprived Area "Slum" Mapping System (IDEAMAPS) in low- and middle-income countries. *Social Sciences*, 9(5), 80. [https://doi.org/10.3390/socsci9050080](https://doi.org/10.3390/socsci9050080)
- <a id="ref-velickovic2018"></a>Veličković, P., Cucurull, G., Casanova, A., Romero, A., Liò, P., & Bengio, Y. (2018). Graph attention networks. *ICLR 2018*. [https://arxiv.org/abs/1710.10903](https://arxiv.org/abs/1710.10903)
