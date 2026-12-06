#!/usr/bin/env python3
"""Fetch live GitHub metrics, top repos, and 30-day activity to render monochrome B&W HUD SVGs."""

from __future__ import annotations

import datetime as dt
import html
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

USERNAME = os.environ.get("GITHUB_USERNAME", "tobidt912").strip()
TOKEN = os.environ.get("GITHUB_TOKEN", "").strip()
FORCE_UPDATE = os.environ.get("FORCE_UPDATE", "0").strip() == "1"

ROOT_DIR = Path(__file__).resolve().parent.parent
ASSETS_DIR = ROOT_DIR / "assets"
TELEMETRY_PATH = ASSETS_DIR / "telemetry-noir.svg"
ACTIVITY_PATH = ASSETS_DIR / "activity-noir.svg"
README_PATH = ROOT_DIR / "README.md"

METRICS_RE = re.compile(r"<!--\s*metrics:(\{.*?\})\s*-->")
REPOS_BLOCK_RE = re.compile(
    r"(<!--\s*REPOS:START\s*-->).*?(<!--\s*REPOS:END\s*-->)",
    flags=re.DOTALL,
)

LANG_PALETTE = [
    "#FFFFFF",
    "#C8CDD6",
    "#8E96A4",
    "#5E6573",
    "#404652",
    "#2A2E37",
]

REPO_ACCENTS = ["#FFFFFF", "#D4D8E0", "#B8C0CC", "#9CA3AF"]


def github_get(url: str) -> object:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": f"{USERNAME}-profile-telemetry",
    }
    if TOKEN:
        headers["Authorization"] = f"Bearer {TOKEN}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_all_repos(username: str) -> list[dict]:
    repos: list[dict] = []
    page = 1
    while True:
        url = (
            f"https://api.github.com/users/{username}/repos"
            f"?per_page=100&type=owner&sort=updated&page={page}"
        )
        batch = github_get(url)
        if not isinstance(batch, list) or not batch:
            break
        repos.extend(batch)
        if len(batch) < 100:
            break
        page += 1
    return repos


def collect_languages(repos: list[dict]) -> list[tuple[str, float]]:
    byte_totals: dict[str, int] = {}
    rate_limited = False

    for repo in repos[:40]:
        if repo.get("fork"):
            continue
        lang_url = repo.get("languages_url")
        if lang_url and not rate_limited:
            try:
                lang_map = github_get(lang_url)
                if isinstance(lang_map, dict):
                    for lang, count in lang_map.items():
                        byte_totals[lang] = byte_totals.get(lang, 0) + int(count)
                    continue
            except urllib.error.HTTPError as exc:
                if exc.code in (403, 429):
                    rate_limited = True
            except urllib.error.URLError:
                pass

        primary = repo.get("language")
        if primary:
            byte_totals[primary] = byte_totals.get(primary, 0) + 1

    if not byte_totals:
        return [("Dart", 49.0), ("JavaScript", 38.0), ("HTML", 9.0), ("CSS", 4.0)]

    sorted_langs = sorted(byte_totals.items(), key=lambda kv: kv[1], reverse=True)[:5]
    shown_total = sum(v for _, v in sorted_langs) or 1
    return [(lang, round((val / shown_total) * 100.0, 1)) for lang, val in sorted_langs]


def fetch_activity_30d(username: str) -> list[tuple[str, int]]:
    """Parse real daily contribution counts for the last 30 days from GitHub calendar HTML."""
    try:
        req = urllib.request.Request(
            f"https://github.com/users/{username}/contributions",
            headers={"User-Agent": "Mozilla/5.0"},
        )
        raw_html = urllib.request.urlopen(req, timeout=20).read().decode("utf-8", errors="ignore")
        tds = re.findall(
            r'data-date="(\d{4}-\d{2}-\d{2})"[^>]*id="(contribution-day-component-\d+-\d+)"',
            raw_html,
        )
        if not tds:
            tds = [
                (d, cid)
                for cid, d in re.findall(
                    r'id="(contribution-day-component-\d+-\d+)"[^>]*data-date="(\d{4}-\d{2}-\d{2})"',
                    raw_html,
                )
            ]
        tips = dict(
            re.findall(
                r'for="(contribution-day-component-\d+-\d+)"[^>]*>([^<]+)</tool-tip>',
                raw_html,
            )
        )
        daily: list[tuple[str, int]] = []
        for date_str, cid in sorted(tds, key=lambda x: x[0])[-30:]:
            tip = tips.get(cid, "")
            m = re.match(r"\s*(\d+)\s+contribution", tip)
            count = int(m.group(1)) if m else 0
            daily.append((date_str, count))
        if daily:
            return daily
    except Exception as exc:
        print(f"Activity calendar fetch fallback: {exc}")

    today = dt.datetime.now(dt.timezone.utc).date()
    return [((today - dt.timedelta(days=29 - i)).isoformat(), 0) for i in range(30)]


