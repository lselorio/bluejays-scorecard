"""Tests for Retrosheet play string, pitch sequence, and spray parsers."""

from __future__ import annotations

from scorecard.models.enums import PitchResult, Trajectory
from scorecard.sources.retrosheet.play_parser import (
    is_strikeout_looking,
    parse_pitches,
    parse_play,
    parse_retrosheet_count,
)
from scorecard.sources.retrosheet.spray import build_batted_ball_info


def test_parse_pitches_with_pickoffs_fouls_and_looking_k() -> None:
    pitches = parse_pitches("1BC>FF*+2BC")
    assert len(pitches) == 6
    assert pitches[0].pickoff_throws == ["1"]
    assert pitches[0].result == PitchResult.BALL
    assert pitches[1].result == PitchResult.CALLED_STRIKE
    assert pitches[2].runner_going is True
    assert pitches[2].result == PitchResult.FOUL
    assert pitches[3].strikes_after == 2  # Foul with 2 strikes stays at 2
    assert pitches[4].blocked_by_catcher is True
    assert pitches[3].pickoff_throws == ["+2"]
    assert pitches[5].result == PitchResult.CALLED_STRIKE
    assert is_strikeout_looking(pitches) is True


def test_parse_pitches_swinging_k_and_count() -> None:
    pitches = parse_pitches("FBS")
    assert is_strikeout_looking(pitches) is False
    assert parse_retrosheet_count("32") == (3, 2)
    assert parse_retrosheet_count("??") == (None, None)


def test_parse_fielding_plays_and_dp() -> None:
    p1 = parse_play("63/G6")
    assert p1.fielding_sequence == [6, 3]
    assert p1.outs_in_basic_play == [0]
    assert p1.trajectory == Trajectory.GROUND_BALL
    assert p1.hit_location == "6"

    dp = parse_play("64(1)3/GDP/G6S")
    assert dp.fielding_sequence == [6, 4, 3]
    assert dp.outs_in_basic_play == [1, 0]
    assert "GDP" in dp.modifiers
    assert dp.trajectory == Trajectory.GROUND_BALL
    assert dp.hit_location == "6S"

    fo = parse_play("64(1)/FO/G6.3-H;B-1")
    assert fo.outs_in_basic_play == [1]  # Batter safe!
    assert len(fo.advances) == 2

    err = parse_play("6E3/G6.1-2")
    assert err.error_fielders == [3]
    assert err.outs_in_basic_play == []


def test_parse_compound_and_advances_with_error_negated_out() -> None:
    kp = parse_play("K+WP.B-1;2-3")
    assert kp.primary_event == "K"
    assert kp.secondary_events == ["WP"]
    assert kp.is_plate_appearance_event is True
    assert kp.advances[0].from_base == 0 and kp.advances[0].to_base == 1

    # Critical Retrosheet rule: 1X2(6E4) -> error negates out, runner is SAFE at 2B!
    safe_err = parse_play("S8/L8.2-H(E6/TH)(NR)(UR);1X2(6E4)")
    assert len(safe_err.advances) == 2
    a0, a1 = safe_err.advances
    assert a0.from_base == 2 and a0.to_base == 4
    assert a0.error_fielders == [6]
    assert a0.explicit_no_rbi is True
    assert a0.is_unearned is True
    assert a1.from_base == 1 and a1.to_base == 2
    assert a1.is_out is False  # Error negated out!
    assert a1.error_fielders == [4]

    # Genuine out on bases: 1X2(64)
    gen_out = parse_play("S8.1X2(64)")
    assert gen_out.advances[0].is_out is True
    assert gen_out.advances[0].fielders == [6, 4]

    # Putout after throwing error: BX3(95)(E5/TH) -> pure putout group (95) means runner IS out!
    out_with_err = parse_play("S5/BG25.BX3(95)(E5/TH)")
    assert out_with_err.advances[0].is_out is True
    assert out_with_err.advances[0].error_fielders == [5]
    assert 9 in out_with_err.advances[0].fielders

    # Dropped 3rd strike thrown out at 1B, including compound K23+SB2
    k23 = parse_play("K23")
    assert k23.primary_event == "K23"
    assert k23.fielding_sequence == [2, 3]

    k23_sb = parse_play("K23+SB2")
    assert k23_sb.primary_event == "K23"
    assert k23_sb.secondary_events == ["SB2"]
    assert k23_sb.fielding_sequence == [2, 3]


def test_parse_non_pa_and_interference() -> None:
    sb = parse_play("SB2;SB3")
    assert sb.is_plate_appearance_event is False
    assert sb.primary_event == "SB2"
    assert sb.secondary_events == ["SB3"]

    fle = parse_play("FLE2")
    assert fle.is_plate_appearance_event is False
    assert fle.error_fielders == [2]

    ci = parse_play("C/E2.1-2")
    assert ci.is_plate_appearance_event is True
    assert ci.error_fielders == [2]

    np = parse_play("NP")
    assert np.is_no_play is True
    assert np.is_plate_appearance_event is False


def test_spray_arc_vs_line() -> None:
    fly = parse_play("8/F8D")
    bb_fly = build_batted_ball_info(fly)
    assert bb_fly is not None
    assert bb_fly.render_style == "arc"
    assert bb_fly.spray_x == 0.0
    assert bb_fly.spray_y is not None and bb_fly.spray_y > 0.85

    grounder = parse_play("63/G6")
    bb_gb = build_batted_ball_info(grounder)
    assert bb_gb is not None
    assert bb_gb.render_style == "line"
    assert bb_gb.spray_x is not None and bb_gb.spray_x < 0  # SS is on left side

    walk = parse_play("W")
    assert build_batted_ball_info(walk) is None
