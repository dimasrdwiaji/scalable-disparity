# Domain Glossary: Urban Climate Vulnerability Index (`UCVI`)

This glossary defines the standardized domain vocabulary for the **Urban Climate Vulnerability Index (`UCVI`)** framework established in [ADR 0006](docs/adr/0006-urban-climate-vulnerability-index-mpi-and-spillover-gbdt.md) and refined for the lean Phase 1 scope in [ADR 0007](docs/adr/0007-lean-transparent-ucvi-and-phase2-geoai-deferral.md). Deferred Phase 2 terms and retired pre-pivot terms are grouped separately at the bottom for traceability.

---

### Spatial Grid & Study-Area Boundary

* **H3 Resolution 8 (Res-8)**: Discrete Global Grid System hexagonal cell averaging $\approx 0.737\text{ km}^2$ ($\approx 0.92\text{ km}$ flat-to-flat diameter). Sole active spatial unit of analysis, chosen to match neighborhood block scale, sub-kilometer surface hazards (`10–100 m`), and `~1.1 km` `PM2.5` while preserving intra-urban equity contrasts (`Pergub 90` / `KOTAKU`).
* **Urban Built-Up Mask (Strictly Clipped)**: Purely physical urban mask combining `GHS-SMOD` urban settlement classes (`{21, 22, 23, 30}`) with $\ge 1$ residential building remaining after OpenStreetMap non-residential polygon exclusions, **strictly clipped to the administrative boundaries of Jabodetabek and Karawang** (`municipality_group != "other"` across `dki_jakarta`, `tangerang`, `bekasi`, `depok`, `bogor`, `karawang`, yielding **`7,719`** complete modelled H3 Res-8 cells; zero `GHS-POP` or `WorldPop` population gate). The `102` coastal fishpond / low-building cells lying inside Jabodetabek + Karawang are intentionally retained and documented as known anomalies rather than silently dropped.

---

### IPCC AR6 Risk Pillars (`H`, `E`, `V`)

* **Environmental Hazard ($H$)**: Physical climate and environmental stressors hitting a neighborhood, combining three equally weighted sub-domains in the baseline index:
  * **Thermal Stress**: Multi-year (2021–2025) `100 m` Landsat 8/9 Tier-1 median Land Surface Temperature (`LST`) and its local urban-ring thermal anomaly (`dlst_local_ring_k5`, cell LST minus the median LST of urban-masked peers inside a `k = 5` H3 ring $\approx 2.6\text{ km}$).
  * **Hydro-Topographic Flood & Runoff Hazard**: Multi-indicator flood susceptibility combining `30 m` JRC Global Surface Water occurrence (`jrc_water_occurrence`), `90 m` **Height Above Nearest Drainage (`HAND`)** (`hand_mean_m`, with `hand_p10_m` valley-bottom river height examined in intra-city validation), `30 m` Copernicus GLO-30 **Low-Elevation Coastal Zone (`LECZ`)** share (`< 5 m` elevation, `lecz_share_lt5m`), and **`10 m` ESA WorldCover Impervious Surface Fraction** (`wc_impervious_share`) driving pluvial runoff.
  * **Chronic Air Pollution (`PM2.5`)**: Satellite-derived surface fine particulate matter (`ACAG V6.GL.02.04`, $\approx 1.1\text{ km}$).
* **Residential Exposure ($E$)**: Residential built assets physically located inside hazard zones, measured via OSM-masked residential building count/density (`Google Open Buildings`) and urban settlement intensity (`GHS-SMOD`).
* **Neighborhood Morphology and Green Buffering ($V$, operationalizing IPCC AR6 Vulnerability)** *(compact form: "Morphology & Green Buffering" in compact table headers and Figure 1 only)*: Propensity of residential fabric to suffer harm and lack local natural protection, combining:
  * **Housing Morphology**: Small-footprint residential roof share (`res_share_lt50`, fraction of masked residential footprints $< 50\text{ m}^2$) and tight interstitial roof packing (`res_nn_p25`, inverted 25th-percentile nearest-neighbor distance among residential centroids).
  * **Green Buffering / Canopy Deficit**: Inverted `10 m` Sentinel-2 median `NDVI` (`1 - NDVI`), capturing absence of cooling tree canopy, shading, and natural stormwater infiltration.

