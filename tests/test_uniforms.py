"""Tests for historical uniform number parsing, storage, and scorecard enrichment."""

from __future__ import annotations

from pathlib import Path

from scorecard.sources.retrosheet.builder import build_scorecard_from_raw
from scorecard.sources.retrosheet.raw_parser import parse_raw_games_from_text
from scorecard.sources.uniforms import (
    BUNDLED_UNIFORMS_PATH,
    UniformStore,
    mlb_team_id_to_retro,
    normalize_name,
    parse_wikipedia_roster_wikitext,
)

SAMPLE_WIKITEXT = """
== Roster ==
{| class="toccolours"
| '''Pitchers'''
{{MLBplayer|18|[[Jim Clancy (baseball)|Jim Clancy]]}}
{{MLBplayer|{{0}}4|[[Lenny Dykstra]]}}
{{MLBplayer|50|[[José DeLeón]]}}
| '''Coaches'''
{{MLBplayer|99|[[Some Coach]]}}
|}
== Game log ==
"""


def test_parse_wikipedia_roster_wikitext_and_stop_before_coaches() -> None:
    pairs = parse_wikipedia_roster_wikitext(SAMPLE_WIKITEXT)
    assert pairs == [
        ("18", "Jim Clancy"),
        ("4", "Lenny Dykstra"),
        ("50", "José DeLeón"),
    ]


def test_normalize_name_and_team_mapping() -> None:
    assert normalize_name("José Bautista Jr.") == "jose bautista"
    assert normalize_name("Jim Clancy (baseball)") == "jim clancy"
    assert mlb_team_id_to_retro(108, 1996) == "CAL"
    assert mlb_team_id_to_retro(108, 1997) == "ANA"
    assert mlb_team_id_to_retro(120, 2004) == "MON"
    assert mlb_team_id_to_retro(120, 2005) == "WAS"
    assert mlb_team_id_to_retro(133, 2024) == "OAK"
    assert mlb_team_id_to_retro(133, 2025) == "ATH"


def test_uniform_store_round_trip_and_team_specific_lookup(tmp_path: Path) -> None:
    store = UniformStore(
        {
            (1993, "TOR", "hendr001"): "14",
            (1993, "OAK", "hendr001"): "24",
            (1993, "PHI", "willm003"): "99",
        }
    )
    out = store.save(tmp_path / "u.csv.gz")
    reloaded = UniformStore.load(out)
    assert len(reloaded) == 3
    smap = reloaded.get_season_map(1993)
    assert smap[("TOR", "hendr001")] == "14"
    assert smap[("OAK", "hendr001")] == "24"

    # Verify build_scorecard_from_raw uses team-specific uniform number
    rg = parse_raw_games_from_text(
        """id,TOR199310230
info,visteam,PHI
info,hometeam,TOR
info,date,1993/10/23
start,willm003,"Mitch Williams",0,0,1
start,hendr001,"Rickey Henderson",1,1,7
"""
    )[0]
    sc = build_scorecard_from_raw(rg, uniform_numbers=smap)
    assert sc.players["hendr001"].uniform_number == "14"
    assert sc.players["willm003"].uniform_number == "99"


def test_bundled_uniform_numbers_cover_1977_1993_2025() -> None:
    assert BUNDLED_UNIFORMS_PATH.exists()
    store = UniformStore.load()
    assert len(store) > 50000
    assert store.get_season_map(1977)[("TOR", "aultd101")] == "25"
    assert store.get_season_map(1993)[("TOR", "cartj001")] == "29"
    assert store.get_season_map(1993)[("TOR", "hendr001")] == "14"
    assert store.get_season_map(1993)[("PHI", "willm002")] == "99"
    assert store.get_season_map(2025)[("TOR", "guerv002")] == "27"
