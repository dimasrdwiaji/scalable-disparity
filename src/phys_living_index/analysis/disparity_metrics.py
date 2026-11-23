"""
Disparity metrics: Unweighted & weighted H3 Spatial Gini, Lorenz curve, Spatial Palma Ratio,
Local Moran's I (LISA), and pairwise Euclidean neighbor baselines.

Supports ADR 0005 equal-area H3 hexagonal inequality (unweighted over urban-masked cells,
with optional residential_building_count robustness weighting and zero population-grid usage),
plus classical spatial statistics defined on the identical k=1 H3 subgraph used by GAT-AE.
"""

from typing import Any

import numpy as np
import pandas as pd


def compute_lorenz_curve(
    values: np.ndarray,
    weights: np.ndarray | None = None,
) -> pd.DataFrame:
    """
    Computes sorted Lorenz curve coordinates starting at (0.0, 0.0) and ending at (1.0, 1.0).

    Parameters
    ----------
    values : np.ndarray
        Non-negative array of score values per spatial cell.
    weights : np.ndarray | None, optional
        Optional non-negative weights per cell (None uses equal unit weights).

    Returns
    -------
    pd.DataFrame
        Columns: `cum_unit_share`, `cum_value_share`, `sorted_value`, `sorted_weight`.
    """
    vals = np.asarray(values, dtype=np.float64)
    w = np.ones_like(vals, dtype=np.float64) if weights is None else np.asarray(weights, dtype=np.float64)

    valid = np.isfinite(vals) & np.isfinite(w) & (w > 0)
    vals = np.clip(vals[valid], 0.0, None)
    w = w[valid]

    if vals.size == 0:
        return pd.DataFrame({
            "cum_unit_share": [0.0, 1.0],
            "cum_value_share": [0.0, 1.0],
            "sorted_value": [0.0, 0.0],
            "sorted_weight": [0.0, 0.0],
        })

    order = np.argsort(vals, kind="mergesort")
    s_vals = vals[order]
    s_weights = w[order]

    cum_w = np.cumsum(s_weights)
    total_w = float(cum_w[-1])
    cum_v = np.cumsum(s_vals * s_weights)
    total_v = float(cum_v[-1])

    unit_shares = np.concatenate([[0.0], cum_w / total_w])
    if total_v <= 0.0:
        # Undefined/zero total value collapses to 0 until final unit or uniform diagonal
        val_shares = unit_shares.copy()
    else:
        val_shares = np.concatenate([[0.0], cum_v / total_v])

    return pd.DataFrame({
        "cum_unit_share": unit_shares,
        "cum_value_share": val_shares,
        "sorted_value": np.concatenate([[0.0], s_vals]),
        "sorted_weight": np.concatenate([[0.0], s_weights]),
    })


def compute_gini_coefficient(
    values: np.ndarray,
    weights: np.ndarray | None = None,
) -> float:
    """
    Computes the Gini coefficient across spatial units via exact Lorenz integration
    starting from (0.0, 0.0).

    Formula:
        G = 1 - 2 * integral_0^1 L(p) dp
    """
    vals = np.asarray(values, dtype=np.float64)
    w = np.ones_like(vals, dtype=np.float64) if weights is None else np.asarray(weights, dtype=np.float64)

    valid = np.isfinite(vals) & np.isfinite(w) & (w > 0)
    vals = np.clip(vals[valid], 0.0, None)
    w = w[valid]
    if vals.size == 0 or float(np.sum(vals * w)) <= 0.0:
        return 0.0

    lorenz = compute_lorenz_curve(vals, w)
    rel_x = lorenz["cum_unit_share"].to_numpy()
    rel_y = lorenz["cum_value_share"].to_numpy()

    if hasattr(np, "trapezoid"):
        lorenz_area = float(np.trapezoid(rel_y, rel_x))
    else:
        lorenz_area = float(np.trapz(rel_y, rel_x))  # noqa: NPY201

    gini = 1.0 - 2.0 * lorenz_area
    return float(np.clip(gini, 0.0, 1.0))


