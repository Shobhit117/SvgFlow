"""Interactive, single-file HTML report from tables (no pandas required).

Run from the repository root:

    python docs/examples/dataframe_report.py

and open ``dataframe_report.html`` in a browser. With pandas installed you can
pass a ``DataFrame`` anywhere a dict of columns is used below.
"""

import datetime as dt
import math
import random

from svgflow import DataFramePlots, Figure, HtmlReport, PlotStyle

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


def histogram(key, rows):
    """Custom renderer: any svgflow Canvas can be a panel."""
    fig = Figure(300, 640, rows=1, cols=2, style=PlotStyle.scaled(12), background="white",
                 title=f"{key['model']} on {key['dataset']}")
    values = rows["train loss"]
    left = fig.subplot(0, 0, x_range=(0, 50), y_range=(0, 2.5))
    left.easyAxes(directed=False, ticks_per_unit=0.02)
    left.addPlot(rows["epoch"], values, thickness=2)
    left.addAxisLabels("epoch", "loss")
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
                             name="Training runs", ylabel="value"))
report.addTab(DataFramePlots(survey, keys=["year", "team"], x="answer", y=["yes", "no"], kind="bar",
                             name="Survey (bars)", ylabel="% of answers"))
report.addTab(DataFramePlots(runs, keys=["model", "dataset"], render=histogram, name="Custom render"))
report.save("dataframe_report.html")
print("wrote dataframe_report.html")
