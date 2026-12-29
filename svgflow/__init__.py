"""Create SVG drawings, plots, and flow diagrams with Python."""

from ._palettes import COLORMAPS, FLOW_THEMES, PALETTES
from .agent_skill import get_skill_text, install_skill, skill_path
from .canvas import Canvas
from .dataframe_plots import DataFramePlots
from .external_figures import ExecutablePaths, import_svg_from_file, tex2svg
from .figure import Figure
from .flow import Flow, FlowStyle
from .html_report import HtmlReport
from .plot import Plot, PlotStyle
from .presentation import Presentation
from .report_style import REPORT_THEMES, ReportStyle
from .slide import SLIDE_THEMES, Slide, SlideStyle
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
    "ReportStyle",
    "Slide",
    "SlideStyle",
    "TableStyle",
    "available_fonts",
    "get_skill_text",
    "import_svg_from_file",
    "install_skill",
    "register_font",
    "skill_path",
    "tex2svg",
    "text_width",
    "wrap_text",
]

__version__ = "1.6.1"
