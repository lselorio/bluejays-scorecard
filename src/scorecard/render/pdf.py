"""Print-ready 2-page HTML and landscape US Letter PDF exporter."""

from __future__ import annotations

from pathlib import Path

from scorecard.models.scorecard import Scorecard
from scorecard.render.svg import render_team_svg


def render_print_html(scorecard: Scorecard) -> str:
    """Render a self-contained 2-page print-ready HTML document (Visitor sheet + Home sheet)."""
    away_svg = render_team_svg(scorecard, side="away")
    home_svg = render_team_svg(scorecard, side="home")
    m = scorecard.metadata
    title = f"{m.away_team.team_id} @ {m.home_team.team_id} ({m.date.isoformat()}) — Scorecard"

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>{title}</title>
  <style>
    @page {{
      size: letter landscape;
      margin: 0;
    }}
    * {{
      box-sizing: border-box;
      margin: 0;
      padding: 0;
    }}
    html, body {{
      width: 11in;
      background: #ffffff;
    }}
    .sheet {{
      width: 11in;
      height: 8.5in;
      page-break-after: always;
      break-after: page;
      display: flex;
      align-items: center;
      justify-content: center;
      overflow: hidden;
    }}
    .sheet:last-child {{
      page-break-after: auto;
      break-after: auto;
    }}
    .sheet svg {{
      width: 11in;
      height: 8.5in;
      display: block;
    }}
  </style>
</head>
<body>
  <section class="sheet">{away_svg}</section>
  <section class="sheet">{home_svg}</section>
</body>
</html>
"""


def render_pdf_bytes(scorecard: Scorecard) -> bytes:
    """Render a 2-page landscape US Letter vector PDF (Visitor page 1, Home page 2)."""
    import weasyprint  # type: ignore[import-untyped]

    doc_html = render_print_html(scorecard)
    pdf_bytes: bytes = weasyprint.HTML(string=doc_html).write_pdf()
    return pdf_bytes


def export_scorecard_pdf(scorecard: Scorecard, output_path: Path) -> Path:
    """Write a 2-page landscape PDF scorecard to disk."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(render_pdf_bytes(scorecard))
    return output_path


def export_scorecard_html(scorecard: Scorecard, output_path: Path) -> Path:
    """Write a self-contained 2-page print-ready HTML scorecard to disk."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(render_print_html(scorecard), encoding="utf-8")
    return output_path


def export_scorecard_svg(scorecard: Scorecard, output_path: Path, side: str | None = None) -> list[Path]:
    """Write SVG scorecard sheet(s) to disk.

    If side is 'away' or 'home', writes a single SVG at output_path.
    If side is None, writes '<stem>_away.svg' and '<stem>_home.svg'.
    """
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if side in {"away", "home"}:
        output_path.write_text(render_team_svg(scorecard, side=side), encoding="utf-8")
        return [output_path]

    away_path = output_path.with_name(f"{output_path.stem}_away.svg")
    home_path = output_path.with_name(f"{output_path.stem}_home.svg")
    away_path.write_text(render_team_svg(scorecard, side="away"), encoding="utf-8")
    home_path.write_text(render_team_svg(scorecard, side="home"), encoding="utf-8")
    return [away_path, home_path]
