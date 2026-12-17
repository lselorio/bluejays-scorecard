"""Complete parser for Retrosheet play strings and pitch sequences."""

from __future__ import annotations

import re

from scorecard.models.enums import PitchResult, Trajectory
from scorecard.models.events import ParsedPlay, PitchEvent, RunnerAdvance

_BASE_CHAR_TO_INT: dict[str, int] = {
    "B": 0,
    "1": 1,
    "2": 2,
    "3": 3,
    "H": 4,
}

_PITCH_CODE_MAP: dict[str, PitchResult] = {
    "B": PitchResult.BALL,
    "C": PitchResult.CALLED_STRIKE,
    "F": PitchResult.FOUL,
    "H": PitchResult.HIT_BY_PITCH,
    "I": PitchResult.INTENTIONAL_BALL,
    "K": PitchResult.SWINGING_STRIKE,  # Unknown strike; K in pitches is rare
    "L": PitchResult.FOUL_BUNT,
    "M": PitchResult.MISSED_BUNT,
    "N": PitchResult.NO_PITCH,
    "O": PitchResult.FOUL_TIP_BUNT,
    "P": PitchResult.PITCHOUT,
    "Q": PitchResult.PITCHOUT_SWING,
    "R": PitchResult.PITCHOUT_FOUL,
    "S": PitchResult.SWINGING_STRIKE,
    "T": PitchResult.FOUL_TIP,
    "U": PitchResult.UNKNOWN,
    "V": PitchResult.AUTOMATIC_BALL,
    "A": PitchResult.AUTOMATIC_STRIKE,
    "X": PitchResult.IN_PLAY,
    "Y": PitchResult.PITCHOUT_IN_PLAY,
}

_BALL_PITCHES = {
    PitchResult.BALL,
    PitchResult.INTENTIONAL_BALL,
    PitchResult.PITCHOUT,
    PitchResult.AUTOMATIC_BALL,
}

_STRIKE_ALWAYS_INC = {
    PitchResult.CALLED_STRIKE,
    PitchResult.SWINGING_STRIKE,
    PitchResult.MISSED_BUNT,
    PitchResult.FOUL_BUNT,
    PitchResult.FOUL_TIP,
    PitchResult.FOUL_TIP_BUNT,
    PitchResult.PITCHOUT_SWING,
    PitchResult.AUTOMATIC_STRIKE,
}

_FOUL_UNDER_TWO = {
    PitchResult.FOUL,
    PitchResult.PITCHOUT_FOUL,
}

_ADVANCE_RE = re.compile(r"^([B123])([-X])([123H])(.*)$")
_LOCATION_ONLY_RE = re.compile(r"^([1-9]{1,2}(?:LS|LD|LF|XD|D|S|M|F|L)?)$")
_TRAJ_WITH_LOC_RE = re.compile(r"^(BG|BP|BL|G|L|F|P)([1-9]{1,2}(?:LS|LD|LF|XD|D|S|M|F|L)?)?$")
_NON_PA_PREFIXES = ("SB", "CS", "PO", "POCS", "WP", "PB", "BK", "DI", "OA", "FLE", "NP")


def parse_retrosheet_count(count_str: str) -> tuple[int | None, int | None]:
    """Parse Retrosheet 2-char count ('32', '01', '??') into (balls, strikes)."""
    s = count_str.strip()
    if len(s) == 2 and s[0].isdigit() and s[1].isdigit():
        return int(s[0]), int(s[1])
    return None, None


def parse_pitches(pitch_str: str) -> list[PitchEvent]:
    """Parse a Retrosheet pitch sequence string into structured PitchEvents."""
    events: list[PitchEvent] = []
    balls = 0
    strikes = 0
    pending_runner_going = False
    pending_blocked = False
    pending_pickoffs: list[str] = []
    pending_catcher_pickoff = False

    for ch in pitch_str.strip():
        if ch == ".":
            continue
        if ch == ">":
            pending_runner_going = True
            continue
        if ch == "*":
            pending_blocked = True
            continue
        if ch == "+":
            pending_catcher_pickoff = True
            continue
        if ch in {"1", "2", "3"}:
            code = f"+{ch}" if pending_catcher_pickoff else ch
            pending_catcher_pickoff = False
            if events:
                events[-1].pickoff_throws.append(code)
            else:
                pending_pickoffs.append(code)
            continue

        result = _PITCH_CODE_MAP.get(ch.upper(), PitchResult.UNKNOWN)
        if result in _BALL_PITCHES:
            balls = min(balls + 1, 4)
        elif result in _STRIKE_ALWAYS_INC:
            strikes = min(strikes + 1, 3)
        elif result in _FOUL_UNDER_TWO and strikes < 2:
            strikes += 1

        events.append(
            PitchEvent(
                seq=len(events) + 1,
                raw_code=ch,
                result=result,
                balls_after=balls,
                strikes_after=strikes,
                runner_going=pending_runner_going,
                blocked_by_catcher=pending_blocked,
                pickoff_throws=list(pending_pickoffs),
            )
        )
        pending_runner_going = False
        pending_blocked = False
        pending_pickoffs.clear()
        pending_catcher_pickoff = False

    return events


