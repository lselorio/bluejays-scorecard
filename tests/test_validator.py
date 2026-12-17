"""Tests for SQLite GameCatalog, Game Log parser, and Verification oracle."""

from __future__ import annotations

from pathlib import Path

from scorecard.sources.retrosheet.builder import build_scorecard_from_text
from scorecard.sources.retrosheet.gamelog import GameLogRecord, parse_gamelog_linescore
from scorecard.storage.index import GameCatalog
from scorecard.verification.validator import validate_against_gamelog

MINI_GAME = """id,TOR199304060
version,2
info,visteam,SEA
info,hometeam,TOR
info,site,TOR02
info,date,1993/04/06
info,number,0
info,usedh,true
info,wp,morrj001
info,lp,johnr005
start,sea1,"Sea One",0,1,8
start,sea2,"Sea Two",0,2,6
start,sea3,"Sea Three",0,3,9
start,johnr005,"Randy Johnson",0,0,1
start,tor1,"Tor One",1,1,8
start,tor2,"Tor Two",1,2,4
start,tor3,"Tor Three",1,3,3
start,morrj001,"Jack Morris",1,0,1
play,1,0,sea1,02,CSS,K
play,1,0,sea2,11,BCX,63/G6
play,1,0,sea3,01,FX,8/F8
play,1,1,tor1,10,BX,HR/7
play,1,1,tor2,31,BBBCB,W
play,1,1,tor3,00,X,64(1)3/GDP
play,1,1,tor1,02,CSS,K
data,er,johnr005,1
data,er,morrj001,0
"""


def test_parse_gamelog_linescore() -> None:
    assert parse_gamelog_linescore("010200(10)0x") == [0, 1, 0, 2, 0, 0, 10, 0]
    assert parse_gamelog_linescore("000000001") == [0, 0, 0, 0, 0, 0, 0, 0, 1]


def test_catalog_index_and_query(tmp_path: Path) -> None:
    ev_file = tmp_path / "1993TOR.EVA"
    ev_file.write_text(MINI_GAME, encoding="latin-1")

    catalog = GameCatalog(tmp_path / "catalog.sqlite")
    count = catalog.index_event_files([ev_file])
    assert count == 1
    assert catalog.count_games() == 1

    tor_games = catalog.query_games(season=1993, team="TOR")
    assert len(tor_games) == 1
    assert tor_games[0].game_id == "TOR199304060"
    assert tor_games[0].away_team == "SEA"

    # Also matches when querying by visiting team!
    sea_games = catalog.query_games(season=1993, team="SEA")
    assert len(sea_games) == 1


def test_validate_against_gamelog_pass_and_mismatch() -> None:
    sc = build_scorecard_from_text(MINI_GAME)[0]
    matching_gl = GameLogRecord(
        game_id="TOR199304060",
        date_yyyymmdd="19930406",
        dh_number=0,
        away_team="SEA",
        home_team="TOR",
        away_score=0,
        home_score=1,
        length_outs=6,
        park_id="TOR02",
        attendance=None,
        duration_minutes=None,
        away_linescore_raw="0",
        home_linescore_raw="1",
        away_ab=3,
        away_h=0,
        away_2b=0,
        away_3b=0,
        away_hr=0,
        away_rbi=0,
        away_sh=0,
        away_sf=0,
        away_hbp=0,
        away_bb=0,
        away_ibb=0,
        away_so=1,
        away_sb=0,
        away_cs=0,
        away_gidp=0,
        away_lob=0,
        away_er=1,
        away_errors=0,
        home_ab=3,
        home_h=1,
        home_2b=0,
        home_3b=0,
        home_hr=1,
        home_rbi=1,
        home_sh=0,
        home_sf=0,
        home_hbp=0,
        home_bb=1,
        home_ibb=0,
        home_so=1,
        home_sb=0,
        home_cs=0,
        home_gidp=1,
        home_lob=0,
        home_er=0,
        home_errors=0,
        winning_pitcher_id="morrj001",
        losing_pitcher_id="johnr005",
        save_pitcher_id=None,
    )
    ok_report = validate_against_gamelog(sc, matching_gl)
    assert ok_report.passed, [i.message for i in ok_report.issues]

    # Introduce a deliberate mismatch to confirm oracle catches it
    bad_gl = GameLogRecord(**{**matching_gl.__dict__, "home_hr": 2})
    bad_report = validate_against_gamelog(sc, bad_gl)
    assert not bad_report.passed
    assert any(i.field == "home.hr" for i in bad_report.issues)
