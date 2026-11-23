# Methodological Research Report: Resolving Design TBDs (1–4) for the Urban Climate Vulnerability Index (`UCVI`)

> **Document Purpose:** Primary-source methodological evidence to lock four open design decisions (`TBD-1` through `TBD-4`) for `ADR 0006` and the `UCVI` Technical Specification.
> **Locked Scope:** IPCC AR6 Risk Framework (`Hazard`, `Exposure`, `Vulnerability`) on `9,252` urban-masked H3 Resolution-8 hexagons (`~0.74 km²`) across Jabodetabek + Karawang (`NO2` dropped; `PM2.5` ~1.1 km retained; H3 Res-7 retained as a scale-sensitivity check), with DKI *Pergub 90* and Karawang *KOTAKU* held out strictly for the Urban Climate Justice audit.
> **Validation Anchors:** Global Flood Database (`250 m`) and BPBD DKI (`Satu Data Jakarta`) for observed flood incidence; Landsat multi-year `LST` / `dlst_local_ring_k5` for thermal hazard.

---

## Executive Summary

Designing a defensible, practical `UCVI` pipeline requires resolving four methodological decisions without introducing unnecessary complexity. The table below reflects the locked, streamlined choices for `ADR 0006`—keeping everything off-the-shelf, problem-first, and focused on **Urban Climate Justice, Spatial Spillovers, and Explainable Drivers**.

| Open Decision | Locked Choice for `ADR 0006` | Core Reason & Trade-Off | Mandatory Sensitivity / Guardrail |
| :--- | :--- | :--- | :--- |
| **TBD-1: Composite `UCVI` Aggregation & Weighting** | **Percentile-rank normalization**, **equal normative weights**, and **one unified non-compensatory aggregator: `MPI+`** (penalty-added Mazziotta-Pareto Index) across all indicators and pillars. | One clean, consistent formula everywhere—no hybrid aggregation complexity. Percentile ranks handle skewed flood/building data; `MPI+` prevents severe single hazards from being masked by moderate scores elsewhere. | Run rank-stability ($\rho$) checks against Arithmetic Mean, Geometric Mean, `OWA`, and Dirichlet weight perturbations ($\pm 20\%$). |
| **TBD-2: Spillover Modeling Structure** | **Option 2 — Standardized Per-Indicator Spatial Template** using off-the-shelf Python libraries (`lightgbm`/`xgboost`, `h3`, `shap`), fitted separately to **Thermal (`LST`)** and **Observed Flood (`GFD`/`BPBD DKI`)** (`PM2.5` kept as regional baseline). | Zero custom models built from scratch; standardizes the workflow and attribution units (`% Local` vs. `% Spillover`) while keeping heat and flood physics cleanly separated. | Compare learned local vs. neighbor-lag importances across heat and flood to verify distinct physical mechanisms. |
| **TBD-3: Spatial Model Selection & Attribution** | **Streamlined 2-tier core benchmark** under **Municipality-Grouped Spatial Block CV** (1-ring border buffer): **Local-Only GBDT** vs. **Spatially Lagged GBDT** (`LightGBM`/`XGBoost`), paired with **`TreeSHAP`** (and optional `GeoShapley` check). Spatial Econometrics (`SLM`/`SDM`) dropped. | Direct, fast, and realistic: directly measures how much non-linear neighborhood spillover adds over local attributes, without linear-stationarity assumptions or fragile custom GNNs. | Require statistically significant spatial-block CV lift ($p < 0.05$, paired block bootstrap) over Local-Only GBDT to claim spillover matters. |
| **TBD-4: Multi-Indicator Actionable Scenarios** | **Optional / Stretch Phase (Furthest Part of Study):** Physically coupled greening + depaving scenarios (`S1–S4`) deferred until core `UCVI`, Climate Justice audit, and Spillover/Attribution findings are complete. | High policy value as a "nice-to-have" extension, but explicitly decoupled so capacity stays focused on delivering rock-solid core findings first. | If executed in Phase 2, enforce non-roof impervious mass conservation, elevation/coast controls, and matched-control checks. |

---

## 1. TBD-1: Composite `UCVI` Aggregation & Weighting

### 1.1 The Design Problem