def is_strikeout_looking(pitches: list[PitchEvent]) -> bool | None:
    """Return True if last decisive strike was called (ꓘ), False if swinging (K), None if unknown."""
    for pitch in reversed(pitches):
        if pitch.result in {PitchResult.CALLED_STRIKE, PitchResult.AUTOMATIC_STRIKE}:
            return True
        if pitch.result in {
            PitchResult.SWINGING_STRIKE,
            PitchResult.MISSED_BUNT,
            PitchResult.FOUL_BUNT,
            PitchResult.FOUL_TIP,
            PitchResult.FOUL_TIP_BUNT,
            PitchResult.PITCHOUT_SWING,
        }:
            return False
    return None


def _split_outside_parens(text: str, sep: str) -> list[str]:
    parts: list[str] = []
    buf: list[str] = []
    depth = 0
    for ch in text:
        if ch == "(":
            depth += 1
            buf.append(ch)
        elif ch == ")":
            depth = max(0, depth - 1)
            buf.append(ch)
        elif ch == sep and depth == 0:
            parts.append("".join(buf))
            buf = []
        else:
            buf.append(ch)
    parts.append("".join(buf))
    return parts


def _split_first_outside_parens(text: str, sep: str) -> tuple[str, str]:
    depth = 0
    for idx, ch in enumerate(text):
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
        elif ch == sep and depth == 0:
            return text[:idx], text[idx + 1 :]
    return text, ""


def _extract_paren_groups(text: str) -> list[str]:
    groups: list[str] = []
    depth = 0
    start = -1
    for idx, ch in enumerate(text):
        if ch == "(":
            if depth == 0:
                start = idx + 1
            depth += 1
        elif ch == ")":
            depth = max(0, depth - 1)
            if depth == 0 and start != -1:
                groups.append(text[start:idx])
                start = -1
    return groups


def _parse_fielding_token(token: str) -> tuple[list[int], list[int]]:
    """Extract (fielders, error_fielders) from a fielding/error fragment like '6E4', 'E5/TH', '26'."""
    fielders: list[int] = []
    errors: list[int] = []
    # Only consider part before '/' for fielder/error digits (e.g., E6/TH)
    head = token.split("/", 1)[0]
    i = 0
    while i < len(head):
        ch = head[i]
        if ch == "E" and i + 1 < len(head) and head[i + 1].isdigit():
            pos = int(head[i + 1])
            if 1 <= pos <= 9:
                errors.append(pos)
                fielders.append(pos)
            i += 2
        elif ch.isdigit():
            pos = int(ch)
            if 1 <= pos <= 9:
                fielders.append(pos)
            i += 1
        else:
            i += 1
    return fielders, errors


