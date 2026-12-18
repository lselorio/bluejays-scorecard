"""Static site generator for deploying all Blue Jays scorecards to GitHub Pages."""

from __future__ import annotations

import datetime as dt
import gzip
import json
from dataclasses import dataclass
from pathlib import Path

from scorecard.config import BLUE_JAYS_TEAM_ID, Settings
from scorecard.render.svg import render_team_svg
from scorecard.sources.retrosheet.builder import RetrosheetDataSource

RETROSHEET_NOTICE = (
    "The information used here was obtained free of charge from and is copyrighted by Retrosheet. "
    "Interested parties may contact Retrosheet at www.retrosheet.org."
)


@dataclass
class BuildSiteResult:
    output_dir: Path
    games_built: int
    chunks_written: int
    total_bytes: int
    errors: list[str]


_STATIC_INDEX_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Toronto Blue Jays Scorecard Archive (1977–Present)</title>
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
    header .sub { opacity: 0.88; font-size: 0.9rem; margin-top: 4px; }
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
      font-size: 0.74rem;
      font-weight: 700;
      text-transform: uppercase;
    }
    .badge-regular { background: #edf2f7; color: #4a5568; }
    .badge-post { background: #dbeafe; color: #1e40af; }
    .badge-ws { background: #fef3c7; color: #92400e; }
    .win { color: #166534; font-weight: 700; }
    .loss { color: #991b1b; font-weight: 600; }
    .btn {
      display: inline-block;
      padding: 5px 11px;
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
    .btn:hover:not(:disabled) { opacity: 0.88; }
    .btn:disabled { opacity: 0.4; cursor: default; }
    .pager {
      display: flex;
      justify-content: space-between;
      align-items: center;
      margin-top: 14px;
      font-size: 0.88rem;
      color: var(--muted);
      flex-wrap: wrap;
      gap: 10px;
    }
    .actions { display: flex; gap: 6px; flex-wrap: wrap; }
    footer {
      max-width: 1180px;
      margin: 0 auto 30px;
      padding: 0 20px;
      font-size: 0.8rem;
      color: var(--muted);
      text-align: center;
    }
    footer a { color: var(--royal); }
  </style>
</head>
<body>
  <header>
    <div>
      <h1>Toronto Blue Jays Scorecard Archive</h1>
      <div class="sub">Print-ready baseball scorecards for every Blue Jays game in franchise history</div>
    </div>
    <div id="stats-pill" class="pill">Loading archive...</div>
  </header>
  <main>
    <section class="panel">
      <div class="filters">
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
          <label for="search">Date, Park, or ID</label>
          <input id="search" type="search" placeholder="e.g. 1993-10-23, Fenway, TOR1993" />
        </div>
        <div>
          <label for="sort">Order</label>
          <select id="sort">
            <option value="desc">Newest First</option>
            <option value="asc">Chronological</option>
          </select>
        </div>
      </div>
      <div class="quick-row" id="quick-row">
        <span>Iconic games:</span>
      </div>
    </section>

    <section class="panel">
      <table>
        <thead>
          <tr>
            <th>Date</th>
            <th>Matchup &amp; Final</th>
            <th>Result</th>
            <th>Type</th>
            <th>Park</th>
            <th>Scorecard</th>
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
  <footer>
    The information used here was obtained free of charge from and is copyrighted by
    <a href="https://www.retrosheet.org/" target="_blank" rel="noopener">Retrosheet</a>.
    Interested parties may contact Retrosheet at "www.retrosheet.org".
  </footer>

  <script>
    const ICONIC = [
      ["TOR197704070", "1977 Opener (Snow)"],
      ["TOR198510050", "1985 AL East Clincher"],
      ["TOR198709140", "1987 10-HR Game vs BAL"],
      ["TOR198909300", "1989 AL East Clincher"],
      ["CLE199009020", "1990 Dave Stieb No-Hitter"],
      ["TOR199110020", "1991 AL East Clincher"],
      ["OAK199210110", "1992 ALCS G4 (Alomar)"],
      ["ATL199210240", "1992 WS G6 (1st Title)"],
      ["PHI199310200", "1993 WS G4 (15–14)"],
      ["TOR199310230", "1993 WS G6 (Joe Carter)"],
      ["BOS199707120", "1997 Clemens at Fenway (16 K)"],
      ["TOR200309060", "2003 Halladay 10-Inn SHO"],
      ["TOR200309250", "2003 Delgado 4-HR Game"],
      ["TOR201510140", "2015 ALDS G5 (Bat Flip)"],
      ["TOR201610040", "2016 ALWC (Encarnación)"],
      ["TOR201610090", "2016 ALDS G3 (Donaldson Dash)"],
      ["TOR202109030", "2021 11–10 Comeback vs OAK"],
      ["BOS202207220", "2022 28–5 at Fenway"],
      ["TOR202510200", "2025 ALCS G7 (Pennant)"],
      ["TOR202511010", "2025 WS Game 7"],
    ];

    const state = {
      team: "TOR",
      parks: {},
      allGames: [],
      filtered: [],
      season: "",
      opponent: "",
      game_type: "",
      search: "",
      sort: "desc",
      offset: 0,
      limit: 50,
    };

    function parkLabel(pid) {
      return (pid && state.parks[pid]) || pid || "—";
    }

    function badgeFor(gt) {
      if (gt === "world_series") return `<span class="badge badge-ws">World Series</span>`;
      if (gt !== "regular") return `<span class="badge badge-post">${gt.replace("_", " ")}</span>`;
      return `<span class="badge badge-regular">Regular</span>`;
    }

    function torResult(g) {
      const isHome = g.home === state.team;
      const myR = isHome ? g.hr : g.ar;
      const oppR = isHome ? g.ar : g.hr;
      if (myR > oppR) return `<span class="win">W ${myR}–${oppR}</span>`;
      if (myR < oppR) return `<span class="loss">L ${myR}–${oppR}</span>`;
      return `<span>T ${myR}–${oppR}</span>`;
    }

    function applyFilters() {
      const q = state.search.trim().toLowerCase();
      let list = state.allGames.filter(g => {
        if (state.season && String(g.s) !== state.season) return false;
        if (state.opponent && g.away !== state.opponent && g.home !== state.opponent) return false;
        if (state.game_type === "postseason" && g.gt === "regular") return false;
        if (state.game_type && state.game_type !== "postseason" && g.gt !== state.game_type) return false;
        if (q && !g.d.includes(q) && !g.id.toLowerCase().includes(q) && !g.away.toLowerCase().includes(q) && !g.home.toLowerCase().includes(q) && !parkLabel(g.p).toLowerCase().includes(q)) return false;
        return true;
      });
      if (state.sort === "desc") {
        list = [...list].reverse();
      }
      state.filtered = list;
      state.offset = 0;
      renderTable();
    }

    function renderTable() {
      const tbody = document.getElementById("games-body");
      const total = state.filtered.length;
      const page = state.filtered.slice(state.offset, state.offset + state.limit);

      if (!page.length) {
        tbody.innerHTML = `<tr><td colspan="6">No games match these filters.</td></tr>`;
      } else {
        tbody.innerHTML = page.map(g => {
          const dh = g.dh ? ` (G${g.dh})` : "";
          return `<tr>
            <td><strong>${g.d}</strong>${dh}</td>
            <td><strong>${g.away} ${g.ar}</strong> @ <strong>${g.home} ${g.hr}</strong></td>
            <td>${torResult(g)}</td>
            <td>${badgeFor(g.gt)}</td>
            <td>${parkLabel(g.p)}</td>
            <td><a class="btn btn-primary" href="./game.html?id=${encodeURIComponent(g.id)}">View Card</a></td>
          </tr>`;
        }).join("");
      }

      const start = total ? state.offset + 1 : 0;
      const end = Math.min(state.offset + page.length, total);
      document.getElementById("pager-info").textContent =
        `Showing ${start.toLocaleString()}–${end.toLocaleString()} of ${total.toLocaleString()} games`;
      document.getElementById("prev-btn").disabled = state.offset <= 0;
      document.getElementById("next-btn").disabled = state.offset + state.limit >= total;
    }

    async function init() {
      const res = await fetch("./data/catalog.json");
      const data = await res.json();
      state.team = data.team || "TOR";
      state.parks = data.parks || {};
      state.allGames = data.games;

      const minY = data.seasons.length ? data.seasons[data.seasons.length - 1] : "";
      const maxY = data.seasons.length ? data.seasons[0] : "";
      document.getElementById("stats-pill").textContent =
        `${data.total_games.toLocaleString()} ${state.team} games (${minY}–${maxY})`;

      const seasonSel = document.getElementById("season");
      for (const y of data.seasons) {
        seasonSel.innerHTML += `<option value="${y}">${y}</option>`;
      }
      const oppSel = document.getElementById("opponent");
      for (const t of data.opponents) {
        oppSel.innerHTML += `<option value="${t}">${t}</option>`;
      }

      const idSet = new Set(data.games.map(g => g.id));
      const quickRow = document.getElementById("quick-row");
      let anyQuick = false;
      for (const [gid, label] of ICONIC) {
        if (idSet.has(gid)) {
          quickRow.innerHTML += `<a class="chip" href="./game.html?id=${gid}">${label}</a>`;
          anyQuick = true;
        }
      }
      if (!anyQuick) quickRow.style.display = "none";

      applyFilters();
    }

    for (const id of ["season", "opponent", "game_type", "sort"]) {
      document.getElementById(id).addEventListener("change", e => {
        state[id] = e.target.value;
        applyFilters();
      });
    }
    document.getElementById("search").addEventListener("input", e => {
      state.search = e.target.value;
      applyFilters();
    });
    document.getElementById("prev-btn").addEventListener("click", () => {
      state.offset = Math.max(0, state.offset - state.limit);
      renderTable();
    });
    document.getElementById("next-btn").addEventListener("click", () => {
      state.offset += state.limit;
      renderTable();
    });

    init();
  </script>
</body>
</html>
"""

_STATIC_GAME_HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Blue Jays Scorecard Viewer</title>
  <style>
    @page { size: letter landscape; margin: 0; }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      background: #e8eef5;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
      color: #16213e;
    }
    .toolbar {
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
    }
    .toolbar a, .toolbar button {
      color: #fff;
      text-decoration: none;
      background: rgba(255,255,255,0.14);
      border: 1px solid rgba(255,255,255,0.28);
      padding: 6px 12px;
      border-radius: 6px;
      font-size: 0.85rem;
      font-weight: 600;
      cursor: pointer;
    }
    .toolbar a:hover, .toolbar button:hover, .toolbar button.active {
      background: #1d63b8;
      border-color: #6cb0ff;
    }
    .toolbar .group { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
    .title { font-weight: 700; font-size: 1rem; }
    .sheets {
      max-width: 1220px;
      margin: 22px auto 36px;
      padding: 0 16px;
      display: flex;
      flex-direction: column;
      gap: 24px;
    }
    .sheet-card {
      background: #fff;
      border-radius: 6px;
      box-shadow: 0 6px 24px rgba(14,42,85,0.16);
      overflow: hidden;
      aspect-ratio: 11 / 8.5;
    }
    .sheet-card.hidden { display: none; }
    .sheet-card svg { width: 100%; height: 100%; display: block; }
    .status-box {
      background: #fff;
      border-radius: 10px;
      padding: 36px;
      text-align: center;
      font-size: 1rem;
      color: #4a5d75;
      box-shadow: 0 2px 10px rgba(14,42,85,0.08);
    }
    footer {
      text-align: center;
      font-size: 0.78rem;
      color: #5a6d85;
      margin: 0 16px 28px;
    }
    @media print {
      body { background: #fff; }
      .toolbar, footer { display: none !important; }
      .sheets { max-width: none; margin: 0; padding: 0; gap: 0; }
      .sheet-card {
        width: 11in;
        height: 8.5in;
        box-shadow: none;
        border-radius: 0;
        page-break-after: always;
        break-after: page;
      }
      .sheet-card:last-child { page-break-after: auto; break-after: auto; }
      .sheet-card.hidden { display: none !important; }
    }
  </style>
</head>
<body>
  <nav class="toolbar">
    <div class="group">
      <a href="./index.html">← Archive</a>
      <span id="game-title" class="title">Loading scorecard...</span>
    </div>
    <div class="group">
      <button id="tab-both" class="active" onclick="setView('both')">Both Sheets</button>
      <button id="tab-away" onclick="setView('away')">Visitor</button>
      <button id="tab-home" onclick="setView('home')">Home</button>
    </div>
    <div class="group">
      <button onclick="window.print()">Print / Save PDF</button>
      <button onclick="downloadSvg('away')">Visitor SVG</button>
      <button onclick="downloadSvg('home')">Home SVG</button>
    </div>
  </nav>
  <main class="sheets" id="sheets-container">
    <div class="status-box" id="status-box">Loading scorecard...</div>
    <section id="sheet-away" class="sheet-card hidden"></section>
    <section id="sheet-home" class="sheet-card hidden"></section>
  </main>
  <footer>
    The information used here was obtained free of charge from and is copyrighted by Retrosheet (www.retrosheet.org).
  </footer>

  <script>
    let currentGame = null;
    let currentId = "";

    function setView(mode) {
      if (!currentGame) return;
      document.getElementById("sheet-away").classList.toggle("hidden", mode === "home");
      document.getElementById("sheet-home").classList.toggle("hidden", mode === "away");
      for (const m of ["both", "away", "home"]) {
        document.getElementById("tab-" + m).classList.toggle("active", m === mode);
      }
    }

    function downloadSvg(side) {
      if (!currentGame) return;
      const svg = side === "away" ? currentGame.away : currentGame.home;
      const blob = new Blob([svg], { type: "image/svg+xml;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `${currentId}_${side}.svg`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    }

    async function fetchGzipJson(url) {
      const resp = await fetch(url);
      if (!resp.ok) throw new Error(`HTTP ${resp.status} fetching ${url}`);
      if (typeof DecompressionStream === "undefined") {
        throw new Error("Your browser does not support native gzip decompression.");
      }
      const stream = resp.body.pipeThrough(new DecompressionStream("gzip"));
      const text = await new Response(stream).text();
      return JSON.parse(text);
    }

    function chunkFromGameId(gid) {
      const m = gid.match(/(\d{4})(\d{2})\d{2}/);
      return m ? `${m[1]}-${m[2]}` : null;
    }

    async function load() {
      const params = new URLSearchParams(window.location.search);
      const gid = (params.get("id") || "").trim();
      const statusBox = document.getElementById("status-box");
      if (!gid) {
        statusBox.textContent = "Missing game ID. Return to the archive to pick a game.";
        return;
      }
      currentId = gid;

      const chunkKey = chunkFromGameId(gid);
      if (!chunkKey) {
        statusBox.textContent = `Invalid game ID format: ${gid}`;
        return;
      }

      try {
        const chunk = await fetchGzipJson(`./data/chunks/${chunkKey}.json.gz`);
        const entry = chunk[gid];
        if (!entry) {
          statusBox.textContent = `Scorecard not found for ${gid}.`;
          return;
        }
        currentGame = entry;
        document.title = `${entry.title} — Scorecard`;
        document.getElementById("game-title").textContent = entry.title;
        document.getElementById("sheet-away").innerHTML = entry.away;
        document.getElementById("sheet-home").innerHTML = entry.home;
        statusBox.style.display = "none";
        setView("both");
      } catch (err) {
        statusBox.textContent = `Could not load scorecard for ${gid}: ${err.message}`;
      }
    }

    load();
  </script>
</body>
</html>
"""


def build_static_site(
    output_dir: Path,
    *,
    team: str = BLUE_JAYS_TEAM_ID,
    seasons: list[int] | None = None,
    data_dir: Path | None = None,
) -> BuildSiteResult:
    """Build a self-contained static GitHub Pages site with month-sharded gzipped SVG bundles."""
    settings = Settings.from_env(data_dir)
    source = RetrosheetDataSource(settings)

    output_dir.mkdir(parents=True, exist_ok=True)
    data_out = output_dir / "data"
    chunks_out = data_out / "chunks"
    chunks_out.mkdir(parents=True, exist_ok=True)

    # Write static shell pages & .nojekyll
    (output_dir / ".nojekyll").write_text("", encoding="utf-8")
    (output_dir / "index.html").write_text(_STATIC_INDEX_HTML, encoding="utf-8")
    (output_dir / "game.html").write_text(_STATIC_GAME_HTML, encoding="utf-8")

    games = source.catalog.query_games(seasons=seasons, team=team)

    catalog_entries: list[dict[str, object]] = []
    chunks_buffer: dict[str, dict[str, dict[str, str]]] = {}
    opponents: set[str] = set()
    seasons_seen: set[int] = set()
    parks_seen: dict[str, str] = {}
    errors: list[str] = []

    team_upper = team.upper()

    for summary in games:
        try:
            sc = source.load_scorecard(summary.game_id)
            away_svg = render_team_svg(sc, side="away")
            home_svg = render_team_svg(sc, side="home")
        except Exception as exc:
            errors.append(f"{summary.game_id}: {exc}")
            continue

        m = sc.metadata
        chunk_key = f"{m.date.year:04d}-{m.date.month:02d}"
        title = (
            f"{m.away_team.team_id} {sc.away.totals.r} @ {m.home_team.team_id} {sc.home.totals.r} "
            f"({m.date.isoformat()})"
        )
        chunks_buffer.setdefault(chunk_key, {})[m.game_id] = {
            "title": title,
            "away": away_svg,
            "home": home_svg,
        }

        catalog_entries.append(
            {
                "id": m.game_id,
                "s": m.season,
                "d": m.date.isoformat(),
                "dh": m.doubleheader_number,
                "gt": m.game_type.value,
                "away": m.away_team.team_id,
                "home": m.home_team.team_id,
                "ar": sc.away.totals.r,
                "hr": sc.home.totals.r,
                "p": m.venue.park_id,
            }
        )
        seasons_seen.add(m.season)
        if m.venue.park_id and m.venue.name:
            parks_seen[m.venue.park_id] = m.venue.name
        if m.away_team.team_id != team_upper:
            opponents.add(m.away_team.team_id)
        if m.home_team.team_id != team_upper:
            opponents.add(m.home_team.team_id)

    total_bytes = 0
    for chunk_key, payload in sorted(chunks_buffer.items()):
        raw_json = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        gz_bytes = gzip.compress(raw_json, compresslevel=9)
        chunk_path = chunks_out / f"{chunk_key}.json.gz"
        chunk_path.write_bytes(gz_bytes)
        total_bytes += len(gz_bytes)

    catalog_payload = {
        "team": team_upper,
        "total_games": len(catalog_entries),
        "seasons": sorted(seasons_seen, reverse=True),
        "opponents": sorted(opponents),
        "parks": parks_seen,
        "built_at": dt.datetime.now(dt.timezone.utc).isoformat(),
        "attribution": RETROSHEET_NOTICE,
        "games": catalog_entries,
    }
    catalog_path = data_out / "catalog.json"
    catalog_bytes = json.dumps(catalog_payload, separators=(",", ":")).encode("utf-8")
    catalog_path.write_bytes(catalog_bytes)
    total_bytes += len(catalog_bytes)

    return BuildSiteResult(
        output_dir=output_dir,
        games_built=len(catalog_entries),
        chunks_written=len(chunks_buffer),
        total_bytes=total_bytes,
        errors=errors,
    )
