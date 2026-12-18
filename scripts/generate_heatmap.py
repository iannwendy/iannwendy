#!/usr/bin/env python3
"""Generate dark and light steel-blue GitHub contribution heatmap SVGs.

Replicates the exact geometry, typography, and steel-blue 6-tier palette of
Avinal's WakaTime coding activity heatmap, powered directly by the GitHub
GraphQL contributionCalendar API (stdlib-only, zero external dependencies).
"""

from __future__ import annotations

import datetime as dt
import html
import json
import math
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

GITHUB_GRAPHQL_URL = "https://api.github.com/graphql"

FONT_FAMILY = (
    '-apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, '
    'sans-serif, "Apple Color Emoji", "Segoe UI Emoji"'
)

THEMES: dict[str, dict[str, Any]] = {
    "dark": {
        "colors": [
            "#161b22",  # level 0 (no contributions)
            "#36526C",  # level 1
            "#527DA4",  # level 2
            "#8BAAC5",  # level 3
            "#B4C7D9",  # level 4
            "#EBEDF0",  # level 5 (peak)
        ],
        "text": "#e4e8ec",
        "outline": "#1b1f230f",
    },
    "light": {
        "colors": [
            "#ebedf0",  # level 0 (no contributions)
            "#C6D8E8",  # level 1
            "#8BAAC5",  # level 2
            "#527DA4",  # level 3
            "#36526C",  # level 4
            "#1B3147",  # level 5 (peak)
        ],
        "text": "#57606a",
        "outline": "#1b1f230f",
    },
}

QUERY = """
query($login: String!, $from: DateTime!, $to: DateTime!) {
  user(login: $login) {
    contributionsCollection(from: $from, to: $to) {
      contributionCalendar {
        totalContributions
        weeks {
          contributionDays {
            date
            weekday
            contributionCount
          }
        }
      }
    }
  }
}
"""


