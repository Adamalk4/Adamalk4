#!/usr/bin/env python3
"""Fetch real GitHub contributions and render dark-baroque profile SVG cards."""

from __future__ import annotations

import datetime as dt
import html
import json
import os
import re
import sys
import urllib.request
from pathlib import Path

USERNAME = os.environ.get("GITHUB_USERNAME", "Adamalk4")
REPO_ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = REPO_ROOT / "assets"
SNAPSHOT_PATH = Path(__file__).resolve().parent / "metrics_snapshot.json"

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


def fetch_contributions_html(username: str, query: str = "") -> str:
    """Fetch public GitHub contribution calendar markup for username."""
    url = f"https://github.com/users/{username}/contributions"
    if query:
        url = f"{url}?{query}"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Adamalk4-Profile-Contribution-Renderer/2.0",
            "Accept": "text/html",
            "Cache-Control": "no-cache",
            "Pragma": "no-cache",
        },
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return resp.read().decode("utf-8", errors="replace")


def parse_contributions(markup: str) -> tuple[dict[dt.date, int], dict[dt.date, int], str]:
    """Extract (date -> level), (date -> exact count), and summary header from HTML."""
    # Map tooltip id -> exact numeric count
    tooltip_counts: dict[str, int] = {}
    for for_id, tip_text in re.findall(
        r'<tool-tip\b[^>]*?for="([^"]+)"[^>]*?>([^<]+)</tool-tip>', markup
    ):
        m_num = re.search(r"([\d,]+)\s+contributions?", tip_text, re.IGNORECASE)
        if m_num:
            tooltip_counts[for_id] = int(m_num.group(1).replace(",", ""))
        elif "no contributions" in tip_text.lower():
            tooltip_counts[for_id] = 0

    levels: dict[dt.date, int] = {}
    counts: dict[dt.date, int] = {}
    for td_tag in re.findall(r"<td\b[^>]*?ContributionCalendar-day[^>]*?>|<td\b[^>]*?data-date=\"\d{4}-\d{2}-\d{2}\"[^>]*?>", markup):
        m_date = re.search(r'data-date="(\d{4}-\d{2}-\d{2})"', td_tag)
        m_lvl = re.search(r'data-level="([0-4])"', td_tag)
        if not (m_date and m_lvl):
            continue
        d = dt.date.fromisoformat(m_date.group(1))
        lvl = int(m_lvl.group(1))
        levels[d] = lvl
        m_id = re.search(r'\bid="([^"]+)"', td_tag)
        if m_id and m_id.group(1) in tooltip_counts:
            counts[d] = tooltip_counts[m_id.group(1)]
        else:
            counts[d] = 0 if lvl == 0 else lvl

    if not levels:
        raise RuntimeError("No contribution cells found in GitHub response.")

    total_match = re.search(
        r"([\d,]+)\s+contributions?\s+in\s+(?:the\s+last\s+year|\d{4})",
        markup,
        re.IGNORECASE,
    )
    total_text = (
        f"{total_match.group(1)} contributions in the last year"
        if total_match
        else f"{sum(counts.values()):,} contributions in the last year"
    )
    return levels, counts, total_text


def fetch_all_time_counts(username: str, start_year: int, rolling_counts: dict[dt.date, int]) -> dict[dt.date, int]:
    """Merge yearly public calendars from start_year..today with rolling calendar."""
    merged = dict(rolling_counts)
    end_year = max(merged).year if merged else dt.date.today().year
    for yr in range(start_year, end_year + 1):
        try:
            markup = fetch_contributions_html(username, f"from={yr}-01-01&to={yr}-12-31")
            _, yr_counts, _ = parse_contributions(markup)
            for d, cnt in yr_counts.items():
                if cnt > merged.get(d, -1):
                    merged[d] = cnt
        except Exception:
            continue
    return merged


