"""Build a cumulative chart from publicly indexed, authored, merged PRs."""

import argparse
from collections import Counter
from datetime import datetime, timedelta, timezone
from html import escape
import json
import os
from pathlib import Path
import re
from urllib.parse import urlencode
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
USERNAME = "jgera"
QUERY = f"author:{USERNAME} is:pr is:merged is:public -user:{USERNAME}"
START = "<!-- contributions:start -->"
END = "<!-- contributions:end -->"
PALETTE = ["#2F6F4F", "#7C9D75", "#BEA65E", "#8499AC", "#B9907B", "#D8D1C3"]


def api_get(path):
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "jgera-profile-contributions"}
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = "Bearer " + token
    request = urllib.request.Request("https://api.github.com/" + path, headers=headers)
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def parse_date(value):
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError("Merge timestamps must contain a timezone")
    return result.astimezone(timezone.utc)


def fetch_pull_requests():
    items = []
    page = 1
    while True:
        params = urlencode({"q": QUERY, "sort": "created", "order": "asc", "per_page": 100, "page": page})
        response = api_get("search/issues?" + params)
        if response.get("incomplete_results"):
            raise ValueError("GitHub search returned incomplete results; keeping the previous chart")
        total = response["total_count"]
        if total > 1000:
            raise ValueError("GitHub search exceeds 1,000 results; split the query by merge date before refreshing")
        batch = response["items"]
        items.extend(batch)
        if len(items) >= total:
            break
        if not batch:
            raise ValueError("GitHub search ended before the reported result count")
        page += 1
    if len(items) != total or len({item["id"] for item in items}) != total:
        raise ValueError("GitHub search returned an inconsistent result count")
    records = []
    for item in items:
        repository = item["repository_url"].removeprefix("https://api.github.com/repos/")
        if repository.count("/") != 1 or item["user"]["login"].lower() != USERNAME:
            raise ValueError("Unexpected repository or author in search results")
        if repository.split("/")[0].lower() == USERNAME:
            raise ValueError("Search returned a repository owned by the profile account")
        pull = item["pull_request"]
        merged_at = pull.get("merged_at")
        if not merged_at:
            detail = api_get(f"repos/{repository}/pulls/{item['number']}")
            merged_at = detail["merged_at"]
        parse_date(merged_at)
        records.append({"repository": repository, "number": item["number"], "title": item["title"], "url": pull["html_url"], "merged_at": merged_at})
    return sorted(records, key=lambda item: (parse_date(item["merged_at"]), item["repository"], item["number"]))


def summarize(records, fields, now):
    categories = Counter()
    repositories = Counter()
    recent = 0
    for record in records:
        merged_at = parse_date(record["merged_at"])
        if merged_at > now:
            raise ValueError("A merge timestamp is in the future")
        categories[fields.get(record["repository"], "Other")] += 1
        repositories[record["repository"]] += 1
        recent += now - timedelta(days=30) <= merged_at <= now
    return {"updated_utc": now.strftime("%Y-%m-%d"), "query": QUERY, "merged": len(records), "merged_30_days": recent, "repositories": dict(sorted(repositories.items(), key=lambda pair: (-pair[1], pair[0]))), "categories": dict(sorted(categories.items(), key=lambda pair: (-pair[1], pair[0]))), "pull_requests": records}


def cumulative_series(records, fields, now):
    counts = Counter()
    first = min((parse_date(record["merged_at"]) for record in records), default=now)
    begin = first - timedelta(days=1)
    points = [(begin, dict(counts))]
    for record in sorted(records, key=lambda item: parse_date(item["merged_at"])):
        merged_at = parse_date(record["merged_at"])
        points.append((merged_at, dict(counts)))
        counts[fields.get(record["repository"], "Other")] += 1
        points.append((merged_at, dict(counts)))
    points.append((now, dict(counts)))
    return begin, points


