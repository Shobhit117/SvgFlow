"""Single-file HTML slide deck built with Presentation and Slide.

Run from the repository root:

    python docs/examples/presentation_deck.py

and open ``presentation_deck.html`` in a browser.
"""

import numpy as np

from svgflow import Flow, FlowStyle, Presentation

deck = Presentation(
    "Lead-Time Demand & Safety Stock",
    subtitle="Single-file SVG presentation generated with SvgFlow",
    theme="ocean",
    footer="SvgFlow Research · Q4 Review",
)

# 1. Title slide + automatic Table of Contents slide
deck.addTitleSlide(
    meta="Supply Chain Modeling · December 2026",
    notes=[
        "Welcome everyone — press H to hide the bottom control bar on the shared window.",
        "Hold-drag on the Current Slide preview (or press L) to beam the red laser pointer onto the audience screen.",
    ],
)
deck.addTocSlide("Outline", subtitle="Click any section to jump directly to its slide")

# 2. Section 1: Problem & Motivation
deck.addSection("Motivation & Tail Risk", label="sec:motivation")
s2 = deck.addSlide(
    "Why Tail Quantiles Matter",
    subtitle="Two demand processes with the same mean can need very different buffers",
    rows=3,
    cols=3,
    width_ratios=[1.8, 1, 1],
    notes=[
        "Emphasize that two SKUs with identical daily mean can diverge sharply at p95/p99 when orders arrive in bursts.",
        "Call out the -41% p95 quantile error reduction and 18.4% inventory buffer savings.",
    ],
)
s2.addBullets(
    [
        "Mean-variance approximations underestimate bursty multi-day lead-time spikes.",
        (
            "Direct discrete convolution captures exact compound tails:",
            [
                "Handles zero-inflated intermittent SKUs cleanly",
                "Preserves multi-modal lead-time distributions",
                "Runs in under 2 ms per SKU via FFT",
            ],
        ),
        "Every slide in this deck is a single composite SVG — see {ref:fig:pipeline} and {ref:tbl:hubs}.",
    ],
    row=0,
    col=0,
    rowspan=3,
    title="Key Findings",
    card=True,
)
metrics = [
    ("p95 Error Reduction", "-41%", "vs. normal approximation"),
    ("Safety Stock Saved", "18.4%", "at 98% fill-rate target"),
    ("Throughput", "540 SKUs/s", "single Python thread"),
]
for r, (heading, big, note) in enumerate(metrics):
    s2.addTextBox(
        f"{big}\n\n{note}",
        row=r,
        col=1,
        colspan=2,
        title=heading,
        size=22,
        weight="bold",
        align="center",
        valign="center",
        card=True,
    )

# 3. Section 2: Mixed slide: Flow diagram + Plot + bullets in one SVG
deck.addSection("Forecasting Pipeline", label="sec:pipeline")
s3 = deck.addSlide(
    "End-to-End Forecasting Pipeline",
    subtitle="Flow diagram, bullets and simulation plot composed in one Slide SVG",
    rows=2,
    cols=2,
    width_ratios=[1.05, 1.25],
    height_ratios=[0.95, 1.25],
    notes="Walk left-to-right across the 4 flowchart stages, then point the laser at the shaded tail-gap band above 95% service level.",
)

flow = s3.subflow(0, 0, colspan=2, caption="Four-stage convolution pipeline", label="fig:pipeline")
flow.addRow([
    ("hist", "Order History", "365-day SKU order log\nOutliers & stockout days filtered"),
    ("pmf", "Daily Demand\nPMF", "Non-parametric discrete PMF\nCaptures zero-inflation & spikes"),
    ("conv", "Lead-Time\nConvolution", "FFT compound lead-time sum\nRuntime: < 2 ms per SKU"),
    ("rop", "Reorder Point\n(p95 / p99)", "Exact target fill-rate quantile\nExported nightly to ERP"),
])

s3.addBullets(
    [
        "Daily demand and stochastic lead time are estimated independently.",
        "Compound demand sums random draws over the lead-time distribution.",
        "Policy curve on the right compares exact vs. Gaussian reorder levels.",
    ],
    row=1,
    col=0,
    title="Method Summary",
    card=True,
)

ax = s3.subplot(1, 1, x_range=(80, 99.5), y_range=(40, 220))
ax.easyAxes(directed=False, grid=True, ticks_per_unit=0.018)
sl = np.linspace(80, 99, 30)
exact = 55 + 1.8 * (sl - 80) + 0.34 * (sl - 80) ** 2
gauss = 55 + 2.4 * (sl - 80) + 0.11 * (sl - 80) ** 2
ax.addFillBetween(sl, gauss, exact, opacity=0.18, label="tail gap")
ax.addPlot(sl, exact, thickness=2.8, label="exact convolution")
ax.addPlot(sl, gauss, thickness=2.4, dashed=True, label="Gaussian approx.")
ax.addAxisLabels("Target service level (%)", "Reorder point (units)")
ax.addTitle("Safety stock curve")
ax.addLegend(anchor="NW")

