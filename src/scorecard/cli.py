"""Typer + Rich CLI for fetching, indexing, inspecting, exporting, and verifying scorecards."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from scorecard.config import BLUE_JAYS_FIRST_SEASON, BLUE_JAYS_TEAM_ID, Settings
from scorecard.models.scorecard import Scorecard, ScorecardCell, TeamScorecard
from scorecard.render.pdf import (
    export_scorecard_html,
    export_scorecard_pdf,
    export_scorecard_svg,
)
from scorecard.sources.retrosheet.builder import RetrosheetDataSource
from scorecard.sources.retrosheet.gamelog import GameLogRecord, load_gamelogs
from scorecard.verification.validator import validate_against_gamelog, validate_invariants

app = typer.Typer(
    name="scorecard",
    help="Fetch, parse, inspect, and verify MLB play-by-play data into baseball scorecards.",
    no_args_is_help=True,
)
console = Console()


def _parse_seasons_spec(spec: str) -> list[int]:
    """Parse season spec like '1993', '1977,1993,2015', or '1977-2025'."""
    seasons: set[int] = set()
    for part in spec.split(","):
        p = part.strip()
        if not p:
            continue
        if "-" in p:
            lo_s, hi_s = p.split("-", 1)
            lo, hi = int(lo_s.strip()), int(hi_s.strip())
            if lo > hi:
                lo, hi = hi, lo
            seasons.update(range(lo, hi + 1))
        else:
            seasons.add(int(p))
    return sorted(seasons)


def _get_source(data_dir: Path | None) -> RetrosheetDataSource:
    settings = Settings.from_env(data_dir)
    return RetrosheetDataSource(settings)


@app.command()
def fetch(
    seasons: str | None = typer.Option(
        None,
        "--seasons",
        "-s",
        help="Seasons to fetch, e.g. '1993', '1977,1993,2015', or '1977-2025'.",
    ),
    all_bluejays: bool = typer.Option(
        False,
        "--all-bluejays",
        help="Fetch every Blue Jays season from 1977 through the latest completed year.",
    ),
    postseason: bool = typer.Option(
        True,
        "--postseason/--no-postseason",
        help="Include postseason event archives.",
    ),
    with_gamelogs: bool = typer.Option(
        False,
        "--with-gamelogs",
        help="Also download Retrosheet Game Logs (GLYYYY.TXT) for oracle verification.",
    ),
    force: bool = typer.Option(False, "--force", help="Re-download and re-extract cached archives."),
    data_dir: Path | None = typer.Option(None, "--data-dir", help="Override local cache directory."),
) -> None:
    """Download, extract, and index Retrosheet season archives."""
    if all_bluejays:
        latest = dt.date.today().year
        season_list = list(range(BLUE_JAYS_FIRST_SEASON, latest + 1))
    elif seasons:
        season_list = _parse_seasons_spec(seasons)
    else:
        console.print("[red]Provide --seasons (e.g. '1993' or '1977-2024') or --all-bluejays.[/red]")
        raise typer.Exit(code=1)

    source = _get_source(data_dir)
    for year in season_list:
        console.print(f"[cyan]Fetching Retrosheet {year}...[/cyan]")
        res = source.downloader.fetch_season(
            year,
            include_postseason=postseason,
            include_gamelogs=with_gamelogs,
            force=force,
        )
        for warn in res.warnings:
            console.print(f"  [yellow]Warning:[/yellow] {warn}")
        files = source.downloader.discover_event_files(year)
        indexed = source.catalog.index_event_files(files, source=source.name)
        console.print(f"  [green]Indexed {indexed} games from {len(files)} event files.[/green]")

    total = source.catalog.count_games()
    console.print(f"[bold green]Done.[/bold green] Catalog now tracks {total:,} games.")


@app.command("list")
def list_games(
    season: int | None = typer.Option(None, "--season", "-s", help="Filter by season year."),
    team: str | None = typer.Option(BLUE_JAYS_TEAM_ID, "--team", "-t", help="Team code (e.g. TOR)."),
    all_teams: bool = typer.Option(False, "--all-teams", help="Show games for all MLB teams."),
    opponent: str | None = typer.Option(None, "--opponent", "-o", help="Filter by opponent team code."),
    game_type: str | None = typer.Option(
        None, "--type", help="Filter by game type (regular, postseason, world_series, lcs, division_series, wildcard)."
    ),
    limit: int = typer.Option(50, "--limit", "-n", help="Max rows to display (0 for unlimited)."),
    data_dir: Path | None = typer.Option(None, "--data-dir", help="Override local cache directory."),
) -> None:
    """List indexed games from the local SQLite catalog."""
    source = _get_source(data_dir)
    team_filter = None if all_teams else team
    games = source.catalog.query_games(
        season=season,
        team=team_filter,
        opponent=opponent,
        game_type=game_type,
        limit=None if limit == 0 else limit,
    )

    table = Table(title=f"Indexed Games ({len(games)} shown)")
    table.add_column("Game ID", style="bold cyan")
    table.add_column("Date")
    table.add_column("Matchup")
    table.add_column("Type")
    table.add_column("Park")

    parks = source.get_parks()
    for g in games:
        dh_suffix = f" (G{g.doubleheader_number})" if g.doubleheader_number else ""
        park_display = parks[g.park_id].name if g.park_id in parks and parks[g.park_id].name else g.park_id
        table.add_row(
            g.game_id,
            f"{g.date.isoformat()}{dh_suffix}",
            f"{g.away_team} @ {g.home_team}",
            g.game_type.value,
            park_display,
        )
    console.print(table)


def _format_cell_preview(cell: ScorecardCell) -> str:
    parts: list[str] = [cell.primary_notation]
    if cell.rbi:
        parts.append(f"{cell.rbi}RBI")
    if cell.final_balls is not None and cell.final_strikes is not None:
        parts.append(f"({cell.final_balls}-{cell.final_strikes})")
    if cell.scored:
        parts.append("★R" if not cell.is_unearned_run else "☆UR")
    elif cell.batter_out_number is not None:
        parts.append(f"⊗{cell.batter_out_number}")
    elif cell.left_on_base and cell.stranded_base:
        parts.append(f"LOB@{cell.stranded_base}B")
    return " ".join(parts)


def _render_team_preview(scorecard: Scorecard, ts: TeamScorecard, label: str) -> None:
    grid = Table(title=f"{label}: {ts.team.full_name} ({ts.team.team_id}) — Scorecard Grid", show_lines=True)
    grid.add_column("# / Player", style="bold", no_wrap=True)
    for col in ts.inning_columns:
        hdr = f"{col.inning}+" if col.is_continuation else str(col.inning)
        grid.add_column(hdr, justify="center")
    grid.add_column("AB-R-H-RBI", justify="right")

    cells_map: dict[tuple[int, int], ScorecardCell] = {
        (c.lineup_slot, c.column_index): c for c in ts.cells
    }
    batter_map = {b.player_id: b for b in ts.batters}

    for slot_hist in ts.lineup_slots:
        if slot_hist.slot == 0:
            continue
        names: list[str] = []
        stat_lines: list[str] = []
        for entry in slot_hist.entries:
            pref = scorecard.players.get(entry.player_id)
            pname = pref.display_name if pref else entry.player_id
            pos_str = "/".join(p.position.short_label for p in entry.positions)
            prefix = f"{slot_hist.slot}. " if entry is slot_hist.entries[0] else "   ↳ "
            names.append(f"{prefix}{pname} ({pos_str}, i{entry.entered_inning})")
            bl = batter_map.get(entry.player_id)
            if bl:
                stat_lines.append(f"{bl.ab}-{bl.r}-{bl.h}-{bl.rbi}")

        row_cells = ["\n".join(names)]
        for col in ts.inning_columns:
            cell = cells_map.get((slot_hist.slot, col.column_index))
            row_cells.append(_format_cell_preview(cell) if cell else "")
        row_cells.append("\n".join(stat_lines))
        grid.add_row(*row_cells)

    # Bottom summary row matching scorecard2020_blue.pdf (R/H, E/LOB, K/BB)
    summary_row = ["R/H\nE/LOB\nK/BB"]
    for col in ts.inning_columns:
        summary_row.append(
            f"{col.runs}/{col.hits}\n{col.defensive_errors}/{col.lob}\n{col.strikeouts}/{col.walks}"
        )
    summary_row.append(f"{ts.totals.ab}-{ts.totals.r}-{ts.totals.h}-{ts.totals.rbi}")
    grid.add_row(*summary_row)
    console.print(grid)

    # Pitching table (same team's pitchers, matching scorecard2020_blue.pdf)
    ptable = Table(title=f"{ts.team.team_id} Pitching")
    for col_name in ("Pitcher", "Dec", "IP", "BF", "H", "R", "ER", "BB", "K", "HR"):
        ptable.add_column(col_name, justify="right" if col_name not in {"Pitcher", "Dec"} else "left")
    for pl in ts.pitchers:
        pref = scorecard.players.get(pl.player_id)
        pname = pref.full_name if pref else pl.player_id
        ptable.add_row(
            pname,
            pl.decision or "",
            pl.ip_display,
            str(pl.bf),
            str(pl.h),
            str(pl.r),
            str(pl.er),
            str(pl.bb),
            str(pl.so),
            str(pl.hr),
        )
    console.print(ptable)


@app.command()
def inspect(
    game_id: str = typer.Argument(..., help="Retrosheet game ID, e.g. TOR199310230."),
    data_dir: Path | None = typer.Option(None, "--data-dir", help="Override local cache directory."),
) -> None:
    """Parse a game and print its line score, scorecard grid preview, and pitching lines."""
    source = _get_source(data_dir)
    try:
        sc = source.load_scorecard(game_id)
    except KeyError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from None

    m = sc.metadata
    header = (
        f"[bold]{m.away_team.full_name} ({m.away_team.team_id}) @ "
        f"{m.home_team.full_name} ({m.home_team.team_id})[/bold]\n"
        f"Date: {m.date.isoformat()}  |  Venue: {m.venue.display_name}  |  "
        f"Start: {m.start_time or '?'}  |  Type: {m.game_type.value}\n"
        f"Attendance: {m.attendance or '?'}  |  Duration: {m.duration_minutes or '?'} min  |  "
        f"DH: {'Yes' if m.used_dh else 'No'}"
    )
    console.print(Panel(header, title=f"Game {m.game_id}", border_style="blue"))

    # Line score
    max_inn = max(len(sc.box_score.away_linescore), len(sc.box_score.home_linescore))
    ls_table = Table(title="Line Score")
    ls_table.add_column("Team", style="bold")
    for i in range(1, max_inn + 1):
        ls_table.add_column(str(i), justify="right")
    for h in ("R", "H", "E", "LOB"):
        ls_table.add_column(h, justify="right", style="bold")

    away_vals = [str(sc.box_score.away_linescore[i]) if i < len(sc.box_score.away_linescore) else "" for i in range(max_inn)]
    home_vals = [str(sc.box_score.home_linescore[i]) if i < len(sc.box_score.home_linescore) else "x" for i in range(max_inn)]
    ls_table.add_row(
        m.away_team.team_id,
        *away_vals,
        str(sc.away.totals.r),
        str(sc.away.totals.h),
        str(sc.away.totals.errors),
        str(sc.away.totals.lob),
    )
    ls_table.add_row(
        m.home_team.team_id,
        *home_vals,
        str(sc.home.totals.r),
        str(sc.home.totals.h),
        str(sc.home.totals.errors),
        str(sc.home.totals.lob),
    )
    console.print(ls_table)

    _render_team_preview(sc, sc.away, "VISITOR")
    _render_team_preview(sc, sc.home, "HOME")

    report = validate_invariants(sc)
    if report.passed:
        console.print("[green]Invariant check: PASSED[/green]")
    else:
        console.print(f"[red]Invariant check: FAILED ({len(report.issues)} issues)[/red]")
        for issue in report.issues:
            console.print(f"  - [{issue.severity}] {issue.field}: {issue.message}")


@app.command()
def export(
    game_id: str = typer.Argument(..., help="Retrosheet game ID, e.g. TOR199310230."),
    output: Path = typer.Option(..., "--output", "-o", help="Output JSON file path."),
    indent: int = typer.Option(2, "--indent", help="JSON indentation spaces."),
    data_dir: Path | None = typer.Option(None, "--data-dir", help="Override local cache directory."),
) -> None:
    """Export a parsed canonical Scorecard to JSON."""
    source = _get_source(data_dir)
    try:
        sc = source.load_scorecard(game_id)
    except KeyError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from None

    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(sc.model_dump_json(indent=indent), encoding="utf-8")
    console.print(f"[green]Exported {game_id} to {output}[/green]")


@app.command()
def render(
    game_id: str = typer.Argument(..., help="Retrosheet game ID, e.g. TOR199310230."),
    output: Path = typer.Option(
        ...,
        "--output",
        "-o",
        help="Output file path (.pdf for 2-page PDF, .svg for SVG sheet(s), or .html for print HTML).",
    ),
    side: str | None = typer.Option(
        None,
        "--side",
        help="For .svg output only: 'away' or 'home' (default outputs both <stem>_away.svg and <stem>_home.svg).",
    ),
    data_dir: Path | None = typer.Option(None, "--data-dir", help="Override local cache directory."),
) -> None:
    """Render a game scorecard matching scorecard2020_blue.pdf to PDF, SVG, or print HTML."""
    source = _get_source(data_dir)
    try:
        sc = source.load_scorecard(game_id)
    except KeyError as exc:
        console.print(f"[red]{exc}[/red]")
        raise typer.Exit(code=1) from None

    suffix = output.suffix.lower()
    if suffix == ".pdf":
        written = export_scorecard_pdf(sc, output)
        console.print(f"[green]Rendered 2-page PDF scorecard for {game_id} → {written}[/green]")
    elif suffix == ".html":
        written = export_scorecard_html(sc, output)
        console.print(f"[green]Rendered print HTML scorecard for {game_id} → {written}[/green]")
    elif suffix == ".svg":
        paths = export_scorecard_svg(sc, output, side=side)
        for p in paths:
            console.print(f"[green]Rendered SVG scorecard for {game_id} → {p}[/green]")
    else:
        console.print(f"[red]Unsupported output extension '{suffix}'. Use .pdf, .svg, or .html.[/red]")
        raise typer.Exit(code=1)


@app.command()
def serve(
    host: str = typer.Option("127.0.0.1", "--host", help="Bind host address."),
    port: int = typer.Option(8000, "--port", "-p", help="Bind TCP port."),
    data_dir: Path | None = typer.Option(None, "--data-dir", help="Override local cache directory."),
) -> None:
    """Launch the local web UI to browse Blue Jays games and view/print scorecards."""
    import uvicorn

    from scorecard.web.app import create_app

    web_app = create_app(data_dir=data_dir)
    console.print(f"[bold cyan]Starting Blue Jays Scorecard UI at http://{host}:{port}[/bold cyan]")
    uvicorn.run(web_app, host=host, port=port)


@app.command("build-site")
def build_site(
    output: Path = typer.Option(
        Path("dist-site"),
        "--output",
        "-o",
        help="Output directory for the static GitHub Pages site.",
    ),
    team: str = typer.Option(BLUE_JAYS_TEAM_ID, "--team", "-t", help="Team code to build site for (default TOR)."),
    seasons: str | None = typer.Option(
        None,
        "--seasons",
        "-s",
        help="Optional subset of seasons (e.g. '1992-1993,2015'). Defaults to all indexed seasons.",
    ),
    data_dir: Path | None = typer.Option(None, "--data-dir", help="Override local cache directory."),
) -> None:
    """Build a static GitHub Pages site with month-sharded gzipped SVG scorecards."""
    from scorecard.web.static_site import build_static_site

    season_list = _parse_seasons_spec(seasons) if seasons else None
    console.print(f"[cyan]Building static site for {team.upper()} into {output}...[/cyan]")
    res = build_static_site(output, team=team, seasons=season_list, data_dir=data_dir)
    mb = res.total_bytes / (1024 * 1024)
    console.print(
        f"[bold green]Built {res.games_built:,} games across {res.chunks_written} chunks "
        f"({mb:.1f} MB) in {res.output_dir}[/bold green]"
    )
    if res.errors:
        console.print(f"[yellow]{len(res.errors)} games skipped due to errors:[/yellow]")
        for err in res.errors[:10]:
            console.print(f"  - {err}")


@app.command("fetch-uniforms")
def fetch_uniforms(
    seasons: str | None = typer.Option(
        None,
        "--seasons",
        "-s",
        help="Seasons to fetch uniform numbers for (e.g. '1977-2026').",
    ),
    all_bluejays: bool = typer.Option(
        False,
        "--all-bluejays",
        help="Fetch 1977 through current year.",
    ),
    output: Path | None = typer.Option(
        None,
        "--output",
        "-o",
        help="Optional output path (defaults to bundled src/scorecard/data/uniform_numbers.csv.gz).",
    ),
    data_dir: Path | None = typer.Option(None, "--data-dir", help="Override local cache directory."),
) -> None:
    """Fetch historical MLB jersey numbers (MLB Stats API + Chadwick for 2000+, Wikipedia for 1977-1999)."""
    from scorecard.sources.uniforms import BUNDLED_UNIFORMS_PATH, fetch_all_uniform_numbers

    if all_bluejays:
        season_list = list(range(BLUE_JAYS_FIRST_SEASON, dt.date.today().year + 1))
    elif seasons:
        season_list = _parse_seasons_spec(seasons)
    else:
        console.print("[red]Provide --seasons (e.g. '1977-2026') or --all-bluejays.[/red]")
        raise typer.Exit(code=1)

    settings = Settings.from_env(data_dir)
    console.print(
        f"[cyan]Fetching uniform numbers for {len(season_list)} seasons ({season_list[0]}–{season_list[-1]})...[/cyan]"
    )
    res = fetch_all_uniform_numbers(settings, seasons=season_list, output_path=output)
    target = output or BUNDLED_UNIFORMS_PATH
    kb = target.stat().st_size / 1024 if target.exists() else 0.0
    console.print(
        f"[bold green]Saved {res.total_entries:,} uniform entries ({kb:.1f} KB) to {target}[/bold green]\n"
        f"  MLB Stats API + Chadwick: {res.mlb_api_entries:,}  |  Wikipedia: {res.wikipedia_entries:,}"
    )
    for warn in res.warnings[:10]:
        console.print(f"  [yellow]Warning:[/yellow] {warn}")


@app.command()
def verify(
    seasons: str | None = typer.Option(None, "--seasons", "-s", help="Season spec, e.g. '1977,1993,2024' or '1977-2024'."),
    team: str | None = typer.Option(BLUE_JAYS_TEAM_ID, "--team", "-t", help="Team code (e.g. TOR)."),
    all_teams: bool = typer.Option(False, "--all-teams", help="Verify games for all teams."),
    gamelogs: bool = typer.Option(False, "--gamelogs", help="Cross-check regular-season games against Retrosheet Game Logs."),
    max_shown: int = typer.Option(20, "--max-errors", help="Max failing games to display in detail."),
    data_dir: Path | None = typer.Option(None, "--data-dir", help="Override local cache directory."),
) -> None:
    """Verify parsed scorecards against internal invariants and (optionally) Retrosheet Game Logs."""
    source = _get_source(data_dir)
    season_list = _parse_seasons_spec(seasons) if seasons else None
    team_filter = None if all_teams else team

    games = source.catalog.query_games(seasons=season_list, team=team_filter)
    if not games:
        console.print("[yellow]No games found in catalog matching filters.[/yellow]")
        raise typer.Exit(code=1)

    gamelog_cache: dict[int, dict[str, GameLogRecord]] = {}
    if gamelogs:
        for yr in sorted({g.season for g in games}):
            gl_path = source.downloader.find_gamelog_path(yr)
            if gl_path is not None:
                gamelog_cache[yr] = load_gamelogs(gl_path)

    passed_count = 0
    failed_count = 0
    gamelog_checked = 0
    shown_failures = 0

    for summary in games:
        sc = source.load_scorecard(summary.game_id)
        gl_rec = gamelog_cache.get(summary.season, {}).get(summary.game_id)
        if gl_rec is not None:
            gamelog_checked += 1
            report = validate_against_gamelog(sc, gl_rec)
        else:
            report = validate_invariants(sc)

        if report.passed:
            passed_count += 1
        else:
            failed_count += 1
            if shown_failures < max_shown:
                shown_failures += 1
                console.print(f"[red]FAIL {summary.game_id}[/red] ({summary.away_team}@{summary.home_team} {summary.date}):")
                for issue in report.issues:
                    if issue.severity == "error":
                        console.print(f"    - {issue.field}: {issue.message}")

    total = passed_count + failed_count
    pct = (passed_count / total * 100.0) if total else 0.0
    console.print(
        f"\n[bold]Verification Summary:[/bold] {passed_count}/{total} passed ({pct:.2f}%), "
        f"{failed_count} failed. (Game Log oracle checked: {gamelog_checked})"
    )
    if failed_count > 0:
        raise typer.Exit(code=1)


if __name__ == "__main__":
    app()
