"""Pitch, parsed play AST, runner advance, and substitution models."""

from __future__ import annotations

from pydantic import BaseModel, Field

from scorecard.models.enums import HalfInningSide, PitchResult, Position, SubKind, Trajectory


class PitchEvent(BaseModel):
    """A single pitch (plus any attached pickoff/runner annotations)."""

    seq: int
    raw_code: str
    result: PitchResult
    balls_after: int
    strikes_after: int
    runner_going: bool = False
    blocked_by_catcher: bool = False
    pickoff_throws: list[str] = Field(default_factory=list)


class RunnerAdvance(BaseModel):
    """Structured representation of a single runner movement in a play string."""

    from_base: int  # 0=batter, 1=1B, 2=2B, 3=3B
    to_base: int  # 1=1B, 2=2B, 3=3B, 4=Home
    is_out: bool = False
    fielders: list[int] = Field(default_factory=list)
    error_fielders: list[int] = Field(default_factory=list)
    is_unearned: bool = False
    is_team_unearned: bool = False
    explicit_rbi: bool = False
    explicit_no_rbi: bool = False
    modifiers: list[str] = Field(default_factory=list)
    raw: str = ""


class ParsedPlay(BaseModel):
    """Structured AST of a single Retrosheet play string."""

    raw_play: str
    primary_event: str
    secondary_events: list[str] = Field(default_factory=list)
    is_no_play: bool = False
    is_plate_appearance_event: bool = True
    fielding_sequence: list[int] = Field(default_factory=list)
    # List of (base_out, fielders_involved_up_to_that_out) from fielding sequence like 64(1)3
    outs_in_basic_play: list[int] = Field(default_factory=list)
    error_fielders: list[int] = Field(default_factory=list)
    primary_fielder: int | None = None
    trajectory: Trajectory = Trajectory.UNKNOWN
    hit_location: str | None = None
    modifiers: list[str] = Field(default_factory=list)
    advances: list[RunnerAdvance] = Field(default_factory=list)
    flags: list[str] = Field(default_factory=list)


class SubstitutionEvent(BaseModel):
    """Any lineup, pitching, or defensive substitution/position switch."""

    event_seq: int
    inning: int
    half: HalfInningSide
    team_side: int  # 0=away, 1=home
    player_id: str
    lineup_slot: int  # 1..9 (or 0 for pitcher when DH in use)
    position: Position
    replaces_player_id: str | None = None
    sub_kind: SubKind
