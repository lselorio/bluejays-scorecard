"""Tests for stateful simulation engine and canonical scorecard builder."""

from __future__ import annotations

from scorecard.models.enums import AdvanceReason, OutcomeCategory
from scorecard.models.scorecard import Scorecard
from scorecard.sources.retrosheet.builder import build_scorecard_from_text
from scorecard.verification.validator import validate_invariants

# Synthetic 2-inning game exercising:
# - Diamond basepath stitching (1B -> SB2 -> 6-3 to 3B -> SF8 scores)
# - Pinch runner (run credited to PR while diamond journey stays in original cell)
# - Mid-PA CS2(26) for 3rd out (batter doesn't burn PA and leads off next inning)
# - Dropped third strike (K+WP.B-1)
# - Stretch-out on hit (S8.BX2(86))
# - Batting around in an inning (10 batters -> continuation column)
# - Extra-inning automatic runner (radj)
RICH_GAME_TEXT = """id,TOR202407010
version,2
info,visteam,NYA
info,hometeam,TOR
info,site,TOR02
info,date,2024/07/01
info,number,0
info,usedh,true
info,wp,gausk001
info,lp,coleg001
start,vis01,"Vis One",0,1,8
start,vis02,"Vis Two",0,2,6
start,vis03,"Vis Three",0,3,3
start,vis04,"Vis Four",0,4,9
start,vis05,"Vis Five",0,5,5
start,vis06,"Vis Six",0,6,7
start,vis07,"Vis Seven",0,7,4
start,vis08,"Vis Eight",0,8,2
start,vis09,"Vis Nine",0,9,10
start,coleg001,"Gerrit Cole",0,0,1
start,hom01,"Hom One",1,1,7
start,hom02,"Hom Two",1,2,6
start,hom03,"Hom Three",1,3,3
start,hom04,"Hom Four",1,4,9
start,hom05,"Hom Five",1,5,5
start,hom06,"Hom Six",1,6,8
start,hom07,"Hom Seven",1,7,4
start,hom08,"Hom Eight",1,8,2
start,hom09,"Hom Nine",1,9,10
start,gausk001,"Kevin Gausman",1,0,1
play,1,0,vis01,21,BBCX,S8/L8
play,1,0,vis02,10,B,SB2
play,1,0,vis02,12,B.CSX,63/G6.2-3
play,1,0,vis03,01,FX,8/SF/F8.3-H
play,1,0,vis04,02,CBC,K
play,1,1,hom01,31,BBBCB,W
play,1,1,hom02,02,CSS,K+WP.B-1;1-2
play,1,1,hom03,10,BX,S8/L8.2-H;1-3
play,1,1,hom04,00,X,S9/G9.3-H;1-2
play,1,1,hom05,22,BBFSX,D7/L7.2-H;1-3
play,1,1,hom06,11,BCX,HR/7.3-H;2-H
play,1,1,hom07,01,CX,63/G6
play,1,1,hom08,10,BX,S8/L8.BX2(86)
play,1,1,hom09,32,BBFFFB,W
play,1,1,hom01,00,X,43/G4
play,2,0,vis05,11,BCX,S7/L7
sub,vispr,"Speedy Sub",0,5,12
play,2,0,vis06,10,B,CS2(26)
play,2,0,vis06,02,CSS,K
play,2,0,vis07,21,BBCX,S9/L9
play,2,0,vis08,10,B,CS2(26)
radj,hom01,2
play,2,1,hom02,11,BCX,S8/L8.2-H(UR)
data,er,coleg001,6
data,er,gausk001,1
"""


