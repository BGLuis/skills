#!/usr/bin/env python3
"""Gathers every piece of feedback a GitHub pull request is waiting on.

Reads the four places feedback lives — inline review threads (GraphQL, the only view
with `isResolved`), inline review comments (REST, to catch any comment no thread
returned), the review summaries, and the conversation comments — plus the checks, the
merge state, and the issues the pull request closes. Prints them as Markdown: first the
commands that fetch the base and push to the head (`origin` can be neither: a fork's head
is in the fork) and the flags that stop or limit the work, then the feedback, with what is
new since the last commit.

Usage: python3 pr_context.py PR [-R OWNER/REPO] [--gh PATH]
PR is a number, `#N`, or a pull request URL (whose repository wins over -R). Without
-R, the repository of the current directory is used. Run it inside the clone, so the
commands name its remotes.
Output: Markdown on stdout. Exit code 1 when the pull request cannot be read.
"""

import argparse
import json
import re
import shlex
import subprocess
import sys

PR_FIELDS = ("number,title,state,isDraft,url,body,baseRefName,headRefName,headRefOid,"
             "headRepository,headRepositoryOwner,isCrossRepository,maintainerCanModify,"
             "mergeable,mergeStateStatus,reviewDecision,closingIssuesReferences")
THREADS_QUERY = """
query($owner: String!, $name: String!, $number: Int!, $endCursor: String) {
  repository(owner: $owner, name: $name) {
    viewerPermission
    pullRequest(number: $number) {
      authorAssociation
      author { login __typename }
      headRepository { viewerPermission }
      commits(last: 1) { nodes { commit { committedDate } } }
      reviewThreads(first: 100, after: $endCursor) {
        pageInfo { hasNextPage endCursor }
        nodes {
          id isResolved isOutdated path line originalLine viewerCanResolve viewerCanReply
          comments(first: 100) {
            nodes { url createdAt body authorAssociation author { login __typename } }
          }
        }
      }
    }
  }
}"""
REVIEWS_QUERY = """
query($owner: String!, $name: String!, $number: Int!, $endCursor: String) {
  repository(owner: $owner, name: $name) {
    pullRequest(number: $number) {
      reviews(first: 100, after: $endCursor) {
        pageInfo { hasNextPage endCursor }
        nodes {
          state body submittedAt authorAssociation authorCanPushToRepository
          author { login __typename }
        }
      }
    }
  }
}"""
GITHUB = "https://github.com/"
URL_RE = re.compile(r"^https://github\.com/([^/\s]+/[^/\s]+)/pull/(\d+)(?:[/?#].*)?$")
REMOTE_RE = re.compile(  # how the URL starts, then the repository
    r"((?:\w+://)?(?:[^@/]+@)?(?:ssh\.)?github(?:\.com)?(?:[-_][^./:]*)?(?::\d+)?[:/])"
    r"(.+?)(?:\.git)?/?", re.I)
RUN_RE = re.compile(r"github\.com/([^/]+/[^/]+)/actions/runs/(\d+)(?:/job/(\d+))?")
TRUSTED = {"OWNER", "MEMBER", "COLLABORATOR"}
WRITERS = {"ADMIN", "MAINTAIN", "WRITE"}
GHOST = {"login": "ghost"}  # REST puts it where GraphQL says null: a deleted account


class GhError(Exception):
    pass


def gh(exe, *args):
    out = subprocess.run([exe, *args], capture_output=True, text=True, timeout=120, check=False)
    if out.returncode != 0:
        raise GhError(f"`gh {' '.join(args[:3])} …` failed: "
                      f"{out.stderr.strip() or out.stdout.strip()}")
    return json.loads(out.stdout)


def rest(exe, path):
    """Every item of a REST list. `gh pr view` does not tell a bot from a person; this does."""
    return [item for page in gh(exe, "api", path, "--paginate", "--slurp") for item in page]


def graphql(exe, query, repo, number):
    """The repository in each page of the answer."""
    owner, name = repo.split("/", 1)
    pages = gh(exe, "api", "graphql", "--paginate", "--slurp", "-f", f"query={query}",
               "-f", f"owner={owner}", "-f", f"name={name}", "-F", f"number={number}")
    return [page["data"]["repository"] for page in pages]