def compute_streaks(all_counts: dict[dt.date, int], today: dt.date) -> dict[str, object]:
    """Compute total contributions, current streak, and longest streak."""
    valid_days = sorted((d, c) for d, c in all_counts.items() if d <= today)
    total = sum(c for _, c in valid_days)

    longest = 0
    longest_start: dt.date | None = None
    longest_end: dt.date | None = None
    run = 0
    run_start: dt.date | None = None
    prev_day: dt.date | None = None

    for d, c in valid_days:
        if c > 0:
            if prev_day is not None and (d - prev_day).days == 1 and run > 0:
                run += 1
            else:
                run = 1
                run_start = d
            if run >= longest:
                longest = run
                longest_start = run_start
                longest_end = d
        else:
            run = 0
            run_start = None
        prev_day = d

    # Current streak: allow today to be 0 if yesterday > 0
    cur_end = today
    if all_counts.get(today, 0) == 0 and all_counts.get(today - dt.timedelta(days=1), 0) > 0:
        cur_end = today - dt.timedelta(days=1)

    cur_streak = 0
    cur_start = cur_end
    probe = cur_end
    while all_counts.get(probe, 0) > 0:
        cur_streak += 1
        cur_start = probe
        probe -= dt.timedelta(days=1)

    return {
        "total": total,
        "current": cur_streak,
        "current_start": cur_start if cur_streak > 0 else None,
        "current_end": cur_end if cur_streak > 0 else None,
        "longest": longest,
        "longest_start": longest_start,
        "longest_end": longest_end,
    }


def fmt_short_date(d: dt.date | None, include_year: bool = False) -> str:
    if d is None:
        return "—"
    if include_year:
        return d.strftime("%b %-d, %Y")
    return d.strftime("%b %-d")


def compute_rank(commits_last_year: int, prs: int, issues: int, stars: int) -> tuple[str, float]:
    """Return a clean rank letter and ring fill percentage (0..1)."""
    score = commits_last_year * 0.65 + prs * 18 + issues * 8 + stars * 25
    if score >= 1400:
        return "A+", 0.90
    if score >= 800:
        return "A", 0.82
    if score >= 400:
        return "A-", 0.74
    if score >= 200:
        return "B+", 0.66
    return "B", 0.56


def build_contribution_grid_svg(username: str, days: dict[dt.date, int], counts: dict[dt.date, int], total_text: str) -> str:
    """Render the dark-obsidian card with real green GitHub contribution squares."""
    min_date = min(days)
    max_date = max(days)

    start_sunday = min_date - dt.timedelta(days=(min_date.weekday() + 1) % 7)
    end_saturday = max_date + dt.timedelta(days=(5 - max_date.weekday()) % 7)

    weeks: list[list[dt.date]] = []
    cur = start_sunday
    while cur <= end_saturday:
        weeks.append([cur + dt.timedelta(days=offset) for offset in range(7)])
        cur += dt.timedelta(days=7)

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
            cnt = counts.get(d, 0)
            y = GRID_TOP + row_idx * STEP
            color = LEVEL_COLORS[level]
            stroke = ' stroke="#262c34" stroke-width="0.6"' if level == 0 else ""
            label = f"{cnt} contribution{'s' if cnt != 1 else ''}" if cnt > 0 else "No contributions"
            rects.append(
                f'<rect x="{x}" y="{y}" width="{CELL_SIZE}" height="{CELL_SIZE}" '
                f'rx="2" fill="{color}"{stroke}>'
                f"<title>{d.isoformat()}: {label}</title></rect>"
            )

    day_labels = [(1, "Mon"), (3, "Wed"), (5, "Fri")]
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

  <circle cx="24" cy="24" r="4" fill="#39d353" />
  <text x="36" y="28" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="12" font-weight="700" letter-spacing="1.1" fill="#f2e6e8">
    CONTRIBUTION GRAPH · @{safe_user}
  </text>
  <text x="{width - 20}" y="28" text-anchor="end" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="11" fill="#39d353">
    {safe_total}
  </text>

  <g>
    {chr(10).join("    " + m for m in month_labels)}
  </g>

  <g>
    {day_label_svg}
  </g>

  <g shape-rendering="crispEdges">
    {chr(10).join("    " + r for r in rects)}
  </g>

  <g font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="10" fill="#8f7277">
    <text x="{grid_x_offset}" y="{legend_y}">Source: github.com/users/{safe_user}/contributions</text>
    <text x="{legend_x}" y="{legend_y}">Less</text>
    {legend_cells}
    <text x="{legend_x + 34 + 5 * STEP}" y="{legend_y}">More</text>
  </g>
