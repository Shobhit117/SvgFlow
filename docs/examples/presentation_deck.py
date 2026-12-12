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

# 1. Title slide
deck.addTitleSlide(meta="Supply Chain Modeling · December 2026")

# 2. Text + metric cards slide
s2 = deck.addSlide(
    "Why Tail Quantiles Matter",
    subtitle="Two demand processes with the same mean can need very different buffers",
    rows=3,
    cols=3,
    width_ratios=[1.8, 1, 1],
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
        "Every slide in this deck is a single composite SVG embedded in one HTML file.",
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

# 3. Mixed slide: Flow diagram + Plot + bullets in one SVG
s3 = deck.addSlide(
    "End-to-End Forecasting Pipeline",
    subtitle="Flow diagram, bullets and simulation plot composed in one Slide SVG",
    rows=2,
    cols=2,
    width_ratios=[1.05, 1.25],
    height_ratios=[0.95, 1.25],
)

flow = s3.subflow(0, 0, colspan=2)
cx_positions = [150, 440, 740, 1030]
labels = ["Order History", "Daily Demand\nPMF", "Lead-Time\nConvolution", "Reorder Point\n(p95 / p99)"]
ids = ["hist", "pmf", "conv", "rop"]
for nid, cx, lbl in zip(ids, cx_positions, labels):
    flow.addNode(nid, cx, flow.height / 2, shape=("rectangle", 74, 200, 12), label=lbl)
for a, b in zip(ids, ids[1:]):
    flow.addEdge(a, b, directed=True)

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

# 4. Side-by-side plots slide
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

# 5. Reusing any existing standalone Canvas / Flow as a slide
standalone = Flow(340, 880, style=FlowStyle.theme("forest", text_size=17, node_shape=("rectangle", 66, 175, 12)))
standalone.addNode("ingest", 130, 170, label="Ingest ERP")
standalone.addNode("fit", 440, 90, label="Fit Demand")
standalone.addNode("lt", 440, 250, label="Fit Lead Time")
standalone.addNode("opt", 750, 170, label="Publish Policy")
standalone.addEdge("ingest", "fit", directed=True)
standalone.addEdge("ingest", "lt", directed=True)
standalone.addEdge("fit", "opt", directed=True)
standalone.addEdge("lt", "opt", directed=True)
deck.addSlide("Deploying Existing SvgFlow Figures", subtitle="Pass any Plot, Flow, Figure or Canvas via canvas=...", canvas=standalone)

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

deck.save("presentation_deck.html")
print("wrote presentation_deck.html")
