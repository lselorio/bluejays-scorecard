"""Line-level Retrosheet event (.EVA/.EVN/.EVE), roster (.ROS), TEAM, and parkcode.txt parser."""

from __future__ import annotations

import csv
import io
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

from scorecard.models.enums import GameType, Hand
from scorecard.models.game import PlayerRef, TeamInfo, VenueInfo


@dataclass(frozen=True)
class RawStartRecord:
    player_id: str
    name: str
    team_side: int  # 0=away, 1=home
    slot: int  # 1..9 (or 0 for pitcher when DH in use)
    position: int  # 1..10
    line_no: int = 0


@dataclass(frozen=True)
class RawPlayRecord:
    inning: int
    team_side: int  # 0=away, 1=home
    batter_id: str
    count: str
    pitches: str
    play_string: str
    line_no: int = 0


@dataclass(frozen=True)
class RawSubRecord:
    player_id: str
    name: str
    team_side: int
    slot: int
    position: int
    line_no: int = 0


@dataclass(frozen=True)
class RawAdjRecord:
    kind: str  # "badj", "padj", "ladj", "radj", "presadj"
    field1: str
    field2: str
    line_no: int = 0


@dataclass(frozen=True)
class RawCommentRecord:
    text: str
    line_no: int = 0


RawEvent = RawPlayRecord | RawSubRecord | RawAdjRecord | RawCommentRecord


@dataclass
class RawGame:
    game_id: str
    source_file: str = ""
    byte_offset: int = 0
    game_type: GameType = GameType.REGULAR
    info: dict[str, str] = field(default_factory=dict)
    starters: list[RawStartRecord] = field(default_factory=list)
    events: list[RawEvent] = field(default_factory=list)
    earned_runs: dict[str, int] = field(default_factory=dict)
    extra_data: list[tuple[str, ...]] = field(default_factory=list)


def detect_game_type(file_path: Path | str) -> GameType:
    stem = Path(file_path).stem.upper()
    suffix = Path(file_path).suffix.upper()
    if suffix in {".EVA", ".EVN"}:
        return GameType.REGULAR
    if "WS" in stem:
        return GameType.WORLD_SERIES
    if "LCS" in stem or "LC" in stem:
        return GameType.LCS
    if any(tok in stem for tok in ("ALD", "NLD", "LDS", "DV", "DS")):
        return GameType.DIVISION_SERIES
    if any(tok in stem for tok in ("ALW", "NLW", "WC")):
        return GameType.WILDCARD
    if "AS" in stem or "ALL" in stem:
        return GameType.ALL_STAR
    return GameType.REGULAR if suffix != ".EVE" else GameType.UNKNOWN


def _parse_csv_line(line: str) -> list[str]:
    # Fast path for lines without quotes
    if '"' not in line:
        return [part.strip() for part in line.split(",")]
    reader = csv.reader(io.StringIO(line))
    return next(reader, [])


def _apply_record(game: RawGame, fields: list[str], line_no: int) -> None:
    if not fields:
        return
    rec = fields[0].strip().lower()
    if rec == "info" and len(fields) >= 3:
        key = fields[1].strip().lower()
        val = ",".join(fields[2:]).strip() if len(fields) > 3 else fields[2].strip()
        game.info[key] = val
    elif rec == "start" and len(fields) >= 6:
        game.starters.append(
            RawStartRecord(
                player_id=fields[1].strip(),
                name=fields[2].strip().strip('"'),
                team_side=int(fields[3].strip()),
                slot=int(fields[4].strip()),
                position=int(fields[5].strip()),
                line_no=line_no,
            )
        )
    elif rec == "play" and len(fields) >= 7:
        game.events.append(
            RawPlayRecord(
                inning=int(fields[1].strip()),
                team_side=int(fields[2].strip()),
                batter_id=fields[3].strip(),
                count=fields[4].strip(),
                pitches=fields[5].strip(),
                play_string=fields[6].strip(),
                line_no=line_no,
            )
        )
    elif rec == "sub" and len(fields) >= 6:
        game.events.append(
            RawSubRecord(
                player_id=fields[1].strip(),
                name=fields[2].strip().strip('"'),
                team_side=int(fields[3].strip()),
                slot=int(fields[4].strip()),
                position=int(fields[5].strip()),
                line_no=line_no,
            )
        )
    elif rec in {"badj", "padj", "ladj", "radj", "presadj"} and len(fields) >= 3:
        game.events.append(
            RawAdjRecord(
                kind=rec,
                field1=fields[1].strip(),
                field2=fields[2].strip(),
                line_no=line_no,
            )
        )
    elif rec == "com" and len(fields) >= 2:
        text = ",".join(fields[1:]).strip().strip('"')
        game.events.append(RawCommentRecord(text=text, line_no=line_no))
    elif rec == "data" and len(fields) >= 4:
        data_kind = fields[1].strip().lower()
        if data_kind == "er":
            try:
                game.earned_runs[fields[2].strip()] = int(fields[3].strip())
            except ValueError:
                game.extra_data.append(tuple(fields[1:]))
        else:
            game.extra_data.append(tuple(fields[1:]))


