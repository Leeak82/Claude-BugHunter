#!/usr/bin/env python3
"""Generate a self-hosted star-history chart (light + dark SVG).

Why this exists: star-history.com and starchart.cc are third-party services that
return 500s and rate-limit errors, which silently blanks the README chart. This
renders the same chart from GitHub's own API and commits the result, so the
README has no external runtime dependency.

Why the history endpoint: the old stargazers list endpoint
(GET /repos/{owner}/{repo}/stargazers) was restricted in July 2026 to a repo's
own admins and collaborators, so a fork can no longer read another repo's
stargazer list (it answers 404). The stargazers/history endpoint
(GET /repos/{owner}/{repo}/stargazers/history, added Sep 2026) returns weekly
star counts with a per-day breakdown for any public repo, no token needed, and
the full history is preserved. No PAT, no secret, no `gh` login required.

Usage:
    python3 scripts/gen_star_history.py [owner/repo]

Writes assets/star-history-light.svg and assets/star-history-dark.svg.
"""
import json
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

REPO = sys.argv[1] if len(sys.argv) > 1 else "elementalsouls/Claude-BugHunter"
OUT = Path(__file__).resolve().parent.parent / "assets"

# Validated with the dataviz palette validator against GitHub's real surfaces:
# light #ffffff, dark #0d1117 — lightness band, chroma floor and contrast all PASS.
THEMES = {
    "light": dict(accent="#c81e3c", ink="#1f2328", muted="#59636e",
                  grid="#d1d9e0", surface="none"),
    "dark":  dict(accent="#ff2d4f", ink="#e6edf3", muted="#9198a1",
                  grid="#2a313c", surface="none"),
}

W, H = 840, 400
PAD_L, PAD_R, PAD_T, PAD_B = 62, 30, 30, 44


def fetch_daily_counts(repo):
    """Per-day star counts from GitHub's stargazers/history endpoint.

    Returns {date_str: stars_that_day}. The endpoint pages 30 weeks at a
    time, most recent week first; each week has a `week` unix timestamp
    (Sunday) and a 7-entry `days` array (Sun..Sat). No token needed.
    """
    base = f"https://api.github.com/repos/{repo}/stargazers/history?per_page=30"
    weeks, page = [], 1
    while True:
        req = urllib.request.Request(
            f"{base}&page={page}",
            headers={"Accept": "application/vnd.github+json",
                     "User-Agent": "star-history-chart"},
        )
        try:
            with urllib.request.urlopen(req) as r:
                data = json.load(r)
        except urllib.error.HTTPError as e:
            sys.exit(f"stargazers history fetch failed at page {page}: HTTP {e.code}")
        except urllib.error.URLError as e:
            sys.exit(f"stargazers history fetch failed at page {page}: {e.reason}")
        # Distinguish a real end-of-data (empty page) from a transient
        # failure (non-200 aborts above). Without this, a failed page
        # looks like "no more stars" and we'd render+commit a truncated chart
        # with a lower count. Abort instead, leaving the committed SVGs intact.
        if not data:
            break
        weeks.extend(data)
        if len(data) < 30:
            break
        page += 1
        if page > 100:  # sanity ceiling; a repo would need ~60 years of weeks
            sys.exit("stargazers history pagination exceeded 100 pages")
    daily = {}
    for w in sorted(weeks, key=lambda x: x["week"]):
        start = datetime.fromtimestamp(w["week"], tz=timezone.utc)
        for i, n in enumerate(w["days"]):
            if n:
                d = (start + timedelta(days=i)).strftime("%Y-%m-%d")
                daily[d] = daily.get(d, 0) + n
    return daily


def build_series(daily):
    """Cumulative count per day."""
    series, total = [], 0
    for d in sorted(daily):
        total += daily[d]
        series.append((datetime.strptime(d, "%Y-%m-%d").replace(tzinfo=timezone.utc), total))
    return series


def nice_ticks(hi, count=4):
    """Round y-axis ticks to a readable step."""
    raw = hi / count
    mag = 10 ** (len(str(int(raw))) - 1)
    for m in (1, 2, 2.5, 5, 10):
        if mag * m >= raw:
            step = mag * m
            break
    else:
        step = mag * 10
    # the top tick must be >= hi, or the series escapes the plot area
    ticks, v = [], 0
    while v < hi:
        ticks.append(int(v))
        v += step
    ticks.append(int(v))
    return ticks


def esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def render(series, theme_name):
    t = THEMES[theme_name]
    t0, t1 = series[0][0], series[-1][0]
    span = max((t1 - t0).total_seconds(), 1)
    hi = series[-1][1]
    ticks = nice_ticks(hi)
    ymax = ticks[-1]

    def X(dt):
        return PAD_L + (dt - t0).total_seconds() / span * (W - PAD_L - PAD_R)

    def Y(v):
        return H - PAD_B - (v / ymax) * (H - PAD_T - PAD_B)

    pts = [(X(d), Y(v)) for d, v in series]
    line = "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in pts)
    area = line + f" L{pts[-1][0]:.1f},{H - PAD_B} L{pts[0][0]:.1f},{H - PAD_B} Z"

    font = ("system-ui,-apple-system,'Segoe UI',Roboto,"
            "'Helvetica Neue',Arial,sans-serif")
    o = []
    a = o.append
    a(f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
      f'viewBox="0 0 {W} {H}" role="img" '
      f'aria-label="Star history for {esc(REPO)}: {hi} stars as of {t1:%d %b %Y}">')
    a(f'<title>Star history for {esc(REPO)}</title>')
    a(f'<defs><linearGradient id="fill-{theme_name}" x1="0" y1="0" x2="0" y2="1">'
      f'<stop offset="0%" stop-color="{t["accent"]}" stop-opacity="0.22"/>'
      f'<stop offset="100%" stop-color="{t["accent"]}" stop-opacity="0.02"/>'
      f'</linearGradient></defs>')

    # recessive grid + y labels (tabular figures so digits align)
    for v in ticks:
        y = Y(v)
        a(f'<line x1="{PAD_L}" y1="{y:.1f}" x2="{W - PAD_R}" y2="{y:.1f}" '
          f'stroke="{t["grid"]}" stroke-width="1"/>')
        a(f'<text x="{PAD_L - 12}" y="{y + 4:.1f}" text-anchor="end" font-family="{font}" '
          f'font-size="12" font-variant-numeric="tabular-nums" fill="{t["muted"]}">{v:,}</text>')

    # x labels: first, middle, last — anchored so the outer two never overrun the canvas
    xlabels = ((series[0][0], "start"), (series[len(series) // 2][0], "middle"), (t1, "end"))
    for dt, anchor in xlabels:
        x = X(dt)
        if anchor == "start":
            x -= 4
        elif anchor == "end":
            x += 4
        a(f'<text x="{x:.1f}" y="{H - PAD_B + 22:.1f}" text-anchor="{anchor}" '
          f'font-family="{font}" font-size="12" fill="{t["muted"]}">{dt:%d %b %Y}</text>')

    a(f'<path d="{area}" fill="url(#fill-{theme_name})"/>')
    a(f'<path d="{line}" fill="none" stroke="{t["accent"]}" stroke-width="2" '
      f'stroke-linejoin="round" stroke-linecap="round"/>')

    # emphasised endpoint — the only labelled point
    ex, ey = pts[-1]
    a(f'<circle cx="{ex:.1f}" cy="{ey:.1f}" r="4.5" fill="{t["accent"]}"/>')
    lx = min(ex + 12, W - PAD_R - 4)
    anchor = "end" if ex + 12 > W - PAD_R - 60 else "start"
    a(f'<text x="{lx:.1f}" y="{max(ey - 12, PAD_T + 12):.1f}" text-anchor="{anchor}" '
      f'font-family="{font}" font-size="15" font-weight="600" '
      f'font-variant-numeric="tabular-nums" fill="{t["ink"]}">{hi:,} stars</text>')

    # title names the series, so no legend box is needed
    a(f'<text x="{PAD_L}" y="20" font-family="{font}" font-size="13" '
      f'font-weight="600" fill="{t["ink"]}">{esc(REPO)} — stars over time</text>')
    a("</svg>")
    return "\n".join(o)


def main():
    print(f"fetching star history for {REPO} …")
    daily = fetch_daily_counts(REPO)
    if not daily:
        sys.exit("no star history data returned")
    series = build_series(daily)
    total = series[-1][1]
    print(f"  {total:,} stars, {series[0][0]:%Y-%m-%d} → {series[-1][0]:%Y-%m-%d}")
    OUT.mkdir(exist_ok=True)
    for name in THEMES:
        p = OUT / f"star-history-{name}.svg"
        p.write_text(render(series, name))
        print(f"  wrote {p.relative_to(OUT.parent)} ({p.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
