"""Run: python3 -m unittest discover -s scripts/tests   (from the skill directory)

dependency_diff.py is how a review notices that a pull request brings in a vulnerable,
yanked, deprecated, or outdated version. A parser that misreads a lockfile hides the
change; a flag that stops firing lets the version through unremarked.
"""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent))

import dependency_diff  # noqa: E402

CARGO = """version = 4

[[package]]
name = "styx"
version = "{own}"

[[package]]
name = "serde"
version = "{serde}"
source = "registry+https://github.com/rust-lang/crates.io-index"
{extra}"""
TOKIO = """
[[package]]
name = "tokio"
version = "1.40.0"
source = "registry+https://github.com/rust-lang/crates.io-index"
"""


def npm_lock(packages):
    return json.dumps({"lockfileVersion": 3, "packages": {
        "": {"name": "app"}, **{f"node_modules/{n}": {"version": v} for n, v in packages.items()},
        "node_modules/local": {"link": True}, "packages/local": {"version": "9.9.9"}}})


UV = """version = 1

[[package]]
name = "app"
version = "0.1.0"
source = {{ editable = "." }}

[[package]]
name = "Requests"
version = "{requests}"
source = {{ registry = "https://pypi.org/simple" }}
"""


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t",
                           *args], check=True, capture_output=True).stdout.decode().strip()


class DependencyDiffTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        env = mock.patch.dict(os.environ, GIT_CONFIG_COUNT="0", GIT_CONFIG_GLOBAL=os.devnull,
                              GIT_CONFIG_SYSTEM=os.devnull)
        env.start()  # the user's git may sign commits
        cls.addClassCleanup(env.stop)
        cls.tmp = tempfile.TemporaryDirectory()
        root = cls.root = Path(cls.tmp.name)
        git(root, "init", "-q", "-b", "main")
        files = {
            "Cargo.lock": CARGO.format(own="0.1.0", serde="1.0.200", extra=TOKIO),
            "web/package-lock.json": npm_lock({"lodash": "4.17.21", "left-pad": "1.3.0"}),
            "py/uv.lock": UV.format(requests="2.31.0"),
            "go.sum": "github.com/BurntSushi/toml v1.3.0 h1:x\n"
                      "github.com/BurntSushi/toml v1.3.0/go.mod h1:y\n\n",
            "requirements.txt": "Flask==3.0.0\n",
        }
        cls.commit(files, "base")
        files.update({
            "Cargo.lock": CARGO.format(own="0.2.0", serde="1.0.150", extra=""),
            "web/package-lock.json": npm_lock({"lodash": "4.17.15", "request": "2.88.2",
                                               "@scope/pkg": "0.2.0"}),
            "py/uv.lock": UV.format(requests="2.32.0"),
            "go.sum": "github.com/BurntSushi/toml v1.4.0 h1:z\n",
            "requirements.txt": "flask==3.0.0\nanes==0.1.6  # pinned\n",
            "yarn.lock": "# yarn\n",
            "crates/x/Cargo.toml": "[package]\n",
            "web/package.json": "{}\n",
        })
        cls.commit(files, "head")
        cls.commit({"crates/x/Cargo.toml": "[package]\nname = \"x\"\n"}, "manifest-only")

    @classmethod
    def commit(cls, files, message):
        for name, text in files.items():
            path = cls.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        git(cls.root, "add", ".")
        git(cls.root, "commit", "-q", "-m", message)
        git(cls.root, "tag", message)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def run_script(self, *extra, facts=None, osv=None, fail=None, base="base", head="head"):
        facts = facts or {}

        def fake_fetch(url, body=None):
            if fail and fail in url:
                raise urllib.error.URLError("down")
            if "osv.dev" in url:
                return {"results": [{"vulns": [{"id": i} for i in (osv or {}).get(
                    (q["package"]["name"], q["version"]), [])]} for q in body["queries"]]}
            for key, value in facts.items():
                if key in url:
                    return value
            raise urllib.error.URLError("no fixture")

        out = io.StringIO()
        with mock.patch.object(dependency_diff, "fetch_json", fake_fetch), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = dependency_diff.main(["x", "--repo", str(self.root), "--base", base,
                                         "--head", head, *extra])
        return code, out.getvalue()

    def test_each_lockfile_kind_is_read(self):
        code, out = self.run_script("--offline")
        self.assertEqual(code, 0)
        self.assertIn("crates.io `serde` | 1.0.200 → 1.0.150 (downgraded)", out)
        self.assertIn("crates.io `tokio` | − 1.40.0", out)
        self.assertNotIn("`styx`", out)
        self.assertIn("npm `lodash` | 4.17.21 → 4.17.15 (downgraded)", out)
        self.assertIn("npm `request` | + 2.88.2", out)
        self.assertIn("npm `@scope/pkg` | + 0.2.0", out)
        self.assertIn("npm `left-pad` | − 1.3.0", out)
        self.assertNotIn("`local`", out)
        self.assertIn("PyPI `requests` | 2.31.0 → 2.32.0 (upgraded)", out)
        self.assertNotIn("PyPI `app`", out)
        self.assertIn("Go `github.com/BurntSushi/toml` | v1.3.0 → v1.4.0 (upgraded)", out)
        self.assertIn("PyPI `anes` | + 0.1.6", out)
        self.assertNotIn("`flask`", out)

    def compare(self, base, pull, main=None, args=("--offline",), **known):
        """The report on a pull request cut from `base`, which `main` moves afterwards."""
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(type(self), "root", Path(tmp)):
            git(tmp, "init", "-q", "-b", "main")
            self.commit(base, "cut")
            git(tmp, "switch", "-q", "-c", "pull")
            self.commit(pull, "pulled")
            git(tmp, "switch", "-q", "main")
            if main:
                self.commit(main, "moved")
            return self.run_script(*args, base="main", head="pull", **known)[1]

    def test_what_the_base_changed_after_the_branch_is_not_the_pull_requests(self):
        out = self.compare({"package-lock.json": npm_lock({"lodash": "4.17.20"})},
                           {"package-lock.json": npm_lock({"lodash": "4.17.20", "zod": "3.23.8"})},
                           main={"package-lock.json": npm_lock({"lodash": "4.17.21"})})
        self.assertIn("npm `zod` | + 3.23.8", out)
        self.assertNotIn("lodash", out)

    def test_a_second_version_of_a_locked_package_is_listed_and_checked(self):
        two = CARGO.format(own="0.1.0", serde="1.0.200", extra=TOKIO.replace("1.40.0", "0.1.22")
                           + TOKIO)
        out = self.compare({"Cargo.lock": CARGO.format(own="0.1.0", serde="1.0.200", extra=TOKIO)},
                           {"Cargo.lock": two}, args=[], osv={("tokio", "0.1.22"): ["RUSTSEC-1"]})
        self.assertIn("crates.io `tokio` | + 0.1.22 (also locked: 1.40.0)", out)
        self.assertIn("`tokio` 0.1.22 has known advisories: RUSTSEC-1", out)

    def test_a_nested_npm_copy_is_listed_in_every_lockfile_version(self):
        flat = {"lockfileVersion": 3, "packages": {"node_modules/a": {"version": "1.0.0"},
                                                   "node_modules/minimist": {"version": "1.2.8"}}}
        tree = {"lockfileVersion": 1, "dependencies": {"a": {"version": "1.0.0"},
                                                       "minimist": {"version": "1.2.8"}}}
        before = {"3": json.dumps(flat), "1": json.dumps(tree)}
        flat["packages"]["node_modules/a/node_modules/minimist"] = {"version": "0.0.8"}
        tree["dependencies"]["a"]["dependencies"] = {"minimist": {"version": "0.0.8"}}
        for version, after, name in (("3", flat, "package-lock.json"),
                                     ("1", tree, "package-lock.json"),
                                     ("3", flat, "npm-shrinkwrap.json")):
            with self.subTest(lockfileVersion=version, name=name):
                out = self.compare({name: before[version]}, {name: json.dumps(after)})
                self.assertIn("npm `minimist` | + 0.0.8 (also locked: 1.2.8)", out)

    def test_an_npm_alias_is_checked_as_the_package_it_installs(self):
        flat = {"packages": {"node_modules/lodash-old": {"name": "lodash", "version": "4.17.15"}}}
        tree = {"dependencies": {"lodash-old": {"version": "npm:lodash@4.17.15"}, "empty": {},
                                 "old": {"version": "npm:@scope/pkg@0.2.0"}}}
        for after in (flat, tree):
            out = self.compare({"package-lock.json": "{}"},
                               {"package-lock.json": json.dumps(after)}, args=[],
                               osv={("lodash", "4.17.15"): ["GHSA-1"]})
            self.assertIn("npm `lodash` 4.17.15 has known advisories: GHSA-1", out)
        self.assertIn("npm `@scope/pkg` | + 0.2.0", out)

    def test_a_package_pinned_twice_in_requirements_keeps_both_pins(self):
        pins = "six==1.16.0 ; python_version < '3.8'\nsix==1.17.0 ; python_version >= '3.8'\n"
        out = self.compare({"requirements.txt": "six==1.17.0\n"}, {"requirements.txt": pins})
        self.assertIn("PyPI `six` | + 1.16.0 (also locked: 1.17.0)", out)

    def test_a_lockfile_in_a_folder_with_an_accent_is_read(self):
        out = self.compare({"a": "1"}, {"módulo/requirements.txt": "six==1.17.0\n"})
        self.assertIn("| `módulo/requirements.txt` | PyPI `six` | + 1.17.0 |", out)

    def test_a_file_name_that_is_not_utf8_does_not_stop_the_report(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(type(self), "root", Path(tmp)):
            git(tmp, "init", "-q", "-b", "main")
            self.commit({"requirements.txt": "six==1.16.0\n"}, "cut")
            blob = git(tmp, "rev-parse", "cut:requirements.txt")
            git(tmp, "update-index", "--add", "--cacheinfo", f"100644,{blob},".encode() + b"\xe9")
            (self.root / "requirements.txt").write_text("six==1.17.0\n")
            git(tmp, "commit", "-q", "-m", "pulled", "requirements.txt", "-i")
            out = self.run_script("--offline", base="cut", head="main")[1]
        self.assertIn("PyPI `six` | 1.16.0 → 1.17.0 (upgraded)", out)

    def test_a_diff_git_cannot_read_is_an_error_not_an_empty_report(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(type(self), "root", Path(tmp)):
            git(tmp, "init", "-q", "-b", "main")
            self.commit({"requirements.txt": "six==1.16.0\n"}, "cut")
            self.commit({"requirements.txt": "six==1.17.0\n"}, "pulled")
            tree = git(tmp, "rev-parse", "pulled^{tree}")
            (self.root / ".git/objects" / tree[:2] / tree[2:]).unlink()
            code, out = self.run_script("--offline", base="cut", head="pulled")
        self.assertEqual(code, 1, out)

    def test_a_ref_that_was_not_fetched_is_named(self):
        code, out = self.run_script("--offline", base="nowhere")
        self.assertEqual(code, 1)
        self.assertIn("Not a valid", out)

    def test_branches_with_no_commit_in_common_are_an_error_that_says_so(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(type(self), "root", Path(tmp)):
            git(tmp, "init", "-q", "-b", "main")
            self.commit({"requirements.txt": "six==1.16.0\n"}, "cut")
            git(tmp, "checkout", "-q", "--orphan", "alone")
            self.commit({"requirements.txt": "six==1.17.0\n"}, "pulled")
            code, out = self.run_script("--offline", base="main", head="alone")
        self.assertEqual(code, 1)
        self.assertIn("`git merge-base main alone` failed in ", out)
        self.assertIn("no common commit (a shallow clone needs `git fetch --unshallow`)", out)

    def test_versions_are_compared_as_numbers_not_as_text(self):
        self.assertEqual(dependency_diff.version_changes({"1.9.0"}, {"1.8.0", "1.10.0"}),
                         [("1.9.0", "1.10.0"), (None, "1.8.0")])
        self.assertEqual(dependency_diff.version_changes({"1.9.0", "1.10.0"}, {"1.11.0"}),
                         [("1.10.0", "1.11.0"), ("1.9.0", None)])
        pins = "six==1.9.0\nsix==1.10.0\n"
        out = self.compare({"requirements.txt": pins}, {"requirements.txt": pins + "six==1.11.0\n"})
        self.assertIn("PyPI `six` | + 1.11.0 (also locked: 1.9.0, 1.10.0)", out)

    def test_versions_are_paired_within_the_same_compatible_range(self):
        pairs = dependency_diff.version_changes({"0.4.2", "0.8.5"}, {"0.4.3", "0.8.4", "1.0.0"})
        self.assertEqual(sorted(pairs, key=str),
                         [("0.4.2", "0.4.3"), ("0.8.5", "0.8.4"), (None, "1.0.0")])
        self.assertEqual(dependency_diff.version_changes({"1.5.0"}, {"1.4.0", "1.6.0"}),
                         [("1.5.0", "1.6.0"), (None, "1.4.0")])
        self.assertEqual(dependency_diff.version_changes({"1.0.0", "2.0.0"}, {"3.0.0"}),
                         [("2.0.0", "3.0.0"), ("1.0.0", None)])

    def test_go_versions_only_read_to_resolve_the_build_are_not_dependencies(self):
        out = self.compare({"go.sum": "x.org/m v1.0.0 h1:a\nx.org/m v1.0.0/go.mod h1:b\n"},
                           {"go.sum": "x.org/m v1.0.0 h1:a\nx.org/m v1.0.0/go.mod h1:b\n"
                                      "x.org/m v0.9.0/go.mod h1:c\n"})
        self.assertIn("no package version changed in `go.sum`", out)

    def test_a_manifest_changed_with_any_lockfile_of_its_ecosystem_is_not_an_orphan(self):
        orphan = "manifest changed but no lockfile did"
        for manifest, locks in {
                "package.json": ["package-lock.json", "npm-shrinkwrap.json", "pnpm-lock.yaml",
                                 "yarn.lock", "bun.lock", "bun.lockb"],
                "pyproject.toml": ["uv.lock", "poetry.lock", "pdm.lock", "pixi.lock", "pylock.toml",
                                   "pylock.dev.toml"],
                "Cargo.toml": ["Cargo.lock"], "go.mod": ["go.sum"]}.items():
            self.assertIn(f"{orphan}: `{manifest}`", self.compare({manifest: "1"}, {manifest: "2"}))
            for lock in locks:
                with self.subTest(lock=lock):
                    out = self.compare({manifest: "1", lock: "{}"}, {manifest: "2", lock: "{ }"})
                    self.assertNotIn(orphan, out)
                    if dependency_diff.parser_for(lock) is None:
                        self.assertIn(f"read by hand (not parsed): `{lock}`", out)

    def test_requirements_files_are_read_wherever_projects_keep_them(self):
        for name in ("dev-requirements.txt", "requirements/dev.txt", "constraints.txt"):
            with self.subTest(name=name):
                self.assertIs(dependency_diff.parser_for(name), dependency_diff.parse_requirements)

    def test_unparsed_lockfile_manifest_without_lock_and_offline_are_flagged(self):
        _, out = self.run_script("--offline")
        self.assertIn("read by hand (not parsed): `yarn.lock`", out)
        self.assertNotIn("manifest changed", out)
        self.assertIn("offline: latest versions", out)
        self.assertIn("is downgraded 1.0.200 → 1.0.150", out)
        _, out = self.run_script("--offline", base="head", head="manifest-only")
        self.assertIn("manifest changed but no lockfile did: `crates/x/Cargo.toml`", out)

    def test_advisories_yanked_deprecated_and_breaking_lag_are_flagged(self):
        facts = {
            "registry.npmjs.org/request/latest": {"version": "2.88.2"},
            "registry.npmjs.org/request/2.88.2": {"deprecated": "request has been deprecated"},
            "registry.npmjs.org/lodash/latest": {"version": "4.17.21"},
            "registry.npmjs.org/lodash/4.17.15": {},
            "pypi.org/pypi/requests/json": {"info": {"version": "2.34.2"}},
            "pypi.org/pypi/requests/2.32.0/json": {"info": {"yanked": True,
                                                            "yanked_reason": "CVE mitigation"}},
            "pypi.org/pypi/anes/json": {"info": {"version": "0.2.1"}},
            "pypi.org/pypi/anes/0.1.6/json": {"info": {"yanked": False}},
        }
        _, out = self.run_script(facts=facts, osv={("lodash", "4.17.15"): ["GHSA-p6mc-m468-83gw"]})
        self.assertIn("npm `lodash` 4.17.15 has known advisories: GHSA-p6mc-m468-83gw", out)
        self.assertIn("npm `request` 2.88.2 is deprecated: request has been deprecated", out)
        self.assertIn("PyPI `requests` 2.32.0 is yanked: CVE mitigation", out)
        self.assertIn("PyPI `anes` 0.1.6 is added a breaking release behind the latest (0.2.1)", out)
        self.assertNotIn("`request` 2.88.2 is added a breaking", out)

    def test_a_registry_or_osv_failure_is_reported_not_fatal(self):
        code, out = self.run_script(fail="osv.dev")
        self.assertEqual(code, 0)
        self.assertIn("OSV could not be queried", out)
        self.assertIn("lookup failed: URLError", out)

    def test_lookups_are_capped_but_advisories_cover_everything(self):
        _, out = self.run_script("--max-lookups", "1", osv={("request", "2.88.2"): ["X-1"]})
        self.assertIn("registry lookups capped at 1", out)
        self.assertIn("`request` 2.88.2 has known advisories: X-1", out)

    def test_bad_ref_fails(self):
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            code = dependency_diff.main(["x", "--repo", str(self.root), "--base", "nope",
                                         "--head", "head", "--offline"])
        self.assertEqual(code, 1)

    def test_breaking_part_follows_semver_zero(self):
        self.assertEqual(dependency_diff.breaking_part("1.4.2"), (1,))
        self.assertEqual(dependency_diff.breaking_part("0.3.9"), (0, 3))
        self.assertEqual(dependency_diff.go_escape("github.com/BurntSushi/toml"),
                         "github.com/!burnt!sushi/toml")


if __name__ == "__main__":
    unittest.main()