---

### Composite Indexing, Transparent Diagnostics & Independent Audits

* **Unified `MPI+` Aggregation (Penalty-Added Mazziotta–Pareto Index)**: Single non-compensatory aggregation rule applied consistently within and across pillars: raw indicators are transformed to empirical percentile ranks (`[0, 1]`) over the `7,719` modelled cells, rescaled to the standard MPI reference scale (mean `100.0`, SD `10.0`, higher = worse risk), and combined via $\text{MPI}^+_i = M_i + S_i \cdot cv_i$ ($cv_i = S_i / M_i$) with equal normative weights as the transparent starting baseline. The $+S_i \cdot cv_i$ penalty prevents severe single-dimension risk from being masked by moderate scores elsewhere.
* **Urban Climate Vulnerability Index (`UCVI`)**: Final `MPI+` composite synthesizing **Environmental Hazard ($H$)**, **Residential Exposure ($E$)**, and **Neighborhood Morphology and Green Buffering ($V$)** across Jabodetabek and Karawang, interpreted as a **relative spatial screening indicator** accompanied by alternative-aggregation checks (winsorized min–max, Arithmetic Mean, Geometric Mean, `OWA`), leave-one-out influence, and the 37-point interior simplex weight grid.
* **37-Point Interior Simplex Weight Grid & Priority Persistence**: Exhaustive interior weight space consisting of all **36** integer-tenth weight triples with every weight $\ge 0.1$ (step `0.1`, summing to `1.0`, no zeros, testing tilts up to `(0.8, 0.1, 0.1)`) **plus** the exact equal baseline `(1/3, 1/3, 1/3)` (`37` combinations total). Applied separately across the three pillars `(H, E, V)` and across the three hazard sub-domains `(Thermal, Flood/Runoff, PM2.5)` (holding `H = E = V = 1/3`) to classify cells by top-decile (`>= 90th` percentile) priority persistence: `always_top10` (`37/37`, "no-regrets"), `mostly_top10` (`28–36/37`, $\ge 75\%$), `priority_sensitive` (`1–27/37`), and `never_top10` (`0/37`). Also used to verify that environmental-justice disparities persist across the full weight space rather than being an artifact of equal weighting.
* **Leave-One-Out (LOO) Influence (`index_sensitivity_not_causation`)**: Sensitivity diagnostic recomputing `UCVI` after omitting each of the 12 indicators, 3 hazard sub-domains, and 3 pillars one at a time, reporting Spearman $\rho$, top-10%/top-20% Jaccard overlap, and median/max absolute rank shifts. Strictly measures **sensitivity of the composite formula**, never statistical significance or physical causation.
* **Deterministic Hotspot Typology**: Zero-ML, fully transparent classification of every modelled cell directly from exact component scores—recording dominant pillar, dominant hazard sub-domain, top-20% hazard overlap (`zero` / `single` / `double` / `triple_compound`), `MPI+` imbalance-spike flag, and readable typology label—cross-tabulated externally against *Pergub 90*, *KOTAKU*, `GFD`, and `BPBD` chronic floods.
* **Urban Climate Justice Audit (Disproportionate Burden)**: External equity evaluation testing whether officially designated informal settlements (`DKI Pergub 90` RW boundaries inside DKI Jakarta and `Karawang KOTAKU` polygons inside Karawang—strictly held out from all index inputs) endure disproportionately higher `UCVI`, pillar scores, `LISA` High-High cluster overlap, and chronic observed flooding than formal residential hexagons, including stability checks across all `37` interior pillar weights.
* **Independent Multi-Regime Flood Component Check**: Empirical non-circular validation of `UCVI`'s flood susceptibility indicators against observed physical flood records—**Global Flood Database (`250 m`, 2000–2018)** both region-wide and within-municipality across Jabodetabek + Karawang, and **BPBD DKI (`Satu Data Jakarta`, 2021–2024)** across DKI Jakarta's contrasting coastal-polder and inland-river regimes (including chronic $\ge 5$-day flooding and valley-bottom `hand_p10_m`).