# 4. Section 3: Regional Evaluation (Plots + Vector SVG Table)
deck.addSection("Regional Evaluation", label="sec:eval")
deck.addSubsection("Seasonal Hub Demand")
s4 = deck.addSlide("Warehouse Comparison", subtitle="Aligned subplots across regional hubs", rows=1, cols=2)
months = np.arange(1, 13)
for c, (hub, base, amp) in enumerate([("Central Hub", 120, 28), ("Coastal Hub", 95, 46)]):
    p = s4.subplot(0, c, x_range=(0.5, 12.5), y_range=(0, 200))
    p.easyAxes(directed=False, grid=True, ticks_per_unit=0.015)
    y = base + amp * np.sin((months - 2) * np.pi / 6)
    p.addBarPlot(months, y, bar_width=24, corner_radius=4, label="monthly demand")
    p.addHLine(float(np.mean(y)), dashed=True, label="annual mean")
    p.addAxisLabels("Month", "Units (thousands)")
    p.addTitle(hub)
    p.addLegend(anchor="NE")

deck.addSubsection("Benchmark Summary Table")
s_tbl = deck.addSlide(
    "Regional Service & Buffer Summary",
    subtitle="Pure vector SVG tables scale sharply and export cleanly via Inkscape",
    rows=1,
    cols=2,
    width_ratios=[1.45, 1],
)
s_tbl.addTable(
    {
        "Hub": ["Central", "Coastal", "Northern", "Portfolio Total"],
        "SKUs": [420, 315, 190, 925],
        "p95 Fill Rate": [0.982, 0.976, 0.989, 0.981],
        "Stock Saved": [-0.194, -0.171, -0.205, -0.184],
        "Latency (ms)": [1.42, 1.68, 1.19, 1.46],
    },
    0,
    0,
    formats={"p95 Fill Rate": "{:.1%}", "Stock Saved": "{:+.1%}"},
    title="Hub Metrics",
    lines="booktabs",
    bold_rows=[-1],
    caption="Exact convolution vs. Gaussian baseline (pipeline in {ref:fig:pipeline}).",
    label="tbl:hubs",
    card=True,
)
s_tbl.addBullets(
    [
        "Booktabs, horizontal, grid, outer or borderless table presets.",
        "Auto-aligned numeric columns with customizable per-column formats.",
        "Cross-references like {ref:tbl:hubs} and {ref:fig:pipeline} are clickable in HTML.",
    ],
    row=0,
    col=1,
    title="Vector Table Highlights",
    card=True,
)

deck.addSubsection("Heatmaps & Bubble Plots")
s_hb = deck.addSlide(
    "SKU Correlation Heatmap & Portfolio Bubble Chart",
    subtitle="Colorbar heatmaps and Plotly-style variable-size bubble charts with hover tooltips",
    rows=1,
    cols=2,
)
hm_ax = s_hb.subplot(0, 0, caption="Driver correlation matrix", label="fig:corr")
corr_mat = np.array([
    [1.00, 0.74, -0.42, 0.28],
    [0.74, 1.00, -0.51, 0.36],
    [-0.42, -0.51, 1.00, -0.64],
    [0.28, 0.36, -0.64, 1.00],
])
drivers = ["Demand", "Promo", "Lead Time", "Buffer"]
hm_ax.addHeatmap(
    corr_mat,
    x_labels=drivers,
    y_labels=drivers,
    cmap="coolwarm",
    vmin=-1,
    vmax=1,
    colorbar=True,
    colorbar_label="Correlation (r)",
    annotate="{:+.2f}",
)
hm_ax.addTitle("Feature correlations")

bub_ax = s_hb.subplot(0, 1, x_range=(2, 24), y_range=(90, 99.8), caption="Bubble area = annual SKU volume", label="fig:bubbles")
lt_days = [4, 7, 9, 12, 15, 18, 21]
fill_pct = [99.1, 98.4, 97.6, 96.8, 95.1, 93.4, 91.8]
volumes = [180, 520, 340, 890, 610, 430, 960]
unit_cost = [1.2, 1.8, 1.5, 2.4, 2.9, 3.3, 4.1]
bub_ax.addBubblePlot(
    lt_days,
    fill_pct,
    sizes=volumes,
    color=unit_cost,
    cmap="plasma",
    colorbar=True,
    colorbar_label="Unit cost ($)",
    size_range=(6, 24),
    size_label="Annual units (k)",
)
bub_ax.easyAxes(directed=False, grid=True, ticks_per_unit=0.015)
bub_ax.addAxisLabels("Mean lead time (days)", "Achieved fill rate (%)")
bub_ax.addTitle("Portfolio lead-time trade-off")

