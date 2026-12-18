"""Stateful baseball game simulation engine for Retrosheet RawGames."""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field

from scorecard.models.enums import (
    AdvanceReason,
    HalfInningSide,
    Hand,
    OutcomeCategory,
    PitchResult,
    Position,
    SubKind,
    Trajectory,
)
from scorecard.models.events import ParsedPlay, PitchEvent, RunnerAdvance, SubstitutionEvent
from scorecard.models.game import GameMetadata, PlayerRef, TeamInfo, Umpires, VenueInfo, WeatherInfo
from scorecard.models.scorecard import (
    BasepathSegment,
    BatterLine,
    BoxScore,
    InningColumn,
    LineupAppearance,
    LineupSlotHistory,
    PitcherLine,
    PositionChange,
    Scorecard,
    ScorecardCell,
    TeamScorecard,
    TeamTotals,
)
from scorecard.sources.retrosheet.play_parser import (
    is_strikeout_looking,
    parse_pitches,
    parse_play,
    parse_retrosheet_count,
)
from scorecard.sources.retrosheet.raw_parser import (
    RawAdjRecord,
    RawCommentRecord,
    RawGame,
    RawPlayRecord,
    RawSubRecord,
)
from scorecard.sources.retrosheet.spray import build_batted_ball_info

_STRIKE_PITCH_RESULTS = {
    PitchResult.CALLED_STRIKE,
    PitchResult.SWINGING_STRIKE,
    PitchResult.FOUL,
    PitchResult.FOUL_BUNT,
    PitchResult.MISSED_BUNT,
    PitchResult.FOUL_TIP,
    PitchResult.FOUL_TIP_BUNT,
    PitchResult.IN_PLAY,
    PitchResult.PITCHOUT_SWING,
    PitchResult.PITCHOUT_FOUL,
    PitchResult.PITCHOUT_IN_PLAY,
    PitchResult.AUTOMATIC_STRIKE,
}


@dataclass
class ActiveRunner:
    player_id: str
    origin_cell_id: str
    responsible_pitcher_id: str | None
    is_automatic_runner: bool = False


@dataclass
class TeamGameState:
    team_side: int  # 0=away, 1=home
    team_info: TeamInfo
    # Active player_id in batting slot 0..9
    active_slot_player: dict[int, str] = field(default_factory=dict)
    # Active defensive position (1..10) -> player_id
    active_pos_player: dict[int, str] = field(default_factory=dict)
    # Active player_id -> slot (0..9)
    player_to_slot: dict[str, int] = field(default_factory=dict)
    # History per slot 0..9
    slot_histories: dict[int, list[LineupAppearance]] = field(default_factory=dict)
    # Batting stats keyed by player_id (ordered by appearance)
    batters: dict[str, BatterLine] = field(default_factory=dict)
    # Pitching stats keyed by player_id (ordered by appearance)
    pitchers: dict[str, PitcherLine] = field(default_factory=dict)
    current_pitcher_id: str | None = None
    # Scorecard grid state
    inning_columns: list[InningColumn] = field(default_factory=list)
    cells: list[ScorecardCell] = field(default_factory=list)
    cells_by_id: dict[str, ScorecardCell] = field(default_factory=dict)
    substitutions: list[SubstitutionEvent] = field(default_factory=list)
    # Per-inning run totals keyed by inning number (1-based)
    runs_by_inning: dict[int, int] = field(default_factory=dict)
    defensive_errors_committed: int = 0
    # Grid tracking for current half-inning
    current_col_index: int = 0
    used_slots_in_col: set[int] = field(default_factory=set)

    def ensure_batter(self, player_id: str, slot: int) -> BatterLine:
        if player_id not in self.batters:
            self.batters[player_id] = BatterLine(player_id=player_id, lineup_slot=slot)
        return self.batters[player_id]

    def ensure_pitcher(
        self,
        player_id: str,
        *,
        entered_inning: int,
        inherited_runners: int = 0,
    ) -> PitcherLine:
        if player_id not in self.pitchers:
            self.pitchers[player_id] = PitcherLine(
                player_id=player_id,
                appearance_order=len(self.pitchers) + 1,
                entered_inning=entered_inning,
                inherited_runners=inherited_runners,
            )
        return self.pitchers[player_id]


def _safe_position(pos_int: int) -> Position:
    try:
        return Position(pos_int)
    except ValueError:
        return Position.DH


def _split_name(raw_name: str) -> tuple[str, str]:
    cleaned = raw_name.strip().strip('"')
    if not cleaned:
        return "", ""
    parts = cleaned.split()
    if len(parts) == 1:
        return "", parts[0]
    return " ".join(parts[:-1]), parts[-1]


def _parse_date(info: dict[str, str], game_id: str) -> dt.date:
    raw = info.get("date", "").strip()
    if raw:
        for fmt in ("%Y/%m/%d", "%Y-%m-%d", "%Y%m%d"):
            try:
                return dt.datetime.strptime(raw, fmt).date()
            except ValueError:
                continue
    # Fallback to game_id like TOR199310230
    m = re.search(r"(\d{4})(\d{2})(\d{2})", game_id)
    if m:
        return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    return dt.date(1977, 1, 1)


def _opt_int(val: str | None) -> int | None:
    if not val:
        return None
    s = val.strip()
    if not s or s.lower() in {"unknown", "none", "??"}:
        return None
    try:
        n = int(s)
        return n if n >= 0 else None
    except ValueError:
        return None


def _opt_str(val: str | None) -> str | None:
    if not val:
        return None
    s = val.strip()
    if not s or s.lower() in {"unknown", "none", "(none)"}:
        return None
    return s


def _format_fielders(fielders: list[int]) -> str:
    return "-".join(str(f) for f in fielders)


def _format_primary_notation(
    parsed: ParsedPlay,
    outcome: OutcomeCategory,
) -> str:
    """Format traditional baseball scorekeeper shorthand for a cell."""
    primary = parsed.primary_event.upper()
    mods = set(parsed.modifiers)

    if outcome == OutcomeCategory.SINGLE:
        return "1B"
    if outcome == OutcomeCategory.DOUBLE:
        return "2B"
    if outcome == OutcomeCategory.GROUND_RULE_DOUBLE:
        return "2B (GR)"
    if outcome == OutcomeCategory.TRIPLE:
        return "3B"
    if outcome == OutcomeCategory.HOME_RUN:
        return "HR"
    if outcome == OutcomeCategory.WALK:
        return "BB"
    if outcome == OutcomeCategory.INTENTIONAL_WALK:
        return "IBB"
    if outcome == OutcomeCategory.HIT_BY_PITCH:
        return "HBP"
    if outcome == OutcomeCategory.STRIKEOUT_LOOKING:
        base_k = "ꓘ"
    elif outcome in {OutcomeCategory.STRIKEOUT_SWINGING, OutcomeCategory.STRIKEOUT_UNKNOWN}:
        base_k = "K"
    else:
        base_k = ""

    if base_k:
        if len(primary) > 1 and primary[1:].isdigit():
            base_k = f"{base_k} {_format_fielders(parsed.fielding_sequence)}"
        if parsed.secondary_events:
            sec = parsed.secondary_events[0].upper()
            if sec.startswith(("WP", "PB", "E")):
                return f"{base_k}+{sec}"
        return base_k

    if outcome == OutcomeCategory.INTERFERENCE:
        if parsed.error_fielders:
            return f"CI (E{parsed.error_fielders[0]})"
        return "CI"

    if outcome == OutcomeCategory.REACHED_ON_ERROR:
        if parsed.error_fielders:
            return f"E{parsed.error_fielders[0]}"
        return "E"

    if outcome == OutcomeCategory.FIELDERS_CHOICE:
        if parsed.fielding_sequence:
            return f"FC {_format_fielders(parsed.fielding_sequence)}"
        return "FC"

    if outcome == OutcomeCategory.SAC_FLY:
        f_str = _format_fielders(parsed.fielding_sequence) or (str(parsed.primary_fielder) if parsed.primary_fielder else "")
        return f"SF{f_str}" if f_str else "SF"

    if outcome == OutcomeCategory.SAC_BUNT:
        f_str = _format_fielders(parsed.fielding_sequence)
        return f"SH {f_str}" if f_str else "SH"

    # Outs in play
    f_seq = parsed.fielding_sequence
    f_str = _format_fielders(f_seq)
    if len(f_seq) == 1:
        pos = f_seq[0]
        if parsed.trajectory == Trajectory.LINE_DRIVE:
            base_out = f"L{pos}"
        elif parsed.trajectory in {Trajectory.POP_UP, Trajectory.BUNT_POP} or "IF" in mods:
            base_out = f"P{pos}"
        elif parsed.trajectory == Trajectory.FLY_BALL or pos in {7, 8, 9}:
            base_out = f"F{pos}"
        else:
            base_out = f"{pos}U"
    elif f_str:
        base_out = f_str
    else:
        base_out = primary

    if "TP" in mods:
        return f"{base_out} TP"
    if any(m in mods for m in ("GDP", "LDP", "BGDP", "BPDP", "DP")):
        return f"{base_out} DP"
    return base_out


