"""Preview only. Issues and comments are inspected as data; the client only sends GET."""
from __future__ import annotations

import argparse
import collections
import json
import os
from pathlib import Path
import re
import urllib.parse
import urllib.request

REPO = "Kendoismebutmaybenot/wondershot"
URL = f"https://github.com/{REPO}/issues/"
API = f"https://api.github.com/repos/{REPO}/"
MARKER = "<!-- wondershot-triage:v1 -->"
FORM_FIELD = re.compile(
    r"^\s*(?:#{1,6}\s*)?(?:\*\*)?"
    r"(wondershot version|builder version|game version|version|os|platform|"
    r"course and mode|course|level|stage|location|mode|steps to reproduce|"
    r"reproduction steps|fps cap|log or screenshot|log)"
    r"(?:\*\*)?\s*:?\s*(?:\*\*)?\s*(.*)$", re.I,
)
KNOWN_COURSES = (
    "bloomps of the desert skies", "flight of the bloomps", "raarghs in the ruins",
    "light.switch mansion", "color.switch dungeon",
    "tumble house", "fluff.puff peaks flying battleship",
    "maw.maw mouthful", "the sharp trial", "pole block passage",
    "swaying ruins", "roy.s showdown", "hot.hot hot", "flying battleship in fluff.puff peaks",
)
PLACEHOLDER = re.compile(r"^(?:_?no response_?|n/?a|none|unknown|not sure|tbd|-+)$", re.I)
PUBLIC_LOG = re.compile(
    r"\[[^\]\n]*(?:\.log|log\.txt|logs?\.zip|bug.report\.(?:zip|txt))[^\]\n]*\]\("
    r"https://github\.com/user-attachments/files/\d+/(?:[^)\s]+)\)"
    r"|https://github\.com/user-attachments/files/\d+/[^\s)>]+(?:\.log|log\.txt|logs?\.zip)\b", re.I,
)
BUILDER_LOG = "Attach the Builder log from the failed attempt."
GAME_LOG = "Attach the in-game Bug report, or `logs/wondershot.log` from right after the bug happens."


def fields(body: str) -> dict[str, str]:
    result = {}
    current = None
    for line in body.splitlines():
        # Do not accept prose such as "version could be related" as a labeled answer.
        m = FORM_FIELD.match(line) if re.match(r"^\s*(?:#|\*\*|[\w ]+\s*:)", line) else None
        if m:
            current = m[1].casefold()
            result[current] = m[2].strip()
        elif current and line.strip():
            if not result[current]:
                result[current] = line.strip()
            current = None
    return {k: v for k, v in result.items() if v and not PLACEHOLDER.fullmatch(v)}