</svg>
"""


def build_activity_graph_svg(username: str, all_counts: dict[dt.date, int], today: dt.date) -> str:
    """Render a crisp 31-day rolling activity line graph from real daily counts."""
    window_days = [today - dt.timedelta(days=offset) for offset in range(30, -1, -1)]
    values = [all_counts.get(d, 0) for d in window_days]

    width = 860
    height = 246
    pad_l, pad_r, pad_t, pad_b = 54, 28, 56, 44
    plot_w = width - pad_l - pad_r
    plot_h = height - pad_t - pad_b

    max_val = max(values) if values else 1
    y_max = max(4, ((max_val + 3) // 4) * 4)

    pts: list[tuple[float, float, dt.date, int]] = []
    for idx, (d, v) in enumerate(zip(window_days, values)):
        x = pad_l + (idx * plot_w / max(1, len(window_days) - 1))
        y = pad_t + plot_h - (v / y_max) * plot_h
        pts.append((x, y, d, v))

    # Build smooth cubic path
    path_parts = [f"M {pts[0][0]:.1f},{pts[0][1]:.1f}"]
    for i in range(1, len(pts)):
        x0, y0 = pts[i - 1][0], pts[i - 1][1]
        x1, y1 = pts[i][0], pts[i][1]
        cx = (x0 + x1) / 2
        path_parts.append(f"C {cx:.1f},{y0:.1f} {cx:.1f},{y1:.1f} {x1:.1f},{y1:.1f}")
    line_path = " ".join(path_parts)
    area_path = f"{line_path} L {pts[-1][0]:.1f},{pad_t + plot_h:.1f} L {pts[0][0]:.1f},{pad_t + plot_h:.1f} Z"

    # Y gridlines (5 steps)
    grid_lines: list[str] = []
    for step_idx in range(5):
        val = int(round(y_max * step_idx / 4))
        y = pad_t + plot_h - (val / y_max) * plot_h
        grid_lines.append(
            f'<line x1="{pad_l}" y1="{y:.1f}" x2="{width - pad_r}" y2="{y:.1f}" stroke="#261015" stroke-width="1" />'
            f'<text x="{pad_l - 10}" y="{y + 3.5:.1f}" text-anchor="end" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="10" fill="#8f7277">{val}</text>'
        )

    # X labels every 3 days + last day
    x_labels: list[str] = []
    for idx, (x, _, d, _) in enumerate(pts):
        if idx % 3 == 0 or idx == len(pts) - 1:
            x_labels.append(
                f'<text x="{x:.1f}" y="{pad_t + plot_h + 20}" text-anchor="middle" '
                f'font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" '
                f'font-size="10" fill="#9c8085">{d.strftime("%-d %b") if idx in (0, len(pts)-1) or d.day == 1 else d.strftime("%-d")}</text>'
            )

    # Dots
    dots: list[str] = []
    for x, y, d, v in pts:
        fill = "#ff4d6d" if v > 0 else "#3b1219"
        dots.append(
            f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3.4" fill="{fill}" stroke="#080506" stroke-width="1.5">'
            f"<title>{d.isoformat()}: {v} contributions</title></circle>"
        )

    total_31d = sum(values)
    safe_user = html.escape(username)

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-label="{safe_user} 31-day rolling GitHub activity curve ({total_31d} contributions)">
  <defs>
    <linearGradient id="actBg" x1="0" y1="0" x2="{width}" y2="{height}" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#080506" />
      <stop offset="100%" stop-color="#13080b" />
    </linearGradient>
    <linearGradient id="actFill" x1="0" y1="{pad_t}" x2="0" y2="{pad_t + plot_h}" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#e63946" stop-opacity="0.36" />
      <stop offset="100%" stop-color="#e63946" stop-opacity="0.02" />
    </linearGradient>
  </defs>

  <rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="8" fill="url(#actBg)" stroke="#3b1219" stroke-width="1" />

  <circle cx="24" cy="24" r="4" fill="#ff4d6d" />
  <text x="36" y="28" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="12" font-weight="700" letter-spacing="1.1" fill="#f2e6e8">
    ROLLING 31-DAY ACTIVITY · @{safe_user}
  </text>
  <text x="{width - 24}" y="28" text-anchor="end" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="11" fill="#ff4d6d">
    {total_31d} contributions · {window_days[0].strftime("%b %-d")} – {window_days[-1].strftime("%b %-d, %Y")}
  </text>

  <g>
    {chr(10).join("    " + g for g in grid_lines)}
  </g>

  <path d="{area_path}" fill="url(#actFill)" />
  <path d="{line_path}" fill="none" stroke="#e63946" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" />

  <g>
    {chr(10).join("    " + dot for dot in dots)}
  </g>

  <g>
    {chr(10).join("    " + xl for xl in x_labels)}
  </g>
</svg>
"""


