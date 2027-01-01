"""Run the scripts of the Git hooks workflow in disposable projects, with the real hk, mise and gitleaks."""

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from programs import assert_stopped

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / ".github/lib/git-hooks"
ZERO = "0" * 40
# The layout of the dotfiles, with a smaller set of hooks.
GLOBAL = """amends "hk:/Config.pkl"
import "hk:/Builtins.pkl"
steps {
  ["trailing_whitespace"] = Builtins.trailing_whitespace
  ["shared"] { check = "! grep -rn FORBIDDEN *.md" }
  ["staged"] { check = "git diff --cached --name-only | grep -qx example.md" }
}
hooks { ["commit-msg"] { steps { ["conventional_commit"] = Builtins.check_conventional_commit } } }
"""
PROJECT = 'amends "hk:/Config.pkl"\nsteps {\n%s\n}\n'
MARKER = "ORANGE-TEAPOT"


class GitHooks(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.config = self.base / "dotfiles/home/dot-config"
        self.write(self.config / "hk/config.pkl", GLOBAL)
        # The versions of this repository, whose tools the tests share.
        self.tools = json.loads(subprocess.check_output(["yq", "-p=toml", "-o=json", ".tools", ROOT / "mise.toml"]))
        self.layer = self.config / "mise/conf.d/hooks.toml"
        self.write(self.layer, "[tools]\n" + "".join(f'{name} = "{self.tools[name]}"\n' for name in ("hk", "gitleaks")))
        home = Path.home()
        self.env = {
            "HOME": str(self.base), "PATH": self.system_path(), "LANG": "C.UTF-8", "TMPDIR": str(self.base),
            "MISE_DATA_DIR": os.environ.get("MISE_DATA_DIR", f"{home}/.local/share/mise"),
            "MISE_CACHE_DIR": os.environ.get("MISE_CACHE_DIR", f"{home}/.cache/mise"),
            "MISE_SHARED_INSTALL_DIRS": os.environ.get("MISE_SHARED_INSTALL_DIRS", ""),
            "MISE_TRUSTED_CONFIG_PATHS": str(self.base), "MISE_OFFLINE": "1", "MISE_YES": "1",
            "GIT_CONFIG_GLOBAL": str(self.base / "gitconfig"), "GIT_CONFIG_NOSYSTEM": "1",
            "HK_CONFIG_DIR": str(self.config / "hk"), "MISE_GLOBAL_CONFIG_FILE": str(self.layer), "STOP_SECONDS": "1",
        }
        self.write(self.base / "gitconfig", "[user]\nname = Test\nemail = test@example.org\n[init]\ndefaultBranch = main\n"
                   "[protocol \"file\"]\nallow = always\n")
        self.root = self.base / "test project"
        self.root.mkdir()
        self.git("init", "--quiet")
        # A rule for a marker that no real scanner knows.
        self.write(self.root / ".gitleaks.toml", '[[rules]]\nid = "marker"\nregex = "ORANGE[-]TEAPOT"\n')
        self.start = self.commit("Start")

    def system_path(self):
        """Leave out the tools that mise put on PATH, so that only the two layers supply them."""
        folder = self.base / "bin"
        folder.mkdir()
        for name in ("mise", "jq"):
            (folder / name).symlink_to(shutil.which(name) if name == "mise" else self.which(name))
        return f"{folder}:/usr/bin:/bin"

    def which(self, name):
        return subprocess.check_output(["mise", "-C", ROOT, "which", name], text=True).strip()

    def write(self, path, text):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def git(self, *args, cwd=None):
        result = subprocess.run(["git", *args], cwd=cwd or self.root, env=self.env, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.strip()

    def commit(self, text=None, message="docs: Change the example", **files):
        if text:
            files["example.md"] = text + "\n"
        for name, content in files.items():
            self.write(self.root / name, content)
        self.git("add", "--all")
        self.git("commit", "--quiet", "--allow-empty", "--message", message)
        return self.git("rev-parse", "HEAD")

    def project(self, *steps):
        return self.commit(**{"hk.pkl": PROJECT % "\n".join(steps)})

    def check(self, passed, base=None, cwd=None, timeout=18, **env):
        cwd = cwd or self.root
        head = self.git("rev-parse", "HEAD", cwd=cwd)
        result = subprocess.run(
            ["bash", SCRIPTS / "check.sh"], cwd=cwd, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            env={**self.env, "BASE": self.start if base is None else base, "HEAD_SHA": head, **env}, timeout=timeout,
        )
        self.assertEqual(result.returncode, 0 if passed else 1, result.stdout)
        self.assertEqual("::error::" in result.stdout, not passed, result.stdout)
        self.assertEqual(list(self.base.glob("tmp.*")), [], "The script left its files behind")
        return result.stdout

    def errors(self, output):
        return [line.removeprefix("::error::") for line in output.splitlines() if line.startswith("::error::")]

    def test_clean_project_runs_both_sets(self):
        self.project('["own"] { check = "echo the step of the project" }')
        output = self.check(True)
        for text in ("✔ trailing_whitespace", "✔ staged", "the step of the project", "✔ conventional_commit"):
            self.assertIn(text, output)

    def test_violation_of_a_global_step(self):
        self.project('["own"] { check = "true" }')
        self.commit("space at the end ")
        self.assertIn("✗ trailing_whitespace", self.check(False))

    def test_violation_of_a_project_step_keeps_the_other_results(self):
        self.project('["own"] { check = "echo no guide; exit 3" }')
        self.commit("space at the end ", message="no type")
        output = self.check(False)
        for text in ("✗ own", "no guide", "✗ trailing_whitespace", "Invalid commit type"):
            self.assertIn(text, output)
        self.assertEqual(len(self.errors(output)), 2)

    def test_project_step_replaces_the_global_one(self):
        self.commit("FORBIDDEN")
        self.assertIn("✗ shared", self.check(False))
        self.project('["shared"] { check = "echo the project decides" }')
        self.assertIn("the project decides", self.check(True))

    def test_project_without_a_config_gets_the_global_set(self):
        self.commit("Text")
        self.assertIn("✔ trailing_whitespace", self.check(True))
        self.commit("space at the end ")
        self.assertIn("✗ trailing_whitespace", self.check(False))

    def test_run_without_any_hook_fails(self):
        self.write(self.config / "hk/config.pkl", 'amends "hk:/Config.pkl"\nsteps { ["zig"] { glob = "*.zig"; check = "false" } }\n')
        self.assertIn("Files: no hook ran.", self.check(False))

    def test_project_tools_add_to_the_global_ones(self):
        # The runners of GitHub have no Ruff of their own.
        self.project('["own"] { check = "ruff --version" }')
        self.assertIn("✗ own", self.check(False))
        self.commit(**{"mise.toml": f'[tools]\nruff = "{self.tools["ruff"]}"\n'})
        self.assertIn(f"ruff {self.tools['ruff']}", self.check(True))

    def test_any_commit_message_of_the_range(self):
        self.commit("One", message="no type")
        last = self.commit("Two")
        self.assertIn("Invalid commit type", self.check(False))
        self.commit("Three")
        self.check(True, base=last)

    def test_first_push(self):
        self.commit("One")
        self.check(True, base=ZERO)
        self.commit("Two", message="no type")
        self.assertIn("Invalid commit type", self.check(False, base=ZERO))

    def test_secret_that_the_next_commit_removes(self):
        before = self.commit("Text")
        leak = self.commit(MARKER)
        self.commit("Clean")
        self.check(True, base=leak)
        for base in (before, ZERO):
            with self.subTest(base=base):
                output = self.check(False, base=base)
                self.assertIn("leaks found", output)
                self.assertNotIn(MARKER, output)

    def test_secret_in_a_merge_resolution(self):
        self.git("checkout", "-qb", "side")
        self.commit(**{"side.md": "Side\n"})
        self.git("checkout", "-q", "--detach", self.start)
        self.git("merge", "--no-ff", "--no-commit", "-q", "side")
        self.commit(MARKER)
        self.commit("Clean")
        self.assertIn("leaks found", self.check(False))

    def test_incomplete_history(self):
        self.commit("End")
        self.assertIn("Expected a pull request", self.check(False, base=""))
        self.assertIn("can't read the commits", self.check(False, base="f" * 40))
        clone = self.base / "shallow"
        self.git("clone", "-q", "--depth=1", self.root.as_uri(), str(clone))
        self.assertIn("full history", self.check(False, cwd=clone))

    def test_warnings_of_a_passing_hook(self):
        for command, passed in (
            ("echo '0 errors, 0 warnings, 0 suggestions'", True),
            ("echo 'warnings are off'", True),
            ("echo 'suggestion: fix this'", False),
            ("echo 'file:2:3: warning: fix this' >&2", False),
            ("echo '0 errors, 0 warnings and 1 suggestion'", False),
            ("echo '[WARN] fix this' >&2", False),
            ("echo '11:33AM WRN incomplete scan' >&2", False),
            ("printf '\\033[33mwarning\\033[0m: fix this'", False),
            ("echo '::warning::fix this'", False),
        ):
            with self.subTest(command=command):
                self.write(self.root / "check.sh", command + "\n")
                self.project('["own"] { check = "sh check.sh" }')
                output = self.check(passed)
                if not passed:
                    self.assertIn("own: ", self.errors(output)[0])

    def test_command_text_is_no_warning(self):
        self.project('["own"] { check = "test \'a: warning: b\'" }')
        self.check(True)

    def test_hook_that_changes_files(self):
        for command in ("echo fix >> example.md", "echo fix >> example.md && git add example.md"):
            with self.subTest(command=command):
                self.project(f'["own"] {{ check = "{command}" }}')
                self.assertIn("changed tracked files:%0Aexample.md", self.check(False))
                self.git("checkout", "-q", "--", ".")

    def test_step_that_only_fixes(self):
        self.project('["own"] { fix = "true" }')
        self.assertIn("only fix, so nothing checked them. Give each one a check command:%0Aown", self.check(False))

    def test_invalid_config(self):
        self.commit(**{"hk.pkl": "steps {\n"})
        self.assertIn("hk.pkl", self.check(False))

    def test_preparation(self):
        self.project('["own"] { check = "true" }')
        # An installed package is no part of the commit.
        self.write(self.root / "package.md", "space at the end \n")
        self.check(True)
        self.write(self.root / "example.md", "Changed\n")
        self.assertIn("preparation of the project changed tracked files:%0Aexample.md", self.check(False))

    def test_stuck_hook_stops_with_its_children(self):
        self.write(self.root / "check.sh", "sh -c 'trap \"\" TERM; echo $$ > ../started; exec sleep 60' &\necho waiting\nsleep 60\n")
        self.project('["own"] { check = "sh check.sh" }')
        self.commit("Text", message="no type")
        started = time.monotonic()
        output = self.check(False, FILES_SECONDS="2")
        self.assertLess(time.monotonic() - started, 15)
        self.assertIn("Files: stopped after 2 seconds.", output)
        self.assertIn("Invalid commit type", output, "Run the other stages after a timeout")
        assert_stopped(self, [int((self.base / "started").read_text())])

    def runner(self, script, **env):
        return subprocess.run(["bash", script], cwd=self.root, env={**self.env, **env}, text=True, capture_output=True, timeout=15)

    def test_shared_files_leave_the_project_and_become_the_global_layer(self):
        shared = self.root / ".shared-hooks"
        shutil.copytree(SCRIPTS, shared / "gh-workflows/.github/lib/git-hooks")
        shutil.copytree(self.base / "dotfiles", shared / "dotfiles")
        for name in ("gh-workflows", "dotfiles"):
            self.git("init", "-q", cwd=shared / name)
            self.git("commit", "-q", "--allow-empty", "-m", "docs: Start", cwd=shared / name)
        runner = self.base / "runner"
        runner.mkdir()
        files = {"GITHUB_ENV": str(runner / "env"), "GITHUB_OUTPUT": str(runner / "output"), "RUNNER_TEMP": str(runner)}
        result = self.runner(ROOT / ".github/actions/isolate-mise/setup.sh", GITHUB_WORKSPACE=str(self.root), **files)
        self.assertEqual(result.returncode, 0, result.stderr)
        result = self.runner(".shared-hooks/gh-workflows/.github/lib/git-hooks/move.sh", **files)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.git("status", "--porcelain"), "")
        self.assertRegex((runner / "output").read_text(), r"^tools-hash=[0-9a-f]{64}\n$")
        for name in ("gh-workflows", "dotfiles", "project"):
            self.assertRegex(result.stdout, rf"(?m)^{name}: [0-9a-f]{{40}}$")
        # A lockfile of the project must not hold back the global tools.
        self.commit(**{"mise.toml": "[settings]\nlocked = true\n", "mise.lock": ""})
        exported = dict(re.findall(r"(?m)^(\w+)=(.*)$", (runner / "env").read_text()))
        install = Path(exported["SHARED_HOOKS"]) / "gh-workflows/.github/lib/git-hooks/install.sh"
        env = {key: value for key, value in self.env.items() if key not in ("HK_CONFIG_DIR", "MISE_GLOBAL_CONFIG_FILE")}
        result = subprocess.run(["bash", install], cwd=self.root, env={**env, **files, **exported}, text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        exported = dict(re.findall(r"(?m)^(\w+)=(.*)$", (runner / "env").read_text()))
        self.commit("space at the end ")
        self.env = env
        self.assertIn("✗ trailing_whitespace", self.check(False, **exported))

    def test_dotfiles_without_the_contract(self):
        (self.root / ".shared-hooks/dotfiles").mkdir(parents=True)
        result = self.runner(SCRIPTS / "move.sh", RUNNER_TEMP=str(self.base))
        self.assertEqual(result.returncode, 1)
        self.assertIn("::error::The pinned commit of the dotfiles has no home/dot-config/hk/config.pkl.", result.stdout)


if __name__ == "__main__":
    unittest.main()
