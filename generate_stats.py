import datetime as dt
import html
import json
import os
import urllib.request
from collections import Counter, defaultdict

USERNAME = os.environ["GH_USERNAME"]
TOKEN = os.environ["GH_TOKEN"]
GRAPHQL_URL = "https://api.github.com/graphql"
REST_URL = "https://api.github.com"


def gql(query: str, variables: dict) -> dict:
    req = urllib.request.Request(
        GRAPHQL_URL,
        data=json.dumps({"query": query, "variables": variables}).encode("utf-8"),
        headers={
            "Authorization": f"bearer {TOKEN}",
            "Content-Type": "application/json",
            "User-Agent": "github-profile-stats-script",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as res:
        payload = json.loads(res.read().decode("utf-8"))
    if "errors" in payload:
        raise RuntimeError(f"GraphQL error: {payload['errors']}")
    return payload["data"]


def rest_get_all_public_repos(username: str) -> list[dict]:
    repos = []
    page = 1
    while True:
        url = f"{REST_URL}/users/{username}/repos?type=public&per_page=100&page={page}"
        req = urllib.request.Request(
            url,
            headers={
                "Authorization": f"Bearer {TOKEN}",
                "Accept": "application/vnd.github+json",
                "User-Agent": "github-profile-stats-script",
            },
        )
        with urllib.request.urlopen(req, timeout=30) as res:
            chunk = json.loads(res.read().decode("utf-8"))
        if not chunk:
            break
        repos.extend(chunk)
        page += 1
    return repos


def fetch_contributions_and_repos(username: str, from_iso: str, to_iso: str) -> dict:
    query = """
    query($login: String!, $from: DateTime!, $to: DateTime!) {
      user(login: $login) {
        contributionsCollection(from: $from, to: $to) {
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
          commitContributionsByRepository(maxRepositories: 100) {
            repository { nameWithOwner }
          }
          issueContributionsByRepository(maxRepositories: 100) {
            repository { nameWithOwner }
          }
          pullRequestContributionsByRepository(maxRepositories: 100) {
            repository { nameWithOwner }
          }
          pullRequestReviewContributionsByRepository(maxRepositories: 100) {
            repository { nameWithOwner }
          }
        }
        repositories(
          first: 100,
          privacy: PUBLIC,
          orderBy: { field: PUSHED_AT, direction: DESC }
        ) {
          nodes {
            name
            isFork
            forkCount
            languages(first: 10, orderBy: { field: SIZE, direction: DESC }) {
              edges {
                size
                node { name }
              }
            }
          }
        }
      }
    }
    """
    return gql(query, {"login": username, "from": from_iso, "to": to_iso})["user"]


def build_heatmap_svg(days: list[dict]) -> str:
    # 直近16週（112日）を表示するコンパクトなヒートマップSVG
    recent_days = days[-112:]
    weeks = [recent_days[i : i + 7] for i in range(0, len(recent_days), 7)]
    colors = {
        "NONE": "#ebedf0",
        "FIRST_QUARTILE": "#9be9a8",
        "SECOND_QUARTILE": "#40c463",
        "THIRD_QUARTILE": "#30a14e",
        "FOURTH_QUARTILE": "#216e39",
    }
    cell = 12
    gap = 3
    width = len(weeks) * (cell + gap) + 16
    height = 7 * (cell + gap) + 28

    rects = []
    for w_idx, week in enumerate(weeks):
        x = 8 + w_idx * (cell + gap)
        for d_idx, day in enumerate(week):
            y = 20 + d_idx * (cell + gap)
            fill = colors.get(day["contributionLevel"], "#ebedf0")
            title = html.escape(f"{day['date']}: {day['contributionCount']} contributions")
            rects.append(
                f'<rect x="{x}" y="{y}" width="{cell}" height="{cell}" rx="2" fill="{fill}">'
                f"<title>{title}</title></rect>"
            )

    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label="Contribution Heatmap">\n'
        f'  <text x="8" y="13" font-size="11" font-family="sans-serif" fill="#24292f">'
        f"Contribution Heatmap (Last {len(recent_days)} days)</text>\n"
        f'  {"".join(rects)}\n'
        f"</svg>\n"
    )


def build_weekly_chart_svg(weeks: list[dict]) -> str:
    # 直近12週の週間コントリビューション棒グラフSVG
    recent_weeks = weeks[-12:]
    week_totals = [
        (
            w["contributionDays"][0]["date"] if w["contributionDays"] else "",
            sum(d["contributionCount"] for d in w["contributionDays"]),
        )
        for w in recent_weeks
    ]
    max_val = max([v for _, v in week_totals] + [1])
    bar_w = 28
    gap = 12
    chart_h = 110
    width = len(week_totals) * (bar_w + gap) + 32
    height = chart_h + 44

    bars = []
    for idx, (start_date, total) in enumerate(week_totals):
        x = 16 + idx * (bar_w + gap)
        bar_h = int((total / max_val) * (chart_h - 24))
        y = 24 + (chart_h - 24 - bar_h)
        label = html.escape(start_date[5:])  # MM-DD
        bars.append(
            f'<rect x="{x}" y="{y}" width="{bar_w}" height="{bar_h}" rx="3" fill="#2da44e">'
            f"<title>{html.escape(start_date)}: {total}</title></rect>\n"
            f'  <text x="{x + bar_w / 2:.1f}" y="{y - 4}" text-anchor="middle" '
            f'font-size="10" font-family="sans-serif" fill="#24292f">{total}</text>\n'
            f'  <text x="{x + bar_w / 2:.1f}" y="{chart_h + 14}" text-anchor="middle" '
            f'font-size="9" font-family="sans-serif" fill="#57606a">{label}</text>'
        )

    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" role="img" aria-label="Weekly Contributions">\n'
        f'  <text x="16" y="14" font-size="11" font-family="sans-serif" fill="#24292f">'
        f"Weekly Contributions (Last {len(week_totals)} weeks)</text>\n"
        f'  {"".join(bars)}\n'
        f"</svg>\n"
    )


