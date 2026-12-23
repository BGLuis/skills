#!/usr/bin/env python3
"""Gathers what has to be known about GitHub issues before resolving them.

For each issue: title, state, labels, milestone, type, parent, blockers, the pull
requests that close it (with their state), the body, and the comments. These two are
quoted, so nothing written on GitHub can pass for a line of this script. An issue with
sub-issues also gets the order to work its whole tree in (what blocks comes first, a
sub-issue comes after its own sub-issues), the ones left out of that order and why, and
the same full context for every open sub-issue of its repository.
Then the flags that stop the work (a closed issue, an open blocker, an open pull
request that already closes it or a sub-issue, a blocked-by cycle) and how the given
issues relate to each other (one inside another, same parent, one blocking another).

Usage: python3 issue_context.py ISSUE [ISSUE ...] [-R OWNER/REPO] [--gh PATH]
ISSUE is a number, `#N`, or an issue URL (whose repository wins over -R). Without -R,
`gh` uses the repository of the current directory.
Output: Markdown on stdout. Exit code 1 when an issue cannot be read or is a pull
request, 0 otherwise — flags are information for the agent, not failures.
"""

import argparse
import json
import re
import subprocess
import sys

FIELDS = ("number,title,state,stateReason,url,body,labels,milestone,issueType,parent,"
          "subIssues,blockedBy,closedByPullRequestsReferences,comments")
URL_RE = re.compile(r"^https://github\.com/([^/\s]+/[^/\s]+)/issues/(\d+)(?:[/?#].*)?$")


class GhError(Exception):
    pass