def build_github_stats_svg(snapshot: dict[str, object], commits_last_year: int, total_all_time: int) -> str:
    """Render matching dark-baroque GitHub Statistics SVG card."""
    width = 425
    height = 195
    name = html.escape(str(snapshot.get("display_name", "Adam Alkhatiri")))
    stars = int(snapshot.get("stars", 0))
    prs = int(snapshot.get("prs", 0))
    issues = int(snapshot.get("issues", 0))
    repos = int(snapshot.get("repos_total", 0))

    rank, pct = compute_rank(commits_last_year, prs, issues, stars)
    radius = 38
    circ = 2 * 3.14159265 * radius
    dash_offset = circ * (1 - pct)

    rows = [
        ("Total Commits (last year):", f"{commits_last_year:,}"),
        ("Total Contributions:", f"{total_all_time:,}"),
        ("Total PRs:", f"{prs:,}"),
        ("Total Issues:", f"{issues:,}"),
        ("Repositories:", f"{repos:,}"),
    ]

    row_svg: list[str] = []
    for idx, (label, val) in enumerate(rows):
        y = 66 + idx * 25
        row_svg.append(
            f'<circle cx="28" cy="{y - 4}" r="3" fill="#e63946" />'
            f'<text x="40" y="{y}" font-family="-apple-system, BlinkMacSystemFont, Segoe UI, Helvetica, Arial, sans-serif" font-size="13" font-weight="600" fill="#e8dcde">{html.escape(label)}</text>'
            f'<text x="275" y="{y}" text-anchor="end" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="13" font-weight="700" fill="#f5ecee">{html.escape(val)}</text>'
        )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-label="{name} GitHub Statistics">
  <defs>
    <linearGradient id="statsBg" x1="0" y1="0" x2="{width}" y2="{height}" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#080506" />
      <stop offset="100%" stop-color="#13080b" />
    </linearGradient>
  </defs>

  <rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="8" fill="url(#statsBg)" stroke="#3b1219" stroke-width="1" />

  <text x="24" y="34" font-family="-apple-system, BlinkMacSystemFont, Segoe UI, Helvetica, Arial, sans-serif" font-size="16" font-weight="700" fill="#ff4d6d">
    {name}&#39;s GitHub Stats
  </text>

  <g>
    {chr(10).join("    " + r for r in row_svg)}
  </g>

  <g transform="translate(352, 108)">
    <circle cx="0" cy="0" r="{radius}" fill="none" stroke="#2e1015" stroke-width="6" />
    <circle cx="0" cy="0" r="{radius}" fill="none" stroke="#e63946" stroke-width="6" stroke-linecap="round"
            stroke-dasharray="{circ:.2f}" stroke-dashoffset="{dash_offset:.2f}" transform="rotate(-90)" />
    <text x="0" y="7" text-anchor="middle" font-family="-apple-system, BlinkMacSystemFont, Segoe UI, Helvetica, Arial, sans-serif" font-size="22" font-weight="800" fill="#f5ecee">{rank}</text>
  </g>
