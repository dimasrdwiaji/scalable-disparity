"""
Colorblind-Safe ~150 DPI Data Maps & Ternary Simplex Plots for UCVI Phase 1 (ADR 0007, Ticket 07):
Generates Figures 3-6 strictly from Stage D's frozen outputs under `reports/figures/` (zero conceptual
cartoons; never modifies `latex/`):
  - Figure 3 (`fig3_pillars_and_ucvi.png`): 2x2 map of Environmental Hazard (H), Residential Exposure (E),
    Morphology & Green Buffering (V), and Composite UCVI across the 7,719 strictly clipped tiles.
  - Figure 4 (`fig4_typologies_and_persistence.png`): 37-weight priority persistence map, deterministic
    top-10% hotspot typologies, and compact municipal persistence breakdown bar chart.
  - Figure 5 (`fig5_weight_simplex_ternary.png`): 2x2 ternary simplex plots across all 37 interior weight
    triples (10-80%, step 10%, plus exact equal 1/3) showing rank/top-10% Jaccard stability and
    DKI Pergub 90 / Karawang KOTAKU Cliff's delta stability.
  - Figure 6 (`fig6_dki_flood_regimes.png`): Paired Mainland DKI Jakarta map contrasting satellite GFD
    250 m floods vs. BPBD 2021-2024 flood logs (highlighting chronic >=5 flood-days) overlaid with Pergub 90.

All maps project strictly in metric CRS `EPSG:32748` (UTM Zone 48S).
"""

from __future__ import annotations

import argparse
import logging
from collections.abc import Sequence
from pathlib import Path

import geopandas as gpd
import h3
import matplotlib

matplotlib.use("Agg")

import matplotlib.colors as mcolors
import matplotlib.patches as mpatches
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.gridspec import GridSpec
from shapely.geometry import Polygon

from ..ucvi.justice import MAINLAND_DKI_NAMES, MUNICIPALITY_GROUP_MAP

logger = logging.getLogger(__name__)

UTM_CRS = "EPSG:32748"
DEFAULT_DPI = 150

MUNI_DISPLAY: dict[str, str] = {
    "dki_jakarta": "DKI Jakarta",
    "depok": "Depok",
    "bekasi": "Bekasi",
    "tangerang": "Tangerang",
    "bogor": "Bogor",
    "karawang": "Karawang",
}

STUDY_GROUPS = frozenset({"dki_jakarta", "tangerang", "bekasi", "depok", "bogor", "karawang"})

# Okabe-Ito / ColorBrewer colorblind-safe palettes
PERSISTENCE_COLORS: dict[str, str] = {
    "always_top10": "#b2182b",       # Deep crimson (37/37 no-regrets)
    "mostly_top10": "#ef8a62",       # Warm coral (28-36/37)
    "priority_sensitive": "#4393c3", # Medium sky blue (1-27/37)
    "never_top10": "#e4e6ea",        # Soft neutral gray (0/37)
}

TYPOLOGY_COLORS: dict[str, str] = {
    "Multi-Hazard Compound Core": "#b2182b",
    "Multi-Hazard (Non-Core)": "#e69f00",
    "Dense Core (0-1 Top Hazard)": "#7570b3",
    "Morphology-and-Green-Deficit-Led": "#009e73",
    "Exposure-Led": "#0072b2",
    "Heat-Led": "#d55e00",
    "Flood-and-Runoff-Led": "#56b4e9",
    "Air-Quality-Led": "#cc79a7",
}


def _configure_matplotlib() -> None:
    plt.rcParams.update(
        {
            "font.family": "DejaVu Sans",
            "font.size": 8.5,
            "axes.titlesize": 9.5,
            "axes.titleweight": "bold",
            "axes.labelsize": 8.5,
            "xtick.labelsize": 7.5,
            "ytick.labelsize": 7.5,
            "legend.fontsize": 7.5,
            "figure.facecolor": "white",
            "axes.facecolor": "#f7f8fa",
            "savefig.facecolor": "white",
        }
    )


def _build_hex_gdf(df: pd.DataFrame, crs: str = UTM_CRS) -> gpd.GeoDataFrame:
    """Builds a projected H3 polygon GeoDataFrame strictly in metric `crs`."""
    cells = [str(c) for c in df.index]
    polys = [Polygon([(lng, lat) for lat, lng in h3.cell_to_boundary(c)]) for c in cells]
    gdf = gpd.GeoDataFrame(df.copy(), geometry=polys, crs="EPSG:4326").to_crs(crs)
    return gdf


def _load_study_admin(admin_geojson: str | Path, crs: str = UTM_CRS) -> tuple[gpd.GeoDataFrame, gpd.GeoDataFrame]:
    """Loads the 14 study-area admin units and dissolved 6 municipality groups in metric `crs`."""
    adm = gpd.read_file(admin_geojson).to_crs(crs)
    adm["municipality_group"] = adm["clean_name"].map(MUNICIPALITY_GROUP_MAP)
    study_adm = adm[adm["municipality_group"].notna()].copy()
    study_adm["geometry"] = study_adm.geometry.make_valid()
    muni_groups = study_adm.dissolve(by="municipality_group", as_index=False)
    return study_adm, muni_groups


def _add_scale_bar(ax: plt.Axes, length_km: float = 20.0, loc: tuple[float, float] = (0.04, 0.05)) -> None:
    """Draws a crisp metric scale bar on a projected EPSG:32748 map axis."""
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    bar_x = x0 + loc[0] * (x1 - x0)
    bar_y = y0 + loc[1] * (y1 - y0)
    bar_len = length_km * 1000.0
    ax.plot([bar_x, bar_x + bar_len], [bar_y, bar_y], color="#222222", lw=2.2, solid_capstyle="butt", zorder=10)
    tick_h = 0.012 * (y1 - y0)
    ax.plot([bar_x, bar_x], [bar_y - tick_h, bar_y + tick_h], color="#222222", lw=1.2, zorder=10)
    ax.plot(
        [bar_x + bar_len, bar_x + bar_len],
        [bar_y - tick_h, bar_y + tick_h],
        color="#222222",
        lw=1.2,
        zorder=10,
    )
    ax.text(
        bar_x + 0.5 * bar_len,
        bar_y + 1.8 * tick_h,
        f"{int(length_km)} km",
        ha="center",
        va="bottom",
        fontsize=7.2,
        fontweight="bold",
        color="#222222",
        bbox={"boxstyle": "round,pad=0.12", "fc": "white", "ec": "none", "alpha": 0.78},
        zorder=10,
    )


