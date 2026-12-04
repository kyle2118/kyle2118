#!/usr/bin/env python3
"""Builds profile.svg: ASCII portrait + neofetch-style info + live GitHub stats.

Environment variables:
  GH_TOKEN       GitHub token used to fetch stats (stats show "—" without it)
  PROFILE_EMAIL  email address shown in the Contact section
The GitHub Action in .github/workflows/update-profile.yml runs this daily.
Standard library only, so nothing needs installing.
"""
import datetime as dt
import json
import os
import time
import urllib.request
from xml.sax.saxutils import escape

# ── Config ────────────────────────────────────────────────────────────────
USERNAME = "kyle2118"
BIRTHDAY = dt.date(1996, 7, 21)  # drives the "Uptime" line — change to your real date
WIDTH = 60                       # characters in the info column
OUT = "profile.svg"
EMAIL = os.environ.get("PROFILE_EMAIL", "set PROFILE_EMAIL")

ART = r"""
########################################
#############.     ..+.  ..+############
##########.                    +########
########                          ######
######+                            .####
#####.           ..                 +###
####         ..+.+++++++....        .###
###.       .++++++++++++++...        +##
###      ..+++++++++++++++.....       +#
###    .++++++#########+++......     +##
###   .++.... ...+####..      ...    +##
##+   .+++++++++++##++++++++.....    +##
###   +++++.+....++++...+.........   ++#
####. ++++#++++++++#+..+++++++.... .++##
####+.+++########++#+..+###++++.....+++#
####+++++#####++#####+..+###+++.....+++#
####+++++###++++++++....++#+++......+++#
####+++++++++..++++++.....++++......+++#
#######+++##++++..++... ..+++.....+++++#
#######++++##++###+++++++++++....++++++#
########.++++++++++++++++..... ..++++++#
########+...++++.++++...........+++++++#
########+++...........     .....++++++++
#######+++++++........    .......+++++++
#######++++++++++++++...........++++++++
######+++++++++++##+++............##++++
#######.++++##++++++++....++++.....######
########+++++++++++++++.++++++...#######
#########+++++++++++++++++++++++########
""".strip("\n").split("\n")

COLORS = dict(art="#8b949e", key="#ffa657", val="#a5d6ff", dot="#6e7681",
              txt="#e6edf3", add="#3fb950", rem="#f85149", bg="#161b22")


# ── GitHub API ────────────────────────────────────────────────────────────
TOKEN = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")


def _req(url, body=None):
    headers = {"Authorization": f"bearer {TOKEN}", "User-Agent": USERNAME,
               "Accept": "application/vnd.github+json"}
    data = json.dumps(body).encode() if body else None
    with urllib.request.urlopen(urllib.request.Request(url, data, headers), timeout=60) as r:
        return r.status, json.loads(r.read() or b"null")


def gql(query, **variables):
    _, res = _req("https://api.github.com/graphql", {"query": query, "variables": variables})
    if res.get("errors"):
        raise RuntimeError(res["errors"])
    return res["data"]


def fetch_stats():
    user = gql("""query($login:String!){ user(login:$login){
        createdAt followers{totalCount}
        repositories(ownerAffiliations:OWNER){totalCount}
        repositoriesContributedTo(contributionTypes:[COMMIT,PULL_REQUEST,REPOSITORY]){totalCount}
    }}""", login=USERNAME)["user"]

    # Stars on your own repos + the non-fork repos to count lines in
    repos, stars, cursor = [], 0, None
    while True:
        page = gql("""query($login:String!,$after:String){ user(login:$login){
            repositories(first:100, after:$after, ownerAffiliations:[OWNER,COLLABORATOR,ORGANIZATION_MEMBER]){
              pageInfo{hasNextPage endCursor}
              nodes{ nameWithOwner isFork stargazerCount owner{login} }
        }}}""", login=USERNAME, after=cursor)["user"]["repositories"]
        for n in page["nodes"]:
            if n["owner"]["login"].lower() == USERNAME.lower():
                stars += n["stargazerCount"]
            if not n["isFork"]:
                repos.append(n["nameWithOwner"])
        if not page["pageInfo"]["hasNextPage"]:
            break
        cursor = page["pageInfo"]["endCursor"]

    # Commits: contributionsCollection covers at most one year per query
    commits = 0
    start = dt.datetime.fromisoformat(user["createdAt"].replace("Z", "+00:00"))
    now = dt.datetime.now(dt.timezone.utc)
    while start < now:
        end = min(start + dt.timedelta(days=365), now)
        cc = gql("""query($login:String!,$from:DateTime!,$to:DateTime!){ user(login:$login){
            contributionsCollection(from:$from,to:$to){ totalCommitContributions }
        }}""", login=USERNAME, **{"from": start.isoformat(), "to": end.isoformat()})
        commits += cc["user"]["contributionsCollection"]["totalCommitContributions"]
        start = end

    # Lines of code: your additions/deletions across those repos
    added = deleted = 0
    for full in repos:
        data = None
        for _ in range(6):  # GitHub answers 202 while it computes the stats
            status, data = _req(f"https://api.github.com/repos/{full}/stats/contributors")
            if status == 200:
                break
            time.sleep(5)
        for c in data if isinstance(data, list) else []:
            if c.get("author") and c["author"]["login"].lower() == USERNAME.lower():
                added += sum(w["a"] for w in c["weeks"])
                deleted += sum(w["d"] for w in c["weeks"])

    return dict(repos=user["repositories"]["totalCount"],
                contributed=user["repositoriesContributedTo"]["totalCount"],
                stars=stars, commits=commits,
                followers=user["followers"]["totalCount"],
                added=added, deleted=deleted)


