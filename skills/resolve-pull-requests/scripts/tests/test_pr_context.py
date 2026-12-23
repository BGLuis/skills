"""Run: python3 -m unittest discover -s scripts/tests   (from the skill directory)

pr_context.py is the list of what a pull request is waiting on. A comment it drops is a
reviewer ignored; a resolved thread it shows as open is work redone; a push command that
names the wrong repository puts unreviewed commits on somebody's branch, or on `main`. Each
test pins one of those.
"""

import contextlib
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent))

import pr_context  # noqa: E402

LAST_COMMIT = "2026-10-10T12:00:00Z"
HEAD = "abc1234def567" + "0" * 27


def pr(**fields):
    base = {"number": 7, "title": "Fix the cache", "state": "OPEN", "isDraft": False,
            "url": "https://github.com/o/r/pull/7", "body": "## Problem\n\nslow",
            "author": {"login": "me"}, "baseRefName": "main", "headRefName": "fix/7",
            "headRefOid": HEAD, "headRepository": {"name": "r"},
            "headRepositoryOwner": {"login": "o"}, "isCrossRepository": False,
            "maintainerCanModify": False, "mergeable": "MERGEABLE",
            "mergeStateStatus": "CLEAN", "reviewDecision": "", "closingIssuesReferences": []}
    base.update(fields)
    return base


def comment(login, body, url, created="2026-10-09T00:00:00Z", typename="User",
            association="MEMBER"):
    return {"url": url, "createdAt": created, "body": body, "authorAssociation": association,
            "author": login and {"login": login, "__typename": typename}}


def review(login, body, state="COMMENTED", created="2026-10-09T00:00:00Z", typename="User",
           association="MEMBER", can_push=False):
    return {"state": state, "body": body, "submittedAt": created,
            "authorAssociation": association, "authorCanPushToRepository": can_push,
            "author": login and {"login": login, "__typename": typename}}


def rest(login, body, url="u", created="2026-10-09T00:00:00Z", kind="User",
         association="MEMBER", **fields):
    """A comment as the REST API returns it."""
    return {"html_url": url, "created_at": created, "body": body,
            "author_association": association, "user": {"login": login, "type": kind}, **fields}


def fork(**fields):
    return pr(**{"isCrossRepository": True, "headRepositoryOwner": {"login": "contrib"},
                 "author": {"login": "contrib"}, "maintainerCanModify": True, **fields})


def thread(tid, comments, resolved=False, can_resolve=True, outdated=False, path="src/a.rs",
           line=12):
    return {"id": tid, "isResolved": resolved, "isOutdated": outdated, "path": path,
            "line": line, "originalLine": 9, "viewerCanResolve": can_resolve,
            "viewerCanReply": True, "comments": {"nodes": comments}}


class PrContextTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.fixture = self.tmp / "fixture.json"
        self.gh = self.tmp / "gh"
        self.gh.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{HERE / "fake_gh.py"}" "$@"\n')
        self.gh.chmod(self.gh.stat().st_mode | stat.S_IEXEC)
        # Nor the user's git configuration: an `insteadOf` rule changes what `git remote -v` prints
        env = mock.patch.dict(os.environ, FAKE_GH_FIXTURE=str(self.fixture), GIT_CONFIG_COUNT="0",
                              GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_SYSTEM=os.devnull)
        env.start()
        self.addCleanup(env.stop)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.tmp)  # `git remote -v` must not see the clone the tests run from

    def remotes(self, **urls):
        subprocess.run(["git", "init", "-q"], check=True)
        for name, url in urls.items():
            subprocess.run(["git", "remote", "add", name, url], check=True)

    def run_with(self, data, ref="7", repo="o/r"):
        fixture = {"pr": pr(), "repo": repo or "o/r", **data}
        fixture.setdefault("commits", ["2026-10-01T00:00:00Z", LAST_COMMIT])
        self.fixture.write_text(json.dumps(fixture))
        out, err = io.StringIO(), io.StringIO()
        args = ["pr_context", ref, "--gh", str(self.gh)] + (["-R", repo] if repo else [])
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = pr_context.main(args)
        return code, out.getvalue(), err.getvalue()

    def test_the_header_holds_the_state_and_the_commands_the_steps_name(self):
        self.remotes(origin="https://github.com/o/r.git")
        _, out, _ = self.run_with({"pr": fork(isDraft=True, reviewDecision="APPROVED")})
        there = "https://github.com/contrib/r.git resolve-pr-7:refs/heads/fix/7"
        self.assertEqual(out.split("\n## ")[0], "\n".join([
            "# PR #7 Fix the cache", "",
            "- **State:** OPEN (draft)",
            "- **URL:** https://github.com/o/r/pull/7",
            "- **Author:** **contrib** (MEMBER)",
            f"- **Branches:** `main` ← `fix/7` (fork of contrib) at `{HEAD}`",
            "- **Fetch the base:** `git fetch origin refs/heads/main`",
            f"- **Push:** `git push {there}`",
            f"- **Push after a rebase:** `git push --force-with-lease=fix/7:{HEAD} {there}`",
            "- **Merge state:** MERGEABLE / CLEAN",
            "- **Review decision:** APPROVED",
            f"- **Last commit:** {LAST_COMMIT}", ""]))
        _, out, _ = self.run_with({"commits": []})
        for line in ("- **State:** OPEN", f"- **Branches:** `main` ← `fix/7` at `{HEAD}`",
                     "- **Review decision:** none", "- **Last commit:** unknown"):
            self.assertIn(f"\n{line}\n", out)

    def test_everything_people_wrote_is_read_to_the_last_page(self):
        _, out, _ = self.run_with({
            "rest": [[rest("a", "x", id=1, path="a", line=1)],
                     [rest("b", "last inline", "u2", id=2, path="b", line=None, original_line=9)]],
            "reviews": [[review("a", "x")], [review("b", "last review")]],
            "conversation": [[rest("a", "x")], [rest("b", "last comment")]]})
        for last in ("last inline", "last review", "last comment", "`b:9` · id `2` · u2"):
            self.assertIn(last, out)
        self.assertIn("**b** (MEMBER) · COMMENTED · 2026-10-09\n", out)

    def test_only_unresolved_threads_are_listed_across_pages(self):
        pages = [[thread("T1", [comment("rev", "rename this", "u1")]),
                  thread("T2", [comment("rev", "fixed already", "u2")], resolved=True)],
                 [thread("T3", [comment("rev", "add a test", "u3")], outdated=True, line=None)]]
        code, out, _ = self.run_with({"threads": pages})
        self.assertEqual(code, 0)
        self.assertIn("## Unresolved review threads (2 of 3)\n\n### `src/a.rs:12`\n\n"
                      "- **Thread:** `T1` · waiting for an answer from the PR side\n\n"
                      "**rev** (MEMBER) · 2026-10-09 · u1\n\n> rename this\n", out)
        self.assertIn("### `src/a.rs:9` · outdated\n\n- **Thread:** `T3`", out)
        self.assertNotIn("`T2`", out)

    def test_thread_says_who_it_waits_for_and_what_is_new(self):
        answered = thread("T1", [comment("rev", "why?", "u1"),
                                 comment("me", "because", "u2", created="2026-10-11T00:00:00Z")])
        pending = thread("T2", [comment("rev", "rename", "u3", created="2026-10-11T00:00:00Z")])
        _, out, _ = self.run_with({"threads": [[answered, pending]]})
        self.assertIn("`T1` · waiting for the reviewer", out)
        self.assertIn("`T2` · waiting for an answer from the PR side · **new since the last "
                      "commit**", out)

    def test_inline_comment_missing_from_every_thread_is_shown(self):
        threads = [[thread("T1", [comment("rev", "x", "https://g/c1")])]]
        inline = [[rest("rev", "x", "https://g/c1", id=11, path="a", line=1),
                   rest("rev", "use a const", "https://g/c2", id=12, path="src/b.rs", line=4)]]
        _, out, _ = self.run_with({"threads": threads, "rest": inline})
        self.assertIn("## Inline comments outside any thread (1)", out)
        self.assertIn("`src/b.rs:4` · id `12`", out)

    def test_failing_check_points_to_its_log_and_pending_one_is_flagged(self):
        checks = [{"name": "test", "workflow": "CI", "bucket": "fail",
                   "link": "https://github.com/o/r/actions/runs/55/job/66"},
                  {"name": "e2e", "workflow": "CI", "bucket": "cancel",
                   "link": "https://github.com/o/r/actions/runs/55/job/67"},
                  {"name": "lint", "workflow": "", "bucket": "pending", "link": ""},
                  {"name": "docs", "workflow": "CI", "bucket": "skipping", "link": ""},
                  {"name": "ci/legacy", "workflow": "", "bucket": "pass", "link": ""}]
        _, out, _ = self.run_with({"checks": checks})
        self.assertIn("(2 failing, 1 pending, 1 passing, 1 skipped)", out)
        self.assertIn("**fail** CI / test — log: `gh run view 55 -R o/r --job 66 --log-failed`\n",
                      out)
        self.assertIn("**fail** CI / e2e", out)
        self.assertNotIn("ci/legacy", out)
        self.assertIn("**pending** lint", out)
        self.assertIn("1 check(s) still running", out)

    def test_a_link_someone_else_wrote_cannot_run_a_command(self):
        link = "https://github.com/o/$(touch${IFS}pwned)/actions/runs/5"
        checks = [{"name": "x", "workflow": "", "bucket": "fail", "link": link}]
        _, out, _ = self.run_with({"checks": checks})
        self.assertIn("`gh run view 5 -R 'o/$(touch${IFS}pwned)' --log-failed`", out)

    def test_only_a_missing_check_run_reads_as_no_checks(self):
        code, out, _ = self.run_with({})
        self.assertEqual(code, 0)
        self.assertIn("(0 failing, 0 pending, 0 passing, 0 skipped)", out)
        self.assertEqual(self.run_with({"commits": []})[0], 0)  # `gh` words that one differently
        code, _, err = self.run_with({"checks_error": "HTTP 502: Bad Gateway"})
        self.assertEqual(code, 1)
        self.assertIn("HTTP 502", err)

    def test_conflict_fork_and_closed_state_are_flagged(self):
        _, out, _ = self.run_with({"pr": fork(mergeable="CONFLICTING", state="MERGED")})
        self.assertIn("conflicts with `main`", out)
        self.assertIn("the pull request is MERGED", out)

    def test_a_branch_the_viewer_cannot_push_to_is_flagged(self):
        ask, no_access = ("ask the author to turn on \"Allow edits from maintainers\", or",
                          "you have no write access, so")
        for why, data, base, head, reason in (
                ("writes to the repository", pr(), "WRITE", "WRITE", None),
                ("only reads the repository", pr(), "READ", "READ", no_access),
                ("maintainer, and the fork allows edits", fork(), "MAINTAIN", "READ", None),
                ("maintainer, and it does not", fork(maintainerCanModify=False),
                 "ADMIN", "READ", ask),
                ("stranger, and the fork allows edits", fork(), "TRIAGE", "READ", no_access),
                ("writes to the fork", fork(maintainerCanModify=False), "READ", "ADMIN", None)):
            with self.subTest(why):
                _, out, _ = self.run_with({"pr": data, "permission": base,
                                           "head_permission": head})
                flag = f"you cannot push to this branch: {reason} propose the changes another way\n"
                self.assertEqual(flag in out, reason is not None)
                self.assertEqual("you cannot push" in out, reason is not None)

    def test_push_goes_to_the_head_repository_never_to_the_base_of_a_fork(self):
        self.remotes(origin="https://github.com/o/r.git")
        _, out, _ = self.run_with({"pr": fork(headRefName="main")})
        self.assertIn("`git push https://github.com/contrib/r.git resolve-pr-7:refs/heads/main`",
                      out)
        self.assertIn("`git fetch origin refs/heads/main`", out)  # a tag may be called `main` too
        _, out, _ = self.run_with({})
        self.assertIn("`git push origin resolve-pr-7:refs/heads/fix/7`", out)

    def test_the_base_comes_from_upstream_when_origin_is_the_users_fork(self):
        self.remotes(origin="git@github.com:contrib/r.git", upstream="git@github.com:O/R")
        _, out, _ = self.run_with({"pr": fork(), "viewer": "contrib"})
        self.assertIn("`git fetch upstream refs/heads/main`", out)
        self.assertIn("`git push origin resolve-pr-7:refs/heads/fix/7`", out)
        subprocess.run(["git", "remote", "remove", "upstream"], check=True)
        _, out, _ = self.run_with({"pr": fork(), "viewer": "contrib"})
        self.assertIn("`git fetch git@github.com:o/r.git refs/heads/main`", out)

    def test_a_remote_is_recognized_whatever_the_capitals(self):
        self.remotes(origin="https://github.com/own/Repo.git")
        _, out, _ = self.run_with({}, repo="Own/repo")
        self.assertIn("`git fetch origin refs/heads/main`", out)

    def test_only_a_remote_of_that_very_repository_on_github_is_used(self):
        self.remotes(a="https://github.com/xo/r.git", b="https://github.com/o/r2.git",
                     c="https://notgithub.com/o/r.git", d="/srv/github/o/r.git",
                     e="https://github.acme.com/o/r.git", f="git@github.com.evil.example:o/r.git")
        _, out, _ = self.run_with({})
        self.assertIn("`git push https://github.com/o/r.git resolve-pr-7:refs/heads/fix/7`", out)
        for url in ("git@github-work:o/r.git", "git@github.com-work:o/r.git",
                    "ssh://git@ssh.github.com:443/o/r.git", "https://user:token@github.com/o/r/"):
            with self.subTest(url=url):
                subprocess.run(["git", "remote", "set-url", "a", url], check=True)
                _, out, _ = self.run_with({})
                self.assertIn("`git push a resolve-pr-7:refs/heads/fix/7`", out)
                self.assertNotIn("token", out)

    def test_a_fork_is_reached_the_way_the_clone_reaches_github(self):
        """An ssh alias picks the key; an https URL may hold a token, which is never printed."""
        self.remotes(origin="https://github.com/o/r.git", z="git@github-other:me/notes.git")
        for url, there in (
                ("git@github-work:o/r.git", "git@github-work:contrib/r.git"),
                ("ssh://git@ssh.github.com:443/o/r", "ssh://git@ssh.github.com:443/contrib/r.git"),
                ("https://me:token@github.com/o/r.git", "https://github.com/contrib/r.git")):
            with self.subTest(url=url):
                subprocess.run(["git", "remote", "set-url", "origin", url], check=True)
                _, out, _ = self.run_with({"pr": fork()})
                self.assertIn(f"`git push {there} resolve-pr-7:refs/heads/fix/7`", out)

    def test_a_fork_is_reached_with_the_account_that_reaches_the_base(self):
        """Maintainers push to a fork with their access to the base repository."""
        self.remotes(a="git@github-other:me/notes.git", origin="git@github-own:me/r.git",
                     upstream="git@github-work:o/r.git", z="git@github-other:me/dotfiles.git")
        _, out, _ = self.run_with({"pr": fork()})
        self.assertIn("`git push git@github-work:contrib/r.git resolve-pr-7:", out)
        subprocess.run(["git", "remote", "remove", "upstream"], check=True)
        _, out, _ = self.run_with({"pr": fork()})
        self.assertIn("`git fetch git@github-own:o/r.git refs/heads/main`", out)
        self.assertIn("`git push git@github-own:contrib/r.git resolve-pr-7:", out)

    def test_a_remote_without_a_url_is_passed_over(self):
        self.remotes(origin="https://github.com/o/r.git")
        subprocess.run(["git", "config", "remote.a.prune", "true"], check=True)
        code, out, _ = self.run_with({})
        self.assertEqual(code, 0)
        self.assertIn("`git fetch origin refs/heads/main`", out)

    def test_a_remote_that_pushes_elsewhere_is_not_the_push_target(self):
        self.remotes(origin="https://github.com/o/r.git")
        subprocess.run(["git", "remote", "set-url", "--push", "origin",
                        "https://github.com/me/r.git"], check=True)
        _, out, _ = self.run_with({})
        self.assertIn("`git fetch origin refs/heads/main`", out)
        self.assertIn("`git push https://github.com/o/r.git resolve-pr-7:refs/heads/fix/7`", out)

    def test_an_outside_authors_code_is_flagged_before_anything_runs_it(self):
        flag = "read the whole diff before running anything from this branch"
        _, out, _ = self.run_with({"pr": fork(), "association": "NONE"})
        self.assertIn("**Author:** **contrib** (NONE)", out)
        self.assertIn(flag, out)
        _, out, _ = self.run_with({"pr": fork(), "association": "NONE", "viewer": "contrib"})
        self.assertNotIn(flag, out)  # their own code
        for trusted in ("OWNER", "MEMBER", "COLLABORATOR"):
            _, out, _ = self.run_with({"pr": fork(), "association": trusted})
            self.assertNotIn(flag, out)

    def test_a_hostile_branch_name_cannot_run_a_command(self):
        _, out, _ = self.run_with({"pr": fork(headRefName="x;touch${IFS}pwned")})
        for part in ("'resolve-pr-7:refs/heads/x;touch${IFS}pwned'`",
                     f"'--force-with-lease=x;touch${{IFS}}pwned:{HEAD}'"):
            self.assertIn(part, out)

    def test_a_deleted_fork_has_nowhere_to_push(self):
        data = fork(headRepository=None, headRepositoryOwner=None)
        code, out, _ = self.run_with({"pr": data})
        self.assertEqual(code, 0)
        self.assertNotIn("git push", out)
        self.assertIn("the fixes cannot reach this pull request", out)

    def test_mergeability_still_being_calculated_is_flagged_only_while_open(self):
        _, out, _ = self.run_with({"pr": pr(mergeable="UNKNOWN")})
        self.assertIn("still calculating whether it conflicts with `main`", out)
        _, out, _ = self.run_with({"pr": pr(mergeable="UNKNOWN", state="MERGED")})
        self.assertNotIn("still calculating", out)

    def test_a_deleted_author_and_a_bot_author_are_named(self):
        _, out, _ = self.run_with({"pr": fork(author=None), "association": "NONE"})
        self.assertIn("**Author:** **ghost** (NONE)", out)
        self.assertIn("commits go to ghost's branch", out)
        bot = {"login": "dependabot", "__typename": "Bot"}
        _, out, _ = self.run_with({"pr": pr(author=bot), "association": "NONE"})
        self.assertIn("**Author:** **dependabot** (bot)", out)

    def test_a_repository_with_a_numeric_name_is_read(self):
        self.assertEqual(self.run_with({}, repo="o/2048")[0], 0)

    def test_flags_and_head_come_before_what_people_wrote(self):
        _, out, _ = self.run_with({"pr": pr(mergeable="CONFLICTING"),
                                   "conversation": [[rest("rev", "long " * 9000)]]})
        self.assertIn(f"at `{HEAD}`", out)
        self.assertIn("conflicts with `main`", out[:2000])  # tools cut a long output

    def test_a_thread_opened_by_a_deleted_account_is_listed(self):
        code, out, _ = self.run_with({"threads": [[thread("T1", [comment(None, "x", "u1")])]]})
        self.assertEqual(code, 0)
        self.assertIn("**ghost** (MEMBER)", out)  # its name in the REST answers and on the site

    def test_each_item_says_how_its_author_relates_to_the_repository(self):
        _, out, _ = self.run_with({
            "threads": [[thread("T1", [comment("first", "x", "u1", association="CONTRIBUTOR"),
                                       comment("copilot", "y", "u2", typename="Bot")])]],
            "rest": [[rest("other", "z", "u3", association="NONE", id=12, path="a", line=1)]],
            "reviews": [[review("rev", "Split it."),
                         review("cursor", "Two bugs.", typename="Bot")]],
            "conversation": [[rest("passerby", "Add my package.", association="NONE"),
                              rest("rabbit[bot]", "Walkthrough", kind="Bot")]]})
        for shown in ("**first** (CONTRIBUTOR)", "**copilot** (bot)", "**other** (NONE)",
                      "**rev** (MEMBER)", "**cursor** (bot)", "**passerby** (NONE)",
                      "**rabbit[bot]** (bot)"):
            self.assertIn(shown, out)

    def test_a_reviewer_who_can_push_is_marked_wherever_they_wrote(self):
        """GitHub shows a private member as CONTRIBUTOR to people outside the organization."""
        outside = {"association": "CONTRIBUTOR"}
        _, out, _ = self.run_with({
            "reviews": [[review("fan", "Me too.", **outside),
                         review(None, "Gone.", can_push=True, **outside)],
                        [review("maint", "Split it.", can_push=True, **outside)]],
            "threads": [[thread("T1", [comment("maint", "rename", "u1", **outside),
                                       comment("fan", "yes", "u2", **outside)])]],
            "rest": [[rest("maint", "here too", "u3", id=12, path="a", line=1, **outside)]],
            "conversation": [[rest("maint", "Any update?", **outside)]]})
        self.assertEqual(out.count("**maint** (CONTRIBUTOR, can push)"), 4)
        self.assertEqual(out.count("**fan** (CONTRIBUTOR)"), 2)
        self.assertIn("**ghost** (CONTRIBUTOR) · COMMENTED", out)

    def test_thread_the_viewer_cannot_resolve_is_flagged(self):
        threads = [[thread("T1", [comment("rev", "x", "u1")], can_resolve=False)]]
        _, out, _ = self.run_with({"threads": threads})
        self.assertIn("`T1` · waiting for an answer from the PR side · you cannot resolve it", out)
        self.assertIn("you cannot resolve 1 open thread(s)", out)

    def test_review_summaries_and_conversation_keep_only_text(self):
        reviews = [[review("rev", "Split this function.", "CHANGES_REQUESTED",
                           created="2026-10-11T00:00:00Z"), review("rev2", "", "APPROVED"),
                    review("me", "My own draft.", "PENDING", created=None)]]
        comments = [[rest("rev", "Any update?", "u9", created="2026-10-11T00:00:00Z")]]
        _, out, _ = self.run_with({"pr": pr(reviewDecision="CHANGES_REQUESTED"),
                                   "reviews": reviews, "conversation": comments})
        self.assertIn("## Review summaries (2 with text)\n\n**rev** (MEMBER) · CHANGES_REQUESTED · "
                      "2026-10-11 · **new since the last commit**\n\n> Split this function.\n", out)
        self.assertIn("**me** (MEMBER) · PENDING · \n\n> My own draft.\n", out)
        self.assertNotIn("rev2", out)
        self.assertIn("**rev** (MEMBER) · 2026-10-11 · u9 · **new since the last commit**", out)
        self.assertIn("changes requested", out)

    def test_someone_elses_pull_request_and_own_review_are_flagged(self):
        threads = [[thread("T1", [comment("me", "rename this", "u1")]),
                    thread("T2", [comment("rev", "add a test", "u2")]),
                    thread("T3", [comment("rev", "and docs", "u3")])]]
        _, out, _ = self.run_with({"pr": pr(author={"login": "colleague"}), "threads": threads,
                                   "viewer": "me"})
        self.assertIn("you (me) are not the author: commits go to colleague's branch", out)
        self.assertIn("you opened 1 of the unresolved thread(s)", out)
        _, out, _ = self.run_with({"threads": threads, "viewer": "me"})
        self.assertNotIn("are not the author", out)

    def test_description_headings_do_not_become_sections(self):
        _, out, _ = self.run_with({})
        self.assertIn("> ## Problem", out)
        self.assertIn("## Flags\n\n- none", out)

    def test_url_names_the_repository_and_bad_refs_fail(self):
        for tail in ("", "/files", "#discussion_r1", "?diff=split"):
            url = f"https://github.com/o/r/pull/7{tail}"
            code, out, _ = self.run_with({}, ref=url, repo=None)
            self.assertEqual(code, 0)
            self.assertIn("# PR #7 Fix the cache", out)
        self.assertEqual(self.run_with({}, ref="8")[0], 1)
        self.assertEqual(self.run_with({}, ref="abc")[0], 1)


if __name__ == "__main__":
    unittest.main()
