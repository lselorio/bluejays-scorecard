"""Internal consistency checks and Retrosheet Game Log oracle cross-checker."""

from __future__ import annotations

from dataclasses import dataclass, field

from scorecard.models.scorecard import Scorecard, TeamScorecard
from scorecard.sources.retrosheet.gamelog import GameLogRecord, parse_gamelog_linescore


@dataclass(frozen=True)
class ValidationIssue:
    severity: str  # "error" | "warning"
    field: str
    message: str
    expected: object = None
    actual: object = None


@dataclass
class ValidationReport:
    game_id: str
    issues: list[ValidationIssue] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not any(i.severity == "error" for i in self.issues)


def _check_team_invariants(
    side_label: str,
    batting: TeamScorecard,
    pitching: TeamScorecard,
    linescore: list[int],
    issues: list[ValidationIssue],
) -> None:
    # 1. Line score runs == team totals.r == sum(batter.r) == sum(col.runs) == sum(opp_pitcher.r)
    line_r = sum(linescore)
    col_r = sum(c.runs for c in batting.inning_columns)
    bat_r = sum(b.r for b in batting.batters)
    pit_r = sum(p.r for p in pitching.pitchers)

    if not (line_r == batting.totals.r == col_r == bat_r):
        issues.append(
            ValidationIssue(
                severity="error",
                field=f"{side_label}.runs",
                message=f"Run mismatch: linescore={line_r}, totals={batting.totals.r}, cols={col_r}, batters={bat_r}",
                expected=line_r,
                actual=batting.totals.r,
            )
        )
    if pit_r != batting.totals.r:
        issues.append(
            ValidationIssue(
                severity="error",
                field=f"{side_label}.pitcher_runs",
                message=f"Opposing pitcher R ({pit_r}) != batting team R ({batting.totals.r})",
                expected=batting.totals.r,
                actual=pit_r,
            )
        )

    # 2. Hits, BB, IBB, SO, HR, HBP symmetry between batters and opposing pitchers
    checks = [
        ("hits", batting.totals.h, sum(p.h for p in pitching.pitchers), sum(c.hits for c in batting.inning_columns)),
        ("bb", batting.totals.bb, sum(p.bb for p in pitching.pitchers), sum(c.walks for c in batting.inning_columns)),
        ("so", batting.totals.so, sum(p.so for p in pitching.pitchers), sum(c.strikeouts for c in batting.inning_columns)),
    ]
    for stat_name, bat_val, pit_val, col_val in checks:
        if bat_val != pit_val or bat_val != col_val:
            issues.append(
                ValidationIssue(
                    severity="error",
                    field=f"{side_label}.{stat_name}",
                    message=f"{stat_name} mismatch: batters={bat_val}, opp_pitchers={pit_val}, cols={col_val}",
                    expected=bat_val,
                    actual=(pit_val, col_val),
                )
            )

    for stat_name, bat_val, pit_val in [
        ("ibb", batting.totals.ibb, sum(p.ibb for p in pitching.pitchers)),
        ("hr", batting.totals.hr, sum(p.hr for p in pitching.pitchers)),
        ("hbp", batting.totals.hbp, sum(p.hbp for p in pitching.pitchers)),
    ]:
        if bat_val != pit_val:
            issues.append(
                ValidationIssue(
                    severity="error",
                    field=f"{side_label}.{stat_name}",
                    message=f"{stat_name} mismatch: batters={bat_val}, opp_pitchers={pit_val}",
                    expected=bat_val,
                    actual=pit_val,
                )
            )

    # 3. Defensive errors in inning columns == opposing team total errors
    col_def_err = sum(c.defensive_errors for c in batting.inning_columns)
    if col_def_err != pitching.totals.errors:
        issues.append(
            ValidationIssue(
                severity="error",
                field=f"{side_label}.defensive_errors",
                message=f"Inning column defensive errors ({col_def_err}) != defending team errors ({pitching.totals.errors})",
                expected=pitching.totals.errors,
                actual=col_def_err,
            )
        )

    # 4. Unique (lineup_slot, column_index) cells
    seen_coords: set[tuple[int, int]] = set()
    for cell in batting.cells:
        coord = (cell.lineup_slot, cell.column_index)
        if coord in seen_coords:
            issues.append(
                ValidationIssue(
                    severity="error",
                    field=f"{side_label}.grid_collision",
                    message=f"Duplicate cell coordinate {coord} for cell {cell.cell_id}",
                )
            )
        seen_coords.add(coord)

        # 5. Runner fate conservation: every runner who reached base must score, be out, or be LOB
        if cell.reached_base:
            fates = sum(
                [
                    1 if cell.scored else 0,
                    1 if cell.batter_out_number is not None else 0,
                    1 if cell.left_on_base else 0,
                ]
            )
            if fates != 1:
                issues.append(
                    ValidationIssue(
                        severity="error",
                        field=f"{side_label}.runner_fate",
                        message=(
                            f"Cell {cell.cell_id} ({cell.primary_notation}) reached base with invalid fate count={fates} "
                            f"(scored={cell.scored}, out={cell.batter_out_number}, lob={cell.left_on_base})"
                        ),
                    )
                )


