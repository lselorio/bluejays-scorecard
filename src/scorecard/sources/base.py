"""Protocol defining a pluggable play-by-play data source (Retrosheet, MLB Stats API, etc.)."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol, runtime_checkable

from scorecard.models.game import GameSummary
from scorecard.models.scorecard import Scorecard


@runtime_checkable
class DataSource(Protocol):
    """Source-agnostic interface for fetching, listing, and parsing games into Scorecards."""

    name: str

    def fetch_season(
        self,
        season: int,
        *,
        include_postseason: bool = True,
        include_gamelogs: bool = False,
        force: bool = False,
    ) -> list[Path]:
        """Download and cache raw data files for a season."""
        ...

    def list_games(
        self,
        *,
        season: int | None = None,
        team: str | None = None,
    ) -> list[GameSummary]:
        """List available games matching optional season and team filters."""
        ...

    def load_scorecard(self, game_id: str) -> Scorecard:
        """Parse and return the canonical Scorecard for a single game."""
        ...
