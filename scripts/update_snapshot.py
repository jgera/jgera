"""Refresh public repository counts and a language chart without dependencies."""

import argparse
from collections import Counter
from datetime import datetime, timezone
from html import escape
import json
import os
from pathlib import Path
import re
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
USERNAME = "jgera"
START = "<!-- snapshot:start -->"
END = "<!-- snapshot:end -->"


def fetch_public_repositories():
    repositories = []
    page = 1
    while True:
        headers = {"Accept": "application/vnd.github+json", "User-Agent": "jgera-profile-snapshot"}
        token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
        if token:
            headers["Authorization"] = "Bearer " + token
        url = f"https://api.github.com/users/{USERNAME}/repos?type=owner&per_page=100&page={page}"
        request = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(request, timeout=30) as response:
            batch = json.load(response)
        if not isinstance(batch, list):
            raise ValueError("GitHub did not return a repository list")
        repositories.extend(batch)
        if len(batch) < 100:
            return repositories
        page += 1


def summarize(repositories):
    public = [r for r in repositories if not r.get("private", True) and r["owner"]["login"].lower() == USERNAME]
    if not public or len({r["id"] for r in public}) != len(public):
        raise ValueError("Repository data is empty or contains duplicate IDs")
    nonforks = [r for r in public if not r["fork"]]
    languages = Counter()
    for repository in nonforks:
        language = repository.get("language")
        if language:
            languages["MATLAB" if language.lower() == "matlab" else language] += 1
    return {
        "updated_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "public_repositories": len(public),
        "non_fork_repositories": len(nonforks),
        "forks": len(public) - len(nonforks),
        "languages": dict(sorted(languages.items(), key=lambda item: (-item[1], item[0]))),
    }


def language_chart(languages):
    rows = list(languages.items())
    if len(rows) > 7:
        rows = rows[:7] + [("Other", sum(value for _, value in rows[7:]))]
    height = 105 + 36 * len(rows)
    maximum = max((value for _, value in rows), default=1)
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="760" height="{height}" viewBox="0 0 760 {height}" role="img" aria-labelledby="title description">',
        '<title id="title">Primary languages in public non-fork repositories</title>',
        '<desc id="description">Repository counts by GitHub primary language. Forks and repositories without a detected language are excluded.</desc>',
        '<style>text{font-family:Arial,Helvetica,sans-serif;fill:#172033}.muted{fill:#526174}.bg{fill:#f6f8fa}.track{fill:#e3e9ef}.bar{fill:#087f8c}@media(prefers-color-scheme:dark){text{fill:#e6edf3}.muted{fill:#9daebd}.bg{fill:#0d1117}.track{fill:#212b36}.bar{fill:#37b7c4}}</style>',
        f'<rect class="bg" width="760" height="{height}" rx="12"/>',
        '<text x="28" y="35" font-size="19" font-weight="700">Languages across public repositories</text>',
        '<text class="muted" x="28" y="59" font-size="12">Primary language per non-fork repository</text>',
    ]
    for index, (name, count) in enumerate(rows):
        y = 85 + index * 36
        parts.extend([
            f'<text x="28" y="{y + 15}" font-size="13">{escape(name)}</text>',
            f'<rect class="track" x="164" y="{y}" width="514" height="21" rx="4"/>',
            f'<rect class="bar" x="164" y="{y}" width="{514 * count / maximum:.1f}" height="21" rx="4"/>',
            f'<text x="707" y="{y + 15}" text-anchor="middle" font-size="13">{count}</text>',
        ])
    parts.append('</svg>\n')
    return "\n".join(parts)


def snapshot_markdown(summary):
    rows = "\n".join(f"| {name} | {count} |" for name, count in summary["languages"].items())
    return f'''Updated {summary["updated_utc"]} (UTC). Refreshed daily from GitHub's public repository metadata.

| Metric | Count |
| --- | ---: |
| Public repositories, excluding forks | {summary["non_fork_repositories"]} |
| Forks | {summary["forks"]} |
| Total public repositories | {summary["public_repositories"]} |

![Primary languages in public non-fork repositories](assets/languages.svg)

<details>
<summary>Language counts and method</summary>

| Primary language | Repositories |
| --- | ---: |
{rows}

Each public non-fork repository with a detected primary language counts once. MATLAB labels are combined. These are repository counts, not lines of code or a measure of proficiency. GitHub's fork flag does not identify all imported upstream projects.

</details>'''


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--from-json", type=Path, help="Use a saved public API response for an offline refresh")
    args = parser.parse_args()
    repositories = json.loads(args.from_json.read_text(encoding="utf-8")) if args.from_json else fetch_public_repositories()
    summary = summarize(repositories)
    readme_path = ROOT / "README.md"
    readme = readme_path.read_text(encoding="utf-8")
    if readme.count(START) != 1 or readme.count(END) != 1 or readme.index(END) < readme.index(START):
        raise ValueError("README snapshot markers are missing or ambiguous")
    replacement = START + "\n" + snapshot_markdown(summary) + "\n" + END
    updated = re.sub(re.escape(START) + r".*?" + re.escape(END), lambda _: replacement, readme, flags=re.S)
    chart = language_chart(summary["languages"])
    assets = ROOT / "assets"
    assets.mkdir(exist_ok=True)
    (assets / "languages.svg").write_text(chart, encoding="utf-8")
    (assets / "snapshot.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    readme_path.write_text(updated, encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