def validate_invariants(scorecard: Scorecard) -> ValidationReport:
    """Verify all internal baseball & scorecard invariants on a parsed Scorecard."""
    issues: list[ValidationIssue] = []
    _check_team_invariants(
        "away", scorecard.away, scorecard.home, scorecard.box_score.away_linescore, issues
    )
    _check_team_invariants(
        "home", scorecard.home, scorecard.away, scorecard.box_score.home_linescore, issues
    )
    return ValidationReport(game_id=scorecard.metadata.game_id, issues=issues)


def validate_against_gamelog(
    scorecard: Scorecard,
    gamelog: GameLogRecord,
) -> ValidationReport:
    """Cross-check a parsed Scorecard against Retrosheet's independent Game Log oracle."""
    report = validate_invariants(scorecard)
    issues = report.issues

    def cmp(field_name: str, expected: object, actual: object, severity: str = "error") -> None:
        if expected != actual:
            issues.append(
                ValidationIssue(
                    severity=severity,
                    field=field_name,
                    message=f"{field_name}: expected {expected} (gamelog), got {actual} (parsed)",
                    expected=expected,
                    actual=actual,
                )
            )

    away_t = scorecard.away.totals
    home_t = scorecard.home.totals

    # Scores & Line scores
    cmp("away.r", gamelog.away_score, away_t.r)
    cmp("home.r", gamelog.home_score, home_t.r)
    cmp("away.linescore", parse_gamelog_linescore(gamelog.away_linescore_raw), scorecard.box_score.away_linescore)
    cmp("home.linescore", parse_gamelog_linescore(gamelog.home_linescore_raw), scorecard.box_score.home_linescore)

    # Away batting stats
    cmp("away.ab", gamelog.away_ab, away_t.ab)
    cmp("away.h", gamelog.away_h, away_t.h)
    cmp("away.2b", gamelog.away_2b, away_t.doubles)
    cmp("away.3b", gamelog.away_3b, away_t.triples)
    cmp("away.hr", gamelog.away_hr, away_t.hr)
    cmp("away.rbi", gamelog.away_rbi, away_t.rbi)
    cmp("away.sh", gamelog.away_sh, away_t.sh)
    cmp("away.sf", gamelog.away_sf, away_t.sf)
    cmp("away.hbp", gamelog.away_hbp, away_t.hbp)
    cmp("away.bb", gamelog.away_bb, away_t.bb)
    cmp("away.ibb", gamelog.away_ibb, away_t.ibb)
    cmp("away.so", gamelog.away_so, away_t.so)
    cmp("away.sb", gamelog.away_sb, away_t.sb)
    cmp("away.cs", gamelog.away_cs, away_t.cs)
    cmp("away.gidp", gamelog.away_gidp, away_t.gidp)
    cmp("away.lob", gamelog.away_lob, away_t.lob)
    cmp("away.errors", gamelog.away_errors, away_t.errors)

    # Home batting stats
    cmp("home.ab", gamelog.home_ab, home_t.ab)
    cmp("home.h", gamelog.home_h, home_t.h)
    cmp("home.2b", gamelog.home_2b, home_t.doubles)
    cmp("home.3b", gamelog.home_3b, home_t.triples)
    cmp("home.hr", gamelog.home_hr, home_t.hr)
    cmp("home.rbi", gamelog.home_rbi, home_t.rbi)
    cmp("home.sh", gamelog.home_sh, home_t.sh)
    cmp("home.sf", gamelog.home_sf, home_t.sf)
    cmp("home.hbp", gamelog.home_hbp, home_t.hbp)
    cmp("home.bb", gamelog.home_bb, home_t.bb)
    cmp("home.ibb", gamelog.home_ibb, home_t.ibb)
    cmp("home.so", gamelog.home_so, home_t.so)
    cmp("home.sb", gamelog.home_sb, home_t.sb)
    cmp("home.cs", gamelog.home_cs, home_t.cs)
    cmp("home.gidp", gamelog.home_gidp, home_t.gidp)
    cmp("home.lob", gamelog.home_lob, home_t.lob)
    cmp("home.errors", gamelog.home_errors, home_t.errors)

    # Outs played (sum of both teams' pitchers' outs recorded)
    total_outs = sum(p.outs_recorded for p in scorecard.away.pitchers) + sum(
        p.outs_recorded for p in scorecard.home.pitchers
    )
    cmp("length_outs", gamelog.length_outs, total_outs)

    # Decisions (warnings if missing in event info)
    if gamelog.winning_pitcher_id:
        cmp("winning_pitcher", gamelog.winning_pitcher_id, scorecard.box_score.winning_pitcher_id, severity="warning")
    if gamelog.losing_pitcher_id:
        cmp("losing_pitcher", gamelog.losing_pitcher_id, scorecard.box_score.losing_pitcher_id, severity="warning")
    if gamelog.save_pitcher_id:
        cmp("save_pitcher", gamelog.save_pitcher_id, scorecard.box_score.save_pitcher_id, severity="warning")

    return report