def parse_raw_games_from_text(
    text: str,
    *,
    source_file: str = "",
    game_type: GameType | None = None,
) -> list[RawGame]:
    """Parse one or more Retrosheet games from an in-memory string (useful for tests/fixtures)."""
    resolved_type = game_type if game_type is not None else detect_game_type(source_file)
    games: list[RawGame] = []
    current: RawGame | None = None

    for line_no, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if not line:
            continue
        fields = _parse_csv_line(line)
        if not fields:
            continue
        if fields[0].strip().lower() == "id" and len(fields) >= 2:
            if current is not None:
                games.append(current)
            current = RawGame(
                game_id=fields[1].strip(),
                source_file=source_file,
                byte_offset=0,
                game_type=resolved_type,
            )
        elif current is not None:
            _apply_record(current, fields, line_no)

    if current is not None:
        games.append(current)
    return games


def iter_raw_games(file_path: Path) -> Iterator[RawGame]:
    """Stream RawGame records from a Retrosheet event file, capturing exact byte offsets."""
    resolved_type = detect_game_type(file_path)
    source_str = str(file_path)
    current: RawGame | None = None

    with file_path.open("rb") as fh:
        line_no = 0
        while True:
            offset = fh.tell()
            raw_bytes = fh.readline()
            if not raw_bytes:
                break
            line_no += 1
            line = raw_bytes.decode("latin-1").strip()
            if not line:
                continue
            fields = _parse_csv_line(line)
            if not fields:
                continue
            if fields[0].strip().lower() == "id" and len(fields) >= 2:
                if current is not None:
                    yield current
                current = RawGame(
                    game_id=fields[1].strip(),
                    source_file=source_str,
                    byte_offset=offset,
                    game_type=resolved_type,
                )
            elif current is not None:
                _apply_record(current, fields, line_no)

    if current is not None:
        yield current


def load_raw_game_at_offset(file_path: Path, byte_offset: int) -> RawGame:
    """Seek directly to byte_offset and parse a single Retrosheet game."""
    resolved_type = detect_game_type(file_path)
    source_str = str(file_path)
    game: RawGame | None = None

    with file_path.open("rb") as fh:
        fh.seek(byte_offset)
        line_no = 0
        while True:
            raw_bytes = fh.readline()
            if not raw_bytes:
                break
            line_no += 1
            line = raw_bytes.decode("latin-1").strip()
            if not line:
                continue
            fields = _parse_csv_line(line)
            if not fields:
                continue
            if fields[0].strip().lower() == "id" and len(fields) >= 2:
                if game is not None:
                    break
                game = RawGame(
                    game_id=fields[1].strip(),
                    source_file=source_str,
                    byte_offset=byte_offset,
                    game_type=resolved_type,
                )
            elif game is not None:
                _apply_record(game, fields, line_no)

    if game is None:
        raise ValueError(f"No Retrosheet game found at offset {byte_offset} in {file_path}")
    return game


def _parse_hand(value: str) -> Hand:
    v = value.strip().upper()
    if v == "L":
        return Hand.LEFT
    if v == "R":
        return Hand.RIGHT
    if v == "B":
        return Hand.SWITCH
    return Hand.UNKNOWN


def load_rosters(dirs: list[Path]) -> dict[str, PlayerRef]:
    """Load all .ROS roster files from the given directories into a player_id -> PlayerRef map."""
    players: dict[str, PlayerRef] = {}
    for directory in dirs:
        if not directory.exists():
            continue
        for ros_file in sorted(directory.rglob("*")):
            if ros_file.suffix.upper() != ".ROS":
                continue
            with ros_file.open("r", encoding="latin-1", newline="") as fh:
                reader = csv.reader(fh)
                for row in reader:
                    if len(row) < 5:
                        continue
                    pid = row[0].strip()
                    if not pid:
                        continue
                    players[pid] = PlayerRef(
                        player_id=pid,
                        last_name=row[1].strip(),
                        first_name=row[2].strip(),
                        bats=_parse_hand(row[3]),
                        throws=_parse_hand(row[4]),
                    )
    return players


def load_teams(dirs: list[Path]) -> dict[str, TeamInfo]:
    """Load TEAM{YYYY} files from the given directories into a team_id -> TeamInfo map."""
    teams: dict[str, TeamInfo] = {}
    for directory in dirs:
        if not directory.exists():
            continue
        for team_file in sorted(directory.rglob("TEAM*")):
            if not team_file.is_file():
                continue
            with team_file.open("r", encoding="latin-1", newline="") as fh:
                reader = csv.reader(fh)
                for row in reader:
                    if len(row) < 4:
                        continue
                    tid = row[0].strip()
                    if not tid:
                        continue
                    teams[tid] = TeamInfo(
                        team_id=tid,
                        league=row[1].strip(),
                        city=row[2].strip(),
                        name=row[3].strip(),
                    )
    return teams


# Recent temporary MLB parks not yet present in older parkcode.txt snapshots
_FALLBACK_PARKS: dict[str, VenueInfo] = {
    "SAC01": VenueInfo(park_id="SAC01", name="Sutter Health Park", city="West Sacramento", state="CA"),
    "TAM02": VenueInfo(park_id="TAM02", name="George M. Steinbrenner Field", city="Tampa", state="FL"),
}


def load_parks(parkcode_path: Path | None) -> dict[str, VenueInfo]:
    """Load Retrosheet parkcode.txt into a park_id -> VenueInfo map."""
    parks: dict[str, VenueInfo] = dict(_FALLBACK_PARKS)
    if parkcode_path is None or not parkcode_path.exists():
        return parks
    with parkcode_path.open("r", encoding="latin-1", newline="") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            pid = (row.get("PARKID") or "").strip()
            if not pid:
                continue
            parks[pid] = VenueInfo(
                park_id=pid,
                name=(row.get("NAME") or "").strip(),
                city=(row.get("CITY") or "").strip(),
                state=(row.get("STATE") or "").strip(),
            )
    return parks
