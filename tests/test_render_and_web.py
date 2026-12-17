"""Tests for parametric SVG renderer, 2-page PDF exporter, and FastAPI web UI."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from fastapi.testclient import TestClient

from scorecard.render.pdf import (
    export_scorecard_html,
    export_scorecard_pdf,
    export_scorecard_svg,
    render_pdf_bytes,
)
from scorecard.render.svg import render_team_svg
from scorecard.sources.retrosheet.builder import build_scorecard_from_text
from scorecard.storage.index import GameCatalog
from scorecard.web.app import create_app
from tests.test_state_engine import RICH_GAME_TEXT


def test_svg_renderer_produces_valid_xml_with_all_scorecard_elements() -> None:
    sc = build_scorecard_from_text(RICH_GAME_TEXT)[0]
    away_svg = render_team_svg(sc, side="away")
    home_svg = render_team_svg(sc, side="home")

    # Both must be valid XML
    ET.fromstring(away_svg)
    ET.fromstring(home_svg)

    # Away has strikeout looking (scale(-1,1) backwards K) & pinch runner badge
    assert "scale(-1,1)" in away_svg
    assert ">PR<" in away_svg
    assert "VISITOR:" in away_svg

    # Home has batting around (1+), HR, automatic runner (AR), unearned run (UR), K+WP
    assert "HOME:" in home_svg
    assert ">1+<" in home_svg
    assert ">HR<" in home_svg
    assert ">AR<" in home_svg
    assert ">UR<" in home_svg
    assert ">K+WP<" in home_svg
    # Bat-around inning 1 (cols 1 and 1+) merges into one 2-column-wide summary rect (width ~ 2 * 790/12 = 131.67)
    assert 'width="131.67" height="22.0"' in home_svg


def test_pdf_html_and_svg_exports(tmp_path: Path) -> None:
    sc = build_scorecard_from_text(RICH_GAME_TEXT)[0]

    pdf_bytes = render_pdf_bytes(sc)
    assert pdf_bytes.startswith(b"%PDF-")
    assert len(pdf_bytes) > 5000

    pdf_path = export_scorecard_pdf(sc, tmp_path / "card.pdf")
    assert pdf_path.exists()

    html_path = export_scorecard_html(sc, tmp_path / "card.html")
    assert "<section class=\"sheet\">" in html_path.read_text(encoding="utf-8")

    svg_paths = export_scorecard_svg(sc, tmp_path / "card.svg")
    assert len(svg_paths) == 2
    assert all(p.exists() for p in svg_paths)


def test_fastapi_web_app_endpoints(tmp_path: Path) -> None:
    # Seed a temporary data dir with one indexed event file
    ev_dir = tmp_path / "retrosheet" / "extracted" / "2024"
    ev_dir.mkdir(parents=True)
    ev_file = ev_dir / "2024TOR.EVA"
    ev_file.write_text(RICH_GAME_TEXT, encoding="latin-1")

    catalog = GameCatalog(tmp_path / "catalog.sqlite")
    catalog.index_event_files([ev_file])

    app = create_app(data_dir=tmp_path)
    client = TestClient(app)

    # Archive index page
    resp = client.get("/")
    assert resp.status_code == 200
    assert "Blue Jays Scorecard Archive" in resp.text

    # Meta endpoint
    meta = client.get("/api/meta").json()
    assert meta["total_games"] == 1
    assert meta["tor_games"] == 1
    assert 2024 in meta["seasons"]

    # Games search endpoint
    games_res = client.get("/api/games?team=TOR&season=2024").json()
    assert games_res["total"] == 1
    assert games_res["games"][0]["game_id"] == "TOR202407010"

    # Viewer page
    view = client.get("/games/TOR202407010")
    assert view.status_code == 200
    assert "<svg" in view.text

    # SVG / JSON / PDF endpoints
    svg_res = client.get("/api/games/TOR202407010/svg?side=home")
    assert svg_res.status_code == 200
    assert svg_res.headers["content-type"].startswith("image/svg+xml")

    json_res = client.get("/api/games/TOR202407010/json")
    assert json_res.status_code == 200
    assert json_res.json()["metadata"]["game_id"] == "TOR202407010"

    pdf_res = client.get("/api/games/TOR202407010/pdf")
    assert pdf_res.status_code == 200
    assert pdf_res.content.startswith(b"%PDF-")

    # 404 for unknown game
    assert client.get("/games/NO_SUCH_GAME").status_code == 404


def test_static_site_builder(tmp_path: Path) -> None:
    import gzip
    import json

    from scorecard.web.static_site import build_static_site

    data_dir = tmp_path / "data"
    ev_dir = data_dir / "retrosheet" / "extracted" / "2024"
    ev_dir.mkdir(parents=True)
    ev_file = ev_dir / "2024TOR.EVA"
    ev_file.write_text(RICH_GAME_TEXT, encoding="latin-1")

    catalog = GameCatalog(data_dir / "catalog.sqlite")
    catalog.index_event_files([ev_file])

    out_dir = tmp_path / "dist-site"
    res = build_static_site(out_dir, team="TOR", data_dir=data_dir)
    assert res.games_built == 1
    assert res.chunks_written == 1
    assert not res.errors
    assert (out_dir / ".nojekyll").exists()
    assert (out_dir / "index.html").exists()
    assert (out_dir / "game.html").exists()

    cat = json.loads((out_dir / "data" / "catalog.json").read_text(encoding="utf-8"))
    assert cat["total_games"] == 1
    assert cat["games"][0]["id"] == "TOR202407010"
    assert cat["games"][0]["ar"] == 1
    assert cat["games"][0]["hr"] == 7

    chunk_raw = gzip.decompress((out_dir / "data" / "chunks" / "2024-07.json.gz").read_bytes())
    chunk = json.loads(chunk_raw.decode("utf-8"))
    assert "TOR202407010" in chunk
    assert "<svg" in chunk["TOR202407010"]["away"]
    assert "<svg" in chunk["TOR202407010"]["home"]
