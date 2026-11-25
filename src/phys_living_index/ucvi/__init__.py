"""Urban Climate Vulnerability Index (UCVI) package (ADR 0006)."""

from .. import data as _data_pkg  # noqa: F401 - ensures PROJ_LIB/PROJ_DATA sanitization before GeoPandas
from .composite import (
    compute_mpi_plus,
    compute_ucvi_composite,
    normalize_percentile_mpi,
    run_composite_sensitivity,
)
from .data import (
    assemble_ucvi_features,
    assess_hex_resolution,
    compute_dist_coast_km,
    ensure_ucvi_hydro_impervious_layers,
    load_ucvi_config,
)
from .justice import (
    assign_municipalities,
    build_h3_k1_edge_index,
    compute_cliffs_delta,
    compute_hexagonal_inequality,
    run_climate_justice_audit,
)

__all__ = [
    "assemble_ucvi_features",
    "assess_hex_resolution",
    "assign_municipalities",
    "build_h3_k1_edge_index",
    "compute_cliffs_delta",
    "compute_dist_coast_km",
    "compute_hexagonal_inequality",
    "compute_mpi_plus",
    "compute_ucvi_composite",
    "ensure_ucvi_hydro_impervious_layers",
    "load_ucvi_config",
    "normalize_percentile_mpi",
    "run_climate_justice_audit",
    "run_composite_sensitivity",
]
