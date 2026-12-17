"""Parametric SVG scorecard renderer matching scorecard2020_blue.pdf with classic pen-ink marks."""

from __future__ import annotations

import html
import math

from scorecard.models.enums import AdvanceReason, GameType, OutcomeCategory
from scorecard.models.scorecard import (
    BasepathSegment,
    LineupAppearance,
    Scorecard,
    ScorecardCell,
    TeamScorecard,
)

# Color palette matching scorecard2020_blue.pdf
BLUE_PRIMARY = "#0b5ea8"
BLUE_FILL_LIGHT = "#bddaf0"
BLUE_FILL_SUBTLE = "#e4f0fa"
BLUE_FIELD = "#9cc3e0"
INK_DARK = "#141d38"
INK_SPRAY = "#274173"

# Canvas dimensions (11 x 8.5 in landscape aspect ratio)
VIEW_W = 1100.0
VIEW_H = 850.0

# Outer box bounds
X0 = 22.0
Y0 = 20.0
X1 = 1078.0
Y1 = 830.0

# Horizontal bands
HEADER_H = 26.0
COLHDR_H = 18.0
GRID_Y = Y0 + HEADER_H + COLHDR_H  # 64.0
SLOT_H = 65.0
GRID_H = SLOT_H * 9  # 585.0 -> ends at 649.0
SUM_Y = GRID_Y + GRID_H  # 649.0
SUM_ROW_H = 22.0
SUM_H = SUM_ROW_H * 3  # 66.0 -> ends at 715.0
BOT_Y = SUM_Y + SUM_H  # 715.0
BOT_H = Y1 - BOT_Y  # 115.0

# Vertical column zones
NUM_W = 22.0
PLAYER_W = 128.0
POS_W = 28.0
LEFT_W = NUM_W + PLAYER_W + POS_W  # 178.0
INNINGS_X = X0 + LEFT_W  # 200.0
TOTALS_W = 88.0  # 4 x 22 (AB, R, H, RBI)
INNINGS_W = (X1 - TOTALS_W) - INNINGS_X  # 790.0
TOTALS_X = X1 - TOTALS_W  # 990.0
STAT_COL_W = TOTALS_W / 4.0  # 22.0

FONT_SANS = "DejaVu Sans, Liberation Sans, Helvetica, Arial, sans-serif"
FONT_INK = "DejaVu Sans, Liberation Sans, Helvetica, Arial, sans-serif"


def _esc(text: str) -> str:
    return html.escape(text, quote=True)


def _fmt_game_type(gt: GameType) -> str:
    return {
        GameType.REGULAR: "",
        GameType.WILDCARD: "WILD CARD",
        GameType.DIVISION_SERIES: "DIVISION SERIES",
        GameType.LCS: "LEAGUE CHAMPIONSHIP SERIES",
        GameType.WORLD_SERIES: "WORLD SERIES",
        GameType.ALL_STAR: "ALL-STAR GAME",
        GameType.UNKNOWN: "",
    }[gt]


def _truncate(text: str, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 1] + "…"


def _format_player_name(scorecard: Scorecard, player_id: str, max_chars: int = 19) -> str:
    ref = scorecard.players.get(player_id)
    if ref is None:
        return _truncate(player_id, max_chars)
    name = ref.display_name
    if len(name) > max_chars and ref.last_name:
        name = _truncate(ref.last_name, max_chars)
    return _truncate(name, max_chars)


def _format_positions(app: LineupAppearance) -> str:
    seen: list[str] = []
    for chg in app.positions:
        lbl = chg.position.short_label
        if not seen or seen[-1] != lbl:
            seen.append(lbl)
    return "/".join(seen[:2])


def _format_leg_label(seg: BasepathSegment) -> str:
    """Concise scorekeeping label for a subsequent basepath advance (1->2, 2->3, 3->H)."""
    if seg.reason == AdvanceReason.STOLEN_BASE:
        return "SB"
    if seg.reason == AdvanceReason.WILD_PITCH:
        return "WP"
    if seg.reason == AdvanceReason.PASSED_BALL:
        return "PB"
    if seg.reason == AdvanceReason.BALK:
        return "BK"
    if seg.reason == AdvanceReason.DEFENSIVE_INDIFFERENCE:
        return "DI"
    if seg.reason == AdvanceReason.ERROR and seg.error_fielders:
        return f"E{seg.error_fielders[0]}"
    if seg.reason == AdvanceReason.AUTOMATIC_RUNNER:
        return "AR"
    if seg.caused_by_batter_slot is not None:
        return f"#{seg.caused_by_batter_slot}"
    return _truncate(seg.notation, 6)


def _render_backwards_k(cx: float, cy: float, font_size: float, fill: str = INK_DARK) -> str:
    """Render a font-independent mirrored 'K' for strikeout looking."""
    return (
        f'<text x="0" y="0" transform="translate({cx:.2f},{cy:.2f}) scale(-1,1)" '
        f'text-anchor="middle" font-family="{FONT_INK}" font-size="{font_size:.1f}" '
        f'font-weight="700" fill="{fill}">K</text>'
    )


def _render_cell_template_def(tpl_id: str, clip_id: str, w: float, h: float) -> str:
    """Build one reusable <g> template in <defs> for the miniature field, 3x2 count box, and out circle."""
    hx = w * 0.5
    hy = h - 6.0
    d = min(14.5, w * 0.22, h * 0.225)
    r_of = min(w * 0.54, h * 0.72)
    r_inf = d * 2.18
    pts = [(hx, hy), (hx + d, hy - d), (hx, hy - 2 * d), (hx - d, hy - d)]

    foul_dx = r_of * math.sin(math.radians(45))
    foul_dy = r_of * math.cos(math.radians(45))
    lx, ly = hx - foul_dx, hy - foul_dy
    rx, ry = hx + foul_dx, hy - foul_dy
    inf_dx = r_inf * math.sin(math.radians(45))
    inf_dy = r_inf * math.cos(math.radians(45))

    box_s = min(6.8, w * 0.105)
    out_r = min(7.8, w * 0.12)
    ocx = w - out_r - 1.3
    ocy = out_r + 1.3

    parts: list[str] = [
        f'<clipPath id="{clip_id}"><rect x="0.5" y="0.5" width="{w - 1.0:.2f}" height="{h - 1.0:.2f}"/></clipPath>',
        f'<g id="{tpl_id}">',
        f'<g clip-path="url(#{clip_id})">',
        f'<path d="M {lx:.2f} {ly:.2f} L {hx:.2f} {hy:.2f} L {rx:.2f} {ry:.2f} '
        f'A {r_of:.2f} {r_of:.2f} 0 0 0 {lx:.2f} {ly:.2f}" '
        f'fill="none" stroke="{BLUE_FIELD}" stroke-width="0.75"/>',
        f'<path d="M {hx - inf_dx:.2f} {hy - inf_dy:.2f} '
        f'A {r_inf:.2f} {r_inf:.2f} 0 0 1 {hx + inf_dx:.2f} {hy - inf_dy:.2f}" '
        f'fill="none" stroke="{BLUE_FIELD}" stroke-width="0.65"/>',
        f'<polygon points="{pts[0][0]:.2f},{pts[0][1]:.2f} {pts[1][0]:.2f},{pts[1][1]:.2f} '
        f'{pts[2][0]:.2f},{pts[2][1]:.2f} {pts[3][0]:.2f},{pts[3][1]:.2f}" '
        f'fill="none" stroke="{BLUE_FIELD}" stroke-width="0.7"/>',
        f'<circle cx="{hx:.2f}" cy="{hy - d:.2f}" r="1.2" fill="none" stroke="{BLUE_FIELD}" stroke-width="0.6"/>',
    ]
    for bx, by in pts[1:]:
        parts.append(
            f'<rect x="{bx - 1.3:.2f}" y="{by - 1.3:.2f}" width="2.6" height="2.6" '
            f'transform="rotate(45 {bx:.2f} {by:.2f})" fill="#ffffff" stroke="{BLUE_FIELD}" stroke-width="0.55"/>'
        )
    parts.append("</g>")
    # 3x2 count grid (empty boxes)
    for col in range(3):
        parts.append(
            f'<rect x="{col * box_s:.2f}" y="0" width="{box_s:.2f}" height="{box_s:.2f}" '
            f'fill="#ffffff" stroke="{BLUE_PRIMARY}" stroke-width="0.75"/>'
        )
    for col in range(2):
        parts.append(
            f'<rect x="{col * box_s:.2f}" y="{box_s:.2f}" width="{box_s:.2f}" height="{box_s:.2f}" '
            f'fill="#ffffff" stroke="{BLUE_PRIMARY}" stroke-width="0.75"/>'
        )
    # Empty out circle
    parts.append(
        f'<circle cx="{ocx:.2f}" cy="{ocy:.2f}" r="{out_r:.2f}" '
        f'fill="#ffffff" stroke="{BLUE_PRIMARY}" stroke-width="0.75"/>'
    )
    # Cell border
    parts.append(
        f'<rect x="0" y="0" width="{w:.2f}" height="{h:.2f}" fill="none" stroke="{BLUE_PRIMARY}" stroke-width="0.9"/>'
    )
    parts.append("</g>")
    return "".join(parts)


