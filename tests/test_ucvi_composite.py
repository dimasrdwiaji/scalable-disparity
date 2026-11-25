"""
Offline seam tests for Ticket 02 (`ucvi_composite`):
- Exact empirical percentile-rank MPI normalization (mean == 100.0, std == 10.0)
- Strict non-compensatory MPI+ penalty (MPI+ > M on imbalanced pillars, MPI+ == M when equal)
- Full hierarchical IPCC AR6 composite (H, E, V -> UCVI) on modelled cells only
- Deterministic sensitivity suite (winsorized min-max, Arithmetic, Geometric, OWA, Dirichlet MC)
- H3 Res-8 vs. Res-7 parent composite roll-up rank stability
"""

from pathlib import Path

import h3
import numpy as np
import pandas as pd
import pytest

from phys_living_index.ucvi.composite import (
    compute_mpi_plus,
    compute_ucvi_composite,
    normalize_percentile_mpi,
    run_composite_sensitivity,
)
from phys_living_index.ucvi.data import load_ucvi_config

REPO_ROOT = Path(__file__).resolve().parents[1]


def _synthetic_ucvi_table() -> pd.DataFrame:
    """28 synthetic H3 Res-8 cells across 4 adjacent Res-7 parents with clear risk gradient."""
    c0 = h3.latlng_to_cell(-6.18, 106.82, 7)
    r7_parents = sorted(list(h3.grid_disk(c0, 1)))[:4]
    cells = sorted([c for p in r7_parents for c in h3.cell_to_children(p, 8)])
    n = len(cells)
    rng = np.random.default_rng(123)
    grad = np.linspace(0.0, 1.0, n)

    df = pd.DataFrame(
        {
            "lst_k": 305.0 + 12.0 * grad + rng.normal(0, 0.4, n),
            "dlst_local_ring_k5": -2.0 + 4.5 * grad + rng.normal(0, 0.3, n),
            "jrc_water_occurrence": np.clip(0.25 * grad + rng.normal(0, 0.02, n), 0.0, 1.0),
            "hand_mean_m": 20.0 - 18.0 * grad + rng.normal(0, 0.5, n),
            "lecz_share_lt5m": np.clip(grad**2, 0.0, 1.0),
            "wc_impervious_share": np.clip(0.15 + 0.75 * grad, 0.0, 1.0),
            "pm25": 22.0 + 20.0 * grad,
            "res_building_density_km2": 200.0 + 3000.0 * grad,
            "smod_code": np.where(grad > 0.4, 30, 22),
            "res_share_lt50": np.clip(0.15 + 0.65 * grad, 0.0, 1.0),
            "res_nn_p25": 14.0 - 9.0 * grad,
            "ndvi": 0.60 - 0.48 * grad,
            "residential_building_count": (150 + 2000 * grad).astype(int),
            "is_urban_built_up": [True] * (n - 2) + [False, False],
            "is_modelled": [True] * (n - 2) + [False, False],
        },
        index=pd.Index(cells, name="h3_index"),
    )
    return df


def test_normalize_percentile_mpi_exact_mean_std_and_polarity():
    raw = pd.Series([10.0, 20.0, 30.0, 40.0, 500.0], index=list("abcde"))

    hi_worse = normalize_percentile_mpi(raw, higher_is_worse=True)
    lo_worse = normalize_percentile_mpi(raw, higher_is_worse=False)

    assert float(hi_worse.mean()) == pytest.approx(100.0, abs=1e-9)
    assert float(hi_worse.std(ddof=0)) == pytest.approx(10.0, abs=1e-9)
    assert float(lo_worse.mean()) == pytest.approx(100.0, abs=1e-9)
    assert float(lo_worse.std(ddof=0)) == pytest.approx(10.0, abs=1e-9)
    # Strict monotonic polarity and outlier resistance (500 behaves as rank 5, not 10x step)
    assert hi_worse["e"] > hi_worse["d"] > hi_worse["a"]
    assert lo_worse["a"] > lo_worse["d"] > lo_worse["e"]
    assert hi_worse["e"] == pytest.approx(lo_worse["a"], abs=1e-9)


def test_compute_mpi_plus_exact_non_compensatory_penalty():
    df = pd.DataFrame(
        {
            "H": [100.0, 120.0, 100.0],
            "E": [100.0, 80.0, 110.0],
            "V": [100.0, 100.0, 90.0],
        },
        index=["balanced", "extreme_imbalance", "moderate_imbalance"],
    )

    mpi = compute_mpi_plus(df, ["H", "E", "V"])

    # Identical mean = 100 for all three rows, but different variances
    assert mpi["balanced"] == pytest.approx(100.0, abs=1e-9)
    # Row 2: M = 100, S = sqrt((400 + 400 + 0)/3) = sqrt(800/3), MPI+ = 100 + (800/3)/100 = 102.6667
    assert mpi["extreme_imbalance"] == pytest.approx(100.0 + (800.0 / 3.0) / 100.0, abs=1e-6)
    assert mpi["extreme_imbalance"] > mpi["moderate_imbalance"] > mpi["balanced"]


def test_compute_ucvi_composite_and_sensitivity_suite_deterministic():
    cfg = load_ucvi_config(REPO_ROOT / "configs" / "ucvi.yaml")
    df = _synthetic_ucvi_table()

    scored = compute_ucvi_composite(df, cfg)
    mod = scored[scored["is_modelled"]]
    non_mod = scored[~scored["is_modelled"]]

    for col in ("ucvi_hazard", "ucvi_exposure", "ucvi_vulnerability", "ucvi_score", "ucvi_pct"):
        assert np.isfinite(mod[col]).all()
        assert non_mod[col].isna().all()

    # Non-compensatory property: ucvi_score >= ucvi_mean everywhere
    assert (mod["ucvi_score"] >= mod["ucvi_mean"] - 1e-9).all()
    assert (mod["ucvi_penalty"] >= -1e-9).all()

    sens_1 = run_composite_sensitivity(scored, cfg, seed=42, dirichlet_draws=50)
    sens_2 = run_composite_sensitivity(scored, cfg, seed=42, dirichlet_draws=50)
    assert sens_1 == sens_2

    methods = sens_1["alternative_methods"]
    for key in ("winsorized_minmax_mpi", "arithmetic_mean", "geometric_mean", "owa_risk_averse", "owa_risk_neutral"):
        assert -1.0 <= methods[key]["spearman_rho"] <= 1.0
        assert 0.0 <= methods[key]["top10_jaccard"] <= 1.0

    assert sens_1["dirichlet_mc"]["draws"] == 50
    assert sens_1["dirichlet_mc"]["spearman_rho_median"] > 0.90
    assert -1.0 <= sens_1["res8_vs_res7"]["spearman_rho"] <= 1.0
    assert "cooccurrence" in sens_1
