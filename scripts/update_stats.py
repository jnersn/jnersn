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


def bar_rows(rows, label_x, bar_x, unit):
    lines = []
    for index, (label, count) in enumerate(rows):
        top = 135 + 28 * index
        baseline = top + 11
        width = unit * count
        inner = num(max(width - 4, 0))
        lines.append(f'<text class="l" x="{label_x}" y="{baseline}">{label}</text>')
        lines.append(f'<path class="bar" d="M{bar_x} {top}h{inner}a4 4 0 0 1 4 4v4a4 4 0 0 1-4 4h-{inner}z"/>')
        lines.append(f'<text class="v" x="{num(bar_x + width + 8)}" y="{baseline}">{count}</text>')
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


def render(stats, dark):
    kinds, platforms, languages = stats["kinds"], stats["platforms"], stats["languages"]
    colors = language_colors(languages)
    classes = segment_classes(languages)

    # One scale for both columns so their bars compare; shrink it when a count outgrows its column.
    unit = min([20.0]
               + [200 / count for _, count in kinds[:1]]
               + [240 / count for _, count in platforms[:1]])

    desc = (
        f'{stats["total"]} repositories, {stats["public"]} public. '
        "By type: " + ", ".join(f"{count} {label.lower()}" for label, count in kinds) + ". "
        "By platform: " + ", ".join(f"{label} {count}" for label, count in platforms) + ". "
        "Code by language: " + ", ".join(
            f'{"other" if name == "Other" else name} {share}%' for name, share in languages) + "."
    )

    style = [
        ".bg{fill:#ffffff;stroke:#d9dde3}",
        'text{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","Noto Sans",Helvetica,Arial,sans-serif;fill:#191919}',
        ".sec{fill:#666666}",
        ".hero{font-size:34px;font-weight:700}",
        ".h{font-size:12px;font-weight:600;letter-spacing:.06em;text-transform:uppercase;fill:#666666}",
        ".l{font-size:14px}",
        ".v{font-size:14px;font-weight:600}",
        ".n{font-size:12px;fill:#666666}",
        ".rule{stroke:#e6e8ec}",
        ".bar{fill:#257de0}",
        color_rule(languages, colors, 0),
    ]
    if dark:
        style += [
            ".bg{fill:#0d1117;stroke:#30363d}",
            "text{fill:#efefef}",
            ".sec,.h,.n{fill:#9c9c9c}",
            ".rule{stroke:#262c34}",
            ".bar{fill:#338ced}",
            color_rule(languages, colors, 1),
        ]

    out = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="840" height="424" viewBox="0 0 840 424" role="img" aria-labelledby="t d">',
        '<title id="t">Repository statistics</title>',
        f'<desc id="d">{desc}</desc>',
        "<style>",
        *style,
        "</style>",
        '<rect class="bg" x=".5" y=".5" width="839" height="423" rx="12"/>',
        f'<text x="32" y="62"><tspan class="hero">{stats["total"]}</tspan>'
        '<tspan class="l" dx="8">repositories</tspan>'
        f'<tspan class="l sec" dx="6">· {stats["public"]} public</tspan></text>',
        '<line class="rule" x1="32" x2="808" y1="86" y2="86"/>',
        '<text class="h" x="32" y="116">By type</text>',
        *bar_rows(kinds, 32, 200, unit),
        '<text class="h" x="456" y="116">By platform</text>',
        *bar_rows(platforms, 456, 528, unit),
        '<line class="rule" x1="32" x2="808" y1="292" y2="292"/>',
        '<text class="h" x="32" y="322">Code by language</text>',
        '<clipPath id="c"><rect x="32" y="336" width="776" height="14" rx="4"/></clipPath><g clip-path="url(#c)">',
    ]

    gap = 2
    usable = 776 - gap * (len(languages) - 1)
    x = 32.0
    for cls, (_, share) in zip(classes, languages):
        width = usable * share / 100
        out.append(f'<rect class="{cls}" x="{x:.1f}" y="336" width="{width:.1f}" height="14"/>')
        x += width + gap
    out.append("</g>")

    for index, (cls, (name, share)) in enumerate(zip(classes, languages)):
        left = 32 + 155 * index
        out.append(f'<rect class="{cls}" x="{left}" y="366" width="10" height="10" rx="2"/>')
        out.append(f'<text class="l" x="{left + 16}" y="376">{name} <tspan class="v" dx="2">{share}%</tspan></text>')

    out.append('<text class="n" x="32" y="402">Totals across public and private repositories. '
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