def _render_cell(
    svg: list[str],
    scorecard: Scorecard,
    cell: ScorecardCell | None,
    x: float,
    y: float,
    w: float,
    h: float,
    tpl_id: str,
    hatch_id: str,
) -> None:
    """Render one at-bat square: reusable miniature field template + classic pen-ink marks."""
    # Stamp reusable empty field + 3x2 grid + out circle + cell border
    svg.append(f'<use href="#{tpl_id}" x="{x:.2f}" y="{y:.2f}"/>')

    if cell is None:
        return

    # Geometry inside cell
    hx = x + w * 0.5
    hy = y + h - 6.0
    d = min(14.5, w * 0.22, h * 0.225)
    r_of = min(w * 0.54, h * 0.72)

    pts: dict[int, tuple[float, float]] = {
        0: (hx, hy),
        1: (hx + d, hy - d),
        2: (hx, hy - 2 * d),
        3: (hx - d, hy - d),
        4: (hx, hy),
    }

    # 1. Fill shaded boxes in top-left 3x2 Count Grid
    box_s = min(6.8, w * 0.105)
    if cell.final_balls is not None:
        for col in range(min(3, cell.final_balls)):
            bx = x + col * box_s
            svg.append(
                f'<rect x="{bx + 1.2:.2f}" y="{y + 1.2:.2f}" width="{box_s - 2.4:.2f}" '
                f'height="{box_s - 2.4:.2f}" rx="0.8" fill="{INK_DARK}"/>'
            )
    if cell.final_strikes is not None:
        for col in range(min(2, cell.final_strikes)):
            bx = x + col * box_s
            by = y + box_s
            svg.append(
                f'<rect x="{bx + 1.2:.2f}" y="{by + 1.2:.2f}" width="{box_s - 2.4:.2f}" '
                f'height="{box_s - 2.4:.2f}" rx="0.8" fill="{INK_DARK}"/>'
            )

    # 1b. Two-strike foul ball indicator right beside strike box #2 (under ball box #3)
    if cell.two_strike_fouls > 0:
        fx = x + 2 * box_s + 2.5
        fy = y + box_s + box_s * 0.55
        if cell.two_strike_fouls <= 3:
            for f_i in range(cell.two_strike_fouls):
                svg.append(
                    f'<circle cx="{fx + f_i * 3.2:.2f}" cy="{fy:.2f}" r="1.3" fill="{INK_DARK}"/>'
                )
        else:
            svg.append(
                f'<text x="{fx - 0.8:.2f}" y="{y + 2 * box_s - 0.4:.2f}" '
                f'font-family="{FONT_INK}" font-size="7.4" font-weight="700" '
                f'fill="{INK_DARK}">{cell.two_strike_fouls}f</text>'
            )

    # 2. Top-right Out Circle (if player was put out at plate or on bases)
    if cell.batter_out_number is not None:
        out_r = min(7.8, w * 0.12)
        ocx = x + w - out_r - 1.3
        ocy = y + out_r + 1.3
        svg.append(
            f'<circle cx="{ocx:.2f}" cy="{ocy:.2f}" r="{out_r:.2f}" '
            f'fill="#ffffff" stroke="{INK_DARK}" stroke-width="1.4"/>'
        )
        svg.append(
            f'<text x="{ocx:.2f}" y="{ocy + 3.9:.2f}" text-anchor="middle" '
            f'font-family="{FONT_INK}" font-size="{min(11.4, out_r * 1.5):.1f}" '
            f'font-weight="700" fill="{INK_DARK}">{cell.batter_out_number}</text>'
        )

    # 3. Pitching Change Double Diagonal Lines in bottom-left corner (on the last batter a pitcher faced)
    if cell.pitching_change_after:
        svg.append(
            f'<line x1="{x:.2f}" y1="{y + h - 10.0:.2f}" x2="{x + 10.0:.2f}" y2="{y + h:.2f}" '
            f'stroke="{INK_DARK}" stroke-width="1.6"/>'
        )
        svg.append(
            f'<line x1="{x:.2f}" y1="{y + h - 6.0:.2f}" x2="{x + 6.0:.2f}" y2="{y + h:.2f}" '
            f'stroke="{INK_DARK}" stroke-width="1.6"/>'
        )

    # 4. Top-center RBI numeral
    if cell.rbi > 0:
        rbi_x = x + w * 0.54
        rbi_y = y + 12.2
        svg.append(
            f'<text x="{rbi_x:.2f}" y="{rbi_y:.2f}" text-anchor="middle" '
            f'font-family="{FONT_INK}" font-size="11.4" font-weight="700" '
            f'fill="{INK_DARK}">{cell.rbi}</text>'
        )

    # 5. Batted-ball spray arc (flyouts/popups/HRs) or straight line (grounders/liners)
    bb = cell.batted_ball
    if bb is not None and bb.spray_x is not None and bb.spray_y is not None and bb.render_style != "none":
        tx = hx + bb.spray_x * r_of * 0.90
        ty = hy - bb.spray_y * r_of * 0.90
        tx = max(x + 4.0, min(x + w - 4.0, tx))
        ty = max(y + 13.0, min(hy - 3.0, ty))

        if bb.render_style == "arc":
            dist = math.hypot(tx - hx, ty - hy)
            mid_x = (hx + tx) * 0.5
            mid_y = (hy + ty) * 0.5
            ctrl_x = mid_x + (5.5 if abs(tx - hx) < 3.0 else (tx - hx) * 0.12)
            ctrl_y = max(y + 8.0, mid_y - max(7.0, dist * 0.34))
            dash = ' stroke-dasharray="2.5,1.8"' if bb.is_home_run else ""
            svg.append(
                f'<path d="M {hx:.2f} {hy:.2f} Q {ctrl_x:.2f} {ctrl_y:.2f} {tx:.2f} {ty:.2f}" '
                f'fill="none" stroke="{INK_SPRAY}" stroke-width="1.05"{dash}/>'
            )
            if not bb.is_home_run:
                svg.append(f'<circle cx="{tx:.2f}" cy="{ty:.2f}" r="1.5" fill="{INK_SPRAY}"/>')
        else:
            svg.append(
                f'<line x1="{hx:.2f}" y1="{hy:.2f}" x2="{tx:.2f}" y2="{ty:.2f}" '
                f'stroke="{INK_SPRAY}" stroke-width="1.05"/>'
            )
            svg.append(f'<circle cx="{tx:.2f}" cy="{ty:.2f}" r="1.4" fill="{INK_SPRAY}"/>')

    # 7. Run Scored Diamond Shading (solid dark ink for earned run; diagonal hatch for unearned run)
    if cell.scored:
        fill_val = f"url(#{hatch_id})" if cell.is_unearned_run else INK_DARK
        svg.append(
            f'<polygon points="{pts[0][0]:.2f},{pts[0][1]:.2f} {pts[1][0]:.2f},{pts[1][1]:.2f} '
            f'{pts[2][0]:.2f},{pts[2][1]:.2f} {pts[3][0]:.2f},{pts[3][1]:.2f}" '
            f'fill="{fill_val}" stroke="{INK_DARK}" stroke-width="2.0" stroke-linejoin="round"/>'
        )
        if cell.is_unearned_run and cell.outcome_category != OutcomeCategory.HOME_RUN:
            svg.append(
                f'<rect x="{hx - 8.5:.2f}" y="{hy - d - 4.8:.2f}" width="17.0" height="9.6" rx="1.5" '
                f'fill="#ffffff" fill-opacity="0.88"/>'
                f'<text x="{hx:.2f}" y="{hy - d + 3.2:.2f}" text-anchor="middle" '
                f'font-family="{FONT_INK}" font-size="8.4" font-weight="700" '
                f'fill="{INK_DARK}">UR</text>'
            )

    # 8. Basepath Ink Lines & Leg Labels
    drawn_edges: set[tuple[int, int]] = set()
    leg_labels: dict[int, str] = {}  # keyed by destination edge (1=H->1, 2=1->2, 3=2->3, 4=3->H)

    for seg in cell.basepath:
        if seg.reason == AdvanceReason.AUTOMATIC_RUNNER:
            # Dashed marker directly to 2B for extra-inning automatic runner
            bx, by = pts[seg.to_base]
            svg.append(
                f'<circle cx="{bx:.2f}" cy="{by:.2f}" r="3.5" fill="#ffffff" '
                f'stroke="{INK_DARK}" stroke-width="1.3"/>'
            )
            svg.append(
                f'<text x="{bx:.2f}" y="{by - 5.2:.2f}" text-anchor="middle" '
                f'font-family="{FONT_INK}" font-size="7.8" font-weight="700" fill="{INK_DARK}">AR</text>'
            )
            continue

        if not seg.is_out:
            cur = seg.from_base
            while cur < seg.to_base and cur < 4:
                nxt = cur + 1
                if (cur, nxt) not in drawn_edges:
                    p1, p2 = pts[cur], pts[nxt]
                    svg.append(
                        f'<line x1="{p1[0]:.2f}" y1="{p1[1]:.2f}" x2="{p2[0]:.2f}" y2="{p2[1]:.2f}" '
                        f'stroke="{INK_DARK}" stroke-width="2.0" stroke-linecap="round"/>'
                    )
                    drawn_edges.add((cur, nxt))
                cur = nxt
            # Record leg label for subsequent base advances (not initial multi-base hits)
            if seg.from_base >= 1 and seg.to_base > seg.from_base:
                leg_labels[seg.to_base] = _format_leg_label(seg)
            elif seg.from_base == 0 and seg.to_base >= 1 and seg.reason == AdvanceReason.ERROR and seg.error_fielders:
                leg_labels[seg.to_base] = f"E{seg.error_fielders[0]}"
        else:
            # Out on the bases: draw 56% along edge + perpendicular hash + compact notation
            fb = seg.from_base
            tb = seg.to_base if seg.to_base != fb else min(fb + 1, 4)
            p1, p2 = pts[fb], pts[tb]
            t_stop = 0.56
            mx = p1[0] + (p2[0] - p1[0]) * t_stop
            my = p1[1] + (p2[1] - p1[1]) * t_stop
            svg.append(
                f'<line x1="{p1[0]:.2f}" y1="{p1[1]:.2f}" x2="{mx:.2f}" y2="{my:.2f}" '
                f'stroke="{INK_DARK}" stroke-width="1.8" stroke-linecap="round"/>'
            )
            # Perpendicular tick bar
            vx, vy = p2[0] - p1[0], p2[1] - p1[1]
            vlen = max(1e-3, math.hypot(vx, vy))
            nx, ny = (-vy / vlen) * 3.5, (vx / vlen) * 3.5
            svg.append(
                f'<line x1="{mx - nx:.2f}" y1="{my - ny:.2f}" x2="{mx + nx:.2f}" y2="{my + ny:.2f}" '
                f'stroke="{INK_DARK}" stroke-width="1.8"/>'
            )
            out_lbl = _truncate(seg.notation, 7)
            lbl_ox = 6.5 if tb in (1, 2) else -6.5
            lbl_oy = -2.0 if tb in (2, 3) else 3.0
            svg.append(
                f'<text x="{mx + lbl_ox:.2f}" y="{my + lbl_oy:.2f}" text-anchor="middle" '
                f'font-family="{FONT_INK}" font-size="7.8" font-weight="700" '
                f'fill="{INK_DARK}">{_esc(out_lbl)}</text>'
            )

    # Render subsequent advance leg labels neatly outside diamond edges
    edge_label_pos: dict[int, tuple[float, float, str]] = {
        2: (hx + d + 2.2, hy - 1.50 * d, "start"),
        3: (hx - d - 2.2, hy - 1.50 * d, "end"),
        4: (hx - d - 2.2, hy - 0.30 * d, "end"),
    }
    for edge_dest, lbl in leg_labels.items():
        if edge_dest in edge_label_pos:
            lx_p, ly_p, anchor = edge_label_pos[edge_dest]
            lx_p = max(x + 2.0, min(x + w - 2.0, lx_p))
            svg.append(
                f'<text x="{lx_p:.2f}" y="{ly_p:.2f}" text-anchor="{anchor}" '
                f'font-family="{FONT_INK}" font-size="8.0" font-weight="700" '
                f'fill="{INK_DARK}">{_esc(lbl)}</text>'
            )

    # Pinch runner tick at base
    if cell.pinch_runner_id and cell.pinch_runner_at_base in (1, 2, 3):
        prx, pry = pts[cell.pinch_runner_at_base]
        ox = 7.0 if cell.pinch_runner_at_base == 1 else (-7.0 if cell.pinch_runner_at_base == 3 else 0.0)
        oy = -5.8 if cell.pinch_runner_at_base == 2 else 3.2
        svg.append(
            f'<text x="{prx + ox:.2f}" y="{pry + oy:.2f}" text-anchor="middle" '
            f'font-family="{FONT_INK}" font-size="7.2" font-weight="700" fill="{BLUE_PRIMARY}">PR</text>'
        )

    # 9. Primary Outcome Notation
    if cell.outcome_category == OutcomeCategory.HOME_RUN:
        # Crisp white HR inside solid dark-ink filled diamond (or dark ink over white pill on hatched UR diamond)
        if cell.is_unearned_run:
            svg.append(
                f'<rect x="{hx - 10.0:.2f}" y="{hy - d - 5.8:.2f}" width="20.0" height="11.6" rx="1.8" '
                f'fill="#ffffff" fill-opacity="0.90"/>'
                f'<text x="{hx:.2f}" y="{hy - d + 3.8:.2f}" text-anchor="middle" '
                f'font-family="{FONT_INK}" font-size="10.4" font-weight="700" fill="{INK_DARK}">HR</text>'
            )
        else:
            svg.append(
                f'<text x="{hx:.2f}" y="{hy - d + 4.0:.2f}" text-anchor="middle" '
                f'font-family="{FONT_INK}" font-size="11.2" font-weight="700" fill="#ffffff">HR</text>'
            )
    elif cell.outcome_category == OutcomeCategory.AUTOMATIC_RUNNER:
        pass  # Already labeled 'AR' at 2B
    elif not cell.reached_base:
        # Out at the plate -> centered cleanly inside the diamond with subtle white backing rect
        cy_txt = hy - d + 4.4
        if cell.outcome_category == OutcomeCategory.STRIKEOUT_LOOKING and cell.primary_notation == "ꓘ":
            svg.append(
                f'<rect x="{hx - 7.0:.2f}" y="{cy_txt - 12.2:.2f}" width="14.0" height="14.0" '
                f'rx="2.0" fill="#ffffff" fill-opacity="0.82"/>'
            )
            svg.append(_render_backwards_k(hx, cy_txt, 14.8))
        elif cell.outcome_category == OutcomeCategory.STRIKEOUT_LOOKING and cell.primary_notation.startswith("ꓘ"):
            # e.g. "ꓘ 2-3"
            svg.append(
                f'<rect x="{hx - 14.5:.2f}" y="{cy_txt - 10.8:.2f}" width="29.0" height="12.8" '
                f'rx="2.0" fill="#ffffff" fill-opacity="0.85"/>'
            )
            svg.append(_render_backwards_k(hx - 8.0, cy_txt, 11.8))
            tail = cell.primary_notation[1:].strip()
            svg.append(
                f'<text x="{hx + 5.0:.2f}" y="{cy_txt:.2f}" text-anchor="middle" '
                f'font-family="{FONT_INK}" font-size="9.0" font-weight="700" fill="{INK_DARK}">{_esc(tail)}</text>'
            )
        else:
            note = cell.primary_notation
            fsize = 14.2 if note == "K" else (11.2 if len(note) <= 4 else (9.0 if len(note) <= 7 else 7.6))
            bg_w = max(12.5, len(note) * fsize * 0.62 + 3.5)
            svg.append(
                f'<rect x="{hx - bg_w / 2:.2f}" y="{cy_txt - fsize * 0.86:.2f}" '
                f'width="{bg_w:.2f}" height="{fsize * 1.05:.2f}" rx="2.0" fill="#ffffff" fill-opacity="0.82"/>'
            )
            svg.append(
                f'<text x="{hx:.2f}" y="{cy_txt:.2f}" text-anchor="middle" '
                f'font-family="{FONT_INK}" font-size="{fsize:.1f}" font-weight="700" '
                f'fill="{INK_DARK}">{_esc(note)}</text>'
            )
    else:
        # Reached base safely (1B, 2B, 3B, BB, IBB, HBP, E5, FC, K+WP, CI) -> bottom-right outside diamond
        note = cell.primary_notation
        fsize = 10.0 if len(note) <= 3 else (8.4 if len(note) <= 5 else 7.2)
        nx = x + w - 2.8
        ny = y + h - 2.8
        svg.append(
            f'<text x="{nx:.2f}" y="{ny:.2f}" text-anchor="end" '
            f'font-family="{FONT_INK}" font-size="{fsize:.1f}" font-weight="700" '
            f'fill="{INK_DARK}">{_esc(note)}</text>'
        )

    # 10. Inning-ending double diagonal slash in bottom-right corner
    if cell.is_inning_ending_cell:
        svg.append(
            f'<line x1="{x + w - 10.0:.2f}" y1="{y + h:.2f}" x2="{x + w:.2f}" y2="{y + h - 10.0:.2f}" '
            f'stroke="{INK_DARK}" stroke-width="1.6"/>'
        )
        svg.append(
            f'<line x1="{x + w - 6.0:.2f}" y1="{y + h:.2f}" x2="{x + w:.2f}" y2="{y + h - 6.0:.2f}" '
            f'stroke="{INK_DARK}" stroke-width="1.6"/>'
        )


