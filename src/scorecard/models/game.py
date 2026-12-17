"""Game-level metadata, player, team, venue, and summary models."""

from __future__ import annotations

import datetime as dt

from pydantic import BaseModel, Field

from scorecard.models.enums import GameType, Hand


class PlayerRef(BaseModel):
    """Canonical reference to a player participating in a game."""

    player_id: str
    first_name: str = ""
    last_name: str = ""
    bats: Hand = Hand.UNKNOWN
    throws: Hand = Hand.UNKNOWN
    uniform_number: str | None = None

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}".strip() or self.player_id

    @property
    def display_name(self) -> str:
        if self.first_name and self.last_name:
            return f"{self.first_name[0]}. {self.last_name}"
        return self.last_name or self.first_name or self.player_id


class TeamInfo(BaseModel):
    team_id: str
    city: str = ""
    name: str = ""
    league: str = ""

    @property
    def full_name(self) -> str:
        combined = f"{self.city} {self.name}".strip()
        return combined or self.team_id


class VenueInfo(BaseModel):
    park_id: str
    name: str = ""
    city: str = ""
    state: str = ""

    @property
    def display_name(self) -> str:
        if self.name and self.city:
            return f"{self.name}, {self.city}"
        return self.name or self.park_id


class WeatherInfo(BaseModel):
    temp_f: int | None = None
    wind_direction: str | None = None
    wind_speed_mph: int | None = None
    sky: str | None = None
    field_condition: str | None = None
    precipitation: str | None = None


class Umpires(BaseModel):
    hp: str | None = None
    first: str | None = None
    second: str | None = None
    third: str | None = None
    lf: str | None = None
    rf: str | None = None


class GameMetadata(BaseModel):
    game_id: str
    source: str = "retrosheet"
    season: int
    date: dt.date
    doubleheader_number: int = 0
    game_type: GameType = GameType.REGULAR
    away_team: TeamInfo
    home_team: TeamInfo
    venue: VenueInfo
    start_time: str | None = None
    day_night: str | None = None
    duration_minutes: int | None = None
    attendance: int | None = None
    used_dh: bool = False
    weather: WeatherInfo = Field(default_factory=WeatherInfo)
    umpires: Umpires = Field(default_factory=Umpires)
    winning_pitcher_id: str | None = None
    losing_pitcher_id: str | None = None
    save_pitcher_id: str | None = None
    gwrbi_player_id: str | None = None
    raw_info: dict[str, str] = Field(default_factory=dict)


class GameSummary(BaseModel):
    """Lightweight index entry for searching and listing games."""

    game_id: str
    source: str
    season: int
    date: dt.date
    doubleheader_number: int = 0
    game_type: GameType = GameType.REGULAR
    away_team: str
    home_team: str
    park_id: str = ""
    away_score: int | None = None
    home_score: int | None = None
    file_path: str = ""
    byte_offset: int = 0
