#!/usr/bin/env python3
"""Regenerate the profile statistics images from the account's repositories.

Reads every repository the authenticated user owns (public and private,
forks and archived ones left out) through `gh api graphql` and writes
github-profile-stats.svg and github-profile-stats-dark.svg.

Type and platform come from plain topics set on each repository:
  type:      app, library, cli, automation, website   (at least one; when a
             repository has several, the first in this order counts)
  platform:  macos, ios, web, linux, android           (any number)

This repository is public and so are its workflow logs, so the script
prints totals only. Repository names are printed only with --names, which
is meant for a local run.
"""

import argparse
import json
import math
import subprocess
import sys
from pathlib import Path

KINDS = [  # display order; also decides a repository's type when it has several type topics
    ("app", "Apps"),
    ("library", "Libraries"),
    ("cli", "Command line tools"),
    ("automation", "Automation and setup"),
    ("website", "Websites and services"),
]
PLATFORMS = [
    ("macos", "macOS"),
    ("ios", "iOS"),
    ("web", "Web"),
    ("linux", "Linux"),
    ("android", "Android"),
]
MAX_ROWS = 5
TOP_LANGUAGES = 4

# language: (light, dark)
LANGUAGE_COLORS = {
    "Swift": ("#F05138", "#F05138"),
    "TypeScript": ("#3178C6", "#4C8FDB"),
    "Python": ("#F5C211", "#FFD43B"),
    "Kotlin": ("#7F52FF", "#A97BFF"),
    "JavaScript": ("#C9A700", "#F1E05A"),
    "Shell": ("#4E9A06", "#89E051"),
    "Go": ("#00ADD8", "#29BEB0"),
    "HTML": ("#E34C26", "#F06A45"),
    "Ruby": ("#CC342D", "#E0554E"),
}
FALLBACK_COLORS = [("#00b894", "#00a888"), ("#d6336c", "#e8590c")]
OTHER_COLOR = ("#a3a8b0", "#6b7280")

QUERY = """
query($cursor: String) {
  viewer {
    repositories(first: 100, after: $cursor, ownerAffiliations: OWNER,
                 isFork: false, isArchived: false) {
      pageInfo { hasNextPage endCursor }
      nodes {
        name
        isPrivate
        repositoryTopics(first: 50) { nodes { topic { name } } }
        languages(first: 100) { edges { size node { name } } }
      }
    }
  }
}
"""


def fetch_repositories():
    repos, cursor = [], None
    while True:
        cmd = ["gh", "api", "graphql", "-f", "query=" + QUERY]
        if cursor:
            cmd += ["-f", "cursor=" + cursor]
        out = subprocess.run(cmd, check=True, capture_output=True, text=True).stdout
        page = json.loads(out)["data"]["viewer"]["repositories"]
        for node in page["nodes"]:
            repos.append({
                "name": node["name"],
                "private": node["isPrivate"],
                "topics": [t["topic"]["name"] for t in node["repositoryTopics"]["nodes"]],
                "languages": {e["node"]["name"]: e["size"] for e in node["languages"]["edges"]},
            })
        if not page["pageInfo"]["hasNextPage"]:
            return repos
        cursor = page["pageInfo"]["endCursor"]


def collect(repos):
    kinds = {key: 0 for key, _ in KINDS}
    platforms = {key: 0 for key, _ in PLATFORMS}
    languages = {}
    unlabelled = []
    for repo in repos:
        kind = next((key for key, _ in KINDS if key in repo["topics"]), None)
        if kind:
            kinds[kind] += 1
        else:
            unlabelled.append(repo["name"])
        for topic in set(repo["topics"]):
            if topic in platforms:
                platforms[topic] += 1
        for language, size in repo["languages"].items():
            languages[language] = languages.get(language, 0) + size

    def rows(table, counts):
        named = [(label, counts[key]) for key, label in table if counts[key] > 0]
        return sorted(named, key=lambda row: -row[1])[:MAX_ROWS]  # stable: ties keep display order

    total = sum(languages.values()) or 1
    ranked = sorted(languages.items(), key=lambda item: -item[1])[:TOP_LANGUAGES]
    shares = [(name, math.floor(100 * size / total + 0.5)) for name, size in ranked]
    shares = [(name, share) for name, share in shares if share > 0]
    other = 100 - sum(share for _, share in shares)
    if other > 0:
        shares.append(("Other", other))

    return {
        "total": len(repos),
        "public": sum(1 for repo in repos if not repo["private"]),
        "kinds": rows(KINDS, kinds),
        "platforms": rows(PLATFORMS, platforms),
        "languages": shares,
        "unlabelled": unlabelled,
    }


