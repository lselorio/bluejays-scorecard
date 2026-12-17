"""Retrosheet data source package."""

from __future__ import annotations

from scorecard.sources.retrosheet.builder import (
    RetrosheetDataSource,
    build_scorecard_from_raw,
    build_scorecard_from_text,
)
from scorecard.sources.retrosheet.downloader import FetchResult, RetrosheetDownloader
from scorecard.sources.retrosheet.gamelog import (
    GameLogRecord,
    load_gamelogs,
    parse_gamelog_linescore,
)
from scorecard.sources.retrosheet.play_parser import (
    parse_pitches,
    parse_play,
    parse_retrosheet_count,
)
from scorecard.sources.retrosheet.raw_parser import (
    RawGame,
    iter_raw_games,
    load_parks,
    load_raw_game_at_offset,
    load_rosters,
    load_teams,
    parse_raw_games_from_text,
)

__all__ = [
    "FetchResult",
    "GameLogRecord",
    "RawGame",
    "RetrosheetDataSource",
    "RetrosheetDownloader",
    "build_scorecard_from_raw",
    "build_scorecard_from_text",
    "iter_raw_games",
    "load_gamelogs",
    "load_parks",
    "load_raw_game_at_offset",
    "load_rosters",
    "load_teams",
    "parse_gamelog_linescore",
    "parse_pitches",
    "parse_play",
    "parse_raw_games_from_text",
    "parse_retrosheet_count",
]