A composite climate vulnerability index must compress physically distinct hazards (surface heat in °C, flood recurrence in %, and `PM2.5` in µg/m³), residential exposure, and structural sensitivity into a single comparable map. Poor choices at three stages—normalization, weighting, and aggregation—can flip neighborhood rankings more strongly than the underlying satellite data ([Tate, 2012](https://doi.org/10.1007/s11069-012-0152-2); [Greco et al., 2019](https://doi.org/10.1007/s11205-017-1832-9)). In Jabodetabek + Karawang, this risk is acute because JRC flood water and Google Open Buildings counts are heavily right-skewed, while a coastal *kampung* can face extreme flood hazard even when its daytime surface heat is moderated by sea breezes.

### 1.2 Normalization: Handling Heavily Skewed Geospatial Indicators

Normalization maps raw units onto a common scale before aggregation, and its choice directly controls how outliers influence the final index ([OECD & EC-JRC, 2008](https://doi.org/10.1787/9789264043466-en); [Pollesch & Dale, 2016](https://doi.org/10.1016/j.ecolecon.2016.06.018)).

- **Min-Max Scaling (`[0, 1]`):** Simple and unit-bounded, but highly sensitive to extreme outliers. One port terminal or densely packed central hexagon compresses 95% of remaining urban cells into a narrow band near zero ([OECD & EC-JRC, 2008](https://doi.org/10.1787/9789264043466-en)).
- **Robust Z-Score (Median / IQR):** Resists extreme outliers better than mean/SD standardization, but leaves indicators unbounded and can produce negative values that break geometric or multiplicative formulas unless rescaled ([Pollesch & Dale, 2016](https://doi.org/10.1016/j.ecolecon.2016.06.018)).
- **Empirical Percentile Rank (`[0, 1]`):** Transforms every indicator to its exact relative position across the `9,252` urban cells. It handles zero-inflated flood recurrence and heavy-tailed building counts cleanly, keeps all indicators strictly bounded, and aligns directly with relative spatial screening ("top 10% most exposed cells") ([Tate, 2012](https://doi.org/10.1007/s11069-012-0152-2)). Its main trade-off is discarding absolute interval spacing—meaning extreme tail values are compressed to uniform rank steps.

**Choice for `UCVI`:** Use **empirical percentile ranks** scaled to `[0.01, 1.00]` (avoiding exact zeros in multiplicative formulas) as the primary normalization, and check rank stability against **winsorized (1st–99th percentile) min-max scaling** to confirm that interval compression does not distort top-decile hotspots.

### 1.3 Aggregation: Compensatory vs. Non-Compensatory Rules

In composite index theory, **compensability** defines whether a high score in one dimension can be offset by a low score in another ([OECD & EC-JRC, 2008](https://doi.org/10.1787/9789264043466-en); [Greco et al., 2019](https://doi.org/10.1007/s11205-017-1832-9)). For urban climate risk, full compensability is physically misleading: clean air does not save a household from waist-deep floodwater.

| Aggregation Method | Mathematical Form (Higher = Worse Risk) | Compensability | Strengths for `UCVI` | Key Limitations / Pitfalls |
| :--- | :--- | :--- | :--- | :--- |
| **Arithmetic Mean** | $\frac{1}{m}\sum_{j=1}^m w_j x_j$ | Fully compensatory | Transparent and easy for municipal planners to read. | Masks single-hazard extremes: a cell with `Flood = 0.95` and `Heat = 0.10` scores identically to two moderate hazards (`0.525`). |
| **Geometric Mean** | $\left(\prod_{j=1}^m x_j^{w_j}\right)$ | Partially non-compensatory | Matches IPCC AR6 risk logic (`Risk = f(H, E, V)`) ([Reisinger et al., 2020](https://ntrs.nasa.gov/api/citations/20210012586/downloads/20210012586.pdf)); naturally discounts empty industrial/water cells where residential exposure $E \approx 0$. | Poor choice *inside* the Hazard pillar: if a cell has extreme flood (`0.95`) but low heat (`0.05`), the product drags total Hazard down instead of flagging danger. |
| **Multiplicative (`H × E × V`)** | $H \cdot E \cdot V$ | Partially non-compensatory | Standard IPCC conceptual shorthand; preserves strict zero-exposure filtering. | Identical rank order to equal-weighted Geometric Mean, but heavily compresses mid-range scores toward zero (e.g., $0.5^3 = 0.125$), making visual mapping harder. |
| **Mazziotta-Pareto Index (`MPI+`)** | $M_i + S_i \cdot cv_i$ (mean plus imbalance penalty for negative polarity) | Partially non-compensatory | Explicitly rewards/penalizes imbalance across indicators ([Mazziotta & Pareto, 2016](https://doi.org/10.1007/s11205-015-0998-2)); a cell with one extreme hazard is pushed *upward* rather than averaged down. | Requires standardized scale (typically mean 100, SD 10) and is slightly less intuitive to explain to non-technical stakeholders than RMS. |
| **Power / Generalized Mean ($L_p$, e.g., RMS $p=2$)** | $\left(\frac{1}{m}\sum_{j=1}^m w_j x_j^p\right)^{1/p}$ | Tunably non-compensatory ($p > 1$ emphasizes peaks) | Simple closed form; $p=2$ (Root Mean Square) naturally amplifies severe single hazards while still rewarding compound multi-hazard overlap. | Choice of exponent $p$ is normative and requires a sensitivity check ($p \in \{1, 2, 3\}$). |
| **Ordered Weighted Averaging (`OWA`)** | $\sum_{k=1}^m v_k x_{(k)}$ where $x_{(1)} \ge \dots \ge x_{(m)}$ | Continuously tunable (AND-ness to OR-ness) | Lets planners explicitly inspect risk-averse ("worst hazard dominates") vs. risk-neutral scenarios via fuzzy quantifiers ([Yager, 1988](https://doi.org/10.1109/21.87068); [Malczewski, 2006](https://doi.org/10.1016/j.jag.2006.01.003)). | Requires selecting an order-weight vector $v$; best used as a structured sensitivity spectrum rather than a single opaque default. |

**Key Structural Insight:** Within-pillar and across-pillar aggregation serve **opposite physical roles**:
1. **Within the Hazard pillar ($H$):** Hazards act as an **OR-like / compounding union**—severe flooding *or* extreme heat alone is dangerous, and both together are worse. Using a Geometric Mean inside $H$ would wrongly drag down a flood-prone coastal *kampung* with moderate LST. Therefore, $H$ should use a **peak-preserving, non-compensatory aggregator**: **Root Mean Square ($L_2$ power mean)** or **penalty-added Mazziotta-Pareto (`MPI+`)** ([Mazziotta & Pareto, 2016](https://doi.org/10.1007/s11205-015-0998-2)).
2. **Across the IPCC pillars ($H, E, V$):** Risk acts as an **AND-like intersection**—a severe hazard with zero residential exposure is not a residential climate risk ([Reisinger et al., 2020](https://ntrs.nasa.gov/api/citations/20210012586/downloads/20210012586.pdf); [Dodman et al., 2022](https://doi.org/10.1017/9781009325844.008)). Therefore, across pillars, the **Geometric Mean** $(H \cdot E \cdot V)^{1/3}$ preserves the IPCC intersection while keeping scores on a clean, interpretable `0–100` scale.

### 1.4 Weighting Schemes: Why Equal Normative Weights Beat Data-Driven Weights Here

Methodological reviews distinguish **normative/equal weights** from **statistical/data-driven weights** such as Principal Component Analysis (`PCA`), the Entropy Weight Method (`EWM`), and `CRITIC` ([OECD & EC-JRC, 2008](https://doi.org/10.1787/9789264043466-en); [Greco et al., 2019](https://doi.org/10.1007/s11205-017-1832-9); [Diakoulaki et al., 1995](https://doi.org/10.1016/0305-0548(94)00059-H)). Although data-driven weights appear "objective," primary literature documents three severe pitfalls in hazard indices:

1. **Variance Is Not Physical Severity:** `EWM` assigns higher weight to indicators with greater dispersion or lower entropy across cells ([Zhu et al., 2020](https://doi.org/10.1155/2020/3564835)). If `PM2.5` is uniformly hazardous across the entire Jakarta basin (low spatial variance) while `HAND` varies sharply between Bogor hills and coastal plains, `EWM` silently downweights chronic air pollution simply because everyone breathes bad air.
2. **Correlation Distortion & Implicit Weight Drift:** `PCA` weights indicators by shared covariance, effectively double-counting correlated proxies while downweighting independent hazards. Even nominal weights frequently diverge from an indicator's actual variance contribution once correlated variables are combined ([Becker et al., 2017](https://doi.org/10.1016/j.ecolind.2017.03.056)).
3. **Transferability Breakdown:** Data-driven weights change whenever the study boundary shifts (e.g., applying Jabodetabek's `UCVI` to Bandung or Surabaya), breaking cross-city comparability ([Tate, 2012](https://doi.org/10.1007/s11069-012-0152-2)).

### 1.5 Locked Choice for TBD-1 (Unified `MPI+`)

To avoid unnecessary hybrid-formula complexity, `UCVI` uses **one single aggregation rule throughout**:

- **Normalization:** Empirical percentile rank on `[0, 1]` rescaled to the standard Mazziotta-Pareto reference scale (mean `100`, standard deviation `10`, with higher values = worse climate risk; [Mazziotta & Pareto, 2016](https://doi.org/10.1007/s11205-015-0998-2)).
- **Weights:** **Equal normative weights** at both the IPCC pillar level ($w_H = w_E = w_V = 1/3$) and within each sub-domain.
- **Unified Aggregation (`MPI+`):** Compute the penalty-added Mazziotta-Pareto Index ($\text{MPI}^+_i = M_i + S_i \cdot cv_i$, where $M_i$ is the mean, $S_i$ is the standard deviation, and $cv_i = S_i / M_i$ is the coefficient of variation across components) consistently both within pillars and across $(H, E, V)$. Because higher = worse risk, the $+S_i \cdot cv_i$ penalty pushes cells with an extreme single hazard *upward* rather than letting a low score elsewhere mask it.
- **Sensitivity Suite:** Report Spearman rank correlations ($\rho$) and top-decile Jaccard overlap against (a) winsorized min-max normalization, (b) simple Arithmetic Mean, Geometric Mean $(H \cdot E \cdot V)^{1/3}$, and `OWA` ([Malczewski, 2006](https://doi.org/10.1016/j.jag.2006.01.003)), and (c) 1,000 Monte Carlo Dirichlet weight draws ($\pm 20\%$) ([Tate, 2012](https://doi.org/10.1007/s11069-012-0152-2); [Becker et al., 2017](https://doi.org/10.1016/j.ecolind.2017.03.056)).

---

## 2. TBD-2: Spillover Architecture — Per-Indicator vs. Standardized vs. Unified

### 2.1 Answering the Core Question: What Does "Standardizing" Actually Mean?

When modeling spatial spillovers across multiple climate hazards, two distinct questions are easy to conflate: **(1) Should all hazards share the same statistical *target* (one unified model)?** versus **(2) Should all hazards share the same analytical *pipeline* (a standardized per-indicator template)?**

In plain English, **standardizing the workflow does not mean forcing heat and flood into one equation.** Rather, it means running the exact same off-the-shelf spatial-lag construction, the exact same municipality-grouped cross-validation folds, the exact same `LightGBM`/`XGBoost` benchmark, and the exact same SHAP attribution decomposition on each physical hazard target separately. Zero custom architectures need to be built from scratch—everything runs on standard Python packages (`h3`, `lightgbm`/`xgboost`, `scikit-learn`, `shap`).

### 2.2 Comparing the Three Spillover Architectures

Multi-hazard risk literature stresses that urban hazards interact in impact, yet propagate across space through fundamentally different physical laws ([Zscheischler et al., 2018](https://doi.org/10.1038/s41558-018-0156-3); [Tilloy et al., 2019](https://doi.org/10.1016/j.earscirev.2019.102881); [Ward et al., 2022](https://doi.org/10.5194/nhess-22-1487-2022)).

- **Thermal Spillover (`LST` / `dlst_local_ring_k5`):** Driven by surface energy exchange over 0.5–2 km—adjacent impervious concrete and missing canopy radiate heat across H3 rings ([Wong et al., 2021](https://doi.org/10.1038/s43017-020-00129-5); [Wang et al., 2025](https://doi.org/10.1016/j.cacint.2025.100227)).
- **Hydrological / Flood Spillover (Observed `GFD` / `BPBD DKI`):** Driven by **directional gravity**—runoff flows downhill from higher, impervious upstream neighbors into low-`HAND`, flat receiving basins ([Rennó et al., 2008](https://doi.org/10.1016/j.rse.2008.03.018); [Farahmand et al., 2023](https://doi.org/10.1038/s41598-023-32548-x)).
- **Chronic Air Pollution (`PM2.5`):** Governed by mesoscale atmospheric transport across tens of kilometers—not primarily by block-level greenery inside a `0.74 km²` hexagon.

The table below compares what insight is gained or lost under each architecture.

| Architecture | How It Works | Insights Gained | Insights Lost / Practical Risks |
| :--- | :--- | :--- | :--- |
| **Option 1: Bespoke Models per Hazard *(Ruled Out)*** | Completely different custom model families and spatial weights per hazard (e.g., thermal GBDT + custom hydrological GNN + atmospheric dispersion model). | Maximum domain-specific tailoring. | **Too much engineering complexity**—requires building/tuning incompatible pipelines from scratch and makes side-by-side spillover comparison difficult. |
| **Option 2: Standardized Per-Indicator Spatial Template *(Locked)*** | **One shared off-the-shelf pipeline:** identical H3 1-ring/2-ring neighbor lags (plus directional upstream elevation contrast $\Delta z$), identical Spatial Block CV folds, identical `LightGBM`/`XGBoost` benchmark, and identical SHAP attribution—fitted **separately** to `LST` (regression) and Observed Flood (classification). | Preserves exact physical mechanisms per hazard; 100% standard libraries (zero custom ML code); gives direct apples-to-apples `% Local vs. % Spillover` numbers across heat and flood. | Requires running the same script twice (once for Heat, once for Flood); `PM2.5` is honestly kept as a regional baseline rather than forced into a local spillover regression. |
| **Option 3: Unified Composite-Target Model *(Ruled Out)*** | Predicts composite `UCVI` directly from urban features, or trains one custom multi-task GNN. | Single headline model. | **Circularity if predicting `UCVI`:** `NDVI`, imperviousness, and building density are *inside* `UCVI`. **Mechanism cancellation:** steep slopes reduce ponding floods yet behave differently for heat—one target masks opposing physical signs. |

#### Concrete Illustration of Option 2 (One Hexagon, Two Runs of the Same Pipeline)

Take one single H3 Res-8 hexagon in **North Jakarta (Penjaringan)** that scores in the top 5% of `UCVI`. Both runs share the **exact same feature table** (`local_*` columns + `ring1_*` / `ring2_*` neighbor-lag columns + `upstream_impervious` from higher-elevation neighbors) and the **exact same `LightGBM` + `TreeSHAP` script**:

| Pipeline Step (Identical Code) | Run A: **Thermal Model (`y = LST`)** | Run B: **Flood Model (`y = Observed Flood`)** |
| :--- | :--- | :--- |
| **1. Input Table** | Same `X` (`local_ndvi`, `local_impervious`, `res_share_lt50`, `hand`, `lecz`, + `ring1_*/ring2_*` neighbor lags) | Same `X` (exact same columns, exact same CV folds) |
| **2. Model Call** | `LGBMRegressor()` trained on Municipality-Grouped Spatial Block CV | `LGBMClassifier()` trained on Municipality-Grouped Spatial Block CV |
| **3. Prediction for Penjaringan Hex** | `+3.2 °C` above metropolitan median | `0.81` predicted flood probability (vs. `0.18` city baseline) |
| **4. Attribution Output (`% Local` vs. `% Spillover`)** | **72% Local** (`local_ndvi`, `res_share_lt50`) + **28% Spillover** (`ring1_impervious` from adjacent industrial/port blocks) | **61% Local** (`lecz`, low `hand`, `local_impervious`) + **39% Spillover** (`upstream_impervious` + `ring1_water` from surrounding flat drainage blocks) |

**What this buys you:** You write **one** clean feature-engineering, CV, and SHAP pipeline—and you still discover that Penjaringan's heat problem is mostly *local canopy deficit* (72%), while its flood problem has a huge *neighborhood drainage spillover* component (39%).

### 2.3 Locked Choice for TBD-2

Adopt **Option 2 (Standardized Per-Indicator Spatial Template)** using standard off-the-shelf Python libraries:
1. **Run A — Thermal Spillover Model:** Continuous regression predicting multi-year median `LST` (sensitivity-checked on `dlst_local_ring_k5`).
2. **Run B — Observed Flood Spillover Model:** Binary/probabilistic classification predicting observed historical flood occurrence (`Global Flood Database 250 m` + `BPBD DKI`).
3. **Regional Air Baseline (`PM2.5`):** Retained inside the composite `UCVI` (`MPI+`) and climate-justice audit, not forced into a local block-level spillover regression.

---

## 3. TBD-3: Spatial Model Selection, Benchmarking & Attribution Pairing

### 3.1 Focusing on Non-Linear Spatially Lagged Tree Ensembles

Spatial prediction on hexagonal urban grids does not need fragile linear models or custom deep learning:

- **Why Spatial Econometrics (`SLM`/`SDM`) Is Dropped:** Although the Spatial Durbin Model ([LeSage & Pace, 2009](https://doi.org/10.1201/9781420064254)) provides analytical linear direct/indirect spillover formulas, assuming a single linear, stationary relationship across a heterogeneous megacity like Jabodetabek + Karawang is physically unrealistic.
- **Why Spatially Lagged Tree Ensembles (`LightGBM` / `XGBoost`) Are the Primary Engine:** Across 45 tabular benchmarks around `n ≈ 10,000` samples (matching our `9,252` hexagons), gradient-boosted decision trees consistently outperform deep neural networks because trees handle non-linear thresholds, skewed distributions, and interactions natively ([Grinsztajn et al., 2022](https://arxiv.org/abs/2207.08815)). Augmenting tree ensembles with explicit spatial neighbor lags (`RFsp`, `GRF`; [Hengl et al., 2018](https://doi.org/10.7717/peerj.5518); [Georganos et al., 2021](https://doi.org/10.1080/10106049.2019.1595177)) captures non-linear neighborhood spillovers using mature, fast, off-the-shelf libraries ([Chen & Guestrin, 2016](https://doi.org/10.1145/2939672.2939785); [Ke et al., 2017](https://papers.nips.cc/paper/2017/hash/6449f44a102fde848249bdd9c70ae84b-Abstract.html)).
- **Spatial GNNs (`GraphSAGE` / `GATv2`) Kept Strictly Optional:** Graph models ([Hamilton et al., 2017](https://arxiv.org/abs/1706.02216); [Brody et al., 2022](https://arxiv.org/abs/2105.14491)) are not required for the core paper and would only be tested later if we want an optional deep-learning comparison against Spatially Lagged GBDT.

### 3.2 Spatial Block Cross-Validation (Locked)

Standard random $k$-fold cross-validation severely inflates accuracy on geospatial grids because neighboring hexagons share nearly identical climate and land-cover profiles ([Roberts et al., 2017](https://doi.org/10.1111/ecog.02881); [Meyer et al., 2019](https://doi.org/10.1016/j.ecolmodel.2019.108815); [Ploton et al., 2020](https://doi.org/10.1038/s41467-020-18321-y)).

All models will be evaluated under **Municipality-Grouped Spatial Block CV** (leave-one-municipality/cluster-out folds across DKI Jakarta, Tangerang, Bekasi, Depok, Bogor, and Karawang, with a 1-ring spatial buffer excluded along fold borders during training).

### 3.3 `TreeSHAP` vs. `GeoShapley`: Plain-English Difference (with Concrete Example)

Both tools use game theory (Shapley values) to explain *why* a specific hexagon got a bad predicted score, but they treat geography differently:

- **`TreeSHAP`** (`shap` library; [Lundberg & Lee, 2017](https://arxiv.org/abs/1705.07874); [Lundberg et al., 2020](https://doi.org/10.1038/s42256-019-0138-9)) is exact and runs in seconds on `LightGBM`/`XGBoost`. It gives **one separate score per column** in your table.
- **`GeoShapley`** (`geoshapley` library; [Li, 2024](https://doi.org/10.1080/24694452.2024.2350982)) is a spatial wrapper that groups geographic location `(x, y)` (or a spatial context block) into **one single combined player (`GEO`)** so it can also isolate *spatially varying interactions* (e.g., how `NDVI` behaves differently in North Jakarta vs. Bogor).

#### Concrete Example: Explaining a Penjaringan Hexagon Predicted at `+3.2 °C` Above Average

| What You Ask | **`TreeSHAP` Output** (per column, exact, ~2 seconds) | **`GeoShapley` Output** (grouping location as one `GEO` player, slower kernel approx.) |
| :--- | :--- | :--- |
| **Individual Feature Breakdown** | `local_ndvi`: `+1.2 °C`<br>`res_share_lt50`: `+0.7 °C`<br>`local_impervious`: `+0.4 °C`<br>`ring1_impervious`: `+0.6 °C`<br>`ring2_ndvi`: `+0.3 °C` | **Local Main Effects:** `local_ndvi` (`+1.0 °C`), `res_share_lt50` (`+0.6 °C`), `local_impervious` (`+0.4 °C`)<br>**Pure Location Baseline (`GEO`):** `+0.7 °C` *(effect of sitting in the northern coastal-industrial belt)*<br>**Location × Feature Interaction (`local_ndvi × GEO`):** `+0.5 °C` *(low canopy hurts extra hard in this specific location)* |
| **Sum Check** | `1.2 + 0.7 + 0.4` (**`+2.3 °C` Local = 72%**) + `0.6 + 0.3` (**`+0.9 °C` Neighbor Spillover = 28%**) = **`+3.2 °C`** | `2.0` (Main) + `0.7` (`GEO`) + `0.5` (Interaction) = **`+3.2 °C`** |
| **Practical Takeaway for `UCVI`** | **Ideal primary tool:** Because our Spatially Lagged GBDT uses *physical neighbor lags* (`ring1_*`, `ring2_*`, `upstream_*`) rather than raw `(lat, lon)` coordinates (so it transfers across municipalities), `TreeSHAP` directly and exactly sums `local_*` vs. `neighbor_*` columns into **`% Local` vs. `% Spillover`** in seconds. | **Useful optional check:** Best if you specifically want to map *where* in the city a feature's effect is amplified (spatially varying slopes), though slower on ~9,252 cells because it uses KernelSHAP sampling. |

### 3.4 Streamlined Core Benchmark & Selection Protocol

| Tier | Candidate Model | What It Tests | Primary Metrics (Municipality-Grouped Spatial Block CV) | Decision Rule |
| :--- | :--- | :--- | :--- | :--- |
| **Tier 1 (Local Baseline)** | **Local-Only `LightGBM` / `XGBoost`** | Explanatory power of inside-hexagon features alone (zero spillover). | **Heat (`LST`):** RMSE, MAE, $R^2$. **Flood (`GFD`/`BPBD`):** PR-AUC, Brier Score, ROC-AUC. | Baseline floor. |
| **Tier 2 (Primary Engine)** | **Spatially Lagged `LightGBM` / `XGBoost`** (local + 1-ring/2-ring means, maxes, and directional $\Delta z$ lags) | Directly measures how much **non-linear neighborhood spillover** improves prediction over Tier 1. | Same OOF metrics + residual Moran's $I$ reduction + exact **`TreeSHAP`** (`% Local` vs. `% Spillover`). | **Primary production model.** If Tier 2 beats Tier 1 significantly ($p < 0.05$, paired block bootstrap), spillover is empirically confirmed; otherwise report honestly that local attributes dominate. |
| **Tier 3 *(Optional Only)*** | `GraphSAGE` / `GATv2` | Only if capacity permits later, to check whether multi-hop message passing adds anything over explicit 1-/2-ring lags. | Same OOF metrics + attention non-collapse check. | Not required for core paper delivery. |

---

## 4. TBD-4: Multi-Indicator Actionable Scenario Design *(Optional / Phase 2 Stretch Goal)*

> **Scope Priority:** Marked explicitly as the **furthest, optional phase** of the study ("nice to have" only after the core `UCVI` index, Urban Climate Justice audit, and Spillover + `TreeSHAP` driver analysis are complete and validated). Core research capacity stays focused on Sections 1–3.

### 4.1 Why Multi-Indicator Scenarios Belong in Phase 2 (If Capacity Permits)

Simulating urban greening (`+ΔNDVI → ΔLST`) alone captures only one driver, because impervious concrete simultaneously traps daytime heat and blocks rainwater infiltration ([Hobbie & Grimm, 2020](https://doi.org/10.1098/rstb.2019.0124); [Zölch et al., 2017](https://doi.org/10.1016/j.envres.2017.05.023)). Empirical Sponge City and Nature-Based Solutions (`NBS`) studies show that **coupled green-blue-permeable portfolios** deliver higher multi-hazard reduction than single levers acting alone ([Chan et al., 2018](https://doi.org/10.1016/j.landusepol.2018.03.005); [Alves et al., 2019](https://doi.org/10.1016/j.jenvman.2019.03.036); [Marando et al., 2022](https://doi.org/10.1016/j.scs.2021.103564)).

### 4.2 Realistic Intervention Bounds & Physical Coupling Rules (When Activated)

Using **ESA WorldCover 10 m** land-cover fractions ([Zanaga et al., 2022](https://doi.org/10.5281/zenodo.7254221)) alongside `Sentinel-2 NDVI` and `Google Open Buildings` footprints enforces two physical guardrails:

1. **Available Unbuilt Impervious Cap:** Building roofs stay fixed (`building_footprint_fraction` constant). Only **non-roof impervious ground** ($\text{Impervious}_{\text{avail}} = \max(0, \text{Built}_{\text{WorldCover}} - \text{Roof}_{\text{OpenBuildings}})$) is eligible for depaving or street-tree planting.
2. **Land-Cover Mass Conservation (Coupled Perturbation):** Converting a fraction $\Delta p$ of non-roof impervious surface to vegetated permeable cover lowers impervious share by $-\Delta p$ while raising `NDVI` proportionally using the empirical local relationship (bounded by the 90th-percentile urban residential `NDVI`; [Yu et al., 2020](https://doi.org/10.1016/j.ufug.2020.126630); [Wong et al., 2021](https://doi.org/10.1038/s43017-020-00129-5); [Marando et al., 2022](https://doi.org/10.1016/j.scs.2021.103564)).
3. **Spillover Propagation:** Updating both target-cell features *and* 1-ring neighbor lags of adjacent hexagons quantifies direct local relief plus neighbor spillover ([Wang et al., 2025](https://doi.org/10.1016/j.cacint.2025.100227)).

### 4.3 Multi-Indicator Actionable Scenario Matrix *(Optional Phase 2)*

| Scenario ID & Name | Physical Lever(s) Perturbed | Realistic Bounds & Physical Guardrails | Target Model(s) Evaluated | Planning Question Answered |
| :--- | :--- | :--- | :--- | :--- |
| **S1: Targeted Urban Greening** | `+ΔNDVI` (street trees, pocket parks) | `+0.05` and `+0.10` `NDVI`, capped at 90th-pct urban residential `NDVI` and scaled by non-roof space. | **Run A (`LST`)** (local + 1-ring spillover cooling `ΔLST`). | Where does canopy expansion deliver the largest cooling return? |
| **S2: Depaving & Permeable Surfaces** | `-ΔImpervious` (non-roof concrete/asphalt → permeable) | `-10%` and `-20%` of eligible non-roof impervious area ($\text{Impervious}_{\text{avail}}$) ([Zanaga et al., 2022](https://doi.org/10.5281/zenodo.7254221)). | **Run B (Observed Flood)** + **Run A (`LST`)**. | Where does depaving measurably lower pluvial flood probability and downstream runoff spillover ([Zölch et al., 2017](https://doi.org/10.1016/j.envres.2017.05.023); [Chan et al., 2018](https://doi.org/10.1016/j.landusepol.2018.03.005))? |
| **S3: Coupled Green-Permeable Portfolio** | Joint `-ΔImpervious` + coupled `+ΔNDVI` | `-15%` non-roof impervious paired with empirically matched `+ΔNDVI` under land-cover mass conservation. | **Run A (`LST`)** + **Run B (Flood)** + **Re-scored `UCVI` (`MPI+`)**. | Where do coupled nature-based interventions unlock the strongest multi-hazard co-benefits for *Pergub 90* / *KOTAKU* communities ([Alves et al., 2019](https://doi.org/10.1016/j.jenvman.2019.03.036); [Hobbie & Grimm, 2020](https://doi.org/10.1098/rstb.2019.0124))? |
| **S4: Structural & Regional Policy Flag** | Diagnostic boundary (no local land-cover lever sufficient) | Flags top-decile `UCVI` cells where S3 reduces risk by `< 5%` because `LECZ`, low `HAND`, or regional `PM2.5` dominates. | Full `UCVI` + `TreeSHAP` dominant-driver typology. | Where is local greening/depaving insufficient, proving that grey drainage engineering or regional emissions control is mandatory? |

### 4.4 Observational Confounding Guardrails *(If Phase 2 Is Executed)*

1. **Fixed Geographic Controls:** Hold elevation (`GLO-30`), `HAND`, and distance-to-coast strictly constant during perturbations.
2. **Monotonicity Constraints (`LightGBM`/`XGBoost`):** Enforce physically signed constraints (`NDVI` cannot increase `LST`; imperviousness cannot reduce flood probability).
3. **Matched-Control Sanity Check & Uncertainty Bounds:** Cross-check simulated `ΔLST` and `ΔP(Flood)` against real neighboring hexagons with matched elevation/coastal bands and building density, reporting block-bootstrap 95% confidence intervals.

---

## 5. Locked Design Summary Ready for `ADR 0006`

1. **Composite `UCVI` (`TBD-1`):** Empirical percentile-rank normalization (`[0, 1]` rescaled to MPI reference scale), equal normative weights, and **unified `MPI+`** aggregation across all indicators and pillars (with sensitivity checks against Arithmetic Mean, Geometric Mean, `OWA`, and Dirichlet weight draws).
2. **Standardized Per-Indicator Spillover Pipeline (`TBD-2`):** One off-the-shelf Python workflow (`h3`, `lightgbm`/`xgboost`, `shap`) run separately on **Thermal (`LST`)** and **Observed Flood (`GFD` / `BPBD DKI`)**, with `PM2.5` kept as a regional background hazard in `UCVI`.
3. **Streamlined 2-Tier Model Benchmark + `TreeSHAP` (`TBD-3`):** **Local-Only GBDT** vs. **Spatially Lagged GBDT** under **Municipality-Grouped Spatial Block CV** (1-ring border buffer), using **`TreeSHAP`** to decompose worst-scoring cells into `% Local` vs. `% Spillover` (with `GeoShapley` and GNNs kept strictly optional; `SLM`/`SDM` dropped).
4. **Multi-Indicator Scenarios (`TBD-4`):** Deferred as an **optional Phase 2 stretch goal** so full focus stays on delivering a rigorous `UCVI` index, Urban Climate Justice audit, and Spillover/Attribution diagnosis first.

---

## 6. References

1. Alves, A., Gersonius, B., Kapelan, Z., Vojinovic, Z., & Sanchez, A. (2019). Assessing the co-benefits of green-blue-grey infrastructure for sustainable urban flood risk management. *Journal of Environmental Management*, 239, 244–254. https://doi.org/10.1016/j.jenvman.2019.03.036
2. Becker, W., Saisana, M., Paruolo, P., & Vandecasteele, I. (2017). Weights and importance in composite indicators: Closing the gap. *Ecological Indicators*, 80, 12–22. https://doi.org/10.1016/j.ecolind.2017.03.056
3. Brody, S., Alon, U., & Yahav, E. (2022). How attentive are graph attention networks? *International Conference on Learning Representations (ICLR 2022)*. https://arxiv.org/abs/2105.14491
4. Chan, F. K. S., Griffiths, J. A., Higgitt, D., Xu, S., Zhu, F., Tang, Y.-T., Xu, Y., & Thorne, C. R. (2018). "Sponge City" in China—A breakthrough of planning and flood risk management in the urban context. *Land Use Policy*, 76, 772–778. https://doi.org/10.1016/j.landusepol.2018.03.005
5. Chen, T., & Guestrin, C. (2016). XGBoost: A scalable tree boosting system. *Proceedings of the 22nd ACM SIGKDD International Conference on Knowledge Discovery and Data Mining (KDD '16)*, 785–794. https://doi.org/10.1145/2939672.2939785
6. Diakoulaki, D., Mavrotas, G., & Papayannakis, L. (1995). Determining objective weights in multiple criteria problems: The CRITIC method. *Computers & Operations Research*, 22(7), 763–770. https://doi.org/10.1016/0305-0548(94)00059-H
7. Dodman, D., Hayward, B., Pelling, M., Castán Broto, V., Chow, W., Chu, E., Dawson, R., Khirfan, L., McPhearson, T., Prakash, A., Zheng, Y., & Ziervogel, G. (2022). Chapter 6: Cities, Settlements and Key Infrastructure. In *Climate Change 2022: Impacts, Adaptation and Vulnerability. Contribution of Working Group II to the Sixth Assessment Report of the Intergovernmental Panel on Climate Change* (pp. 907–1040). Cambridge University Press. https://doi.org/10.1017/9781009325844.008
8. Farahmand, H., Xu, Y., & Mostafavi, A. (2023). A spatial–temporal graph deep learning model for urban flood nowcasting leveraging heterogeneous community features. *Scientific Reports*, 13, 6768. https://doi.org/10.1038/s41598-023-32548-x
9. Georganos, S., Grippa, T., Niang Gadiaga, A., Linard, C., Lennert, M., Vanhuysse, S., Mboga, N., Wolff, E., & Kalogirou, S. (2021). Geographical random forests: A spatial extension of the random forest algorithm to address spatial heterogeneity in remote sensing and population modelling. *Geocarto International*, 36(2), 121–136. https://doi.org/10.1080/10106049.2019.1595177
10. Greco, S., Ishizaka, A., Tasiou, M., & Torrisi, G. (2019). On the methodological framework of composite indices: A review of the issues of weighting, aggregation, and robustness. *Social Indicators Research*, 141(1), 61–94. https://doi.org/10.1007/s11205-017-1832-9
11. Grinsztajn, L., Oyallon, E., & Varoquaux, G. (2022). Why do tree-based models still outperform deep learning on tabular data? *Advances in Neural Information Processing Systems (NeurIPS 2022)*, 35, 507–520. https://arxiv.org/abs/2207.08815
12. Hamilton, W. L., Ying, R., & Leskovec, J. (2017). Inductive representation learning on large graphs (GraphSAGE). *Advances in Neural Information Processing Systems (NeurIPS 2017)*. https://arxiv.org/abs/1706.02216
13. Hengl, T., Nussbaum, M., Wright, M. N., Heuvelink, G. B. M., & Gräler, B. (2018). Random forest as a generic framework for predictive modeling of spatial and spatio-temporal variables. *PeerJ*, 6, e5518. https://doi.org/10.7717/peerj.5518
14. Hobbie, S. E., & Grimm, N. B. (2020). Nature-based approaches to managing climate change impacts in cities. *Philosophical Transactions of the Royal Society B: Biological Sciences*, 375(1794), 20190124. https://doi.org/10.1098/rstb.2019.0124
15. Kazadi, A., Doss-Gollin, J., Sebastian, A., & Silva, A. (2024). FloodGNN-GRU: A spatio-temporal graph neural network for flood prediction. *Environmental Data Science*, 3. https://doi.org/10.1017/eds.2024.19
16. Ke, G., Meng, Q., Finley, T., Wang, T., Chen, W., Ma, W., Ye, Q., & Liu, T.-Y. (2017). LightGBM: A highly efficient gradient boosting decision tree. *Advances in Neural Information Processing Systems (NeurIPS 2017)*, 30. https://papers.nips.cc/paper/2017/hash/6449f44a102fde848249bdd9c70ae84b-Abstract.html
17. Klemmer, K., Safir, N., & Neill, D. B. (2023). Positional encoder graph neural networks for geographic data. *Proceedings of the 26th International Conference on Artificial Intelligence and Statistics (AISTATS 2023)*, PMLR 206. https://arxiv.org/abs/2111.10144
18. LeSage, J., & Pace, R. K. (2009). *Introduction to Spatial Econometrics*. CRC Press. https://doi.org/10.1201/9781420064254
19. Li, Z. (2024). GeoShapley: A game theory approach to measuring spatial effects in machine learning models. *Annals of the American Association of Geographers*, 114(7), 1365–1385. https://doi.org/10.1080/24694452.2024.2350982
20. Lundberg, S. M., & Lee, S.-I. (2017). A unified approach to interpreting model predictions (SHAP). *Advances in Neural Information Processing Systems (NeurIPS 2017)*, 30. https://arxiv.org/abs/1705.07874
21. Lundberg, S. M., Erion, G., Chen, H., DeGrave, A., Prutkin, J. M., Nair, B., Katz, R., Himmelfarb, J., Bansal, N., & Lee, S.-I. (2020). From local explanations to global understanding with explainable AI for trees. *Nature Machine Intelligence*, 2(1), 56–67. https://doi.org/10.1038/s42256-019-0138-9
22. Malczewski, J. (2006). Ordered weighted averaging with fuzzy quantifiers: GIS-based multicriteria evaluation for land-use suitability analysis. *International Journal of Applied Earth Observation and Geoinformation*, 8(4), 270–277. https://doi.org/10.1016/j.jag.2006.01.003
23. Marando, F., Heris, M. P., Zulian, G., Udías, A., Mentaschi, L., Chrysoulakis, N., Parastatidis, D., & Maes, J. (2022). Urban heat island mitigation by green infrastructure in European Functional Urban Areas. *Sustainable Cities and Society*, 77, 103564. https://doi.org/10.1016/j.scs.2021.103564
24. Mazziotta, M., & Pareto, A. (2016). On a generalized non-compensatory composite index for measuring socio-economic phenomena. *Social Indicators Research*, 127(3), 983–1003. https://doi.org/10.1007/s11205-015-0998-2
25. Meyer, H., Reudenbach, C., Wöllauer, S., & Nauss, T. (2019). Importance of spatial predictor variable selection in machine learning applications—Moving from data reproduction to spatial prediction. *Ecological Modelling*, 411, 108815. https://doi.org/10.1016/j.ecolmodel.2019.108815
26. OECD, European Union, & EC-JRC. (2008). *Handbook on Constructing Composite Indicators: Methodology and User Guide*. OECD Publishing. https://doi.org/10.1787/9789264043466-en
27. Ploton, P., Mortier, F., Réjou-Méchain, M., Barbier, N., Picard, N., Rossi, V., Dormann, C., Cornu, G., Viennois, G., Bayol, N., Lyapustin, A., Gourlet-Fleury, S., & Pélissier, R. (2020). Spatial validation reveals poor predictive performance of large-scale ecological mapping models. *Nature Communications*, 11, 4540. https://doi.org/10.1038/s41467-020-18321-y
28. Pollesch, N. L., & Dale, V. H. (2016). Normalization in sustainability assessment: Methods and implications. *Ecological Economics*, 130, 195–208. https://doi.org/10.1016/j.ecolecon.2016.06.018
29. Reisinger, A., Howden, M., Vera, C., Garschagen, M., Hurlbert, M., Kreibiehl, S., Mach, K. J., Mintenbeck, K., O'Neill, B., Pathak, M., Pedace, R., Pörtner, H.-O., Poloczanska, E., Rojas Corradi, M., Sillmann, J., van Aalst, M., Viner, D., Jones, R., Ruane, A. C., & Ranasinghe, R. (2020). *The Concept of Risk in the IPCC Sixth Assessment Report: A Summary of Cross-Working Group Discussions*. Intergovernmental Panel on Climate Change (IPCC). https://ntrs.nasa.gov/api/citations/20210012586/downloads/20210012586.pdf
30. Rennó, C. D., Nobre, A. D., Cuartas, L. A., Soares, J. V., Hodnett, M. G., Tomasella, J., & Waterloo, M. J. (2008). HAND, a new terrain descriptor using SRTM-DEM: Mapping terra-firme rainforest environments in Amazonia. *Remote Sensing of Environment*, 112(9), 3469–3481. https://doi.org/10.1016/j.rse.2008.03.018
31. Roberts, D. R., Bahn, V., Ciuti, S., Boyce, M. S., Elith, J., Guillera-Arroita, G., Hauenstein, S., Lahoz-Monfort, J. J., Schröder, B., Thuiller, W., Warton, D. I., Wintle, B. A., Hartig, F., & Dormann, C. F. (2017). Cross-validation strategies for data with temporal, spatial, hierarchical, or phylogenetic structure. *Ecography*, 40(8), 913–929. https://doi.org/10.1111/ecog.02881
32. Tate, E. (2012). Social vulnerability indices: A comparative assessment using uncertainty and sensitivity analysis. *Natural Hazards*, 63(2), 325–347. https://doi.org/10.1007/s11069-012-0152-2
33. Tilloy, A., Malamud, B. D., Winter, H., & Joly-Laugel, A. (2019). A review of quantification methodologies for multi-hazard interrelationships. *Earth-Science Reviews*, 196, 102881. https://doi.org/10.1016/j.earscirev.2019.102881
34. Wang, Y., et al. (2025). Impact of urban morphology on land surface temperature: A case study of the central Tokyo area, Japan. *City and Environment Interactions*, 100227. https://doi.org/10.1016/j.cacint.2025.100227
35. Ward, P. J., Daniell, J., Duncan, M., Dunne, A., Hananel, C., Hochrainer-Stigler, S., Tijssen, A., Torresan, S., et al. (2022). Invited perspectives: A research agenda towards disaster risk management pathways in multi-(hazard-)risk assessment. *Natural Hazards and Earth System Sciences*, 22, 1487–1497. https://doi.org/10.5194/nhess-22-1487-2022
36. Wong, N. H., Tan, C. L., Kolokotsa, D. D., & Takebayashi, H. (2021). Greenery as a mitigation and adaptation strategy to urban heat. *Nature Reviews Earth & Environment*, 2, 166–181. https://doi.org/10.1038/s43017-020-00129-5
37. Yager, R. R. (1988). On ordered weighted averaging aggregation operators in multicriteria decisionmaking. *IEEE Transactions on Systems, Man, and Cybernetics*, 18(1), 183–190. https://doi.org/10.1109/21.87068
38. Yu, Z., Yang, G., Zuo, S., Jørgensen, G., Koga, M., & Vejre, H. (2020). Critical review on the cooling effect of urban blue-green space: A threshold-size perspective. *Urban Forestry & Urban Greening*, 49, 126630. https://doi.org/10.1016/j.ufug.2020.126630
39. Zanaga, D., Van De Kerchove, R., Daems, D., De Keersmaecker, W., Brockmann, C., Kirches, G., Wevers, J., Cartus, O., Santoro, M., Fritz, S., Lesiv, M., Herold, M., Tsendbazar, N.-E., Xu, P., Ramoino, F., & Arino, O. (2022). *ESA WorldCover 10 m 2021 v200*. Zenodo. https://doi.org/10.5281/zenodo.7254221
40. Zhu, Y., Tian, D., & Yan, F. (2020). Effectiveness of entropy weight method in decision-making. *Mathematical Problems in Engineering*, 2020, 3564835. https://doi.org/10.1155/2020/3564835
41. Zölch, T., Henze, L., Keilholz, P., & Pauleit, S. (2017). Regulating urban surface runoff through nature-based solutions—An assessment at the micro-scale. *Environmental Research*, 157, 135–144. https://doi.org/10.1016/j.envres.2017.05.023
42. Zscheischler, J., Westra, S., van den Hurk, B. J. J. M., Seneviratne, S. I., Ward, P. J., Pitman, A., AghaKouchak, A., Bresch, D. N., Leonard, M., Wahl, T., & Zhang, X. (2018). Future climate risk from compound events. *Nature Climate Change*, 8, 469–477. https://doi.org/10.1038/s41558-018-0156-3
