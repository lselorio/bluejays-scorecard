"""SQLite catalog indexing Retrosheet games with byte offsets for O(1) lookup."""

from __future__ import annotations

import datetime as dt
import re
import sqlite3
from pathlib import Path

from scorecard.models.enums import GameType
from scorecard.models.game import GameSummary
from scorecard.sources.retrosheet.raw_parser import detect_game_type

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS games (
    game_id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    season INTEGER NOT NULL,
    date TEXT NOT NULL,
    doubleheader INTEGER NOT NULL DEFAULT 0,
    game_type TEXT NOT NULL,
    away_team TEXT NOT NULL,
    home_team TEXT NOT NULL,
    park_id TEXT NOT NULL DEFAULT '',
    away_score INTEGER,
    home_score INTEGER,
    file_path TEXT NOT NULL,
    byte_offset INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_games_season ON games(season);
CREATE INDEX IF NOT EXISTS idx_games_away ON games(away_team, season);
CREATE INDEX IF NOT EXISTS idx_games_home ON games(home_team, season);
CREATE INDEX IF NOT EXISTS idx_games_date ON games(date);
"""


def _parse_date_fast(raw_date: str, game_id: str) -> dt.date:
    s = raw_date.strip()
    if s:
        for fmt in ("%Y/%m/%d", "%Y-%m-%d", "%Y%m%d"):
            try:
                return dt.datetime.strptime(s, fmt).date()
            except ValueError:
                continue
    m = re.search(r"(\d{4})(\d{2})(\d{2})", game_id)
    if m:
        return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    return dt.date(1977, 1, 1)


def _scan_event_file_headers(file_path: Path, source: str) -> list[GameSummary]:
    """Fast header-only scan of an .EVA/.EVN/.EVE file recording exact byte offsets."""
    summaries: list[GameSummary] = []
    game_type = detect_game_type(file_path)
    source_str = str(file_path)

    cur_id: str | None = None
    cur_offset = 0
    cur_info: dict[str, str] = {}

    def flush() -> None:
        if cur_id is None:
            return
        gdate = _parse_date_fast(cur_info.get("date", ""), cur_id)
        try:
            dh = int(cur_info.get("number", "0") or "0")
        except ValueError:
            dh = 0
        summaries.append(
            GameSummary(
                game_id=cur_id,
                source=source,
                season=gdate.year,
                date=gdate,
                doubleheader_number=dh,
                game_type=game_type,
                away_team=cur_info.get("visteam", "").upper(),
                home_team=cur_info.get("hometeam", "").upper(),
                park_id=cur_info.get("site", ""),
                file_path=source_str,
                byte_offset=cur_offset,
            )
        )

    with file_path.open("rb") as fh:
        while True:
            offset = fh.tell()
            raw = fh.readline()
            if not raw:
                break
            if raw.startswith(b"id,"):
                flush()
                cur_id = raw[3:].decode("latin-1").strip()
                cur_offset = offset
                cur_info = {}
            elif cur_id is not None and raw.startswith(b"info,"):
                parts = raw[5:].decode("latin-1").strip().split(",", 1)
                if len(parts) == 2:
                    cur_info[parts[0].strip().lower()] = parts[1].strip()

    flush()
    return summaries


class GameCatalog:
    """SQLite-backed game catalog supporting fast filtering across decades of games."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(_SCHEMA_SQL)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        return conn

    def index_event_files(self, files: list[Path], *, source: str = "retrosheet") -> int:
        """Scan event files and upsert game headers into the SQLite catalog."""
        rows: list[tuple[object, ...]] = []
        for path in files:
            if not path.exists():
                continue
            for summary in _scan_event_file_headers(path, source=source):
                rows.append(
                    (
                        summary.game_id,
                        summary.source,
                        summary.season,
                        summary.date.isoformat(),
                        summary.doubleheader_number,
                        summary.game_type.value,
                        summary.away_team,
                        summary.home_team,
                        summary.park_id,
                        summary.away_score,
                        summary.home_score,
                        summary.file_path,
                        summary.byte_offset,
                    )
                )

        if not rows:
            return 0

        with self._connect() as conn:
            conn.executemany(
                """
                INSERT INTO games (
                    game_id, source, season, date, doubleheader, game_type,
                    away_team, home_team, park_id, away_score, home_score,
                    file_path, byte_offset
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(game_id) DO UPDATE SET
                    source=excluded.source,
                    season=excluded.season,
                    date=excluded.date,
                    doubleheader=excluded.doubleheader,
                    game_type=excluded.game_type,
                    away_team=excluded.away_team,
                    home_team=excluded.home_team,
                    park_id=excluded.park_id,
                    file_path=excluded.file_path,
                    byte_offset=excluded.byte_offset
                """,
                rows,
            )
        return len(rows)

    def _row_to_summary(self, row: sqlite3.Row) -> GameSummary:
        return GameSummary(
            game_id=row["game_id"],
            source=row["source"],
            season=row["season"],
            date=dt.date.fromisoformat(row["date"]),
            doubleheader_number=row["doubleheader"],
            game_type=GameType(row["game_type"]),
            away_team=row["away_team"],
            home_team=row["home_team"],
            park_id=row["park_id"],
            away_score=row["away_score"],
            home_score=row["home_score"],
            file_path=row["file_path"],
            byte_offset=row["byte_offset"],
        )

    def get_game(self, game_id: str) -> GameSummary | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM games WHERE game_id = ?", (game_id,)).fetchone()
            return self._row_to_summary(row) if row is not None else None

    def query_games(
        self,
        *,
        season: int | None = None,
        seasons: list[int] | None = None,
        team: str | None = None,
        opponent: str | None = None,
        game_type: str | None = None,
        home_only: bool = False,
        away_only: bool = False,
        limit: int | None = None,
        offset: int = 0,
        descending: bool = False,
    ) -> list[GameSummary]:
        clauses: list[str] = []
        params: list[object] = []

        if season is not None:
            clauses.append("season = ?")
            params.append(season)
        elif seasons:
            placeholders = ",".join("?" for _ in seasons)
            clauses.append(f"season IN ({placeholders})")
            params.extend(seasons)

        if team:
            t = team.upper()
            if home_only:
                clauses.append("home_team = ?")
                params.append(t)
            elif away_only:
                clauses.append("away_team = ?")
                params.append(t)
            else:
                clauses.append("(home_team = ? OR away_team = ?)")
                params.extend([t, t])

        if opponent:
            opp = opponent.upper()
            clauses.append("(home_team = ? OR away_team = ?)")
            params.extend([opp, opp])

        if game_type:
            gt = game_type.lower()
            if gt == "postseason":
                clauses.append("game_type != 'regular'")
            else:
                clauses.append("game_type = ?")
                params.append(gt)

        order_dir = "DESC" if descending else "ASC"
        sql = "SELECT * FROM games"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += f" ORDER BY date {order_dir}, doubleheader {order_dir}, game_id {order_dir}"
        if limit is not None:
            sql += " LIMIT ? OFFSET ?"
            params.extend([limit, offset])

        with self._connect() as conn:
            rows = conn.execute(sql, params).fetchall()
            return [self._row_to_summary(r) for r in rows]

    def count_query(
        self,
        *,
        season: int | None = None,
        team: str | None = None,
        opponent: str | None = None,
        game_type: str | None = None,
    ) -> int:
        clauses: list[str] = []
        params: list[object] = []
        if season is not None:
            clauses.append("season = ?")
            params.append(season)
        if team:
            t = team.upper()
            clauses.append("(home_team = ? OR away_team = ?)")
            params.extend([t, t])
        if opponent:
            opp = opponent.upper()
            clauses.append("(home_team = ? OR away_team = ?)")
            params.extend([opp, opp])
        if game_type:
            gt = game_type.lower()
            if gt == "postseason":
                clauses.append("game_type != 'regular'")
            else:
                clauses.append("game_type = ?")
                params.append(gt)

        sql = "SELECT COUNT(*) AS cnt FROM games"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        with self._connect() as conn:
            row = conn.execute(sql, params).fetchone()
            return int(row["cnt"]) if row is not None else 0

    def list_seasons(self, team: str | None = None) -> list[int]:
        with self._connect() as conn:
            if team:
                t = team.upper()
                rows = conn.execute(
                    "SELECT DISTINCT season FROM games WHERE home_team = ? OR away_team = ? ORDER BY season DESC",
                    (t, t),
                ).fetchall()
            else:
                rows = conn.execute("SELECT DISTINCT season FROM games ORDER BY season DESC").fetchall()
            return [int(r["season"]) for r in rows]

    def list_teams(self) -> list[str]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT DISTINCT home_team AS t FROM games UNION SELECT DISTINCT away_team AS t FROM games ORDER BY t ASC"
            ).fetchall()
            return [str(r["t"]) for r in rows if r["t"]]

    def count_games(self) -> int:
        with self._connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM games").fetchone()
            return int(row["cnt"]) if row is not None else 0