def decide(issue: dict, comments: list[dict] | None = None, *, as_filed: bool = False) -> tuple[str, list[str]]:
    title, body = (issue.get(k) or "" for k in ("title", "body"))
    author = issue.get("user", {})
    labels = {x["name"].casefold() for x in issue.get("labels", [])}
    if issue.get("pull_request") is not None:
        return "pull request", []
    if author.get("type") == "Bot" or labels & {"skip-triage", "duplicate", "invalid", "wontfix", "security"}:
        return "excluded", []
    label_feature = any(s in l for l in labels for s in ("enhancement", "feature", "question"))
    title_feature = re.search(r"^\s*(?:\[?(?:feature )?request\b|question\b|actually a request\b|suggestion\b)", title, re.I)
    asks_feature = re.search(r"\b(?:do you have plans|are there any plans|feature request|i would request|i hope you can make)\b", body, re.I)
    if label_feature or title_feature or asks_feature:
        return "feature or question", []
    if not as_filed:
        if issue.get("state") != "open":
            return "closed", []
        if comments is None:
            return "not checked: comments unavailable", []
        if any(MARKER in (c.get("body") or "") and c.get("user", {}).get("type") == "Bot" for c in comments):
            return "already prompted", []
        # Avoid piling on after a human maintainer has taken over.
        if any(c.get("author_association") in {"OWNER", "MEMBER", "COLLABORATOR"}
               and c.get("user", {}).get("type") != "Bot"
               and c.get("user", {}).get("login") != author.get("login")
               for c in comments):
            return "maintainer already replied", []
        body += "\n" + "\n".join(
            c.get("body") or "" for c in comments
            if c.get("user", {}).get("login") == author.get("login")
        )

    if len(re.findall(r"^\s*\d+[.)-]\s+", body, re.M)) >= 2 and re.search(
        r"antivirus|flagged as a virus|^requests and concerns", title + "\n" + body, re.I
    ):
        return "mixed report: manual review", []
    raw = title + "\n" + body
    answers = fields(body)
    plain = re.sub(r"<!--.*?-->", "", raw, flags=re.S).lower()
    timing = re.search(r"\b(?:fps|framerate|frame rate|uncapped|frame drops?|stutter)\b", plain)
    builder = re.search(r"\b(?:build(?:er|ing)?|compil\w*|recompil\w*|install\w*|extract\w*|updat\w*)\b", plain)
    buildfail = re.search(r"\b(?:build(?:er|ing)?|compil\w*|recompil\w*|install\w*|extract\w*|updat\w*)\b.{0,70}\b(?:fail\w*|error|stuck|hangs?|won't|not found|missing)\b|\b(?:fail\w*|errors?|won.t|unable|stuck)\b.{0,45}\b(?:build\w*|recompil\w*|compil\w*|extract\w*|install\w*)\b", plain)
    stage = bool(re.search("|".join(KNOWN_COURSES), plain) or
                 any(k in answers for k in ("course and mode", "course", "level", "stage", "location")))
    game = re.search(r"\b(?:in.game|gameplay|wonder flower|wonder effect|overworld|world map|"
                     r"save file|story mode|flap jet|bellabel park|airships?|lava|boss|bowser|"
                     r"level|course|checkpoint|lakitu|balloon|unbeatable|pause menu)\b", plain)
    crash = re.search(r"\b(?:crash\w*|freez\w*|froze|hangs?|black screen|softlock\w*)\b", plain)
    display = re.search(r"\b(?:hdr|flicker\w*|textures?|ultrawide|black screen|artifact\w*)\b", plain)
    # Other categories are deliberately left to human triage.
    if (buildfail and builder and not stage) or re.search(
        r"\b(?:won['’]?t|can['’]?t|cannot|could not|unable to)\s+(?:recompile|compile|build|extract|install)\b", title, re.I
    ):
        category = "builder"
    elif stage or game or timing:
        category = "gameplay"
    elif crash or display:
        category = "runtime"
    else:
        return "unclear: manual review", []

    asks = []
    version = re.search(r"\bv?\d+\.\d+\.\d+(?:-?alpha[. -]?\d+)?\b|\balpha[. -]?\d+\b", plain)
    if category == "builder":
        if not (answers.get("builder version") or version):
            asks.append("What Builder version are you on?")
    elif not (answers.get("game version") or answers.get("wondershot version") or
              (version and not re.search(r"\bbuilder version\b", plain))):
        asks.append("What Wondershot **game version** are you on?")
    if category == "builder" or crash or display:
        if not (answers.get("os") or answers.get("platform") or re.search(r"\b(?:windows|win11|linux|steam deck|steamos|ubuntu)\b", plain)):
            asks.append("Are you on Windows or Linux?")
    if category == "gameplay":
        global_scope = re.search(r"\b(?:all levels|every level|any course|world map|overworld|save file|title screen|pause menu)\b", plain)
        explicit_mode = re.search(r"\b(?:story mode|training camp|flap jet race|solo|single.player|local co.op|online multiplayer)\b", plain)
        if not stage and not global_scope:
            asks.append("What exact course and mode were you playing?")
        elif stage and not explicit_mode and re.search(r"\b(?:rings?|flap jet|trial|training|bloomps of the desert skies)\b", plain):
            if not (answers.get("mode") or answers.get("course and mode")):
                asks.append("Was this the story course or a Bellabel Park challenge/attraction? If it was an attraction, which one?")
        if (timing or re.search(r"\b(?:fall|fell|falling) through (?:the )?(?:floor|ground)\b", plain)) and not (
            re.search(r"\b(?:uncapped|unlimited|\d{2,4}\s*(?:fps|hz)\b)", plain) or
            re.search(r"\b\d{2,4}\b", answers.get("fps cap", ""))
        ):
            asks.append("What FPS cap were you using when it happened?")
        if not body.strip():
            asks.append("What steps make it happen?")
    # A screenshot is not a log. Do not fetch or redistribute attachments.
    pasted_log = bool(re.search(r"```[^\n]*\n[\s\S]{0,8000}\b(?:vk:|hos:|crash:|traceback \(most recent call)", body, re.I))
    if not (PUBLIC_LOG.search(body) or pasted_log):
        asks.append(BUILDER_LOG if category == "builder" else GAME_LOG)
    return category if asks else "enough info", asks