</svg>
"""


def build_streak_svg(username: str, streaks: dict[str, object], created_date: dt.date) -> str:
    """Render matching dark-baroque GitHub Streak Stats SVG card."""
    width = 425
    height = 195
    total = int(streaks["total"])
    current = int(streaks["current"])
    longest = int(streaks["longest"])

    created_str = f"{fmt_short_date(created_date, include_year=True)} - Present"
    cur_start = streaks["current_start"]
    cur_end = streaks["current_end"]
    if isinstance(cur_start, dt.date) and isinstance(cur_end, dt.date):
        cur_range = f"{fmt_short_date(cur_start)} - {fmt_short_date(cur_end)}"
    else:
        cur_range = "No active streak"

    long_start = streaks["longest_start"]
    long_end = streaks["longest_end"]
    if isinstance(long_start, dt.date) and isinstance(long_end, dt.date):
        same_yr = long_start.year == long_end.year
        long_range = f"{fmt_short_date(long_start, include_year=not same_yr)} - {fmt_short_date(long_end, include_year=not same_yr)}"
    else:
        long_range = "—"

    safe_user = html.escape(username)

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-label="{safe_user} GitHub Streak Stats">
  <defs>
    <linearGradient id="streakBg" x1="0" y1="0" x2="{width}" y2="{height}" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#080506" />
      <stop offset="100%" stop-color="#13080b" />
    </linearGradient>
  </defs>

  <rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="8" fill="url(#streakBg)" stroke="#3b1219" stroke-width="1" />

  <!-- Column dividers -->
  <line x1="142" y1="28" x2="142" y2="168" stroke="#2e1015" stroke-width="1" />
  <line x1="283" y1="28" x2="283" y2="168" stroke="#2e1015" stroke-width="1" />

  <!-- Total Contributions -->
  <g text-anchor="middle" font-family="-apple-system, BlinkMacSystemFont, Segoe UI, Helvetica, Arial, sans-serif">
    <text x="71" y="76" font-size="26" font-weight="800" fill="#e8dcde">{total:,}</text>
    <text x="71" y="108" font-size="12" font-weight="600" fill="#b89a9f">Total Contributions</text>
    <text x="71" y="132" font-size="10.5" fill="#8f7277">{html.escape(created_str)}</text>
  </g>

  <!-- Current Streak -->
  <g text-anchor="middle" font-family="-apple-system, BlinkMacSystemFont, Segoe UI, Helvetica, Arial, sans-serif">
    <circle cx="212.5" cy="70" r="36" fill="none" stroke="#e63946" stroke-width="4.5" />
    <circle cx="212.5" cy="34" r="10" fill="#0d0608" />
    <path d="M212.5 24.5 C215.5 29 218 31.8 218 35.2 C218 38.4 215.6 40.6 212.5 40.6 C209.4 40.6 207 38.4 207 35.2 C207 33.4 207.8 31.6 209.1 30.1 C209.2 31.6 210 32.5 210.8 32.8 C210.4 30.2 211.2 27.3 212.5 24.5 Z" fill="#ff4d6d" />
    <text x="212.5" y="79" font-size="27" font-weight="800" fill="#f5ecee">{current}</text>
    <text x="212.5" y="132" font-size="12.5" font-weight="700" fill="#ff4d6d">Current Streak</text>
    <text x="212.5" y="154" font-size="10.5" fill="#8f7277">{html.escape(cur_range)}</text>
  </g>

  <!-- Longest Streak -->
  <g text-anchor="middle" font-family="-apple-system, BlinkMacSystemFont, Segoe UI, Helvetica, Arial, sans-serif">
    <text x="354" y="76" font-size="26" font-weight="800" fill="#e8dcde">{longest}</text>
    <text x="354" y="108" font-size="12" font-weight="600" fill="#b89a9f">Longest Streak</text>
    <text x="354" y="132" font-size="10.5" fill="#8f7277">{html.escape(long_range)}</text>
  </g>
</svg>
"""


