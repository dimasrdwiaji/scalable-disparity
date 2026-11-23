"""End-to-end synthetic invariant tests for Stage 4 (Tickets 06 & 07)."""

import json
from pathlib import Path

import h3
import numpy as np
import pandas as pd
import pytest
import torch

from phys_living_index.analysis.disparity_metrics import (
    compute_gini_coefficient,
    compute_lorenz_curve,
    compute_palma_ratio,
)
from phys_living_index.models.ablation import run_bottleneck_ablation
from phys_living_index.pipeline.stage4 import (
    compute_stage4_composites,
    compute_stage4_inequality,
    run_stage4,
)

DOMAINS_4D = {
    "built_form": ["res_share_lt50", "res_nn_p25"],
    "micro_env": ["vegetation_ndvi", "dlst_local_ring_k5"],
}

DOMAINS_5D = {
    "built_form": ["res_share_lt50", "res_nn_p25", "ghs_res_share"],
    "micro_env": ["vegetation_ndvi", "dlst_local_ring_k5"],
}


def _synthetic_stage3_grid(k_radius: int = 3, seed: int = 42, extra_dim: bool = False) -> pd.DataFrame:
    """Builds a contiguous H3 cluster (k_radius=3 -> 37 hexes) with contrasting BF/ME pockets."""
    rng = np.random.default_rng(seed)
    center = h3.latlng_to_cell(-6.2, 106.8, 8)
    hexes = sorted(h3.grid_disk(center, k_radius))
    latlng = np.array([h3.cell_to_latlng(h) for h in hexes])
    n = len(hexes)

    # Split grid spatially: west pocket (cramped built form, cool canopy), east pocket (spacious, balanced)
    east = latlng[:, 1] >= np.median(latlng[:, 1])
    res_share_lt50 = np.where(east, 0.85, 0.25) + rng.normal(0.0, 0.03, n)
    res_nn_p25 = np.where(east, 0.85, 0.25) + rng.normal(0.0, 0.03, n)
    vegetation_ndvi = np.where(east, 0.80, 0.75) + rng.normal(0.0, 0.03, n)
    dlst_local_ring_k5 = np.where(east, 0.80, 0.30) + rng.normal(0.0, 0.03, n)

    data: dict[str, object] = {
        "res_share_lt50": np.clip(res_share_lt50, 0.05, 0.95),
        "res_nn_p25": np.clip(res_nn_p25, 0.05, 0.95),
        "vegetation_ndvi": np.clip(vegetation_ndvi, 0.05, 0.95),
        "dlst_local_ring_k5": np.clip(dlst_local_ring_k5, 0.05, 0.95),
        "residential_building_count": np.where(east, 40, 220),
        "is_modelled": np.ones(n, dtype=bool),
    }
    if extra_dim:
        data["ghs_res_share"] = np.clip(np.where(east, 0.80, 0.35) + rng.normal(0.0, 0.03, n), 0.05, 0.95)

    # Mark two outer cells unmodelled with NaN to ensure clean mask isolation
    df = pd.DataFrame(data, index=pd.Index(hexes, name="h3_index"))
    df.loc[hexes[0], "is_modelled"] = False
    df.loc[hexes[0], "dlst_local_ring_k5"] = np.nan
    df.loc[hexes[-1], "is_modelled"] = False
    df.loc[hexes[-1], "res_nn_p25"] = np.nan
    return df


def test_ticket06_analytical_inequality_and_mpi_penalty_invariants():
    # Zero inequality yields Gini = 0.0 exact and Palma = 0.25
    const = np.full(25, 0.4)
    assert compute_gini_coefficient(const) == pytest.approx(0.0, abs=1e-12)
    assert compute_palma_ratio(const) == pytest.approx(0.25, abs=1e-12)

    low_conc = np.linspace(0.4, 0.6, 40)
    high_conc = np.concatenate([np.full(36, 0.05), np.full(4, 0.95)])
    assert compute_gini_coefficient(high_conc) > compute_gini_coefficient(low_conc)
    assert compute_palma_ratio(high_conc) > compute_palma_ratio(low_conc)

    curve = compute_lorenz_curve(high_conc)
    assert curve["cum_unit_share"].iloc[0] == 0.0 and curve["cum_value_share"].iloc[0] == 0.0
    assert curve["cum_unit_share"].iloc[-1] == pytest.approx(1.0)
    assert curve["cum_value_share"].iloc[-1] == pytest.approx(1.0)

    # Balanced vs asymmetrical cross-domain deficits at identical arithmetic mean M_i
    scaled = pd.DataFrame({
        "res_share_lt50": [0.5, 0.2],   # deprivation: 0.5, 0.8
        "res_nn_p25": [0.5, 0.2],       # deprivation: 0.5, 0.8
        "vegetation_ndvi": [0.5, 0.8],  # deprivation: 0.5, 0.2
        "dlst_local_ring_k5": [0.5, 0.8],  # deprivation: 0.5, 0.2
    }, index=["balanced", "asymmetric"])
    comp = compute_stage4_composites(
        scaled, DOMAINS_4D["built_form"], DOMAINS_4D["micro_env"], positive_offset=1.0
    )
    assert comp.loc["balanced", "m_i"] == pytest.approx(comp.loc["asymmetric", "m_i"])
    assert (comp.loc["asymmetric", "mpi_plus"] - comp.loc["asymmetric", "m_i"]) > (
        comp.loc["balanced", "mpi_plus"] - comp.loc["balanced", "m_i"]
    )
    assert comp.loc["balanced", "mpi_penalty"] == pytest.approx(0.0)

    # Population-free inequality suite runs both unweighted and residential_building_count-weighted
    ineq = compute_stage4_inequality(scaled, comp, building_counts=np.array([10.0, 100.0]))
    assert "unweighted" in ineq and "building_count_weighted" in ineq
    assert set(ineq["unweighted"].keys()) == {
        "res_share_lt50",
        "res_nn_p25",
        "vegetation_ndvi",
        "dlst_local_ring_k5",
        "m_i",
        "mpi_plus",
    }


