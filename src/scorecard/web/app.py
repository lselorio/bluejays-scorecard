"""FastAPI local web UI and JSON/SVG/PDF API for browsing and printing baseball scorecards."""

from __future__ import annotations

import html
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import HTMLResponse, Response

from scorecard.config import BLUE_JAYS_TEAM_ID, Settings
from scorecard.render.pdf import render_pdf_bytes
from scorecard.render.svg import render_team_svg
from scorecard.sources.retrosheet.builder import RetrosheetDataSource

_INDEX_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Blue Jays Scorecard Archive</title>
  <style>
    :root {
      --navy: #0e2a55;
      --royal: #134a8e;
      --sky: #d9ebf8;
      --red: #e8291c;
      --bg: #f4f7fb;
      --card: #ffffff;
      --border: #d5e2ef;
      --text: #16213e;
      --muted: #5a6d85;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
      background: var(--bg);
      color: var(--text);
    }
    header {
      background: linear-gradient(135deg, var(--navy) 0%, var(--royal) 100%);
      color: #fff;
      padding: 20px 28px;
      border-bottom: 4px solid var(--red);
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 12px;
    }
    header h1 { margin: 0; font-size: 1.45rem; letter-spacing: 0.2px; }
    header .sub { opacity: 0.85; font-size: 0.9rem; margin-top: 4px; }
    .pill {
      background: rgba(255,255,255,0.16);
      padding: 6px 12px;
      border-radius: 999px;
      font-size: 0.85rem;
      font-weight: 600;
    }
    main { max-width: 1180px; margin: 22px auto; padding: 0 20px 40px; }
    .panel {
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 10px;
      padding: 16px 18px;
      box-shadow: 0 2px 8px rgba(14,42,85,0.05);
      margin-bottom: 18px;
    }
    .filters {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
      gap: 12px;
      align-items: end;
    }
    label { display: block; font-size: 0.78rem; font-weight: 700; color: var(--muted); text-transform: uppercase; margin-bottom: 5px; }
    select, input {
      width: 100%;
      padding: 8px 10px;
      border: 1px solid var(--border);
      border-radius: 6px;
      font-size: 0.92rem;
      background: #fff;
      color: var(--text);
    }
    .quick-row {
      margin-top: 12px;
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
      align-items: center;
      font-size: 0.84rem;
      color: var(--muted);
    }
    .chip {
      display: inline-block;
      padding: 4px 10px;
      border-radius: 999px;
      background: var(--sky);
      color: var(--navy);
      text-decoration: none;
      font-weight: 600;
      font-size: 0.8rem;
      border: 1px solid #b9d7ee;
    }
    .chip:hover { background: var(--royal); color: #fff; border-color: var(--royal); }
    table { width: 100%; border-collapse: collapse; font-size: 0.92rem; }
    th {
      text-align: left;
      padding: 10px 12px;
      background: #edf4fb;
      color: var(--navy);
      font-size: 0.78rem;
      text-transform: uppercase;
      border-bottom: 2px solid var(--border);
    }
    td { padding: 10px 12px; border-bottom: 1px solid #ebf1f7; }
    tr:hover td { background: #f8fbff; }
    .badge {
      display: inline-block;
      padding: 2px 8px;
      border-radius: 4px;
      font-size: 0.75rem;
      font-weight: 700;
      text-transform: uppercase;
    }
    .badge-regular { background: #edf2f7; color: #4a5568; }
    .badge-post { background: #dbeafe; color: #1e40af; }
    .badge-ws { background: #fef3c7; color: #92400e; }
    .btn {
      display: inline-block;
      padding: 5px 10px;
      border-radius: 6px;
      text-decoration: none;
      font-size: 0.82rem;
      font-weight: 600;
      border: 1px solid var(--royal);
      color: var(--royal);
      background: #fff;
      cursor: pointer;
    }
    .btn-primary { background: var(--royal); color: #fff; }
    .btn:hover { opacity: 0.88; }
    .pager {
      display: flex;
      justify-content: space-between;
      align-items: center;
      margin-top: 14px;
      font-size: 0.88rem;
      color: var(--muted);
    }
    .actions { display: flex; gap: 6px; flex-wrap: wrap; }
  </style>
</head>
<body>
  <header>
    <div>
      <h1>Blue Jays Scorecard Archive</h1>
      <div class="sub">Generate print-ready vector baseball scorecards from local Retrosheet play-by-play data</div>
    </div>
    <div id="stats-pill" class="pill">Loading catalog...</div>
  </header>
  <main>
    <section class="panel">
      <div class="filters">
        <div>
          <label for="team">Team</label>
          <select id="team"></select>
        </div>
        <div>
          <label for="season">Season</label>
          <select id="season"><option value="">All Seasons</option></select>
        </div>
        <div>
          <label for="opponent">Opponent</label>
          <select id="opponent"><option value="">Any Opponent</option></select>
        </div>
        <div>
          <label for="game_type">Game Type</label>
          <select id="game_type">
            <option value="">All Games</option>
            <option value="postseason">Postseason Only</option>
            <option value="regular">Regular Season</option>
            <option value="world_series">World Series</option>
            <option value="lcs">LCS</option>
            <option value="division_series">Division Series</option>
            <option value="wildcard">Wild Card</option>
          </select>
        </div>
        <div>
          <label for="sort">Order</label>
          <select id="sort">
            <option value="desc">Newest First</option>
            <option value="asc">Chronological</option>
          </select>
        </div>
      </div>
      <div class="quick-row">
        <span>Iconic Blue Jays games:</span>
        <a class="chip" href="/games/TOR197704070">1977 Opener (Snow)</a>
        <a class="chip" href="/games/TOR198510050">1985 AL East Clincher</a>
        <a class="chip" href="/games/TOR198709140">1987 10-HR Game vs BAL</a>
        <a class="chip" href="/games/TOR198909300">1989 AL East Clincher</a>
        <a class="chip" href="/games/CLE199009020">1990 Dave Stieb No-Hitter</a>
        <a class="chip" href="/games/TOR199110020">1991 AL East Clincher</a>
        <a class="chip" href="/games/OAK199210110">1992 ALCS G4 (Alomar)</a>
        <a class="chip" href="/games/ATL199210240">1992 WS G6 (1st Title)</a>
        <a class="chip" href="/games/PHI199310200">1993 WS G4 (15–14)</a>
        <a class="chip" href="/games/TOR199310230">1993 WS G6 (Joe Carter)</a>
        <a class="chip" href="/games/BOS199707120">1997 Clemens at Fenway (16 K)</a>
        <a class="chip" href="/games/TOR200309060">2003 Halladay 10-Inn SHO</a>
        <a class="chip" href="/games/TOR200309250">2003 Delgado 4-HR Game</a>
        <a class="chip" href="/games/TOR201510140">2015 ALDS G5 (Bat Flip)</a>
        <a class="chip" href="/games/TOR201610040">2016 ALWC (Encarnación)</a>
        <a class="chip" href="/games/TOR201610090">2016 ALDS G3 (Donaldson Dash)</a>
        <a class="chip" href="/games/TOR202109030">2021 11–10 Comeback vs OAK</a>
        <a class="chip" href="/games/BOS202207220">2022 28–5 at Fenway</a>
        <a class="chip" href="/games/TOR202510200">2025 ALCS G7 (Pennant)</a>
        <a class="chip" href="/games/TOR202511010">2025 WS Game 7</a>
      </div>
    </section>

    <section class="panel">
      <table>
        <thead>
          <tr>
            <th>Date</th>
            <th>Matchup</th>
            <th>Game ID</th>
            <th>Type</th>
            <th>Park</th>
            <th>Actions</th>
          </tr>
        </thead>
        <tbody id="games-body">
          <tr><td colspan="6">Loading games...</td></tr>
        </tbody>
      </table>
      <div class="pager">
        <div id="pager-info"></div>
        <div class="actions">
          <button id="prev-btn" class="btn" disabled>← Previous</button>
          <button id="next-btn" class="btn" disabled>Next →</button>
        </div>
      </div>
    </section>
  </main>

  <script>
    const state = { team: "TOR", parks: {}, season: "", opponent: "", game_type: "", sort: "desc", offset: 0, limit: 50, total: 0 };

    async function loadMeta() {
      const res = await fetch("/api/meta");
      const meta = await res.json();
      state.parks = meta.parks || {};
      document.getElementById("stats-pill").textContent =
        `${meta.tor_games.toLocaleString()} TOR games · ${meta.total_games.toLocaleString()} MLB games`;

      const teamSel = document.getElementById("team");
      teamSel.innerHTML = `<option value="TOR">TOR — Toronto Blue Jays</option><option value="">All MLB Teams</option>`;
      for (const t of meta.teams) {
        if (t !== "TOR") teamSel.innerHTML += `<option value="${t}">${t}</option>`;
      }

      const oppSel = document.getElementById("opponent");
      oppSel.innerHTML = `<option value="">Any Opponent</option>`;
      for (const t of meta.teams) {
        oppSel.innerHTML += `<option value="${t}">${t}</option>`;
      }

      const seasonSel = document.getElementById("season");
      seasonSel.innerHTML = `<option value="">All Seasons</option>`;
      for (const y of meta.seasons) {
        seasonSel.innerHTML += `<option value="${y}">${y}</option>`;
      }
    }

    function badgeFor(gt) {
      if (gt === "world_series") return `<span class="badge badge-ws">World Series</span>`;
      if (gt !== "regular") return `<span class="badge badge-post">${gt.replace("_", " ")}</span>`;
      return `<span class="badge badge-regular">Regular</span>`;
    }

    async function loadGames() {
      const params = new URLSearchParams({
        limit: state.limit,
        offset: state.offset,
        sort: state.sort,
      });
      if (state.team) params.set("team", state.team);
      if (state.season) params.set("season", state.season);
      if (state.opponent) params.set("opponent", state.opponent);
      if (state.game_type) params.set("game_type", state.game_type);

      const res = await fetch(`/api/games?${params.toString()}`);
      const data = await res.json();
      state.total = data.total;

      const tbody = document.getElementById("games-body");
      if (!data.games.length) {
        tbody.innerHTML = `<tr><td colspan="6">No games found matching these filters.</td></tr>`;
      } else {
        tbody.innerHTML = data.games.map(g => {
          const dh = g.doubleheader_number ? ` (G${g.doubleheader_number})` : "";
          return `<tr>
            <td><strong>${g.date}</strong>${dh}</td>
            <td><strong>${g.away_team}</strong> @ <strong>${g.home_team}</strong></td>
            <td><code>${g.game_id}</code></td>
            <td>${badgeFor(g.game_type)}</td>
            <td>${(g.park_id && state.parks[g.park_id]) || g.park_id || "—"}</td>
            <td class="actions">
              <a class="btn btn-primary" href="/games/${g.game_id}">View Card</a>
              <a class="btn" href="/api/games/${g.game_id}/pdf" target="_blank">PDF</a>
              <a class="btn" href="/api/games/${g.game_id}/json" target="_blank">JSON</a>
            </td>
          </tr>`;
        }).join("");
      }

      const start = state.total ? state.offset + 1 : 0;
      const end = Math.min(state.offset + data.games.length, state.total);
      document.getElementById("pager-info").textContent =
        `Showing ${start.toLocaleString()}–${end.toLocaleString()} of ${state.total.toLocaleString()} games`;
      document.getElementById("prev-btn").disabled = state.offset <= 0;
      document.getElementById("next-btn").disabled = state.offset + state.limit >= state.total;
    }

    for (const id of ["team", "season", "opponent", "game_type", "sort"]) {
      document.getElementById(id).addEventListener("change", (e) => {
        state[id] = e.target.value;
        state.offset = 0;
        loadGames();
      });
    }
    document.getElementById("prev-btn").addEventListener("click", () => {
      state.offset = Math.max(0, state.offset - state.limit);
      loadGames();
    });
    document.getElementById("next-btn").addEventListener("click", () => {
      state.offset += state.limit;
      loadGames();
    });

    loadMeta().then(loadGames);
  </script>
</body>
</html>
"""


def _render_game_viewer_html(game_id: str, title: str, away_svg: str, home_svg: str) -> str:
    safe_title = html.escape(title)
    safe_id = html.escape(game_id)
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{safe_title} — Scorecard</title>
  <style>
    @page {{ size: letter landscape; margin: 0; }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      background: #e8eef5;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
      color: #16213e;
    }}
    .toolbar {{
      position: sticky;
      top: 0;
      z-index: 10;
      background: #0e2a55;
      color: #fff;
      padding: 12px 20px;
      border-bottom: 3px solid #e8291c;
      display: flex;
      justify-content: space-between;
      align-items: center;
      flex-wrap: wrap;
      gap: 10px;
    }}
    .toolbar a, .toolbar button {{
      color: #fff;
      text-decoration: none;
      background: rgba(255,255,255,0.14);
      border: 1px solid rgba(255,255,255,0.28);
      padding: 6px 12px;
      border-radius: 6px;
      font-size: 0.85rem;
      font-weight: 600;
      cursor: pointer;
    }}
    .toolbar a:hover, .toolbar button:hover, .toolbar button.active {{
      background: #1d63b8;
      border-color: #6cb0ff;
    }}
    .toolbar .group {{ display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }}
    .title {{ font-weight: 700; font-size: 1rem; }}
    .sheets {{
      max-width: 1220px;
      margin: 22px auto 40px;
      padding: 0 16px;
      display: flex;
      flex-direction: column;
      gap: 24px;
    }}
    .sheet-card {{
      background: #fff;
      border-radius: 6px;
      box-shadow: 0 6px 24px rgba(14,42,85,0.16);
      overflow: hidden;
      aspect-ratio: 11 / 8.5;
    }}
    .sheet-card.hidden {{ display: none; }}
    .sheet-card svg {{ width: 100%; height: 100%; display: block; }}
    @media print {{
      body {{ background: #fff; }}
      .toolbar {{ display: none !important; }}
      .sheets {{ max-width: none; margin: 0; padding: 0; gap: 0; }}
      .sheet-card {{
        width: 11in;
        height: 8.5in;
        box-shadow: none;
        border-radius: 0;
        page-break-after: always;
        break-after: page;
      }}
      .sheet-card:last-child {{ page-break-after: auto; break-after: auto; }}
      .sheet-card.hidden {{ display: none !important; }}
    }}
  </style>
</head>
<body>
  <nav class="toolbar">
    <div class="group">
      <a href="/">← Archive</a>
      <span class="title">{safe_title}</span>
    </div>
    <div class="group">
      <button id="tab-both" class="active" onclick="setView('both')">Both Sheets</button>
      <button id="tab-away" onclick="setView('away')">Visitor</button>
      <button id="tab-home" onclick="setView('home')">Home</button>
    </div>
    <div class="group">
      <button onclick="window.print()">Print</button>
      <a href="/api/games/{safe_id}/pdf" target="_blank">Download 2-Page PDF</a>
      <a href="/api/games/{safe_id}/svg?side=away" download="{safe_id}_away.svg">Visitor SVG</a>
      <a href="/api/games/{safe_id}/svg?side=home" download="{safe_id}_home.svg">Home SVG</a>
      <a href="/api/games/{safe_id}/json" target="_blank">JSON</a>
    </div>
  </nav>
  <main class="sheets">
    <section id="sheet-away" class="sheet-card">{away_svg}</section>
    <section id="sheet-home" class="sheet-card">{home_svg}</section>
  </main>
  <script>
    function setView(mode) {{
      document.getElementById("sheet-away").classList.toggle("hidden", mode === "home");
      document.getElementById("sheet-home").classList.toggle("hidden", mode === "away");
      for (const m of ["both", "away", "home"]) {{
        document.getElementById("tab-" + m).classList.toggle("active", m === mode);
      }}
    }}
  </script>
</body>
</html>
"""


def create_app(data_dir: Path | None = None) -> FastAPI:
    """Create the FastAPI application wired to the local RetrosheetDataSource."""
    settings = Settings.from_env(data_dir)
    source = RetrosheetDataSource(settings)

    app = FastAPI(title="Blue Jays Scorecard Archive", version="0.1.0")

    @app.get("/", response_class=HTMLResponse)
    def index_page() -> str:
        return _INDEX_HTML

    @app.get("/api/meta")
    def api_meta() -> dict[str, object]:
        parks_map = {pid: v.name for pid, v in source.get_parks().items() if v.name}
        return {
            "total_games": source.catalog.count_games(),
            "tor_games": source.catalog.count_query(team=BLUE_JAYS_TEAM_ID),
            "seasons": source.catalog.list_seasons(),
            "teams": source.catalog.list_teams(),
            "parks": parks_map,
        }

    @app.get("/api/games")
    def api_games(
        team: str | None = Query(default=None),
        season: int | None = Query(default=None),
        opponent: str | None = Query(default=None),
        game_type: str | None = Query(default=None),
        sort: str = Query(default="desc"),
        limit: int = Query(default=50, ge=1, le=200),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, object]:
        total = source.catalog.count_query(
            season=season,
            team=team or None,
            opponent=opponent or None,
            game_type=game_type or None,
        )
        games = source.catalog.query_games(
            season=season,
            team=team or None,
            opponent=opponent or None,
            game_type=game_type or None,
            limit=limit,
            offset=offset,
            descending=(sort.lower() == "desc"),
        )
        return {
            "total": total,
            "offset": offset,
            "limit": limit,
            "games": [g.model_dump(mode="json") for g in games],
        }

    @app.get("/games/{game_id}", response_class=HTMLResponse)
    def game_viewer(game_id: str) -> str:
        try:
            sc = source.load_scorecard(game_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from None
        m = sc.metadata
        title = (
            f"{m.away_team.team_id} {sc.away.totals.r} @ {m.home_team.team_id} {sc.home.totals.r} "
            f"({m.date.isoformat()})"
        )
        return _render_game_viewer_html(
            game_id=game_id,
            title=title,
            away_svg=render_team_svg(sc, side="away"),
            home_svg=render_team_svg(sc, side="home"),
        )

    @app.get("/api/games/{game_id}/json")
    def api_game_json(game_id: str) -> Response:
        try:
            sc = source.load_scorecard(game_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from None
        return Response(content=sc.model_dump_json(indent=2), media_type="application/json")

    @app.get("/api/games/{game_id}/svg")
    def api_game_svg(
        game_id: str,
        side: str = Query(default="home", pattern="^(away|home)$"),
    ) -> Response:
        try:
            sc = source.load_scorecard(game_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from None
        svg_str = render_team_svg(sc, side=side)
        return Response(content=svg_str, media_type="image/svg+xml")

    @app.get("/api/games/{game_id}/pdf")
    def api_game_pdf(game_id: str) -> Response:
        try:
            sc = source.load_scorecard(game_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from None
        pdf_bytes = render_pdf_bytes(sc)
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'inline; filename="{game_id}_scorecard.pdf"'},
        )

    return app