def build_top_langs_svg(snapshot: dict[str, object]) -> str:
    """Render matching dark-baroque Most Used Languages SVG card."""
    width = 430
    langs = list(snapshot.get("top_languages", []))[:8]
    rows = (len(langs) + 1) // 2
    height = 96 + rows * 22

    bar_x = 24
    bar_y = 52
    bar_w = width - 48
    bar_h = 9

    total_pct = sum(float(l["percent"]) for l in langs) or 100.0
    bar_segments: list[str] = []
    cur_x = float(bar_x)
    for item in langs:
        seg_w = (float(item["percent"]) / total_pct) * bar_w
        bar_segments.append(
            f'<rect x="{cur_x:.2f}" y="{bar_y}" width="{seg_w:.2f}" height="{bar_h}" fill="{html.escape(str(item["color"]))}" />'
        )
        cur_x += seg_w

    legend_items: list[str] = []
    for idx, item in enumerate(langs):
        col = idx % 2
        row = idx // 2
        x = 24 + col * 198
        y = 84 + row * 22
        legend_items.append(
            f'<circle cx="{x + 5}" cy="{y - 4}" r="4.5" fill="{html.escape(str(item["color"]))}" />'
            f'<text x="{x + 16}" y="{y}" font-family="-apple-system, BlinkMacSystemFont, Segoe UI, Helvetica, Arial, sans-serif" font-size="12" fill="#e8dcde">'
            f'{html.escape(str(item["name"]))} <tspan fill="#9c8085" font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace" font-size="11">{float(item["percent"]):.2f}%</tspan></text>'
        )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-label="Most Used Languages">
  <defs>
    <linearGradient id="langsBg" x1="0" y1="0" x2="{width}" y2="{height}" gradientUnits="userSpaceOnUse">
      <stop offset="0%" stop-color="#080506" />
      <stop offset="100%" stop-color="#13080b" />
    </linearGradient>
    <clipPath id="langBarClip">
      <rect x="{bar_x}" y="{bar_y}" width="{bar_w}" height="{bar_h}" rx="4.5" />
    </clipPath>
  </defs>

  <rect x="0.5" y="0.5" width="{width - 1}" height="{height - 1}" rx="8" fill="url(#langsBg)" stroke="#3b1219" stroke-width="1" />

  <text x="24" y="34" font-family="-apple-system, BlinkMacSystemFont, Segoe UI, Helvetica, Arial, sans-serif" font-size="16" font-weight="700" fill="#ff4d6d">
    Most Used Languages
  </text>

  <g clip-path="url(#langBarClip)">
    {chr(10).join("    " + seg for seg in bar_segments)}
  </g>

  <g>
    {chr(10).join("    " + li for li in legend_items)}
  </g>
</svg>
"""


def main() -> int:
    snapshot = json.loads(SNAPSHOT_PATH.read_text(encoding="utf-8"))
    created_date = dt.date.fromisoformat(str(snapshot.get("account_created", "2025-09-07")))

    rolling_markup = fetch_contributions_html(USERNAME)
    rolling_levels, rolling_counts, total_text = parse_contributions(rolling_markup)
    today = max(rolling_levels)

    all_counts = fetch_all_time_counts(USERNAME, created_date.year, rolling_counts)
    streaks = compute_streaks(all_counts, today)
    last_year_total = sum(rolling_counts.values())

    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    (ASSETS_DIR / "contribution-grid.svg").write_text(
        build_contribution_grid_svg(USERNAME, rolling_levels, rolling_counts, total_text),
        encoding="utf-8",
    )
    (ASSETS_DIR / "activity-graph.svg").write_text(
        build_activity_graph_svg(USERNAME, all_counts, today),
        encoding="utf-8",
    )
    (ASSETS_DIR / "github-streak.svg").write_text(
        build_streak_svg(USERNAME, streaks, created_date),
        encoding="utf-8",
    )
    (ASSETS_DIR / "github-stats.svg").write_text(
        build_github_stats_svg(snapshot, last_year_total, int(streaks["total"])),
        encoding="utf-8",
    )
    (ASSETS_DIR / "top-langs.svg").write_text(
        build_top_langs_svg(snapshot),
        encoding="utf-8",
    )

    print(
        f"Rendered 5 SVGs in {ASSETS_DIR} | last_year={last_year_total} | "
        f"all_time={streaks['total']} | current_streak={streaks['current']} | longest_streak={streaks['longest']}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
