#!/usr/bin/env python3
"""Fetch live GitHub metrics and render assets/telemetry.svg."""

from __future__ import annotations

import datetime as dt
import html
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

USERNAME = os.environ.get("GITHUB_USERNAME", "Datdeptraiprovip").strip()
TOKEN = os.environ.get("GITHUB_TOKEN", "").strip()
OUTPUT_PATH = Path(__file__).resolve().parent.parent / "assets" / "telemetry.svg"

LANG_PALETTE = [
    "#FFF0DC",
    "#FF9E8A",
    "#FF6E7A",
    "#F3C37A",
    "#D97B8A",
    "#C93847",
]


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
        return [("JavaScript", 45.0), ("HTML", 30.0), ("CSS", 25.0)]

    total = sum(byte_totals.values())
    sorted_langs = sorted(byte_totals.items(), key=lambda kv: kv[1], reverse=True)[:6]
    shown_total = sum(v for _, v in sorted_langs)
    divisor = shown_total if shown_total > 0 else total

    percentages = [(lang, round((val / divisor) * 100.0, 1)) for lang, val in sorted_langs]
    return percentages


def build_svg(
    stars: int,
    followers: int,
    flagship_repos: int,
    forks: int,
    languages: list[tuple[str, float]],
    synced_utc: str,
) -> str:
    bar_x = 36.0
    bar_y = 178.0
    bar_w = 888.0
    bar_h = 8.0
    gap = 4.0

    pct_sum = sum(p for _, p in languages) or 100.0
    usable_w = bar_w - gap * max(len(languages) - 1, 0)
    min_seg_w = 22.0

    raw_widths = [max(min_seg_w, (pct / pct_sum) * usable_w) for _, pct in languages]
    scale = usable_w / sum(raw_widths) if raw_widths else 1.0
    seg_widths = [w * scale for w in raw_widths]

    bar_segments: list[str] = []
    legend_items: list[str] = []
    cursor_x = bar_x
    legend_step = bar_w / max(len(languages), 1)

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

        lx = bar_x + idx * legend_step
        safe_lang = html.escape(lang)
        pct_label = f"{round(pct)}%"
        legend_items.append(
            f'<g transform="translate({lx:.1f}, 208)">'
            f'<circle cx="4" cy="-3.5" r="3.4" fill="{color}"/>'
            f'<text x="14" y="0" class="lang-name">{safe_lang}</text>'
            f'<text x="14" y="0" dx="{len(lang) * 6.6 + 10:.1f}" class="lang-pct">{pct_label}</text>'
            f"</g>"
        )

    cards = [
        ("TOTAL STARS", str(stars), "ACROSS PUBLIC REPOS", "#FFF0DC"),
        ("FOLLOWERS", str(followers), "VERIFIED DEVELOPERS", "#FF9E8A"),
        ("FLAGSHIP REPOS", str(flagship_repos), "PUBLIC PROJECTS", "#FF6E7A"),
        ("COMMUNITY FORKS", str(forks), "ACTIVE ADOPTION", "#F3C37A"),
    ]

    card_w = 210
    card_gap = 16
    card_blocks: list[str] = []
    for idx, (label, value, sub, accent) in enumerate(cards):
        cx = 36 + idx * (card_w + card_gap)
        card_blocks.append(
            f"""    <g transform="translate({cx}, 66)">
      <rect x="0" y="0" width="{card_w}" height="96" rx="10" fill="url(#kpiFill)" stroke="#FFF0DC" stroke-opacity="0.18" stroke-width="1"/>
      <rect x="14" y="0" width="{card_w - 28}" height="2.4" rx="1.2" fill="{accent}"/>
      <text x="16" y="25" class="kpi-label">{html.escape(label)}</text>
      <text x="16" y="61" class="kpi-value">{html.escape(value)}</text>
      <text x="16" y="81" class="kpi-sub" fill="{accent}">{html.escape(sub)}</text>
    </g>"""
        )

    cards_svg = "\n".join(card_blocks)
    bars_svg = "\n      ".join(bar_segments)
    legends_svg = "\n      ".join(legend_items)

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="960" height="244" viewBox="0 0 960 244" role="img" aria-label="Live GitHub Telemetry for {html.escape(USERNAME)}">
  <defs>
    <linearGradient id="tBgGrad" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#220306"/>
      <stop offset="48%" stop-color="#53070D"/>
      <stop offset="82%" stop-color="#790B13"/>
      <stop offset="100%" stop-color="#2E0408"/>
    </linearGradient>

    <linearGradient id="tBorder" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#FFF0DC" stop-opacity="0.42"/>
      <stop offset="50%" stop-color="#D94552" stop-opacity="0.34"/>
      <stop offset="100%" stop-color="#FFF0DC" stop-opacity="0.26"/>
    </linearGradient>

    <linearGradient id="kpiFill" x1="0%" y1="0%" x2="0%" y2="100%">
      <stop offset="0%" stop-color="#310409" stop-opacity="0.88"/>
      <stop offset="100%" stop-color="#1D0205" stop-opacity="0.95"/>
    </linearGradient>

    <pattern id="tDotGrid" width="24" height="24" patternUnits="userSpaceOnUse">
      <circle cx="2" cy="2" r="0.85" fill="#FFF0DC" fill-opacity="0.075"/>
    </pattern>

    <filter id="tGlow" x="-30%" y="-30%" width="160%" height="160%">
      <feGaussianBlur stdDeviation="2.6" result="blur"/>
      <feMerge>
        <feMergeNode in="blur"/>
        <feMergeNode in="SourceGraphic"/>
      </feMerge>
    </filter>

    <clipPath id="tClip">
      <rect x="0" y="0" width="960" height="244" rx="18"/>
    </clipPath>

    <style>
      .mono {{ font-family: 'Cascadia Code', 'JetBrains Mono', 'SFMono-Regular', Consolas, 'Liberation Mono', Menlo, monospace; }}
      .sans {{ font-family: 'Segoe UI', -apple-system, BlinkMacSystemFont, 'Noto Sans', Roboto, Helvetica, Arial, sans-serif; }}
      .kpi-label {{ font-family: 'Cascadia Code', 'SFMono-Regular', Consolas, monospace; font-size: 9.5px; font-weight: 700; fill: #FFF0DC; fill-opacity: 0.72; letter-spacing: 1.1px; }}
      .kpi-value {{ font-family: 'Segoe UI', -apple-system, BlinkMacSystemFont, Roboto, Arial, sans-serif; font-size: 31px; font-weight: 800; fill: #FFF0DC; }}
      .kpi-sub {{ font-family: 'Cascadia Code', 'SFMono-Regular', Consolas, monospace; font-size: 8.5px; font-weight: 700; fill-opacity: 0.92; letter-spacing: 0.9px; }}
      .lang-name {{ font-family: 'Cascadia Code', 'SFMono-Regular', Consolas, monospace; font-size: 10px; font-weight: 700; fill: #FFF0DC; }}
      .lang-pct {{ font-family: 'Cascadia Code', 'SFMono-Regular', Consolas, monospace; font-size: 10px; font-weight: 600; fill: #FFF0DC; fill-opacity: 0.68; }}
    </style>
  </defs>

  <g clip-path="url(#tClip)">
    <rect x="0" y="0" width="960" height="244" rx="18" fill="url(#tBgGrad)"/>
    <rect x="0" y="0" width="960" height="244" fill="url(#tDotGrid)"/>

    <!-- Subtle top-right corner spider web silk -->
    <g stroke="#FFF0DC" stroke-opacity="0.12" stroke-width="1" fill="none">
      <line x1="960" y1="0" x2="830" y2="0"/>
      <line x1="960" y1="0" x2="856" y2="54"/>
      <line x1="960" y1="0" x2="896" y2="98"/>
      <line x1="960" y1="0" x2="960" y2="124"/>
      <path d="M 914 0 Q 920 18, 926 26 Q 940 36, 960 44"/>
      <path d="M 872 0 Q 884 32, 898 48 Q 922 68, 960 82"/>
    </g>

    <rect x="1" y="1" width="958" height="242" rx="17.5" fill="none" stroke="url(#tBorder)" stroke-width="1.4"/>
    <rect x="12" y="12" width="936" height="220" rx="13" fill="none" stroke="#FFF0DC" stroke-opacity="0.1" stroke-width="1"/>

    <!-- Corner crosshairs -->
    <g stroke="#FFF0DC" stroke-opacity="0.5" stroke-width="1.2">
      <line x1="20" y1="24" x2="28" y2="24"/><line x1="24" y1="20" x2="24" y2="28"/>
      <line x1="932" y1="24" x2="940" y2="24"/><line x1="936" y1="20" x2="936" y2="28"/>
      <line x1="20" y1="220" x2="28" y2="220"/><line x1="24" y1="216" x2="24" y2="224"/>
      <line x1="932" y1="220" x2="940" y2="220"/><line x1="936" y1="216" x2="936" y2="224"/>
    </g>

    <!-- Header bar -->
    <circle cx="43" cy="39" r="3.6" fill="#FFF0DC" filter="url(#tGlow)">
      <animate attributeName="opacity" values="1;0.32;1" dur="2.4s" repeatCount="indefinite"/>
    </circle>
    <text x="56" y="42.5" class="mono" font-size="11" font-weight="700" fill="#FFF0DC" letter-spacing="1.4">LIVE TELEMETRY // SPIDER-NET INFRASTRUCTURE</text>
    <text x="924" y="42.5" text-anchor="end" class="mono" font-size="9.5" font-weight="600" fill="#FFF0DC" fill-opacity="0.68" letter-spacing="1">SYNCED · {html.escape(synced_utc)}</text>
    <line x1="36" y1="54" x2="924" y2="54" stroke="#FFF0DC" stroke-opacity="0.16" stroke-width="1"/>

    <!-- KPI Grid -->
{cards_svg}

    <!-- Language Distribution Bar -->
    <g>
      {bars_svg}
    </g>

    <!-- Language Legend -->
    <g>
      {legends_svg}
    </g>
  </g>
</svg>
"""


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
    synced_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    svg = build_svg(
        stars=total_stars,
        followers=followers,
        flagship_repos=len(flagship_repos),
        forks=total_forks,
        languages=languages,
        synced_utc=synced_utc,
    )

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(svg, encoding="utf-8")
    print(
        f"Generated {OUTPUT_PATH} | stars={total_stars} followers={followers} "
        f"repos={len(flagship_repos)} forks={total_forks} langs={languages}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