def compute_palma_ratio(
    values: np.ndarray,
    weights: np.ndarray | None = None,
) -> float:
    """
    Computes the Spatial Palma Ratio from the sorted Lorenz curve:
        Palma = (1 - L(0.90)) / L(0.40)
    where L(p) is linearly interpolated along cumulative unit/weight shares.
    """
    vals = np.asarray(values, dtype=np.float64)
    w = np.ones_like(vals, dtype=np.float64) if weights is None else np.asarray(weights, dtype=np.float64)

    valid = np.isfinite(vals) & np.isfinite(w) & (w > 0)
    vals = np.clip(vals[valid], 0.0, None)
    w = w[valid]
    if vals.size == 0 or float(np.sum(vals * w)) <= 0.0:
        return 0.0

    lorenz = compute_lorenz_curve(vals, w)
    x = lorenz["cum_unit_share"].to_numpy()
    y = lorenz["cum_value_share"].to_numpy()

    bottom_40_share = float(np.interp(0.40, x, y))
    top_10_share = float(1.0 - np.interp(0.90, x, y))

    if bottom_40_share <= 0.0:
        return float("inf") if top_10_share > 0.0 else 0.0

    return float(top_10_share / bottom_40_share)


def compute_focal_disparity_surface(
    h3_hexes: list[str],
    values: np.ndarray,
    k_ring: int = 3,
) -> tuple[np.ndarray, np.ndarray]:
    """
    Computes local focal Gini coefficient and Spatial Palma Ratio within a k-ring
    neighborhood on the H3 grid (e.g. k=3 is ~3.5 km).

    Parameters
    ----------
    h3_hexes : list[str]
        List of target H3 hex index strings.
    values : np.ndarray
        Array of feature or PLSI values of shape (N,).
    k_ring : int, default 3
        Neighborhood radius in H3 cells.

    Returns
    -------
    tuple[np.ndarray, np.ndarray]
        - focal_gini: Array of local Gini scores (N,).
        - focal_palma: Array of local Palma ratios (N,).
    """
    import h3

    hex_to_idx = {h: i for i, h in enumerate(h3_hexes)}
    n = len(h3_hexes)
    focal_gini = np.zeros(n, dtype=np.float32)
    focal_palma = np.zeros(n, dtype=np.float32)

    for i, hex_id in enumerate(h3_hexes):
        neighbors = h3.grid_disk(hex_id, k_ring)
        valid_indices = [hex_to_idx[nbr] for nbr in neighbors if nbr in hex_to_idx]
        if len(valid_indices) > 2:
            local_vals = values[valid_indices]
            focal_gini[i] = compute_gini_coefficient(local_vals)
            focal_palma[i] = compute_palma_ratio(local_vals)
        else:
            focal_gini[i] = 0.0
            focal_palma[i] = 0.0

    return focal_gini, focal_palma


def compute_bivariate_local_moran(
    x: np.ndarray,
    y: np.ndarray,
    edge_index: np.ndarray,
    permutations: int = 999,
    seed: int = 42,
) -> dict[str, np.ndarray]:
    """
    Computes Bivariate Local Moran's I (LISA) as a classical linear spatial baseline (REV-4).

    Identifies High-Low and Low-High spatial outlier boundaries between variable x and y.

    Parameters
    ----------
    x : np.ndarray
        Focal variable array of shape (N,).
    y : np.ndarray
        Neighbor context variable array of shape (N,).
    edge_index : np.ndarray
        Directed graph adjacency edges of shape (2, E).
    permutations : int, default 999
        Number of conditional permutations for pseudo p-values.
    seed : int, default 42
        Random seed for permutations.

    Returns
    -------
    dict[str, np.ndarray]
        - Is: Local Moran statistics (N,).
        - q: Quadrant category (1: HH, 2: LH, 3: LL, 4: HL).
        - p_sim: Empirical pseudo p-values (N,).
        - is_outlier: Boolean mask identifying HL and LH segregation border cells (p < 0.05).
    """
    from esda.moran import Moran_Local_BV

    w = _build_row_standardized_weights(len(x), edge_index)
    lm_bv = Moran_Local_BV(x, y, w, transformation="r", permutations=permutations, seed=seed)

    # Quadrant 2: Low-High (under-served next to affluent)
    # Quadrant 4: High-Low (affluent next to under-served)
    is_outlier = (lm_bv.p_sim < 0.05) & ((lm_bv.q == 2) | (lm_bv.q == 4))

    return {
        "Is": lm_bv.Is,
        "q": lm_bv.q,
        "p_sim": lm_bv.p_sim,
        "is_outlier": is_outlier,
    }


