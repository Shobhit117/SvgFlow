"""Interactive, single-file HTML report from tables (no pandas required).

Run from the repository root:

    python docs/examples/dataframe_report.py

and open ``dataframe_report.html`` in a browser. With pandas installed you can
pass a ``DataFrame`` anywhere a dict of columns is used below.
"""

import datetime as dt
import math
import random

from svgflow import DataFramePlots, Figure, Flow, FlowStyle, HtmlReport, PlotStyle

random.seed(7)

# --- Table 1: monthly sales, keys region -> product -> channel --------------
sales = {"region": [], "product": [], "channel": [], "month": [], "revenue": [], "target": []}
for region in ["Europe", "Asia", "Americas"]:
    for product in ["Widget", "Gadget", "Gizmo"]:
        if region == "Asia" and product == "Gizmo":
            continue  # not every combination exists: menus adapt to the hierarchy
        for channel in ["Online", "Retail"]:
            level = random.uniform(50, 150)
            for m in range(24):
                sales["region"].append(region)
                sales["product"].append(product)
                sales["channel"].append(channel)
                sales["month"].append(dt.date(2023 + m // 12, m % 12 + 1, 1))
                sales["revenue"].append(round(level * (1 + 0.3 * math.sin(m / 3)) + random.gauss(0, 8), 1))
                sales["target"].append(round(level * 1.05, 1))

# --- Table 2: experiment curves, keys model -> dataset -> seed --------------
runs = []
for model in ["small", "large"]:
    for dataset in ["cifar", "imagenet"]:
        for seed in range(3):
            rate = (0.06 if model == "large" else 0.04) * (1.4 if dataset == "cifar" else 1)
            for epoch in range(0, 51, 2):
                loss = 2.3 * math.exp(-rate * epoch) + 0.1 + random.gauss(0, 0.02)
                acc = None if epoch == 20 and seed == 1 else 1 - loss / 2.6  # a gap in one curve
                runs.append({"model": model, "dataset": dataset, "seed": seed, "epoch": epoch,
                             "train loss": loss, "accuracy": acc})

# --- Table 3: categorical x and grouped bars ---------------------------------
survey = {"year": [], "team": [], "answer": [], "yes": [], "no": []}
for year in [2024, 2025]:
    for team in ["Platform", "Data", "Mobile"]:
        for answer in ["Clear goals", "Good tooling", "Fast reviews", "Enough focus time"]:
            survey["year"].append(year)
            survey["team"].append(team)
            survey["answer"].append(answer)
            yes = random.randint(30, 90)
            survey["yes"].append(yes)
            survey["no"].append(100 - yes)


# --- Table 4: parameter sweep with slider bars -------------------------------
waves = {"wave": [], "damping": [], "freq": [], "phase": [], "t": [], "signal": [], "envelope": []}
ts = [round(i * 0.125, 3) for i in range(65)]  # 0 .. 8
for wave in ["Damped cosine", "Square-modulated"]:
    for damping in [0.0, 0.1, 0.2, 0.3, 0.4, 0.5]:
        for freq in [1, 2, 3]:
            for phase in [0.0, 0.8, 1.6]:
                for t in ts:
                    env = math.exp(-damping * t)
                    osc = math.cos(freq * t + phase)
                    if wave == "Square-modulated":
                        osc *= 0.65 + 0.35 * math.cos(2.5 * freq * t)
                    waves["wave"].append(wave)
                    waves["damping"].append(damping)
                    waves["freq"].append(freq)
                    waves["phase"].append(phase)
                    waves["t"].append(t)
                    waves["signal"].append(round(env * osc, 4))
                    waves["envelope"].append(round(env, 4))


def histogram(key, rows):
    """Custom renderer: any svgflow Canvas can be a panel."""
    fig = Figure(300, 640, rows=1, cols=2, style=PlotStyle.scaled(12), background="white",
                 title=f"{key['model']} on {key['dataset']}")
    values = rows["train loss"]
    left = fig.subplot(0, 0, x_range=(0, 50), y_range=(0, 2.5))
    left.easyAxes(directed=False, ticks_per_unit=0.02)
    for seed in sorted(set(rows["seed"])):
        xs = [e for e, s in zip(rows["epoch"], rows["seed"]) if s == seed]
        ys = [v for v, s in zip(values, rows["seed"]) if s == seed]
        left.addPlot(xs, ys, thickness=1.8, label=f"seed {seed}")
    left.addAxisLabels("epoch", "loss")
    left.addLegend(anchor="NE")
    right = fig.subplot(0, 1, x_range=(0, 2.5), y_range=(0, 30))
    right.easyAxes(directed=False, ticks_per_unit=0.02)
    counts = [sum(1 for v in values if b / 4 <= v < (b + 1) / 4) for b in range(10)]
    right.addBarPlot([b / 4 + 0.125 for b in range(10)], counts, bar_width=20)
    right.addAxisLabels("loss", "count")
    return fig


report = HtmlReport("SvgFlow table report", description="Pick values in the menus; the plots update instantly.\nEverything (data, plots, script) lives in this one HTML file.")
# One plot at a time: every key has a drop-down.
report.addTab(DataFramePlots(sales, keys=["region", "product", "channel"], x="month", y=["revenue", "target"],
                             name="Sales (one plot)", ylabel="revenue (k$)"))
# Menus for the first two keys; all channels are shown side by side.
report.addTab(DataFramePlots(sales, keys=["region", "product", "channel"], x="month", y="revenue",
                             dropdowns=2, sharey=True, width=520, height=340, kind="line+markers",
                             name="Sales (all channels)"))
# Menu for the model only; a grid with every dataset x seed.
report.addTab(DataFramePlots(runs, keys=["model", "dataset", "seed"], x="epoch", y=["train loss", "accuracy"],
                             dropdowns=1, width=420, height=300, style=PlotStyle.scaled(12), columns=3,
                             name="Training runs", ylabel="value"),
              caption="Training loss and accuracy curves across models, datasets and random seeds.",
              label="fig:training")
report.addTab(DataFramePlots(survey, keys=["year", "team"], x="answer", y=["yes", "no"], kind="bar",
                             name="Survey (bars)", ylabel="% of answers"))
report.addTab(DataFramePlots(runs, keys=["model", "dataset"], render=histogram, name="Custom render"))
# Dropdown for wave type + slider bars for numeric parameters (damping, freq, phase).
report.addTab(DataFramePlots(waves, keys=["wave", "damping", "freq", "phase"], x="t", y=["signal", "envelope"],
                             sliders=True, y_range=(-1.1, 1.1), theme="ocean",
                             name="Parameter sliders", ylabel="amplitude",
                             description="Drag the sliders (or click \u2039 \u203a) to morph the curve in real time."))

# Structured summary tab: numbered sections, sortable native HTML tables, static Flow figure & {ref:...} links.
report.addTab(
    name="Tables & summary",
    description="Click any table column header to sort, or click cross-references to jump across sections and tabs.",
)
report.addSection("Executive Summary", label="sec:summary")
report.addText(
    "This tab combines numbered sections, native HTML tables ({ref:tbl:sales} and {ref:tbl:models}), "
    "a static architecture diagram ({ref:fig:pipeline}), and a cross-tab reference back to {ref:fig:training}."
)

pipe = Flow(150, 620, style=FlowStyle.theme("ocean", text_size=14, node_shape=("rectangle", 54, 150, 10)))
for nid, cx, lbl in [("raw", 105, "Raw Tables"), ("agg", 310, "Group & Format"), ("out", 515, "Single-File HTML")]:
    pipe.addNode(nid, cx, 75, label=lbl)
pipe.addEdge("raw", "agg", directed=True)
pipe.addEdge("agg", "out", directed=True)
report.addFigure(pipe, caption="Report generation pipeline.", label="fig:pipeline")

report.addSubsection("Regional Sales Rollup")
sales_summary = {"Region": [], "Product": [], "Revenue (k$)": [], "Target (k$)": [], "Attainment": []}
for region in ["Europe", "Asia", "Americas"]:
    for product in ["Widget", "Gadget", "Gizmo"]:
        idxs = [i for i, (r, p) in enumerate(zip(sales["region"], sales["product"])) if r == region and p == product]
        if not idxs:
            continue
        rev = sum(sales["revenue"][i] for i in idxs)
        tgt = sum(sales["target"][i] for i in idxs)
        sales_summary["Region"].append(region)
        sales_summary["Product"].append(product)
        sales_summary["Revenue (k$)"].append(rev)
        sales_summary["Target (k$)"].append(tgt)
        sales_summary["Attainment"].append(rev / tgt)
tot_rev = sum(sales_summary["Revenue (k$)"])
tot_tgt = sum(sales_summary["Target (k$)"])
sales_summary["Region"].append("Total")
sales_summary["Product"].append("All products")
sales_summary["Revenue (k$)"].append(tot_rev)
sales_summary["Target (k$)"].append(tot_tgt)
sales_summary["Attainment"].append(tot_rev / tot_tgt)

report.addTable(
    sales_summary,
    caption="24-month revenue vs. target by region and product (click any column header to sort).",
    label="tbl:sales",
    formats={"Revenue (k$)": "${:,.1f}", "Target (k$)": "${:,.1f}", "Attainment": "{:.1%}"},
    bold_rows=[-1],
)

report.addSection("Model Benchmark Table", label="sec:models")
model_rows = []
for model in ["small", "large"]:
    for dataset in ["cifar", "imagenet"]:
        final = [r for r in runs if r["model"] == model and r["dataset"] == dataset and r["epoch"] == 50]
        mean_loss = sum(r["train loss"] for r in final) / len(final)
        mean_acc = sum(r["accuracy"] for r in final if r["accuracy"] is not None) / len(final)
        model_rows.append({
            "Model": model,
            "Dataset": dataset,
            "Seeds": len(final),
            "Final Loss": mean_loss,
            "Final Accuracy": mean_acc,
        })
report.addTable(
    model_rows,
    caption="Epoch-50 mean metrics across seeds (full curves in {ref:fig:training}).",
    label="tbl:models",
    lines="booktabs",
    formats={"Final Loss": "{:.3f}", "Final Accuracy": "{:.2%}"},
)

report.save("dataframe_report.html")
print("wrote dataframe_report.html")
