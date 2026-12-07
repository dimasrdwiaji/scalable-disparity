# Domain Glossary: Urban Climate Vulnerability Index (`UCVI`)

This glossary defines the standardized domain vocabulary for the **Urban Climate Vulnerability Index (`UCVI`)** framework established in [ADR 0006](docs/adr/0006-urban-climate-vulnerability-index-mpi-and-spillover-gbdt.md). Retired terms from earlier `PLSI` / Option A (`ADR 0001–0005`) iterations are retained at the bottom for traceability when inspecting pre-pivot commits on `main`.

---

### Spatial Grid, Resolution & Validation Structure

* **H3 Resolution 8 (Res-8)**: Discrete Global Grid System hexagonal cell averaging $\approx 0.737\text{ km}^2$ ($\approx 0.92\text{ km}$ flat-to-flat diameter). Primary spatial unit of analysis, chosen to match sub-kilometer surface hazards (`10–100 m`) and `~1.1 km` `PM2.5` while preserving neighborhood-scale climate justice contrasts (`Pergub 90` / `KOTAKU`).
* **H3 Resolution 7 (Res-7) Scale-Sensitivity Check**: Parent H3 resolution ($\approx 5.16\text{ km}^2$, roughly sub-district / *kelurahan* scale; 7 Res-8 children per parent) evaluated alongside Res-8 in a data-driven hex-resolution and MAUP sensitivity audit.
* **Urban Built-Up Mask**: Purely physical urban mask combining `GHS-SMOD` urban settlement classes (`{21, 22, 23, 30}`) with $\ge 1$ residential building remaining after OpenStreetMap non-residential polygon exclusions (`9,248` complete modelled H3 Res-8 cells in Jabodetabek + Karawang; zero `GHS-POP` or `WorldPop` population gate).
* **Municipality-Grouped Spatial Block CV**: Leave-one-municipality/cluster-out cross-validation across DKI Jakarta, Tangerang, Bekasi, Depok, Bogor, and Karawang, excluding a 1-ring H3 spatial buffer along fold borders during training to prevent spatial autocorrelation leakage.

---

### IPCC AR6 Risk Pillars (`Hazard`, `Exposure`, `Vulnerability`)

* **Hazard Pillar ($H$)**: Physical climate and environmental stressors hitting a neighborhood, combining three equally weighted sub-domains:
  * **Thermal Stress**: Multi-year (2021–2025) `100 m` Landsat 8/9 Tier-1 median Land Surface Temperature (`LST`) and its local urban-ring thermal anomaly (`dlst_local_ring_k5`, cell LST minus the median LST of urban-masked peers inside a `k = 5` H3 ring $\approx 2.6\text{ km}$).
  * **Hydro-Topographic Flood & Runoff Hazard**: Multi-indicator flood susceptibility combining `30 m` JRC Global Surface Water occurrence/seasonality (`water`), `30 m` Copernicus GLO-30 terrain slope (`topographic_hazard`), **Height Above Nearest Drainage (`HAND`)** (`30–90 m` vertical height above local drainage channel), **Low-Elevation Coastal Zone (`LECZ`)** exposure (`< 5 m` elevation and coastal proximity for *rob* / tidal flooding), and **`10 m` ESA WorldCover Impervious Surface Fraction** (surface sealing driving pluvial runoff).
  * **Chronic Air Pollution (`PM2.5`)**: Satellite-derived surface fine particulate matter (`ACAG V6.GL.02.04`, $\approx 1.1\text{ km}$). Retained as a chronic regional hazard inside `UCVI` and the Climate Justice audit, and intentionally excluded from local block-level spillover regressions.
* **Exposure Pillar ($E$)**: Residential built assets physically located inside hazard zones, measured via OSM-masked residential building count/density (`Google Open Buildings`) and urban settlement intensity (`GHS-SMOD`).
* **Built Sensitivity Pillar ($V$, operationalizing IPCC AR6 Vulnerability)**: Propensity of residential fabric to suffer harm, combining:
  * **Housing Sensitivity**: Small-footprint residential roof share (`res_share_lt50`, fraction of masked residential footprints $< 50\text{ m}^2$) and tight interstitial roof packing (`res_nn_p25`, inverted 25th-percentile nearest-neighbor distance among residential centroids).
  * **Canopy Deficit**: Inverted `10 m` Sentinel-2 median `NDVI` (`1 - NDVI`), capturing absence of cooling tree canopy, shading, and natural stormwater infiltration.

---

### Composite Indexing, Climate Justice & Spillover Attribution