def _format_misc_notes(scorecard: Scorecard, ts: TeamScorecard) -> tuple[list[str], list[str]]:
    """Build concise left (game metadata) and right (team extra-base/baserunning) MISC notes."""
    m = scorecard.metadata
    away_t = scorecard.away.totals
    home_t = scorecard.home.totals

    left_lines = [
        f"FINAL: {m.away_team.team_id} {away_t.r}, {m.home_team.team_id} {home_t.r}",
    ]
    decisions: list[str] = []
    if m.winning_pitcher_id:
        decisions.append(f"W: {_format_player_name(scorecard, m.winning_pitcher_id, 14)}")
    if m.losing_pitcher_id:
        decisions.append(f"L: {_format_player_name(scorecard, m.losing_pitcher_id, 14)}")
    if m.save_pitcher_id:
        decisions.append(f"S: {_format_player_name(scorecard, m.save_pitcher_id, 14)}")
    if decisions:
        left_lines.append("  ".join(decisions[:2]))
        if len(decisions) > 2:
            left_lines.append(decisions[2])

    details: list[str] = []
    if m.attendance:
        details.append(f"Att: {m.attendance:,}")
    if m.duration_minutes:
        hrs, mins = divmod(m.duration_minutes, 60)
        details.append(f"T: {hrs}:{mins:02d}")
    if m.weather.temp_f:
        details.append(f"{m.weather.temp_f}°F")
    if details:
        left_lines.append(" · ".join(details))
    if m.umpires.hp:
        left_lines.append(f"HP Ump: {m.umpires.hp}")
    left_lines.append(f"ID: {m.game_id}")

    # Right MISC: compact extra-base / baserunning summary (R/H, E/LOB, K/BB totals live in the final summary column!)
    t = ts.totals
    right_lines = [
        f"2B: {t.doubles}   3B: {t.triples}   HR: {t.hr}",
        f"HBP: {t.hbp}   IBB: {t.ibb}   GIDP: {t.gidp}",
        f"SB: {t.sb}   CS: {t.cs}",
        f"SH: {t.sh}   SF: {t.sf}",
    ]
    return left_lines, right_lines


