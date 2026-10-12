"""Thin wrapper: runs the robustness page with the current sidebar settings."""

from ui import robustness_page
from ui.common import settings

robustness_page.page(settings())