# 5. Section 4: Deployment, Themes & Raster Images
deck.addSection("Deployment & Media", label="sec:deploy")
standalone = Flow(340, 880, style=FlowStyle.theme("forest", text_size=17))
standalone.addGrid(
    [
        [None, "Fit Demand", None],
        ["Ingest ERP", None, "Publish Policy"],
        [None, "Fit Lead Time", None],
    ],
    connect=[
        ("Ingest ERP", "Fit Demand"),
        ("Ingest ERP", "Fit Lead Time"),
        ("Fit Demand", "Publish Policy"),
        ("Fit Lead Time", "Publish Policy"),
    ],
)
deck.addSlide("Zero-Coordinate Branching Flow Diagrams", subtitle="Built with Flow.addGrid(...) and embedded via canvas=...", canvas=standalone)

# 6. Per-slide theme override (e.g. dark mode "midnight", "carbon" or "dracula")
s6 = deck.addSlide(
    "Built-In Dark & Editorial Themes",
    subtitle="Pass theme='midnight' (or 'nord', 'paper', 'solarized', 'forest', 'dracula', ...) per deck or per slide",
    rows=1,
    cols=2,
    theme="midnight",
)
s6.addBullets(
    [
        "14 coordinated slide themes via theme='...'",
        ("Dark themes adapt every panel automatically:", [
            "Plot axes, tick labels, gridlines and legend boxes",
            "Flow diagram node fills, borders and arrowheads",
        ]),
        "Call SlideStyle.themes() to list all presets.",
    ],
    row=0,
    col=0,
    title="Zero-Config Dark Mode",
    card=True,
)
dark_ax = s6.subplot(0, 1, x_range=(0, 10), y_range=(0, 100))
dark_ax.easyAxes(directed=False, grid=True, ticks_per_unit=0.016)
t = np.linspace(0, 10, 40)
dark_ax.addPlot(t, 25 + 5.8 * t, thickness=2.8, label="neon sky")
dark_ax.addPlot(t, 50 + 28 * np.sin(t * 0.8), thickness=2.5, dashed=True, label="neon rose")
dark_ax.addAxisLabels("Iteration", "Score")
dark_ax.addTitle("Dark-themed subplot")
dark_ax.addLegend(anchor="NW")

# 7. Embedded raster images (base64 inside the slide SVG — still one HTML file).
#    addImageBox also accepts file paths ("photo.jpg"), raw bytes or PIL images.
s7 = deck.addSlide(
    "Embedded Raster Images",
    subtitle="NumPy arrays, PNG/JPEG files or bytes are inlined as base64 data URIs",
    rows=1,
    cols=2,
    width_ratios=[1.35, 1],
    notes="Images are embedded, not linked: the HTML and the Inkscape PDF export both stay self-contained.",
)
rng = np.random.default_rng(7)
weeks, skus = np.meshgrid(np.arange(52), np.arange(24))
demand = 0.5 + 0.35 * np.sin(2 * np.pi * (weeks - 4 * (skus % 5)) / 52) + 0.12 * rng.standard_normal(weeks.shape)
demand = np.clip(demand, 0, 1)
heat = np.stack([0.06 + 0.9 * demand, 0.25 + 0.5 * demand * (1 - demand) * 2, 0.55 * (1 - demand) + 0.2], axis=-1)
s7.addImageBox(heat, 0, 0, fit="stretch", smooth=False, title="Weekly demand heatmap (24 SKUs × 52 weeks)",
               caption="A (24, 52, 3) float array rendered with smooth=False", card=True)
yy, xx = np.mgrid[0:240, 0:320]
glow = np.exp(-((xx - 210) ** 2 + (yy - 90) ** 2) / 5000.0)
sky = np.stack([0.15 + 0.7 * glow + 0.1 * yy / 240, 0.25 + 0.5 * glow + 0.3 * yy / 240, 0.55 + 0.3 * glow], axis=-1)
sky[yy > 170 + 12 * np.sin(xx / 25)] = (0.12, 0.32, 0.22)
s7.addImageBox(np.clip(sky, 0, 1), 0, 1, title="Contain-fit picture", caption="Aspect ratio preserved inside the card", card=True)

deck.save("presentation_deck.html")
print("wrote presentation_deck.html")
