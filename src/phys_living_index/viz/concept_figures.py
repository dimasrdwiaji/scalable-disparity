"""
Lightweight publication figures for non-GIS / general readers:
- Image 1 (`fig_concept_1_street_to_hex`): Minimalist B&W block-to-hexagon schematic
- Image 2 (`fig_concept_2_mpi_plus`): Minimalist B&W MPI+ vs. simple average chart
- Image 3 (`fig_concept_3_res8_vs_res7`): Real DKI Jakarta H3 Res-8 vs. Res-7 color map
- Image 4 (`fig_concept_4_spatial_spillover`): Minimalist B&W heat vs. runoff spillover schematic

Conceptual schematics (1, 2, 4) use pure black-and-white shapes, text, and arrows
saved as lightweight 150 DPI PNGs plus vector PDFs for LaTeX.
Real data map (3) retains its colorblind-safe color ramp at 150 DPI.
"""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import h3
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.colors import Normalize
from matplotlib.patches import Circle, FancyArrowPatch, Rectangle
from matplotlib.patches import Polygon as MplPolygon
from shapely.geometry import Polygon

from phys_living_index.ucvi.composite import compute_mpi_plus
from phys_living_index.ucvi.justice import MAINLAND_DKI_NAMES

REPO_ROOT = Path(__file__).resolve().parents[3]
FIG_DIR = REPO_ROOT / "latex" / "figures"


def _set_pub_style() -> None:
    plt.rcParams.update(
        {
            "font.family": "sans-serif",
            "font.sans-serif": ["DejaVu Sans", "Arial", "Helvetica"],
            "axes.edgecolor": "#111111",
            "axes.linewidth": 0.8,
            "figure.facecolor": "white",
            "axes.facecolor": "white",
            "savefig.facecolor": "white",
        }
    )


def _save_lightweight(fig: plt.Figure, out_png: Path, *, also_pdf: bool = True, dpi: int = 150) -> Path:
    out_png.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_png, dpi=dpi)
    if also_pdf:
        fig.savefig(out_png.with_suffix(".pdf"))
    plt.close(fig)
    return out_png


def _regular_hex_verts(cx: float, cy: float, r: float, angle_deg: float = 30.0) -> np.ndarray:
    angles = np.deg2rad(np.arange(6) * 60.0 + angle_deg)
    return np.column_stack([cx + r * np.cos(angles), cy + r * np.sin(angles)])


