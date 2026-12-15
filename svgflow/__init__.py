"""Create SVG drawings, plots, and flow diagrams with Python."""

from .canvas import COLORMAPS, FLOW_THEMES, PALETTES, Canvas, Figure, Flow, FlowStyle, Plot, PlotStyle
from .dataframe_plots import DataFramePlots
from .external_figures import ExecutablePaths, import_svg_from_file, tex2svg
from .html_report import HtmlReport
from .presentation import SLIDE_THEMES, Presentation, Slide, SlideStyle
from .tables import TableStyle
from .text_metrics import FontSpec, available_fonts, register_font, text_width, wrap_text

__all__ = [
    "Canvas",
    "DataFramePlots",
    "ExecutablePaths",
    "Figure",
    "Flow",
    "FlowStyle",
    "FontSpec",
    "HtmlReport",
    "Plot",
    "PlotStyle",
    "Presentation",
    "Slide",
    "SlideStyle",
    "TableStyle",
    "available_fonts",
    "import_svg_from_file",
    "register_font",
    "tex2svg",
    "text_width",
    "wrap_text",
]

__version__ = "1.3.6"