def _add_north_arrow(ax: plt.Axes, loc: tuple[float, float] = (0.94, 0.90)) -> None:
    """Adds a compact, non-intrusive north arrow with 'N' cleanly above the arrow tip."""
    ax.annotate(
        "",
        xy=(loc[0], loc[1]),
        xytext=(loc[0], loc[1] - 0.065),
        xycoords="axes fraction",
        textcoords="axes fraction",
        arrowprops={"arrowstyle": "-|>", "lw": 1.3, "color": "#222222"},
        zorder=10,
    )
    ax.text(
        loc[0],
        loc[1] + 0.015,
        "N",
        transform=ax.transAxes,
        ha="center",
        va="bottom",
        fontsize=7.6,
        fontweight="bold",
        color="#222222",
        zorder=10,
    )


def _label_municipalities(ax: plt.Axes, muni_groups: gpd.GeoDataFrame, fontsize: float = 6.8) -> None:
    """Places compact, offset-tuned municipality labels avoiding overlap around DKI/Depok."""
    offsets_m: dict[str, tuple[float, float]] = {
        "dki_jakarta": (0.0, 5500.0),
        "depok": (0.0, -3500.0),
        "tangerang": (-6000.0, 0.0),
        "bekasi": (4500.0, 4500.0),
        "bogor": (-4000.0, -5500.0),
        "karawang": (3000.0, 2000.0),
    }
    for _, row in muni_groups.iterrows():
        key = str(row["municipality_group"])
        pt = row.geometry.representative_point()
        dx, dy = offsets_m.get(key, (0.0, 0.0))
        ax.text(
            pt.x + dx,
            pt.y + dy,
            MUNI_DISPLAY.get(key, key),
            ha="center",
            va="center",
            fontsize=fontsize,
            fontweight="bold",
            color="#1f242b",
            bbox={"boxstyle": "round,pad=0.16", "fc": "white", "ec": "#cccccc", "lw": 0.4, "alpha": 0.82},
            zorder=9,
        )


def _style_map_axis(ax: plt.Axes, bounds: tuple[float, float, float, float], pad_frac: float = 0.03) -> None:
    minx, miny, maxx, maxy = bounds
    dx = (maxx - minx) * pad_frac
    dy = (maxy - miny) * pad_frac
    ax.set_xlim(minx - dx, maxx + dx)
    ax.set_ylim(miny - dy, maxy + dy)
    ax.set_aspect("equal")
    ax.set_xticks([])
    ax.set_yticks([])
    ax.set_xlabel("")
    ax.set_ylabel("")
    for spine in ax.spines.values():
        spine.set_edgecolor("#b8bec7")
        spine.set_linewidth(0.7)


# -----------------------------------------------------------------------------
# Figure 3: 3 Pillars (H, E, V) + Composite UCVI (2x2 map)
# -----------------------------------------------------------------------------


def _plot_dropped_tiles(ax: plt.Axes, hex_dropped: gpd.GeoDataFrame | None, *, zorder: int = 3) -> int:
    """Renders dropped in-area cloud-gap/incomplete urban tiles as hatched slate ('Missing data — not safe')."""
    if hex_dropped is None or hex_dropped.empty:
        return 0
    hex_dropped.plot(
        ax=ax,
        facecolor="#cfd6de",
        edgecolor="#52606d",
        hatch="////",
        linewidth=0.22,
        zorder=zorder,
    )
    return int(len(hex_dropped))


def render_fig3_pillars_and_ucvi(
    hex_mod: gpd.GeoDataFrame,
    muni_groups: gpd.GeoDataFrame,
    out_path: Path,
    *,
    hex_dropped: gpd.GeoDataFrame | None = None,
    dpi: int = DEFAULT_DPI,
) -> Path:
    """Renders 2x2 colorblind-safe map of H, E, V, and Composite UCVI across 7,719 clipped tiles."""
    _configure_matplotlib()
    fig, axes = plt.subplots(2, 2, figsize=(11.5, 8.4), constrained_layout=False)
    try:
        fig.subplots_adjust(left=0.02, right=0.90, top=0.90, bottom=0.07, wspace=0.06, hspace=0.12)

        panels = [
            ("ucvi_hazard", "(a) Environmental Hazard (H)"),
            ("ucvi_exposure", "(b) Residential Exposure (E)"),
            ("ucvi_vulnerability", "(c) Morphology & Green Buffering (V)"),
            ("ucvi_score", "(d) Composite UCVI (MPI+)"),
        ]
        all_vals = np.concatenate([hex_mod[c].dropna().to_numpy(dtype=float) for c, _ in panels])
        vmin = float(np.floor(np.percentile(all_vals, 2)))
        vmax = float(np.ceil(np.percentile(all_vals, 98)))
        cmap = plt.get_cmap("YlOrRd")
        norm = mcolors.Normalize(vmin=vmin, vmax=vmax)

        bounds = tuple(muni_groups.total_bounds)
        n_dropped = 0

        for idx, (ax, (col, title)) in enumerate(zip(axes.ravel(), panels, strict=True)):
            muni_groups.plot(ax=ax, facecolor="#eef0f3", edgecolor="#707882", linewidth=0.75, zorder=1)
            hex_mod.plot(
                ax=ax,
                column=col,
                cmap=cmap,
                norm=norm,
                linewidth=0.0,
                edgecolor="none",
                zorder=2,
            )
            n_dropped = _plot_dropped_tiles(ax, hex_dropped, zorder=3)
            muni_groups.boundary.plot(ax=ax, color="#2f353d", linewidth=0.75, zorder=4)
            _style_map_axis(ax, bounds)
            ax.set_title(title, pad=5)
            if idx == 0:
                _add_north_arrow(ax)
                _label_municipalities(ax, muni_groups, fontsize=6.6)
            if idx == 3:
                _add_scale_bar(ax, length_km=20.0, loc=(0.04, 0.08))

        cax = fig.add_axes([0.92, 0.18, 0.018, 0.64])
        sm = plt.cm.ScalarMappable(cmap=cmap, norm=norm)
        sm.set_array([])
        cbar = fig.colorbar(sm, cax=cax, extend="both")
        cbar.set_label("MPI+ Score (100 = Regional Mean; Higher = Worse)", fontsize=8.5, labelpad=8)

        if n_dropped > 0:
            gap_patch = mpatches.Patch(
                facecolor="#cfd6de",
                edgecolor="#52606d",
                hatch="////",
                lw=0.6,
                label=f"Missing data — not safe (n={n_dropped:,} in-area tiles dropped, mainly dry-season coastal cloud gaps)",
            )
            fig.legend(
                handles=[gap_patch],
                loc="lower center",
                bbox_to_anchor=(0.46, 0.012),
                frameon=True,
                facecolor="white",
                edgecolor="#cccccc",
                fontsize=7.6,
            )

        fig.suptitle(
            f"Three Pillars and Composite Urban Climate Vulnerability Index (n = {len(hex_mod):,} Urban Tiles)",
            fontsize=11.0,
            fontweight="bold",
            y=0.975,
        )
        fig.text(
            0.46,
            0.935,
            "First-stage physical screening only (excludes household adaptive capacity and land subsidence); hatched tiles mark missing satellite data.",
            ha="center",
            fontsize=8.0,
            color="#4a515a",
        )
        out_path.parent.mkdir(parents=True, exist_ok=True)
        fig.savefig(out_path, dpi=dpi)
    finally:
        plt.close(fig)
    logger.info("Rendered Figure 3 -> %s", out_path)
    return out_path


