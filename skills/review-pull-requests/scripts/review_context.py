#!/usr/bin/env python3
"""Gathers what a reviewer must know about a GitHub pull request before reading its diff.

Prints the author and how much the repository trusts them, the command that fetches the
base (`origin` can be the user's fork), and the flags: a closed or draft pull request, a
size too large to review well, code from outside the repository, a change to the rules
agents read, files with no diff to read, and code files the pull request pushes past 1000
lines. Then the issues it closes, the checks, every changed file marked when it runs code
at build, test, or install time, and what was already said: the reviews, the inline
threads, and the conversation.

Usage: python3 review_context.py PR [-R OWNER/REPO] [--gh PATH]
PR is a number, `#N`, or a pull request URL (whose repository wins over -R). Run it inside
the clone, so the fetch command names its remote.
Output: Markdown on stdout. Exit code 1 when the pull request cannot be read.
"""

import argparse
import base64
import json
import re
import shlex
import subprocess
import sys
from urllib.parse import quote

THREADS_QUERY = """
query($owner: String!, $name: String!, $number: Int!, $endCursor: String) {
  repository(owner: $owner, name: $name) {
    pullRequest(number: $number) {
      reviewThreads(first: 100, after: $endCursor) {
        pageInfo { hasNextPage endCursor }
        nodes {
          isResolved isOutdated path line originalLine
          comments(first: 100) {
            nodes { url createdAt body authorAssociation author { login __typename } }
          }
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
TRUSTED = {"OWNER", "MEMBER", "COLLABORATOR"}
# Files whose content runs when the branch is built, tested, installed, or opened in CI or in
# an editor. A new tool brings a new name, so the reading rule for an outside author does not
# depend on this list: it says what to read first.
EXECUTES = re.compile(
    r"(^|/)(\.github/(workflows|actions)|\.circleci|\.buildkite|\.husky|\.devcontainer|\.vscode|"
    r"\.mvn|\.yarn/(plugins|releases)|gradle/wrapper|buildSrc)/"
    r"|(^|/)(action\.ya?ml|(\.gitlab-ci|\.travis|\.drone|\.?appveyor|azure-pipelines|"
    r"bitbucket-pipelines)\.ya?ml|Jenkinsfile|\.gitmodules|"
    r"(GNUm|M|m)akefile|[Jj]ustfile|Taskfile\.ya?ml|CMakeLists\.txt|meson\.build|configure(\.ac)?|"
    r"(Dockerfile|Containerfile|docker-compose)[^/]*|compose[^/]*\.ya?ml|"
    r"WORKSPACE(\.bazel)?|MODULE\.bazel|BUILD(\.bazel)?|build\.zig|Package\.swift|mix\.exs|"
    r"build\.rs|Cargo\.toml|\.cargo/config(\.toml)?|go\.(mod|work)|"
    r"setup\.(py|cfg)|pyproject\.toml|Pipfile|(conftest|noxfile|conf)\.py|tox\.ini|"
    r"package\.json|pnpm-workspace\.yaml|\.npmrc|\.yarnrc(\.yml)?|bunfig\.toml|deno\.jsonc?|"
    r"\.pnpmfile\.[cm]?js|(gulpfile|Gruntfile|[^/]+\.(config|conf)|\.[^/]+rc)\.[cm]?[jt]s|"
    r"Gemfile|Rakefile|[^/]+\.gemspec|Podfile|composer\.json|"
    r"libs\.versions\.toml|[^/]+\.gradle(\.kts)?|gradlew(\.bat)?|mvnw(\.cmd)?|pom\.xml|"
    r"[^/]+\.((cs|fs|vb)proj|props|targets)|"
    r"lefthook\.ya?ml|\.pre-commit-config\.yaml|\.envrc|"
    r"\.?mise\.toml|\.tool-versions|rust-toolchain(\.toml)?)$"
    r"|\.(sh|bash|zsh|fish|ps1|bat|cmd|mk|cmake|bzl|nix)$")
# By the shape of the name, since a new tool brings a new one. Any YAML in the workflows folder is
# a workflow, whatever its name: `gh aw` compiles them to a `.lock.yml`.
LOCKFILE = re.compile(
    r"^(?!\.github/workflows/[^/]+\.ya?ml$)(.*/)?"
    r"([^/]+\.lock(b|file)?|[^/]*[-.]lock\.(json|ya?ml|toml|hcl)|pylock(\.[^/.]+)?\.toml|"
    r"npm-shrinkwrap\.json|go(\.work)?\.sum|Package\.resolved|"
    r"([^/]*(requirements|constraints)[^/]*|requirements/[^/]+)\.(txt|in))$")
# What a coding agent loads as instructions, hooks, or tools when it works in the branch.
AGENT_RULES = re.compile(
    r"(^|/)((AGENTS?|CLAUDE|GEMINI)(\.[^/]+)?\.md|copilot-instructions\.md|\.mcp\.json|"
    r"\.(cursor|windsurf|cline)?rules)$"
    r"|(^|/)(\.(agents|claude|clinerules|codex|cursor|gemini|windsurf|zed)|"
    r"\.github/(instructions|prompts|agents|skills))/")
TEST = re.compile(r"(^|/)(tests?|spec|__tests__|e2e)/|(_test|\.test|\.spec|_spec)\.[a-z]+$|"
                  r"(^|/)test_[^/]+\.py$")
DOC = re.compile(r"\.(md|rst|txt|adoc)$|(^|/)docs?/")
TOO_LARGE = 1000  # Google eng-practices, "Small CLs": 1000 lines is usually too large
LARGE_FILE = 1000  # a file crossing this is asked to be decomposed first, not grown further
LONG_TEXT = 2000  # a bot's summary can run to tens of thousands of characters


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
        return gh(exe, "pr", "checks", str(number), "-R", repo, "--json", "name,bucket")
    except GhError as exc:
        if re.search("no (checks reported|commit found)", str(exc)):
            return []
        raise


def read_threads(exe, repo, number):
    owner, name = repo.split("/", 1)
    pages = gh(exe, "api", "graphql", "--paginate", "--slurp", "-f", f"query={THREADS_QUERY}",
               "-f", f"owner={owner}", "-f", f"name={name}", "-F", f"number={number}")
    return [t for page in pages
            for t in page["data"]["repository"]["pullRequest"]["reviewThreads"]["nodes"]]


def remote_of(repo):
    """The git remote that fetches from `repo`, else a URL for it.

    The URL starts like that of `origin`: the host of an ssh remote may be an alias that picks
    the key, such as `github-work`. An https remote is not copied: it may hold a token.
    """
    remotes = subprocess.run(["git", "remote", "-v"], capture_output=True, text=True, timeout=30,
                             check=False).stdout
    others = []
    for name, url, kind in re.findall(r"^(\S+)\t(\S+) \((\w+)\)", remotes, re.M):
        github = REMOTE_RE.fullmatch(url)
        if github and kind == "fetch":
            if github[2].lower() == repo.lower():
                return name
            others.append((name != "origin", GITHUB if url.startswith("http") else github[1]))
    return f"{min(others)[1] if others else GITHUB}{repo}.git"


def who(item):
    """The author of a comment or a review, and what they are to the repository."""
    # REST puts `ghost` where GraphQL says null: a deleted account.
    author = item.get("author") or item.get("user") or {"login": "ghost"}
    bot = "Bot" in (author.get("__typename"), author.get("type"))
    role = "bot" if bot else item.get("authorAssociation") or item.get("author_association")
    return f"**{author.get('login')}**" + (f" ({role})" if role else "")


def cited(text, url):
    text = (text or "").strip()
    if len(text) > LONG_TEXT:
        text = f"{text[:LONG_TEXT]}… (cut; whole text: {url})"
    return "\n".join("> " + line for line in text.splitlines()) or "> (empty)"


def thread_section(threads):
    def where(t):
        line = t.get("line") or t.get("originalLine")
        return f"`{t['path']}:{line}`" if line else f"`{t['path']}`"

    open_ones = [t for t in threads if not t["isResolved"]]
    out = ["", f"## Inline threads ({len(open_ones)} open of {len(threads)})"]
    for t in open_ones:
        out += ["", f"### {where(t)}" + (" · outdated" if t.get("isOutdated") else "")]
        for c in t["comments"]["nodes"]:
            out += ["", f"{who(c)} · {c['createdAt'][:10]} · {c['url']}", "",
                    cited(c["body"], c["url"])]
    resolved = [(t, t["comments"]["nodes"][0]) for t in threads
                if t["isResolved"] and t["comments"]["nodes"]]
    if resolved:
        out += ["", "Resolved:", ""]
        out += [f"- {where(t)} {who(c)}: {' '.join(c['body'].split())[:160]}" for t, c in resolved]
    return out


def kind_of(name):
    if AGENT_RULES.search(name):
        return "agent rules"
    if LOCKFILE.search(name):
        return "lockfile"
    if EXECUTES.search(name):
        return "executes"
    if TEST.search(name):
        return "test"
    if DOC.search(name):
        return "doc"
    return "code"


def may_cross(f):
    """A modified code file that grew: only its size at the head can tell if it crossed."""
    return (kind_of(f["filename"]) == "code"
            and f.get("status") in ("modified", "renamed", "changed")
            and f.get("additions", 0) > f.get("deletions", 0))


def lines_at(exe, repo, path, sha):
    """The file's line count at `sha`, or None when the API cannot give its content."""
    try:
        item = gh(exe, "api", f"repos/{repo}/contents/{quote(path)}?ref={sha}")
    except GhError:
        return None
    if item.get("encoding") != "base64":  # files over 1 MB come back without content
        return None
    text = base64.b64decode(item["content"]).decode("utf-8", "replace")
    return text.count("\n") + (0 if text.endswith("\n") or not text else 1)


