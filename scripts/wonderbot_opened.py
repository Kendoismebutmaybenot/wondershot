"""One possible comment on one newly opened issue; no scheduled or manual backfill."""
from datetime import datetime, timedelta, timezone
import argparse
import json
import os
from pathlib import Path
import urllib.request

from wondershot_issue_preview import API, MARKER, REPO, api_pages, decide


def iso(s):
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt if dt.utcoffset() is not None else None
    except (ValueError, AttributeError):
        return None


def eligible_event(event, *, event_name, repo, activated, now):
    issue = event.get("issue") or {}
    number = issue.get("number")
    created = iso(issue.get("created_at"))
    since = iso(activated)
    full_name = (event.get("repository") or {}).get("full_name") or ""
    if (
        event_name != "issues" or event.get("action") != "opened"
        or repo.casefold() != REPO.casefold() or full_name.casefold() != REPO.casefold()
        or type(number) is not int or number < 1 or "pull_request" in issue
        or since is None or created is None
        or not max(since, now - timedelta(hours=1)) <= created <= now
    ):
        return None
    return issue


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def call_issue(number, suffix="", *, token=None, body=None):
    if type(number) is not int or number < 1 or suffix not in {"", "/comments"}:
        raise ValueError("Unexpected issue destination")
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "Wonderbot"}
    if token:
        headers["Authorization"] = "Bearer " + token
    if body is not None:
        if not token or suffix != "/comments" or not body.startswith(MARKER):
            raise ValueError("Invalid Wonderbot comment")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(
        f"{API}issues/{number}{suffix}", headers=headers,
        data=json.dumps({"body": body}).encode() if body is not None else None,
        method="POST" if body is not None else "GET",
    )
    with urllib.request.build_opener(NoRedirect()).open(req, timeout=20) as reply:
        return json.load(reply)


def candidate(issued, read_token):
    number = issued["number"]
    issue = call_issue(number, token=read_token)
    if any(issue.get(k) != issued.get(k) for k in ("id", "number", "created_at")):
        raise ValueError("Issue identity changed")
    thread = api_pages(f"issues/{number}/comments?per_page=100")
    if len(thread) < issue.get("comments", 0):
        print("Skipped: comment list incomplete.")
        return None
    if any((c.get("body") or "").startswith(MARKER)
           and c.get("user", {}).get("type") == "Bot" for c in thread):
        return None
    category, asks = decide(issue, thread)
    if not asks:
        print(f"Skipped: {category}.")
        return None
    return MARKER + "\nThanks for the report. Could you add:\n\n" + "\n".join("- " + ask for ask in asks)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--post", action="store_true")
    args = parser.parse_args()
    if os.environ.get("GITHUB_ACTIONS") != "true" or os.environ.get("WONDERBOT_ENABLED") != "true":
        print("Skipped: Wonderbot is not enabled in GitHub Actions.")
        return
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
    issued = eligible_event(event, event_name=os.environ.get("GITHUB_EVENT_NAME"), repo=os.environ["GITHUB_REPOSITORY"],
                            activated=os.environ.get("WONDERBOT_START_AT"), now=datetime.now(timezone.utc))
    if not issued:
        print("Skipped: not a newly opened eligible issue.")
        return
    body = candidate(issued, os.environ["GH_TOKEN"])
    if not args.post:
        with open(os.environ["GITHUB_OUTPUT"], "a") as f:
            f.write(f'needs-reply={"yes" if body else "no"}\n')
    elif body:
        if os.environ.get("WONDERBOT_APP_SLUG") != "wonderbothelper":
            raise RuntimeError("Wrong GitHub App; no comment sent")
        app_token = os.environ["WONDERBOT_TOKEN"]
        result = call_issue(issued["number"], "/comments", token=app_token, body=body)
        slug = os.environ["WONDERBOT_APP_SLUG"]
        if (result.get("performed_via_github_app") or {}).get("slug") != slug and (result.get("user") or {}).get("login") != slug + "[bot]":
            raise RuntimeError("GitHub did not confirm the expected posting identity")
        print(f'Posted as Wonderbot on issue #{issued["number"]}.')


if __name__ == "__main__":
    main()