def chart_svg(summary, fields, now):
    records = summary["pull_requests"]
    begin, points = cumulative_series(records, fields, now)
    categories = list(summary["categories"])
    visible = categories[:5] if len(categories) > 6 else categories
    grouped = len(categories) > 6
    if grouped:
        # Keep a distinct name so an existing Other category is not double-counted.
        visible = [name for name in visible if name != "Other"]
        remaining = set(categories) - set(visible)
        visible.append("Other")
    else:
        remaining = set()
    def count_at(counts, category):
        return sum(counts.get(name, 0) for name in remaining) if grouped and category == "Other" else counts.get(category, 0)
    x0, x1, top, bottom = 100, 1030, 340, 650
    span = max((now - begin).total_seconds(), 1)
    total = summary["merged"]
    ceiling = max(total, 1)
    def x(when):
        return x0 + (x1 - x0) * (when - begin).total_seconds() / span
    def y(value):
        return bottom - (bottom - top) * value / ceiling
    headline = f"{total:,} merged pull request" + ("" if total == 1 else "s")
    subtitle = f"{summary['merged_30_days']:,} in the last 30 days"
    date_range = f"{begin.strftime('%b %d, %Y')} to {now.strftime('%b %d, %Y')} UTC"
    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="1360" height="820" viewBox="0 0 1360 820" role="img" aria-labelledby="title desc">',
        f'<title id="title">{headline}, {subtitle}.</title>',
        '<desc id="desc">Cumulative public merged pull requests authored by jgera outside owned repositories, grouped by repository category and plotted by merge date.</desc>',
        '<rect width="1360" height="820" fill="#FBF7EF"/>',
        '<style>text{fill:#1C1C28;font-family:Arial,Helvetica,sans-serif}.muted{fill:#6B675C}.serif{font-family:Georgia,serif;font-weight:700}.green{fill:#2F6F4F}</style>',
        '<text class="green" x="64" y="42" font-size="15" font-weight="700" letter-spacing="1.8">GITHUB CONTRIBUTIONS</text>',
        f'<text class="serif" x="64" y="99" font-size="44">{headline}</text>',
        f'<text class="serif" x="64" y="151" font-size="44">{subtitle}</text>',
        '<text class="muted" x="64" y="200" font-size="17">Cumulative merged PRs by merge date and repository category</text>',
        f'<text class="muted" x="64" y="226" font-size="17">Public contributions by jgera outside owned repositories · {date_range}</text>',
        '<path d="M64 247H1296" stroke="#E5DFD3"/>',
    ]
    ticks = sorted({0, ceiling // 2, ceiling})
    for tick in ticks:
        parts.append(f'<path d="M{x0} {y(tick):.1f}H{x1}" stroke="#E5DFD3" stroke-width="1"/>')
        parts.append(f'<text class="muted" x="84" y="{y(tick)+5:.1f}" font-size="16" text-anchor="end">{tick:,}</text>')
    lower = [0] * len(points)
    for index, category in enumerate(visible):
        upper = [base + count_at(counts, category) for base, (_, counts) in zip(lower, points)]
        polygon = [(x(when), y(value)) for (when, _), value in zip(points, upper)]
        polygon += [(x(when), y(value)) for (when, _), value in reversed(list(zip(points, lower)))]
        coordinates = " ".join(f"{px:.1f},{py:.1f}" for px, py in polygon)
        color = PALETTE[index % len(PALETTE)]
        parts.append(f'<polygon points="{coordinates}" fill="{color}" stroke="#FBF7EF" stroke-width="1"/>')
        label_y = 338 + index * 53
        amount = count_at(summary["categories"], category)
        parts.append(f'<rect x="1088" y="{label_y-16}" width="12" height="12" rx="2" fill="{color}"/>')
        parts.append(f'<text class="serif" x="1112" y="{label_y}" font-size="28">{amount:,}</text>')
        parts.append(f'<text x="1088" y="{label_y+23}" font-size="17">{escape(category)}</text>')
        lower = upper
    if not records:
        parts.append('<text class="muted" x="565" y="490" font-size="22" text-anchor="middle">No public merged pull requests in this scope yet.</text>')
    parts.append(f'<text class="serif green" x="1030" y="310" font-size="32" text-anchor="end">{total:,}</text>')
    for index in range(4):
        when = begin + (now - begin) * index / 3
        parts.append(f'<text class="muted" x="{x(when):.1f}" y="687" font-size="16" text-anchor="middle">{when.strftime("%b %Y")}</text>')
    parts.extend([
        f'<text class="muted" x="64" y="741" font-size="14">Source: GitHub public search · Updated {summary["updated_utc"]} UTC · {headline}</text>',
        '<text class="muted" x="64" y="764" font-size="14">Merge timestamps in UTC · Excludes repositories owned by jgera · Open and unmerged PRs excluded</text>',
        '<text class="muted" x="64" y="787" font-size="14">Categories use reviewed repository assignments; unmapped repositories appear as Other.</text>',
        '</svg>\n',
    ])
    return "\n".join(parts)


def contribution_markdown(summary):
    search_url = "https://github.com/search?" + urlencode({"q": QUERY, "type": "pullrequests"})
    rows = "\n".join(f"| [{name}](https://github.com/{name}) | {count} |" for name, count in list(summary["repositories"].items())[:10])
    details = f"\n\n| Repository | Merged PRs |\n| --- | ---: |\n{rows}" if rows else ""
    return f'''![Cumulative public merged pull requests](assets/cumulative.svg)

| Metric | Count |
| --- | ---: |
| Public merged pull requests | {summary["merged"]} |
| Merged in the last 30 days | {summary["merged_30_days"]} |
| Repositories with a merged contribution | {len(summary["repositories"])} |

Public pull requests authored by [jgera](https://github.com/jgera) outside owned repositories. Counts use merge dates in UTC and refresh daily. Updated {summary["updated_utc"]}.

<details>
<summary>Sources and categories</summary>
{details}

[View matching pull requests]({search_url}) · [Source data](assets/contributions.json) · [Repository categories](fields.json)

Unmapped repositories appear as Other. Only publicly indexed pull requests are included.

</details>'''


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--from-json", type=Path, help="Read normalized public PR records for offline verification")
    args = parser.parse_args()
    fields = json.loads((ROOT / "fields.json").read_text(encoding="utf-8"))
    records = json.loads(args.from_json.read_text(encoding="utf-8")) if args.from_json else fetch_pull_requests()
    now = datetime.now(timezone.utc)
    summary = summarize(records, fields, now)
    path = ROOT / "README.md"
    readme = path.read_text(encoding="utf-8")
    if readme.count(START) != 1 or readme.count(END) != 1 or readme.index(END) < readme.index(START):
        raise ValueError("README contribution markers are missing or ambiguous")
    updated = re.sub(re.escape(START) + r".*?" + re.escape(END), lambda _: START + "\n" + contribution_markdown(summary) + "\n" + END, readme, flags=re.S)
    svg = chart_svg(summary, fields, now)
    assets = ROOT / "assets"
    assets.mkdir(exist_ok=True)
    (assets / "cumulative.svg").write_text(svg, encoding="utf-8", newline="\n")
    (assets / "contributions.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8", newline="\n")
    path.write_text(updated, encoding="utf-8", newline="\n")
    print(f"Public merged PRs: {summary['merged']}; merged in last 30 days: {summary['merged_30_days']}")


if __name__ == "__main__":
    main()