def parse_advance(raw_adv: str) -> RunnerAdvance | None:
    """Parse a single Retrosheet runner advance like '2-H(E6/TH)(NR)(UR)' or '1X2(64)'."""
    s = raw_adv.strip()
    if not s:
        return None
    match = _ADVANCE_RE.match(s)
    if not match:
        return None

    from_ch, sep, to_ch, tail = match.groups()
    from_base = _BASE_CHAR_TO_INT[from_ch]
    to_base = _BASE_CHAR_TO_INT[to_ch]
    is_out = sep == "X"

    fielders: list[int] = []
    error_fielders: list[int] = []
    is_unearned = False
    is_team_unearned = False
    explicit_rbi = False
    explicit_no_rbi = False
    modifiers: list[str] = []

    saw_error_group = False
    saw_non_error_putout_group = False

    for grp in _extract_paren_groups(tail):
        upper = grp.strip().upper()
        if not upper:
            continue
        if upper == "UR":
            is_unearned = True
        elif upper == "TUR":
            is_team_unearned = True
        elif upper in {"NR", "NORBI"}:
            explicit_no_rbi = True
        elif upper == "RBI":
            explicit_rbi = True
        elif upper in {
            "TH",
            "TH1",
            "TH2",
            "TH3",
            "THH",
            "INT",
            "BINT",
            "RINT",
            "OBS",
            "WP",
            "PB",
            "MREV",
            "UREV",
            "U",
            "NDP",
        }:
            modifiers.append(upper)
        else:
            # Could be a fielding/error sequence, possibly with /TH, /INT, /OBS, etc.
            parts = upper.split("/")
            f_list, e_list = _parse_fielding_token(parts[0])
            if f_list or e_list:
                fielders.extend(f_list)
                error_fielders.extend(e_list)
                if e_list:
                    saw_error_group = True
                else:
                    saw_non_error_putout_group = True
                for extra_mod in parts[1:]:
                    if extra_mod:
                        modifiers.append(extra_mod)
            else:
                modifiers.append(upper)

    # Critical Retrosheet rule: '1X2(6E4)' (error inside the only fielding group) means runner
    # reached safely due to E4 (NOT out). In contrast, 'BX3(95)(E5/TH)' has a separate pure
    # putout group '(95)' alongside '(E5/TH)', so the runner IS out!
    if is_out and saw_error_group and not saw_non_error_putout_group:
        is_out = False

    return RunnerAdvance(
        from_base=from_base,
        to_base=to_base,
        is_out=is_out,
        fielders=fielders,
        error_fielders=error_fielders,
        is_unearned=is_unearned,
        is_team_unearned=is_team_unearned,
        explicit_rbi=explicit_rbi,
        explicit_no_rbi=explicit_no_rbi,
        modifiers=modifiers,
        raw=s,
    )


def _strip_quality_flags(token: str) -> tuple[str, list[str]]:
    """Strip trailing Retrosheet quality/uncertainty flags (+, -, !, #, ?)."""
    flags: list[str] = []
    cleaned = token
    while cleaned and cleaned[-1] in {"+", "-", "!", "#", "?"}:
        flags.append(cleaned[-1])
        cleaned = cleaned[:-1]
    flags.reverse()
    return cleaned, flags


def _parse_fielding_play(basic: str) -> tuple[list[int], list[int], list[int]]:
    """Parse a digit-initial fielding play like '64(1)3', '6E3', '3(B)36(1)', '54(1)/FO'.

    Returns (fielding_sequence, outs_in_basic_play, error_fielders) where bases in
    outs_in_basic_play use 0=batter, 1=1B, 2=2B, 3=3B.
    """
    fielders: list[int] = []
    outs: list[int] = []
    errors: list[int] = []

    i = 0
    saw_explicit_runner_out = False
    saw_explicit_batter_out = False
    fielders_after_last_paren = False
    error_after_last_paren = False

    while i < len(basic):
        ch = basic[i]
        if ch == "(":
            end = basic.find(")", i + 1)
            if end == -1:
                break
            inner = basic[i + 1 : end].strip().upper()
            if inner in _BASE_CHAR_TO_INT:
                base_num = _BASE_CHAR_TO_INT[inner]
                outs.append(base_num)
                saw_explicit_runner_out = True
                if base_num == 0:
                    saw_explicit_batter_out = True
            fielders_after_last_paren = False
            error_after_last_paren = False
            i = end + 1
        elif ch == "E" and i + 1 < len(basic) and basic[i + 1].isdigit():
            pos = int(basic[i + 1])
            if 1 <= pos <= 9:
                errors.append(pos)
                fielders.append(pos)
                error_after_last_paren = True
            i += 2
        elif ch.isdigit():
            pos = int(ch)
            if 1 <= pos <= 9:
                fielders.append(pos)
                fielders_after_last_paren = True
            i += 1
        else:
            i += 1

    # Determine if batter (0) is implicitly out on the basic fielding play:
    # - No explicit runner outs and no error -> batter is out (e.g., 63, 8, 43)
    # - Explicit runner out(s) followed by additional fielder(s) without error and without (B) -> batter also out (e.g., 64(1)3)
    if not saw_explicit_runner_out:
        if not errors:
            outs.append(0)
    elif fielders_after_last_paren and not error_after_last_paren and not saw_explicit_batter_out:
        outs.append(0)

    return fielders, outs, errors