# ── Text layout: each line is a list of (text, color) segments ────────────
def length(segs):
    return sum(len(t) for t, _ in segs)


def key(k):
    out = []
    for i, part in enumerate(k.split(".")):
        if i:
            out.append((".", "txt"))
        out.append((part, "key"))
    return out + [(": ", "txt")]


def kv(k, value, width=WIDTH, lead=True):
    """'. Key: ....... value' padded to `width`; value is a string or segments."""
    vsegs = [(value, "val")] if isinstance(value, str) else value
    head = ([(". ", "dot")] if lead else []) + key(k)
    dots = width - length(head) - length(vsegs) - 1
    return head + [("." * max(dots, 1) + " ", "dot")] + vsegs


def header(title):
    return [("— ", "dot"), (title + " ", "txt"), ("—" * (WIDTH - len(title) - 3), "dot")]


def uptime():
    today = dt.date.today()
    y, m, d = today.year - BIRTHDAY.year, today.month - BIRTHDAY.month, today.day - BIRTHDAY.day
    if d < 0:
        m -= 1
        d += (today.replace(day=1) - dt.timedelta(days=1)).day
    if m < 0:
        y, m = y - 1, m + 12
    p = lambda n, w: f"{n} {w}{'' if n == 1 else 's'}"
    return f"{p(y, 'year')}, {p(m, 'month')}, {p(d, 'day')}"


def stats_lines(s):
    f = lambda n: "—" if n is None else f"{n:,}"
    left_w, sep = 38, [(" | ", "txt")]
    right_w = WIDTH - left_w - 3
    line1 = kv("Repos", [(f(s["repos"]) + " ", "val"), ("{", "txt"), ("Contributed", "key"),
                         (": ", "txt"), (f(s["contributed"]), "val"), ("}", "txt")], left_w) \
        + sep + kv("Stars", f(s["stars"]), right_w, lead=False)
    line2 = kv("Commits", f(s["commits"]), left_w) + sep \
        + kv("Followers", f(s["followers"]), right_w, lead=False)
    net = None if s["added"] is None else s["added"] - s["deleted"]
    line3 = kv("Lines of Code", [(f(net) + " ", "val"), ("( ", "txt"),
                                 (f(s["added"]) + "++", "add"), (", ", "txt"),
                                 (f(s["deleted"]) + "--", "rem"), (" )", "txt")])
    return [line1, line2, line3]


def info_lines(stats):
    blank = [(".", "dot")]
    return [
        [("kyle@github ", "txt"), ("—" * (WIDTH - 12), "dot")],
        kv("OS", "Windows, Linux, macOS, iOS"),
        kv("Uptime", uptime()),
        kv("Kernel", "Senior Full-Stack Software Engineer"),
        kv("Shell", "Cloud · Microsoft Azure (AKS)"),
        kv("IDE", "IntelliJ IDEA, VS Code, Xcode"),
        blank,
        kv("Languages.Programming", "Java, JavaScript, Python, Swift"),
        kv("Languages.Scripting", "Bash, Rust"),
        kv("Languages.Real", "English, Kyrgyz, Russian"),
        blank,
        kv("Stack.Backend", "Java, Spring Boot, Node.js"),
        kv("Stack.Frontend", "React, JavaScript"),
        kv("Stack.Mobile", "Swift, SwiftUI, Firebase"),
        kv("Stack.Databases", "Oracle, MS SQL, MongoDB, Redis"),
        kv("Projects", "Mongui, Kolibri, Nyam"),
        blank,
        kv("Hobbies.Software", "Lightweight developer tools"),
        kv("Hobbies.AI", "AI agents, MCP, automation"),
        kv("Hobbies.Football(Soccer)", "Huge fan since 2004"),
        blank,
        header("Contact"),
        kv("Email", EMAIL),
        kv("LinkedIn", "linkedin.com/in/kyialbek"),
        blank,
        header("GitHub Stats"),
        *stats_lines(stats),
    ]


# ── SVG ───────────────────────────────────────────────────────────────────
def render(stats):
    info = info_lines(stats)
    rows = max(len(ART), len(info))
    art = ART + [""] * (rows - len(ART))
    info = info + [[]] * (rows - len(info))

    fs, lh, pad = 14, 19, 28
    cw = fs * 0.6
    x2 = pad + (max(len(a) for a in ART) + 3) * cw
    W, H = int(x2 + WIDTH * cw + pad), pad * 2 + rows * lh

    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
           f'font-family="ui-monospace,SFMono-Regular,Consolas,\'Liberation Mono\',Menlo,monospace" font-size="{fs}px">',
           f'<rect width="{W}" height="{H}" rx="12" fill="{COLORS["bg"]}"/>']
    for i, (a, segs) in enumerate(zip(art, info)):
        y = pad + fs + i * lh
        out.append(f'<text x="{pad}" y="{y}" fill="{COLORS["art"]}" xml:space="preserve">{escape(a)}</text>')
        if segs:
            spans = "".join(f'<tspan fill="{COLORS[c]}">{escape(t)}</tspan>' for t, c in segs if t)
            out.append(f'<text x="{x2:.1f}" y="{y}" xml:space="preserve">{spans}</text>')
    out.append("</svg>")
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    stats = dict.fromkeys(["repos", "contributed", "stars", "commits", "followers", "added", "deleted"])
    if TOKEN:
        try:
            stats = fetch_stats()
        except Exception as e:  # keep yesterday's card rather than blanking the numbers
            raise SystemExit(f"Stats fetch failed, profile.svg left unchanged: {e}")
    with open(OUT, "w", encoding="utf-8") as fh:
        fh.write(render(stats))
    print("Wrote", OUT, stats)