* **Unified `MPI+` Aggregation (Penalty-Added Mazziotta–Pareto Index)**: Single non-compensatory aggregation rule applied consistently within and across IPCC pillars: raw indicators are transformed to empirical percentile ranks (`[0, 1]`), rescaled to the standard MPI reference scale (mean `100`, SD `10`, higher = worse climate risk), and combined via $\text{MPI}^+_i = M_i + S_i \cdot cv_i$ ($cv_i = S_i / M_i$) with equal normative weights. The $+S_i \cdot cv_i$ penalty prevents severe single-hazard risk from being masked by moderate scores elsewhere.
* **Urban Climate Vulnerability Index (`UCVI`)**: Final `MPI+` composite synthesizing `Hazard`, `Exposure`, and `Physical Vulnerability` across Jabodetabek + Karawang, interpreted as a **relative spatial indicator** and accompanied by sensitivity checks (Arithmetic Mean, Geometric Mean, `OWA`, and Dirichlet weight draws).
* **Urban Climate Justice Audit (Disproportionate Burden)**: External equity evaluation testing whether officially designated informal settlements (`DKI Pergub 90` RW boundaries and `Karawang KOTAKU` polygons—strictly held out from all model inputs) endure disproportionately higher `UCVI`, pillar scores, and `LISA` High-High cluster overlap than formal residential hexagons.
* **Observed Flood Validation**: Empirical physical validation of flood-hazard scores and flood spillover models against observed historical flood records—specifically **Global Flood Database (`250 m`, 2000–2018)** across full Jabodetabek + Karawang and **BPBD DKI (`Satu Data Jakarta`)** flood-prone RW/kelurahan records inside DKI Jakarta.
* **Standardized Per-Indicator Spatial Template**: Shared off-the-shelf Python modeling workflow (`h3`, `lightgbm`/`xgboost`, `scikit-learn`, `shap`) applying identical 1-ring/2-ring neighbor lags (plus directional upstream elevation contrast $\Delta z_{ij} > 0$), Municipality-Grouped Spatial Block CV, and `TreeSHAP` decomposition **separately** to **Run A (Thermal `LST`)** and **Run B (Observed Flood)**.
* **Spatially Lagged GBDT**: Primary non-linear spillover engine (`LightGBM`/`XGBoost` trained on local features plus explicit H3 neighbor-lag summaries), benchmarked head-to-head against **Local-Only GBDT** to quantify how much neighborhood spillover improves out-of-fold prediction.
* **`TreeSHAP` Local vs. Spillover Attribution**: Exact Shapley decomposition of Spatially Lagged GBDT predictions summing contributions of `local_*` columns versus `ring1_*` / `ring2_*` / `upstream_*` neighbor-lag columns to report `% Local` vs. `% Spillover` drivers for every worst-scoring hotspot.
* **Coupled Adaptation Scenarios *(Optional Phase 2 Stretch Goal)***: Deferrable scenario extension (`S1–S4`) simulating physically constrained urban greening (`+ΔNDVI`) and non-roof depaving (`-ΔImpervious` under land-cover mass conservation) once core `UCVI`, Climate Justice, and Spillover deliverables are complete.

---

### Deprecated / Retired Terms (Do Not Use in Active `UCVI` Pipeline)

* **Sentinel-5P TROPOMI `NO2`**: Retired due to severe Change-of-Support mismatch on H3 Res-8 (`3.5 × 5.5 km` native pixel spans ~26 Res-8 hexagons); chronic air hazard is represented by `~1.1 km` `ACAG PM2.5`.
* **Spatial `GAT-AE` & Edge Attention Friction (`1 - alpha_ij`)**: Retired after Stage 4 empirical verification showed static attention collapse toward hexagon degree (`median = 0.8571 ≈ 1 - 1/7`, `ρ_s = -0.0291` vs. Euclidean difference).
* **Spatial Econometrics (`SLM` / `SDM`)**: Out of scope due to unrealistic linear-stationarity assumptions across a heterogeneous megacity.
* **BNPB `inaRISK` Raster Ingestion**: Out of scope as a validation download (its flood/landslide layers are modeled DEM/rainfall indices); cited strictly in Discussion and Policy Relevance to highlight `UCVI`'s complementary urban heat and `PM2.5` coverage.
* **Legacy `PLSI` / Option A Retired Proxies**: `R_space` (`GHS-POP`/`WorldPop` circularity), `VIIRS` nightlights, `Overture`/`OSM` walkability & park 2SFCA, `1 km` MODIS LST fallback, `s2_res_glcm_*`, `Meta RWI`, and whole-*kelurahan* `Depok KOTAKU`.