def render_team_svg(scorecard: Scorecard, side: str = "away") -> str:
    """Render one team's full scorecard sheet as a self-contained parametric SVG."""
    is_away = side.lower() in {"away", "visitor", "vis", "0"}
    ts = scorecard.away if is_away else scorecard.home
    side_key = "away" if is_away else "home"
    side_label = "VISITOR" if is_away else "HOME"

    # Always reserve the final column for vertical R/H, E/LOB, K/BB totals right above TOTALS:
    # - Standard games (<= 11 active cols): 12 columns (col 12 holds vertical totals, matching scorecard2020_blue.pdf)
    # - 12+ active cols (extra innings / bat-arounds): expand by +1 so the final 'TOT' column never overwrites inning 12+
    num_cols = max(12, len(ts.inning_columns) + 1)
    col_w = INNINGS_W / num_cols

    hatch_id = f"ur-{side_key}"
    tpl_id = f"ct-{side_key}"
    tpl_clip_id = f"cc-{side_key}"

    svg: list[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {VIEW_W:.0f} {VIEW_H:.0f}" '
        f'width="100%" height="100%" class="scorecard-svg">',
        "<defs>",
        f'<pattern id="{hatch_id}" width="5" height="5" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">',
        '<rect width="5" height="5" fill="#ffffff"/>',
        f'<line x1="0" y1="0" x2="0" y2="5" stroke="{INK_DARK}" stroke-width="1.7"/>',
        "</pattern>",
        _render_cell_template_def(tpl_id, tpl_clip_id, col_w, SLOT_H),
        "</defs>",
        # Clean white page background
        f'<rect x="0" y="0" width="{VIEW_W:.0f}" height="{VIEW_H:.0f}" fill="#ffffff"/>',
    ]

    # --- 1. TOP HEADER BAR ---
    m = scorecard.metadata
    gt_badge = _fmt_game_type(m.game_type)
    team_title = f"{ts.team.full_name} ({ts.team.team_id})"
    date_str = m.date.strftime("%b %d, %Y")
    if m.doubleheader_number:
        date_str += f" (G{m.doubleheader_number})"
    place_str = (
        m.venue.display_name
        if len(m.venue.display_name) <= 22
        else _truncate(m.venue.name or m.venue.display_name, 22)
    )
    time_str = m.start_time or ""

    svg.append(
        f'<text x="{X0 + 6:.1f}" y="{Y0 + 18.5:.1f}" font-family="{FONT_SANS}" font-size="11.2" '
        f'font-weight="700" fill="{BLUE_PRIMARY}">{side_label}:</text>'
    )
    svg.append(
        f'<text x="{X0 + 68:.1f}" y="{Y0 + 18.5:.1f}" font-family="{FONT_INK}" font-size="14.8" '
        f'font-weight="700" fill="{INK_DARK}">{_esc(team_title)}</text>'
    )
    if gt_badge:
        svg.append(
            f'<text x="{X0 + 390:.1f}" y="{Y0 + 18.5:.1f}" font-family="{FONT_SANS}" font-size="10.8" '
            f'font-weight="700" fill="{BLUE_PRIMARY}">{_esc(gt_badge)}</text>'
        )

    svg.append(
        f'<text x="{X0 + 610:.1f}" y="{Y0 + 18.5:.1f}" font-family="{FONT_SANS}" font-size="10.2" '
        f'font-weight="700" fill="{BLUE_PRIMARY}">DATE:</text>'
        f'<text x="{X0 + 648:.1f}" y="{Y0 + 18.5:.1f}" font-family="{FONT_INK}" font-size="11.4" '
        f'font-weight="600" fill="{INK_DARK}">{_esc(date_str)}</text>'
    )
    svg.append(
        f'<text x="{X0 + 754:.1f}" y="{Y0 + 18.5:.1f}" font-family="{FONT_SANS}" font-size="10.2" '
        f'font-weight="700" fill="{BLUE_PRIMARY}">PLACE:</text>'
        f'<text x="{X0 + 798:.1f}" y="{Y0 + 18.5:.1f}" font-family="{FONT_INK}" font-size="10.8" '
        f'font-weight="600" fill="{INK_DARK}">{_esc(place_str)}</text>'
    )
    svg.append(
        f'<text x="{X0 + 958:.1f}" y="{Y0 + 18.5:.1f}" font-family="{FONT_SANS}" font-size="10.2" '
        f'font-weight="700" fill="{BLUE_PRIMARY}">TIME:</text>'
        f'<text x="{X0 + 995:.1f}" y="{Y0 + 18.5:.1f}" font-family="{FONT_INK}" font-size="11.4" '
        f'font-weight="600" fill="{INK_DARK}">{_esc(time_str)}</text>'
    )

    # --- 2. TABLE HEADER BAR ---
    colhdr_y = Y0 + HEADER_H
    svg.append(
        f'<rect x="{X0:.1f}" y="{colhdr_y:.1f}" width="{X1 - X0:.1f}" height="{COLHDR_H:.1f}" '
        f'fill="{BLUE_FILL_LIGHT}" stroke="{BLUE_PRIMARY}" stroke-width="1.2"/>'
    )
    svg.append(
        f'<text x="{X0 + NUM_W / 2:.1f}" y="{colhdr_y + 13.2:.1f}" text-anchor="middle" '
        f'font-family="{FONT_SANS}" font-size="10.5" font-weight="700" fill="{BLUE_PRIMARY}">#</text>'
    )
    svg.append(
        f'<text x="{X0 + NUM_W + 6:.1f}" y="{colhdr_y + 13.2:.1f}" '
        f'font-family="{FONT_SANS}" font-size="10.5" font-weight="700" fill="{BLUE_PRIMARY}">PLAYER</text>'
    )
    # POS / INN diagonal header
    pos_x = X0 + NUM_W + PLAYER_W
    svg.append(
        f'<line x1="{pos_x:.1f}" y1="{colhdr_y + COLHDR_H:.1f}" x2="{pos_x + POS_W:.1f}" y2="{colhdr_y:.1f}" '
        f'stroke="{BLUE_PRIMARY}" stroke-width="0.9"/>'
        f'<text x="{pos_x + 2:.1f}" y="{colhdr_y + 8.2:.1f}" font-family="{FONT_SANS}" font-size="6.8" '
        f'font-weight="700" fill="{BLUE_PRIMARY}">POS</text>'
        f'<text x="{pos_x + POS_W - 2:.1f}" y="{colhdr_y + 16.2:.1f}" text-anchor="end" '
        f'font-family="{FONT_SANS}" font-size="6.8" font-weight="700" fill="{BLUE_PRIMARY}">INN</text>'
    )

    # Inning column headers (1..12 or expanded; final column labeled 'TOT' when expanded past 12 cols)
    last_inning_num = ts.inning_columns[-1].inning if ts.inning_columns else 0
    hdr_fsize = 10.8 if num_cols <= 14 else 9.0
    for i in range(num_cols):
        cx = INNINGS_X + i * col_w
        if i < len(ts.inning_columns):
            icol = ts.inning_columns[i]
            hdr_lbl = f"{icol.inning}+" if icol.is_continuation else str(icol.inning)
        elif i == num_cols - 1 and num_cols > 12:
            hdr_lbl = "TOT"
        else:
            last_inning_num += 1
            hdr_lbl = str(last_inning_num)
        svg.append(
            f'<text x="{cx + col_w / 2:.1f}" y="{colhdr_y + 13.5:.1f}" text-anchor="middle" '
            f'font-family="{FONT_SANS}" font-size="{hdr_fsize:.1f}" font-weight="700" fill="{BLUE_PRIMARY}">{hdr_lbl}</text>'
        )

    # AB, R, H, RBI headers
    for idx, stat_lbl in enumerate(("AB", "R", "H", "RBI")):
        sx = TOTALS_X + idx * STAT_COL_W
        svg.append(
            f'<text x="{sx + STAT_COL_W / 2:.1f}" y="{colhdr_y + 13.2:.1f}" text-anchor="middle" '
            f'font-family="{FONT_SANS}" font-size="9.8" font-weight="700" fill="{BLUE_PRIMARY}">{stat_lbl}</text>'
        )

    # --- 3. 9 BATTING SLOTS (LINEUP + CELLS + BATTING STATS) ---
    slot_map = {sh.slot: sh.entries for sh in ts.lineup_slots}
    batter_map = {b.player_id: b for b in ts.batters}
    cells_map: dict[tuple[int, int], ScorecardCell] = {
        (c.lineup_slot, c.column_index): c for c in ts.cells
    }

    for slot in range(1, 10):
        ry = GRID_Y + (slot - 1) * SLOT_H
        entries = slot_map.get(slot, [])
        sub_rows = max(3, len(entries))
        sub_h = SLOT_H / sub_rows

        # Shaded sub-rows (row 0 white for starter, rows 1+ light blue matching scorecard2020_blue.pdf)
        for s_idx in range(sub_rows):
            sy = ry + s_idx * sub_h
            bg = "#ffffff" if s_idx == 0 else BLUE_FILL_LIGHT
            # Left lineup block background
            svg.append(
                f'<rect x="{X0:.1f}" y="{sy:.2f}" width="{LEFT_W:.1f}" height="{sub_h:.2f}" '
                f'fill="{bg}" stroke="{BLUE_PRIMARY}" stroke-width="0.65"/>'
            )
            # Right AB/R/H/RBI block background
            svg.append(
                f'<rect x="{TOTALS_X:.1f}" y="{sy:.2f}" width="{TOTALS_W:.1f}" height="{sub_h:.2f}" '
                f'fill="{bg}" stroke="{BLUE_PRIMARY}" stroke-width="0.65"/>'
            )
            # Diagonal POS/INN divider
            svg.append(
                f'<line x1="{pos_x:.1f}" y1="{sy + sub_h:.2f}" x2="{pos_x + POS_W:.1f}" y2="{sy:.2f}" '
                f'stroke="{BLUE_PRIMARY}" stroke-width="0.65"/>'
            )

            # Slot numeral in top-left of starter row
            if s_idx == 0:
                svg.append(
                    f'<text x="{X0 + NUM_W + 2.5:.1f}" y="{sy + 8.0:.2f}" '
                    f'font-family="{FONT_SANS}" font-size="7.6" font-weight="700" fill="{BLUE_PRIMARY}">{slot}</text>'
                )

            if s_idx < len(entries):
                entry = entries[s_idx]
                pref = scorecard.players.get(entry.player_id)
                uni = pref.uniform_number if pref and pref.uniform_number else ""
                pname = _format_player_name(scorecard, entry.player_id, 16)
                pos_txt = _format_positions(entry)
                inn_txt = str(entry.entered_inning)
                fsize = 10.6 if sub_rows == 3 else 9.0
                baseline = sy + sub_h * 0.74

                if uni:
                    svg.append(
                        f'<text x="{X0 + NUM_W / 2:.1f}" y="{baseline:.2f}" text-anchor="middle" '
                        f'font-family="{FONT_INK}" font-size="{fsize - 0.8:.1f}" fill="{INK_DARK}">{_esc(uni)}</text>'
                    )
                svg.append(
                    f'<text x="{X0 + NUM_W + 10.5:.1f}" y="{baseline:.2f}" '
                    f'font-family="{FONT_INK}" font-size="{fsize:.1f}" font-weight="600" '
                    f'fill="{INK_DARK}">{_esc(pname)}</text>'
                )
                # POS (top-left of diagonal) / INN (bottom-right of diagonal)
                pos_fsize = 6.2 if len(pos_txt) >= 4 else 7.6
                svg.append(
                    f'<text x="{pos_x + 1.6:.1f}" y="{sy + sub_h * 0.44:.2f}" '
                    f'font-family="{FONT_INK}" font-size="{pos_fsize:.1f}" font-weight="700" fill="{INK_DARK}">{_esc(pos_txt)}</text>'
                    f'<text x="{pos_x + POS_W - 1.8:.1f}" y="{sy + sub_h - 2.0:.2f}" text-anchor="end" '
                    f'font-family="{FONT_INK}" font-size="7.6" font-weight="600" fill="{INK_DARK}">{inn_txt}</text>'
                )

                # Right-side batting line (AB, R, H, RBI)
                bl = batter_map.get(entry.player_id)
                if bl is not None:
                    for b_i, b_val in enumerate((bl.ab, bl.r, bl.h, bl.rbi)):
                        sx = TOTALS_X + b_i * STAT_COL_W + STAT_COL_W / 2
                        svg.append(
                            f'<text x="{sx:.1f}" y="{baseline:.2f}" text-anchor="middle" '
                            f'font-family="{FONT_INK}" font-size="{fsize - 0.2:.1f}" '
                            f'fill="{INK_DARK}">{b_val}</text>'
                        )

        # Inning cells for this slot
        for col_i in range(num_cols):
            cx = INNINGS_X + col_i * col_w
            col_num = ts.inning_columns[col_i].column_index if col_i < len(ts.inning_columns) else -1
            cell = cells_map.get((slot, col_num)) if col_num != -1 else None
            _render_cell(svg, scorecard, cell, cx, ry, col_w, SLOT_H, tpl_id, hatch_id)

        # Bold horizontal slot separator matching scorecard2020_blue.pdf
        svg.append(
            f'<line x1="{X0:.1f}" y1="{ry:.2f}" x2="{X1:.1f}" y2="{ry:.2f}" '
            f'stroke="{BLUE_PRIMARY}" stroke-width="1.45"/>'
        )

    # Vertical lines for left & right columns across slots
    svg.append(f'<line x1="{X0 + NUM_W:.1f}" y1="{colhdr_y:.1f}" x2="{X0 + NUM_W:.1f}" y2="{SUM_Y:.1f}" stroke="{BLUE_PRIMARY}" stroke-width="0.9"/>')
    svg.append(f'<line x1="{pos_x:.1f}" y1="{colhdr_y:.1f}" x2="{pos_x:.1f}" y2="{SUM_Y:.1f}" stroke="{BLUE_PRIMARY}" stroke-width="1.0"/>')
    svg.append(f'<line x1="{INNINGS_X:.1f}" y1="{colhdr_y:.1f}" x2="{INNINGS_X:.1f}" y2="{BOT_Y:.1f}" stroke="{BLUE_PRIMARY}" stroke-width="1.45"/>')
    for idx in range(4):
        sx = TOTALS_X + idx * STAT_COL_W
        sw = 1.45 if idx == 0 else 0.85
        svg.append(f'<line x1="{sx:.1f}" y1="{colhdr_y:.1f}" x2="{sx:.1f}" y2="{Y1 - BOT_H + SUM_H - SUM_H + SUM_ROW_H * 3:.1f}" stroke="{BLUE_PRIMARY}" stroke-width="{sw}"/>')

    # Build visual spans for the 3 summary rows (merging bat-around continuation columns of the same inning!)
    sum_def_err = sum(c.defensive_errors for c in ts.inning_columns)
    # Each entry: (start_col_i, span_count, is_tot_col, (runs, hits, def_err, lob, so, bb) | None)
    summary_spans: list[tuple[int, int, bool, tuple[int, int, int, int, int, int] | None]] = []
    idx_c = 0
    while idx_c < num_cols:
        if idx_c == num_cols - 1:
            summary_spans.append(
                (idx_c, 1, True, (ts.totals.r, ts.totals.h, sum_def_err, ts.totals.lob, ts.totals.so, ts.totals.bb))
            )
            idx_c += 1
        elif idx_c < len(ts.inning_columns):
            inn_num = ts.inning_columns[idx_c].inning
            start_i = idx_c
            agg_r = agg_h = agg_e = agg_lob = agg_so = agg_bb = 0
            while idx_c < len(ts.inning_columns) and ts.inning_columns[idx_c].inning == inn_num:
                ic = ts.inning_columns[idx_c]
                agg_r += ic.runs
                agg_h += ic.hits
                agg_e += ic.defensive_errors
                agg_lob += ic.lob
                agg_so += ic.strikeouts
                agg_bb += ic.walks
                idx_c += 1
            summary_spans.append((start_i, idx_c - start_i, False, (agg_r, agg_h, agg_e, agg_lob, agg_so, agg_bb)))
        else:
            summary_spans.append((idx_c, 1, False, None))
            idx_c += 1

    # --- 4. PER-INNING SUMMARY ROWS (R/H, E/LOB, K/BB) + TOTALS ---
    # Left 3 light-blue rows matching scorecard2020_blue.pdf
    sum_fsize = 10.4 if num_cols <= 14 else 8.8
    for s_i in range(3):
        sy = SUM_Y + s_i * SUM_ROW_H
        svg.append(
            f'<rect x="{X0:.1f}" y="{sy:.1f}" width="{NUM_W + PLAYER_W:.1f}" height="{SUM_ROW_H:.1f}" '
            f'fill="{BLUE_FILL_LIGHT}" stroke="{BLUE_PRIMARY}" stroke-width="0.8"/>'
        )
        # Diagonal label cell (R/H, E/LOB, K/BB)
        top_lbl, bot_lbl = [("R", "H"), ("E", "LOB"), ("K", "BB")][s_i]
        svg.append(
            f'<rect x="{pos_x:.1f}" y="{sy:.1f}" width="{POS_W:.1f}" height="{SUM_ROW_H:.1f}" '
            f'fill="#ffffff" stroke="{BLUE_PRIMARY}" stroke-width="0.9"/>'
            f'<line x1="{pos_x:.1f}" y1="{sy + SUM_ROW_H:.1f}" x2="{pos_x + POS_W:.1f}" y2="{sy:.1f}" '
            f'stroke="{BLUE_PRIMARY}" stroke-width="0.8"/>'
            f'<text x="{pos_x + 2.2:.1f}" y="{sy + 9.4:.1f}" font-family="{FONT_SANS}" font-size="8.0" '
            f'font-weight="700" fill="{BLUE_PRIMARY}">{top_lbl}</text>'
            f'<text x="{pos_x + POS_W - 1.8:.1f}" y="{sy + SUM_ROW_H - 2.2:.1f}" text-anchor="end" '
            f'font-family="{FONT_SANS}" font-size="7.4" font-weight="700" fill="{BLUE_PRIMARY}">{bot_lbl}</text>'
        )

        # Per-inning (merged across bat-around columns) + final shaded vertical-totals column
        for start_i, span_cnt, is_tot_col, vals_6 in summary_spans:
            cx = INNINGS_X + start_i * col_w
            span_w = col_w * span_cnt
            cell_bg = BLUE_FILL_LIGHT if is_tot_col else "#ffffff"
            svg.append(
                f'<rect x="{cx:.2f}" y="{sy:.1f}" width="{span_w:.2f}" height="{SUM_ROW_H:.1f}" '
                f'fill="{cell_bg}" stroke="{BLUE_PRIMARY}" stroke-width="0.85"/>'
                f'<line x1="{cx:.2f}" y1="{sy + SUM_ROW_H:.1f}" x2="{cx + span_w:.2f}" y2="{sy:.1f}" '
                f'stroke="{BLUE_PRIMARY}" stroke-width="0.7"/>'
            )
            if vals_6 is not None:
                v_top, v_bot = (
                    (vals_6[0], vals_6[1])
                    if s_i == 0
                    else ((vals_6[2], vals_6[3]) if s_i == 1 else (vals_6[4], vals_6[5]))
                )
                tx_frac = 0.34 if span_cnt > 1 else 0.27
                bx_frac = 0.66 if span_cnt > 1 else 0.73
                svg.append(
                    f'<text x="{cx + span_w * tx_frac:.2f}" y="{sy + 11.0:.1f}" text-anchor="middle" '
                    f'font-family="{FONT_INK}" font-size="{sum_fsize:.1f}" font-weight="700" fill="{INK_DARK}">{v_top}</text>'
                    f'<text x="{cx + span_w * bx_frac:.2f}" y="{sy + SUM_ROW_H - 2.4:.1f}" text-anchor="middle" '
                    f'font-family="{FONT_INK}" font-size="{sum_fsize:.1f}" font-weight="700" fill="{INK_DARK}">{v_bot}</text>'
                )

        # Right-side summary/totals cells
        svg.append(
            f'<rect x="{TOTALS_X:.1f}" y="{sy:.1f}" width="{TOTALS_W:.1f}" height="{SUM_ROW_H:.1f}" '
            f'fill="{BLUE_FILL_LIGHT}" stroke="{BLUE_PRIMARY}" stroke-width="0.85"/>'
        )
        for idx in range(1, 4):
            sx = TOTALS_X + idx * STAT_COL_W
            svg.append(
                f'<line x1="{sx:.1f}" y1="{sy:.1f}" x2="{sx:.1f}" y2="{sy + SUM_ROW_H:.1f}" '
                f'stroke="{BLUE_PRIMARY}" stroke-width="0.8"/>'
            )

    # Line score summary inside the 3 light-blue rows on the left
    ls_away = scorecard.box_score.away_linescore
    ls_home = scorecard.box_score.home_linescore
    svg.append(
        f'<text x="{X0 + 6:.1f}" y="{SUM_Y + 15.0:.1f}" font-family="{FONT_SANS}" font-size="9.0" '
        f'font-weight="700" fill="{BLUE_PRIMARY}">LINE SCORE</text>'
        f'<text x="{X0 + 6:.1f}" y="{SUM_Y + SUM_ROW_H + 15.0:.1f}" font-family="{FONT_INK}" font-size="9.4" '
        f'font-weight="700" fill="{INK_DARK}">{m.away_team.team_id}: '
        f'{scorecard.away.totals.r}R  {scorecard.away.totals.h}H  {scorecard.away.totals.errors}E ({len(ls_away)}i)</text>'
        f'<text x="{X0 + 6:.1f}" y="{SUM_Y + 2 * SUM_ROW_H + 15.0:.1f}" font-family="{FONT_INK}" font-size="9.4" '
        f'font-weight="700" fill="{INK_DARK}">{m.home_team.team_id}: '
        f'{scorecard.home.totals.r}R  {scorecard.home.totals.h}H  {scorecard.home.totals.errors}E ({len(ls_home)}i)</text>'
    )

    # --- 5. BOTTOM SECTION: LEFT MISC + PITCHING TABLE (1..4, 5..8) + RIGHT MISC & TOTALS ---
    # Bold divider above bottom section
    svg.append(f'<line x1="{X0:.1f}" y1="{BOT_Y:.1f}" x2="{X1:.1f}" y2="{BOT_Y:.1f}" stroke="{BLUE_PRIMARY}" stroke-width="1.6"/>')

    left_misc, right_misc = _format_misc_notes(scorecard, ts)

    # Left MISC box (X0..INNINGS_X)
    svg.append(
        f'<rect x="{X0:.1f}" y="{BOT_Y:.1f}" width="{LEFT_W:.1f}" height="{BOT_H:.1f}" '
        f'fill="#ffffff" stroke="{BLUE_PRIMARY}" stroke-width="1.0"/>'
        f'<text x="{X0 + 4:.1f}" y="{BOT_Y + 12.0:.1f}" font-family="{FONT_SANS}" font-size="8.4" '
        f'font-weight="700" fill="{BLUE_PRIMARY}">MISC</text>'
    )
    for l_i, line_txt in enumerate(left_misc[:6]):
        svg.append(
            f'<text x="{X0 + 6:.1f}" y="{BOT_Y + 27.5 + l_i * 15.5:.1f}" font-family="{FONT_INK}" '
            f'font-size="9.2" font-weight="{"700" if l_i == 0 else "400"}" fill="{INK_DARK}">{_esc(line_txt)}</text>'
        )

    # Pitching Table:
    # - Standard games (<= 8 pitchers): 2 side-by-side blocks of 4 (matching scorecard2020_blue.pdf)
    # - Marathon bullpen games (9+ pitchers): 3 side-by-side blocks of 4 (or 5 if >12) using the right space!
    pit_x0 = INNINGS_X
    pit_hdr_h = 18.0
    use_three_blocks = len(ts.pitchers) > 8
    num_pit_blocks = 3 if use_three_blocks else 2
    pit_rows_per_block = max(4, math.ceil(len(ts.pitchers) / num_pit_blocks))
    pit_row_h = (BOT_H - pit_hdr_h) / pit_rows_per_block

    if use_three_blocks:
        # Span x=200..944 (3 x 248 = 744px) so TOTALS (944..990) & AB/R/H/RBI (990..1078) stay aligned cleanly!
        pit_block_w = 248.0
        p_cols = [
            ("#", 13.0),
            ("PITCHER", 107.0),
            ("IP", 21.0),
            ("BF", 18.0),
            ("H", 16.0),
            ("R", 16.0),
            ("ER", 20.0),
            ("BB", 18.0),
            ("K", 19.0),
        ]
        pit_name_max = 13
        pit_hdr_fsize = 8.4
        pit_data_fsize = 8.8 if pit_rows_per_block <= 4 else 7.8
    else:
        pit_block_w = 328.0
        p_cols = [
            ("#", 18.0),
            ("PITCHER", 156.0),
            ("IP", 24.0),
            ("BF", 22.0),
            ("H", 20.0),
            ("R", 20.0),
            ("ER", 24.0),
            ("BB", 22.0),
            ("K", 22.0),
        ]
        pit_name_max = 17
        pit_hdr_fsize = 9.4
        pit_data_fsize = 10.0

    pit_total_w = pit_block_w * num_pit_blocks

    for blk in range(num_pit_blocks):
        bx0 = pit_x0 + blk * pit_block_w
        # Header row
        svg.append(
            f'<rect x="{bx0:.1f}" y="{BOT_Y:.1f}" width="{pit_block_w:.1f}" height="{pit_hdr_h:.1f}" '
            f'fill="{BLUE_FILL_LIGHT}" stroke="{BLUE_PRIMARY}" stroke-width="1.0"/>'
        )
        cx_p = bx0
        for cname, cw_p in p_cols:
            svg.append(
                f'<text x="{cx_p + cw_p / 2:.1f}" y="{BOT_Y + 13.0:.1f}" text-anchor="middle" '
                f'font-family="{FONT_SANS}" font-size="{pit_hdr_fsize:.1f}" font-weight="700" fill="{BLUE_PRIMARY}">{cname}</text>'
            )
            cx_p += cw_p

        # Pitcher data rows
        for r_i in range(pit_rows_per_block):
            py = BOT_Y + pit_hdr_h + r_i * pit_row_h
            p_idx = blk * pit_rows_per_block + r_i
            svg.append(
                f'<rect x="{bx0:.1f}" y="{py:.2f}" width="{pit_block_w:.1f}" height="{pit_row_h:.2f}" '
                f'fill="#ffffff" stroke="{BLUE_PRIMARY}" stroke-width="0.75"/>'
            )
            # Small pitcher slot number (1..8 or 1..12)
            svg.append(
                f'<text x="{bx0 + p_cols[0][1] + 2.0:.1f}" y="{py + 8.2:.2f}" '
                f'font-family="{FONT_SANS}" font-size="6.8" font-weight="700" fill="{BLUE_PRIMARY}">{p_idx + 1}</text>'
            )
            if p_idx < len(ts.pitchers):
                pl = ts.pitchers[p_idx]
                pref = scorecard.players.get(pl.player_id)
                uni = pref.uniform_number if pref and pref.uniform_number else ""
                pname = _format_player_name(scorecard, pl.player_id, pit_name_max)
                if pl.decision:
                    pname = f"{pname} ({pl.decision})"
                baseline = py + pit_row_h * 0.70
                fsize = pit_data_fsize

                vals = [
                    uni,
                    pname,
                    pl.ip_display,
                    str(pl.bf),
                    str(pl.h),
                    str(pl.r),
                    str(pl.er),
                    str(pl.bb),
                    str(pl.so),
                ]
                cx_p = bx0
                for c_idx, ((_, cw_p), val) in enumerate(zip(p_cols, vals, strict=True)):
                    if c_idx == 1:
                        name_pad = 13.0 if (p_idx + 1) >= 10 else 10.5
                        svg.append(
                            f'<text x="{cx_p + name_pad:.1f}" y="{baseline:.2f}" '
                            f'font-family="{FONT_INK}" font-size="{fsize:.1f}" font-weight="600" '
                            f'fill="{INK_DARK}">{_esc(val)}</text>'
                        )
                    else:
                        svg.append(
                            f'<text x="{cx_p + cw_p / 2:.1f}" y="{baseline:.2f}" text-anchor="middle" '
                            f'font-family="{FONT_INK}" font-size="{fsize - 0.3:.1f}" '
                            f'fill="{INK_DARK}">{_esc(val)}</text>'
                        )
                    cx_p += cw_p

        # Vertical dividers for pitching block
        cx_p = bx0
        for _, cw_p in p_cols:
            svg.append(
                f'<line x1="{cx_p:.1f}" y1="{BOT_Y:.1f}" x2="{cx_p:.1f}" y2="{Y1:.1f}" '
                f'stroke="{BLUE_PRIMARY}" stroke-width="0.8"/>'
            )
            cx_p += cw_p
        # Bold divider between pitching blocks
        svg.append(
            f'<line x1="{bx0:.1f}" y1="{BOT_Y:.1f}" x2="{bx0:.1f}" y2="{Y1:.1f}" '
            f'stroke="{BLUE_PRIMARY}" stroke-width="1.45"/>'
        )

    # Right MISC + TOTALS Box (pit_x0 + pit_total_w .. X1)
    rmisc_x = pit_x0 + pit_total_w
    rmisc_w = X1 - rmisc_x
    svg.append(
        f'<rect x="{rmisc_x:.1f}" y="{BOT_Y:.1f}" width="{rmisc_w:.1f}" height="{BOT_H:.1f}" '
        f'fill="#ffffff" stroke="{BLUE_PRIMARY}" stroke-width="1.2"/>'
    )
    # TOTALS label aligns cleanly directly under the final shaded R/H, E/LOB, K/BB summary column!
    tot_h = 22.0
    tot_lbl_w = max(46.0, min(col_w, TOTALS_X - rmisc_x))
    tot_lbl_x = TOTALS_X - tot_lbl_w
    svg.append(
        f'<rect x="{tot_lbl_x:.1f}" y="{BOT_Y:.1f}" width="{tot_lbl_w:.1f}" height="{tot_h:.1f}" '
        f'fill="#ffffff" stroke="{BLUE_PRIMARY}" stroke-width="0.9"/>'
        f'<text x="{tot_lbl_x + tot_lbl_w / 2:.1f}" y="{BOT_Y + 15.0:.1f}" text-anchor="middle" '
        f'font-family="{FONT_SANS}" font-size="9.0" font-weight="700" fill="{BLUE_PRIMARY}">TOTALS</text>'
    )
    svg.append(
        f'<rect x="{TOTALS_X:.1f}" y="{BOT_Y:.1f}" width="{TOTALS_W:.1f}" height="{tot_h:.1f}" '
        f'fill="{BLUE_FILL_LIGHT}" stroke="{BLUE_PRIMARY}" stroke-width="1.0"/>'
    )
    for idx, t_val in enumerate((ts.totals.ab, ts.totals.r, ts.totals.h, ts.totals.rbi)):
        sx = TOTALS_X + idx * STAT_COL_W
        if idx > 0:
            svg.append(
                f'<line x1="{sx:.1f}" y1="{BOT_Y:.1f}" x2="{sx:.1f}" y2="{BOT_Y + tot_h:.1f}" '
                f'stroke="{BLUE_PRIMARY}" stroke-width="0.85"/>'
            )
        svg.append(
            f'<text x="{sx + STAT_COL_W / 2:.1f}" y="{BOT_Y + 15.4:.1f}" text-anchor="middle" '
            f'font-family="{FONT_INK}" font-size="11.0" font-weight="700" fill="{INK_DARK}">{t_val}</text>'
        )

    if not use_three_blocks:
        svg.append(
            f'<text x="{rmisc_x + 5:.1f}" y="{BOT_Y + 12.5:.1f}" font-family="{FONT_SANS}" font-size="8.4" '
            f'font-weight="700" fill="{BLUE_PRIMARY}">MISC:</text>'
        )
    misc_fsize = 8.4 if use_three_blocks else 9.6
    for r_i, line_txt in enumerate(right_misc):
        svg.append(
            f'<text x="{rmisc_x + 6:.1f}" y="{BOT_Y + 41.5 + r_i * 18.0:.1f}" '
            f'font-family="{FONT_INK}" font-size="{misc_fsize:.1f}" fill="{INK_DARK}">{_esc(line_txt)}</text>'
        )

    # Outer bold frame border
    svg.append(
        f'<rect x="{X0:.1f}" y="{Y0:.1f}" width="{X1 - X0:.1f}" height="{Y1 - Y0:.1f}" '
        f'fill="none" stroke="{BLUE_PRIMARY}" stroke-width="2.0"/>'
    )

    # Required Retrosheet attribution & game info footer
    svg.append(
        f'<text x="{X0:.1f}" y="{Y1 + 12.5:.1f}" font-family="{FONT_SANS}" font-size="7.4" fill="{BLUE_PRIMARY}">'
        f'The information used here was obtained free of charge from and is copyrighted by Retrosheet (www.retrosheet.org).</text>'
        f'<text x="{X1:.1f}" y="{Y1 + 12.5:.1f}" text-anchor="end" font-family="{FONT_SANS}" '
        f'font-size="7.6" fill="{BLUE_PRIMARY}">'
        f'GAME {m.game_id} · BLUEJAYS-SCORECARD</text>'
    )

    svg.append("</svg>")
    return "\n".join(svg)
