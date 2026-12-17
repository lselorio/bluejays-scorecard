"""Canonical baseball scorecard grid, basepath, lineup, and box score models."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from scorecard.models.enums import (
    AdvanceReason,
    Hand,
    OutcomeCategory,
    Position,
    SubKind,
    Trajectory,
)
from scorecard.models.events import PitchEvent, SubstitutionEvent
from scorecard.models.game import GameMetadata, PlayerRef, TeamInfo


class BattedBallInfo(BaseModel):
    """Structured batted-ball trajectory and spray location for drawing onto the miniature field."""

    trajectory: Trajectory = Trajectory.UNKNOWN
    render_style: Literal["arc", "line", "none"] = "none"
    hit_location_code: str | None = None
    primary_fielder: int | None = None
    fielding_sequence: list[int] = Field(default_factory=list)
    # Normalized coordinates: home=(0.0, 0.0), CF wall=(0.0, 1.0), LF line~(-0.7, 0.7), RF line~(0.7, 0.7)
    spray_x: float | None = None
    spray_y: float | None = None
    is_home_run: bool = False
    is_bunt: bool = False
    is_infield_fly: bool = False


class BasepathSegment(BaseModel):
    """One leg of a runner's journey around the diamond inside their originating cell."""

    from_base: int  # 0=Home(batter), 1=1B, 2=2B, 3=3B
    to_base: int  # 1=1B, 2=2B, 3=3B, 4=Home(scored)
    is_out: bool = False
    out_number: int | None = None  # 1, 2, or 3
    reason: AdvanceReason
    notation: str
    event_seq: int
    caused_by_batter_slot: int | None = None
    caused_by_player_id: str | None = None
    runner_player_id: str
    scored: bool = False
    is_unearned: bool = False
    is_team_unearned: bool = False
    error_fielders: list[int] = Field(default_factory=list)


class ScorecardCell(BaseModel):
    """One box on the scorecard grid: (lineup_slot, column_index)."""

    cell_id: str
    inning: int
    column_index: int  # 1-based column (splits when team bats around)
    lineup_slot: int  # 1..9
    batter_id: str
    pitcher_id: str
    batting_hand: Hand = Hand.UNKNOWN
    pitching_hand: Hand = Hand.UNKNOWN
    event_seq_start: int
    event_seq_end: int

    # Pre-PA context
    outs_before: int
    runners_before: dict[int, str] = Field(default_factory=dict)

    # Pitch-by-pitch & 3x2 top-left count box
    pitches: list[PitchEvent] = Field(default_factory=list)
    final_balls: int | None = None  # 0..3 -> fills top row of 3x2 count grid
    final_strikes: int | None = None  # 0..2 -> fills bottom row of 3x2 count grid
    two_strike_fouls: int = 0  # Foul balls hit with 2 strikes already on the count

    # Primary PA outcome
    outcome_category: OutcomeCategory
    primary_notation: str
    raw_play_strings: list[str] = Field(default_factory=list)
    batted_ball: BattedBallInfo | None = None
    fielders_involved: list[int] = Field(default_factory=list)
    error_fielders: list[int] = Field(default_factory=list)
    rbi: int = 0  # Top-center of at-bat square
    outs_on_pa: list[int] = Field(default_factory=list)  # All out numbers on this PA
    batter_out_number: int | None = None  # Top-right circle: out number if THIS player was put out

    # Complete diamond journey for THIS batter/runner
    basepath: list[BasepathSegment] = Field(default_factory=list)
    reached_base: bool = False
    scored: bool = False
    is_unearned_run: bool = False
    left_on_base: bool = False
    stranded_base: int | None = None
    is_automatic_runner: bool = False

    # Scorecard visual markers
    is_inning_ending_cell: bool = False
    pitching_change_before: str | None = None
    pitching_change_after: str | None = None
    pinch_hitter_entered: bool = False
    pinch_runner_id: str | None = None
    pinch_runner_at_base: int | None = None
    comments: list[str] = Field(default_factory=list)


