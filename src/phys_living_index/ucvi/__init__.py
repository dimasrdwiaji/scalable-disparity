"""Urban Climate Vulnerability Index (UCVI) package (ADR 0006)."""

from .. import data as _data_pkg  # noqa: F401 - ensures PROJ_LIB/PROJ_DATA sanitization before GeoPandas
from .data import (
    assemble_ucvi_features,
    assess_hex_resolution,
    compute_dist_coast_km,
    ensure_ucvi_hydro_impervious_layers,
    load_ucvi_config,
)

__all__ = [
    "assemble_ucvi_features",
    "assess_hex_resolution",
    "compute_dist_coast_km",
    "ensure_ucvi_hydro_impervious_layers",
    "load_ucvi_config",
]