def test_full_game_simulation_and_scorecard_semantics() -> None:
    scorecards = build_scorecard_from_text(RICH_GAME_TEXT)
    assert len(scorecards) == 1
    sc = scorecards[0]

    # Internal invariants must pass 100%
    report = validate_invariants(sc)
    assert report.passed, [i.message for i in report.issues]

    # Check scores: Away scored 1 (top 1), Home scored 6 (bot 1) + 1 walk-off AR run (bot 2) = 7
    assert sc.box_score.away_linescore == [1, 0]
    assert sc.box_score.home_linescore == [6, 1]
    assert sc.away.totals.r == 1
    assert sc.home.totals.r == 7

    # 1. Verify vis01 diamond journey across 3 batters: 1B -> SB2 -> 6-3 to 3B -> SF8 scores
    vis01_cell = sc.away.cells[0]
    assert vis01_cell.batter_id == "vis01"
    assert vis01_cell.scored is True
    assert [(s.from_base, s.to_base, s.reason) for s in vis01_cell.basepath] == [
        (0, 1, AdvanceReason.BATTER_PLAY),
        (1, 2, AdvanceReason.STOLEN_BASE),
        (2, 3, AdvanceReason.BATTER_PLAY),
        (3, 4, AdvanceReason.BATTER_PLAY),
    ]

    # 2. Verify vis04 struck out looking (CBC -> ꓘ) and got top-right out circle = 3
    vis04_cell = sc.away.cells[3]
    assert vis04_cell.outcome_category == OutcomeCategory.STRIKEOUT_LOOKING
    assert vis04_cell.primary_notation == "ꓘ"
    assert vis04_cell.batter_out_number == 3
    assert vis04_cell.is_inning_ending_cell is True

    # 3. Verify batting around in bottom 1: home had 10 PAs -> 2 columns for inning 1!
    inn1_cols = [c for c in sc.home.inning_columns if c.inning == 1]
    assert len(inn1_cols) == 2
    assert inn1_cols[0].is_continuation is False
    assert inn1_cols[1].is_continuation is True

    # 4. Verify dropped third strike (K+WP.B-1): hom02 got SO, reached 1B, and later scored!
    hom02_cell = sc.home.cells[1]
    assert hom02_cell.primary_notation == "K+WP"
    assert hom02_cell.reached_base is True
    assert hom02_cell.scored is True
    assert hom02_cell.batter_out_number is None

    # 5. Verify stretch-out on hit (S8.BX2(86)): hom08 got 1B AND out circle = 2
    hom08_cell = [c for c in sc.home.cells if c.batter_id == "hom08"][0]
    assert hom08_cell.outcome_category == OutcomeCategory.SINGLE
    assert hom08_cell.batter_out_number == 2
    assert len(hom08_cell.basepath) == 2
    assert hom08_cell.basepath[0].to_base == 1 and hom08_cell.basepath[0].is_out is False
    assert hom08_cell.basepath[1].to_base == 2 and hom08_cell.basepath[1].is_out is True

    # 6. Verify pinch runner on vis05's single + CS2(26) for out 1
    vis05_cell = [c for c in sc.away.cells if c.batter_id == "vis05"][0]
    assert vis05_cell.pinch_runner_id == "vispr"
    assert vis05_cell.pinch_runner_at_base == 1
    assert vis05_cell.batter_out_number == 1

    # 7. Verify mid-PA CS2(26) for 3rd out while vis08 was up: vis08 did NOT record a PA!
    assert all(c.batter_id != "vis08" for c in sc.away.cells)
    vis07_cell = [c for c in sc.away.cells if c.batter_id == "vis07"][0]
    assert vis07_cell.batter_out_number == 3

    # 8. Verify automatic extra-inning runner (radj) in bottom 2 -> unearned run, scored on hom02's 1B
    ar_cells = [c for c in sc.home.cells if c.is_automatic_runner]
    assert len(ar_cells) == 1
    assert ar_cells[0].scored is True
    assert ar_cells[0].is_unearned_run is True

    # 9. Verify per-inning K/BB summary matches scorecard2020_blue.pdf
    assert sum(c.strikeouts for c in sc.away.inning_columns) == sc.away.totals.so == 2
    assert sum(c.walks for c in sc.home.inning_columns) == sc.home.totals.bb == 2

    # 9b. Verify two-strike foul ball tracking:
    # hom09 had pitches "BBFFFB": F1 (0->1), F2 (1->2), F3 (2->2, one 2-strike foul!)
    hom09_cell = [c for c in sc.home.cells if c.batter_id == "hom09"][0]
    assert hom09_cell.two_strike_fouls == 1
    # hom05 had pitches "BBFSX": F (0->1), S (1->2), X -> 0 two-strike fouls
    hom05_cell = [c for c in sc.home.cells if c.batter_id == "hom05"][0]
    assert hom05_cell.two_strike_fouls == 0

    # 10. Verify JSON round-trip
    raw_json = sc.model_dump_json()
    restored = Scorecard.model_validate_json(raw_json)
    assert restored.metadata.game_id == sc.metadata.game_id
    assert len(restored.home.cells) == len(sc.home.cells)