# -----------------------------------------------------------------------------
# Figure 4: 37-Weight Priority Persistence, Hotspot Typologies & Municipal Bar
# -----------------------------------------------------------------------------


def render_fig4_typologies_and_persistence(
    hex_mod: gpd.GeoDataFrame,
    muni_groups: gpd.GeoDataFrame,
    out_path: Path,
    *,
    hex_dropped: gpd.GeoDataFrame | None = None,
    dpi: int = DEFAULT_DPI,
) -> Path:
    """Renders 37-weight priority persistence map, top-10% deterministic typologies, and municipal bar."""
    _configure_matplotlib()
    fig = plt.figure(figsize=(12.6, 9.4))
    gs_top = GridSpec(1, 2, figure=fig, left=0.03, right=0.97, top=0.91, bottom=0.45, wspace=0.06)
    gs_bot = GridSpec(1, 1, figure=fig, left=0.17, right=0.97, top=0.30, bottom=0.07)

    ax_pers = fig.add_subplot(gs_top[0, 0])
    ax_typ = fig.add_subplot(gs_top[0, 1])
    ax_bar = fig.add_subplot(gs_bot[0, 0])

    bounds = tuple(muni_groups.total_bounds)

    # Panel (a): 37-Weight Priority Persistence
    muni_groups.plot(ax=ax_pers, facecolor="#f1f2f5", edgecolor="#808892", linewidth=0.7, zorder=1)
    draw_order = ["never_top10", "priority_sensitive", "mostly_top10", "always_top10"]
    pers_labels = {
        "always_top10": f"Always Top 10% (37/37; n={int((hex_mod['pillar_priority_status'] == 'always_top10').sum()):,})",
        "mostly_top10": f"Mostly Top 10% (28-36/37; n={int((hex_mod['pillar_priority_status'] == 'mostly_top10').sum()):,})",
        "priority_sensitive": f"Priority-Sensitive (1-27/37; n={int((hex_mod['pillar_priority_status'] == 'priority_sensitive').sum()):,})",
        "never_top10": f"Never Top 10% (0/37; n={int((hex_mod['pillar_priority_status'] == 'never_top10').sum()):,})",
    }
    for z, status in enumerate(draw_order, start=2):
        sub = hex_mod[hex_mod["pillar_priority_status"] == status]
        if not sub.empty:
            sub.plot(ax=ax_pers, color=PERSISTENCE_COLORS[status], linewidth=0.0, zorder=z)
    n_drop_a = _plot_dropped_tiles(ax_pers, hex_dropped, zorder=6)
    muni_groups.boundary.plot(ax=ax_pers, color="#2f353d", linewidth=0.75, zorder=7)
    _style_map_axis(ax_pers, bounds)
    _add_north_arrow(ax_pers)
    _add_scale_bar(ax_pers, length_km=20.0, loc=(0.04, 0.08))
    _label_municipalities(ax_pers, muni_groups, fontsize=6.4)
    ax_pers.set_title("(a) 37-Weight Pillar Priority Persistence (10-80%)", pad=6)
    handles_a = [
        mpatches.Patch(facecolor=PERSISTENCE_COLORS[k], edgecolor="#555555", lw=0.4, label=pers_labels[k])
        for k in ["always_top10", "mostly_top10", "priority_sensitive", "never_top10"]
    ]
    if n_drop_a > 0:
        handles_a.append(
            mpatches.Patch(
                facecolor="#cfd6de",
                edgecolor="#52606d",
                hatch="////",
                lw=0.4,
                label=f"Missing data — not safe (n={n_drop_a:,})",
            )
        )
    ax_pers.legend(
        handles=handles_a,
        loc="upper center",
        bbox_to_anchor=(0.5, -0.02),
        ncol=2,
        frameon=True,
        facecolor="white",
        framealpha=1.0,
        edgecolor="#cccccc",
        fontsize=6.7,
    )

    # Panel (b): Deterministic Hotspot Typologies (Top 10% highlighted over muted study area)
    muni_groups.plot(ax=ax_typ, facecolor="#f1f2f5", edgecolor="#808892", linewidth=0.7, zorder=1)
    q90 = float(hex_mod["ucvi_score"].quantile(0.90))
    non_top = hex_mod[hex_mod["ucvi_score"] < q90]
    top_hex = hex_mod[hex_mod["ucvi_score"] >= q90]
    if not non_top.empty:
        non_top.plot(ax=ax_typ, color="#e4e6ea", linewidth=0.0, zorder=2)

    typ_counts = top_hex["hotspot_typology"].value_counts()
    handles_b = []
    for z, (typ_name, cnt) in enumerate(typ_counts.items(), start=3):
        color = TYPOLOGY_COLORS.get(str(typ_name), "#666666")
        sub = top_hex[top_hex["hotspot_typology"] == typ_name]
        sub.plot(ax=ax_typ, color=color, linewidth=0.0, zorder=z)
        short_lbl = str(typ_name).replace("Morphology-and-Green-Deficit-Led", "Morphology & Green Deficit-Led")
        handles_b.append(
            mpatches.Patch(facecolor=color, edgecolor="#555555", lw=0.4, label=f"{short_lbl} (n={int(cnt):,})")
        )
    handles_b.append(mpatches.Patch(facecolor="#e4e6ea", edgecolor="#888888", lw=0.4, label="Other 90% urban tiles"))
    n_drop_b = _plot_dropped_tiles(ax_typ, hex_dropped, zorder=8)
    if n_drop_b > 0:
        handles_b.append(
            mpatches.Patch(
                facecolor="#cfd6de",
                edgecolor="#52606d",
                hatch="////",
                lw=0.4,
                label=f"Missing data — not safe (n={n_drop_b:,})",
            )
        )
    muni_groups.boundary.plot(ax=ax_typ, color="#2f353d", linewidth=0.75, zorder=9)
    _style_map_axis(ax_typ, bounds)
    ax_typ.set_title(f"(b) Deterministic Hotspot Profiles (Baseline Top 10%, n={len(top_hex):,})", pad=6)
    ax_typ.legend(
        handles=handles_b,
        loc="upper center",
        bbox_to_anchor=(0.5, -0.02),
        ncol=2,
        frameon=True,
        facecolor="white",
        framealpha=1.0,
        edgecolor="#cccccc",
        fontsize=6.5,
    )

    # Panel (c): Compact Horizontal Stacked Bar of Priority Persistence by Municipality
    muni_order = ["dki_jakarta", "bekasi", "tangerang", "depok", "bogor", "karawang"]
    present_munis = [m for m in muni_order if m in set(hex_mod["municipality_group"].dropna())]
    bar_rows = []
    for m in present_munis:
        sub = hex_mod[hex_mod["municipality_group"] == m]
        bar_rows.append(
            {
                "label": f"{MUNI_DISPLAY.get(m, m)} (n={len(sub):,})",
                "always": int((sub["pillar_priority_status"] == "always_top10").sum()),
                "mostly": int((sub["pillar_priority_status"] == "mostly_top10").sum()),
                "sensitive": int((sub["pillar_priority_status"] == "priority_sensitive").sum()),
            }
        )
    bar_df = pd.DataFrame(bar_rows).iloc[::-1]
    y_pos = np.arange(len(bar_df))

    ax_bar.set_facecolor("white")
    b1 = ax_bar.barh(y_pos, bar_df["always"], color=PERSISTENCE_COLORS["always_top10"], label="Always Top 10% (37/37)")
    b2 = ax_bar.barh(
        y_pos,
        bar_df["mostly"],
        left=bar_df["always"],
        color=PERSISTENCE_COLORS["mostly_top10"],
        label="Mostly Top 10% (28-36/37)",
    )
    b3 = ax_bar.barh(
        y_pos,
        bar_df["sensitive"],
        left=bar_df["always"] + bar_df["mostly"],
        color=PERSISTENCE_COLORS["priority_sensitive"],
        label="Priority-Sensitive (1-27/37)",
    )
    del b1, b2, b3

    totals = (bar_df["always"] + bar_df["mostly"] + bar_df["sensitive"]).to_numpy()
    max_tot = max(float(totals.max()), 1.0)
    for yp, (_, row) in zip(y_pos, bar_df.iterrows(), strict=True):
        tot = int(row["always"] + row["mostly"] + row["sensitive"])
        ax_bar.text(
            tot + 0.012 * max_tot,
            yp,
            f"Always: {int(row['always'])} | Mostly: {int(row['mostly'])} | Sensitive: {int(row['sensitive'])}",
            va="center",
            ha="left",
            fontsize=7.4,
            color="#222222",
        )

    ax_bar.set_yticks(y_pos)
    ax_bar.set_yticklabels(bar_df["label"], fontsize=8.0)
    ax_bar.set_xlim(0, max_tot * 1.45)
    ax_bar.set_xlabel("Urban Tiles Entering Regional Top 10% Under >=1 Interior Pillar Weight (Excludes Never-Top-10% Tiles)")
    ax_bar.set_title("(c) Regional Priority Stability Breakdown by Municipality (Tiles Ever Reaching Top 10%)", pad=5)
    ax_bar.grid(axis="x", linestyle="--", alpha=0.35, color="#888888")
    ax_bar.spines["top"].set_visible(False)
    ax_bar.spines["right"].set_visible(False)
    ax_bar.legend(loc="lower right", frameon=True, facecolor="white", edgecolor="#cccccc", fontsize=7.5)

    fig.suptitle(
        "Hotspot Profiles and 37-Weight Priority Persistence Across Jabodetabek and Karawang",
        fontsize=11.0,
        fontweight="bold",
        y=0.975,
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=dpi)
    plt.close(fig)
    logger.info("Rendered Figure 4 -> %s", out_path)
    return out_path