def build_telemetry_svg(
    stars: int,
    followers: int,
    flagship_repos: int,
    forks: int,
    languages: list[tuple[str, float]],
    synced_utc: str,
    metrics_sig: str,
) -> str:
    bar_x = 30.0
    bar_y = 274.0
    bar_w = 596.0
    bar_h = 8.0
    gap = 4.0

    pct_sum = sum(p for _, p in languages) or 100.0
    usable_w = bar_w - gap * max(len(languages) - 1, 0)
    min_seg_w = 20.0

    raw_widths = [max(min_seg_w, (pct / pct_sum) * usable_w) for _, pct in languages]
    scale = usable_w / sum(raw_widths) if raw_widths else 1.0
    seg_widths = [w * scale for w in raw_widths]

    bar_segments: list[str] = []
    legend_items: list[str] = []
    cursor_x = bar_x

    # Distribute legend items evenly across bar_w according to each label's width
    est_widths = [18.0 + len(lang) * 6.0 + 30.0 for lang, _ in languages]
    total_est = sum(est_widths)
    extra_gap = max(10.0, (bar_w - total_est) / max(len(languages) - 1, 1)) if len(languages) > 1 else 0.0
    lx = bar_x

    for idx, (lang, pct) in enumerate(languages):
        color = LANG_PALETTE[idx % len(LANG_PALETTE)]
        seg_w = seg_widths[idx]
        if idx == len(languages) - 1:
            seg_w = max(min_seg_w * 0.8, (bar_x + bar_w) - cursor_x)

        bar_segments.append(
            f'<rect x="{cursor_x:.1f}" y="{bar_y:.1f}" width="{seg_w:.1f}" '
            f'height="{bar_h:.1f}" rx="4" fill="{color}"/>'
        )
        cursor_x += seg_w + gap

        safe_lang = html.escape(lang)
        pct_label = f"{round(pct)}%"
        legend_items.append(
            f'<g transform="translate({lx:.1f}, 304)">'
            f'<circle cx="4" cy="-3.5" r="3.4" fill="{color}"/>'
            f'<text x="13" y="0" class="lang-name">{safe_lang}</text>'
            f'<text x="13" y="0" dx="{len(lang) * 6.0 + 7:.1f}" class="lang-pct">{pct_label}</text>'
            f"</g>"
        )
        lx += est_widths[idx] + extra_gap

    cards = [
        (30, 66, "TOTAL STARS", str(stars), "ACROSS PUBLIC REPOS", "#FFFFFF"),
        (336, 66, "FOLLOWERS", str(followers), "VERIFIED DEVELOPERS", "#D4D8E0"),
        (30, 168, "FLAGSHIP REPOS", str(flagship_repos), "PUBLIC PROJECTS", "#B8C0CC"),
        (336, 168, "COMMUNITY FORKS", str(forks), "ACTIVE ADOPTION", "#9CA3AF"),
    ]

    card_w = 290
    card_h = 88
    card_blocks: list[str] = []
    for cx, cy, label, value, sub, accent in cards:
        card_blocks.append(
            f"""    <g transform="translate({cx}, {cy})">
      <rect x="0" y="0" width="{card_w}" height="{card_h}" rx="10" fill="url(#kpiFill)" stroke="#FFFFFF" stroke-opacity="0.16" stroke-width="1"/>
      <rect x="14" y="0" width="{card_w - 28}" height="2.4" rx="1.2" fill="{accent}"/>
      <text x="16" y="24" class="kpi-label">{html.escape(label)}</text>
      <text x="16" y="57" class="kpi-value">{html.escape(value)}</text>
      <text x="16" y="75" class="kpi-sub" fill="{accent}">{html.escape(sub)}</text>
    </g>"""
        )

    cards_svg = "\n".join(card_blocks)
    bars_svg = "\n      ".join(bar_segments)
    legends_svg = "\n      ".join(legend_items)

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="656" height="336" viewBox="0 0 656 336" role="img" aria-label="Live GitHub Telemetry for {html.escape(USERNAME)}">
  <!-- metrics:{metrics_sig} -->
  <defs>
    <linearGradient id="tBgGrad" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#060709"/>
      <stop offset="48%" stop-color="#0E1015"/>
      <stop offset="82%" stop-color="#151820"/>
      <stop offset="100%" stop-color="#08090C"/>
    </linearGradient>

    <linearGradient id="tBorder" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#FFFFFF" stop-opacity="0.38"/>
      <stop offset="50%" stop-color="#8A919E" stop-opacity="0.22"/>
      <stop offset="100%" stop-color="#FFFFFF" stop-opacity="0.28"/>
    </linearGradient>

    <linearGradient id="kpiFill" x1="0%" y1="0%" x2="0%" y2="100%">
      <stop offset="0%" stop-color="#14171E" stop-opacity="0.92"/>
      <stop offset="100%" stop-color="#090A0D" stop-opacity="0.98"/>
    </linearGradient>

    <pattern id="tDotGrid" width="24" height="24" patternUnits="userSpaceOnUse">
      <circle cx="2" cy="2" r="0.85" fill="#FFFFFF" fill-opacity="0.065"/>
    </pattern>

    <filter id="tGlow" x="-30%" y="-30%" width="160%" height="160%">
      <feGaussianBlur stdDeviation="2.6" result="blur"/>
      <feMerge>
        <feMergeNode in="blur"/>
        <feMergeNode in="SourceGraphic"/>
      </feMerge>
    </filter>

    <clipPath id="tClip">
      <rect x="0" y="0" width="656" height="336" rx="18"/>
    </clipPath>

    <style>
      .mono {{ font-family: 'Cascadia Code', 'JetBrains Mono', 'SFMono-Regular', Consolas, 'Liberation Mono', Menlo, monospace; }}
      .kpi-label {{ font-family: 'Cascadia Code', 'SFMono-Regular', Consolas, monospace; font-size: 9.5px; font-weight: 700; fill: #D1D5DB; fill-opacity: 0.78; letter-spacing: 1.1px; }}
      .kpi-value {{ font-family: 'Segoe UI', -apple-system, BlinkMacSystemFont, Roboto, Arial, sans-serif; font-size: 30px; font-weight: 800; fill: #FFFFFF; }}
      .kpi-sub {{ font-family: 'Cascadia Code', 'SFMono-Regular', Consolas, monospace; font-size: 8.5px; font-weight: 700; fill-opacity: 0.88; letter-spacing: 0.9px; }}
      .lang-name {{ font-family: 'Cascadia Code', 'SFMono-Regular', Consolas, monospace; font-size: 10px; font-weight: 700; fill: #FFFFFF; }}
      .lang-pct {{ font-family: 'Cascadia Code', 'SFMono-Regular', Consolas, monospace; font-size: 10px; font-weight: 600; fill: #D1D5DB; fill-opacity: 0.72; }}
    </style>
  </defs>

  <g clip-path="url(#tClip)">
    <rect x="0" y="0" width="656" height="336" rx="18" fill="url(#tBgGrad)"/>
    <rect x="0" y="0" width="656" height="336" fill="url(#tDotGrid)"/>

    <g stroke="#FFFFFF" stroke-opacity="0.11" stroke-width="1" fill="none">
      <line x1="656" y1="0" x2="536" y2="0"/>
      <line x1="656" y1="0" x2="562" y2="54"/>
      <line x1="656" y1="0" x2="600" y2="96"/>
      <line x1="656" y1="0" x2="656" y2="122"/>
      <path d="M 612 0 Q 618 18, 624 26 Q 638 36, 656 44"/>
      <path d="M 572 0 Q 584 32, 598 48 Q 622 68, 656 82"/>
    </g>

    <rect x="1" y="1" width="654" height="334" rx="17.5" fill="none" stroke="url(#tBorder)" stroke-width="1.4"/>
    <rect x="12" y="12" width="632" height="312" rx="13" fill="none" stroke="#FFFFFF" stroke-opacity="0.09" stroke-width="1"/>

    <g stroke="#FFFFFF" stroke-opacity="0.46" stroke-width="1.2">
      <line x1="20" y1="24" x2="28" y2="24"/><line x1="24" y1="20" x2="24" y2="28"/>
      <line x1="628" y1="24" x2="636" y2="24"/><line x1="632" y1="20" x2="632" y2="28"/>
      <line x1="20" y1="312" x2="28" y2="312"/><line x1="24" y1="308" x2="24" y2="316"/>
      <line x1="628" y1="312" x2="636" y2="312"/><line x1="632" y1="308" x2="632" y2="316"/>
    </g>

    <circle cx="38" cy="39" r="3.6" fill="#FFFFFF" filter="url(#tGlow)">
      <animate attributeName="opacity" values="1;0.3;1" dur="2.4s" repeatCount="indefinite"/>
    </circle>
    <text x="51" y="42.5" class="mono" font-size="11" font-weight="700" fill="#FFFFFF" letter-spacing="1.3">LIVE TELEMETRY // SPIDER-NET</text>
    <text x="626" y="42.5" text-anchor="end" class="mono" font-size="9" font-weight="600" fill="#D1D5DB" fill-opacity="0.68" letter-spacing="0.9">SYNCED · {html.escape(synced_utc)}</text>
    <line x1="30" y1="54" x2="626" y2="54" stroke="#FFFFFF" stroke-opacity="0.14" stroke-width="1"/>

{cards_svg}

    <g>
      {bars_svg}
    </g>

    <g>
      {legends_svg}
    </g>
  </g>
</svg>
"""


def truncate_text(text: str, limit: int) -> str:
    clean = " ".join(text.split())
    if len(clean) <= limit:
        return clean
    return clean[: limit - 1].rstrip() + "…"


def build_repo_card_svg(repo: dict, idx: int) -> str:
    name = str(repo.get("name") or "repository")
    lang = str(repo.get("language") or "Code")
    stars = int(repo.get("stargazers_count", 0))
    forks = int(repo.get("forks_count", 0))
    raw_desc = str(repo.get("description") or "").strip()
    desc = truncate_text(raw_desc, 52) if raw_desc else f"Public {lang} repository · {USERNAME}"
    accent = REPO_ACCENTS[idx % len(REPO_ACCENTS)]
    badge = "FLAGSHIP" if idx == 0 else "PUBLIC"

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="468" height="124" viewBox="0 0 468 124" role="img" aria-label="Repository {html.escape(name)}">
  <defs>
    <linearGradient id="rBg" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#07080B"/>
      <stop offset="55%" stop-color="#101218"/>
      <stop offset="100%" stop-color="#161922"/>
    </linearGradient>
    <linearGradient id="rBorder" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#FFFFFF" stop-opacity="0.36"/>
      <stop offset="50%" stop-color="#8A919E" stop-opacity="0.2"/>
      <stop offset="100%" stop-color="#FFFFFF" stop-opacity="0.28"/>
    </linearGradient>
    <filter id="rGlow" x="-40%" y="-40%" width="180%" height="180%">
      <feGaussianBlur stdDeviation="2.0" result="blur"/>
      <feMerge>
        <feMergeNode in="blur"/>
        <feMergeNode in="SourceGraphic"/>
      </feMerge>
    </filter>
    <style>
      .sans {{ font-family: 'Segoe UI', -apple-system, BlinkMacSystemFont, 'Noto Sans', Roboto, Arial, sans-serif; }}
      .mono {{ font-family: 'Cascadia Code', 'SFMono-Regular', Consolas, monospace; }}
    </style>
  </defs>

  <rect x="1" y="1" width="466" height="122" rx="14" fill="url(#rBg)" stroke="url(#rBorder)" stroke-width="1.2"/>
  <rect x="20" y="1" width="110" height="2.4" rx="1.2" fill="{accent}"/>

  <!-- Repo title & status pill -->
  <circle cx="24" cy="30" r="3.2" fill="{accent}" filter="url(#rGlow)"/>
  <text x="36" y="34" class="sans" font-size="16" font-weight="800" fill="#FFFFFF" letter-spacing="0.3">{html.escape(truncate_text(name, 26))}</text>

  <rect x="372" y="18" width="76" height="20" rx="10" fill="#181B24" stroke="#FFFFFF" stroke-opacity="0.26" stroke-width="1"/>
  <text x="410" y="31.2" text-anchor="middle" class="mono" font-size="8.5" font-weight="700" fill="#E5E7EB" letter-spacing="1">{badge}</text>

  <!-- Description -->
  <text x="22" y="64" class="sans" font-size="11.5" fill="#D1D5DB" fill-opacity="0.8">{html.escape(desc)}</text>

  <line x1="22" y1="84" x2="446" y2="84" stroke="#FFFFFF" stroke-opacity="0.1" stroke-width="1"/>

  <!-- Footer stats -->
  <circle cx="26" cy="102" r="3.5" fill="{accent}"/>
  <text x="36" y="105.5" class="mono" font-size="10" font-weight="700" fill="#E5E7EB">{html.escape(lang)}</text>

  <text x="424" y="105.5" text-anchor="end" class="mono" font-size="10" font-weight="700" fill="#D1D5DB">★ {stars}   ⑂ {forks}</text>
  <path d="M437 105 L444 98 M438.5 98 H444 V103.5" fill="none" stroke="#FFFFFF" stroke-opacity="0.72" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/>
</svg>
"""


def build_activity_svg(daily: list[tuple[str, int]]) -> str:
    width, height = 960, 236
    plot_x, plot_y = 56.0, 68.0
    plot_w, plot_h = 852.0, 118.0

    counts = [c for _, c in daily]
    total_30d = sum(counts)
    max_val = max(max(counts), 4)
    # Nice rounded ceiling for Y axis
    if max_val <= 4:
        y_max = 4
    elif max_val <= 10:
        y_max = ((max_val + 1) // 2) * 2
    else:
        y_max = ((max_val + 4) // 5) * 5

    n = max(len(daily), 2)
    points: list[tuple[float, float, str, int]] = []
    for i, (date_str, val) in enumerate(daily):
        px = plot_x + (i / (n - 1)) * plot_w
        py = plot_y + plot_h - (val / y_max) * plot_h
        points.append((px, py, date_str, val))

    # Build smooth monotone-friendly cubic curve through daily points
    curve_parts = [f"M {points[0][0]:.1f} {points[0][1]:.1f}"]
    for i in range(len(points) - 1):
        x0, y0 = points[i][0], points[i][1]
        x1, y1 = points[i + 1][0], points[i + 1][1]
        mx = (x0 + x1) / 2.0
        curve_parts.append(f"C {mx:.1f} {y0:.1f}, {mx:.1f} {y1:.1f}, {x1:.1f} {y1:.1f}")
    line_d = " ".join(curve_parts)
    area_d = (
        f"{line_d} L {points[-1][0]:.1f} {plot_y + plot_h:.1f} "
        f"L {points[0][0]:.1f} {plot_y + plot_h:.1f} Z"
    )

    grid_lines: list[str] = []
    for step_idx in range(5):
        frac = step_idx / 4.0
        gy = plot_y + plot_h - frac * plot_h
        val_lbl = int(round(frac * y_max))
        grid_lines.append(
            f'<line x1="{plot_x:.1f}" y1="{gy:.1f}" x2="{plot_x + plot_w:.1f}" y2="{gy:.1f}" '
            f'stroke="#FFFFFF" stroke-opacity="0.09" stroke-width="1" stroke-dasharray="3 5"/>'
        )
        grid_lines.append(
            f'<text x="{plot_x - 10:.1f}" y="{gy + 3.5:.1f}" text-anchor="end" class="axis">{val_lbl}</text>'
        )

    x_ticks: list[str] = []
    tick_indices = [0, 5, 10, 15, 20, 25, len(points) - 1]
    seen_idx: set[int] = set()
    for idx in tick_indices:
        if 0 <= idx < len(points) and idx not in seen_idx:
            seen_idx.add(idx)
            px, _, date_str, _ = points[idx]
            try:
                lbl = dt.date.fromisoformat(date_str).strftime("%b %d")
            except ValueError:
                lbl = date_str[5:]
            anchor = "start" if idx == 0 else ("end" if idx == len(points) - 1 else "middle")
            x_ticks.append(
                f'<text x="{px:.1f}" y="{plot_y + plot_h + 22:.1f}" text-anchor="{anchor}" class="axis">{html.escape(lbl)}</text>'
            )

    nodes: list[str] = []
    for px, py, _, val in points:
        if val > 0:
            nodes.append(
                f'<circle cx="{px:.1f}" cy="{py:.1f}" r="3.6" fill="#FFFFFF" stroke="#08090C" stroke-width="1.2" filter="url(#aGlow)"/>'
            )
        else:
            nodes.append(
                f'<circle cx="{px:.1f}" cy="{py:.1f}" r="1.8" fill="#6B7280" fill-opacity="0.55"/>'
            )

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-label="30-Day Activity Graph for {html.escape(USERNAME)}">
  <defs>
    <linearGradient id="aBg" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#060709"/>
      <stop offset="48%" stop-color="#0E1015"/>
      <stop offset="82%" stop-color="#151820"/>
      <stop offset="100%" stop-color="#08090C"/>
    </linearGradient>
    <linearGradient id="aBorder" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#FFFFFF" stop-opacity="0.38"/>
      <stop offset="50%" stop-color="#8A919E" stop-opacity="0.22"/>
      <stop offset="100%" stop-color="#FFFFFF" stop-opacity="0.28"/>
    </linearGradient>
    <linearGradient id="aArea" x1="0%" y1="0%" x2="0%" y2="100%">
      <stop offset="0%" stop-color="#FFFFFF" stop-opacity="0.26"/>
      <stop offset="100%" stop-color="#FFFFFF" stop-opacity="0"/>
    </linearGradient>
    <pattern id="aDotGrid" width="24" height="24" patternUnits="userSpaceOnUse">
      <circle cx="2" cy="2" r="0.85" fill="#FFFFFF" fill-opacity="0.06"/>
    </pattern>
    <filter id="aGlow" x="-40%" y="-40%" width="180%" height="180%">
      <feGaussianBlur stdDeviation="2.4" result="blur"/>
      <feMerge>
        <feMergeNode in="blur"/>
        <feMergeNode in="SourceGraphic"/>
      </feMerge>
    </filter>
    <clipPath id="aClip">
      <rect x="0" y="0" width="{width}" height="{height}" rx="18"/>
    </clipPath>
    <style>
      .mono {{ font-family: 'Cascadia Code', 'JetBrains Mono', 'SFMono-Regular', Consolas, monospace; }}
      .axis {{ font-family: 'Cascadia Code', 'SFMono-Regular', Consolas, monospace; font-size: 9px; fill: #9CA3AF; }}
    </style>
  </defs>

  <g clip-path="url(#aClip)">
    <rect x="0" y="0" width="{width}" height="{height}" rx="18" fill="url(#aBg)"/>
    <rect x="0" y="0" width="{width}" height="{height}" fill="url(#aDotGrid)"/>
    <rect x="1" y="1" width="{width - 2}" height="{height - 2}" rx="17.5" fill="none" stroke="url(#aBorder)" stroke-width="1.4"/>
    <rect x="12" y="12" width="{width - 24}" height="{height - 24}" rx="13" fill="none" stroke="#FFFFFF" stroke-opacity="0.09" stroke-width="1"/>

    <g stroke="#FFFFFF" stroke-opacity="0.46" stroke-width="1.2">
      <line x1="20" y1="24" x2="28" y2="24"/><line x1="24" y1="20" x2="24" y2="28"/>
      <line x1="932" y1="24" x2="940" y2="24"/><line x1="936" y1="20" x2="936" y2="28"/>
      <line x1="20" y1="212" x2="28" y2="212"/><line x1="24" y1="208" x2="24" y2="216"/>
      <line x1="932" y1="212" x2="940" y2="212"/><line x1="936" y1="208" x2="936" y2="216"/>
    </g>

    <circle cx="38" cy="39" r="3.6" fill="#FFFFFF" filter="url(#aGlow)">
      <animate attributeName="opacity" values="1;0.3;1" dur="2.4s" repeatCount="indefinite"/>
    </circle>
    <text x="51" y="42.5" class="mono" font-size="11" font-weight="700" fill="#FFFFFF" letter-spacing="1.3">ACTIVITY TELEMETRY // 30-DAY CONTRIBUTION CURVE</text>
    <text x="924" y="42.5" text-anchor="end" class="mono" font-size="9.5" font-weight="700" fill="#D1D5DB" letter-spacing="1">LAST 30 DAYS · {total_30d} CONTRIBUTIONS</text>
    <line x1="36" y1="54" x2="924" y2="54" stroke="#FFFFFF" stroke-opacity="0.14" stroke-width="1"/>

    <g>
      {"".join(grid_lines)}
    </g>

    <path d="{area_d}" fill="url(#aArea)"/>
    <path d="{line_d}" fill="none" stroke="#FFFFFF" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" filter="url(#aGlow)"/>

    <g>
      {"".join(nodes)}
    </g>

    <g>
      {"".join(x_ticks)}
    </g>
  </g>
</svg>
"""


def update_readme_repos_block(top_repos: list[dict]) -> None:
    if not README_PATH.exists() or not top_repos:
        return
    text = README_PATH.read_text(encoding="utf-8")
    if not REPOS_BLOCK_RE.search(text):
        return

    rows: list[str] = []
    for row_start in range(0, len(top_repos), 2):
        pair = top_repos[row_start : row_start + 2]
        links: list[str] = []
        for offset, repo in enumerate(pair):
            idx = row_start + offset + 1
            url = html.escape(str(repo.get("html_url") or f"https://github.com/{USERNAME}"))
            name = html.escape(str(repo.get("name") or f"Repo {idx}"))
            links.append(
                f'<a href="{url}"><img src="./assets/repo-{idx}.svg" width="48.8%" alt="{name}" /></a>'
            )
        rows.append(f'<p align="center">\n  {"&nbsp;&nbsp;".join(links)}\n</p>')

    replacement_inner = "\n" + "\n".join(rows) + "\n"
    updated = REPOS_BLOCK_RE.sub(rf"\1{replacement_inner}\2", text)
    if updated != text:
        README_PATH.write_text(updated, encoding="utf-8")


def main() -> int:
    user = github_get(f"https://api.github.com/users/{USERNAME}")
    if not isinstance(user, dict):
        raise RuntimeError("Unexpected response from GitHub user endpoint")

    repos = fetch_all_repos(USERNAME)
    non_fork_repos = [r for r in repos if not r.get("fork")]
    flagship_repos = [
        r for r in non_fork_repos if str(r.get("name", "")).lower() != USERNAME.lower()
    ]

    total_stars = sum(int(r.get("stargazers_count", 0)) for r in non_fork_repos)
    total_forks = sum(int(r.get("forks_count", 0)) for r in non_fork_repos)
    followers = int(user.get("followers", 0))

    languages = collect_languages(flagship_repos or non_fork_repos)
    top_repos = sorted(
        flagship_repos,
        key=lambda r: (int(r.get("stargazers_count", 0)), str(r.get("pushed_at") or "")),
        reverse=True,
    )[:4]
    daily_30d = fetch_activity_30d(USERNAME)

    metrics_sig = json.dumps(
        {
            "activity_30d": daily_30d,
            "followers": followers,
            "forks": total_forks,
            "languages": [[lang, round(pct)] for lang, pct in languages],
            "repos": len(flagship_repos),
            "stars": total_stars,
            "top_repos": [
                [
                    str(r.get("name") or ""),
                    str(r.get("language") or ""),
                    int(r.get("stargazers_count", 0)),
                    int(r.get("forks_count", 0)),
                    str(r.get("description") or ""),
                ]
                for r in top_repos
            ],
        },
        sort_keys=True,
        separators=(",", ":"),
    )

    all_outputs_exist = (
        TELEMETRY_PATH.exists()
        and ACTIVITY_PATH.exists()
        and all((ASSETS_DIR / f"repo-{i}.svg").exists() for i in range(1, len(top_repos) + 1))
    )

    if all_outputs_exist and not FORCE_UPDATE:
        existing_text = TELEMETRY_PATH.read_text(encoding="utf-8")
        match = METRICS_RE.search(existing_text)
        if match and match.group(1) == metrics_sig:
            print("No profile metric change detected; skipping rewrite.")
            return 0

    synced_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)

    TELEMETRY_PATH.write_text(
        build_telemetry_svg(
            stars=total_stars,
            followers=followers,
            flagship_repos=len(flagship_repos),
            forks=total_forks,
            languages=languages,
            synced_utc=synced_utc,
            metrics_sig=metrics_sig,
        ),
        encoding="utf-8",
    )

    for idx, repo in enumerate(top_repos):
        (ASSETS_DIR / f"repo-{idx + 1}.svg").write_text(
            build_repo_card_svg(repo, idx),
            encoding="utf-8",
        )

    ACTIVITY_PATH.write_text(build_activity_svg(daily_30d), encoding="utf-8")
    update_readme_repos_block(top_repos)

    print(
        f"Updated telemetry, {len(top_repos)} repo cards, and 30d activity | "
        f"stars={total_stars} followers={followers} repos={len(flagship_repos)} "
        f"30d_commits={sum(c for _, c in daily_30d)}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
