"""High-level RetrosheetDataSource implementing the pluggable DataSource protocol."""

from __future__ import annotations

from pathlib import Path

from scorecard.config import Settings
from scorecard.models.game import GameSummary, PlayerRef, TeamInfo, VenueInfo
from scorecard.models.scorecard import Scorecard
from scorecard.sources.retrosheet.downloader import RetrosheetDownloader
from scorecard.sources.retrosheet.raw_parser import (
    RawGame,
    load_parks,
    load_raw_game_at_offset,
    load_rosters,
    load_teams,
    parse_raw_games_from_text,
)
from scorecard.sources.retrosheet.state_engine import RetrosheetSimulator
from scorecard.sources.uniforms import UniformStore
from scorecard.storage.index import GameCatalog


def build_scorecard_from_raw(
    raw_game: RawGame,
    *,
    rosters: dict[str, PlayerRef] | None = None,
    teams: dict[str, TeamInfo] | None = None,
    parks: dict[str, VenueInfo] | None = None,
    uniform_numbers: dict[tuple[str, str], str] | None = None,
    uniform_fallback: dict[str, str] | None = None,
) -> Scorecard:
    """Build a canonical Scorecard from an already-parsed RawGame."""
    sim = RetrosheetSimulator(
        raw_game,
        rosters=rosters,
        teams=teams,
        parks=parks,
        uniform_numbers=uniform_numbers,
        uniform_fallback=uniform_fallback,
    )
    return sim.run()


def build_scorecard_from_text(
    text: str,
    *,
    rosters: dict[str, PlayerRef] | None = None,
    teams: dict[str, TeamInfo] | None = None,
    parks: dict[str, VenueInfo] | None = None,
    source_file: str = "",
) -> list[Scorecard]:
    """Convenience helper to parse one or more games directly from Retrosheet event text."""
    raw_games = parse_raw_games_from_text(text, source_file=source_file)
    return [
        build_scorecard_from_raw(rg, rosters=rosters, teams=teams, parks=parks)
        for rg in raw_games
    ]


class RetrosheetDataSource:
    """Pluggable DataSource backed by local cached Retrosheet event files and SQLite catalog."""

    name = "retrosheet"

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or Settings.from_env()
        self.downloader = RetrosheetDownloader(self.settings)
        self.catalog = GameCatalog(self.settings.catalog_path)
        self._parks_cache: dict[str, VenueInfo] | None = None
        self._uniforms_cache: UniformStore | None = None
        self._rosters_cache: dict[int, dict[str, PlayerRef]] = {}
        self._teams_cache: dict[int, dict[str, TeamInfo]] = {}

    def get_uniforms(self) -> UniformStore:
        if self._uniforms_cache is None:
            self._uniforms_cache = UniformStore.load()
        return self._uniforms_cache

    def get_parks(self) -> dict[str, VenueInfo]:
        if self._parks_cache is None:
            self._parks_cache = load_parks(self.settings.parkcode_path)
        return self._parks_cache

    def _get_parks(self) -> dict[str, VenueInfo]:
        return self.get_parks()

    def _get_rosters(self, season: int) -> dict[str, PlayerRef]:
        if season not in self._rosters_cache:
            dirs = self.downloader.discover_roster_dirs(season)
            self._rosters_cache[season] = load_rosters(dirs)
        return self._rosters_cache[season]

    def _get_teams(self, season: int) -> dict[str, TeamInfo]:
        if season not in self._teams_cache:
            dirs = self.downloader.discover_roster_dirs(season)
            self._teams_cache[season] = load_teams(dirs)
        return self._teams_cache[season]

    def fetch_season(
        self,
        season: int,
        *,
        include_postseason: bool = True,
        include_gamelogs: bool = False,
        force: bool = False,
    ) -> list[Path]:
        self.downloader.fetch_season(
            season,
            include_postseason=include_postseason,
            include_gamelogs=include_gamelogs,
            force=force,
        )
        # Invalidate season caches if re-fetched
        self._rosters_cache.pop(season, None)
        self._teams_cache.pop(season, None)
        self._parks_cache = None

        files = self.downloader.discover_event_files(season)
        self.catalog.index_event_files(files, source=self.name)
        return files

    def reindex(self, season: int | None = None) -> int:
        files = self.downloader.discover_event_files(season)
        return self.catalog.index_event_files(files, source=self.name)

    def list_games(
        self,
        *,
        season: int | None = None,
        team: str | None = None,
        opponent: str | None = None,
        game_type: str | None = None,
    ) -> list[GameSummary]:
        return self.catalog.query_games(
            season=season,
            team=team,
            opponent=opponent,
            game_type=game_type,
        )

    def load_scorecard(self, game_id: str) -> Scorecard:
        summary = self.catalog.get_game(game_id)
        if summary is None:
            raise KeyError(f"Game '{game_id}' not found in catalog. Fetch/index the season first.")
        raw_game = load_raw_game_at_offset(Path(summary.file_path), summary.byte_offset)
        rosters = self._get_rosters(summary.season)
        teams = self._get_teams(summary.season)
        parks = self._get_parks()
        uniforms = self.get_uniforms()
        return build_scorecard_from_raw(
            raw_game,
            rosters=rosters,
            teams=teams,
            parks=parks,
            uniform_numbers=uniforms.get_season_map(summary.season),
            uniform_fallback=uniforms.get_season_fallback_map(summary.season),
        )
