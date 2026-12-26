"""Urban Climate Vulnerability Index (UCVI) package (ADR 0006 & ADR 0007)."""

from .. import data as _data_pkg  # noqa: F401 - ensures PROJ_LIB/PROJ_DATA sanitization before GeoPandas
from .composite import (
    compute_mpi_plus,
    compute_ucvi_composite,
    generate_interior_simplex_weights,
    normalize_percentile_mpi,
    run_composite_sensitivity,
)
from .data import (
    apply_strict_admin_clip,
    assemble_ucvi_features,
    assess_hex_resolution,
    compute_dist_coast_km,
    ensure_ucvi_hydro_impervious_layers,
    load_ucvi_config,
)
from .diagnostics import (
    LOO_INTERPRETATION_TAG,
    assign_hotspot_typologies,
    compute_leave_one_out_influence,
    compute_pillar_overlap_summary,
    compute_simplex_priority_persistence,
    run_diagnostics_pipeline,
    summarize_by_municipality,
)
from .justice import (
    assign_municipalities,
    build_h3_k1_edge_index,
    compute_cliffs_delta,
    compute_hexagonal_inequality,
    run_climate_justice_audit,
)
from .spatial_lags import (
    SpatialBlockFold,
    assert_no_raw_coordinates,
    build_spatial_lag_features,
    municipality_spatial_block_cv,
    summarize_spatial_block_cv,
)
from .validation import (
    aggregate_bpbd_flood_to_h3,
    assert_no_inarisk_layers,
    audit_observed_floods_by_settlement,
    build_gfd_flood_layer,
    fetch_bpbd_dki_flood_geojson,
    load_or_build_bpbd_flood,
    load_or_build_gfd_flood,
    run_flood_validation_pipeline,
    validate_flood_hazard,
)

__all__ = [
    "LOO_INTERPRETATION_TAG",
    "SpatialBlockFold",
    "aggregate_bpbd_flood_to_h3",
    "apply_strict_admin_clip",
    "assemble_ucvi_features",
    "assert_no_inarisk_layers",
    "assert_no_raw_coordinates",
    "assess_hex_resolution",
    "assign_hotspot_typologies",
    "assign_municipalities",
    "audit_observed_floods_by_settlement",
    "build_gfd_flood_layer",
    "build_h3_k1_edge_index",
    "build_spatial_lag_features",
    "compute_cliffs_delta",
    "compute_dist_coast_km",
    "compute_hexagonal_inequality",
    "compute_leave_one_out_influence",
    "compute_mpi_plus",
    "compute_pillar_overlap_summary",
    "compute_simplex_priority_persistence",
    "compute_ucvi_composite",
    "ensure_ucvi_hydro_impervious_layers",
    "fetch_bpbd_dki_flood_geojson",
    "generate_interior_simplex_weights",
    "load_or_build_bpbd_flood",
    "load_or_build_gfd_flood",
    "load_ucvi_config",
    "municipality_spatial_block_cv",
    "normalize_percentile_mpi",
    "run_climate_justice_audit",
    "run_composite_sensitivity",
    "run_diagnostics_pipeline",
    "run_flood_validation_pipeline",
    "summarize_by_municipality",
    "summarize_spatial_block_cv",
    "validate_flood_hazard",
]