def test_run_stage4_validates_modelled_finite_coverage():
    df = _synthetic_stage3_grid(k_radius=2)
    # Introduce NaN inside an is_modelled=True row
    modelled_hex = df.index[df["is_modelled"]][0]
    df.loc[modelled_hex, "vegetation_ndvi"] = np.nan
    with pytest.raises(ValueError, match="Non-finite feature values"):
        run_stage4(df, feature_cols=DOMAINS_4D, epochs=5, lisa_permutations=19)


def test_ticket07_end_to_end_stage4_reproducibility_friction_and_baselines(tmp_path: Path):
    df = _synthetic_stage3_grid(k_radius=3, seed=123)

    res1 = run_stage4(
        df,
        feature_cols=DOMAINS_4D,
        output_dir=tmp_path / "run1",
        epochs=20,
        lisa_permutations=49,
        min_cluster_size=5,
        min_samples=2,
        seed=42,
    )
    res2 = run_stage4(
        df,
        feature_cols=DOMAINS_4D,
        output_dir=tmp_path / "run2",
        epochs=20,
        lisa_permutations=49,
        min_cluster_size=5,
        min_samples=2,
        seed=42,
    )

    cells1 = res1["cells"]
    cells2 = res2["cells"]
    edges1 = res1["edges"]
    mod = cells1["is_modelled"].astype(bool)

    # Zero NaN embeddings/frictions on all is_modelled cells, while unmodelled cells stay isolated
    for col in ("latent_z0", "latent_z1", "friction_total", "friction_built_form", "friction_micro_env", "m_i", "mpi_plus"):
        assert np.all(np.isfinite(cells1.loc[mod, col]))
        assert cells1.loc[~mod, col].isna().all()

    # Fixed-seed reproducibility across training, inference, and edge attention friction
    assert np.allclose(cells1.loc[mod, ["latent_z0", "latent_z1"]], cells2.loc[mod, ["latent_z0", "latent_z1"]])
    assert np.allclose(cells1.loc[mod, "friction_total"], cells2.loc[mod, "friction_total"])
    assert np.allclose(edges1["edge_friction"], res2["edges"]["edge_friction"])

    # Post-hoc domain friction reconciles cleanly with total node reconstruction error
    recon_sum = cells1.loc[mod, "friction_built_form"] + cells1.loc[mod, "friction_micro_env"]
    assert np.allclose(recon_sum, cells1.loc[mod, "friction_total"], atol=1e-6)

    # LISA and pairwise Euclidean baselines share the exact same k=1 modelled subgraph
    assert len(edges1) > 0
    assert {"u_hex", "v_hex", "edge_friction", "euclidean_diff", "lisa_is_boundary", "lisa_boundary_score"}.issubset(
        edges1.columns
    )
    assert np.all(np.isfinite(edges1["edge_friction"]))
    assert np.all(np.isfinite(edges1["euclidean_diff"]))
    assert np.all((edges1["edge_friction"] >= 0.0) & (edges1["edge_friction"] <= 1.0))

    # D=4 strictly skips d=3 ablation and never runs d=D
    assert [r["latent_dim"] for r in res1["ablation"]] == [2]

    # Persisted Stage 4 artifacts exist and parse cleanly
    assert set(res1["paths"].keys()) == {"hexagons", "edges", "inequality", "summary"}
    for p in res1["paths"].values():
        assert p.exists()
    ineq_json = json.loads(res1["paths"]["inequality"].read_text(encoding="utf-8"))
    assert ineq_json["unweighted"]["m_i"]["gini"] >= 0.0


def test_ticket07_conditional_d3_ablation_only_for_d_ge_5():
    df5 = _synthetic_stage3_grid(k_radius=3, seed=7, extra_dim=True)
    res5 = run_stage4(
        df5,
        feature_cols=DOMAINS_5D,
        epochs=15,
        lisa_permutations=19,
        min_cluster_size=5,
        min_samples=2,
        seed=7,
    )
    # D=5 runs d=2 and d=3, never d=D=5
    assert [r["latent_dim"] for r in res5["ablation"]] == [2, 3]
    for row in res5["ablation"]:
        assert np.isfinite(row["mse_recon"])
        assert np.isfinite(row["struct_loss"])

    # d == D explicitly forbidden in ablation helper
    x = torch.rand((20, 4))
    edge_index = torch.tensor([[0, 1], [1, 0]], dtype=torch.long)
    with pytest.raises(ValueError, match="d = D identity capacity is forbidden"):
        run_bottleneck_ablation(x, edge_index, latent_dims=[2, 4])
