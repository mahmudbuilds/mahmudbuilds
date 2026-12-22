"""Generate pure black-and-white halftone/dithered GitHub stats & commit matrix SVGs."""
import datetime
import json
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

def level_num(lvl):
    return {
        "NONE": 0,
        "FIRST_QUARTILE": 1,
        "SECOND_QUARTILE": 2,
        "THIRD_QUARTILE": 3,
        "FOURTH_QUARTILE": 4,
    }.get(lvl, 0)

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
    total = cal["totalContributions"]
    active_days = sum(1 for d in all_days if d["contributionCount"] > 0)
    max_day = max((d["contributionCount"] for d in all_days), default=0)
    longest, current = compute_streaks(all_days)

    cell = 13
    gap = 3
    step = cell + gap
    num_weeks = len(weeks)
    grid_w = num_weeks * step - gap
    W = 944
    label_w = 28
    pad_x = (W - (label_w + grid_w)) // 2
    grid_x = pad_x + label_w
    grid_y = 74
    H = 266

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
                f'<text x="{grid_x + wi * step}" y="{grid_y - 10}" fill="#8a8a8a" font-size="10" letter-spacing="0.08em">{dt.strftime("%b").upper()}</text>'
            )

    rects = []
    for wi, w in enumerate(weeks):
        for di, d in enumerate(w["contributionDays"]):
            lv = level_num(d["contributionLevel"])
            x = grid_x + wi * step
            y = grid_y + di * step
            fill = {
                0: "#0d0d0d",
                1: "url(#ht1)",
                2: "url(#ht2)",
                3: "url(#ht3)",
                4: "#ffffff",
            }[lv]
            stroke = "#1f1f1f" if lv == 0 else ("#3a3a3a" if lv < 3 else "#888888")
            if lv == 4:
                stroke = "#ffffff"
            title = f"{d['date']}: {d['contributionCount']} contribution{'s' if d['contributionCount'] != 1 else ''}"
            rects.append(
                f'<rect x="{x}" y="{y}" width="{cell}" height="{cell}" rx="2" fill="{fill}" stroke="{stroke}" stroke-width="0.7"><title>{title}</title></rect>'
            )

    # Legend
    leg_x = W - pad_x - 156
    leg_y = H - 30
    leg_cells = []
    for i, fill in enumerate(["#0d0d0d", "url(#ht1)", "url(#ht2)", "url(#ht3)", "#ffffff"]):
        sc = "#2a2a2a" if i == 0 else ("#ffffff" if i == 4 else "#555555")
        leg_cells.append(
            f'<rect x="{leg_x + 40 + i * 16}" y="{leg_y - 9}" width="11" height="11" rx="2" fill="{fill}" stroke="{sc}" stroke-width="0.7"/>'
        )

    day_labels = [
        f'<text x="{pad_x}" y="{grid_y + 1 * step + 10}" fill="#666666" font-size="9">MON</text>',
        f'<text x="{pad_x}" y="{grid_y + 3 * step + 10}" fill="#666666" font-size="9">WED</text>',
        f'<text x="{pad_x}" y="{grid_y + 5 * step + 10}" fill="#666666" font-size="9">FRI</text>',
    ]

    updated = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")

    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}">
  <defs>
    <style>
      text {{ font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono", monospace; }}
    </style>
    <!-- Pure B&W halftone / dither patterns for commit intensity -->
    <pattern id="ht1" width="4" height="4" patternUnits="userSpaceOnUse">
      <rect width="4" height="4" fill="#171717"/>
      <circle cx="1" cy="1" r="0.9" fill="#6b6b6b"/>
    </pattern>
    <pattern id="ht2" width="4" height="4" patternUnits="userSpaceOnUse">
      <rect width="4" height="4" fill="#2e2e2e"/>
      <circle cx="1" cy="1" r="1.0" fill="#a8a8a8"/>
      <circle cx="3" cy="3" r="1.0" fill="#a8a8a8"/>
    </pattern>
    <pattern id="ht3" width="4" height="4" patternUnits="userSpaceOnUse">
      <rect width="4" height="4" fill="#cfcfcf"/>
      <rect x="0" y="0" width="1.2" height="1.2" fill="#3a3a3a"/>
      <rect x="2" y="2" width="1.2" height="1.2" fill="#3a3a3a"/>
    </pattern>
    <pattern id="cornerDots" width="6" height="6" patternUnits="userSpaceOnUse">
      <circle cx="3" cy="3" r="0.8" fill="#262626"/>
    </pattern>
  </defs>

  <rect width="{W}" height="{H}" rx="10" fill="#000000" stroke="#2c2c2c" stroke-width="1"/>
  <!-- Corner brackets -->
  <path d="M1 18 V1 H18 M{W-18} 1 H{W-1} V18 M1 {H-18} V{H-1} H18 M{W-18} {H-1} H{W-1} V{H-18}" fill="none" stroke="#ffffff" stroke-width="1.5"/>

  <!-- Subtle halftone corner patch -->
  <rect x="{W-110}" y="12" width="96" height="32" fill="url(#cornerDots)" opacity="0.7"/>

  <!-- Header -->
  <text x="{pad_x}" y="30" fill="#ffffff" font-size="13" font-weight="700" letter-spacing="0.06em">Contributions · Last 365 days</text>
  <text x="{W - pad_x}" y="30" fill="#7a7a7a" font-size="10" text-anchor="end">Updated {updated}</text>
  <line x1="{pad_x}" y1="44" x2="{W - pad_x}" y2="44" stroke="#222222" stroke-width="1"/>

  {''.join(month_labels)}
  {''.join(day_labels)}
  {''.join(rects)}

  <line x1="{pad_x}" y1="{H - 52}" x2="{W - pad_x}" y2="{H - 52}" stroke="#1c1c1c" stroke-width="1"/>

  <!-- Bottom summary -->
  <text x="{pad_x}" y="{H - 28}" fill="#ffffff" font-size="11" font-weight="700">{total}</text>
  <text x="{pad_x + 32}" y="{H - 28}" fill="#7a7a7a" font-size="10">total</text>

  <text x="{pad_x + 96}" y="{H - 28}" fill="#ffffff" font-size="11" font-weight="700">{active_days}</text>
  <text x="{pad_x + 128}" y="{H - 28}" fill="#7a7a7a" font-size="10">active days</text>

  <text x="{pad_x + 234}" y="{H - 28}" fill="#ffffff" font-size="11" font-weight="700">{max_day}</text>
  <text x="{pad_x + 260}" y="{H - 28}" fill="#7a7a7a" font-size="10">max in a day</text>

  <text x="{pad_x + 372}" y="{H - 28}" fill="#ffffff" font-size="11" font-weight="700">{longest}d</text>
  <text x="{pad_x + 398}" y="{H - 28}" fill="#7a7a7a" font-size="10">longest streak</text>

  <text x="{pad_x + 522}" y="{H - 28}" fill="#ffffff" font-size="11" font-weight="700">{current}d</text>
  <text x="{pad_x + 548}" y="{H - 28}" fill="#7a7a7a" font-size="10">current</text>

  <!-- Monochrome legend -->
  <text x="{leg_x}" y="{leg_y}" fill="#7a7a7a" font-size="9">Less</text>
  {''.join(leg_cells)}
  <text x="{leg_x + 124}" y="{leg_y}" fill="#7a7a7a" font-size="9">More</text>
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