def fetch_contribution_weeks(username: str, token: str) -> list[list[dict[str, Any]]]:
    """Fetch the trailing 365-day contribution calendar via GitHub GraphQL."""
    today = dt.datetime.now(dt.timezone.utc).date()
    start_date = today - dt.timedelta(days=364)

    payload = json.dumps(
        {
            "query": QUERY,
            "variables": {
                "login": username,
                "from": f"{start_date.isoformat()}T00:00:00Z",
                "to": f"{today.isoformat()}T23:59:59Z",
            },
        }
    ).encode("utf-8")

    request = urllib.request.Request(
        GITHUB_GRAPHQL_URL,
        data=payload,
        headers={
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "iannwendy-profile-heatmap",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            body = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"GitHub GraphQL HTTP {exc.code}: {detail}") from exc

    if body.get("errors"):
        raise RuntimeError(f"GitHub GraphQL error: {body['errors']}")

    user_data = body.get("data", {}).get("user")
    if not user_data:
        raise RuntimeError(f"GitHub user '{username}' not found")

    raw_weeks = user_data["contributionsCollection"]["contributionCalendar"]["weeks"]
    # Keep at most 53 trailing columns so the grid fits exactly within 719px width.
    trimmed_weeks = raw_weeks[-53:]
    return [w["contributionDays"] for w in trimmed_weeks if w.get("contributionDays")]


def compute_thresholds(counts: list[int]) -> tuple[int, int, int, int]:
    """Compute 4 strictly increasing upper bounds separating active tiers 1..5."""
    nonzero = sorted(c for c in counts if c > 0)
    if not nonzero:
        return (1, 3, 6, 10)

    def percentile(pct: float) -> int:
        idx = min(len(nonzero) - 1, max(0, math.ceil(len(nonzero) * pct) - 1))
        return nonzero[idx]

    raw = [percentile(0.25), percentile(0.55), percentile(0.80), percentile(0.95)]
    thresholds: list[int] = []
    for i, val in enumerate(raw):
        minimum = 1 if i == 0 else thresholds[-1] + 1
        thresholds.append(max(minimum, val))
    return (thresholds[0], thresholds[1], thresholds[2], thresholds[3])


def level_for_count(count: int, thresholds: tuple[int, int, int, int]) -> int:
    if count <= 0:
        return 0
    t1, t2, t3, t4 = thresholds
    if count <= t1:
        return 1
    if count <= t2:
        return 2
    if count <= t3:
        return 3
    if count <= t4:
        return 4
    return 5


def format_date_label(iso_date: str) -> str:
    parsed = dt.date.fromisoformat(iso_date)
    return f"{parsed.strftime('%b')} {parsed.day}, {parsed.year}"


def format_day_tooltip(count: int, iso_date: str) -> str:
    date_label = format_date_label(iso_date)
    if count == 0:
        return f"No contributions on {date_label}"
    noun = "contribution" if count == 1 else "contributions"
    return f"{count} {noun} on {date_label}"


def compute_month_labels(weeks: list[list[dict[str, Any]]]) -> list[tuple[int, str]]:
    """Place 3-letter month headers aligned to each month's starting column."""
    labels: list[tuple[int, str]] = []
    last_col = -99

    for col, days in enumerate(weeks):
        first_of_month = None
        for day in days:
            parsed = dt.date.fromisoformat(day["date"])
            if parsed.day == 1:
                first_of_month = parsed
                break
        if first_of_month is not None:
            if col - last_col >= 2:
                labels.append((col, first_of_month.strftime("%b")))
                last_col = col

    # If the very first column is at least 3 columns ahead of the first labeled month,
    # include its leading month label so the left edge does not look bare.
    if weeks and labels and labels[0][0] >= 3:
        first_date = dt.date.fromisoformat(weeks[0][0]["date"])
        labels.insert(0, (0, first_date.strftime("%b")))

    return labels


def legend_titles(thresholds: tuple[int, int, int, int]) -> list[str]:
    t1, t2, t3, t4 = thresholds
    return [
        "0 contributions",
        f"1-{t1} contributions" if t1 > 1 else "1 contribution",
        f"{t1 + 1}-{t2} contributions" if t2 > t1 + 1 else f"{t2} contributions",
        f"{t2 + 1}-{t3} contributions" if t3 > t2 + 1 else f"{t3} contributions",
        f"{t3 + 1}-{t4} contributions" if t4 > t3 + 1 else f"{t4} contributions",
        f"{t4 + 1}+ contributions",
    ]


def render_svg(
    weeks: list[list[dict[str, Any]]],
    thresholds: tuple[int, int, int, int],
    theme_name: str,
) -> str:
    theme = THEMES[theme_name]
    colors: list[str] = theme["colors"]
    text_color: str = theme["text"]
    outline_color: str = theme["outline"]

    rect_style = (
        f"outline:1px solid {outline_color};"
        "outline-offset:-1px;"
        "shape-rendering:geometricPrecision;"
    )
    text_style = html.escape(f"font-size:12px;font-family:{FONT_FAMILY};", quote=True)

    rects: list[str] = []
    for col, days in enumerate(weeks):
        x = col * 13
        for day in days:
            weekday = int(day["weekday"])
            y = weekday * 13
            count = int(day["contributionCount"])
            level = level_for_count(count, thresholds)
            fill = colors[level]
            tooltip = html.escape(format_day_tooltip(count, day["date"]))
            rects.append(
                f'<rect width="10" height="10" rx="2" ry="2" fill="{fill}" '
                f'style="{rect_style}" x="{x}" y="{y}"><title>{tooltip}</title></rect>'
            )

    month_texts: list[str] = []
    for col, label in compute_month_labels(weeks):
        x = col * 13
        month_texts.append(
            f'<text x="{x}" y="14" fill="{text_color}" style="{text_style}">'
            f"{html.escape(label)}</text>"
        )

    day_texts = [
        f'<text fill="{text_color}" y="23" x="0" style="{text_style}">Mon</text>',
        f'<text fill="{text_color}" y="49" x="0" style="{text_style}">Wed</text>',
        f'<text fill="{text_color}" y="75" x="0" style="{text_style}">Fri</text>',
    ]

    l_titles = legend_titles(thresholds)
    legend_parts = [
        f'<text fill="{text_color}" y="0" x="0" style="{text_style}">Less</text>'
    ]
    for i, fill in enumerate(colors):
        lx = 30 + i * 14
        legend_parts.append(
            f'<rect y="-10" x="{lx}" width="10" height="10" rx="2" ry="2" '
            f'fill="{fill}" style="{rect_style}">'
            f"<title>{html.escape(l_titles[i])}</title></rect>"
        )
    legend_parts.append(
        f'<text fill="{text_color}" y="0" x="114" style="{text_style}">More</text>'
    )

    return (
        '<svg xmlns="http://www.w3.org/2000/svg" '
        'height="134" width="719" viewBox="0 0 719 134">'
        f'<g width="686" transform="translate(30, 21.0)">{"".join(rects)}</g>'
        f'<g transform="translate(30, 0)">{"".join(month_texts)}</g>'
        f'<g transform="translate(0, 21.0)">{"".join(day_texts)}</g>'
        f'<g transform="translate(569, 130.0)">{"".join(legend_parts)}</g>'
        "</svg>\n"
    )


def main() -> int:
    username = os.environ.get("GITHUB_USERNAME", "iannwendy").strip()
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    output_dir = Path(os.environ.get("OUTPUT_DIR", "assets"))

    if not token:
        print("Error: GITHUB_TOKEN environment variable is required.", file=sys.stderr)
        return 1

    weeks = fetch_contribution_weeks(username, token)
    counts = [int(day["contributionCount"]) for w in weeks for day in w]
    thresholds = compute_thresholds(counts)

    output_dir.mkdir(parents=True, exist_ok=True)
    for theme_name in ("dark", "light"):
        svg = render_svg(weeks, thresholds, theme_name)
        target = output_dir / f"heatmap-{theme_name}.svg"
        target.write_text(svg, encoding="utf-8")

    total = sum(counts)
    print(
        f"Generated dark & light heatmaps for @{username}: "
        f"{len(weeks)} weeks, {len(counts)} days, {total} contributions, "
        f"thresholds={thresholds}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