def num(value):
    """Format a coordinate: whole numbers bare, others with one decimal."""
    rounded = round(value, 1)
    return str(int(rounded)) if rounded == int(rounded) else f"{rounded:.1f}"


def bar_rows(rows, z, label_x, bar_x, unit, top):
    radius = z["bar"] / 3
    side = z["bar"] - 2 * radius
    r = num(radius)
    lines = []
    for index, (label, count) in enumerate(rows):
        row_top = top + z["row"] * index
        baseline = num(row_top + round(z["bar"] / 2 + z["label"] * 0.36))
        width = unit * count
        inner = num(max(width - radius, 0))
        lines.append(f'<text class="l" x="{label_x}" y="{baseline}">{label}</text>')
        lines.append(f'<path class="bar" d="M{bar_x} {row_top}h{inner}a{r} {r} 0 0 1 {r} {r}'
                     f'v{num(side)}a{r} {r} 0 0 1-{r} {r}h-{inner}z"/>')
        lines.append(f'<text class="v" x="{num(bar_x + width + z["value_gap"])}" y="{baseline}">{count}</text>')
    return lines


def language_colors(languages):
    fallbacks = iter(FALLBACK_COLORS)
    colors = []
    for name, _ in languages:
        if name == "Other":
            colors.append(OTHER_COLOR)
        else:
            colors.append(LANGUAGE_COLORS.get(name) or next(fallbacks, OTHER_COLOR))
    return colors


def segment_classes(languages):
    return ["s0" if name == "Other" else f"s{index + 1}" for index, (name, _) in enumerate(languages)]


def color_rule(languages, colors, theme):
    return "".join(f".{cls}{{fill:{color[theme]}}}"
                   for cls, color in zip(segment_classes(languages), colors))


# Layout sizes in pixels. The image has no frame or outer padding: its content
# touches the edges, so the page it sits on supplies the spacing. The README
# shows it at full width, which is 846 px on a desktop profile page; at that
# width the text matches GitHub's own sizes (14 px like repository names, 12 px
# like descriptions).
LAYOUT = dict(
    width=846, hero=32, label=14, head=12, note=12, hero_dx=8, sec_dx=6,
    hero_rule=22, rule_head=28, head_row=18, row=26, bar=11, value_gap=8, rows_block=164,
    col2=462, type_bar=168, platform_bar=72, type_max=240, platform_max=260, unit_max=20,
    lang_gap=13, lang_bar=12, legend_gap=28, swatch=10, swatch_text=16, legend_step=170,
    note_gap=24,
)