def parse_ref(ref, default_repo):
    m = URL_RE.match(ref)
    if m:
        return m.group(1), int(m.group(2))
    if re.fullmatch(r"#?\d+", ref):
        return default_repo, int(ref.lstrip("#"))
    raise ValueError(f"'{ref}' is not a pull request number, `#N`, or a pull request URL")


def read_checks(exe, repo, number):
    """Every check at its latest run: `gh pr checks` drops the runs a newer one replaced."""
    try:
        checks = gh(exe, "pr", "checks", str(number), "-R", repo, "--json",
                    "name,workflow,bucket,link")
    except GhError as exc:
        if re.search("no (checks reported|commit found)", str(exc)):
            return []
        raise
    return [(f"{c['workflow']} / {c['name']}" if c.get("workflow") else c["name"],
             "fail" if c["bucket"] == "cancel" else c["bucket"], c.get("link") or "")
            for c in checks]


def remote_of(repo, direction, base):
    """The git remote whose `direction` (fetch or push) URL is `repo`, else a URL for it.

    The URL starts like that of the remote of `base`, or else of `origin`: the host of an ssh
    remote may be an alias that picks the key, such as `github-work`. An https remote is not
    copied: it may hold a token.
    """
    remotes = subprocess.run(["git", "remote", "-v"], capture_output=True, text=True, timeout=30,
                             check=False).stdout
    others = []
    for name, url, kind in re.findall(r"^(\S+)\t(\S+) \((\w+)\)", remotes, re.M):
        github = REMOTE_RE.fullmatch(url)
        if github and kind == direction:
            if github[2].lower() == repo.lower():
                return name
            others.append((github[2].lower() != base.lower(), name != "origin",
                           GITHUB if url.startswith("http") else github[1]))
    return f"{min(others)[2] if others else GITHUB}{repo}.git"


def command(*args):
    """A command to paste in a shell: the author of a fork chooses the name of its branch."""
    return f"`{shlex.join(args)}`"


def who(item, writers=()):
    """The author of a comment or a review, and what they are to the repository."""
    author = item.get("author") or item.get("user") or GHOST
    bot = "Bot" in (author.get("__typename"), author.get("type"))
    role = "bot" if bot else item.get("authorAssociation") or item.get("author_association")
    if author.get("login") in writers:
        role = f"{role}, can push"
    return f"**{author.get('login')}**" + (f" ({role})" if role else "")


def one_line(text, limit=100):
    flat = " ".join((text or "").split())
    return flat if len(flat) <= limit else flat[:limit - 1] + "…"


def quote(text):
    return "\n".join("> " + line for line in (text or "").strip().splitlines()) or "> (empty)"


