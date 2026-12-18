# Blue Jays Scorecard Generator

A Python library and CLI to fetch, parse, index, and verify MLB play-by-play data into a canonical baseball scorecard model—focused on every Toronto Blue Jays game ever played (1977–present, regular season and postseason), and extensible to all MLB teams.

## Quickstart

```bash
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
```

### Fetch Retrosheet Seasons & Index Games

```bash
# Fetch specific seasons (regular season + postseason + optional game logs for verification)
.venv/bin/scorecard fetch --seasons 1977,1993,2015,2024 --with-gamelogs

# List Blue Jays games for a season
.venv/bin/scorecard list --season 1993 --team TOR

# Inspect a parsed scorecard in the terminal (e.g. 1993 World Series Game 6)
.venv/bin/scorecard inspect TOR199310230

# Render a print-ready 2-page landscape PDF (or .svg / .html) matching scorecard2020_blue.pdf
.venv/bin/scorecard render TOR199310230 -o ws1993g6.pdf

# Launch the local web browser UI to search & print all indexed Blue Jays games
.venv/bin/scorecard serve --port 8000

# Build the static GitHub Pages site (for all indexed Blue Jays games)
.venv/bin/scorecard build-site --team TOR --output dist-site

# Refresh bundled historical uniform numbers (MLB Stats API + Chadwick + Wikipedia)
.venv/bin/scorecard fetch-uniforms --all-bluejays

# Export canonical Scorecard JSON
.venv/bin/scorecard export TOR199310230 -o ws1993g6.json

# Verify parsed games against internal invariants & Retrosheet Game Logs
.venv/bin/scorecard verify --seasons 1977,1993,2015,2024 --team TOR --gamelogs
```

## Deploying to GitHub Pages

This repository includes [`.github/workflows/deploy-pages.yml`](.github/workflows/deploy-pages.yml), which automatically fetches Retrosheet data (with caching), builds the static archive for all Toronto Blue Jays games (`1977–present`), and deploys to GitHub Pages on every push to `main`:

1. Create a GitHub repository and push this repo to `main`.
2. In your GitHub repo settings, go to **Settings → Pages → Build and deployment → Source** and select **GitHub Actions**.
3. The workflow runs automatically (and can be re-triggered manually from the **Actions** tab whenever a new season is released).

## Architecture

- `src/scorecard/models/`: Source-agnostic Pydantic v2 canonical scorecard models (`Scorecard`, `ScorecardCell`, `BasepathSegment`, `BattedBallInfo`, `InningColumn`, `BoxScore`).
- `src/scorecard/sources/retrosheet/`: Retrosheet downloader, raw `.EVA`/`.EVN`/`.EVE`/`.ROS` parser, complete play-string & pitch-sequence parser, stateful baseball simulation engine, hit-location spray mapper, scorecard builder, and Game Log parser.
- `src/scorecard/render/`: Parametric SVG scorecard renderer matching `scorecard2020_blue.pdf` and 2-page US Letter landscape PDF/HTML exporter.
- `src/scorecard/web/`: Local FastAPI web UI (`scorecard serve`) and static GitHub Pages builder (`scorecard build-site`).
- `src/scorecard/storage/`: SQLite game catalog (`data/catalog.sqlite`) with byte-offset indexing for instant single-game lookup.
- `src/scorecard/verification/`: Internal invariant checks and Retrosheet Game Log oracle cross-checker.
- `src/scorecard/cli.py`: Typer + Rich CLI (`scorecard`).

## Data Attribution

- **Play-by-Play & Rosters**: The information used here was obtained free of charge from and is copyrighted by [Retrosheet](https://www.retrosheet.org/). Interested parties may contact Retrosheet at "www.retrosheet.org".
- **Historical Uniform Numbers**: Enriched from MLB Stats API + [Chadwick Bureau Register](https://github.com/chadwickbureau/register) (2000–present) and [Wikipedia](https://en.wikipedia.org/) MLB season rosters (1977–1999, CC BY-SA).