def crossed(files, head_lines):
    """Code files below LARGE_FILE lines at the base and above it at the head."""
    out = []
    for f in files:
        name, added, deleted = f["filename"], f.get("additions", 0), f.get("deletions", 0)
        if kind_of(name) == "code" and f.get("status") == "added" and added > LARGE_FILE:
            out.append(f"`{name}` (new, {added})")
        elif head_lines.get(name):
            before = head_lines[name] - added + deleted
            if before <= LARGE_FILE < head_lines[name]:
                out.append(f"`{name}` ({before} → {head_lines[name]})")
    return out


def render(pr, files, view, reviews, talk, viewer, head_lines, checks, threads):
    out, flags = [], []
    author = pr["user"]["login"]
    association = pr.get("author_association", "NONE")
    trusted = association in TRUSTED
    fork = pr["head"]["repo"] and pr["head"]["repo"]["full_name"] != pr["base"]["repo"]["full_name"]
    size = pr.get("additions", 0) + pr.get("deletions", 0)
    base = pr["base"]
    fetch = shlex.join(["git", "fetch", remote_of(base["repo"]["full_name"]),
                        f"refs/heads/{base['ref']}"])
    header = [f"# PR #{pr['number']} {pr['title']}", "",
              f"- **State:** {pr['state']}" + (" (draft)" if pr.get("draft") else ""),
              f"- **URL:** {pr['html_url']}",
              f"- **Author:** {author} ({association}"
              + (", outside the repository" if not trusted else "") + ")",
              f"- **Branches:** `{base['ref']}` ← `{pr['head']['ref']}`"
              + (f" from the fork {pr['head']['repo']['full_name']}" if fork else "")
              + f" at `{pr['head']['sha']}`",
              f"- **Fetch the base:** `{fetch}`",
              f"- **Size:** +{pr.get('additions', 0)} −{pr.get('deletions', 0)} in "
              f"{pr.get('changed_files', len(files))} files"]
    if pr["state"] != "open":
        flags.append(f"the pull request is {pr['state']}: confirm before reviewing it")
    if pr.get("draft"):
        flags.append("draft: ask whether the author wants a review yet")
    if size > TOO_LARGE:
        flags.append(f"{size} changed lines: too large to review well in one pass; consider "
                     "asking for a split, or say which parts were reviewed")
    if viewer == author:
        flags.append("you are the author: GitHub refuses an approval or a change request on your "
                     "own pull request, so the review can only comment")

    issues = view.get("closingIssuesReferences") or []
    out += ["", "## Issues it closes", ""]
    out += [f"- #{i['number']} {i.get('url', '')}" for i in issues] or [
        "- none: find what asked for this change before judging whether it belongs"]

    failing = [c["name"] for c in checks if c["bucket"] in ("fail", "cancel")]
    pending = [c["name"] for c in checks if c["bucket"] == "pending"]
    out += ["", f"## Checks ({len(checks)}: {len(failing)} failing, {len(pending)} pending)", ""]
    out += [f"- **fail** {n}" for n in failing] + [f"- **pending** {n}" for n in pending] or [
        "- nothing failing or pending" if checks else "- no checks ran on this pull request"]

    kinds = {f["filename"]: kind_of(f["filename"]) for f in files}
    out += ["", "## Files", "", "| File | Status | +/− | Kind |", "|---|---|---|---|"]
    for f in files:
        mark = kinds[f["filename"]]
        if "patch" not in f and f.get("status") != "removed":
            mark += ", no diff shown"
        out.append(f"| `{f['filename']}` | {f.get('status')} | +{f.get('additions', 0)} "
                   f"−{f.get('deletions', 0)} | {mark} |")
    executes = [n for n, k in kinds.items() if k in ("executes", "lockfile")]
    if not trusted and viewer != author:
        flags.append("the author is outside the repository: read the whole diff before running "
                     "anything from this branch" + (
                         ", first the files that run on build, test, or install: "
                         + ", ".join(f"`{n}`" for n in executes) if executes else ""))
    elif executes:
        out.append("")
        out.append("Files that run on build, test, or install: "
                   + ", ".join(f"`{n}`" for n in executes) + ".")
    rules = [n for n, k in kinds.items() if k == "agent rules"]
    if rules:
        flags.append("changes what coding agents load as instructions: "
                     + ", ".join(f"`{n}`" for n in rules) + " — take the project's rules from the "
                     "base commit, and review this change like any other")
    hidden = [f["filename"] for f in files if "patch" not in f and f.get("status") != "removed"]
    if hidden:
        flags.append("no diff from the API for " + ", ".join(f"`{n}`" for n in hidden)
                     + ": read them in the checkout")
    code = [n for n, k in kinds.items() if k == "code"]
    if code and not any(k == "test" for k in kinds.values()):
        flags.append("code changes with no test change: ask how the change is verified")
    grown = crossed(files, head_lines)
    if grown:
        flags.append(f"code files pushed past {LARGE_FILE} lines: " + ", ".join(grown)
                     + " — ask whether to decompose first, unless the size has a structural reason")
    uncounted = [n for n, count in head_lines.items() if count is None]
    if uncounted:
        flags.append("could not count the lines of " + ", ".join(f"`{n}`" for n in uncounted)
                     + f" at the head: check in the checkout whether they pass {LARGE_FILE}")

    out += ["", f"## Reviews already left ({len(reviews)})", ""]
    for r in reviews:
        out.append(f"- {who(r)} {r.get('state')} {(r.get('submitted_at') or '')[:10]} at "
                   f"`{r.get('commit_id') or 'unknown commit'}`")
        if (r.get("body") or "").strip():
            out += ["", cited(r["body"], r.get("html_url")), ""]
    if not reviews:
        out.append("- none")

    out += thread_section(threads)
    still_open = sum(1 for t in threads if not t["isResolved"])
    if still_open:
        flags.append(f"{still_open} inline thread(s) still open: do not repeat them; say whether "
                     "the change addresses each")
    out += ["", f"## Conversation ({len(talk)})"]
    for c in talk:
        out += ["", f"{who(c)} · {(c.get('created_at') or '')[:10]} · {c.get('html_url')}", "",
                cited(c.get("body"), c.get("html_url"))]

    out += ["", "## Description", ""]
    out.append("\n".join("> " + line for line in (pr.get("body") or "").strip().splitlines())
               or "> (empty)")
    if not (pr.get("body") or "").strip():
        flags.append("no description: ask what the change is for and how it was tested")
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
        pr = gh(args.gh, "api", f"repos/{repo}/pulls/{number}")
        files = rest(args.gh, f"repos/{repo}/pulls/{number}/files")
        view = gh(args.gh, "pr", "view", str(number), "-R", repo, "--json",
                  "closingIssuesReferences")
        reviews = rest(args.gh, f"repos/{repo}/pulls/{number}/reviews")
        talk = rest(args.gh, f"repos/{repo}/issues/{number}/comments")
        checks = read_checks(args.gh, repo, number)
        threads = read_threads(args.gh, repo, number)
        viewer = gh(args.gh, "api", "user").get("login")
        head_lines = {f["filename"]: lines_at(args.gh, repo, f["filename"], pr["head"]["sha"])
                      for f in files if may_cross(f)}
    except (ValueError, GhError, KeyError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(render(pr, files, view, reviews, talk, viewer, head_lines, checks, threads), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