def test_double_play_chronological_out_ordering() -> None:
    """Lineout/flyout DP assigns earlier out to batter; 6-4-3 GDP assigns earlier out to runner."""
    dp_game = """id,TOR202510310
version,2
info,visteam,LAN
info,hometeam,TOR
info,site,TOR02
info,date,2025/10/31
info,number,0
info,usedh,true
start,lan1,"Lan One",0,1,8
start,lan2,"Lan Two",0,2,6
start,lan3,"Lan Three",0,3,3
start,lanp,"Lan Pitcher",0,0,1
start,barga001,"Addison Barger",1,1,9
start,cleme002,"Ernie Clement",1,2,5
start,gimea001,"Andres Gimenez",1,3,4
start,torp,"Tor Pitcher",1,0,1
play,1,0,lan1,31,BBBCB,W
play,1,0,lan2,00,X,64(1)3/GDP
play,1,0,lan3,02,CSS,K
play,1,1,barga001,22,BBCFX,DGR/L78XD+
play,1,1,cleme002,00,X,3/P34
play,1,1,gimea001,10,BX,7/L78S/DP.2X2(74)
data,er,lanp,0
data,er,torp,0
"""
    sc = build_scorecard_from_text(dp_game)[0]
    assert validate_invariants(sc).passed

    # Top 1: 6-4-3 GDP -> runner on 1B (lan1) is out #1, batter (lan2) is out #2
    lan1 = [c for c in sc.away.cells if c.batter_id == "lan1"][0]
    lan2 = [c for c in sc.away.cells if c.batter_id == "lan2"][0]
    assert lan1.batter_out_number == 1
    assert lan2.batter_out_number == 2

    # Bottom 1: L7 DP (1 out already on cleme002) -> batter (gimea001) is out #2, doubled-off runner (barga001) is out #3!
    barger = [c for c in sc.home.cells if c.batter_id == "barga001"][0]
    clement = [c for c in sc.home.cells if c.batter_id == "cleme002"][0]
    gimenez = [c for c in sc.home.cells if c.batter_id == "gimea001"][0]
    assert clement.batter_out_number == 1
    assert gimenez.batter_out_number == 2
    assert barger.batter_out_number == 3
    assert barger.basepath[-1].is_out is True
    assert barger.basepath[-1].out_number == 3


def test_pitching_change_after_marks_last_batter_faced() -> None:
    game = """id,TOR202505010
version,2
info,visteam,BOS
info,hometeam,TOR
info,site,TOR02
info,date,2025/05/01
info,number,0
info,usedh,true
start,bos1,"Bos One",0,1,8
start,bos2,"Bos Two",0,2,6
start,bos3,"Bos Three",0,3,3
start,bos4,"Bos Four",0,4,9
start,bosp,"Bos Starter",0,0,1
start,tor1,"Tor One",1,1,8
start,torp1,"Tor Starter",1,0,1
play,1,0,bos1,00,X,63/G6
sub,torp2,"Tor Reliever",1,0,1
play,1,0,bos2,00,X,43/G4
play,1,0,bos3,00,X,8/F8
play,1,1,tor1,00,X,63/G6
sub,torp3,"Tor Closer",1,0,1
play,2,0,bos4,00,X,K
data,er,bosp,0
data,er,torp1,0
data,er,torp2,0
data,er,torp3,0
"""
    sc = build_scorecard_from_text(game)[0]
    cells = {c.batter_id: c for c in sc.away.cells}
    # Mid-inning change after bos1: bos1 gets pitching_change_after, bos2 gets pitching_change_before
    assert cells["bos1"].pitching_change_after == "torp2"
    assert cells["bos2"].pitching_change_before == "torp2"
    assert cells["bos2"].pitching_change_after is None
    # Between-innings change after bos3: bos3 gets pitching_change_after (and is_inning_ending_cell)
    assert cells["bos3"].pitching_change_after == "torp3"
    assert cells["bos3"].is_inning_ending_cell is True
    assert cells["bos4"].pitching_change_after is None
