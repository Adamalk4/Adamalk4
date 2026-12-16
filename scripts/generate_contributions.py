#!/usr/bin/env python3
"""Fetch real public GitHub contributions and render a dark-themed green SVG calendar."""

from __future__ import annotations

import datetime as dt
import html
import os
import re
import sys
import urllib.request
from pathlib import Path

USERNAME = os.environ.get("GITHUB_USERNAME", "Adamalk4")
OUTPUT_PATH = Path(__file__).resolve().parent.parent / "assets" / "contribution-grid.svg"

LEVEL_COLORS = {
    0: "#161b22",
    1: "#0e4429",
    2: "#006d32",
    3: "#26a641",
    4: "#39d353",
}

CELL_SIZE = 11
CELL_GAP = 4
STEP = CELL_SIZE + CELL_GAP
GRID_LEFT = 46
GRID_TOP = 54


def fetch_contributions_html(username: str) -> str:
    """Fetch public GitHub contribution calendar markup for username."""
    url = f"https://github.com/users/{username}/contributions"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Adamalk4-Profile-Contribution-Renderer/1.0",
            "Accept": "text/html",
            "Cache-Control": "no-cache",
            "Pragma": "no-cache",
        },
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return resp.read().decode("utf-8", errors="replace")


def parse_contributions(markup: str) -> tuple[dict[dt.date, int], str]:
    """Extract (date -> level) mapping and total count summary from GitHub HTML."""
    day_pattern = re.compile(
        r'<td\b[^>]*?data-date="(\d{4}-\d{2}-\d{2})"[^>]*?data-level="([0-4])"[^>]*?>'
        r'|<td\b[^>]*?data-level="([0-4])"[^>]*?data-date="(\d{4}-\d{2}-\d{2})"[^>]*?>'
    )
    days: dict[dt.date, int] = {}
    for match in day_pattern.finditer(markup):
        if match.group(1) and match.group(2):
            date_str, level_str = match.group(1), match.group(2)
        else:
            level_str, date_str = match.group(3), match.group(4)
        days[dt.date.fromisoformat(date_str)] = int(level_str)

    if not days:
        raise RuntimeError("No contribution cells found in GitHub response.")

    total_match = re.search(
        r"([\d,]+)\s+contributions?\s+in\s+the\s+last\s+year",
        markup,
        re.IGNORECASE,
    )
    total_text = (
        f"{total_match.group(1)} contributions in the last year"
        if total_match
        else "Recent public contributions"
    )
    return days, total_text