def api_pages(path: str) -> list:
    url = API + path
    out = []
    page = 1
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "Wondershot-Issue-Preview", "Cache-Control": "no-cache"}
    if token := os.environ.get("GH_TOKEN"):
        headers["Authorization"] = "Bearer " + token
    while url:
        if not url.startswith(API):
            raise ValueError("Unexpected API page")
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers, method="GET"), timeout=20) as reply:
            data = json.load(reply)
            if not isinstance(data, list):
                raise ValueError("Unexpected GitHub response")
            out.extend(data)
            nxt = re.search(r'<([^>]+)>; rel="next"', reply.headers.get("Link", ""))
            if not nxt:
                break
            # GitHub may canonicalize the next URL to /repositories/<id>.
            # Use only its numeric page hint and reconstruct the original endpoint.
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(nxt[1]).query)
            next_page = query.get("page", [""])[0]
            if not next_page.isdecimal() or int(next_page) != page + 1 or int(next_page) > 50:
                raise ValueError("Unexpected GitHub page number")
            page = int(next_page)
            url = API + path + ("&" if "?" in path else "?") + f"page={page}"
    return out


def build_report(issues: list[dict], comments: list[dict] | None, limit: int, focus: set[int]) -> str:
    index = collections.defaultdict(list)
    for c in comments or ():
        match = re.search(r"/issues/(\d+)$", c.get("issue_url", ""))
        if match: index[int(match[1])].append(c)
    numbered = [i for i in issues if type(i.get("number")) is int and "pull_request" not in i]
    numbered.sort(key=lambda i: i["number"], reverse=True)
    records = [i for i in numbered if i["number"] in focus] if focus else numbered[:limit]
    filed = []
    current = []
    for issue in records:
        n = issue["number"]
        filed.append((n, *decide(issue, as_filed=True)))
        # A partial offline comments export cannot establish no human reply.
        thread = index[n] if comments is not None and len(index[n]) >= issue.get("comments", 0) else None
        current.append((n, *decide(issue, thread)))

    lines = ["# Wondershot issue triage preview", "", "**Dry run. No messages, labels, or issue changes were sent.**", "",
             "“As filed” uses the current copy of the issue's title and body without replies. It is a simulation, not an edit history. "
             "“Today” also skips closed issues, issues a maintainer already replied to, and threads whose comments weren’t fully available.", ""]
    for heading, rows in (("As filed", filed), ("Today", current)):
        lines += [f"## {heading}", "",
                  f"Checked **{len(rows)}** issue reports. **{sum(bool(x[2]) for x in rows)}** would get a reply.", ""]
        for n, category, asks in rows:
            if not asks: continue
            lines += [f"### [{n}]({URL}{n}) ({category})", "", "Thanks for the report. Could you add:", ""]
            lines += [f"- {ask}" for ask in asks] + [""]
        counts = collections.Counter(cat for _, cat, asks in rows if not asks)
        if counts:
            lines += ["Skipped: " + "; ".join(f"{cat} ({n})" for cat, n in sorted(counts.items())) + ".", ""]
    return "\n".join(lines) + "\n"


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--issues", type=Path, help="Offline issue JSON")
    p.add_argument("--comments", type=Path, help="Offline comments JSON")
    p.add_argument("--limit", type=int, default=25)
    p.add_argument("--focus", type=int, nargs="+")
    p.add_argument("--output", type=Path)
    a = p.parse_args()
    if not 1 <= a.limit <= 100 or any(n < 1 for n in a.focus or ()):
        p.error("Invalid issue selection")
    issues = json.loads(a.issues.read_text(encoding="utf-8")) if a.issues else api_pages("issues?state=all&per_page=100")
    comments = (json.loads(a.comments.read_text(encoding="utf-8")) if a.comments else None) if a.issues else api_pages("issues/comments?per_page=100")
    report = build_report(issues, comments, a.limit, set(a.focus or ()))
    if a.output:
        a.output.write_text(report, encoding="utf-8")
    else:
        print(report, end="")


if __name__ == "__main__":
    main()