class InningColumn(BaseModel):
    """One vertical column on a team's scorecard grid, with bottom-of-inning summary metrics."""

    column_index: int
    inning: int
    is_continuation: bool = False
    runs: int = 0
    hits: int = 0
    defensive_errors: int = 0  # Errors committed by opposing defense during this half-inning
    lob: int = 0
    strikeouts: int = 0
    walks: int = 0  # Includes IBB
    intentional_walks: int = 0


class PositionChange(BaseModel):
    position: Position
    inning: int
    event_seq: int


class LineupAppearance(BaseModel):
    """One player's entry in a batting order slot (starter or substitute)."""

    player_id: str
    lineup_slot: int  # 1..9, or 0 for pitcher when DH in use
    initial_position: Position
    positions: list[PositionChange] = Field(default_factory=list)
    entered_inning: int = 1
    entered_event_seq: int = 0
    entry_kind: SubKind = SubKind.STARTER


class LineupSlotHistory(BaseModel):
    slot: int  # 0..9
    entries: list[LineupAppearance] = Field(default_factory=list)


class BatterLine(BaseModel):
    player_id: str
    lineup_slot: int
    pa: int = 0
    ab: int = 0
    r: int = 0
    h: int = 0
    rbi: int = 0
    doubles: int = 0
    triples: int = 0
    hr: int = 0
    bb: int = 0
    ibb: int = 0
    so: int = 0
    hbp: int = 0
    sh: int = 0
    sf: int = 0
    gidp: int = 0
    sb: int = 0
    cs: int = 0
    errors: int = 0


class PitcherLine(BaseModel):
    player_id: str
    appearance_order: int
    entered_inning: int = 1
    outs_recorded: int = 0
    bf: int = 0
    h: int = 0
    r: int = 0
    er: int = 0
    bb: int = 0
    ibb: int = 0
    so: int = 0
    hr: int = 0
    hbp: int = 0
    wp: int = 0
    bk: int = 0
    pitches: int = 0
    strikes: int = 0
    inherited_runners: int = 0
    inherited_runners_scored: int = 0
    decision: str | None = None  # "W", "L", "S"

    @property
    def ip_display(self) -> str:
        full_innings, rem_outs = divmod(self.outs_recorded, 3)
        return f"{full_innings}.{rem_outs}"


class TeamTotals(BaseModel):
    ab: int = 0
    r: int = 0
    h: int = 0
    rbi: int = 0
    doubles: int = 0
    triples: int = 0
    hr: int = 0
    bb: int = 0
    ibb: int = 0
    so: int = 0
    hbp: int = 0
    sh: int = 0
    sf: int = 0
    gidp: int = 0
    sb: int = 0
    cs: int = 0
    lob: int = 0
    errors: int = 0  # Defensive errors committed BY this team
    er_allowed: int = 0


class TeamScorecard(BaseModel):
    """Everything rendered on one team's scorecard sheet (matches scorecard2020_blue.pdf)."""

    team: TeamInfo
    lineup_slots: list[LineupSlotHistory] = Field(default_factory=list)
    inning_columns: list[InningColumn] = Field(default_factory=list)
    cells: list[ScorecardCell] = Field(default_factory=list)
    batters: list[BatterLine] = Field(default_factory=list)
    pitchers: list[PitcherLine] = Field(default_factory=list)  # Same team's pitchers
    substitutions: list[SubstitutionEvent] = Field(default_factory=list)
    totals: TeamTotals = Field(default_factory=TeamTotals)


class BoxScore(BaseModel):
    away_linescore: list[int] = Field(default_factory=list)
    home_linescore: list[int] = Field(default_factory=list)
    away_totals: TeamTotals = Field(default_factory=TeamTotals)
    home_totals: TeamTotals = Field(default_factory=TeamTotals)
    winning_pitcher_id: str | None = None
    losing_pitcher_id: str | None = None
    save_pitcher_id: str | None = None


class Scorecard(BaseModel):
    """Top-level canonical representation of a complete baseball game scorecard."""

    metadata: GameMetadata
    players: dict[str, PlayerRef] = Field(default_factory=dict)
    away: TeamScorecard
    home: TeamScorecard
    box_score: BoxScore
    warnings: list[str] = Field(default_factory=list)