def render(stats, dark):
    z = LAYOUT
    kinds, platforms, languages = stats["kinds"], stats["platforms"], stats["languages"]
    colors = language_colors(languages)
    classes = segment_classes(languages)

    # One scale for both columns so their bars compare; shrink it when a count outgrows its column.
    unit = min([float(z["unit_max"])]
               + [z["type_max"] / count for _, count in kinds[:1]]
               + [z["platform_max"] / count for _, count in platforms[:1]])

    desc = (
        f'{stats["total"]} repositories, {stats["public"]} public. '
        "By type: " + ", ".join(f"{count} {label.lower()}" for label, count in kinds) + ". "
        "By platform: " + ", ".join(f"{label} {count}" for label, count in platforms) + ". "
        "Code by language: " + ", ".join(
            f'{"other" if name == "Other" else name} {share}%' for name, share in languages) + "."
    )

    style = [
        'text{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","Noto Sans",Helvetica,Arial,sans-serif;fill:#191919}',
        ".sec{fill:#666666}",
        f".hero{{font-size:{z['hero']}px;font-weight:700}}",
        f".h{{font-size:{z['head']}px;font-weight:600;letter-spacing:.06em;text-transform:uppercase;fill:#666666}}",
        f".l{{font-size:{z['label']}px}}",
        f".v{{font-size:{z['label']}px;font-weight:600}}",
        f".n{{font-size:{z['note']}px;fill:#666666}}",
        ".rule{stroke:#e6e8ec}",
        ".bar{fill:#257de0}",
        color_rule(languages, colors, 0),
    ]
    if dark:
        style += [
            "text{fill:#efefef}",
            ".sec,.h,.n{fill:#9c9c9c}",
            ".rule{stroke:#262c34}",
            ".bar{fill:#338ced}",
            color_rule(languages, colors, 1),
        ]

    width = z["width"]
    hero_y = math.ceil(z["hero"] * 0.76)  # baseline that keeps the figures' tops inside the image
    rule1 = hero_y + z["hero_rule"]
    head1 = rule1 + z["rule_head"]
    rule2 = head1 + z["rows_block"]
    head2 = rule2 + z["rule_head"]
    lang_y = head2 + z["lang_gap"]
    swatch_y = lang_y + z["legend_gap"]
    legend_y = swatch_y + z["swatch"]
    note_y = legend_y + z["note_gap"]
    height = note_y + math.ceil(z["note"] * 0.25)  # room for descenders
    col2 = z["col2"]

    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-labelledby="t d">',
        '<title id="t">Repository statistics</title>',
        f'<desc id="d">{desc}</desc>',
        "<style>",
        *style,
        "</style>",
        f'<text x="0" y="{hero_y}"><tspan class="hero">{stats["total"]}</tspan>'
        f'<tspan class="l" dx="{z["hero_dx"]}">repositories</tspan>'
        f'<tspan class="l sec" dx="{z["sec_dx"]}">· {stats["public"]} public</tspan></text>',
        f'<line class="rule" x1="0" x2="{width}" y1="{rule1}" y2="{rule1}"/>',
        f'<text class="h" x="0" y="{head1}">By type</text>',
        *bar_rows(kinds, z, 0, z["type_bar"], unit, head1 + z["head_row"]),
        f'<text class="h" x="{col2}" y="{head1}">By platform</text>',
        *bar_rows(platforms, z, col2, col2 + z["platform_bar"], unit, head1 + z["head_row"]),
        f'<line class="rule" x1="0" x2="{width}" y1="{rule2}" y2="{rule2}"/>',
        f'<text class="h" x="0" y="{head2}">Code by language</text>',
        f'<clipPath id="c"><rect x="0" y="{lang_y}" width="{width}" height="{z["lang_bar"]}" '
        f'rx="{num(z["lang_bar"] * 2 / 7)}"/></clipPath><g clip-path="url(#c)">',
    ]

    gap = 2
    usable = width - gap * (len(languages) - 1)
    x = 0.0
    for cls, (_, share) in zip(classes, languages):
        segment = usable * share / 100
        out.append(f'<rect class="{cls}" x="{x:.1f}" y="{lang_y}" width="{segment:.1f}" height="{z["lang_bar"]}"/>')
        x += segment + gap
    out.append("</g>")

    for index, (cls, (name, share)) in enumerate(zip(classes, languages)):
        left = z["legend_step"] * index
        out.append(f'<rect class="{cls}" x="{left}" y="{swatch_y}" width="{z["swatch"]}" height="{z["swatch"]}" rx="2"/>')
        out.append(f'<text class="l" x="{left + z["swatch_text"]}" y="{legend_y}">{name} '
                   f'<tspan class="v" dx="2">{share}%</tspan></text>')

    out.append(f'<text class="n" x="0" y="{note_y}">Totals across public and private repositories. '
               "A project can target more than one platform.</text>")
    out.append("</svg>")
    return "\n".join(out)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out", type=Path, default=Path(__file__).resolve().parent.parent,
                        help="folder to write the two images into (default: the repository root)")
    parser.add_argument("--labels", type=Path,
                        help="JSON file of {repository: [topics]} that adds to the topics on GitHub; "
                             "it names private repositories, so keep it out of this repository")
    parser.add_argument("--names", action="store_true",
                        help="print the names of repositories without a type topic (local runs only)")
    parser.add_argument("--allow-unlabelled", action="store_true",
                        help="write the images even when some repositories have no type topic")
    parser.add_argument("--expect-private", action="store_true",
                        help="stop if no private repository is visible, which means the token "
                             "cannot see them and the totals would be wrong")
    args = parser.parse_args()

    repos = fetch_repositories()
    if args.expect_private and not any(repo["private"] for repo in repos):
        print("No private repository is visible to this token; not writing.", file=sys.stderr)
        return 1
    if args.labels:
        extra = json.loads(args.labels.read_text())
        for repo in repos:
            repo["topics"] = repo["topics"] + extra.get(repo["name"], [])

    stats = collect(repos)
    unlabelled = stats["unlabelled"]
    if unlabelled:
        print(f"{len(unlabelled)} of {stats['total']} repositories have no type topic (app, library, cli, automation or website).",
              file=sys.stderr)
        if args.names:
            print("\n".join(sorted(unlabelled)), file=sys.stderr)
        if not args.allow_unlabelled:
            return 1

    changed = 0
    for filename, dark in (("github-profile-stats.svg", False), ("github-profile-stats-dark.svg", True)):
        path = args.out / filename
        content = render(stats, dark)
        if not path.exists() or path.read_text() != content:
            path.write_text(content)
            changed += 1
    print(f"{stats['total']} repositories, {stats['public']} public; {changed} image(s) changed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