def make_street_to_hex_figure(out_path: Path) -> Path:
    """Image 1: Simple B&W schematic showing how one ~0.74 km² hexagon reads a street block."""
    _set_pub_style()
    fig = plt.figure(figsize=(8.6, 4.1))
    fig.text(
        0.03,
        0.93,
        "From Street Block to Hexagon (~0.74 km²)",
        fontsize=11.5,
        fontweight="bold",
        color="#111111",
        ha="left",
    )

    # --- LEFT PANEL: Simple B&W neighborhood shapes + hexagon outline ---
    ax = fig.add_axes([0.03, 0.06, 0.42, 0.80])
    ax.set_xlim(-1.32, 1.32)
    ax.set_ylim(-1.26, 1.30)
    ax.set_aspect("equal")
    ax.axis("off")

    # Subtle dividing dashed line between dense kampung (left) & leafy estate (right)
    ax.plot([0.0, 0.0], [-0.66, 0.96], color="#9CA3AF", lw=0.8, ls="--", zorder=1)

    # River band along bottom (light gray fill + black edges)
    cx = np.linspace(-1.12, 1.12, 50)
    cy = -0.78 + 0.06 * np.sin(cx * 2.5)
    ax.fill_between(cx, cy - 0.11, cy + 0.11, color="#E5E7EB", zorder=1)
    ax.plot(cx, cy - 0.11, color="#111111", lw=0.9, zorder=2)
    ax.plot(cx, cy + 0.11, color="#111111", lw=0.9, zorder=2)
    ax.text(0.0, -0.79, "River / canal", fontsize=7.5, color="#111111", ha="center", va="center", zorder=3)

    # Dense small kampung roofs (left: small filled dark-gray squares)
    rng = np.random.default_rng(11)
    for gx in np.linspace(-0.88, -0.14, 7):
        for gy in np.linspace(-0.54, 0.62, 9):
            jx = gx + rng.uniform(-0.015, 0.015)
            jy = gy + rng.uniform(-0.015, 0.015)
            if jx**2 + jy**2 < 0.96:
                ax.add_patch(Rectangle((jx, jy), 0.065, 0.065, facecolor="#374151", edgecolor="none", zorder=2))

    # Spaced larger estate homes + tree circles (right: white squares + hollow circles)
    for gx in [0.16, 0.48, 0.76]:
        for gy in [-0.46, -0.10, 0.24]:
            if gx**2 + gy**2 < 0.88:
                ax.add_patch(Rectangle((gx, gy), 0.14, 0.11, facecolor="white", edgecolor="#111111", lw=0.9, zorder=2))
                ax.add_patch(Circle((gx + 0.19, gy + 0.13), 0.055, facecolor="#E5E7EB", edgecolor="#111111", lw=0.7, zorder=3))
    for tx, ty in [(0.12, 0.46), (0.62, -0.50), (0.14, -0.50)]:
        ax.add_patch(Circle((tx, ty), 0.058, facecolor="#E5E7EB", edgecolor="#111111", lw=0.7, zorder=3))

    # Non-residential mall / factory (hatched gray + X)
    ax.add_patch(Rectangle((0.36, 0.50), 0.46, 0.28, facecolor="#D1D5DB", edgecolor="#111111", lw=1.0, zorder=3))
    ax.plot([0.36, 0.82], [0.50, 0.78], color="#111111", lw=1.2, zorder=4)
    ax.plot([0.36, 0.82], [0.78, 0.50], color="#111111", lw=1.2, zorder=4)
    ax.text(0.59, 0.83, "Mall / factory\n(excluded)", fontsize=7.0, color="#111111", ha="center", va="bottom", zorder=5)

    # Bold black hexagon outline
    hex_v = _regular_hex_verts(0.0, 0.0, 1.04, angle_deg=30.0)
    ax.add_patch(MplPolygon(hex_v, closed=True, facecolor="none", edgecolor="#111111", lw=2.0, zorder=6))

    # Top width arrow
    ax.annotate("", xy=(-0.90, 1.12), xytext=(0.90, 1.12), arrowprops=dict(arrowstyle="<->", color="#111111", lw=1.0))
    ax.text(0.0, 1.16, "~920 m wide (~0.74 km²)", fontsize=8.0, fontweight="bold", color="#111111", ha="center", va="bottom")

    ax.text(-0.58, -1.10, "Dense homes\n(tight roofs)", fontsize=7.5, color="#111111", ha="center", va="center")
    ax.text(0.58, -1.10, "Spaced homes\n+ tree canopy", fontsize=7.5, color="#111111", ha="center", va="center")

    # --- RIGHT PANEL: 3 minimalist B&W boxes ---
    boxes = [
        ("1. Homes only", "Remove malls & factories;\ncount residential roofs & spacing.", 0.63, "mask"),
        ("2. Heat & tree cover", "Compare surface heat against\nnearby blocks & tree canopy.", 0.35, "heat"),
        ("3. Height above river", "Elevation above nearest stream\nplus coastal lowland & paving.", 0.07, "hand"),
    ]

    for title, desc, y0, kind in boxes:
        ax_b = fig.add_axes([0.50, y0, 0.47, 0.22])
        ax_b.set_xlim(0, 10)
        ax_b.set_ylim(0, 3)
        ax_b.axis("off")

        ax_b.add_patch(Rectangle((0.05, 0.12), 9.90, 2.76, facecolor="white", edgecolor="#111111", lw=1.0, zorder=1))
        ax_b.plot([2.85, 2.85], [0.12, 2.88], color="#D1D5DB", lw=0.8, zorder=2)

        if kind == "mask":
            ax_b.add_patch(Rectangle((0.35, 1.45), 0.90, 0.85, facecolor="#D1D5DB", edgecolor="#111111", lw=0.8))
            ax_b.plot([0.35, 1.25], [1.45, 2.30], color="#111111", lw=1.0)
            ax_b.plot([0.35, 1.25], [2.30, 1.45], color="#111111", lw=1.0)
            ax_b.text(0.80, 0.85, "Drop", fontsize=6.8, color="#4B5563", ha="center")
            for hx, hy in [(1.65, 1.85), (2.10, 1.85), (1.65, 1.35), (2.10, 1.35)]:
                ax_b.add_patch(Rectangle((hx, hy), 0.32, 0.32, facecolor="#111111", edgecolor="none"))
            ax_b.text(2.05, 0.85, "Keep", fontsize=6.8, fontweight="bold", color="#111111", ha="center")

        elif kind == "heat":
            ax_b.add_patch(Rectangle((0.35, 0.70), 1.00, 1.60, facecolor="#374151", edgecolor="#111111", lw=0.8))
            ax_b.text(0.85, 1.50, "Hot\n45°C", fontsize=7.5, fontweight="bold", color="white", ha="center", va="center")
            ax_b.add_patch(Rectangle((1.55, 0.70), 1.00, 1.60, facecolor="white", edgecolor="#111111", lw=0.8))
            ax_b.text(2.05, 1.50, "Cool\n36°C", fontsize=7.5, fontweight="bold", color="#111111", ha="center", va="center")

        elif kind == "hand":
            tx = np.array([0.25, 0.65, 0.95, 1.65, 2.00, 2.65])
            ty = np.array([1.20, 0.55, 0.95, 1.00, 1.90, 1.95])
            ax_b.fill_between(tx, 0.35, ty, color="#E5E7EB")
            ax_b.plot(tx, ty, color="#111111", lw=1.1)
            ax_b.add_patch(Rectangle((1.15, 0.98), 0.34, 0.36, facecolor="#111111"))
            ax_b.text(1.32, 1.48, "+0.5 m", fontsize=6.6, fontweight="bold", color="#111111", ha="center")
            ax_b.add_patch(Rectangle((2.15, 1.92), 0.34, 0.36, facecolor="white", edgecolor="#111111", lw=0.9))
            ax_b.text(2.32, 2.38, "+8 m", fontsize=6.6, color="#111111", ha="center")

        ax_b.text(3.20, 2.32, title, fontsize=9.2, fontweight="bold", color="#111111", ha="left", va="top")
        ax_b.text(3.20, 1.48, desc, fontsize=8.0, color="#374151", ha="left", va="top", linespacing=1.38)

    # Straight black arrows from left hexagon to 3 boxes
    for y_t in [0.74, 0.46, 0.18]:
        fig.add_artist(
            FancyArrowPatch(
                (0.455, 0.46),
                (0.495, y_t),
                transform=fig.transFigure,
                arrowstyle="->,head_width=3.5,head_length=4.5",
                color="#111111",
                lw=1.0,
            )
        )

    return _save_lightweight(fig, out_path, also_pdf=True, dpi=150)


