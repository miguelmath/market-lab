"""Thin wrapper: runs the live page with the current sidebar settings."""

from ui import live_page
from ui.common import settings

live_page.page(settings())
