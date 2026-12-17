"""Application configuration and Retrosheet archive URLs."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

BLUE_JAYS_TEAM_ID = "TOR"
BLUE_JAYS_FIRST_SEASON = 1977

RETROSHEET_REGULAR_URL = "https://www.retrosheet.org/events/{year}eve.zip"
RETROSHEET_POSTSEASON_URL = "https://www.retrosheet.org/events/{year}post.zip"
RETROSHEET_ALLPOST_URL = "https://www.retrosheet.org/events/allpost.zip"
RETROSHEET_GAMELOG_URL = "https://www.retrosheet.org/gamelogs/gl{year}.zip"
RETROSHEET_PARKCODE_URL = "https://www.retrosheet.org/parkcode.txt"

# Fallback GitHub raw mirror (Chadwick Bureau) if needed for reference files
CHADWICK_RETROSHEET_BASE = "https://raw.githubusercontent.com/chadwickbureau/retrosheet/master"


@dataclass(frozen=True)
class Settings:
    """Filesystem and source configuration."""

    data_dir: Path
    default_team: str = BLUE_JAYS_TEAM_ID
    http_timeout_seconds: float = 60.0
    user_agent: str = "bluejays-scorecard/0.1.0 (+https://github.com/local/bluejays-scorecard)"

    @classmethod
    def from_env(cls, data_dir: Path | None = None) -> Settings:
        if data_dir is not None:
            resolved = data_dir
        else:
            env_dir = os.environ.get("SCORECARD_DATA_DIR")
            resolved = Path(env_dir) if env_dir else Path.cwd() / "data"
        return cls(data_dir=resolved)

    @property
    def retrosheet_dir(self) -> Path:
        return self.data_dir / "retrosheet"

    @property
    def zips_dir(self) -> Path:
        return self.retrosheet_dir / "zips"

    @property
    def extracted_dir(self) -> Path:
        return self.retrosheet_dir / "extracted"

    @property
    def gamelogs_dir(self) -> Path:
        return self.retrosheet_dir / "gamelogs"

    @property
    def parkcode_path(self) -> Path:
        return self.retrosheet_dir / "parkcode.txt"

    @property
    def catalog_path(self) -> Path:
        return self.data_dir / "catalog.sqlite"
