"""Tests for Retrosheet raw event, roster, team, and park parsers."""

from __future__ import annotations

from pathlib import Path

from scorecard.models.enums import GameType, Hand
from scorecard.sources.retrosheet.raw_parser import (
    RawAdjRecord,
    RawCommentRecord,
    RawPlayRecord,
    RawSubRecord,
    detect_game_type,
    iter_raw_games,
    load_parks,
    load_raw_game_at_offset,
    load_rosters,
    load_teams,
    parse_raw_games_from_text,
)

SAMPLE_EVENT_FILE = """id,TOR199310230
version,2
info,visteam,PHI
info,hometeam,TOR
info,site,TOR02
info,date,1993/10/23
info,number,0
info,usedh,true
start,dyksl001,"Lenny Dykstra",0,1,8
start,hendr001,"Rickey Henderson",1,1,7
start,stewd001,"Dave Stewart",1,0,1
com,"Joe Carter walk-off, game 6"
play,1,0,dyksl001,12,CBSX,8/F
sub,henkt001,"Tom Henke",1,0,1
radj,hendr001,2
data,er,stewd001,4
id,TOR199310240
version,2
info,visteam,PHI
info,hometeam,TOR
info,date,1993/10/24
"""


def test_parse_raw_games_from_text() -> None:
    games = parse_raw_games_from_text(SAMPLE_EVENT_FILE, source_file="1993WS.EVE")
    assert len(games) == 2

    g1 = games[0]
    assert g1.game_id == "TOR199310230"
    assert g1.game_type == GameType.WORLD_SERIES
    assert g1.info["visteam"] == "PHI"
    assert g1.info["hometeam"] == "TOR"
    assert len(g1.starters) == 3
    assert g1.earned_runs == {"stewd001": 4}
    assert isinstance(g1.events[0], RawCommentRecord)
    assert g1.events[0].text == "Joe Carter walk-off, game 6"
    assert isinstance(g1.events[1], RawPlayRecord)
    assert isinstance(g1.events[2], RawSubRecord)
    assert isinstance(g1.events[3], RawAdjRecord)
    assert g1.events[3].kind == "radj"


def test_iter_and_seek_by_byte_offset(tmp_path: Path) -> None:
    ev_path = tmp_path / "1993WS.EVE"
    ev_path.write_text(SAMPLE_EVENT_FILE, encoding="latin-1")

    streamed = list(iter_raw_games(ev_path))
    assert [g.game_id for g in streamed] == ["TOR199310230", "TOR199310240"]
    assert streamed[1].byte_offset > streamed[0].byte_offset

    second = load_raw_game_at_offset(ev_path, streamed[1].byte_offset)
    assert second.game_id == "TOR199310240"
    assert second.info["date"] == "1993/10/24"


def test_detect_game_type() -> None:
    assert detect_game_type("1993TOR.EVA") == GameType.REGULAR
    assert detect_game_type("1993PHI.EVN") == GameType.REGULAR
    assert detect_game_type("1993WS.EVE") == GameType.WORLD_SERIES
    assert detect_game_type("1993ALCS.EVE") == GameType.LCS
    assert detect_game_type("2015ALDS.EVE") == GameType.DIVISION_SERIES
    assert detect_game_type("2015ALD1.EVE") == GameType.DIVISION_SERIES
    assert detect_game_type("2025NLD2.EVE") == GameType.DIVISION_SERIES
    assert detect_game_type("2016ALWC.EVE") == GameType.WILDCARD
    assert detect_game_type("2020ALW1.EVE") == GameType.WILDCARD
    assert detect_game_type("2022NLW2.EVE") == GameType.WILDCARD


def test_load_rosters_teams_and_parks(tmp_path: Path) -> None:
    (tmp_path / "TOR1993.ROS").write_text(
        "cartj001,Carter,Joe,R,R,TOR,OF\nalomr001,Alomar,Roberto,B,R,TOR,2B\n",
        encoding="latin-1",
    )
    (tmp_path / "TEAM1993").write_text("TOR,A,Toronto,Blue Jays\nPHI,N,Philadelphia,Phillies\n", encoding="latin-1")
    park_file = tmp_path / "parkcode.txt"
    park_file.write_text(
        "PARKID,NAME,AKA,CITY,STATE,START,END,LEAGUE,NOTES\nTOR02,SkyDome,Rogers Centre,Toronto,ON,06/05/1989,,AL,\n",
        encoding="latin-1",
    )

    rosters = load_rosters([tmp_path])
    assert rosters["cartj001"].full_name == "Joe Carter"
    assert rosters["alomr001"].bats == Hand.SWITCH

    teams = load_teams([tmp_path])
    assert teams["TOR"].full_name == "Toronto Blue Jays"

    parks = load_parks(park_file)
    assert parks["TOR02"].name == "SkyDome"
    assert parks["TOR02"].city == "Toronto"