class Gh:
    def __init__(self, exe, repo):
        self.exe, self.repo, self.cache = exe, repo, {}

    def run(self, *args, repo=None):
        target = repo or self.repo
        cmd = [self.exe, *args] + (["-R", target] if target else [])
        try:
            out = subprocess.run(cmd, capture_output=True, text=True, timeout=60, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise GhError(f"`{' '.join(cmd)}` did not run: {exc}") from exc
        if out.returncode != 0:
            raise GhError(f"`{' '.join(cmd)}` failed: {out.stderr.strip() or out.stdout.strip()}")
        return json.loads(out.stdout)

    def issue(self, number, repo=None):
        key = ("issue", repo or self.repo, number)
        if key not in self.cache:
            issue = self.run("issue", "view", str(number), "--json", FIELDS, repo=repo)
            if "/pull/" in issue["url"]:
                raise GhError(f"#{number} is a pull request, not an issue")
            self.cache[key] = issue
        return self.cache[key]

    def pr(self, number, repo):
        key = ("pr", repo, number)
        if key not in self.cache:
            self.cache[key] = self.run("pr", "view", str(number), "--json",
                                       "number,state,isDraft,headRefName,url", repo=repo)
        return self.cache[key]


def parse_ref(ref, default_repo):
    m = URL_RE.match(ref)
    if m:
        return m.group(1), int(m.group(2))
    if re.fullmatch(r"#?\d+", ref):
        return default_repo, int(ref.lstrip("#"))
    raise ValueError(f"'{ref}' is not an issue number, `#N`, or an issue URL")


def nodes(value):
    if isinstance(value, dict):
        return value.get("nodes") or []
    return value or []


def is_open(item):
    return (item or {}).get("state", "").upper() == "OPEN"


def key(item):
    """(repository, number): a number alone is ambiguous once a tree spans repositories."""
    m = URL_RE.match(item["url"])
    return m.group(1), int(m.group(2))


def name(k, home):
    return f"#{k[1]}" if k[0] == home else f"{k[0]}#{k[1]}"


def ref_line(item, home):
    return f"{name(key(item), home)} {item.get('title', '')} ({item.get('state', '?')})".rstrip()


def open_blockers(issue):
    return {key(b) for b in nodes(issue.get("blockedBy")) if is_open(b)}


def read_tree(gh, repo, root):
    """Every sub-issue below `root`, and what each open one waits for.

    Returns the references by key, the full issues by key (open ones of root's repository
    only: the others cannot be resolved from this clone), and the open issues each open
    sub-issue waits for: its blockers, its own sub-issues, and its ancestors' blockers.
    """
    home = key(root)[0]
    refs, full, ancestors = {}, {}, {}

    def visit(issue, above):
        for s in nodes(issue.get("subIssues")):
            k = key(s)
            if k in refs:
                continue
            refs[k], ancestors[k] = s, above
            if is_open(s) and k[0] == home:
                full[k] = gh.issue(k[1], repo)
                visit(full[k], [*above, k])

    visit(root, [])
    waits = {k: set() for k, s in refs.items() if is_open(s)}
    for k in waits:
        if k in full:
            waits[k] = open_blockers(full[k])
        if ancestors[k]:
            waits[ancestors[k][-1]].add(k)
    for k in waits:
        for a in ancestors[k]:
            # A blocker below the ancestor itself only orders the ancestor, not its sub-issues.
            waits[k] |= {b for b in open_blockers(full[a]) if a not in ancestors.get(b, [])}
    return refs, full, waits


def work_order(waits, workable):
    """The workable issues, each after everything it waits for, and the ones in a cycle.

    An issue that waits, directly or not, for something that is not workable is in neither.
    """
    order, done = [], set()
    while ready := [n for n in waits if n in workable and n not in done and waits[n] <= done]:
        order.extend(ready)
        done.update(ready)

    def reaches_itself(start):
        seen, stack = set(), list(waits[start])
        while stack:
            n = stack.pop()
            if n == start:
                return True
            if n not in seen:
                seen.add(n)
                stack.extend(waits.get(n, ()))
        return False

    return order, [n for n in waits if n not in done and reaches_itself(n)]


def header(gh, repo, issue, out):
    """Appends the title and metadata; returns the flags of its closing pull requests."""
    home = key(issue)[0]
    flags = []
    out.extend([f"# #{issue['number']} {issue['title']}", ""])
    meta = [f"**State:** {issue['state']}"
            + (f" ({issue['stateReason']})" if issue.get("stateReason") else ""),
            f"**URL:** {issue['url']}"]
    if issue.get("labels"):
        meta.append("**Labels:** " + ", ".join(lb["name"] for lb in issue["labels"]))
    if issue.get("milestone"):
        meta.append(f"**Milestone:** {issue['milestone'].get('title')}")
    if issue.get("issueType"):
        meta.append(f"**Type:** {issue['issueType'].get('name')}")
    if issue.get("parent"):
        meta.append(f"**Parent:** {ref_line(issue['parent'], home)}")
    blockers = nodes(issue.get("blockedBy"))
    if blockers:
        meta.append("**Blocked by:** " + "; ".join(ref_line(b, home) for b in blockers))
    out.extend(f"- {m}" for m in meta)

    for ref in issue.get("closedByPullRequestsReferences") or []:
        owner = ref.get("repository", {}).get("owner", {}).get("login")
        repo_name = ref.get("repository", {}).get("name")
        pr = gh.pr(ref["number"], f"{owner}/{repo_name}" if owner and repo_name else repo)
        draft = " draft" if pr.get("isDraft") else ""
        out.append(f"- **Closing pull request:** #{pr['number']} {pr['state']}{draft} "
                   f"(`{pr.get('headRefName', '')}`) {pr.get('url', '')}")
        if is_open(pr):
            flags.append(f"pull request #{pr['number']} already closes this issue and is open: "
                         "someone may be on it")
    return flags


def quote(text):
    return "\n".join("> " + line for line in (text or "").strip().splitlines()) or "> (empty)"


def content(issue, out):
    out.extend(["", "## Body", "", quote(issue.get("body"))])
    comments = issue.get("comments") or []
    out.extend(["", f"## Comments ({len(comments)})"])
    for c in comments:
        author = (c.get("author") or {}).get("login", "?")
        out.extend(["", f"### {author} · {c.get('createdAt', '')[:10]}", "", quote(c.get("body"))])


def flag_section(flags, out):
    out.extend(["", "## Flags", ""])
    out.extend([f"- ⚠️ {f}" for f in flags] or ["- none"])
    out.append("")


def sub_issue_section(refs, waits, order, cycle, home, out):
    def names(keys):
        return ", ".join(name(k, home) for k in sorted(keys))

    out.extend(["", f"## Sub-issues ({len(waits)} open of {len(refs)})", ""])
    for i, k in enumerate(order, 1):
        after = f" — after {names(waits[k])}" if waits[k] else ""
        out.append(f"{i}. {ref_line(refs[k], home)}{after}")
    for k in waits:
        if k in order:
            continue
        if k in cycle:
            why = "in a blocked-by cycle"
        elif k[0] != home:
            why = "left out: it lives in another repository"
        else:
            outside = waits[k] - refs.keys()
            inside = (waits[k] & refs.keys()) - set(order)
            reasons = ([f"open {names(outside)}, outside this tree"] if outside else []) \
                + ([f"{names(inside)}, not in this order"] if inside else [])
            why = "left out: waits for " + " and ".join(reasons)
        out.append(f"- {ref_line(refs[k], home)} — {why}")
    out.extend(f"- {ref_line(s, home)} — done" for k, s in refs.items() if k not in waits)


def describe(gh, repo, number, out):
    issue = gh.issue(number, repo)
    home = key(issue)[0]
    refs, full, waits = read_tree(gh, repo, issue)
    order, cycle = work_order(waits, full.keys())

    flags = header(gh, repo, issue, out)
    if not is_open(issue):
        flags.append("the issue is closed: confirm with the user before working on it")
    for b in sorted(open_blockers(issue) - refs.keys()):
        flags.append(f"open blocker {name(b, home)}: it has to close first")
    if refs:
        sub_issue_section(refs, waits, order, cycle, home, out)
    if cycle:
        flags.append("blocked-by cycle among sub-issues "
                     + ", ".join(name(k, home) for k in sorted(cycle)))
    elif waits and not order:
        flags.append("every open sub-issue is left out: nothing here can be worked on yet")

    children = []
    for k in [*order, *(k for k in full if k not in order)]:
        child_flags = header(gh, repo, full[k], children)
        content(full[k], children)
        flag_section(child_flags, children)
        flags.extend(f"sub-issue {name(k, home)}: {f}" for f in child_flags)

    content(issue, out)
    flag_section(flags, out)
    out.extend(children)
    return issue


def relations(issues):
    """How the given issues relate to each other, from the data already read."""
    lines = []
    home = key(issues[0])[0]
    given = {key(i) for i in issues}
    by_parent = {}
    for i in issues:
        me = name(key(i), home)
        parent = key(i["parent"]) if i.get("parent") else None
        if parent in given:
            lines.append(f"{me} is a sub-issue of {name(parent, home)}")
        elif parent:
            by_parent.setdefault(parent, []).append(me)
        for b in nodes(i.get("blockedBy")):
            if key(b) in given:
                lines.append(f"{me} is blocked by {name(key(b), home)}")
    for parent, kids in sorted(by_parent.items()):
        if len(kids) > 1:
            lines.append(", ".join(kids) + f" share the parent {name(parent, home)}")
    return lines


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("issues", nargs="+")
    parser.add_argument("-R", "--repo")
    parser.add_argument("--gh", default="gh")
    args = parser.parse_args(argv[1:])
    gh = Gh(args.gh, args.repo)
    out, read = [], []
    try:
        for ref in args.issues:
            repo, number = parse_ref(ref, args.repo)
            read.append(describe(gh, repo, number, out))
    except (ValueError, GhError, json.JSONDecodeError) as exc:
        print("\n".join(out))
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if len(read) > 1:
        out.append("# Relations between the given issues")
        out.append("")
        out.extend(f"- {line}" for line in relations(read) or ["none found in the issue data"])
        out.append("")
    print("\n".join(out))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
