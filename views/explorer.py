"""Thin wrapper: runs the explorer page with the current sidebar settings."""

from ui import explorer
from ui.common import settings

explorer.page(settings())