def main() -> None:
    now = dt.datetime.now(dt.timezone.utc)
    one_year_ago = now - dt.timedelta(days=365)
    user_data = fetch_contributions_and_repos(
        USERNAME,
        one_year_ago.strftime("%Y-%m-%dT00:00:00Z"),
        now.strftime("%Y-%m-%dT23:59:59Z"),
    )

    cal = user_data["contributionsCollection"]["contributionCalendar"]
    total_contrib = cal["totalContributions"]
    weeks = cal["weeks"]
    all_days = [d for w in weeks for d in w["contributionDays"]]

    # 週間（直近7日）・日次（直近1日）の集計
    last_7_days = sum(d["contributionCount"] for d in all_days[-7:])
    today_or_latest = all_days[-1]["contributionCount"] if all_days else 0
    latest_date = all_days[-1]["date"] if all_days else ""

    # 貢献したリポジトリ数（直近1年のコミット/Issue/PR/レビュー対象リポジトリの和集合）
    contributed_repos = set()
    cc = user_data["contributionsCollection"]
    for key in [
        "commitContributionsByRepository",
        "issueContributionsByRepository",
        "pullRequestContributionsByRepository",
        "pullRequestReviewContributionsByRepository",
    ]:
        for item in cc[key]:
            contributed_repos.add(item["repository"]["nameWithOwner"])

    # フォーク数・公開リポジトリ数・言語ランキング（非フォーク公開リポジトリの言語バイト数で集計）
    rest_public_repos = rest_get_all_public_repos(USERNAME)
    public_repo_count = len(rest_public_repos)
    total_forks = sum(r.get("forks_count", 0) for r in rest_public_repos)

    lang_bytes: Counter[str] = Counter()
    for repo in user_data["repositories"]["nodes"]:
        if repo["isFork"]:
            continue
        for edge in repo["languages"]["edges"]:
            lang_bytes[edge["node"]["name"]] += edge["size"]

    total_lang_size = sum(lang_bytes.values()) or 1
    top_langs = [
        (lang, size, (size / total_lang_size) * 100)
        for lang, size in lang_bytes.most_common(5)
    ]

    # 直近14日の日次推移リスト
    daily_lines = "\n".join(
        f"- `{d['date']}`: {d['contributionCount']}" for d in all_days[-14:]
    )
    lang_lines = "\n".join(
        f"{idx}. **{lang}** — {pct:.1f}%"
        for idx, (lang, _, pct) in enumerate(top_langs, start=1)
    ) or "- 集計対象のデータなし"

    os.makedirs("assets", exist_ok=True)
    with open("assets/heatmap.svg", "w", encoding="utf-8") as f:
        f.write(build_heatmap_svg(all_days))
    with open("assets/weekly.svg", "w", encoding="utf-8") as f:
        f.write(build_weekly_chart_svg(weeks))

    stats_md = (
        "<!-- STATS_START -->\n"
        "### 📊 GitHub Stats\n\n"
        f"- **総コントリビューション数（直近1年）:** {total_contrib}\n"
        f"- **週間推移（直近7日）:** {last_7_days} / **日次（{latest_date}）:** {today_or_latest}\n"
        f"- **貢献したリポジトリ数（直近1年）:** {len(contributed_repos)}\n"
        f"- **公開リポジトリ数:** {public_repo_count} / **総フォーク数:** {total_forks}\n\n"
        "#### 使用言語ランキング（Top Languages）\n"
        f"{lang_lines}\n\n"
        "#### アクティビティグラフ・ヒートマップ\n"
        "![Contribution Heatmap](assets/heatmap.svg)\n"
        "![Weekly Contributions](assets/weekly.svg)\n\n"
        "<details>\n"
        "<summary>日次の推移（直近14日）</summary>\n\n"
        f"{daily_lines}\n\n"
        "</details>\n"
        "<!-- STATS_END -->"
    )

    readme_path = "README.md"
    if os.path.exists(readme_path):
        with open(readme_path, "r", encoding="utf-8") as f:
            content = f.read()
    else:
        content = f"# {USERNAME}\n"

    start_tag = "<!-- STATS_START -->"
    end_tag = "<!-- STATS_END -->"
    if start_tag in content and end_tag in content:
        before = content.split(start_tag)[0]
        after = content.split(end_tag)[1]
        new_content = f"{before}{stats_md}{after}"
    else:
        new_content = f"{content.rstrip()}\n\n{stats_md}\n"

    with open(readme_path, "w", encoding="utf-8") as f:
        f.write(new_content)


if __name__ == "__main__":
    main()
