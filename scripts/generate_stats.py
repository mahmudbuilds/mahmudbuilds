"""Generate pure black-and-white halftone/dithered GitHub stats & commit matrix SVGs."""
import datetime
import json
import math
import os
import subprocess
import urllib.request
from collections import Counter
from pathlib import Path

USERNAME = os.environ.get("GH_USERNAME", "mahmudbuilds")
REPO_ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = REPO_ROOT / "assets"

QUERY = """
query($login: String!) {
  user(login: $login) {
    repositories(first: 100, ownerAffiliations: OWNER, isFork: false, privacy: PUBLIC) {
      totalCount
      nodes {
        stargazerCount
        languages(first: 8, orderBy: {field: SIZE, direction: DESC}) {
          edges {
            size
            node { name }
          }
        }
      }
    }
    contributionsCollection {
      totalCommitContributions
      totalPullRequestContributions
      totalIssueContributions
      restrictedContributionsCount
      contributionCalendar {
        totalContributions
        weeks {
          contributionDays {
            date
            contributionCount
            contributionLevel
          }
        }
      }
    }
  }
}
"""

def fetch_graphql():
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if token:
        req = urllib.request.Request(
            "https://api.github.com/graphql",
            data=json.dumps({"query": QUERY, "variables": {"login": USERNAME}}).encode(),
            headers={
                "Authorization": f"Bearer {token}",
                "Content-Type": "application/json",
                "User-Agent": "mahmudbuilds-profile-stats",
            },
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            return json.loads(resp.read().decode())["data"]["user"]
    # Fallback to authenticated local gh CLI
    raw = subprocess.check_output(
        ["gh", "api", "graphql", "-f", f"query={QUERY}", "-f", f"login={USERNAME}"],
        text=True,
    )
    return json.loads(raw)["data"]["user"]

def compute_level_thresholds(counts):
    """Compute adaptive quantile thresholds across non-zero contribution days.

    GitHub's default quartile buckets scale linearly against the single highest
    day, which compresses almost all active days into level 1 whenever a single
    spike day exists. Using non-zero quantiles preserves 0 as strictly empty
    while distributing low, medium, high, and peak days clearly across tiers.
    """
    nz = sorted(c for c in counts if c > 0)
    if not nz:
        return (1, 2, 3)

    def q(p):
        idx = int(round(p * (len(nz) - 1)))
        return nz[max(0, min(len(nz) - 1, idx))]

    t1 = max(1, q(0.38))
    t2 = max(t1 + 1, q(0.68))
    t3 = max(t2 + 1, q(0.89))
    return (t1, t2, t3)


def count_to_level(count, thresholds):
    if count <= 0:
        return 0
    t1, t2, t3 = thresholds
    if count <= t1:
        return 1
    if count <= t2:
        return 2
    if count <= t3:
        return 3
    return 4


def compute_streaks(days):
    longest = 0
    run = 0
    for d in days:
        if d["contributionCount"] > 0:
            run += 1
            if run > longest:
                longest = run
        else:
            run = 0
    # Current streak (allow today == 0 if yesterday > 0)
    current = 0
    idx = len(days) - 1
    if idx >= 0 and days[idx]["contributionCount"] == 0:
        idx -= 1
    while idx >= 0 and days[idx]["contributionCount"] > 0:
        current += 1
        idx -= 1
    return longest, current


def build_contributions_svg(user):
    cal = user["contributionsCollection"]["contributionCalendar"]
    weeks = cal["weeks"]
    all_days = [d for w in weeks for d in w["contributionDays"]]
    counts = [d["contributionCount"] for d in all_days]
    total = cal["totalContributions"]
    active_days = sum(1 for c in counts if c > 0)
    max_day = max(counts, default=0)
    longest, current = compute_streaks(all_days)
    thresholds = compute_level_thresholds(counts)
    t1, t2, t3 = thresholds

    cell = 13
    gap = 3
    step = cell + gap
    num_weeks = len(weeks)
    grid_w = num_weeks * step - gap
    grid_h = 7 * step - gap
    W = 944
    label_w = 28
    pad_x = (W - (label_w + grid_w)) // 2
    grid_x = pad_x + label_w
    grid_y = 76
    bar_area_top = grid_y + grid_h + 10
    bar_max_h = 16
    bar_base_y = bar_area_top + bar_max_h
    divider_y = bar_base_y + 14
    H = divider_y + 68

    # Month labels positioned at first week of each month (skip if too close to previous)
    month_labels = []
    seen = set()
    last_wi = -4
    for wi, w in enumerate(weeks):
        if not w["contributionDays"]:
            continue
        dt = datetime.date.fromisoformat(w["contributionDays"][0]["date"])
        key = (dt.year, dt.month)
        if key not in seen and wi > 0 and (wi - last_wi) >= 3:
            seen.add(key)
            last_wi = wi
            month_labels.append(
                f'<text x="{grid_x + wi * step}" y="{grid_y - 10}" fill="#b0b0b0" font-size="10" font-weight="600" letter-spacing="0.08em">{dt.strftime("%b").upper()}</text>'
            )

    # Locate the most recent occurrence of the single highest contribution day
    max_pos = None
    if max_day > 0:
        for wi, w in enumerate(weeks):
            for di, d in enumerate(w["contributionDays"]):
                if d["contributionCount"] == max_day:
                    max_pos = (wi, di, d["date"])

    # Perceptually uniform 5-tier monochrome encoding (L*: ~2 -> ~25 -> ~49 -> ~75 -> 100 + glow)
    tier_fill = {
        0: "#060606",
        1: "url(#lv1)",
        2: "url(#lv2)",
        3: "url(#lv3)",
        4: "#ffffff",
    }
    tier_stroke = {
        0: "#171717",
        1: "#5e5e5e",
        2: "#969696",
        3: "#d6d6d6",
        4: "#ffffff",
    }
    tier_sw = {0: "0.7", 1: "0.85", 2: "0.85", 3: "0.9", 4: "1.0"}

    # Build week columns (grouped for smooth, lightweight column wave-in animation)
    week_groups = []
    week_totals = [sum(d["contributionCount"] for d in w["contributionDays"]) for w in weeks]
    max_week = max(week_totals, default=1) or 1
    col_delay_rules = []

    for wi, w in enumerate(weeks):
        delay_ms = wi * 18
        col_delay_rules.append(f".w{wi}{{animation-delay:{delay_ms}ms}}")
        col_halos = []
        col_rects = []
        for di, d in enumerate(w["contributionDays"]):
            cnt = d["contributionCount"]
            lv = count_to_level(cnt, thresholds)
            x = grid_x + wi * step
            y = grid_y + di * step
            title = f"{d['date']}: {cnt} contribution{'s' if cnt != 1 else ''}"

            cls_parts = []
            if lv == 3:
                cls_parts.append(f"hi p{(wi + di) % 4}")
            elif lv == 4:
                cls_parts.append(f"pk p{(wi + di) % 3}")
                col_halos.append(
                    f'<rect class="pk-halo p{(wi + di) % 3}" x="{x - 1}" y="{y - 1}" width="{cell + 2}" height="{cell + 2}" rx="3" fill="#ffffff" filter="url(#peakGlow)"/>'
                )

            cls_attr = f' class="{" ".join(cls_parts)}"' if cls_parts else ""
            col_rects.append(
                f'<rect{cls_attr} x="{x}" y="{y}" width="{cell}" height="{cell}" rx="2" fill="{tier_fill[lv]}" stroke="{tier_stroke[lv]}" stroke-width="{tier_sw[lv]}"><title>{title}</title></rect>'
            )

        # Mini weekly volume sparkbar aligned beneath this column
        wt = week_totals[wi]
        bx = grid_x + wi * step
        if wt == 0:
            bar_el = f'<rect x="{bx}" y="{bar_base_y - 1.5}" width="{cell}" height="1.5" rx="0.75" fill="#181818"/>'
        else:
            ratio = math.sqrt(wt / max_week)
            bh = max(2.5, round(ratio * bar_max_h, 1))
            if ratio >= 0.78:
                bfill = "#ffffff"
            elif ratio >= 0.54:
                bfill = "#c2c2c2"
            elif ratio >= 0.34:
                bfill = "#7e7e7e"
            else:
                bfill = "#4d4d4d"
            bar_el = (
                f'<rect class="wbar w{wi}" x="{bx}" y="{bar_base_y - bh:.1f}" width="{cell}" height="{bh:.1f}" rx="1.2" fill="{bfill}">'
                f'<title>Week total: {wt} contribution{"s" if wt != 1 else ""}</title></rect>'
            )

        week_groups.append(f'<g class="col w{wi}">{"".join(col_halos)}{"".join(col_rects)}</g>{bar_el}')

    # Subtle orbital target reticle around the single highest contribution day
    max_reticle = ""
    if max_pos is not None:
        mwi, mdi, mdate = max_pos
        mx = grid_x + mwi * step
        my = grid_y + mdi * step
        x0, y0 = mx - 2.5, my - 2.5
        x1, y1 = mx + cell + 2.5, my + cell + 2.5
        tick = 4.0
        max_reticle = (
            f'<g class="col w{mwi}">'
            f'<path class="max-reticle" d="'
            f'M{x0:.1f} {y0 + tick:.1f} V{y0:.1f} H{x0 + tick:.1f} '
            f'M{x1 - tick:.1f} {y0:.1f} H{x1:.1f} V{y0 + tick:.1f} '
            f'M{x0:.1f} {y1 - tick:.1f} V{y1:.1f} H{x0 + tick:.1f} '
            f'M{x1 - tick:.1f} {y1:.1f} H{x1:.1f} V{y1 - tick:.1f}" '
            f'fill="none" stroke="#ffffff" stroke-width="1.15" stroke-linecap="square">'
            f'<title>Peak day ({mdate}): {max_day} contributions</title></path></g>'
        )

    day_labels = [
        f'<text x="{pad_x}" y="{grid_y + 1 * step + 10}" fill="#8a8a8a" font-size="9" font-weight="600">MON</text>',
        f'<text x="{pad_x}" y="{grid_y + 3 * step + 10}" fill="#8a8a8a" font-size="9" font-weight="600">WED</text>',
        f'<text x="{pad_x}" y="{grid_y + 5 * step + 10}" fill="#8a8a8a" font-size="9" font-weight="600">FRI</text>',
        f'<text x="{pad_x}" y="{bar_base_y - 1}" fill="#6e6e6e" font-size="8.5" font-weight="600" letter-spacing="0.06em">VOL</text>',
    ]

    # Dynamic tier range labels for the legend
    def fmt_range(lo, hi):
        return f"{lo}" if lo == hi else f"{lo}-{hi}"

    legend_items = [
        (0, "NONE", "0"),
        (1, "LOW", fmt_range(1, t1)),
        (2, "MED", fmt_range(t1 + 1, t2)),
        (3, "HIGH", fmt_range(t2 + 1, t3)),
        (4, "PEAK", f"{t3 + 1}+"),
    ]
    leg_start_x = 564
    leg_col_w = 73
    leg_y = divider_y + 22
    legend_els = []
    for i, (lv, name, rng_txt) in enumerate(legend_items):
        lx = leg_start_x + i * leg_col_w
        glow_attr = ' filter="url(#peakGlow)"' if lv == 4 else ""
        swatch_stroke = "#2d2d2d" if lv == 0 else tier_stroke[lv]
        legend_els.append(
            f'<rect x="{lx}" y="{leg_y}" width="14" height="14" rx="2.2" fill="{tier_fill[lv]}" stroke="{swatch_stroke}" stroke-width="0.9"{glow_attr}/>'
            f'<text x="{lx + 20}" y="{leg_y + 6}" fill="#dedede" font-size="9.5" font-weight="700" letter-spacing="0.05em">{name}</text>'
            f'<text x="{lx + 20}" y="{leg_y + 16}" fill="#8c8c8c" font-size="9">{rng_txt}</text>'
        )

    # Bottom summary metrics (2-line architectural telemetry blocks matching stats.svg)
    stat_y_val = divider_y + 30
    stat_y_lbl = divider_y + 45
    stat_items = [
        (pad_x, f"{total:,}", "TOTAL"),
        (pad_x + 92, str(active_days), "ACTIVE DAYS"),
        (pad_x + 196, str(max_day), "PEAK DAY"),
        (pad_x + 286, f"{longest}d", "BEST STREAK"),
        (pad_x + 394, f"{current}d", "CURRENT"),
    ]
    stat_els = []
    for sx, sval, slbl in stat_items:
        stat_els.append(
            f'<text x="{sx}" y="{stat_y_val}" fill="#ffffff" font-size="16" font-weight="700" letter-spacing="-0.02em">{sval}</text>'
            f'<text x="{sx}" y="{stat_y_lbl}" fill="#8e8e8e" font-size="9" font-weight="600" letter-spacing="0.06em">{slbl}</text>'
        )

    scan_travel = grid_w + 110
    updated = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")

    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}">
  <defs>
    <style>
      text {{ font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono", monospace; }}

      /* Column-by-column entrance cascade (base stays visible for static renderers) */
      .col {{
        animation: colIn 460ms cubic-bezier(0.16, 1, 0.3, 1) backwards;
      }}
      @keyframes colIn {{
        0% {{ opacity: 0; transform: translateY(4px); }}
        100% {{ opacity: 1; transform: translateY(0); }}
      }}

      /* Weekly volume sparkbars rise in sync with their column */
      .wbar {{
        transform-box: fill-box;
        transform-origin: center bottom;
        animation: barRise 520ms cubic-bezier(0.16, 1, 0.3, 1) backwards;
      }}
      @keyframes barRise {{
        0% {{ opacity: 0; transform: scaleY(0); }}
        100% {{ opacity: 1; transform: scaleY(1); }}
      }}

      /* Orbital radar scanner gliding across the 365-day matrix */
      .scan-beam {{
        animation: scanSweep 7.6s cubic-bezier(0.45, 0.05, 0.55, 0.95) 1.4s infinite;
        opacity: 0;
      }}
      @keyframes scanSweep {{
        0% {{ transform: translateX(0px); opacity: 0; }}
        6% {{ opacity: 1; }}
        70% {{ transform: translateX({scan_travel}px); opacity: 1; }}
        78% {{ transform: translateX({scan_travel + 24}px); opacity: 0; }}
        100% {{ transform: translateX({scan_travel + 24}px); opacity: 0; }}
      }}

      /* High-activity subtle shimmer */
      .hi {{
        animation: hiShimmer 4.6s ease-in-out infinite;
      }}
      @keyframes hiShimmer {{
        0%, 100% {{ opacity: 1; }}
        50% {{ opacity: 0.86; }}
      }}

      /* Peak-day radiant starlight halo pulse (core stays 100% crisp white) */
      .pk-halo {{
        animation: pkGlow 3.2s ease-in-out infinite;
      }}
      @keyframes pkGlow {{
        0%, 100% {{ opacity: 0.34; }}
        50% {{ opacity: 0.88; }}
      }}

      /* Single max-day target reticle */
      .max-reticle {{
        animation: reticlePulse 2.6s ease-in-out infinite;
      }}
      @keyframes reticlePulse {{
        0%, 100% {{ opacity: 0.35; }}
        50% {{ opacity: 1; }}
      }}

      /* Live telemetry beacon in header */
      .beacon-ring {{
        transform-box: fill-box;
        transform-origin: center;
        animation: beaconSonar 2.8s cubic-bezier(0.16, 1, 0.3, 1) infinite;
      }}
      @keyframes beaconSonar {{
        0% {{ transform: scale(1); opacity: 0.85; }}
        75% {{ transform: scale(3.0); opacity: 0; }}
        100% {{ transform: scale(3.0); opacity: 0; }}
      }}

      /* Phase offsets for organic staggered shimmer */
      .p0 {{ animation-delay: 0s; }}
      .p1 {{ animation-delay: 1.1s; }}
      .p2 {{ animation-delay: 2.2s; }}
      .p3 {{ animation-delay: 3.1s; }}
      {"".join(col_delay_rules)}

      @media (prefers-reduced-motion: reduce) {{
        .col, .wbar, .scan-beam, .hi, .pk-halo, .max-reticle, .beacon-ring {{
          animation: none !important;
        }}
        .scan-beam {{ opacity: 0 !important; }}
        .pk-halo {{ opacity: 0.55 !important; }}
        .max-reticle {{ opacity: 0.85 !important; }}
      }}
    </style>

    <!-- Perceptually uniform high-contrast monochrome textures -->
    <!-- Level 1 (LOW): clearly elevated dark-slate with crisp stipple -->
    <pattern id="lv1" width="4" height="4" patternUnits="userSpaceOnUse">
      <rect width="4" height="4" fill="#323232"/>
      <circle cx="1.5" cy="1.5" r="0.85" fill="#686868"/>
    </pattern>

    <!-- Level 2 (MED): unmistakable mid-gray with crisp diagonal weave -->
    <pattern id="lv2" width="5" height="5" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
      <rect width="5" height="5" fill="#646464"/>
      <rect width="1.9" height="5" fill="#929292"/>
    </pattern>

    <!-- Level 3 (HIGH): bright silver with fine luminous dither -->
    <pattern id="lv3" width="4" height="4" patternUnits="userSpaceOnUse">
      <rect width="4" height="4" fill="#b4b4b4"/>
      <rect x="0" y="0" width="1.5" height="1.5" fill="#dcdcdc"/>
      <rect x="2" y="2" width="1.5" height="1.5" fill="#dcdcdc"/>
    </pattern>

    <!-- Subtle decorative corner halftone -->
    <pattern id="cornerDots" width="6" height="6" patternUnits="userSpaceOnUse">
      <circle cx="3" cy="3" r="0.75" fill="#242424"/>
    </pattern>

    <!-- Soft bounded starlight glow for peak contribution days -->
    <filter id="peakGlow" x="-60%" y="-60%" width="220%" height="220%">
      <feGaussianBlur stdDeviation="2.3" result="blur"/>
      <feMerge>
        <feMergeNode in="blur"/>
        <feMergeNode in="SourceGraphic"/>
      </feMerge>
    </filter>

    <!-- Scanner beam trailing gradient -->
    <linearGradient id="scanGrad" x1="0" y1="0" x2="1" y2="0">
      <stop offset="0%" stop-color="#ffffff" stop-opacity="0"/>
      <stop offset="62%" stop-color="#ffffff" stop-opacity="0.04"/>
      <stop offset="94%" stop-color="#ffffff" stop-opacity="0.16"/>
      <stop offset="100%" stop-color="#ffffff" stop-opacity="0.62"/>
    </linearGradient>

    <clipPath id="gridClip">
      <rect x="{grid_x - 2}" y="{grid_y - 3}" width="{grid_w + 4}" height="{bar_base_y - grid_y + 6}"/>
    </clipPath>
  </defs>

  <!-- Outer frame & viewfinder corner brackets -->
  <rect width="{W}" height="{H}" rx="10" fill="#000000" stroke="#282828" stroke-width="1"/>
  <path d="M1 18 V1 H18 M{W-18} 1 H{W-1} V18 M1 {H-18} V{H-1} H18 M{W-18} {H-1} H{W-1} V{H-18}" fill="none" stroke="#ffffff" stroke-width="1.5"/>

  <!-- Subtle halftone accent patch -->
  <rect x="{W-116}" y="10" width="100" height="30" fill="url(#cornerDots)" opacity="0.65"/>

  <!-- Header -->
  <circle class="beacon-ring" cx="{pad_x + 4}" cy="25" r="3" fill="none" stroke="#ffffff" stroke-width="1"/>
  <circle cx="{pad_x + 4}" cy="25" r="2.6" fill="#ffffff"/>
  <text x="{pad_x + 16}" y="29" fill="#ffffff" font-size="13" font-weight="700" letter-spacing="0.08em">CONTRIBUTIONS</text>
  <text x="{pad_x + 140}" y="29" fill="#8f8f8f" font-size="11" font-weight="500" letter-spacing="0.06em">· LAST 365 DAYS</text>
  <text x="{W - pad_x}" y="29" fill="#9a9a9a" font-size="10" text-anchor="end">SYNCED {updated}</text>
  <line x1="{pad_x}" y1="45" x2="{W - pad_x}" y2="45" stroke="#222222" stroke-width="1"/>

  <!-- Axes -->
  {''.join(month_labels)}
  {''.join(day_labels)}

  <!-- 53x7 Contribution matrix + aligned weekly volume sparkbars -->
  {''.join(week_groups)}

  <!-- Single max-day target reticle -->
  {max_reticle}

  <!-- Orbital radar scanner sweep (clipped cleanly to matrix + sparkbar bounds) -->
  <g clip-path="url(#gridClip)">
    <g class="scan-beam">
      <rect x="{grid_x - 68}" y="{grid_y - 2}" width="66" height="{bar_base_y - grid_y + 4}" fill="url(#scanGrad)"/>
      <line x1="{grid_x - 2}" y1="{grid_y - 1}" x2="{grid_x - 2}" y2="{bar_base_y + 1}" stroke="#ffffff" stroke-width="1.1" opacity="0.72"/>
      <rect x="{grid_x - 3.5}" y="{grid_y - 2.5}" width="3" height="2" fill="#ffffff" opacity="0.9"/>
      <rect x="{grid_x - 3.5}" y="{bar_base_y + 0.5}" width="3" height="2" fill="#ffffff" opacity="0.9"/>
    </g>
  </g>

  <!-- Footer divider -->
  <line x1="{pad_x}" y1="{divider_y}" x2="{W - pad_x}" y2="{divider_y}" stroke="#202020" stroke-width="1"/>

  <!-- Bottom summary metrics -->
  {''.join(stat_els)}

  <!-- Dashed separator echoing stats.svg -->
  <line x1="542" y1="{divider_y + 14}" x2="542" y2="{H - 16}" stroke="#222222" stroke-width="1" stroke-dasharray="3 3"/>

  <!-- High-contrast 5-tier intensity legend with dynamic thresholds -->
  {''.join(legend_els)}
</svg>
'''

def build_stats_svg(user):
    repos = user["repositories"]
    repo_count = repos["totalCount"]
    stars = sum(r["stargazerCount"] for r in repos["nodes"])
    cc = user["contributionsCollection"]
    commits = cc["totalCommitContributions"] + cc["restrictedContributionsCount"]
    prs = cc["totalPullRequestContributions"]
    all_days = [d for w in cc["contributionCalendar"]["weeks"] for d in w["contributionDays"]]
    active = sum(1 for d in all_days if d["contributionCount"] > 0)

    lang_bytes = Counter()
    for r in repos["nodes"]:
        for e in r["languages"]["edges"]:
            lang_bytes[e["node"]["name"]] += e["size"]
    top_langs = lang_bytes.most_common(5)
    total_bytes = sum(v for _, v in top_langs) or 1

    W, H = 920, 232
    patterns = ["solid", "url(#barHatch)", "url(#barDots)", "url(#barGrid)", "url(#barSparse)"]

    total_contribs = cc["contributionCalendar"]["totalContributions"]
    metrics = [
        ("Commits (365d)", str(commits), 34, 88),
        ("Pull requests", str(prs), 184, 88),
        ("Stars", str(stars), 334, 88),
        ("Public repos", str(repo_count), 34, 160),
        ("Active days", str(active), 184, 160),
        ("Contributions", str(total_contribs), 334, 160),
    ]
    metric_els = []
    for label, val, mx, my in metrics:
        metric_els.append(
            f'<text x="{mx}" y="{my}" fill="#ffffff" font-size="30" font-weight="700" letter-spacing="-0.02em">{val}</text>'
            f'<text x="{mx}" y="{my + 18}" fill="#7a7a7a" font-size="10">{label}</text>'
        )

    # Right language breakdown with pure B&W halftone/hatch bars
    lx = 478
    bar_w = 398
    lang_els = []
    for i, (name, sz) in enumerate(top_langs):
        pct = sz / total_bytes * 100
        y = 74 + i * 28
        fill = "#ffffff" if i == 0 else patterns[i % len(patterns)]
        fw = max(6, int(round(bar_w * (pct / 100.0))))
        lang_els.append(
            f'<text x="{lx}" y="{y}" fill="#e5e5e5" font-size="11" font-weight="700">{name}</text>'
            f'<text x="{lx + bar_w}" y="{y}" fill="#9a9a9a" font-size="10.5" text-anchor="end">{pct:.1f}%</text>'
            f'<rect x="{lx}" y="{y + 6}" width="{bar_w}" height="8" rx="1.5" fill="#101010" stroke="#282828" stroke-width="0.7"/>'
            f'<rect x="{lx}" y="{y + 6}" width="{fw}" height="8" rx="1.5" fill="{fill}"/>'
        )

    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}">
  <defs>
    <style>
      text {{ font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono", monospace; }}
    </style>
    <pattern id="barHatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
      <rect width="6" height="6" fill="#2a2a2a"/>
      <rect width="3.2" height="6" fill="#d4d4d4"/>
    </pattern>
    <pattern id="barDots" width="5" height="5" patternUnits="userSpaceOnUse">
      <rect width="5" height="5" fill="#262626"/>
      <circle cx="2.5" cy="2.5" r="1.4" fill="#c8c8c8"/>
    </pattern>
    <pattern id="barGrid" width="4" height="4" patternUnits="userSpaceOnUse">
      <rect width="4" height="4" fill="#1a1a1a"/>
      <rect x="0" y="0" width="2" height="2" fill="#9a9a9a"/>
      <rect x="2" y="2" width="2" height="2" fill="#9a9a9a"/>
    </pattern>
    <pattern id="barSparse" width="4" height="4" patternUnits="userSpaceOnUse">
      <rect width="4" height="4" fill="#181818"/>
      <circle cx="1.5" cy="1.5" r="0.9" fill="#888888"/>
    </pattern>
  </defs>

  <rect width="{W}" height="{H}" rx="10" fill="#000000" stroke="#2c2c2c" stroke-width="1"/>
  <path d="M1 18 V1 H18 M{W-18} 1 H{W-1} V18 M1 {H-18} V{H-1} H18 M{W-18} {H-1} H{W-1} V{H-18}" fill="none" stroke="#ffffff" stroke-width="1.5"/>

  <text x="34" y="30" fill="#ffffff" font-size="13" font-weight="700" letter-spacing="0.06em">GitHub stats</text>
  <text x="{lx}" y="30" fill="#ffffff" font-size="13" font-weight="700" letter-spacing="0.06em">Top languages</text>
  <line x1="34" y1="44" x2="{W - 34}" y2="44" stroke="#222222" stroke-width="1"/>
  <line x1="448" y1="54" x2="448" y2="{H - 22}" stroke="#1f1f1f" stroke-width="1" stroke-dasharray="3 3"/>

  {''.join(metric_els)}
  {''.join(lang_els)}
</svg>
'''

def main():
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    user = fetch_graphql()
    contrib_svg = build_contributions_svg(user)
    stats_svg = build_stats_svg(user)
    (ASSETS_DIR / "contributions.svg").write_text(contrib_svg, encoding="utf-8")
    (ASSETS_DIR / "stats.svg").write_text(stats_svg, encoding="utf-8")
    print(f"Wrote assets/contributions.svg ({len(contrib_svg):,} bytes)")
    print(f"Wrote assets/stats.svg ({len(stats_svg):,} bytes)")

if __name__ == "__main__":
    main()
