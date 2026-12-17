"""Local web application for browsing Blue Jays scorecards and exporting SVG/PDF."""

from __future__ import annotations

from scorecard.web.app import create_app

__all__ = ["create_app"]