def make_mpi_plus_figure(out_path: Path) -> Path:
    """Image 2: Simple B&W bar chart contrasting Simple Average vs. MPI+ penalty."""
    _set_pub_style()

    labels = ["Heat", "Flood", "PM2.5"]
    cols = ["thermal", "flood", "pm25"]
    demo_df = pd.DataFrame([[105.0, 105.0, 105.0], [95.0, 120.0, 100.0]], columns=cols)
    mpi_scores = compute_mpi_plus(demo_df, cols)
    mean_a, mean_b = 105.0, 105.0
    score_a, score_b = float(mpi_scores.iloc[0]), float(mpi_scores.iloc[1])
    pen_b = score_b - mean_b

    fig, axes = plt.subplots(1, 2, figsize=(8.2, 3.8), sharey=True)
    fig.subplots_adjust(left=0.09, right=0.97, top=0.77, bottom=0.20, wspace=0.14)
    fig.text(
        0.09,
        0.91,
        "Why Simple Averages Hide Severe Risk (MPI+ vs. Mean)",
        fontsize=11.5,
        fontweight="bold",
        color="#111111",
        ha="left",
    )

    x = np.arange(3)
    w = 0.48

    # Panel A: Balanced
    ax = axes[0]
    ax.bar(x, [105, 105, 105], width=w, color="#D1D5DB", edgecolor="#111111", lw=1.0, zorder=3)
    ax.axhline(mean_a, color="#111111", ls="--", lw=1.1, zorder=4)
    for xi, v in zip(x, [105, 105, 105], strict=True):
        ax.text(xi, v + 1.1, f"{v}", ha="center", va="bottom", fontsize=8.5, fontweight="bold", color="#111111")
    ax.text(3.12, mean_a + 1.0, "Mean = 105.0", fontsize=7.6, color="#111111", ha="right", va="bottom")
    ax.text(
        0.04,
        0.94,
        f"Mean: {mean_a:.1f}\nPenalty: +0.00\nMPI+: {score_a:.2f}",
        transform=ax.transAxes,
        fontsize=8.0,
        va="top",
        ha="left",
        bbox=dict(boxstyle="square,pad=0.35", facecolor="white", edgecolor="#111111", lw=0.8),
    )
    ax.set_title("A. Balanced Neighborhood", fontsize=9.8, fontweight="bold", color="#111111", loc="left", pad=8)
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=8.8)
    ax.set_ylabel("Standardized Score (mean = 100)", fontsize=8.5)
    ax.set_ylim(85, 134)
    ax.set_xlim(-0.55, 3.20)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)

    # Panel B: Single-hazard spike
    ax = axes[1]
    ax.bar(x, [95, 120, 100], width=w, color=["#E5E7EB", "#1F2937", "#E5E7EB"], edgecolor="#111111", lw=1.0, zorder=3)
    ax.axhline(mean_b, color="#4B5563", ls="--", lw=1.1, zorder=4)
    ax.axhline(score_b, color="#111111", ls="-", lw=1.5, zorder=5)
    for xi, v in zip(x, [95, 120, 100], strict=True):
        lbl = f"{v}\n(Spike)" if v == 120 else f"{v}"
        ax.text(xi, v + 1.1, lbl, ha="center", va="bottom", fontsize=8.3, fontweight="bold", color="#111111")
    ax.annotate("", xy=(2.55, score_b), xytext=(2.55, mean_b), arrowprops=dict(arrowstyle="->", color="#111111", lw=1.4), zorder=6)
    ax.text(3.15, score_b + 1.4, f"MPI+ = {score_b:.2f} (+{pen_b:.2f})", fontsize=7.6, fontweight="bold", color="#111111", ha="right", va="bottom")
    ax.text(3.15, mean_b - 1.4, "Mean = 105.0", fontsize=7.5, color="#4B5563", ha="right", va="top")
    ax.text(
        0.04,
        0.94,
        f"Mean: {mean_b:.1f}\nPenalty: +{pen_b:.2f}\nMPI+: {score_b:.2f}",
        transform=ax.transAxes,
        fontsize=8.0,
        va="top",
        ha="left",
        bbox=dict(boxstyle="square,pad=0.35", facecolor="#F3F4F6", edgecolor="#111111", lw=0.9),
    )
    ax.set_title("B. Single-Hazard Spike (Same Mean)", fontsize=9.8, fontweight="bold", color="#111111", loc="left", pad=8)
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=8.8)
    ax.set_xlim(-0.55, 3.20)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)

    fig.text(
        0.09,
        0.04,
        "MPI+ = M + S * (S / M). Higher imbalance across pillars adds a penalty so severe single-domain risk is not masked.",
        fontsize=7.8,
        color="#4B5563",
        ha="left",
    )
    return _save_lightweight(fig, out_path, also_pdf=True, dpi=150)