def _parse_modifiers(raw_mods: list[str]) -> tuple[list[str], Trajectory, str | None, list[str]]:
    """Parse slash-separated modifiers into (clean_mods, trajectory, hit_location, flags)."""
    clean_mods: list[str] = []
    flags: list[str] = []
    trajectory = Trajectory.UNKNOWN
    hit_location: str | None = None

    traj_map: dict[str, Trajectory] = {
        "G": Trajectory.GROUND_BALL,
        "L": Trajectory.LINE_DRIVE,
        "F": Trajectory.FLY_BALL,
        "P": Trajectory.POP_UP,
        "BG": Trajectory.BUNT_GROUND,
        "BP": Trajectory.BUNT_POP,
        "BL": Trajectory.BUNT_LINE,
    }

    for raw_mod in raw_mods:
        mod_stripped, mod_flags = _strip_quality_flags(raw_mod.strip())
        flags.extend(mod_flags)
        if not mod_stripped:
            continue
        upper = mod_stripped.upper()
        clean_mods.append(upper)

        if upper in {"GDP", "G"}:
            trajectory = Trajectory.GROUND_BALL
        elif upper == "LDP":
            trajectory = Trajectory.LINE_DRIVE
        elif upper == "BGDP":
            trajectory = Trajectory.BUNT_GROUND
        elif upper == "BPDP":
            trajectory = Trajectory.BUNT_POP
        elif upper == "SF" and trajectory == Trajectory.UNKNOWN:
            trajectory = Trajectory.FLY_BALL
        elif upper == "IF" and trajectory == Trajectory.UNKNOWN:
            trajectory = Trajectory.POP_UP
        else:
            m_traj = _TRAJ_WITH_LOC_RE.match(upper)
            if m_traj:
                t_code, loc_code = m_traj.groups()
                trajectory = traj_map[t_code]
                if loc_code:
                    hit_location = loc_code
                continue

            m_loc = _LOCATION_ONLY_RE.match(upper)
            if m_loc and hit_location is None:
                hit_location = m_loc.group(1)

    if "SH" in clean_mods and trajectory == Trajectory.UNKNOWN:
        trajectory = Trajectory.BUNT_GROUND

    return clean_mods, trajectory, hit_location, flags


def _is_non_pa_primary(event_code: str) -> bool:
    upper = event_code.upper()
    return any(upper.startswith(prefix) for prefix in _NON_PA_PREFIXES)