# -----------------------------------------------------------------------------
# Figure 5: 2x2 Ternary Simplex Diagrams (Exact 37-Point Interior Weight Grid)
# -----------------------------------------------------------------------------


def _ternary_xy(w1: np.ndarray, w2: np.ndarray, w3: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Maps barycentric weights (w1=bottom-left, w2=bottom-right, w3=top) to 2D triangle coordinates."""
    del w1
    x = 0.5 * (2.0 * w2 + w3)
    y = (np.sqrt(3.0) / 2.0) * w3
    return x, y


def _draw_ternary_panel(
    ax: plt.Axes,
    w1: np.ndarray,
    w2: np.ndarray,
    w3: np.ndarray,
    values: np.ndarray,
    is_eq: np.ndarray,
    *,
    vertex_labels: tuple[str, str, str],
    title: str,
    cbar_label: str,
    cmap_name: str = "viridis",
    vmin: float | None = None,
    vmax: float | None = None,
) -> None:
    """Draws a crisp 37-point interior simplex ternary plot with gridlines and equal-weight star."""
    h = np.sqrt(3.0) / 2.0
    ax.set_facecolor("white")

    # Outer simplex boundary triangle
    ax.plot([0.0, 1.0, 0.5, 0.0], [0.0, 0.0, h, 0.0], color="#333333", lw=1.2, zorder=2)

    # Interior gridlines at 20%, 40%, 60%, 80%
    for lvl in (0.2, 0.4, 0.6, 0.8):
        # Constant w3 (horizontal)
        x_a, y_a = _ternary_xy(np.array([1.0 - lvl]), np.array([0.0]), np.array([lvl]))
        x_b, y_b = _ternary_xy(np.array([0.0]), np.array([1.0 - lvl]), np.array([lvl]))
        ax.plot([x_a[0], x_b[0]], [y_a[0], y_b[0]], color="#d8dde4", lw=0.65, ls="--", zorder=1)
        # Constant w2
        x_a, y_a = _ternary_xy(np.array([1.0 - lvl]), np.array([lvl]), np.array([0.0]))
        x_b, y_b = _ternary_xy(np.array([0.0]), np.array([lvl]), np.array([1.0 - lvl]))
        ax.plot([x_a[0], x_b[0]], [y_a[0], y_b[0]], color="#d8dde4", lw=0.65, ls="--", zorder=1)
        # Constant w1
        x_a, y_a = _ternary_xy(np.array([lvl]), np.array([1.0 - lvl]), np.array([0.0]))
        x_b, y_b = _ternary_xy(np.array([lvl]), np.array([0.0]), np.array([1.0 - lvl]))
        ax.plot([x_a[0], x_b[0]], [y_a[0], y_b[0]], color="#d8dde4", lw=0.65, ls="--", zorder=1)

    # Dashed interior boundary (w >= 0.1) showing exact evaluated simplex region
    bx, by = _ternary_xy(
        np.array([0.8, 0.1, 0.1, 0.8]),
        np.array([0.1, 0.8, 0.1, 0.1]),
        np.array([0.1, 0.1, 0.8, 0.1]),
    )
    ax.plot(bx, by, color="#7f8894", lw=0.9, ls=":", zorder=2)

    xs, ys = _ternary_xy(w1, w2, w3)
    lo = float(np.nanmin(values)) if vmin is None else vmin
    hi = float(np.nanmax(values)) if vmax is None else vmax
    if abs(hi - lo) < 1e-9:
        hi = lo + 0.01

    sc = ax.scatter(
        xs[~is_eq],
        ys[~is_eq],
        c=values[~is_eq],
        cmap=cmap_name,
        vmin=lo,
        vmax=hi,
        s=112,
        edgecolors="#222222",
        linewidths=0.85,
        zorder=4,
    )
    # Exact (1/3, 1/3, 1/3) baseline star
    if bool(is_eq.any()):
        ax.scatter(
            xs[is_eq],
            ys[is_eq],
            c=values[is_eq],
            cmap=cmap_name,
            vmin=lo,
            vmax=hi,
            marker="*",
            s=230,
            edgecolors="black",
            linewidths=1.0,
            zorder=5,
            label="Equal baseline (1/3, 1/3, 1/3)",
        )

    # Vertex labels with generous padding (zero overlap)
    ax.text(-0.04, -0.06, vertex_labels[0], ha="center", va="top", fontsize=8.2, fontweight="bold", color="#1a1f26")
    ax.text(1.04, -0.06, vertex_labels[1], ha="center", va="top", fontsize=8.2, fontweight="bold", color="#1a1f26")
    ax.text(0.50, h + 0.045, vertex_labels[2], ha="center", va="bottom", fontsize=8.2, fontweight="bold", color="#1a1f26")

    # Compact range summary badge inside upper-right whitespace
    eq_val = float(values[is_eq][0]) if bool(is_eq.any()) else float("nan")
    ax.text(
        0.99,
        0.95,
        f"Range: {float(np.nanmin(values)):.2f}-{float(np.nanmax(values)):.2f}\nEqual (★): {eq_val:.2f}",
        transform=ax.transAxes,
        ha="right",
        va="top",
        fontsize=7.2,
        color="#222222",
        bbox={"boxstyle": "round,pad=0.25", "fc": "#f8f9fb", "ec": "#cccccc", "lw": 0.6},
    )

    ax.set_xlim(-0.14, 1.14)
    ax.set_ylim(-0.14, h + 0.14)
    ax.set_aspect("equal")
    ax.axis("off")
    ax.set_title(title, pad=10, fontsize=9.2)

    cbar = plt.colorbar(sc, ax=ax, fraction=0.042, pad=0.02, shrink=0.76)
    cbar.set_label(cbar_label, fontsize=7.6)
    cbar.ax.tick_params(labelsize=7.0)


def render_fig5_weight_simplex_ternary(
    pillars_csv: str | Path,
    hazards_csv: str | Path,
    out_path: Path,
    *,
    dpi: int = DEFAULT_DPI,
) -> Path:
    """Renders 2x2 colorblind-safe ternary plots for the exact 37-point interior weight simplex."""
    _configure_matplotlib()
    p_df = pd.read_csv(pillars_csv)
    h_df = pd.read_csv(hazards_csv)

    has_equity = (
        "pergub90_cliffs_delta" in p_df.columns
        and p_df["pergub90_cliffs_delta"].notna().any()
        and "kotaku_cliffs_delta" in p_df.columns
        and p_df["kotaku_cliffs_delta"].notna().any()
    )

    if has_equity:
        fig, axes = plt.subplots(2, 2, figsize=(11.6, 9.6))
        fig.subplots_adjust(left=0.03, right=0.95, top=0.90, bottom=0.04, wspace=0.16, hspace=0.22)
        ax_a, ax_b, ax_c, ax_d = axes.ravel()
    else:
        fig, axes = plt.subplots(1, 2, figsize=(11.4, 5.2))
        fig.subplots_adjust(left=0.03, right=0.95, top=0.84, bottom=0.06, wspace=0.18)
        ax_a, ax_b = axes.ravel()
        ax_c = ax_d = None

    p_eq = p_df["is_exact_equal"].astype(bool).to_numpy()
    h_eq = h_df["is_exact_equal"].astype(bool).to_numpy()

    _draw_ternary_panel(
        ax_a,
        p_df["w_hazard"].to_numpy(),
        p_df["w_exposure"].to_numpy(),
        p_df["w_vulnerability"].to_numpy(),
        p_df["top10_jaccard"].to_numpy(),
        p_eq,
        vertex_labels=("Hazard (H)", "Exposure (E)", "Morphology &\nGreen Buffering (V)"),
        title="(a) Pillar Weights: Top-10% Overlap vs. Equal Baseline",
        cbar_label="Top-10% Jaccard",
        cmap_name="viridis",
        vmin=0.45,
        vmax=1.0,
    )
    _draw_ternary_panel(
        ax_b,
        h_df["w_thermal"].to_numpy(),
        h_df["w_flood_runoff"].to_numpy(),
        h_df["w_air_quality"].to_numpy(),
        h_df["top10_jaccard"].to_numpy(),
        h_eq,
        vertex_labels=("Thermal Stress", "Flood & Runoff", "Air Quality\n(PM2.5)"),
        title="(b) Hazard Weights: Top-10% Overlap vs. Equal Baseline",
        cbar_label="Top-10% Jaccard",
        cmap_name="viridis",
        vmin=0.45,
        vmax=1.0,
    )

    if has_equity and ax_c is not None and ax_d is not None:
        _draw_ternary_panel(
            ax_c,
            p_df["w_hazard"].to_numpy(),
            p_df["w_exposure"].to_numpy(),
            p_df["w_vulnerability"].to_numpy(),
            p_df["pergub90_cliffs_delta"].to_numpy(),
            p_eq,
            vertex_labels=("Hazard (H)", "Exposure (E)", "Morphology &\nGreen Buffering (V)"),
            title="(c) Pillar Weights: DKI Pergub 90 Disparity (Cliff's δ)",
            cbar_label="Cliff's δ (Positive = Higher Burden)",
            cmap_name="cividis",
        )
        _draw_ternary_panel(
            ax_d,
            p_df["w_hazard"].to_numpy(),
            p_df["w_exposure"].to_numpy(),
            p_df["w_vulnerability"].to_numpy(),
            p_df["kotaku_cliffs_delta"].to_numpy(),
            p_eq,
            vertex_labels=("Hazard (H)", "Exposure (E)", "Morphology &\nGreen Buffering (V)"),
            title="(d) Pillar Weights: Karawang KOTAKU Disparity (Cliff's δ)",
            cbar_label="Cliff's δ (Positive = Higher Burden)",
            cmap_name="cividis",
        )

    fig.suptitle(
        "37-Point Interior Weight Simplex (10%-80% per Dimension, Step 10%, Plus Exact Equal ★)",
        fontsize=11.0,
        fontweight="bold",
        y=0.972,
    )
    if has_equity:
        fig.text(
            0.50,
            0.935,
            "Every tested weight combination keeps top-10% overlap moderate-to-high and both informal-settlement disparity gaps positive (all δ > 0).",
            ha="center",
            fontsize=8.1,
            color="#4a515a",
        )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=dpi)
    plt.close(fig)
    logger.info("Rendered Figure 5 -> %s", out_path)
    return out_path


# -----------------------------------------------------------------------------
# Figure 6: Paired Mainland DKI Jakarta Flood Regimes (GFD vs. BPBD + Pergub 90)
# -----------------------------------------------------------------------------


def render_fig6_dki_flood_regimes(
    hex_mod: gpd.GeoDataFrame,
    study_adm: gpd.GeoDataFrame,
    gfd_parquet: str | Path,
    bpbd_parquet: str | Path,
    pergub90_geojson: str | Path,
    out_path: Path,
    *,
    hex_dropped: gpd.GeoDataFrame | None = None,
    dpi: int = DEFAULT_DPI,
) -> Path:
    """Renders paired Mainland DKI Jakarta map contrasting GFD 250 m vs. BPBD 2021-2024 + Pergub 90."""
    _configure_matplotlib()
    dki_hex = hex_mod[hex_mod["admin_name"].isin(MAINLAND_DKI_NAMES)].copy()
    dki_adm = study_adm[study_adm["clean_name"].isin(MAINLAND_DKI_NAMES)].copy()
    dki_dropped = (
        hex_dropped[hex_dropped["admin_name"].isin(MAINLAND_DKI_NAMES)].copy()
        if (hex_dropped is not None and not hex_dropped.empty and "admin_name" in hex_dropped.columns)
        else None
    )

    gfd_raw = pd.read_parquet(gfd_parquet)
    if gfd_raw.index.name != "h3_index" and "h3_index" in gfd_raw.columns:
        gfd_raw = gfd_raw.set_index("h3_index")
    bpbd_raw = pd.read_parquet(bpbd_parquet)
    if bpbd_raw.index.name != "h3_index" and "h3_index" in bpbd_raw.columns:
        bpbd_raw = bpbd_raw.set_index("h3_index")
    gfd_df = gfd_raw.reindex(dki_hex.index)
    bpbd_df = bpbd_raw.reindex(dki_hex.index)
    p90_gdf = gpd.read_file(pergub90_geojson).to_crs(UTM_CRS)
    p90_gdf["geometry"] = p90_gdf.geometry.make_valid()

    dki_hex["gfd_flooded_any"] = gfd_df["gfd_flooded_any"].fillna(False).astype(bool)
    dki_hex["gfd_flood_frac"] = gfd_df.get("gfd_flood_frac", pd.Series(0.0, index=dki_hex.index)).fillna(0.0)
    dki_hex["bpbd_flood_any"] = bpbd_df["bpbd_flood_any"].fillna(False).astype(bool)
    ev_col = "bpbd_event_count_max" if "bpbd_event_count_max" in bpbd_df.columns else "bpbd_event_count"
    dki_hex["bpbd_days"] = bpbd_df.get(ev_col, pd.Series(0.0, index=dki_hex.index)).fillna(0.0)

    overlap_hex = dki_hex[dki_hex["gfd_flooded_any"] & dki_hex["bpbd_flood_any"]]
    n_ov = int(len(overlap_hex))

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.8, 6.9))
    fig.subplots_adjust(left=0.02, right=0.98, top=0.87, bottom=0.20, wspace=0.06)
    bounds = tuple(dki_adm.total_bounds)

    # Panel (a): GFD 250 m Satellite Flood Record
    dki_adm.plot(ax=ax1, facecolor="#f1f2f5", edgecolor="#808892", linewidth=0.7, zorder=1)
    dki_hex[~dki_hex["gfd_flooded_any"]].plot(ax=ax1, color="#e4e6ea", linewidth=0.0, zorder=2)
    gfd_pos = dki_hex[dki_hex["gfd_flooded_any"]]
    if not gfd_pos.empty:
        gfd_pos.plot(ax=ax1, color="#0072b2", edgecolor="#004c77", linewidth=0.25, zorder=3)
    n_drop_dki = _plot_dropped_tiles(ax1, dki_dropped, zorder=4)
    n_drop_dki_lst = (
        int(dki_dropped["lst_k"].isna().sum())
        if (dki_dropped is not None and not dki_dropped.empty and "lst_k" in dki_dropped.columns)
        else n_drop_dki
    )
    drop_dki_label = (
        f"Missing data — not safe (n={n_drop_dki}; {n_drop_dki_lst} LST)"
        if n_drop_dki_lst != n_drop_dki
        else f"Missing data — not safe (n={n_drop_dki})"
    )
    p90_gdf.boundary.plot(ax=ax1, color="#1a1a1a", linewidth=0.55, alpha=0.85, zorder=5)
    dki_adm.boundary.plot(ax=ax1, color="#4a515a", linewidth=0.9, linestyle="--", zorder=6)
    _style_map_axis(ax1, bounds, pad_frac=0.05)
    _add_north_arrow(ax1, loc=(0.055, 0.91))
    _add_scale_bar(ax1, length_km=5.0, loc=(0.05, 0.05))
    ax1.set_title(
        f"(a) Satellite Flood Record: GFD 250 m (2000-2018; n={int(len(gfd_pos))} flooded)",
        pad=6,
        fontsize=9.0,
    )
    handles_1 = [
        mpatches.Patch(facecolor="#0072b2", edgecolor="#004c77", lw=0.4, label=f"GFD Flooded Tile (n={len(gfd_pos)})"),
        mpatches.Patch(facecolor="#e4e6ea", edgecolor="#aaaaaa", lw=0.4, label="No GFD Flood Observed"),
        mpatches.Patch(facecolor="none", edgecolor="#1a1a1a", lw=1.0, label="Pergub 90 Settlement Boundary"),
    ]
    if n_drop_dki > 0:
        handles_1.append(
            mpatches.Patch(
                facecolor="#cfd6de",
                edgecolor="#52606d",
                hatch="////",
                lw=0.4,
                label=drop_dki_label,
            )
        )
    ax1.legend(
        handles=handles_1,
        loc="upper center",
        bbox_to_anchor=(0.5, -0.02),
        ncol=2,
        frameon=True,
        facecolor="white",
        framealpha=1.0,
        edgecolor="#cccccc",
        fontsize=7.0,
    )

    # Panel (b): BPBD DKI Municipal Flood Logs (Occasional 1-4 days vs. Chronic >=5 days)
    dki_adm.plot(ax=ax2, facecolor="#f1f2f5", edgecolor="#808892", linewidth=0.7, zorder=1)
    not_fl = dki_hex[~dki_hex["bpbd_flood_any"]]
    occ_fl = dki_hex[dki_hex["bpbd_flood_any"] & (dki_hex["bpbd_days"] < 5.0)]
    chr_fl = dki_hex[dki_hex["bpbd_days"] >= 5.0]
    if not not_fl.empty:
        not_fl.plot(ax=ax2, color="#e4e6ea", linewidth=0.0, zorder=2)
    if not occ_fl.empty:
        occ_fl.plot(ax=ax2, color="#56b4e9", edgecolor="#2b7ea8", linewidth=0.2, zorder=3)
    if not chr_fl.empty:
        chr_fl.plot(ax=ax2, color="#d55e00", edgecolor="#8c3b00", linewidth=0.35, zorder=4)
    _plot_dropped_tiles(ax2, dki_dropped, zorder=4)
    if n_ov > 0:
        ov_pts = overlap_hex.geometry.centroid
        ax2.scatter(
            ov_pts.x,
            ov_pts.y,
            marker="D",
            s=28,
            facecolor="#f0e442",
            edgecolor="#111111",
            linewidths=0.75,
            zorder=7,
        )
    p90_gdf.boundary.plot(ax=ax2, color="#1a1a1a", linewidth=0.55, alpha=0.85, zorder=5)
    dki_adm.boundary.plot(ax=ax2, color="#4a515a", linewidth=0.9, linestyle="--", zorder=6)
    # Prominent on-map polder-warning hatch & boundary directly over North Jakarta (Jakarta Utara)
    polder_adm = dki_adm[dki_adm["clean_name"] == "Jakarta Utara"]
    if not polder_adm.empty:
        polder_adm.plot(
            ax=ax2,
            facecolor="none",
            edgecolor="#b26a00",
            hatch="....",
            linewidth=1.55,
            linestyle=(0, (4, 2)),
            zorder=6.5,
        )
    _style_map_axis(ax2, bounds, pad_frac=0.05)
    ax2.set_title(
        f"(b) Municipal Flood Logs: BPBD DKI (2021-2024; n={len(occ_fl) + len(chr_fl)} flooded, {len(chr_fl)} chronic)",
        pad=6,
        fontsize=9.0,
    )
    # Place warning callout over open Jakarta Bay (top-center) with arrow pointing directly to North Jakarta polder zone
    ax2.annotate(
        "North Jakarta pumped polder zone:\nlow routine floods ≠ safe from\nsubsidence or sea-wall/levee risk",
        xy=(0.74, 0.86),
        xytext=(0.45, 0.975),
        xycoords="axes fraction",
        textcoords="axes fraction",
        va="top",
        ha="center",
        fontsize=6.3,
        fontweight="bold",
        color="#663c00",
        bbox={"boxstyle": "round,pad=0.30", "fc": "#fff8e1", "ec": "#b26a00", "lw": 0.95, "alpha": 0.96},
        arrowprops={"arrowstyle": "-|>", "color": "#b26a00", "lw": 1.35, "connectionstyle": "arc3,rad=-0.12"},
        zorder=10,
    )
    handles_2 = [
        mpatches.Patch(facecolor="#d55e00", edgecolor="#8c3b00", lw=0.4, label=f"Chronic >=5 Flood-Days (n={len(chr_fl)})"),
        mpatches.Patch(facecolor="#56b4e9", edgecolor="#2b7ea8", lw=0.4, label=f"Occasional 1-4 Days (n={len(occ_fl)})"),
        mpatches.Patch(facecolor="#e4e6ea", edgecolor="#aaaaaa", lw=0.4, label="Not Flooded in BPBD Logs"),
        mpatches.Patch(facecolor="none", edgecolor="#1a1a1a", lw=1.0, label="Pergub 90 Settlement Boundary"),
        mpatches.Patch(
            facecolor="#fff8e1",
            edgecolor="#b26a00",
            hatch="....",
            lw=1.0,
            label="North Jakarta Polder Zone (pumps/levee)",
        ),
    ]
    if n_ov > 0:
        handles_2.append(
            plt.Line2D(
                [0],
                [0],
                marker="D",
                color="none",
                markerfacecolor="#f0e442",
                markeredgecolor="#111111",
                markeredgewidth=0.75,
                markersize=5.5,
                label=f"GFD ∩ BPBD Overlap (n={n_ov})",
            )
        )
    if n_drop_dki > 0:
        handles_2.append(
            mpatches.Patch(
                facecolor="#cfd6de",
                edgecolor="#52606d",
                hatch="////",
                lw=0.4,
                label=drop_dki_label,
            )
        )
    ax2.legend(
        handles=handles_2,
        loc="upper center",
        bbox_to_anchor=(0.5, -0.02),
        ncol=2,
        frameon=True,
        facecolor="white",
        framealpha=1.0,
        edgecolor="#cccccc",
        fontsize=6.6,
    )

    # Crisp Kota labels on both panels
    kota_short = {
        "Jakarta Utara": "North Jakarta\n(Coastal Polder)",
        "Jakarta Pusat": "Central",
        "Jakarta Barat": "West Jakarta",
        "Jakarta Selatan": "South Jakarta\n(Inland Rivers)",
        "Jakarta Timur": "East Jakarta",
    }
    kota_offsets = {
        "Jakarta Utara": (1500.0, 1200.0),
        "Jakarta Pusat": (0.0, 400.0),
        "Jakarta Barat": (-1500.0, 500.0),
        "Jakarta Selatan": (-800.0, -2500.0),
        "Jakarta Timur": (2200.0, -1000.0),
    }
    for ax in (ax1, ax2):
        for _, row in dki_adm.iterrows():
            kn = str(row["clean_name"])
            pt = row.geometry.representative_point()
            dx, dy = kota_offsets.get(kn, (0.0, 0.0))
            ax.text(
                pt.x + dx,
                pt.y + dy,
                kota_short.get(kn, kn),
                ha="center",
                va="center",
                fontsize=6.5,
                fontweight="bold",
                color="#1a1f26",
                bbox={"boxstyle": "round,pad=0.14", "fc": "white", "ec": "#bbbbbb", "lw": 0.4, "alpha": 0.84},
                zorder=8,
            )

    fig.suptitle(
        "Two Orthogonal Flood Regimes Inside Mainland DKI Jakarta Overlaid With Pergub 90 Settlements",
        fontsize=10.8,
        fontweight="bold",
        y=0.955,
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, dpi=dpi)
    plt.close(fig)
    logger.info("Rendered Figure 6 -> %s", out_path)
    return out_path


def generate_all_ucvi_maps(
    *,
    diagnostics_parquet: str | Path = "data/processed/ucvi_diagnostics_h3_res8.parquet",
    admin_geojson: str | Path = "data/interim/admin_boundaries_study_area.geojson",
    pillars_simplex_csv: str | Path = "reports/ucvi_weight_simplex_pillars.csv",
    hazards_simplex_csv: str | Path = "reports/ucvi_weight_simplex_hazards.csv",
    gfd_parquet: str | Path = "data/validation/gfd_flood_h3_res8.parquet",
    bpbd_parquet: str | Path = "data/validation/bpbd_dki_flood_h3_res8.parquet",
    pergub90_geojson: str | Path = "data/validation/dki_rw_kumuh_pergub90.geojson",
    output_dir: str | Path = "reports/figures",
    dpi: int = DEFAULT_DPI,
) -> dict[str, str]:
    """Generates Figures 3-6 (~150 DPI colorblind-safe PNGs) strictly from frozen Stage D outputs."""
    out_dir = Path(output_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    df = pd.read_parquet(diagnostics_parquet)
    if df.index.name != "h3_index" and "h3_index" in df.columns:
        df = df.set_index("h3_index")
    mod = df[df["is_modelled"].fillna(False).astype(bool)].copy()
    hex_mod = _build_hex_gdf(mod, crs=UTM_CRS)

    hex_dropped: gpd.GeoDataFrame | None = None
    if "is_urban_built_up" in df.columns and "municipality_group" in df.columns:
        dropped_df = df[
            df["is_urban_built_up"].fillna(False).astype(bool)
            & (~df["is_modelled"].fillna(False).astype(bool))
            & df["municipality_group"].isin(STUDY_GROUPS)
        ].copy()
        if not dropped_df.empty:
            hex_dropped = _build_hex_gdf(dropped_df, crs=UTM_CRS)

    study_adm, muni_groups = _load_study_admin(admin_geojson, crs=UTM_CRS)

    outputs: dict[str, str] = {}
    outputs["fig3"] = str(
        render_fig3_pillars_and_ucvi(
            hex_mod, muni_groups, out_dir / "fig3_pillars_and_ucvi.png", hex_dropped=hex_dropped, dpi=dpi
        )
    )
    outputs["fig4"] = str(
        render_fig4_typologies_and_persistence(
            hex_mod, muni_groups, out_dir / "fig4_typologies_and_persistence.png", hex_dropped=hex_dropped, dpi=dpi
        )
    )
    outputs["fig5"] = str(
        render_fig5_weight_simplex_ternary(
            pillars_simplex_csv, hazards_simplex_csv, out_dir / "fig5_weight_simplex_ternary.png", dpi=dpi
        )
    )

    if (
        Path(gfd_parquet).exists()
        and Path(bpbd_parquet).exists()
        and Path(pergub90_geojson).exists()
        and bool(hex_mod["admin_name"].isin(MAINLAND_DKI_NAMES).any())
    ):
        outputs["fig6"] = str(
            render_fig6_dki_flood_regimes(
                hex_mod,
                study_adm,
                gfd_parquet,
                bpbd_parquet,
                pergub90_geojson,
                out_dir / "fig6_dki_flood_regimes.png",
                hex_dropped=hex_dropped,
                dpi=dpi,
            )
        )

    return outputs


def run_maps_cli(argv: Sequence[str] | None = None) -> dict[str, str]:
    parser = argparse.ArgumentParser(description="Render UCVI Phase 1 colorblind-safe data maps (Figures 3-6)")
    parser.add_argument("--diagnostics-parquet", default="data/processed/ucvi_diagnostics_h3_res8.parquet")
    parser.add_argument("--admin-geojson", default="data/interim/admin_boundaries_study_area.geojson")
    parser.add_argument("--pillars-simplex-csv", default="reports/ucvi_weight_simplex_pillars.csv")
    parser.add_argument("--hazards-simplex-csv", default="reports/ucvi_weight_simplex_hazards.csv")
    parser.add_argument("--gfd-parquet", default="data/validation/gfd_flood_h3_res8.parquet")
    parser.add_argument("--bpbd-parquet", default="data/validation/bpbd_dki_flood_h3_res8.parquet")
    parser.add_argument("--pergub90-geojson", default="data/validation/dki_rw_kumuh_pergub90.geojson")
    parser.add_argument("--output-dir", default="reports/figures")
    parser.add_argument("--dpi", type=int, default=DEFAULT_DPI)
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    return generate_all_ucvi_maps(
        diagnostics_parquet=args.diagnostics_parquet,
        admin_geojson=args.admin_geojson,
        pillars_simplex_csv=args.pillars_simplex_csv,
        hazards_simplex_csv=args.hazards_simplex_csv,
        gfd_parquet=args.gfd_parquet,
        bpbd_parquet=args.bpbd_parquet,
        pergub90_geojson=args.pergub90_geojson,
        output_dir=args.output_dir,
        dpi=args.dpi,
    )


if __name__ == "__main__":
    run_maps_cli()