def make_res8_vs_res7_figure(out_path: Path) -> Path:
    """Image 3: Real DKI Jakarta UCVI map at H3 Res-8 vs. H3 Res-7 (keeps clean color ramp, compact 150 DPI)."""
    _set_pub_style()

    df = pd.read_parquet(REPO_ROOT / "data" / "processed" / "ucvi_scored_h3_res8.parquet")
    adm = gpd.read_file(REPO_ROOT / "data" / "interim" / "admin_boundaries_study_area.geojson")
    dki_adm = adm[adm["clean_name"].isin(MAINLAND_DKI_NAMES)].to_crs("EPSG:32748")

    dki = df[df["is_modelled"] & df["admin_name"].isin(MAINLAND_DKI_NAMES)].copy()
    res8_polys = [Polygon([(lng, lat) for lat, lng in h3.cell_to_boundary(c)]) for c in dki.index]
    gdf_r8 = gpd.GeoDataFrame(
        {"ucvi_score": dki["ucvi_score"].to_numpy()},
        geometry=res8_polys,
        crs="EPSG:4326",
    ).to_crs("EPSG:32748")

    dki["h3_res7"] = [h3.cell_to_parent(c, 7) for c in dki.index]
    r7_agg = dki.groupby("h3_res7", as_index=True)["ucvi_score"].mean()
    res7_polys = [Polygon([(lng, lat) for lat, lng in h3.cell_to_boundary(c)]) for c in r7_agg.index]
    gdf_r7 = gpd.GeoDataFrame(
        {"ucvi_score": r7_agg.to_numpy()},
        geometry=res7_polys,
        crs="EPSG:4326",
    ).to_crs("EPSG:32748")

    minx, miny, maxx, maxy = dki_adm.total_bounds
    pad_x = (maxx - minx) * 0.08
    pad_y = (maxy - miny) * 0.08

    norm = Normalize(vmin=97.0, vmax=114.5)
    cmap = plt.get_cmap("YlOrRd")

    landmarks = [
        ("Tambora\n(114.7)", 106.801, -6.153, (-48, 18), "#7F1D1D"),
        ("Kalibaru\n(113.7)", 106.920, -6.106, (24, 14), "#7F1D1D"),
        ("Ragunan\n(96.2)", 106.820, -6.310, (-52, -14), "#14532D"),
    ]
    lm_pts = gpd.GeoSeries(
        [gpd.points_from_xy([lon], [lat])[0] for _, lon, lat, _, _ in landmarks],
        crs="EPSG:4326",
    ).to_crs("EPSG:32748")

    fig, axes = plt.subplots(1, 2, figsize=(9.4, 4.7))
    fig.subplots_adjust(left=0.03, right=0.89, top=0.81, bottom=0.11, wspace=0.06)

    fig.suptitle(
        "Why Neighborhood-Scale Grids Matter: DKI Jakarta at H3 Res-8 vs. H3 Res-7",
        fontsize=11.8,
        fontweight="bold",
        color="#0F172A",
        x=0.03,
        y=0.95,
        ha="left",
    )
    fig.text(
        0.03,
        0.885,
        "Coarsening to 7x larger hexagons blurs localized hotspots and leafy enclaves into flat regional averages.",
        fontsize=8.8,
        color="#475569",
        ha="left",
    )

    panels = [
        (axes[0], gdf_r8, f"A. H3 Resolution 8 (~0.74 km², n = {len(gdf_r8)})", 0.22),
        (axes[1], gdf_r7, f"B. H3 Resolution 7 (~5.16 km², n = {len(gdf_r7)})", 0.55),
    ]

    for idx, (ax, gdf_plot, title, lw) in enumerate(panels):
        gdf_plot.plot(column="ucvi_score", cmap=cmap, norm=norm, edgecolor="white", linewidth=lw, ax=ax, zorder=2)
        dki_adm.boundary.plot(ax=ax, color="#1E293B", linewidth=0.75, alpha=0.85, zorder=3)
        ax.set_xlim(minx - pad_x, maxx + pad_x)
        ax.set_ylim(miny - pad_y, maxy + pad_y)
        ax.set_title(title, fontsize=9.6, fontweight="bold", color="#0F172A", loc="left", pad=6)
        ax.set_xlabel("")
        ax.set_ylabel("")
        ax.set_xticks([])
        ax.set_yticks([])
        for sp in ax.spines.values():
            sp.set_edgecolor("#CBD5E1")
            sp.set_linewidth(0.75)

        for (lbl, _, _, offset, col), pt in zip(landmarks, lm_pts, strict=True):
            ax.scatter(pt.x, pt.y, s=20, color="white", edgecolor="#0F172A", linewidth=0.9, zorder=5)
            if idx == 0:
                ax.annotate(
                    lbl,
                    xy=(pt.x, pt.y),
                    xytext=offset,
                    textcoords="offset points",
                    fontsize=7.5,
                    fontweight="bold",
                    color=col,
                    ha="center",
                    bbox=dict(boxstyle="round,pad=0.2", facecolor="white", edgecolor=col, alpha=0.92, lw=0.75),
                    arrowprops=dict(arrowstyle="-", color=col, lw=0.9),
                    zorder=6,
                )

        if idx == 0:
            sb_x0 = maxx - 5200
            sb_y0 = miny - pad_y * 0.45
            ax.plot([sb_x0, sb_x0 + 5000], [sb_y0, sb_y0], color="#0F172A", lw=2.0, zorder=6)
            ax.text(sb_x0 + 2500, sb_y0 + 450, "5 km", fontsize=7.6, fontweight="bold", color="#0F172A", ha="center", va="bottom", zorder=6)

        if idx == 1:
            ax.text(
                0.03,
                0.04,
                "Lost on coarsening:\n• 72% roof-spacing variance\n• 53% local heat variance\n• 40% top-20% hotspots",
                transform=ax.transAxes,
                fontsize=7.4,
                va="bottom",
                ha="left",
                color="#0F172A",
                bbox=dict(boxstyle="round,pad=0.35", facecolor="white", edgecolor="#94A3B8", alpha=0.94, lw=0.8),
                zorder=6,
            )

    sm = plt.cm.ScalarMappable(cmap=cmap, norm=norm)
    sm.set_array([])
    cax = fig.add_axes([0.91, 0.15, 0.018, 0.62])
    cbar = fig.colorbar(sm, cax=cax)
    cbar.set_label("UCVI Score (higher = worse)", fontsize=8.5, color="#1E293B", labelpad=6)
    cbar.ax.tick_params(labelsize=8.0, colors="#334155")

    return _save_lightweight(fig, out_path, also_pdf=False, dpi=150)


