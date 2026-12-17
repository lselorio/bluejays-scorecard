"""Parser for Retrosheet Game Logs (GLYYYY.TXT) used as an independent verification oracle."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class GameLogRecord:
    """Subset of Retrosheet's 161-column Game Log used to cross-check parsed scorecards."""

    game_id: str  # Synthesized Retrosheet game_id: {home_team}{YYYYMMDD}{dh_num}
    date_yyyymmdd: str
    dh_number: int
    away_team: str
    home_team: str
    away_score: int
    home_score: int
    length_outs: int
    park_id: str
    attendance: int | None
    duration_minutes: int | None
    away_linescore_raw: str
    home_linescore_raw: str
    # Away batting
    away_ab: int
    away_h: int
    away_2b: int
    away_3b: int
    away_hr: int
    away_rbi: int
    away_sh: int
    away_sf: int
    away_hbp: int
    away_bb: int
    away_ibb: int
    away_so: int
    away_sb: int
    away_cs: int
    away_gidp: int
    away_lob: int
    # Away pitching/defense
    away_er: int
    away_errors: int
    # Home batting
    home_ab: int
    home_h: int
    home_2b: int
    home_3b: int
    home_hr: int
    home_rbi: int
    home_sh: int
    home_sf: int
    home_hbp: int
    home_bb: int
    home_ibb: int
    home_so: int
    home_sb: int
    home_cs: int
    home_gidp: int
    home_lob: int
    # Home pitching/defense
    home_er: int
    home_errors: int
    # Decisions
    winning_pitcher_id: str | None
    losing_pitcher_id: str | None
    save_pitcher_id: str | None


def _opt_int(val: str) -> int | None:
    s = val.strip()
    if not s:
        return None
    try:
        return int(s)
    except ValueError:
        return None


def _req_int(val: str) -> int:
    parsed = _opt_int(val)
    return parsed if parsed is not None else 0


def parse_gamelog_linescore(raw: str) -> list[int]:
    """Decode Retrosheet compact line score string like '010200(10)0x' -> [0, 1, 0, 2, 0, 0, 10, 0]."""
    innings: list[int] = []
    i = 0
    s = raw.strip()
    while i < len(s):
        ch = s[i]
        if ch == "(":
            end = s.find(")", i + 1)
            if end == -1:
                break
            innings.append(int(s[i + 1 : end]))
            i = end + 1
        elif ch.isdigit():
            innings.append(int(ch))
            i += 1
        else:
            # 'x' means bottom of last inning not played
            i += 1
    return innings


def load_gamelogs(gamelog_path: Path) -> dict[str, GameLogRecord]:
    """Parse a Retrosheet GLYYYY.TXT file into a dict keyed by Retrosheet game_id."""
    records: dict[str, GameLogRecord] = {}
    with gamelog_path.open("r", encoding="latin-1", newline="") as fh:
        reader = csv.reader(fh)
        for row in reader:
            if len(row) < 99:
                continue
            date_str = row[0].strip()
            dh = _req_int(row[1])
            away_team = row[3].strip()
            home_team = row[6].strip()
            game_id = f"{home_team}{date_str}{dh}"
            rec = GameLogRecord(
                game_id=game_id,
                date_yyyymmdd=date_str,
                dh_number=dh,
                away_team=away_team,
                home_team=home_team,
                away_score=_req_int(row[9]),
                home_score=_req_int(row[10]),
                length_outs=_req_int(row[11]),
                park_id=row[16].strip(),
                attendance=_opt_int(row[17]),
                duration_minutes=_opt_int(row[18]),
                away_linescore_raw=row[19].strip(),
                home_linescore_raw=row[20].strip(),
                # Away offensive stats (0-indexed cols 21..37)
                away_ab=_req_int(row[21]),
                away_h=_req_int(row[22]),
                away_2b=_req_int(row[23]),
                away_3b=_req_int(row[24]),
                away_hr=_req_int(row[25]),
                away_rbi=_req_int(row[26]),
                away_sh=_req_int(row[27]),
                away_sf=_req_int(row[28]),
                away_hbp=_req_int(row[29]),
                away_bb=_req_int(row[30]),
                away_ibb=_req_int(row[31]),
                away_so=_req_int(row[32]),
                away_sb=_req_int(row[33]),
                away_cs=_req_int(row[34]),
                away_gidp=_req_int(row[35]),
                away_lob=_req_int(row[37]),
                # Away pitching/defense (cols 39=team ER, 45=errors)
                away_er=_req_int(row[39]),
                away_errors=_req_int(row[45]),
                # Home offensive stats (cols 49..65)
                home_ab=_req_int(row[49]),
                home_h=_req_int(row[50]),
                home_2b=_req_int(row[51]),
                home_3b=_req_int(row[52]),
                home_hr=_req_int(row[53]),
                home_rbi=_req_int(row[54]),
                home_sh=_req_int(row[55]),
                home_sf=_req_int(row[56]),
                home_hbp=_req_int(row[57]),
                home_bb=_req_int(row[58]),
                home_ibb=_req_int(row[59]),
                home_so=_req_int(row[60]),
                home_sb=_req_int(row[61]),
                home_cs=_req_int(row[62]),
                home_gidp=_req_int(row[63]),
                home_lob=_req_int(row[65]),
                # Home pitching/defense (cols 67=team ER, 73=errors)
                home_er=_req_int(row[67]),
                home_errors=_req_int(row[73]),
                # Decisions (cols 93=WP, 95=LP, 97=SV)
                winning_pitcher_id=row[93].strip() or None,
                losing_pitcher_id=row[95].strip() or None,
                save_pitcher_id=row[97].strip() or None,
            )
            records[game_id] = rec
    return records
