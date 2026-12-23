"""Run: python3 -m unittest discover -s scripts/tests   (from the skill directory)

review_context.py decides what the reviewer is warned about before running a stranger's
branch; post_review.py is the last check before a review becomes public and permanent.
A flag that stops firing lets an outside contributor's build script run unread; a check
that stops firing posts comments GitHub rejects, a review of code that has since
changed, or the same review twice.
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

import dependency_diff  # noqa: E402
import post_review  # noqa: E402
import review_context  # noqa: E402

PATCH = "\n".join([
    "@@ -10,4 +10,5 @@ fn a() {",
    " keep 10",
    "-old 11",
    "+new 11",
    "+new 12",
    " keep 12/13",
    "@@ -40,2 +41,2 @@ fn b() {",
    " keep 40/41",
    "+new 42",
])


HEAD = "abc1234def567" + "0" * 27


def pull(**fields):
    base = {"number": 7, "title": "Add a cache", "state": "open", "draft": False,
            "html_url": "https://github.com/o/r/pull/7", "body": "Adds a cache.",
            "user": {"login": "contrib"}, "author_association": "CONTRIBUTOR",
            "head": {"ref": "feat/cache", "sha": HEAD, "repo": {"full_name": "contrib/r"}},
            "base": {"ref": "main", "repo": {"full_name": "o/r"}},
            "additions": 20, "deletions": 4, "changed_files": 3001}
    base.update(fields)
    return base


def file(name, status="modified", patch=PATCH):
    item = {"filename": name, "status": status, "additions": 3, "deletions": 1}
    if patch is not None:
        item["patch"] = patch
    return item


def thread(path, *comments, resolved=False, outdated=False, line=12, was=3):
    return {"isResolved": resolved, "isOutdated": outdated, "path": path, "line": line,
            "originalLine": was, "comments": {"nodes": [
                {"url": f"u-{who}", "createdAt": "2026-10-11T00:00:00Z", "body": body,
                 "authorAssociation": "MEMBER", "author": who and {
                     "login": who, "__typename": "Bot" if who == "copilot" else "User"}}
                for who, body in comments]}}


class Harness(unittest.TestCase):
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

    def call(self, module, args, fixture):
        self.fixture.write_text(json.dumps(fixture))
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = module.main(["x", *args, "--gh", str(self.gh)])
        return code, out.getvalue() + err.getvalue()


class ReviewContextTest(Harness):
    def context(self, **fixture):
        fixture.setdefault("pr", pull())
        fixture.setdefault("files", [file("src/cache.rs"), file("tests/cache_test.rs")])
        return self.call(review_context, ["7", "-R", "o/r"], fixture)[1]

    def test_the_header_holds_the_state_and_the_command_the_steps_name(self):
        self.assertEqual(self.context().split("\n## ")[0], "\n".join([
            "# PR #7 Add a cache", "",
            "- **State:** open",
            "- **URL:** https://github.com/o/r/pull/7",
            "- **Author:** contrib (CONTRIBUTOR, outside the repository)",
            f"- **Branches:** `main` ← `feat/cache` from the fork contrib/r at `{HEAD}`",
            "- **Fetch the base:** `git fetch https://github.com/o/r.git refs/heads/main`",
            "- **Size:** +20 −4 in 3001 files", ""]))  # the API lists the first 3000
        head = {"ref": "feat/cache", "sha": HEAD, "repo": {"full_name": "o/r"}}
        out = self.context(pr=pull(author_association="MEMBER", draft=True, head=head),
                           files=[file("tests/cache_test.rs")])
        for line in ("- **State:** open (draft)", "- **Author:** contrib (MEMBER)",
                     f"- **Branches:** `main` ← `feat/cache` at `{HEAD}`",
                     "- ⚠️ draft: ask whether the author wants a review yet"):
            self.assertIn(f"\n{line}\n", out)
        out = self.context(pr=pull(author_association="OWNER"), files=[file("a_test.rs")])
        self.assertIn("## Flags\n\n- none\n", out)

    def test_outside_author_changing_build_files_is_flagged(self):
        out = self.context(files=[file("src/cache.rs"), file("build.rs"),
                                  file(".github/workflows/ci.yml"), file("tests/c_test.rs")])
        self.assertIn("contrib (CONTRIBUTOR, outside the repository)", out)
        self.assertIn("from the fork contrib/r", out)
        self.assertIn("read the whole diff before running anything from this branch, first the "
                      "files that run on build, test, or install: `build.rs`, "
                      "`.github/workflows/ci.yml`", out)

    def test_outside_author_is_flagged_even_when_no_known_file_runs(self):
        flag = "read the whole diff before running anything from this branch"
        self.assertIn(f"{flag}\n", self.context())
        self.assertNotIn(flag, self.context(viewer="contrib"))  # their own code
        for trusted in ("OWNER", "MEMBER", "COLLABORATOR"):
            self.assertNotIn(flag, self.context(pr=pull(author_association=trusted)))

    def test_files_that_run_or_pin_dependencies_are_not_taken_for_docs_or_code(self):
        kinds = {
            "lockfile": ["requirements.txt", "requirements/dev.txt", "test-requirements.txt",
                         "requirements/base.in", "constraints.txt", "bun.lock", "Pipfile.lock",
                         "pylock.toml", "npm-shrinkwrap.json"],
            "executes": ["CMakeLists.txt", ".pnpmfile.cjs", "pnpm-workspace.yaml", "gradlew",
                         "gradle/wrapper/gradle-wrapper.properties", ".gitmodules", "action.yml",
                         "next.config.mjs", ".eslintrc.cjs", "gulpfile.js", ".vscode/tasks.json",
                         ".travis.yml", "appveyor.yml", "bitbucket-pipelines.yml", ".drone.yml",
                         ".buildkite/pipeline.yml", ".mise.toml", "rust-toolchain.toml",
                         "gradle/libs.versions.toml", "ios/Podfile", "app/app.csproj",
                         "Taskfile.yml", "GNUmakefile", ".yarn/releases/yarn.cjs",
                         "package.json", "Makefile", "crates/a/build.rs", "scripts/x.sh"],
            "agent rules": ["AGENTS.md", "web/CLAUDE.md", ".claude/settings.json", ".mcp.json",
                            ".github/copilot-instructions.md", ".cursor/rules/a.mdc",
                            ".github/instructions/ts.instructions.md", ".clinerules",
                            ".clinerules/style.md", ".windsurfrules", "CLAUDE.local.md"],
            "doc": ["README.md", "docs/guide.txt", "docs/agents.md", "AGENTS_HISTORY.md"],
            "code": ["src/config.ts", "src/requirements.py", "src/makefile_parser.py"]}
        for kind, names in kinds.items():
            for name in names:
                with self.subTest(name=name):
                    self.assertEqual(review_context.kind_of(name), kind)

    def test_both_scripts_know_a_lockfile_by_the_shape_of_its_name(self):
        """The reviewer is told that no dependency changed when neither script knows the file."""
        for name in (*dependency_diff.LOCK_PARSERS, "pnpm-lock.yaml", "yarn.lock", "bun.lockb",
                     "deno.lock", "pylock.toml", "py/pylock.dev.toml", "Pipfile.lock", "pixi.lock",
                     "conda-lock.yml", "conda-linux-64.lock.yml", "go.work.sum", "gradle.lockfile",
                     "packages.lock.json", "Package.resolved", "ios/Podfile.lock",
                     "MODULE.bazel.lock", "infra/.terraform.lock.hcl",
                     ".github/workflows/package-lock.json"):
            with self.subTest(name=name):
                self.assertEqual(review_context.kind_of(name), "lockfile")
                self.assertTrue(dependency_diff.parser_for(name)
                                or dependency_diff.OTHER_LOCKS.search(name))
        for name in ("src/lock.go", "src/clock.yaml", "src/block.json", "deadlock.toml",
                     "src/yarn.lock.ts", ".github/workflows/triage.lock.yml",
                     ".github/workflows/check-lock.yml"):
            with self.subTest(name=name):
                self.assertNotEqual(review_context.kind_of(name), "lockfile")
                self.assertIsNone(dependency_diff.OTHER_LOCKS.search(name))

    def test_a_change_to_the_agents_rules_points_the_reviewer_to_the_base(self):
        out = self.context(pr=pull(author_association="MEMBER"),
                           files=[file("AGENTS.md"), file("tests/t_test.rs"),
                                  file(".claude/settings.json")])
        self.assertIn("changes what coding agents load as instructions: `AGENTS.md`, `.claude/"
                      "settings.json` — take the project's rules from the base commit", out)
        self.assertNotIn("changes what coding agents load", self.context())

    def test_head_is_whole_and_the_base_is_fetched_from_its_own_repository(self):
        subprocess.run(["git", "init", "-q"], check=True)
        subprocess.run(["git", "remote", "add", "origin", "https://github.com/contrib/r.git"],
                       check=True)
        out = self.context()
        self.assertIn(f"at `{HEAD}`", out)
        self.assertIn("`git fetch https://github.com/o/r.git refs/heads/main`", out)
        subprocess.run(["git", "config", "remote.a.prune", "true"], check=True)  # it has no URL
        subprocess.run(["git", "remote", "add", "upstream", "https://github.com/o/r"], check=True)
        self.assertIn("`git fetch upstream refs/heads/main`", self.context())
        for only_push in ([], ["--push"]):  # it fetches from me/r, and only pushes to o/r
            url = "https://github.com/o/r" if only_push else "https://github.com/me/r"
            subprocess.run(["git", "remote", "set-url", *only_push, "upstream", url], check=True)
        self.assertIn("`git fetch https://github.com/o/r.git refs/heads/main`", self.context())

    def test_a_remote_is_recognized_whatever_the_capitals(self):
        subprocess.run(["git", "init", "-q"], check=True)
        subprocess.run(["git", "remote", "add", "a", "https://github.com/own/Repo"], check=True)
        out = self.context(pr=pull(base={"ref": "main", "repo": {"full_name": "Own/repo"}}))
        self.assertIn("`git fetch a refs/heads/main`", out)

    def test_only_a_remote_of_that_very_repository_on_github_is_used(self):
        subprocess.run(["git", "init", "-q"], check=True)
        for name, url in {"a": "git@github.com:xo/r.git", "b": "git@github.com:o/r2.git",
                          "c": "https://notgithub.com/o/r", "d": "/srv/github/o/r",
                          "e": "https://github.acme.com/o/r",
                          "f": "https://github.com.evil.example/o/r"}.items():
            subprocess.run(["git", "remote", "add", name, url], check=True)
        self.assertIn("`git fetch git@github.com:o/r.git refs/heads/main`", self.context())
        for url in ("git@github-work:o/r.git", "git@github.com-work:o/r.git",
                    "ssh://git@ssh.github.com:443/o/r.git"):
            with self.subTest(url=url):
                subprocess.run(["git", "remote", "set-url", "a", url], check=True)
                self.assertIn("`git fetch a refs/heads/main`", self.context())

    def test_the_base_is_reached_the_way_the_clone_reaches_github(self):
        """An ssh alias picks the key; an https URL may hold a token, which is never printed."""
        subprocess.run(["git", "init", "-q"], check=True)
        for name in ("a", "origin", "z"):  # the other two say nothing about this repository
            subprocess.run(["git", "remote", "add", name, "git@github-other:me/notes"], check=True)
        for url, there in (("https://me:token@github.com/me/r", "https://github.com/o/r.git"),
                           ("git@github-work:me/r.git", "git@github-work:o/r.git")):
            subprocess.run(["git", "remote", "set-url", "origin", url], check=True)
            self.assertIn(f"`git fetch {there} refs/heads/main`", self.context())

    def test_a_pull_request_url_is_read_as_the_browser_shows_it(self):
        for tail in ("", "/files", "#discussion_r1", "?diff=split"):
            url = f"https://github.com/o/r/pull/7{tail}"
            code, out = self.call(review_context, [url], {"pr": pull(), "files": []})
            self.assertEqual(code, 0)
            self.assertIn("# PR #7 Add a cache", out)

    def test_a_repository_with_a_numeric_name_is_read(self):
        code, out = self.call(review_context, ["7", "-R", "o/2048"],
                              {"pr": pull(), "files": [], "repo": "o/2048"})
        self.assertEqual(code, 0, out)

    def test_flags_come_before_what_people_wrote(self):
        talk = [{"user": {"login": "maint"}, "html_url": f"u{i}", "body": "long " * 300}
                for i in range(40)]
        self.assertIn("read the whole diff", self.context(conversation=talk)[:2000])  # tools cut

    def test_member_changing_build_files_is_noted_not_flagged(self):
        out = self.context(pr=pull(author_association="MEMBER"),
                           files=[file("package.json"), file("src/a.ts"), file("src/a.test.ts")])
        self.assertIn("Files that run on build, test, or install: `package.json`.", out)
        self.assertNotIn("before running anything", out)

    def test_code_without_tests_large_size_and_missing_description(self):
        out = self.context(pr=pull(additions=900, deletions=200, body=""),
                           files=[file("src/cache.rs"), file("README.md")])
        self.assertIn("code changes with no test change", out)
        self.assertIn("1100 changed lines: too large", out)
        self.assertIn("no description", out)
        self.assertIn("| `README.md` | modified | +3 −1 | doc |", out)

    def test_files_without_a_diff_and_own_pull_request(self):
        out = self.context(files=[file("assets/logo.png", patch=None), file("tests/t_test.rs")],
                           viewer="contrib")
        self.assertIn("no diff from the API for `assets/logo.png`", out)
        self.assertIn("you are the author", out)

    def test_issues_checks_and_earlier_reviews(self):
        view = {"closingIssuesReferences": [{"number": 3, "url": "u3"}]}
        checks = [{"name": "test", "bucket": "fail"}, {"name": "ci/jenkins", "bucket": "pending"},
                  {"name": "build", "bucket": "pass"}, {"name": "e2e", "bucket": "cancel"},
                  {"name": "docs", "bucket": "skipping"}, {"name": "lint", "bucket": "pass"}]
        reviews = [{"user": {"login": "maint"}, "state": "CHANGES_REQUESTED", "commit_id": "f00",
                    "submitted_at": "2026-10-10T00:00:00Z", "body": "Please add a test."},
                   {"user": {"login": "maint2"}, "state": "APPROVED", "commit_id": None,
                    "submitted_at": "2026-10-11T00:00:00Z", "body": ""}]
        out = self.context(view=view, reviews=reviews, checks=checks)
        self.assertIn("- #3 u3", out)
        self.assertIn("## Checks (6: 2 failing, 1 pending)\n\n- **fail** test\n- **fail** e2e\n"
                      "- **pending** ci/jenkins\n\n##", out)
        self.assertIn("## Reviews already left (2)\n\n- **maint** CHANGES_REQUESTED 2026-10-10 at "
                      "`f00`\n\n> Please add a test.\n\n- **maint2** APPROVED 2026-10-11 at "
                      "`unknown commit`\n\n## Inline", out)
        self.assertIn("nothing failing or pending", self.context(checks=checks[2:3]))
        self.assertIn("no checks ran on this pull request", self.context())
        self.assertIn("no checks ran on this pull request",
                      self.context(checks="no commit found on the pull request"))
        self.assertIn("HTTP 502", self.context(checks="HTTP 502: Bad Gateway"))
        self.assertIn("none: find what asked for this change", self.context())

    def test_what_was_already_said_is_shown_so_it_is_not_repeated(self):
        threads = [[thread("src/a.rs", ("copilot", "Rename this."), ("contrib", "Done in f00."),
                           outdated=True, line=None, was=9)],
                   [thread("src/b.rs", (None, "Use a const."), resolved=True),
                    thread("logo.svg", ("maint", "Too large."), line=None, was=None)]]
        talk = [{"user": {"login": "maint", "type": "User"}, "created_at": "2026-10-12T00:00:00Z",
                 "html_url": "u9", "body": "We want this behind a flag."},
                {"user": {"login": "rabbit[bot]", "type": "Bot"}, "html_url": "u10", "body": "Hi"},
                {"user": {"login": "last"}, "author_association": "NONE", "html_url": "u11",
                 "created_at": "2026-10-13T00:00:00Z", "body": "On the second page."}]
        out = self.context(threads=threads, conversation=talk)
        self.assertIn("## Inline threads (2 open of 3)\n\n### `src/a.rs:9` · outdated\n\n"
                      "**copilot** (bot) · 2026-10-11 · u-copilot\n\n> Rename this.\n", out)
        self.assertIn("> Done in f00.\n\n### `logo.svg`\n", out)
        self.assertIn("Resolved:\n\n- `src/b.rs:12` **ghost** (MEMBER): Use a const.\n\n"
                      "## Conversation (3)\n\n**maint** · 2026-10-12 · u9\n\n"
                      "> We want this behind a flag.\n", out)
        self.assertIn("**rabbit[bot]** (bot)", out)
        self.assertIn("**last** (NONE) · 2026-10-13 · u11\n\n> On the second page.", out)
        self.assertIn("2 inline thread(s) still open", out)
        self.assertNotIn("still open", self.context(threads=[threads[1][:1]]))

    def test_a_very_long_comment_is_cut_and_linked(self):
        long = [{"user": {"login": "bot"}, "html_url": "u-long", "body": "x" * 50000}]
        for place in ("reviews", "conversation"):
            out = self.context(**{place: long})
            self.assertLess(len(out), 10000)
            self.assertIn("… (cut; whole text: u-long)", out)

    def test_code_file_pushed_past_1000_lines_is_flagged_only_when_it_crosses(self):
        def sized(name, added, deleted, status="modified"):
            return dict(file(name, status=status), additions=added, deletions=deleted)

        files = [sized("src/crosses.rs", 70, 10), sized("src/already_big.rs", 70, 10),
                 sized("src/small.rs", 70, 10), sized("src/shrinks.rs", 5, 50),
                 sized("src/new_big.rs", 1200, 0, "added"),
                 sized("tests/new_big_test.rs", 1500, 0, "added"),
                 sized("src/unreadable.rs", 70, 10)]
        contents = {"src/crosses.rs": "x\n" * 1010, "src/already_big.rs": "x\n" * 1260,
                    "src/small.rs": "x\n" * 560}
        out = self.context(files=files, contents=contents)
        self.assertIn("code files pushed past 1000 lines: `src/crosses.rs` (950 → 1010), "
                      "`src/new_big.rs` (new, 1200) — ask whether to decompose first", out)
        self.assertNotIn("already_big.rs` (", out)
        self.assertNotIn("new_big_test.rs` (", out)
        self.assertIn("could not count the lines of `src/unreadable.rs` at the head", out)
        self.assertNotIn("`src/shrinks.rs` at the head", out)


class DiffLinesTest(unittest.TestCase):
    def test_sides_follow_the_hunk_numbering(self):
        sides = post_review.diff_lines(PATCH)
        self.assertEqual(sorted(sides["RIGHT"]), [10, 11, 12, 13, 41, 42])
        self.assertEqual(sorted(sides["LEFT"]), [10, 11, 12, 40])
        self.assertEqual(sides["RIGHT"][13], 0)
        self.assertEqual(sides["RIGHT"][42], 1)


class PostReviewTest(Harness):
    def draft(self, **fields):
        data = {"repo": "o/r", "pr": 7, "commit_id": "abc1234", "event": "COMMENT",
                "body": "Summary.", "comments": [{"path": "src/cache.rs", "line": 12,
                                                  "body": "**issue:** x"}]}
        data.update(fields)
        path = self.tmp / "review.json"
        path.write_text(json.dumps(data))
        return path

    def post(self, path, *extra, **fixture):
        fixture.setdefault("pr", pull())
        fixture.setdefault("files", [file("src/cache.rs")])
        code, out = self.call(post_review, [str(path), *extra], fixture)
        return code, out, json.loads(self.fixture.read_text())

    def test_valid_review_is_posted_once_and_recorded(self):
        path = self.draft(comments=[{"path": "src/cache.rs", "line": 12, "start_line": 10,
                                     "body": "a"},
                                    {"path": "src/cache.rs", "line": 11, "side": "LEFT",
                                     "body": "b"}])
        code, out, state = self.post(path)
        self.assertEqual(code, 0, out)
        sent = state["posted"][0]
        self.assertEqual(sent["event"], "COMMENT")
        self.assertEqual(sent["commit_id"], HEAD)  # the draft holds an abbreviated SHA
        self.assertEqual(sent["comments"][0]["start_line"], 10)
        self.assertEqual(sent["comments"][1]["side"], "LEFT")
        self.assertEqual(json.loads(path.read_text())["posted"]["url"], "https://g/review/99")
        code, out, state = self.post(path)
        self.assertEqual(code, 1)
        self.assertIn("already posted", out)
        self.assertEqual(len(state.get("posted", [])), 0)

    def test_dry_run_posts_nothing(self):
        code, out, state = self.post(self.draft(), "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("would post a COMMENT review on o/r#7", out)
        self.assertNotIn("posted", state)

    def test_line_outside_the_diff_or_file_outside_the_pull_request_is_refused(self):
        bad = self.draft(comments=[{"path": "src/cache.rs", "line": 30, "body": "x"},
                                   {"path": "src/other.rs", "line": 1, "body": "y"},
                                   {"path": "src/cache.rs", "line": 42, "start_line": 12,
                                    "body": "z"}])
        code, out, state = self.post(bad)
        self.assertEqual(code, 1)
        self.assertIn("line 30 is not on the RIGHT side", out)
        self.assertIn("the file is not in this pull request's diff", out)
        self.assertIn("lines 12–42 span two hunks", out)
        self.assertNotIn("posted", state)

    def test_new_push_since_the_draft_is_refused(self):
        code, out, _ = self.post(self.draft(), pr=pull(head={"ref": "f", "sha": "fff0000",
                                                             "repo": {"full_name": "contrib/r"}}))
        self.assertEqual(code, 1)
        self.assertIn("the head is now `fff0000`", out)

    def test_own_pull_request_can_only_be_commented(self):
        code, out, _ = self.post(self.draft(event="APPROVE"), viewer="contrib")
        self.assertIn("GitHub refuses APPROVE on your own pull request", out)
        code, _, _ = self.post(self.draft(event="COMMENT"), viewer="contrib")
        self.assertEqual(code, 0)

    def test_event_and_body_are_checked(self):
        self.assertIn("`event` must be one of", self.post(self.draft(event="LGTM"))[1])
        self.assertIn("needs a `body`", self.post(self.draft(event="REQUEST_CHANGES", body=""))[1])
        self.assertEqual(self.post(self.draft(event="APPROVE", body="", comments=[]))[0], 0)

    def test_failed_post_keeps_the_draft_unposted(self):
        path = self.draft()
        code, out, _ = self.post(path, post_fails=1)
        self.assertEqual(code, 1)
        self.assertNotIn("posted", json.loads(path.read_text()))


if __name__ == "__main__":
    unittest.main()
