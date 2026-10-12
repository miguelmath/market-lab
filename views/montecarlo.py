"""Thin wrapper: runs the montecarlo page with the current sidebar settings."""

from ui import montecarlo_page
from ui.common import settings

montecarlo_page.page(settings())