def build_svg(username: str, days: dict[dt.date, int], total_text: str) -> str:
    """Render the dark-obsidian card with green GitHub contribution squares."""
    min_date = min(days)
    max_date = max(days)

    # Align start to Sunday (weekday(): Monday=0 .. Sunday=6 -> (weekday + 1) % 7)
    start_sunday = min_date - dt.timedelta(days=(min_date.weekday() + 1) % 7)
    end_saturday = max_date + dt.timedelta(days=(5 - max_date.weekday()) % 7)

    weeks: list[list[dt.date]] = []
    cur = start_sunday
    while cur <= end_saturday:
        weeks.append([cur + dt.timedelta(days=offset) for offset in range(7)])
        cur += dt.timedelta(days=7)

    # Keep up to the most recent 53 weeks so width always fits neatly inside 860px
    if len(weeks) > 53:
        weeks = weeks[-53:]

    width = 860
    height = 192
    grid_pixel_width = len(weeks) * STEP - CELL_GAP
    grid_x_offset = max(GRID_LEFT, (width - grid_pixel_width + 26) // 2)

    rects: list[str] = []
    month_labels: list[str] = []
    last_month: int | None = None

    for col_idx, week in enumerate(weeks):
        x = grid_x_offset + col_idx * STEP
        # Place month label at the first column containing the 1st of a month or first column
        for d in week:
            if d in days and (d.day == 1 or (col_idx == 0 and last_month is None)):
                if d.month != last_month:
                    if col_idx > 0 or d.day <= 7:
                        month_labels.append(
                            f'<text x="{x}" y="{GRID_TOP - 8}" '
                            f'font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" '
                            f'font-size="10" fill="#9c8085">{d.strftime("%b")}</text>'
                        )
                        last_month = d.month
                break

        for row_idx, d in enumerate(week):
            if d not in days:
                continue
            level = days[d]
            y = GRID_TOP + row_idx * STEP
            color = LEVEL_COLORS[level]
            stroke = ' stroke="#262c34" stroke-width="0.6"' if level == 0 else ""
            rects.append(
                f'<rect x="{x}" y="{y}" width="{CELL_SIZE}" height="{CELL_SIZE}" '
                f'rx="2" fill="{color}"{stroke}>'
                f"<title>{d.isoformat()}: level {level}</title></rect>"
            )

    day_labels = [
        (1, "Mon"),
        (3, "Wed"),
        (5, "Fri"),
    ]
    day_label_svg = "\n    ".join(
        f'<text x="{grid_x_offset - 10}" y="{GRID_TOP + row * STEP + 9}" '
        f'text-anchor="end" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" '
        f'font-size="10" fill="#8f7277">{label}</text>'
        for row, label in day_labels
    )

    legend_x = grid_x_offset + grid_pixel_width - (5 * STEP) - 62
    legend_y = GRID_TOP + 7 * STEP + 12
    legend_cells = "\n    ".join(
        f'<rect x="{legend_x + 32 + idx * STEP}" y="{legend_y - 9}" '
        f'width="{CELL_SIZE}" height="{CELL_SIZE}" rx="2" fill="{LEVEL_COLORS[idx]}"'
        + (' stroke="#262c34" stroke-width="0.6"' if idx == 0 else "")
        + " />"
        for idx in range(5)
    )

    safe_user = html.escape(username)
    safe_total = html.escape(total_text)

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-label="Real GitHub contribution calendar for {safe_user}: {safe_total}">
  <defs>
    <linearGradient id="contribBg" x1="0" y1="0" x2="{width}" y2="{height}" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#080506" />
      <stop offset="100%" stop-color="#13080b" />
    </linearGradient>
  </defs>

  <rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="8" fill="#080506" />
  <rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="8" fill="url(#contribBg)" stroke="#3b1219" stroke-width="1" />

  <!-- Header -->
  <circle cx="24" cy="24" r="4" fill="#39d353" />
  <text x="36" y="28" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="12" font-weight="700" letter-spacing="1.1" fill="#f2e6e8">
    CONTRIBUTION GRAPH · @{safe_user}
  </text>
  <text x="{width - 20}" y="28" text-anchor="end" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="11" fill="#39d353">
    {safe_total}
  </text>

  <!-- Month Labels -->
  <g>
    {chr(10).join("    " + m for m in month_labels)}
  </g>

  <!-- Weekday Labels -->
  <g>
    {day_label_svg}
  </g>

  <!-- Real Contribution Cells -->
  <g shape-rendering="crispEdges">
    {chr(10).join("    " + r for r in rects)}
  </g>

  <!-- Legend -->
  <g font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="10" fill="#8f7277">
    <text x="{grid_x_offset}" y="{legend_y}">Source: github.com/users/{safe_user}/contributions</text>
    <text x="{legend_x}" y="{legend_y}">Less</text>
    {legend_cells}
    <text x="{legend_x + 34 + 5 * STEP}" y="{legend_y}">More</text>
  </g>
</svg>
"""


def main() -> int:
    markup = fetch_contributions_html(USERNAME)
    days, total_text = parse_contributions(markup)
    svg = build_svg(USERNAME, days, total_text)
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(svg, encoding="utf-8")
    print(f"Wrote {OUTPUT_PATH} ({len(days)} days, '{total_text}')")
    return 0


if __name__ == "__main__":
    sys.exit(main())