def parse_play(play_str: str) -> ParsedPlay:
    """Parse a complete Retrosheet play string into a structured ParsedPlay AST."""
    raw = play_str.strip()
    if not raw or raw.upper() == "NP":
        return ParsedPlay(
            raw_play=raw,
            primary_event="NP",
            is_no_play=True,
            is_plate_appearance_event=False,
        )

    main_part, adv_part = _split_first_outside_parens(raw, ".")
    main_segments = _split_outside_parens(main_part, "/")
    raw_basic = main_segments[0].strip()
    raw_mods = main_segments[1:]

    # Strip trailing quality flags from the basic event
    basic_clean, flags = _strip_quality_flags(raw_basic)

    # Parse modifiers
    modifiers, trajectory, hit_location, mod_flags = _parse_modifiers(raw_mods)
    flags.extend(mod_flags)

    # Parse advances
    advances: list[RunnerAdvance] = []
    if adv_part:
        for raw_adv in _split_outside_parens(adv_part, ";"):
            parsed_adv = parse_advance(raw_adv)
            if parsed_adv is not None:
                advances.append(parsed_adv)

    # Handle compound '+' plays (e.g., K+SB2, K23+SB2, K+WP, K+PB, K+CS2(26), W+SB2, IW+WP, K+E2, K+PO1(23))
    primary_event = basic_clean
    secondary_events: list[str] = []
    compound_match = re.match(r"^(K[1-9]*|IW|I|W)\+(.+)$", basic_clean, flags=re.IGNORECASE)
    if compound_match:
        primary_event = compound_match.group(1).upper()
        rest = compound_match.group(2)
        secondary_events = [seg.strip() for seg in _split_outside_parens(rest, ";") if seg.strip()]
    elif ";" in basic_clean:
        # Multi-baserunning event like SB2;SB3 or SB3;CS2(26)
        parts = [seg.strip() for seg in _split_outside_parens(basic_clean, ";") if seg.strip()]
        if parts:
            primary_event = parts[0]
            secondary_events = parts[1:]

    upper_primary = primary_event.upper()
    is_pa = not _is_non_pa_primary(upper_primary)

    fielding_sequence: list[int] = []
    outs_in_basic: list[int] = []
    error_fielders: list[int] = []
    primary_fielder: int | None = None

    # Extract fielding / error info depending on primary event type
    if upper_primary and upper_primary[0].isdigit():
        fielding_sequence, outs_in_basic, error_fielders = _parse_fielding_play(upper_primary)
        if fielding_sequence:
            primary_fielder = fielding_sequence[0]
    elif upper_primary.startswith("FLE"):
        f_list, e_list = _parse_fielding_token("E" + upper_primary[3:])
        fielding_sequence.extend(f_list)
        error_fielders.extend(e_list)
        if f_list:
            primary_fielder = f_list[0]
    elif upper_primary.startswith("E") and len(upper_primary) >= 2 and upper_primary[1].isdigit():
        f_list, e_list = _parse_fielding_token(upper_primary)
        fielding_sequence.extend(f_list)
        error_fielders.extend(e_list)
        if f_list:
            primary_fielder = f_list[0]
    elif upper_primary.startswith("FC"):
        f_list, e_list = _parse_fielding_token(upper_primary[2:])
        fielding_sequence.extend(f_list)
        error_fielders.extend(e_list)
        if f_list:
            primary_fielder = f_list[0]
    elif upper_primary == "C":
        # Catcher/fielder interference: error is usually in modifier like C/E2, C/E1, C/E3
        for mod in modifiers:
            if mod.startswith("E") and len(mod) >= 2 and mod[1].isdigit():
                pos = int(mod[1])
                if 1 <= pos <= 9:
                    error_fielders.append(pos)
                    fielding_sequence.append(pos)
                    primary_fielder = pos
    elif upper_primary.startswith(("DGR", "HR", "S", "D", "T", "H")):
        # Hits: S8, D78, T9, HR, HR7, H8 (inside-the-park HR), DGR, HP (not a hit!)
        if upper_primary != "HP":
            prefix_len = 3 if upper_primary.startswith("DGR") else (2 if upper_primary.startswith("HR") else 1)
            suffix = upper_primary[prefix_len:]
            digits = [int(c) for c in suffix if c.isdigit() and 1 <= int(c) <= 9]
            if digits:
                fielding_sequence.extend(digits)
                primary_fielder = digits[0]
    elif re.match(r"^K[1-9]+$", upper_primary):
        # Dropped third strike thrown out at 1B, e.g., K23, K13, K2
        f_list, e_list = _parse_fielding_token(upper_primary[1:])
        fielding_sequence.extend(f_list)
        error_fielders.extend(e_list)
        if f_list:
            primary_fielder = f_list[0]
    elif upper_primary.startswith(("CS", "PO", "POCS")):
        # E.g. CS2(26), CS2(2E4), PO1(13), POCS2(136)
        for grp in _extract_paren_groups(upper_primary):
            f_list, e_list = _parse_fielding_token(grp)
            fielding_sequence.extend(f_list)
            error_fielders.extend(e_list)
        if fielding_sequence:
            primary_fielder = fielding_sequence[0]

    # Secondary events may also contain errors (e.g., K+E2, K+CS2(2E4), K+PO1(E3))
    for sec in secondary_events:
        sec_upper = sec.upper()
        if sec_upper.startswith("E") and len(sec_upper) >= 2 and sec_upper[1].isdigit():
            _, e_list = _parse_fielding_token(sec_upper)
            error_fielders.extend(e_list)
        elif sec_upper.startswith(("CS", "PO", "POCS")):
            for grp in _extract_paren_groups(sec_upper):
                _, e_list = _parse_fielding_token(grp)
                error_fielders.extend(e_list)

    # Infer primary_fielder from hit_location if not already set (e.g. HR/78XD -> 7)
    if primary_fielder is None and hit_location:
        for ch in hit_location:
            if ch.isdigit() and 1 <= int(ch) <= 9:
                primary_fielder = int(ch)
                break

    return ParsedPlay(
        raw_play=raw,
        primary_event=primary_event,
        secondary_events=secondary_events,
        is_no_play=False,
        is_plate_appearance_event=is_pa,
        fielding_sequence=fielding_sequence,
        outs_in_basic_play=outs_in_basic,
        error_fielders=error_fielders,
        primary_fielder=primary_fielder,
        trajectory=trajectory,
        hit_location=hit_location,
        modifiers=modifiers,
        advances=advances,
        flags=flags,
    )
