"""Enumerations for the canonical baseball scorecard data model."""

from __future__ import annotations

from enum import Enum, IntEnum


class HalfInningSide(str, Enum):
    TOP = "top"
    BOTTOM = "bottom"


class GameType(str, Enum):
    REGULAR = "regular"
    WILDCARD = "wildcard"
    DIVISION_SERIES = "division_series"
    LCS = "lcs"
    WORLD_SERIES = "world_series"
    ALL_STAR = "all_star"
    UNKNOWN = "unknown"


class Position(IntEnum):
    P = 1
    C = 2
    FB = 3
    SB = 4
    TB = 5
    SS = 6
    LF = 7
    CF = 8
    RF = 9
    DH = 10
    PH = 11
    PR = 12

    @property
    def short_label(self) -> str:
        return {
            Position.P: "P",
            Position.C: "C",
            Position.FB: "1B",
            Position.SB: "2B",
            Position.TB: "3B",
            Position.SS: "SS",
            Position.LF: "LF",
            Position.CF: "CF",
            Position.RF: "RF",
            Position.DH: "DH",
            Position.PH: "PH",
            Position.PR: "PR",
        }[self]


class Hand(str, Enum):
    LEFT = "L"
    RIGHT = "R"
    SWITCH = "B"
    UNKNOWN = "?"


class PitchResult(str, Enum):
    BALL = "ball"
    CALLED_STRIKE = "called_strike"
    SWINGING_STRIKE = "swinging_strike"
    FOUL = "foul"
    FOUL_BUNT = "foul_bunt"
    MISSED_BUNT = "missed_bunt"
    FOUL_TIP = "foul_tip"
    FOUL_TIP_BUNT = "foul_tip_bunt"
    IN_PLAY = "in_play"
    HIT_BY_PITCH = "hit_by_pitch"
    INTENTIONAL_BALL = "intentional_ball"
    PITCHOUT = "pitchout"
    PITCHOUT_SWING = "pitchout_swing"
    PITCHOUT_FOUL = "pitchout_foul"
    PITCHOUT_IN_PLAY = "pitchout_in_play"
    AUTOMATIC_BALL = "automatic_ball"
    AUTOMATIC_STRIKE = "automatic_strike"
    NO_PITCH = "no_pitch"
    UNKNOWN = "unknown"


class Trajectory(str, Enum):
    GROUND_BALL = "ground_ball"
    LINE_DRIVE = "line_drive"
    FLY_BALL = "fly_ball"
    POP_UP = "pop_up"
    BUNT_GROUND = "bunt_ground"
    BUNT_POP = "bunt_pop"
    BUNT_LINE = "bunt_line"
    UNKNOWN = "unknown"


class OutcomeCategory(str, Enum):
    SINGLE = "single"
    DOUBLE = "double"
    TRIPLE = "triple"
    HOME_RUN = "home_run"
    GROUND_RULE_DOUBLE = "ground_rule_double"
    WALK = "walk"
    INTENTIONAL_WALK = "intentional_walk"
    HIT_BY_PITCH = "hit_by_pitch"
    STRIKEOUT_SWINGING = "strikeout_swinging"
    STRIKEOUT_LOOKING = "strikeout_looking"
    STRIKEOUT_UNKNOWN = "strikeout_unknown"
    OUT_IN_PLAY = "out_in_play"
    FIELDERS_CHOICE = "fielders_choice"
    REACHED_ON_ERROR = "reached_on_error"
    INTERFERENCE = "interference"
    SAC_FLY = "sac_fly"
    SAC_BUNT = "sac_bunt"
    NO_PA_INNING_ENDED = "no_pa_inning_ended"
    AUTOMATIC_RUNNER = "automatic_runner"


class AdvanceReason(str, Enum):
    BATTER_PLAY = "batter_play"
    STOLEN_BASE = "stolen_base"
    CAUGHT_STEALING = "caught_stealing"
    WILD_PITCH = "wild_pitch"
    PASSED_BALL = "passed_ball"
    BALK = "balk"
    PICKOFF = "pickoff"
    DEFENSIVE_INDIFFERENCE = "defensive_indifference"
    ERROR = "error"
    FIELDERS_CHOICE = "fielders_choice"
    OTHER_ADVANCE = "other_advance"
    AUTOMATIC_RUNNER = "automatic_runner"
    UNKNOWN = "unknown"


class SubKind(str, Enum):
    STARTER = "starter"
    PINCH_HITTER = "pinch_hitter"
    PINCH_RUNNER = "pinch_runner"
    PITCHER = "pitcher"
    DEFENSIVE_SUB = "defensive_sub"
    POSITION_SWITCH = "position_switch"