---

### Deferred Phase 2 Terms (End of Research — Not Active in Phase 1 Paper)

* **Geo-AI & Predictive Spillover Modeling**: Follow-up research track evaluating whether surrounding neighborhood features improve out-of-sample heat/flood prediction and simulating counterfactual interventions.
* **Municipality-Grouped Spatial Block CV (`spatial_lags.py` parked intact)**: Leave-one-municipality/cluster-out cross-validation across DKI Jakarta, Tangerang, Bekasi, Depok, Bogor, and Karawang with a 1-ring H3 border exclusion buffer. Retained and tested in code for Phase 2.
* **Standardized Per-Indicator Spatial Template**: Deferred ML workflow (`h3`, `lightgbm`/`xgboost`, `scikit-learn`, `shap`) applying shared 1-ring/2-ring neighbor lags and upstream elevation contrasts ($\Delta z_{ij} > 0$) separately to thermal and flood targets.
* **Spatially Lagged GBDT**: Deferred non-linear model comparing Local-Only GBDT against Local + Neighbor-Lag GBDT to measure predictive information from surrounding blocks.
* **`TreeSHAP` Local vs. Spillover Attribution**: Deferred Shapley decomposition of GBDT predictions into local versus neighbor-lag feature contributions (explains predictive models, not the `UCVI` formula).
* **Coupled Adaptation Scenarios (`S1–S4`)**: Deferred scenario extension simulating physically constrained urban greening (`+ΔNDVI`) and non-roof depaving (`-ΔImpervious` under land-cover mass conservation).
* **Interactive Agency-Facing SDSS**: Deferred spatial decision support system combining interactive agency weight sliders, post-index population/tenure sizing, *kelurahan*/RW translation, existing flood-defense overlays, and alley-scale feasibility filters.

---

### Deprecated / Retired Terms (Do Not Use in Active `UCVI` Pipeline)

* **Retired Third-Pillar Synonyms (`Built Sensitivity`, `Physical Vulnerability`)**: Replaced everywhere by **Neighborhood Morphology and Green Buffering ($V$)** per ADR 0007.
* **H3 Resolution 7 (Res-7) Scale-Sensitivity Audit**: Dropped from the active pipeline, RQs, and robustness tests per ADR 0007 (`assess_hex_resolution()` kept dormant).
* **Dirichlet `±20%` Weight Draws**: Superseded by the exhaustive **37-Point Interior Simplex Weight Grid** (`10–80%`, no zeros, plus exact `1/3–1/3–1/3`).
* **Unsupervised Hotspot Clustering**: Shelved because equal-weight `MPI+` and deterministic component scores already expose exact hotspot drivers and profiles without black-box cluster instability.
* **Sentinel-5P TROPOMI `NO2`**: Retired due to severe Change-of-Support mismatch on H3 Res-8 (`3.5 × 5.5 km` native pixel spans ~26 Res-8 hexagons); chronic air hazard is represented by `~1.1 km` `ACAG PM2.5`.
* **Spatial `GAT-AE` & Edge Attention Friction (`1 - alpha_ij`)**: Retired after Stage 4 empirical verification showed static attention collapse toward hexagon degree (`median = 0.8571 ≈ 1 - 1/7`, `ρ_s = -0.0291` vs. Euclidean difference).
* **Spatial Econometrics (`SLM` / `SDM`)**: Out of scope due to unrealistic linear-stationarity assumptions across a heterogeneous megacity.
* **BNPB `inaRISK` Raster Ingestion**: Out of scope as a validation download (its flood/landslide layers are modeled DEM/rainfall indices, which would cause circular model-vs-model validation); cited strictly in Discussion and Policy Relevance to highlight `UCVI`'s complementary urban heat and `PM2.5` coverage.
* **Legacy `PLSI` / Option A Retired Proxies**: `R_space` (`GHS-POP`/`WorldPop` circularity), `VIIRS` nightlights, `Overture`/`OSM` walkability & park 2SFCA, `1 km` MODIS LST fallback, `s2_res_glcm_*`, `Meta RWI`, and whole-city / whole-*kelurahan* `Depok KOTAKU`.