def _parse_baserunning_event_code(code: str) -> tuple[str, int | None, list[int], list[int]]:
    """Parse a single baserunning event like 'SB2', 'CS2(26)', 'CS2(2E4)', 'PO1(13)', 'POCS2(136)', 'WP', 'PB', 'BK'."""
    upper = code.strip().upper()
    fielders: list[int] = []
    errors: list[int] = []

    paren_start = upper.find("(")
    head = upper[:paren_start] if paren_start != -1 else upper
    if paren_start != -1:
        paren_end = upper.rfind(")")
        inner = upper[paren_start + 1 : paren_end] if paren_end != -1 else upper[paren_start + 1 :]
        # Extract digits and E#
        seg = inner.split("/", 1)[0]
        i = 0
        while i < len(seg):
            if seg[i] == "E" and i + 1 < len(seg) and seg[i + 1].isdigit():
                pos = int(seg[i + 1])
                if 1 <= pos <= 9:
                    errors.append(pos)
                    fielders.append(pos)
                i += 2
            elif seg[i].isdigit():
                pos = int(seg[i])
                if 1 <= pos <= 9:
                    fielders.append(pos)
                i += 1
            else:
                i += 1

    base_map = {"1": 1, "2": 2, "3": 3, "H": 4}
    for prefix in ("POCS", "SB", "CS", "PO"):
        if head.startswith(prefix):
            rem = head[len(prefix) :]
            target = base_map.get(rem[:1]) if rem else None
            return prefix, target, fielders, errors

    return head, None, fielders, errors


