#!/usr/bin/env python3
"""Fetch live GitHub metrics and render 656x336 assets/telemetry.svg."""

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
OUTPUT_PATH = Path(__file__).resolve().parent.parent / "assets" / "telemetry-noir.svg"
METRICS_RE = re.compile(r"<!--\s*metrics:(\{.*?\})\s*-->")

LANG_PALETTE = [
    "#FFFFFF",
    "#C8CDD6",
    "#8E96A4",
    "#5E6573",
    "#404652",
    "#2A2E37",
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
        return [("JavaScript", 59.0), ("HTML", 32.0), ("CSS", 9.0)]

    sorted_langs = sorted(byte_totals.items(), key=lambda kv: kv[1], reverse=True)[:5]
    shown_total = sum(v for _, v in sorted_langs) or 1
    return [(lang, round((val / shown_total) * 100.0, 1)) for lang, val in sorted_langs]


def build_svg(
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
            f'<g transform="translate({lx:.1f}, 304)">'
            f'<circle cx="4" cy="-3.5" r="3.4" fill="{color}"/>'
            f'<text x="14" y="0" class="lang-name">{safe_lang}</text>'
            f'<text x="14" y="0" dx="{len(lang) * 6.5 + 10:.1f}" class="lang-pct">{pct_label}</text>'
            f"</g>"
        )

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

    <!-- Subtle top-right corner spider web silk -->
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

    <!-- Corner crosshairs -->
    <g stroke="#FFFFFF" stroke-opacity="0.46" stroke-width="1.2">
      <line x1="20" y1="24" x2="28" y2="24"/><line x1="24" y1="20" x2="24" y2="28"/>
      <line x1="628" y1="24" x2="636" y2="24"/><line x1="632" y1="20" x2="632" y2="28"/>
      <line x1="20" y1="312" x2="28" y2="312"/><line x1="24" y1="308" x2="24" y2="316"/>
      <line x1="628" y1="312" x2="636" y2="312"/><line x1="632" y1="308" x2="632" y2="316"/>
    </g>

    <!-- Header bar -->
    <circle cx="38" cy="39" r="3.6" fill="#FFFFFF" filter="url(#tGlow)">
      <animate attributeName="opacity" values="1;0.3;1" dur="2.4s" repeatCount="indefinite"/>
    </circle>
    <text x="51" y="42.5" class="mono" font-size="11" font-weight="700" fill="#FFFFFF" letter-spacing="1.3">LIVE TELEMETRY // SPIDER-NET</text>
    <text x="626" y="42.5" text-anchor="end" class="mono" font-size="9" font-weight="600" fill="#D1D5DB" fill-opacity="0.68" letter-spacing="0.9">SYNCED · {html.escape(synced_utc)}</text>
    <line x1="30" y1="54" x2="626" y2="54" stroke="#FFFFFF" stroke-opacity="0.14" stroke-width="1"/>

    <!-- 2x2 KPI Grid -->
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
    metrics_sig = json.dumps(
        {
            "followers": followers,
            "forks": total_forks,
            "languages": [[lang, round(pct)] for lang, pct in languages],
            "repos": len(flagship_repos),
            "stars": total_stars,
        },
        sort_keys=True,
        separators=(",", ":"),
    )

    if OUTPUT_PATH.exists() and not FORCE_UPDATE:
        existing_text = OUTPUT_PATH.read_text(encoding="utf-8")
        match = METRICS_RE.search(existing_text)
        if match and match.group(1) == metrics_sig:
            print(f"No telemetry change detected ({metrics_sig}); skipping rewrite.")
            return 0

    synced_utc = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    svg = build_svg(
        stars=total_stars,
        followers=followers,
        flagship_repos=len(flagship_repos),
        forks=total_forks,
        languages=languages,
        synced_utc=synced_utc,
        metrics_sig=metrics_sig,
    )

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(svg, encoding="utf-8")
    print(
        f"Updated {OUTPUT_PATH} | stars={total_stars} followers={followers} "
        f"repos={len(flagship_repos)} forks={total_forks} langs={languages}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