def render(pr, threads, rest_comments, checks, viewer, fetch_from, push_to):
    out, flags = [], []
    pr_author = (pr["author"] or GHOST)["login"]
    if viewer and viewer != pr_author:
        flags.append(f"you ({viewer}) are not the author: commits go to {pr_author}'s branch, "
                     "so keep their intent and say so in the plan")
    last_push = pr["lastCommit"]
    # The association hides a private membership from people outside the organization.
    writers = {r["author"]["login"] for r in pr["reviews"]
               if r["author"] and r["authorCanPushToRepository"]}

    def new(ts):
        return " · **new since the last commit**" if last_push and ts and ts > last_push else ""

    fetch = command("git", "fetch", fetch_from, f"refs/heads/{pr['baseRefName']}")
    if push_to:
        # By name: in a shell left in the user's checkout, `HEAD` is another branch.
        target = [push_to, f"resolve-pr-{pr['number']}:refs/heads/{pr['headRefName']}"]
        # With the SHA: a push to a URL has no remote-tracking branch for a bare lease to compare.
        lease = f"--force-with-lease={pr['headRefName']}:{pr['headRefOid']}"
        push = [f"- **Push:** {command('git', 'push', *target)}",
                f"- **Push after a rebase:** {command('git', 'push', lease, *target)}"]
    else:
        push = ["- **Push:** the head repository no longer exists"]
    fork = pr.get("isCrossRepository")
    head_owner = (pr.get("headRepositoryOwner") or {}).get("login", "?")
    header = [f"# PR #{pr['number']} {pr['title']}", "",
              f"- **State:** {pr['state']}" + (" (draft)" if pr.get("isDraft") else ""),
              f"- **URL:** {pr['url']}",
              f"- **Author:** {who(pr)}",
              f"- **Branches:** `{pr['baseRefName']}` ← `{pr['headRefName']}`"
              + (f" (fork of {head_owner})" if fork else "")
              + f" at `{pr['headRefOid']}`",
              f"- **Fetch the base:** {fetch}", *push,
              f"- **Merge state:** {pr.get('mergeable')} / {pr.get('mergeStateStatus')}",
              f"- **Review decision:** {pr.get('reviewDecision') or 'none'}",
              f"- **Last commit:** {last_push or 'unknown'}"]
    if pr["state"] != "OPEN":
        flags.append(f"the pull request is {pr['state']}: confirm before changing it")
    if pr.get("mergeable") == "CONFLICTING":
        flags.append(f"conflicts with `{pr['baseRefName']}`: merge the base into the branch")
    if pr.get("mergeable") == "UNKNOWN" and pr["state"] == "OPEN":
        flags.append("GitHub is still calculating whether it conflicts with "
                     f"`{pr['baseRefName']}`: run this again before planning")
    if pr["authorAssociation"] not in TRUSTED and viewer != pr_author:
        flags.append("the author is outside the repository: read the whole diff before running "
                     "anything from this branch")
    if not push_to:
        flags.append("the head repository no longer exists: the fixes cannot reach this pull "
                     "request; offer a new one")
    elif pr["headPermission"] not in WRITERS and not (
            pr["viewerPermission"] in WRITERS and pr["maintainerCanModify"]):
        flags.append("you cannot push to this branch: " + (
            "ask the author to turn on \"Allow edits from maintainers\", or"
            if pr["viewerPermission"] in WRITERS else "you have no write access, so")
            + " propose the changes another way")

    issues = pr.get("closingIssuesReferences") or []
    out += ["", "## Issues this pull request closes", ""]
    out += [f"- #{i['number']} {i.get('url', '')}" for i in issues] or ["- none"]

    counts = {b: sum(1 for _, x, _ in checks if x == b)
              for b in ("fail", "pending", "pass", "skipping")}
    out += ["", f"## Checks ({counts['fail']} failing, {counts['pending']} pending, "
                f"{counts['pass']} passing, {counts['skipping']} skipped)", ""]
    for name, bucket, url in checks:
        if bucket in ("fail", "pending"):
            run = RUN_RE.search(url)
            how = ""
            if run and bucket == "fail":
                where, run_id, job = run.groups()
                how = " — log: " + command("gh", "run", "view", run_id, "-R", where,
                                            *(["--job", job] if job else []), "--log-failed")
            out.append(f"- **{bucket}** {name}{how} {'' if run else url}".rstrip())
    if not any(b in ("fail", "pending") for _, b, _ in checks):
        out.append("- nothing failing or pending")
    if counts["fail"]:
        flags.append(f"{counts['fail']} failing check(s)")
    if counts["pending"]:
        flags.append(f"{counts['pending']} check(s) still running: wait before judging them")

    open_threads = [t for t in threads if not t.get("isResolved")]
    covered = {c.get("url") for t in threads for c in t["comments"]["nodes"]}
    out += ["", f"## Unresolved review threads ({len(open_threads)} of {len(threads)})"]
    cannot_resolve = 0
    for t in open_threads:
        comments = t["comments"]["nodes"]
        last = comments[-1] if comments else {}
        last_author = (last.get("author") or {}).get("login", "?")
        waiting = "the reviewer" if last_author == pr_author else "an answer from the PR side"
        line = t.get("line") or t.get("originalLine")
        where = f"`{t.get('path')}:{line}`" if line else f"`{t.get('path')}`"
        out += ["", f"### {where}" + (" · outdated" if t.get("isOutdated") else ""), "",
                f"- **Thread:** `{t['id']}` · waiting for {waiting}"
                + ("" if t.get("viewerCanResolve") else " · you cannot resolve it")
                + new(last.get("createdAt", ""))]
        cannot_resolve += 0 if t.get("viewerCanResolve") else 1
        for c in comments:
            out += ["", f"{who(c, writers)} · {c.get('createdAt', '')[:10]} · {c.get('url', '')}",
                    "", quote(c.get("body"))]
    mine = sum(1 for t in open_threads
               if ((t["comments"]["nodes"] or [{}])[0].get("author") or {}).get("login") == viewer)
    if mine:
        flags.append(f"you opened {mine} of the unresolved thread(s): a reply would answer your "
                     "own review; confirm who should reply before drafting")
    if cannot_resolve:
        flags.append(f"you cannot resolve {cannot_resolve} open thread(s) on this repository: "
                     "reply, and leave resolving to someone with write access")

    orphans = [c for c in rest_comments if c.get("html_url") not in covered]
    if orphans:
        out += ["", f"## Inline comments outside any thread ({len(orphans)})"]
        for c in orphans:
            out += ["", f"- {who(c, writers)} on "
                        f"`{c.get('path')}:{c.get('line') or c.get('original_line')}` · id "
                        f"`{c.get('id')}` · {c.get('html_url')}{new(c.get('created_at', ''))}",
                    "", quote(c.get("body"))]

    reviews = [r for r in pr["reviews"] if (r.get("body") or "").strip()]
    out += ["", f"## Review summaries ({len(reviews)} with text)"]
    for r in reviews:
        out += ["", f"{who(r, writers)} · {r.get('state')} · "
                    f"{(r.get('submittedAt') or '')[:10]}{new(r.get('submittedAt'))}",
                "", quote(r.get("body"))]
    if pr.get("reviewDecision") == "CHANGES_REQUESTED":
        flags.append("changes requested: a reviewer must approve again after the fixes")

    convo = [c for c in pr.get("comments") or [] if (c.get("body") or "").strip()]
    out += ["", f"## Conversation comments ({len(convo)})"]
    for c in convo:
        out += ["", f"{who(c, writers)} · {(c.get('created_at') or '')[:10]} · "
                    f"{c.get('html_url')}{new(c.get('created_at'))}", "", quote(c.get("body"))]

    out += ["", "## Description", "", quote(pr.get("body"))]
    header += ["", "## Flags", ""] + ([f"- ⚠️ {f}" for f in flags] or ["- none"])
    return "\n".join(header + out) + "\n"


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("pr")
    parser.add_argument("-R", "--repo")
    parser.add_argument("--gh", default="gh")
    args = parser.parse_args(argv[1:])
    try:
        repo, number = parse_ref(args.pr, args.repo)
        if not repo:
            repo = gh(args.gh, "repo", "view", "--json", "nameWithOwner")["nameWithOwner"]
        pr = gh(args.gh, "pr", "view", str(number), "-R", repo, "--json", PR_FIELDS)
        pages = graphql(args.gh, THREADS_QUERY, repo, number)
        first = pages[0]["pullRequest"]
        commits = first["commits"]["nodes"]
        pr.update(author=first["author"], authorAssociation=first["authorAssociation"],
                  viewerPermission=pages[0]["viewerPermission"],
                  headPermission=(first["headRepository"] or {}).get("viewerPermission"),
                  lastCommit=commits[0]["commit"]["committedDate"] if commits else "",
                  reviews=[r for page in graphql(args.gh, REVIEWS_QUERY, repo, number)
                           for r in page["pullRequest"]["reviews"]["nodes"]],
                  comments=rest(args.gh, f"repos/{repo}/issues/{number}/comments"))
        threads = [t for page in pages for t in page["pullRequest"]["reviewThreads"]["nodes"]]
        rest_comments = rest(args.gh, f"repos/{repo}/pulls/{number}/comments")
        checks = read_checks(args.gh, repo, number)
        viewer = gh(args.gh, "api", "user").get("login")
    except (ValueError, GhError, KeyError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    head = [(pr.get("headRepositoryOwner") or {}).get("login"),
            (pr.get("headRepository") or {}).get("name")]
    push_to = remote_of("/".join(head), "push", repo) if all(head) else None
    print(render(pr, threads, rest_comments, checks, viewer, remote_of(repo, "fetch", repo),
                 push_to), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