def _build_row_standardized_weights(n: int, edge_index: np.ndarray) -> Any:
    """Builds a row-standardized libpysal W object from an edge_index (2, E) array."""
    from libpysal.weights import W

    neighbors: dict[int, list[int]] = {i: [] for i in range(n)}
    if edge_index.size > 0:
        src, dst = edge_index[0], edge_index[1]
        for u, v in zip(src, dst):
            u_i, v_i = int(u), int(v)
            if u_i != v_i:
                neighbors[u_i].append(v_i)

    # Isolates receive a self-neighbor so libpysal W row standardization stays well-defined
    for i in range(n):
        if not neighbors[i]:
            neighbors[i] = [i]

    w = W(neighbors, silence_warnings=True)
    w.transform = "R"
    return w


def compute_univariate_local_moran(
    values: np.ndarray,
    edge_index: np.ndarray,
    permutations: int = 199,
    seed: int = 42,
    alpha: float = 0.05,
) -> dict[str, np.ndarray]:
    """
    Computes univariate Local Moran's I (LISA) on a scalar spatial surface over k=1 edges.

    Parameters
    ----------
    values : np.ndarray
        Target scalar array of shape (N,) on the modelled subgraph.
    edge_index : np.ndarray
        Directed adjacency edges of shape (2, E).
    permutations : int, default 199
        Conditional permutations for pseudo p-values.
    seed : int, default 42
        Random seed for reproducibility.
    alpha : float, default 0.05
        Significance threshold on `p_sim`.

    Returns
    -------
    dict[str, np.ndarray]
        `Is` (Local Moran statistic), `q` (1=HH, 2=LH, 3=LL, 4=HL),
        `p_sim`, `is_significant`, and `is_outlier` (significant LH or HL).
    """
    from esda.moran import Moran_Local

    vals = np.asarray(values, dtype=np.float64)
    if vals.size < 3 or np.allclose(np.nanstd(vals), 0.0):
        n = vals.size
        return {
            "Is": np.zeros(n, dtype=np.float64),
            "q": np.zeros(n, dtype=np.int64),
            "p_sim": np.ones(n, dtype=np.float64),
            "is_significant": np.zeros(n, dtype=bool),
            "is_outlier": np.zeros(n, dtype=bool),
        }

    w = _build_row_standardized_weights(len(vals), edge_index)
    lm = Moran_Local(vals, w, transformation="r", permutations=permutations, seed=seed)
    is_sig = lm.p_sim < alpha
    is_outlier = is_sig & ((lm.q == 2) | (lm.q == 4))
    return {
        "Is": np.asarray(lm.Is, dtype=np.float64),
        "q": np.asarray(lm.q, dtype=np.int64),
        "p_sim": np.asarray(lm.p_sim, dtype=np.float64),
        "is_significant": np.asarray(is_sig, dtype=bool),
        "is_outlier": np.asarray(is_outlier, dtype=bool),
    }


def compute_pairwise_euclidean_edges(
    x: np.ndarray,
    edge_index: np.ndarray,
) -> dict[str, np.ndarray]:
    """
    Computes pairwise Euclidean feature differences ||x_u - x_v||_2 along k=1 graph edges
    and aggregates per-node neighbor mean and max contrast.
    """
    arr = np.asarray(x, dtype=np.float64)
    n = arr.shape[0]
    if edge_index.size == 0 or edge_index.shape[1] == 0:
        return {
            "edge_euclidean_diff": np.empty(0, dtype=np.float64),
            "node_euclidean_mean": np.zeros(n, dtype=np.float64),
            "node_euclidean_max": np.zeros(n, dtype=np.float64),
        }

    src = np.asarray(edge_index[0], dtype=np.int64)
    dst = np.asarray(edge_index[1], dtype=np.int64)
    edge_diff = np.linalg.norm(arr[src] - arr[dst], axis=1)

    node_sum = np.zeros(n, dtype=np.float64)
    node_cnt = np.zeros(n, dtype=np.int64)
    node_max = np.zeros(n, dtype=np.float64)
    np.add.at(node_sum, src, edge_diff)
    np.add.at(node_cnt, src, 1)
    np.maximum.at(node_max, src, edge_diff)

    node_mean = np.divide(node_sum, node_cnt, out=np.zeros(n, dtype=np.float64), where=node_cnt > 0)
    return {
        "edge_euclidean_diff": edge_diff,
        "node_euclidean_mean": node_mean,
        "node_euclidean_max": node_max,
    }
