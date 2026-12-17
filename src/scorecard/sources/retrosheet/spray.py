"""Map Retrosheet hit-location zones and trajectories onto normalized miniature-field coordinates."""

from __future__ import annotations

import math
from typing import Literal

from scorecard.models.enums import Trajectory
from scorecard.models.events import ParsedPlay
from scorecard.models.scorecard import BattedBallInfo

# Angles in degrees relative to center field (0 deg = straight CF, -45 = LF line, +45 = RF line)
_ZONE_ANGLE_DEG: dict[str, float] = {
    "1": 0.0,
    "2": 0.0,
    "3": 36.0,
    "4": 15.0,
    "5": -36.0,
    "6": -15.0,
    "7": -32.0,
    "8": 0.0,
    "9": 32.0,
    "13": 24.0,
    "15": -24.0,
    "23": 32.0,
    "25": -32.0,
    "34": 26.0,
    "43": 26.0,
    "56": -26.0,
    "65": -26.0,
    "46": 0.0,
    "64": 0.0,
    "78": -16.0,
    "87": -16.0,
    "89": 16.0,
    "98": 16.0,
}

# Default radial depth (0.0 = home plate, ~0.45 = infield dirt edge, ~0.78 = normal OF, ~1.0 = wall)
_ZONE_BASE_DEPTH: dict[str, float] = {
    "1": 0.25,
    "2": 0.08,
    "3": 0.36,
    "4": 0.44,
    "5": 0.36,
    "6": 0.44,
    "7": 0.78,
    "8": 0.80,
    "9": 0.78,
    "13": 0.28,
    "15": 0.28,
    "23": 0.20,
    "25": 0.20,
    "34": 0.44,
    "43": 0.44,
    "56": 0.44,
    "65": 0.44,
    "46": 0.46,
    "64": 0.46,
    "78": 0.80,
    "87": 0.80,
    "89": 0.80,
    "98": 0.80,
}

_ARC_TRAJECTORIES = {
    Trajectory.FLY_BALL,
    Trajectory.POP_UP,
    Trajectory.BUNT_POP,
}

_LINE_TRAJECTORIES = {
    Trajectory.GROUND_BALL,
    Trajectory.LINE_DRIVE,
    Trajectory.BUNT_GROUND,
    Trajectory.BUNT_LINE,
}


def _zone_to_xy(
    hit_location: str | None,
    primary_fielder: int | None,
    *,
    is_home_run: bool,
    trajectory: Trajectory,
) -> tuple[float | None, float | None]:
    zone_key: str | None = None
    suffix = ""

    if hit_location:
        digits = ""
        for idx, ch in enumerate(hit_location):
            if ch.isdigit():
                digits += ch
            else:
                suffix = hit_location[idx:].upper()
                break
        if digits in _ZONE_ANGLE_DEG:
            zone_key = digits
        elif digits and digits[0] in _ZONE_ANGLE_DEG:
            zone_key = digits[0]
    elif primary_fielder is not None and str(primary_fielder) in _ZONE_ANGLE_DEG:
        zone_key = str(primary_fielder)

    if zone_key is None:
        return None, None

    angle = _ZONE_ANGLE_DEG[zone_key]
    depth = _ZONE_BASE_DEPTH[zone_key]

    # Adjust angle for line/foul indicators
    if "L" in suffix:
        if angle < 0 or zone_key.startswith(("5", "7")):
            angle = -43.0
        elif angle > 0 or zone_key.startswith(("3", "9")):
            angle = 43.0
    if "F" in suffix:
        if angle < 0 or zone_key.startswith(("5", "7")):
            angle = -50.0
        elif angle > 0 or zone_key.startswith(("3", "9")):
            angle = 50.0
        else:
            depth = min(depth, 0.12)

    # Adjust depth for S / M / D / XD and HR / bunts
    if is_home_run:
        depth = 1.05
    elif trajectory in {Trajectory.BUNT_GROUND, Trajectory.BUNT_POP, Trajectory.BUNT_LINE}:
        depth = min(depth, 0.24)
    elif "XD" in suffix:
        depth = min(0.96, depth + 0.16)
    elif "D" in suffix:
        depth = min(0.92, depth + 0.10)
    elif "S" in suffix:
        depth = max(0.15, depth - 0.14)
    elif "M" in suffix:
        depth = max(0.20, depth - 0.04)

    rad = math.radians(angle)
    x = round(depth * math.sin(rad), 4)
    y = round(depth * math.cos(rad), 4)
    return x, y


def build_batted_ball_info(parsed: ParsedPlay, *, is_home_run: bool = False) -> BattedBallInfo | None:
    """Build BattedBallInfo for any ball put in play, including arc vs line render style."""
    primary = parsed.primary_event.upper()
    # Non-batted-ball events
    if primary in {"K", "W", "I", "IW", "HP", "C", "NP", "BK", "WP", "PB", "DI", "OA"}:
        return None
    if primary.startswith(("SB", "CS", "PO", "POCS", "FLE")):
        return None

    trajectory = parsed.trajectory
    # Infer reasonable trajectory when Retrosheet omits explicit /G /F /L /P on older games
    if trajectory == Trajectory.UNKNOWN:
        if is_home_run:
            trajectory = Trajectory.FLY_BALL
        elif primary and primary[0].isdigit():
            # Single outfielder putout (e.g. '7', '8', '9') is a fly ball; multi-fielder play (e.g. '63') is usually ground ball
            if len(parsed.fielding_sequence) == 1 and parsed.fielding_sequence[0] in {7, 8, 9}:
                trajectory = Trajectory.FLY_BALL
            elif len(parsed.fielding_sequence) >= 2:
                trajectory = Trajectory.GROUND_BALL

    render_style: Literal["arc", "line", "none"] = "none"
    if trajectory in _ARC_TRAJECTORIES or is_home_run:
        render_style = "arc"
    elif trajectory in _LINE_TRAJECTORIES:
        render_style = "line"

    spray_x, spray_y = _zone_to_xy(
        parsed.hit_location,
        parsed.primary_fielder,
        is_home_run=is_home_run,
        trajectory=trajectory,
    )

    is_bunt = trajectory in {
        Trajectory.BUNT_GROUND,
        Trajectory.BUNT_POP,
        Trajectory.BUNT_LINE,
    } or "SH" in parsed.modifiers

    return BattedBallInfo(
        trajectory=trajectory,
        render_style=render_style,
        hit_location_code=parsed.hit_location,
        primary_fielder=parsed.primary_fielder,
        fielding_sequence=list(parsed.fielding_sequence),
        spray_x=spray_x,
        spray_y=spray_y,
        is_home_run=is_home_run,
        is_bunt=is_bunt,
        is_infield_fly="IF" in parsed.modifiers,
    )