def make_spillover_figure(out_path: Path) -> Path:
    """Image 4: Simple B&W schematic contrasting omnidirectional heat vs. downhill runoff spillover."""
    _set_pub_style()
    fig = plt.figure(figsize=(8.6, 4.0))
    fig.text(
        0.04,
        0.92,
        "How Surrounding Neighborhoods Spill Risk Across Borders",
        fontsize=11.5,
        fontweight="bold",
        color="#111111",
        ha="left",
    )

    # Panel A: 7 plain hexagons + 6 inward black arrows
    ax1 = fig.add_axes([0.04, 0.10, 0.42, 0.74])
    ax1.set_xlim(-2.95, 2.95)
    ax1.set_ylim(-2.80, 2.80)
    ax1.set_aspect("equal")
    ax1.axis("off")
    ax1.set_title("A. Heat Spillover (All Directions)", fontsize=9.8, fontweight="bold", color="#111111", loc="left", pad=4)

    r = 0.86
    dist = np.sqrt(3) * r + 0.06
    for ang in np.deg2rad(np.arange(6) * 60.0):
        nx, ny = dist * np.cos(ang), dist * np.sin(ang)
        ax1.add_patch(MplPolygon(_regular_hex_verts(nx, ny, r), closed=True, facecolor="#E5E7EB", edgecolor="#111111", lw=1.0, zorder=2))
        ax1.annotate(
            "",
            xy=(0.66 * np.cos(ang), 0.66 * np.sin(ang)),
            xytext=(1.36 * np.cos(ang), 1.36 * np.sin(ang)),
            arrowprops=dict(arrowstyle="->,head_width=0.25,head_length=0.30", color="#111111", lw=1.5),
            zorder=5,
        )

    ax1.add_patch(MplPolygon(_regular_hex_verts(0.0, 0.0, r), closed=True, facecolor="white", edgecolor="#111111", lw=1.8, zorder=3))
    ax1.text(0.0, 0.0, "Center\nBlock", fontsize=8.2, fontweight="bold", color="#111111", ha="center", va="center", zorder=6)
    ax1.text(0.0, 2.48, "Paved surrounding neighbors", fontsize=7.8, color="#374151", ha="center")
    ax1.text(0.0, -2.55, "Heat bleeds sideways from all 6 neighbors", fontsize=7.6, color="#111111", ha="center")

    # Subtle vertical divider
    fig.add_artist(plt.Line2D([0.485, 0.485], [0.10, 0.84], transform=fig.transFigure, color="#D1D5DB", lw=0.9))

    # Panel B: Clean stepped line slope + downhill solid arrow + crossed-out dashed uphill arrow
    ax2 = fig.add_axes([0.51, 0.10, 0.46, 0.74])
    ax2.set_xlim(0, 10)
    ax2.set_ylim(0, 6.0)
    ax2.axis("off")
    ax2.set_title("B. Flood Runoff (Higher Ground Only)", fontsize=9.8, fontweight="bold", color="#111111", loc="left", pad=4)

    tx = np.array([0.4, 2.9, 3.9, 6.4, 7.2, 9.6])
    ty = np.array([3.6, 3.5, 1.9, 1.9, 1.3, 1.2])
    ax2.fill_between(tx, 0.75, ty, color="#F3F4F6", zorder=1)
    ax2.plot(tx, ty, color="#111111", lw=1.6, zorder=3)

    # Simple rectangular buildings on each step
    for bx in [0.75, 1.45, 2.15]:
        ax2.add_patch(Rectangle((bx, 3.57), 0.45, 0.50, facecolor="#374151", edgecolor="#111111", lw=0.8, zorder=4))
    ax2.text(1.65, 4.35, "Higher Paved\nNeighbor", fontsize=8.0, fontweight="bold", color="#111111", ha="center", va="bottom")

    for bx in [4.25, 4.85, 5.45]:
        ax2.add_patch(Rectangle((bx, 1.92), 0.42, 0.46, facecolor="white", edgecolor="#111111", lw=1.0, zorder=4))
    ax2.text(5.15, 2.60, "Low-Lying\nCenter Block", fontsize=8.0, fontweight="bold", color="#111111", ha="center", va="bottom")

    for bx in [7.75, 8.55]:
        ax2.add_patch(Rectangle((bx, 1.28), 0.45, 0.44, facecolor="#D1D5DB", edgecolor="#111111", lw=0.8, zorder=4))
    ax2.text(8.45, 1.92, "Lower\nNeighbor", fontsize=7.8, color="#374151", ha="center", va="bottom")

    # Downhill solid arrow
    ax2.annotate(
        "",
        xy=(4.15, 2.35),
        xytext=(2.85, 3.85),
        arrowprops=dict(arrowstyle="->,head_width=0.30,head_length=0.35", color="#111111", lw=2.0, connectionstyle="arc3,rad=-0.22"),
        zorder=6,
    )
    ax2.text(3.75, 3.85, "Downhill\nrunoff", fontsize=8.0, fontweight="bold", color="#111111", ha="left", va="center")

    # Crossed-out dashed uphill arrow
    ax2.annotate(
        "",
        xy=(6.45, 1.88),
        xytext=(7.60, 1.55),
        arrowprops=dict(arrowstyle="->,head_width=0.22,head_length=0.28", color="#6B7280", lw=1.2, ls="--"),
        zorder=5,
    )
    ax2.plot([6.90, 7.18], [1.58, 1.86], color="#111111", lw=1.4, zorder=6)
    ax2.plot([6.90, 7.18], [1.86, 1.58], color="#111111", lw=1.4, zorder=6)
    ax2.text(7.25, 0.96, "No uphill flow", fontsize=7.4, color="#4B5563", ha="center")

    ax2.text(5.0, 0.20, "Runoff drains downhill only from higher paved neighbors", fontsize=7.6, color="#111111", ha="center")

    return _save_lightweight(fig, out_path, also_pdf=True, dpi=150)


def main() -> None:
    p1 = make_street_to_hex_figure(FIG_DIR / "fig_concept_1_street_to_hex.png")
    p2 = make_mpi_plus_figure(FIG_DIR / "fig_concept_2_mpi_plus.png")
    p3 = make_res8_vs_res7_figure(FIG_DIR / "fig_concept_3_res8_vs_res7.png")
    p4 = make_spillover_figure(FIG_DIR / "fig_concept_4_spatial_spillover.png")
    for p in (p1, p2, p3, p4):
        kb = p.stat().st_size / 1024.0
        print(f"  {p.name:38s} {kb:6.1f} KB")


if __name__ == "__main__":
    main()