class RetrosheetSimulator:
    """Replays a Retrosheet RawGame into a complete canonical Scorecard."""

    def __init__(
        self,
        raw_game: RawGame,
        *,
        rosters: dict[str, PlayerRef] | None = None,
        teams: dict[str, TeamInfo] | None = None,
        parks: dict[str, VenueInfo] | None = None,
        uniform_numbers: dict[tuple[str, str], str] | None = None,
        uniform_fallback: dict[str, str] | None = None,
    ) -> None:
        self.raw_game = raw_game
        self.rosters = rosters or {}
        self.teams_catalog = teams or {}
        self.parks_catalog = parks or {}
        self.uniform_numbers = uniform_numbers or {}
        self.uniform_fallback = uniform_fallback or {}

        self.players: dict[str, PlayerRef] = {}
        self.warnings: list[str] = []

        info = raw_game.info
        away_id = info.get("visteam", "VIS").upper()
        home_id = info.get("hometeam", "HOM").upper()

        away_info = self.teams_catalog.get(away_id, TeamInfo(team_id=away_id))
        home_info = self.teams_catalog.get(home_id, TeamInfo(team_id=home_id))

        self.team_states: tuple[TeamGameState, TeamGameState] = (
            TeamGameState(team_side=0, team_info=away_info),
            TeamGameState(team_side=1, team_info=home_info),
        )

        # Active half-inning tracking
        self.current_inning: int = 0
        self.current_side: int | None = None  # 0=top (away bats), 1=bottom (home bats)
        self.outs: int = 0
        self.bases: dict[int, ActiveRunner] = {}
        self.event_seq: int = 0

        # Pending state markers
        self.pending_radj: list[tuple[str, int]] = []
        self.pending_badj: dict[str, Hand] = {}
        self.pending_padj: dict[str, Hand] = {}
        self.pending_comments: list[str] = []
        self.pending_pitching_change: dict[int, str | None] = {0: None, 1: None}  # keyed by BATTING side
        self.last_pa_cell_by_side: dict[int, ScorecardCell | None] = {0: None, 1: None}
        self.pending_ph_slots: dict[int, set[int]] = {0: set(), 1: set()}
        self.pending_pa_raw_plays: list[str] = []
        self.last_cell_in_half: ScorecardCell | None = None

    def _lookup_uniform(self, player_id: str, team_side: int | None) -> str | None:
        if team_side is not None:
            tid = self.team_states[team_side].team_info.team_id.upper()
            num = self.uniform_numbers.get((tid, player_id))
            if num:
                return num
        return self.uniform_fallback.get(player_id)

    def _register_player(
        self,
        player_id: str,
        fallback_name: str = "",
        *,
        team_side: int | None = None,
    ) -> PlayerRef:
        if player_id in self.players:
            existing = self.players[player_id]
            if existing.uniform_number is None:
                num = self._lookup_uniform(player_id, team_side)
                if num:
                    existing.uniform_number = num
            return existing
        if player_id in self.rosters:
            ref = self.rosters[player_id].model_copy()
        else:
            first, last = _split_name(fallback_name)
            ref = PlayerRef(player_id=player_id, first_name=first, last_name=last)
        if ref.uniform_number is None:
            ref.uniform_number = self._lookup_uniform(player_id, team_side)
        self.players[player_id] = ref
        return ref

    def _init_starters(self) -> None:
        for st in self.raw_game.starters:
            self._register_player(st.player_id, st.name, team_side=st.team_side)
            ts = self.team_states[st.team_side]
            pos = _safe_position(st.position)
            ts.active_slot_player[st.slot] = st.player_id
            ts.player_to_slot[st.player_id] = st.slot
            if 1 <= st.position <= 10:
                ts.active_pos_player[st.position] = st.player_id

            app = LineupAppearance(
                player_id=st.player_id,
                lineup_slot=st.slot,
                initial_position=pos,
                positions=[PositionChange(position=pos, inning=1, event_seq=0)],
                entered_inning=1,
                entered_event_seq=0,
                entry_kind=SubKind.STARTER,
            )
            ts.slot_histories.setdefault(st.slot, []).append(app)

            if 1 <= st.slot <= 9:
                ts.ensure_batter(st.player_id, st.slot)
            if st.position == 1:
                ts.current_pitcher_id = st.player_id
                ts.ensure_pitcher(st.player_id, entered_inning=1, inherited_runners=0)

    def _finalize_half_inning(self) -> None:
        if self.current_side is None:
            return
        bat_ts = self.team_states[self.current_side]
        lob_count = len(self.bases)
        if lob_count > 0:
            for base_num, runner in self.bases.items():
                origin = bat_ts.cells_by_id.get(runner.origin_cell_id)
                if origin is not None:
                    origin.left_on_base = True
                    origin.stranded_base = base_num
            if bat_ts.inning_columns:
                bat_ts.inning_columns[-1].lob += lob_count

        if self.last_cell_in_half is not None:
            self.last_cell_in_half.is_inning_ending_cell = True

        self.outs = 0
        self.bases.clear()
        self.pending_pa_raw_plays.clear()
        self.last_cell_in_half = None

    def _start_half_inning(self, inning: int, side: int) -> None:
        if self.current_side is not None:
            self._finalize_half_inning()

        self.current_inning = inning
        self.current_side = side
        self.outs = 0
        self.bases.clear()
        self.last_cell_in_half = None

        bat_ts = self.team_states[side]
        bat_ts.current_col_index += 1
        bat_ts.used_slots_in_col = set()
        bat_ts.inning_columns.append(
            InningColumn(
                column_index=bat_ts.current_col_index,
                inning=inning,
                is_continuation=False,
            )
        )
        bat_ts.runs_by_inning.setdefault(inning, 0)

        # Apply any queued automatic extra-inning runners (radj)
        if self.pending_radj:
            def_ts = self.team_states[1 - side]
            pitcher_id = def_ts.current_pitcher_id
            for runner_id, base_num in self.pending_radj:
                self._place_automatic_runner(bat_ts, runner_id, base_num, pitcher_id)
            self.pending_radj.clear()

    def _place_automatic_runner(
        self,
        bat_ts: TeamGameState,
        runner_id: str,
        base_num: int,
        pitcher_id: str | None,
    ) -> None:
        self._register_player(runner_id)
        slot = bat_ts.player_to_slot.get(runner_id, 9)
        if slot == 0:
            slot = 9
        col_idx = self._allocate_column_for_slot(bat_ts, slot)
        side_label = "away" if bat_ts.team_side == 0 else "home"
        cell_id = f"{side_label}-{self.current_inning}-col{col_idx}-slot{slot}-ar"
        seg = BasepathSegment(
            from_base=0,
            to_base=base_num,
            is_out=False,
            reason=AdvanceReason.AUTOMATIC_RUNNER,
            notation="AR",
            event_seq=self.event_seq,
            runner_player_id=runner_id,
        )
        cell = ScorecardCell(
            cell_id=cell_id,
            inning=self.current_inning,
            column_index=col_idx,
            lineup_slot=slot,
            batter_id=runner_id,
            pitcher_id=pitcher_id or "",
            event_seq_start=self.event_seq,
            event_seq_end=self.event_seq,
            outs_before=0,
            runners_before={},
            outcome_category=OutcomeCategory.AUTOMATIC_RUNNER,
            primary_notation="AR",
            raw_play_strings=[f"radj,{runner_id},{base_num}"],
            basepath=[seg],
            reached_base=True,
            is_automatic_runner=True,
        )
        bat_ts.cells.append(cell)
        bat_ts.cells_by_id[cell_id] = cell
        bat_ts.ensure_batter(runner_id, slot)
        self.bases[base_num] = ActiveRunner(
            player_id=runner_id,
            origin_cell_id=cell_id,
            responsible_pitcher_id=pitcher_id,
            is_automatic_runner=True,
        )

    def _allocate_column_for_slot(self, bat_ts: TeamGameState, slot: int) -> int:
        """Return current column index, opening a continuation column if the team batted around."""
        if slot in bat_ts.used_slots_in_col:
            bat_ts.current_col_index += 1
            bat_ts.used_slots_in_col = set()
            bat_ts.inning_columns.append(
                InningColumn(
                    column_index=bat_ts.current_col_index,
                    inning=self.current_inning,
                    is_continuation=True,
                )
            )
        bat_ts.used_slots_in_col.add(slot)
        return bat_ts.current_col_index

    def _handle_sub(self, sub: RawSubRecord) -> None:
        self.event_seq += 1
        self._register_player(sub.player_id, sub.name, team_side=sub.team_side)
        ts = self.team_states[sub.team_side]
        pos = _safe_position(sub.position)
        inning = max(1, self.current_inning)
        half = HalfInningSide.TOP if (self.current_side or 0) == 0 else HalfInningSide.BOTTOM

        old_player_in_slot = ts.active_slot_player.get(sub.slot)
        already_in_game = sub.player_id in ts.player_to_slot

        # Determine substitution kind
        if sub.position == 12:
            sub_kind = SubKind.PINCH_RUNNER
        elif sub.position == 11:
            sub_kind = SubKind.PINCH_HITTER
        elif sub.position == 1 and sub.player_id != ts.current_pitcher_id:
            sub_kind = SubKind.PITCHER
        elif already_in_game:
            sub_kind = SubKind.POSITION_SWITCH
        else:
            sub_kind = SubKind.DEFENSIVE_SUB

        # Update active slot & position maps
        ts.active_slot_player[sub.slot] = sub.player_id
        ts.player_to_slot[sub.player_id] = sub.slot
        if 1 <= sub.position <= 10:
            ts.active_pos_player[sub.position] = sub.player_id

        # Update lineup slot history
        slot_entries = ts.slot_histories.setdefault(sub.slot, [])
        if slot_entries and slot_entries[-1].player_id == sub.player_id:
            # Same player in same slot changing defensive position (e.g., PH -> LF)
            slot_entries[-1].positions.append(
                PositionChange(position=pos, inning=inning, event_seq=self.event_seq)
            )
        else:
            slot_entries.append(
                LineupAppearance(
                    player_id=sub.player_id,
                    lineup_slot=sub.slot,
                    initial_position=pos,
                    positions=[PositionChange(position=pos, inning=inning, event_seq=self.event_seq)],
                    entered_inning=inning,
                    entered_event_seq=self.event_seq,
                    entry_kind=sub_kind,
                )
            )

        if 1 <= sub.slot <= 9:
            ts.ensure_batter(sub.player_id, sub.slot)

        # Pinch hitter marker
        if sub_kind == SubKind.PINCH_HITTER:
            self.pending_ph_slots[sub.team_side].add(sub.slot)

        # Pinch runner: swap active runner on base while preserving origin_cell_id and responsible_pitcher_id
        if sub_kind == SubKind.PINCH_RUNNER and self.current_side == sub.team_side:
            for base_num, runner in self.bases.items():
                if runner.player_id == old_player_in_slot:
                    runner.player_id = sub.player_id
                    origin = ts.cells_by_id.get(runner.origin_cell_id)
                    if origin is not None:
                        origin.pinch_runner_id = sub.player_id
                        origin.pinch_runner_at_base = base_num
                    break

        # Pitching change
        if sub.position == 1 and sub.player_id != ts.current_pitcher_id:
            ts.current_pitcher_id = sub.player_id
            # Inherited runners only if this team is currently defending AND half-inning is active
            inherited = len(self.bases) if (self.current_side is not None and self.current_side != sub.team_side) else 0
            ts.ensure_pitcher(sub.player_id, entered_inning=inning, inherited_runners=inherited)
            # Mark pitching change before next PA AND after last batter faced by the outgoing pitcher
            opposing_batting_side = 1 - sub.team_side
            self.pending_pitching_change[opposing_batting_side] = sub.player_id
            prev_cell = self.last_pa_cell_by_side[opposing_batting_side]
            if prev_cell is not None:
                prev_cell.pitching_change_after = sub.player_id

        ts.substitutions.append(
            SubstitutionEvent(
                event_seq=self.event_seq,
                inning=inning,
                half=half,
                team_side=sub.team_side,
                player_id=sub.player_id,
                lineup_slot=sub.slot,
                position=pos,
                replaces_player_id=old_player_in_slot if old_player_in_slot != sub.player_id else None,
                sub_kind=sub_kind,
            )
        )

    def _handle_adj(self, adj: RawAdjRecord) -> None:
        if adj.kind == "badj":
            hand = Hand.LEFT if adj.field2.upper() == "L" else (Hand.RIGHT if adj.field2.upper() == "R" else Hand.UNKNOWN)
            self.pending_badj[adj.field1] = hand
        elif adj.kind == "padj":
            hand = Hand.LEFT if adj.field2.upper() == "L" else (Hand.RIGHT if adj.field2.upper() == "R" else Hand.UNKNOWN)
            self.pending_padj[adj.field1] = hand
        elif adj.kind == "radj":
            base_num = int(adj.field2) if adj.field2.isdigit() else 2
            # If we are at the start of an active half-inning with 0 outs and no cells yet, place immediately;
            # otherwise queue for the next half-inning start (Retrosheet places radj before the first play of the half-inning).
            if self.current_side is not None and self.outs == 0 and not self.bases:
                bat_ts = self.team_states[self.current_side]
                if not any(c.inning == self.current_inning for c in bat_ts.cells):
                    def_ts = self.team_states[1 - self.current_side]
                    self._place_automatic_runner(bat_ts, adj.field1, base_num, def_ts.current_pitcher_id)
                    return
            self.pending_radj.append((adj.field1, base_num))
        elif adj.kind == "presadj":
            base_num = int(adj.field2) if adj.field2.isdigit() else 0
            if base_num in self.bases:
                self.bases[base_num].responsible_pitcher_id = adj.field1
        elif adj.kind == "ladj":
            # Lineup batting-out-of-order adjustment; batters are always identified explicitly by batter_id in play lines
            self.warnings.append(f"Lineup adjustment recorded at line {adj.line_no}: team={adj.field1} slot={adj.field2}")

    def _credit_defensive_errors(
        self,
        def_ts: TeamGameState,
        bat_ts: TeamGameState,
        error_positions: list[int],
    ) -> None:
        for pos in error_positions:
            def_ts.defensive_errors_committed += 1
            if bat_ts.inning_columns:
                bat_ts.inning_columns[-1].defensive_errors += 1
            fielder_id = def_ts.active_pos_player.get(pos)
            if fielder_id and fielder_id in def_ts.batters:
                def_ts.batters[fielder_id].errors += 1

    def _record_run_scored(
        self,
        bat_ts: TeamGameState,
        def_ts: TeamGameState,
        runner: ActiveRunner,
        *,
        is_unearned: bool,
    ) -> None:
        bat_ts.runs_by_inning[self.current_inning] = bat_ts.runs_by_inning.get(self.current_inning, 0) + 1
        if bat_ts.inning_columns:
            bat_ts.inning_columns[-1].runs += 1

        # Credit run to the runner (pinch runner if pinch-run for!)
        runner_slot = bat_ts.player_to_slot.get(runner.player_id, 1)
        bat_ts.ensure_batter(runner.player_id, runner_slot).r += 1

        # Charge run to responsible pitcher (if not automatic runner; Wait: in MLB, automatic runners still don't count as ER,
        # and in Retrosheet Game Logs / box scores they are charged as unearned R to the pitcher who started the inning or 0?
        # Retrosheet `data,er` excludes them from ER, while team R includes them.)
        resp_pid = runner.responsible_pitcher_id or def_ts.current_pitcher_id
        if resp_pid and resp_pid in def_ts.pitchers:
            def_ts.pitchers[resp_pid].r += 1
            if resp_pid != def_ts.current_pitcher_id and def_ts.current_pitcher_id in def_ts.pitchers:
                def_ts.pitchers[def_ts.current_pitcher_id].inherited_runners_scored += 1

        origin = bat_ts.cells_by_id.get(runner.origin_cell_id)
        if origin is not None:
            origin.scored = True
            if is_unearned or runner.is_automatic_runner:
                origin.is_unearned_run = True

    def _resolve_batter_slot(self, bat_ts: TeamGameState, batter_id: str) -> int:
        slot = bat_ts.player_to_slot.get(batter_id)
        if slot is not None and 1 <= slot <= 9:
            return slot
        # Fallback if batter wasn't registered via start/sub
        for s in range(1, 10):
            if bat_ts.active_slot_player.get(s) == batter_id:
                return s
        return 1

    def _resolve_hand(self, player_id: str, *, is_batter: bool, opp_hand: Hand) -> Hand:
        if is_batter and player_id in self.pending_badj:
            return self.pending_badj.pop(player_id)
        if not is_batter and player_id in self.pending_padj:
            return self.pending_padj.pop(player_id)
        ref = self.players.get(player_id)
        if ref is None:
            return Hand.UNKNOWN
        if not is_batter:
            return ref.throws
        if ref.bats == Hand.SWITCH:
            if opp_hand == Hand.LEFT:
                return Hand.RIGHT
            if opp_hand == Hand.RIGHT:
                return Hand.LEFT
            return Hand.SWITCH
        return ref.bats

    def _process_non_pa_play(
        self,
        raw_play: RawPlayRecord,
        parsed: ParsedPlay,
        bat_ts: TeamGameState,
        def_ts: TeamGameState,
        batter_slot: int,
    ) -> None:
        """Process mid-PA baserunning/battery events (SB, CS, WP, PB, BK, PO, POCS, DI, OA, FLE)."""
        self.pending_pa_raw_plays.append(raw_play.play_string)
        pitcher_line = def_ts.pitchers.get(def_ts.current_pitcher_id or "")

        all_codes = [parsed.primary_event, *parsed.secondary_events]
        pre_bases = dict(self.bases)
        adv_by_from: dict[int, RunnerAdvance] = {a.from_base: a for a in parsed.advances}
        moved_from: set[int] = set()
        new_bases: dict[int, ActiveRunner] = {}
        outs_added = 0
        play_errors: list[int] = []

        # Track per-runner reason overrides from event codes (SB, CS, PO, POCS, WP, PB, BK, DI, OA)
        reason_by_from: dict[int, tuple[AdvanceReason, str]] = {}

        for code in all_codes:
            kind, target_base, fielders, errs = _parse_baserunning_event_code(code)
            play_errors.extend(errs)

            if kind == "FLE":
                play_errors.extend(parsed.error_fielders)
                continue
            if kind == "WP":
                if pitcher_line:
                    pitcher_line.wp += 1
            elif kind == "BK":
                if pitcher_line:
                    pitcher_line.bk += 1
            elif kind == "SB" and target_base is not None:
                from_b = target_base - 1
                if from_b in pre_bases:
                    runner = pre_bases[from_b]
                    r_slot = bat_ts.player_to_slot.get(runner.player_id, 1)
                    bat_ts.ensure_batter(runner.player_id, r_slot).sb += 1
                    reason_by_from[from_b] = (AdvanceReason.STOLEN_BASE, "SB")
                    if from_b not in adv_by_from:
                        adv_by_from[from_b] = RunnerAdvance(
                            from_base=from_b,
                            to_base=target_base,
                            is_out=False,
                            raw=code,
                        )
            elif kind in {"CS", "POCS"} and target_base is not None:
                from_b = target_base - 1
                if from_b in pre_bases:
                    runner = pre_bases[from_b]
                    has_err = bool(errs)
                    # MLB Rule 9.07(h): CS is credited even if runner reaches safely due to an error
                    r_slot = bat_ts.player_to_slot.get(runner.player_id, 1)
                    bat_ts.ensure_batter(runner.player_id, r_slot).cs += 1
                    f_str = _format_fielders(fielders)
                    if has_err:
                        note = f"CS E{errs[0]}"
                        reason_by_from[from_b] = (AdvanceReason.ERROR, note)
                    else:
                        note = f"CS {f_str}".strip() if kind == "CS" else f"POCS {f_str}".strip()
                        reason_by_from[from_b] = (AdvanceReason.CAUGHT_STEALING, note)
                    if from_b not in adv_by_from:
                        adv_by_from[from_b] = RunnerAdvance(
                            from_base=from_b,
                            to_base=target_base,
                            is_out=not has_err,
                            fielders=fielders,
                            raw=code,
                        )
            elif kind == "PO" and target_base is not None:
                from_b = target_base
                if from_b in pre_bases:
                    has_err = bool(errs)
                    f_str = _format_fielders(fielders)
                    if has_err:
                        reason_by_from[from_b] = (AdvanceReason.ERROR, f"PO E{errs[0]}")
                    else:
                        reason_by_from[from_b] = (AdvanceReason.PICKOFF, f"PO {f_str}".strip())
                    if from_b not in adv_by_from and not has_err:
                        adv_by_from[from_b] = RunnerAdvance(
                            from_base=from_b,
                            to_base=from_b,
                            is_out=True,
                            fielders=fielders,
                            raw=code,
                        )

        # Default reason for advances not tagged above
        primary_upper = parsed.primary_event.upper()
        default_reason = AdvanceReason.OTHER_ADVANCE
        default_note = primary_upper
        if primary_upper.startswith("WP"):
            default_reason, default_note = AdvanceReason.WILD_PITCH, "WP"
        elif primary_upper.startswith("PB"):
            default_reason, default_note = AdvanceReason.PASSED_BALL, "PB"
        elif primary_upper.startswith("BK"):
            default_reason, default_note = AdvanceReason.BALK, "BK"
        elif primary_upper.startswith("DI"):
            default_reason, default_note = AdvanceReason.DEFENSIVE_INDIFFERENCE, "DI"
        elif primary_upper.startswith("OA"):
            default_reason, default_note = AdvanceReason.OTHER_ADVANCE, "OA"
        elif primary_upper.startswith("SB"):
            default_reason, default_note = AdvanceReason.STOLEN_BASE, "SB"
        elif primary_upper.startswith(("CS", "POCS")):
            default_reason, default_note = AdvanceReason.CAUGHT_STEALING, "CS"
        elif primary_upper.startswith("PO"):
            default_reason, default_note = AdvanceReason.PICKOFF, "PO"

        # Process advances in descending base order (3 -> 2 -> 1)
        for from_b in (3, 2, 1):
            if from_b not in pre_bases:
                continue
            runner = pre_bases[from_b]
            adv = adv_by_from.get(from_b)
            if adv is None:
                # Runner stayed put
                new_bases[from_b] = runner
                continue

            moved_from.add(from_b)
            play_errors.extend(adv.error_fielders)
            reason, note = reason_by_from.get(from_b, (default_reason, default_note))
            if adv.error_fielders and not adv.is_out and reason != AdvanceReason.STOLEN_BASE:
                note = f"{note}/E{adv.error_fielders[0]}" if note else f"E{adv.error_fielders[0]}"

            out_num: int | None = None
            if adv.is_out:
                self.outs += 1
                outs_added += 1
                out_num = self.outs
                origin = bat_ts.cells_by_id.get(runner.origin_cell_id)
                if origin is not None:
                    origin.batter_out_number = out_num
                if adv.fielders and not note.endswith(_format_fielders(adv.fielders)):
                    note = f"{note} {_format_fielders(adv.fielders)}".strip()
            else:
                if adv.to_base == 4:
                    self._record_run_scored(
                        bat_ts,
                        def_ts,
                        runner,
                        is_unearned=adv.is_unearned or adv.is_team_unearned or runner.is_automatic_runner,
                    )
                elif 1 <= adv.to_base <= 3:
                    new_bases[adv.to_base] = runner

            seg = BasepathSegment(
                from_base=from_b,
                to_base=adv.to_base,
                is_out=adv.is_out,
                out_number=out_num,
                reason=reason,
                notation=note,
                event_seq=self.event_seq,
                caused_by_batter_slot=batter_slot,
                caused_by_player_id=raw_play.batter_id,
                runner_player_id=runner.player_id,
                scored=(not adv.is_out and adv.to_base == 4),
                is_unearned=adv.is_unearned or runner.is_automatic_runner,
                is_team_unearned=adv.is_team_unearned,
                error_fielders=list(adv.error_fielders),
            )
            origin = bat_ts.cells_by_id.get(runner.origin_cell_id)
            if origin is not None:
                origin.basepath.append(seg)

        self.bases = new_bases
        if pitcher_line and outs_added > 0:
            pitcher_line.outs_recorded += outs_added

        # Deduplicate FLE errors already added via parsed.error_fielders
        if primary_upper.startswith("FLE"):
            play_errors = list(parsed.error_fielders)
        self._credit_defensive_errors(def_ts, bat_ts, play_errors)

    def _classify_pa_outcome(
        self,
        parsed: ParsedPlay,
        pitches: list[PitchEvent],
    ) -> OutcomeCategory:
        p = parsed.primary_event.upper()
        mods = set(parsed.modifiers)

        if p.startswith("DGR"):
            return OutcomeCategory.GROUND_RULE_DOUBLE
        if p.startswith("HR") or (p.startswith("H") and p != "HP"):
            return OutcomeCategory.HOME_RUN
        if p.startswith("S"):
            return OutcomeCategory.SINGLE
        if p.startswith("D"):
            return OutcomeCategory.DOUBLE
        if p.startswith("T"):
            return OutcomeCategory.TRIPLE
        if p in {"I", "IW"}:
            return OutcomeCategory.INTENTIONAL_WALK
        if p == "W":
            return OutcomeCategory.WALK
        if p == "HP":
            return OutcomeCategory.HIT_BY_PITCH
        if p == "C":
            return OutcomeCategory.INTERFERENCE
        if p == "K" or (p.startswith("K") and p[1:].isdigit()):
            looking = is_strikeout_looking(pitches)
            if looking is True:
                return OutcomeCategory.STRIKEOUT_LOOKING
            if looking is False:
                return OutcomeCategory.STRIKEOUT_SWINGING
            return OutcomeCategory.STRIKEOUT_UNKNOWN
        if p.startswith("E"):
            if "SF" in mods:
                return OutcomeCategory.SAC_FLY
            if "SH" in mods:
                return OutcomeCategory.SAC_BUNT
            return OutcomeCategory.REACHED_ON_ERROR
        if p.startswith("FC"):
            if "SF" in mods:
                return OutcomeCategory.SAC_FLY
            if "SH" in mods:
                return OutcomeCategory.SAC_BUNT
            return OutcomeCategory.FIELDERS_CHOICE

        # Digit-initial fielding play
        if "SF" in mods:
            return OutcomeCategory.SAC_FLY
        if "SH" in mods:
            return OutcomeCategory.SAC_BUNT
        if parsed.error_fielders and 0 not in parsed.outs_in_basic_play:
            return OutcomeCategory.REACHED_ON_ERROR
        if parsed.outs_in_basic_play and 0 not in parsed.outs_in_basic_play:
            return OutcomeCategory.FIELDERS_CHOICE
        return OutcomeCategory.OUT_IN_PLAY

    def _process_pa_play(
        self,
        raw_play: RawPlayRecord,
        parsed: ParsedPlay,
        bat_ts: TeamGameState,
        def_ts: TeamGameState,
        batter_slot: int,
    ) -> None:
        """Process a plate-appearance-completing play and create its ScorecardCell."""
        batter_id = raw_play.batter_id
        self._register_player(batter_id, team_side=bat_ts.team_side)
        pitcher_id = def_ts.current_pitcher_id or ""
        if pitcher_id:
            self._register_player(pitcher_id, team_side=def_ts.team_side)

        pitching_hand = self._resolve_hand(pitcher_id, is_batter=False, opp_hand=Hand.UNKNOWN)
        batting_hand = self._resolve_hand(batter_id, is_batter=True, opp_hand=pitching_hand)

        pitches = parse_pitches(raw_play.pitches)
        final_balls, final_strikes = parse_retrosheet_count(raw_play.count)
        if final_balls is None and pitches:
            # Compute pre-terminal count capped to 3-2 for 3x2 box
            b_cnt = min(pitches[-1].balls_after, 3)
            s_cnt = min(pitches[-1].strikes_after, 2)
            final_balls, final_strikes = b_cnt, s_cnt

        # Count foul balls hit when already at 2 strikes
        two_strike_fouls = 0
        prev_strikes = 0
        for p_ev in pitches:
            if prev_strikes == 2 and p_ev.result in {PitchResult.FOUL, PitchResult.PITCHOUT_FOUL}:
                two_strike_fouls += 1
            prev_strikes = p_ev.strikes_after

        outcome = self._classify_pa_outcome(parsed, pitches)
        notation = _format_primary_notation(parsed, outcome)
        is_hr = outcome == OutcomeCategory.HOME_RUN
        batted_ball = build_batted_ball_info(parsed, is_home_run=is_hr)

        outs_before = self.outs
        runners_before = {b: r.player_id for b, r in self.bases.items()}
        col_idx = self._allocate_column_for_slot(bat_ts, batter_slot)
        side_label = "away" if bat_ts.team_side == 0 else "home"
        cell_id = f"{side_label}-{self.current_inning}-col{col_idx}-slot{batter_slot}"

        pitching_change_before = self.pending_pitching_change[bat_ts.team_side]
        self.pending_pitching_change[bat_ts.team_side] = None

        ph_entered = batter_slot in self.pending_ph_slots[bat_ts.team_side]
        self.pending_ph_slots[bat_ts.team_side].discard(batter_slot)

        raw_plays_for_cell = [*self.pending_pa_raw_plays, raw_play.play_string]
        self.pending_pa_raw_plays.clear()

        comments = list(self.pending_comments)
        self.pending_comments.clear()

        cell = ScorecardCell(
            cell_id=cell_id,
            inning=self.current_inning,
            column_index=col_idx,
            lineup_slot=batter_slot,
            batter_id=batter_id,
            pitcher_id=pitcher_id,
            batting_hand=batting_hand,
            pitching_hand=pitching_hand,
            event_seq_start=self.event_seq,
            event_seq_end=self.event_seq,
            outs_before=outs_before,
            runners_before=runners_before,
            pitches=pitches,
            final_balls=final_balls,
            final_strikes=final_strikes,
            two_strike_fouls=two_strike_fouls,
            outcome_category=outcome,
            primary_notation=notation,
            raw_play_strings=raw_plays_for_cell,
            batted_ball=batted_ball,
            fielders_involved=list(parsed.fielding_sequence),
            error_fielders=list(parsed.error_fielders),
            pitching_change_before=pitching_change_before,
            pinch_hitter_entered=ph_entered,
            comments=comments,
        )
        bat_ts.cells.append(cell)
        bat_ts.cells_by_id[cell_id] = cell
        self.last_cell_in_half = cell
        self.last_pa_cell_by_side[bat_ts.team_side] = cell

        # Update Batter & Pitcher PA/BF/pitch counts
        batter_line = bat_ts.ensure_batter(batter_id, batter_slot)
        pitcher_line = def_ts.pitchers.get(pitcher_id)
        batter_line.pa += 1
        if pitcher_line:
            pitcher_line.bf += 1
            for p_ev in pitches:
                if p_ev.result not in {PitchResult.NO_PITCH, PitchResult.UNKNOWN}:
                    pitcher_line.pitches += 1
                    if p_ev.result in _STRIKE_PITCH_RESULTS:
                        pitcher_line.strikes += 1

        mods = set(parsed.modifiers)
        is_sh = "SH" in mods
        is_sf = "SF" in mods
        is_hit = outcome in {
            OutcomeCategory.SINGLE,
            OutcomeCategory.DOUBLE,
            OutcomeCategory.GROUND_RULE_DOUBLE,
            OutcomeCategory.TRIPLE,
            OutcomeCategory.HOME_RUN,
        }
        is_walk = outcome in {OutcomeCategory.WALK, OutcomeCategory.INTENTIONAL_WALK}
        is_hbp = outcome == OutcomeCategory.HIT_BY_PITCH
        is_ci = outcome == OutcomeCategory.INTERFERENCE
        is_so = outcome in {
            OutcomeCategory.STRIKEOUT_SWINGING,
            OutcomeCategory.STRIKEOUT_LOOKING,
            OutcomeCategory.STRIKEOUT_UNKNOWN,
        }

        # Credit batting & pitching outcome counters
        if is_walk:
            batter_line.bb += 1
            if bat_ts.inning_columns:
                bat_ts.inning_columns[-1].walks += 1
            if pitcher_line:
                pitcher_line.bb += 1
            if outcome == OutcomeCategory.INTENTIONAL_WALK:
                batter_line.ibb += 1
                if bat_ts.inning_columns:
                    bat_ts.inning_columns[-1].intentional_walks += 1
                if pitcher_line:
                    pitcher_line.ibb += 1
        elif is_hbp:
            batter_line.hbp += 1
            if pitcher_line:
                pitcher_line.hbp += 1
        elif is_ci:
            pass  # Not an AB
        elif is_sh:
            batter_line.sh += 1
        elif is_sf:
            batter_line.sf += 1
        else:
            batter_line.ab += 1

        if is_hit:
            batter_line.h += 1
            if bat_ts.inning_columns:
                bat_ts.inning_columns[-1].hits += 1
            if pitcher_line:
                pitcher_line.h += 1
            if outcome in {OutcomeCategory.DOUBLE, OutcomeCategory.GROUND_RULE_DOUBLE}:
                batter_line.doubles += 1
            elif outcome == OutcomeCategory.TRIPLE:
                batter_line.triples += 1
            elif outcome == OutcomeCategory.HOME_RUN:
                batter_line.hr += 1
                if pitcher_line:
                    pitcher_line.hr += 1

        if is_so:
            batter_line.so += 1
            if bat_ts.inning_columns:
                bat_ts.inning_columns[-1].strikeouts += 1
            if pitcher_line:
                pitcher_line.so += 1

        if "GDP" in mods or "BGDP" in mods:
            batter_line.gidp += 1

        # Handle secondary compound events (e.g., K+SB2, K+CS2(26), K+WP, K+PB, W+SB2, W+WP, K+PO1(23))
        pre_bases = dict(self.bases)
        adv_by_from: dict[int, RunnerAdvance] = {a.from_base: a for a in parsed.advances}
        secondary_reason_by_from: dict[int, tuple[AdvanceReason, str]] = {}
        play_errors: list[int] = list(parsed.error_fielders)

        for sec_code in parsed.secondary_events:
            s_kind, s_target, s_fielders, s_errs = _parse_baserunning_event_code(sec_code)
            if s_kind == "WP" and pitcher_line:
                pitcher_line.wp += 1
            elif s_kind == "BK" and pitcher_line:
                pitcher_line.bk += 1
            elif s_kind == "SB" and s_target is not None:
                from_b = s_target - 1
                if from_b in pre_bases:
                    runner = pre_bases[from_b]
                    r_slot = bat_ts.player_to_slot.get(runner.player_id, 1)
                    bat_ts.ensure_batter(runner.player_id, r_slot).sb += 1
                    secondary_reason_by_from[from_b] = (AdvanceReason.STOLEN_BASE, "SB")
                    if from_b not in adv_by_from:
                        adv_by_from[from_b] = RunnerAdvance(
                            from_base=from_b, to_base=s_target, is_out=False, raw=sec_code
                        )
            elif s_kind in {"CS", "POCS"} and s_target is not None:
                from_b = s_target - 1
                if from_b in pre_bases:
                    runner = pre_bases[from_b]
                    has_err = bool(s_errs)
                    # MLB Rule 9.07(h): CS credited even if error allows runner to escape out
                    r_slot = bat_ts.player_to_slot.get(runner.player_id, 1)
                    bat_ts.ensure_batter(runner.player_id, r_slot).cs += 1
                    f_str = _format_fielders(s_fielders)
                    note = f"CS E{s_errs[0]}" if has_err else f"{s_kind} {f_str}".strip()
                    secondary_reason_by_from[from_b] = (
                        AdvanceReason.ERROR if has_err else AdvanceReason.CAUGHT_STEALING,
                        note,
                    )
                    if from_b not in adv_by_from:
                        adv_by_from[from_b] = RunnerAdvance(
                            from_base=from_b,
                            to_base=s_target,
                            is_out=not has_err,
                            fielders=s_fielders,
                            raw=sec_code,
                        )
            elif s_kind == "PO" and s_target is not None:
                from_b = s_target
                if from_b in pre_bases:
                    has_err = bool(s_errs)
                    f_str = _format_fielders(s_fielders)
                    note = f"PO E{s_errs[0]}" if has_err else f"PO {f_str}".strip()
                    secondary_reason_by_from[from_b] = (
                        AdvanceReason.ERROR if has_err else AdvanceReason.PICKOFF,
                        note,
                    )
                    if from_b not in adv_by_from and not has_err:
                        adv_by_from[from_b] = RunnerAdvance(
                            from_base=from_b,
                            to_base=from_b,
                            is_out=True,
                            fielders=s_fielders,
                            raw=sec_code,
                        )

        # Determine implicit batter destination (None means batter is out!)
        implicit_batter_dest: int | None
        if outcome == OutcomeCategory.SINGLE:
            implicit_batter_dest = 1
        elif outcome in {OutcomeCategory.DOUBLE, OutcomeCategory.GROUND_RULE_DOUBLE}:
            implicit_batter_dest = 2
        elif outcome == OutcomeCategory.TRIPLE:
            implicit_batter_dest = 3
        elif outcome == OutcomeCategory.HOME_RUN:
            implicit_batter_dest = 4
        elif is_walk or is_hbp or is_ci:
            implicit_batter_dest = 1
        elif is_so:
            implicit_batter_dest = None
        elif parsed.primary_event.upper().startswith(("E", "FC")):
            implicit_batter_dest = 1
        else:
            # Fielding play: batter out iff 0 is in outs_in_basic_play
            implicit_batter_dest = None if 0 in parsed.outs_in_basic_play else 1

        # Automatic forced-runner fallback on walk/HBP/CI if Retrosheet omitted explicit advance
        if (is_walk or is_hbp or is_ci) and 1 in pre_bases and 1 not in adv_by_from:
            adv_by_from[1] = RunnerAdvance(from_base=1, to_base=2, is_out=False)
            if 2 in pre_bases and 2 not in adv_by_from:
                adv_by_from[2] = RunnerAdvance(from_base=2, to_base=3, is_out=False)
                if 3 in pre_bases and 3 not in adv_by_from:
                    adv_by_from[3] = RunnerAdvance(from_base=3, to_base=4, is_out=False)

        # Determine chronological out ordering on this play before assigning out numbers:
        # 1. Outs in basic play follow Retrosheet's exact chronological order (e.g., 64(1)3 -> [1, 0],
        #    3(B)36(1) -> [0, 1], 7/L78S/DP.2X2(74) -> [0] first, then 2 from advances!).
        # 2. Strikeouts (e.g. K+CS2(26)/DP) record the batter's out before the baserunning out.
        batter_adv = adv_by_from.get(0)
        if batter_adv is not None:
            batter_is_out = batter_adv.is_out
            batter_dest: int | None = batter_adv.to_base
        else:
            batter_is_out = implicit_batter_dest is None
            batter_dest = implicit_batter_dest

        runner_outs_set: set[int] = set()
        for from_b in (3, 2, 1):
            if from_b not in pre_bases:
                continue
            adv = adv_by_from.get(from_b)
            is_basic_out = from_b in parsed.outs_in_basic_play
            r_out = is_basic_out or (adv is not None and adv.is_out)
            if adv is not None and not adv.is_out and adv.error_fielders and not is_basic_out:
                r_out = False
            if r_out:
                runner_outs_set.add(from_b)

        ordered_out_bases: list[int] = []
        for b_out in parsed.outs_in_basic_play:
            if b_out == 0 and batter_is_out and 0 not in ordered_out_bases:
                ordered_out_bases.append(0)
            elif b_out in runner_outs_set and b_out not in ordered_out_bases:
                ordered_out_bases.append(b_out)
        if is_so and batter_is_out and 0 not in ordered_out_bases:
            ordered_out_bases.append(0)
        for from_b in (3, 2, 1):
            if from_b in runner_outs_set and from_b not in ordered_out_bases:
                ordered_out_bases.append(from_b)
        if batter_is_out and 0 not in ordered_out_bases:
            ordered_out_bases.append(0)

        out_number_by_base: dict[int, int] = {}
        outs_on_this_play: list[int] = []
        for b_out in ordered_out_bases:
            self.outs += 1
            out_number_by_base[b_out] = self.outs
            outs_on_this_play.append(self.outs)

        # Resolve existing runners (3 -> 2 -> 1), tracking retired responsible pitchers for FC rule 9.16(g)
        new_bases: dict[int, ActiveRunner] = {}
        rbi_earned = 0
        retired_runner_resp_pitcher: str | None = None

        # Determine if this play allows RBI by default (Note: bases-loaded CI forces in an RBI unless NR)
        batter_reached_on_error = outcome == OutcomeCategory.REACHED_ON_ERROR or (
            parsed.primary_event.upper().startswith("E") and not is_sf and not is_sh
        )
        is_gidp_play = "GDP" in mods or "BGDP" in mods

        for from_b in (3, 2, 1):
            if from_b not in pre_bases:
                continue
            runner = pre_bases[from_b]
            adv = adv_by_from.get(from_b)
            is_basic_out = from_b in parsed.outs_in_basic_play

            if adv is None and not is_basic_out:
                new_bases[from_b] = runner
                continue

            if adv is not None:
                play_errors.extend(adv.error_fielders)

            runner_is_out = from_b in runner_outs_set
            to_base = adv.to_base if adv is not None else min(from_b + 1, 4)
            reason, note = secondary_reason_by_from.get(
                from_b,
                (AdvanceReason.BATTER_PLAY, f"{notation} (#{batter_slot})"),
            )

            out_num: int | None = None
            if runner_is_out:
                out_num = out_number_by_base[from_b]
                if retired_runner_resp_pitcher is None:
                    retired_runner_resp_pitcher = runner.responsible_pitcher_id
                origin = bat_ts.cells_by_id.get(runner.origin_cell_id)
                if origin is not None:
                    origin.batter_out_number = out_num
                if adv is not None and adv.fielders:
                    note = f"{_format_fielders(adv.fielders)}"
                elif is_basic_out and parsed.fielding_sequence:
                    note = f"{_format_fielders(parsed.fielding_sequence)}"
            else:
                if to_base == 4:
                    unearned = (
                        (adv.is_unearned if adv else False)
                        or (adv.is_team_unearned if adv else False)
                        or runner.is_automatic_runner
                    )
                    self._record_run_scored(bat_ts, def_ts, runner, is_unearned=unearned)
                    # Determine RBI for this runner (MLB Rule 9.04 + Retrosheet conventions)
                    error_allows_rbi = (
                        batter_reached_on_error
                        and outs_before < 2
                        and from_b == 3
                        and not (adv is not None and adv.error_fielders)
                    )
                    if adv is not None and adv.explicit_no_rbi:
                        pass
                    elif (adv is not None and adv.explicit_rbi) or (
                        not is_so
                        and not is_gidp_play
                        and (not batter_reached_on_error or error_allows_rbi)
                        and not (adv is not None and adv.error_fielders)
                        and from_b not in secondary_reason_by_from
                    ):
                        rbi_earned += 1
                elif 1 <= to_base <= 3:
                    new_bases[to_base] = runner

            seg = BasepathSegment(
                from_base=from_b,
                to_base=to_base,
                is_out=runner_is_out,
                out_number=out_num,
                reason=reason,
                notation=note,
                event_seq=self.event_seq,
                caused_by_batter_slot=batter_slot,
                caused_by_player_id=batter_id,
                runner_player_id=runner.player_id,
                scored=(not runner_is_out and to_base == 4),
                is_unearned=(adv.is_unearned if adv else False) or runner.is_automatic_runner,
                is_team_unearned=adv.is_team_unearned if adv else False,
                error_fielders=list(adv.error_fielders) if adv else [],
            )
            origin = bat_ts.cells_by_id.get(runner.origin_cell_id)
            if origin is not None:
                origin.basepath.append(seg)

        # Now resolve the BATTER (from_base = 0)
        if batter_adv is not None:
            play_errors.extend(batter_adv.error_fielders)

        # Responsible pitcher for batter (Rule 9.16(g): on FC retiring a runner from an earlier pitcher, inherit!)
        batter_resp_pitcher: str | None = pitcher_id or None
        if (
            outcome == OutcomeCategory.FIELDERS_CHOICE
            and retired_runner_resp_pitcher is not None
            and retired_runner_resp_pitcher != pitcher_id
        ):
            batter_resp_pitcher = retired_runner_resp_pitcher

        if batter_is_out:
            out_num = out_number_by_base[0]
            cell.batter_out_number = out_num

            # Special case: hit + thrown out stretching (e.g. S8.BX2(86), D8.BX3(865))
            if is_hit and implicit_batter_dest is not None and batter_adv is not None and batter_adv.to_base > implicit_batter_dest:
                cell.reached_base = True
                cell.basepath.append(
                    BasepathSegment(
                        from_base=0,
                        to_base=implicit_batter_dest,
                        is_out=False,
                        reason=AdvanceReason.BATTER_PLAY,
                        notation=notation,
                        event_seq=self.event_seq,
                        caused_by_batter_slot=batter_slot,
                        caused_by_player_id=batter_id,
                        runner_player_id=batter_id,
                    )
                )
                stretch_note = _format_fielders(batter_adv.fielders) or "OUT"
                cell.basepath.append(
                    BasepathSegment(
                        from_base=implicit_batter_dest,
                        to_base=batter_adv.to_base,
                        is_out=True,
                        out_number=out_num,
                        reason=AdvanceReason.BATTER_PLAY,
                        notation=stretch_note,
                        event_seq=self.event_seq,
                        caused_by_batter_slot=batter_slot,
                        caused_by_player_id=batter_id,
                        runner_player_id=batter_id,
                    )
                )
        else:
            assert batter_dest is not None
            cell.reached_base = True
            batter_runner = ActiveRunner(
                player_id=batter_id,
                origin_cell_id=cell_id,
                responsible_pitcher_id=batter_resp_pitcher,
            )

            # If hit + extra base on error/throw (e.g. S8.B-2(E8)), split into hit leg + extra-base leg!
            if is_hit and implicit_batter_dest is not None and batter_dest > implicit_batter_dest:
                cell.basepath.append(
                    BasepathSegment(
                        from_base=0,
                        to_base=implicit_batter_dest,
                        is_out=False,
                        reason=AdvanceReason.BATTER_PLAY,
                        notation=notation,
                        event_seq=self.event_seq,
                        caused_by_batter_slot=batter_slot,
                        caused_by_player_id=batter_id,
                        runner_player_id=batter_id,
                    )
                )
                extra_note = (
                    f"E{batter_adv.error_fielders[0]}"
                    if batter_adv and batter_adv.error_fielders
                    else "TH"
                )
                cell.basepath.append(
                    BasepathSegment(
                        from_base=implicit_batter_dest,
                        to_base=batter_dest,
                        is_out=False,
                        reason=AdvanceReason.ERROR if (batter_adv and batter_adv.error_fielders) else AdvanceReason.BATTER_PLAY,
                        notation=extra_note,
                        event_seq=self.event_seq,
                        caused_by_batter_slot=batter_slot,
                        caused_by_player_id=batter_id,
                        runner_player_id=batter_id,
                        scored=(batter_dest == 4),
                        is_unearned=batter_adv.is_unearned if batter_adv else False,
                        is_team_unearned=batter_adv.is_team_unearned if batter_adv else False,
                        error_fielders=list(batter_adv.error_fielders) if batter_adv else [],
                    )
                )
            else:
                cell.basepath.append(
                    BasepathSegment(
                        from_base=0,
                        to_base=batter_dest,
                        is_out=False,
                        reason=AdvanceReason.BATTER_PLAY,
                        notation=notation,
                        event_seq=self.event_seq,
                        caused_by_batter_slot=batter_slot,
                        caused_by_player_id=batter_id,
                        runner_player_id=batter_id,
                        scored=(batter_dest == 4),
                        is_unearned=batter_adv.is_unearned if batter_adv else False,
                        is_team_unearned=batter_adv.is_team_unearned if batter_adv else False,
                        error_fielders=list(batter_adv.error_fielders) if batter_adv else [],
                    )
                )

            if batter_dest == 4:
                unearned = (batter_adv.is_unearned if batter_adv else False) or (
                    batter_adv.is_team_unearned if batter_adv else False
                )
                self._record_run_scored(bat_ts, def_ts, batter_runner, is_unearned=unearned)
                if batter_adv is not None and batter_adv.explicit_no_rbi:
                    pass
                elif (batter_adv is not None and batter_adv.explicit_rbi) or is_hr:
                    rbi_earned += 1
            elif 1 <= batter_dest <= 3:
                # If batter occupies a base already held by an unmoved runner (e.g. Retrosheet omitted
                # '1-2' on an inning-ending play like 5(2)2(3)/GDP), force-push existing runners forward
                # so nobody is silently overwritten and LOB / runner fates stay exact.
                if batter_dest in new_bases:
                    for push_b in (2, 1):
                        if push_b >= batter_dest and push_b in new_bases and (push_b + 1) not in new_bases:
                            pushed = new_bases.pop(push_b)
                            new_bases[push_b + 1] = pushed
                            p_origin = bat_ts.cells_by_id.get(pushed.origin_cell_id)
                            if p_origin is not None:
                                p_origin.basepath.append(
                                    BasepathSegment(
                                        from_base=push_b,
                                        to_base=push_b + 1,
                                        is_out=False,
                                        reason=AdvanceReason.BATTER_PLAY,
                                        notation=f"{notation} (#{batter_slot})",
                                        event_seq=self.event_seq,
                                        caused_by_batter_slot=batter_slot,
                                        caused_by_player_id=batter_id,
                                        runner_player_id=pushed.player_id,
                                    )
                                )
                new_bases[batter_dest] = batter_runner

        self.bases = new_bases
        cell.outs_on_pa = outs_on_this_play
        cell.rbi = rbi_earned
        batter_line.rbi += rbi_earned

        if pitcher_line and outs_on_this_play:
            pitcher_line.outs_recorded += len(outs_on_this_play)

        self._credit_defensive_errors(def_ts, bat_ts, play_errors)

    def _build_metadata(self) -> GameMetadata:
        info = self.raw_game.info
        game_date = _parse_date(info, self.raw_game.game_id)
        dh_num = _opt_int(info.get("number")) or 0
        park_id = info.get("site", "").strip()
        venue = self.parks_catalog.get(park_id, VenueInfo(park_id=park_id))

        weather = WeatherInfo(
            temp_f=_opt_int(info.get("temp")),
            wind_direction=_opt_str(info.get("winddir")),
            wind_speed_mph=_opt_int(info.get("windspeed")),
            sky=_opt_str(info.get("sky")),
            field_condition=_opt_str(info.get("fieldcond")),
            precipitation=_opt_str(info.get("precip")),
        )
        umpires = Umpires(
            hp=_opt_str(info.get("umphome")),
            first=_opt_str(info.get("ump1b")),
            second=_opt_str(info.get("ump2b")),
            third=_opt_str(info.get("ump3b")),
            lf=_opt_str(info.get("umplf")),
            rf=_opt_str(info.get("umprf")),
        )
        used_dh_str = info.get("usedh", "").strip().lower()
        used_dh = used_dh_str in {"true", "1", "yes"}

        return GameMetadata(
            game_id=self.raw_game.game_id,
            source="retrosheet",
            season=game_date.year,
            date=game_date,
            doubleheader_number=dh_num,
            game_type=self.raw_game.game_type,
            away_team=self.team_states[0].team_info,
            home_team=self.team_states[1].team_info,
            venue=venue,
            start_time=_opt_str(info.get("starttime")),
            day_night=_opt_str(info.get("daynight")),
            duration_minutes=_opt_int(info.get("timeofgame")),
            attendance=_opt_int(info.get("attendance")),
            used_dh=used_dh,
            weather=weather,
            umpires=umpires,
            winning_pitcher_id=_opt_str(info.get("wp")),
            losing_pitcher_id=_opt_str(info.get("lp")),
            save_pitcher_id=_opt_str(info.get("save")),
            gwrbi_player_id=_opt_str(info.get("gwrbi")),
            raw_info=dict(info),
        )

    def _build_team_scorecard(
        self,
        ts: TeamGameState,
        metadata: GameMetadata,
    ) -> TeamScorecard:
        # Reconcile pitcher ER with Retrosheet's authoritative data,er records & decisions
        for pid, pline in ts.pitchers.items():
            if pid in self.raw_game.earned_runs:
                pline.er = self.raw_game.earned_runs[pid]
            if pid == metadata.winning_pitcher_id:
                pline.decision = "W"
            elif pid == metadata.losing_pitcher_id:
                pline.decision = "L"
            elif pid == metadata.save_pitcher_id:
                pline.decision = "S"

        lineup_slots = [
            LineupSlotHistory(slot=slot, entries=ts.slot_histories.get(slot, []))
            for slot in sorted(ts.slot_histories.keys())
        ]
        batters = list(ts.batters.values())
        pitchers = list(ts.pitchers.values())

        totals = TeamTotals(
            ab=sum(b.ab for b in batters),
            r=sum(b.r for b in batters),
            h=sum(b.h for b in batters),
            rbi=sum(b.rbi for b in batters),
            doubles=sum(b.doubles for b in batters),
            triples=sum(b.triples for b in batters),
            hr=sum(b.hr for b in batters),
            bb=sum(b.bb for b in batters),
            ibb=sum(b.ibb for b in batters),
            so=sum(b.so for b in batters),
            hbp=sum(b.hbp for b in batters),
            sh=sum(b.sh for b in batters),
            sf=sum(b.sf for b in batters),
            gidp=sum(b.gidp for b in batters),
            sb=sum(b.sb for b in batters),
            cs=sum(b.cs for b in batters),
            lob=sum(col.lob for col in ts.inning_columns),
            errors=ts.defensive_errors_committed,
            er_allowed=sum(p.er for p in pitchers),
        )

        return TeamScorecard(
            team=ts.team_info,
            lineup_slots=lineup_slots,
            inning_columns=ts.inning_columns,
            cells=ts.cells,
            batters=batters,
            pitchers=pitchers,
            substitutions=ts.substitutions,
            totals=totals,
        )

    def run(self) -> Scorecard:
        """Execute full game simulation and build canonical Scorecard."""
        self._init_starters()

        for ev in self.raw_game.events:
            if isinstance(ev, RawCommentRecord):
                self.pending_comments.append(ev.text)
            elif isinstance(ev, RawAdjRecord):
                self._handle_adj(ev)
            elif isinstance(ev, RawSubRecord):
                self._handle_sub(ev)
            elif isinstance(ev, RawPlayRecord):
                if ev.inning != self.current_inning or ev.team_side != self.current_side:
                    self._start_half_inning(ev.inning, ev.team_side)

                parsed = parse_play(ev.play_string)
                if parsed.is_no_play:
                    continue

                self.event_seq += 1
                bat_ts = self.team_states[ev.team_side]
                def_ts = self.team_states[1 - ev.team_side]
                batter_slot = self._resolve_batter_slot(bat_ts, ev.batter_id)

                if parsed.is_plate_appearance_event:
                    self._process_pa_play(ev, parsed, bat_ts, def_ts, batter_slot)
                else:
                    self._process_non_pa_play(ev, parsed, bat_ts, def_ts, batter_slot)

        # Finalize the last half-inning (LOB & inning-ending cell)
        self._finalize_half_inning()

        metadata = self._build_metadata()
        away_sc = self._build_team_scorecard(self.team_states[0], metadata)
        home_sc = self._build_team_scorecard(self.team_states[1], metadata)

        max_away_inn = max(self.team_states[0].runs_by_inning.keys(), default=0)
        max_home_inn = max(self.team_states[1].runs_by_inning.keys(), default=0)
        away_linescore = [self.team_states[0].runs_by_inning.get(i, 0) for i in range(1, max_away_inn + 1)]
        home_linescore = [self.team_states[1].runs_by_inning.get(i, 0) for i in range(1, max_home_inn + 1)]

        box_score = BoxScore(
            away_linescore=away_linescore,
            home_linescore=home_linescore,
            away_totals=away_sc.totals,
            home_totals=home_sc.totals,
            winning_pitcher_id=metadata.winning_pitcher_id,
            losing_pitcher_id=metadata.losing_pitcher_id,
            save_pitcher_id=metadata.save_pitcher_id,
        )

        return Scorecard(
            metadata=metadata,
            players=self.players,
            away=away_sc,
            home=home_sc,
            box_score=box_score,
            warnings=self.warnings,
        )
