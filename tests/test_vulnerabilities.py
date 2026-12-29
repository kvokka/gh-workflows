"""Run report-vulnerabilities on disposable repositories with recorded answers of mise, Bun and npm."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMMAND = ROOT / "checks/bin/report-vulnerabilities"
sys.path.insert(0, str(ROOT / "checks"))
from vulnerabilities import render, scan

EMPTY = {"vulnerabilities": [], "unchecked": []}


def advisory(tool, version, name="CVE-2026-1", **fields):
    return {"tool": tool, "version": version, "id": name, "summary": "Reads a file", "severity": "high", "fixed": []} | fields


LOCK = """{
  "lockfileVersion": 1,
  "packages": {
    "left": ["left@1.2.0", "", {}, "sha512-a"],
    "app/left": ["left@1.3.0", "", {}, "sha512-b"],
    "@o/right": ["@o/right@2.0.0", "", {}, "sha512-c"],
  }
}
"""


NPM_LOCK = json.dumps({"lockfileVersion": 3, "packages": {
    "": {"name": "demo", "version": "1.0.0"}, "node_modules/left": {"version": "1.2.0"},
    "node_modules/app/node_modules/left": {"version": "1.3.0"}, "node_modules/@o/right": {"version": "2.0.0"},
}})


def package(limits, name="GHSA-aaaa-bbbb-cccc", severity="critical"):
    """Return an advisory as bun audit lists it."""
    return {"id": 1, "url": f"{scan.SERVER}/advisories/{name}", "title": "Prototype pollution", "severity": severity, "vulnerable_versions": limits}


class Vulnerabilities(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.root = self.base / "project"
        self.root.mkdir()
        self.bin = self.base / "bin"
        self.bin.mkdir()
        self.env = {"PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}", "HOME": temp.name, "LANG": "C.UTF-8",
                    "GIT_CONFIG_NOSYSTEM": "1", "GH_TOKEN": "synthetic"}
        subprocess.run(["git", "init", "-q"], cwd=self.root, env=self.env, check=True)
        self.packages = ("{}", "", 0)
        self.mise(EMPTY)

    def write(self, name, text):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def program(self, name, script):
        (self.bin / name).write_text(f"#!{sys.executable} -IS\nimport json, os, sys\n{script}")
        (self.bin / name).chmod(0o755)

    def mise(self, report, latest=EMPTY, errors="", status=None):
        """Answer the first question with one report and the question about the latest releases with another."""
        self.program("mise", f"""
if sys.argv[1] == "exec":
    with open({str(self.base / "packages")!r}, "a") as log:
        log.write(json.dumps([sys.argv[2:], sorted(os.listdir()), "GH_TOKEN" in os.environ]) + "\\n")
    if open("package.json").read() != "{{}}":
        sys.exit("error: No package.json was found")
    output, errors, code = {self.packages!r}
    sys.stderr.write(errors)
    print(output)
    sys.exit(code)
names = sys.argv[sys.argv.index("--") + 1:]
with open({str(self.base / "calls")!r}, "a") as log:
    log.write(json.dumps([sys.argv[1:], os.listdir()]) + "\\n")
latest = all(name.endswith("@latest") for name in names)
report = json.loads({json.dumps(json.dumps(latest))}) if latest else json.loads({json.dumps(json.dumps(report))})
if not latest:
    sys.stderr.write({errors!r})
print(json.dumps(report))
sys.exit({status!r} if {status!r} is not None and not latest else bool(report["vulnerabilities"]))
""")

    def report(self, status=0, *options):
        result = subprocess.run([COMMAND, *options], cwd=self.root, env=self.env, text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, status, result.stdout + result.stderr)
        self.assertEqual(result.stderr, "")
        return result.stdout

    def asked(self):
        """Return the names that mise got, one list for each call."""
        calls = [json.loads(line) for line in (self.base / "calls").read_text().splitlines()]
        for arguments, folder in calls:
            self.assertEqual(arguments[:arguments.index("--")], ["audit", "--no-global", "--json"])
            self.assertEqual(folder, [], "mise must find no configuration")
        return [arguments[arguments.index("--") + 1:] for arguments, _ in calls]

    def test_clean_result_is_one_line(self):
        self.write("mise.toml", '[tools]\njq = "1.8.2"\n"http:own" = "1.0"\n')
        self.mise(EMPTY | {"unchecked": [{"tool": "http:own", "version": "1.0"}]})
        self.assertEqual(self.report(), "No known vulnerabilities in 1 tool and 0 actions. No source covers `http:own`.\n")
        self.write("app/Cargo.lock", "")
        self.write("uv.lock", "")
        self.assertEqual(self.report(), "No known vulnerabilities in 1 tool and 0 actions. No source covers `http:own`. "
                         "Nobody scanned the packages of `app/Cargo.lock`, `uv.lock` here.\n")

    def test_finding_informs_and_says_whether_an_update_helps(self):
        self.write("mise.toml", '[tools]\nyq = "4.1"\njq = "1.0"\n')
        old, stuck = advisory("yq", "4.1.0"), advisory("jq", "1.0", "CVE-2026-2", severity=None)
        self.mise({"vulnerabilities": [old, stuck], "unchecked": []}, {"vulnerabilities": [stuck], "unchecked": []})
        body = self.report()
        helped, _, folded = body.partition("<details>")
        self.assertIn("- `yq` `4.1.0` in `mise.toml`: [`CVE-2026-1`](https://osv.dev/vulnerability/CVE-2026-1) · high · `Reads a file`. "
                      "The latest release fixes it.", helped)
        self.assertIn("<summary>1 without a release that helps</summary>", folded)
        self.assertIn("The latest release has it too.", folded)
        self.assertEqual(self.asked()[1], ["jq@latest", "yq@latest"])

    def test_packages(self):
        """Both managers answer the same question in their own words."""
        left, right = [package(">=0.1.0 <0.5.0 || >=1.0.0 <1.2.10")], [package(">=2.0.0", "GHSA-dddd-eeee-ffff", "moderate")]
        npm = {"auditReportVersion": 2, "vulnerabilities": {
            # npm has an entry for each range, and the plain name of a package for one that depends on it.
            "left": {"via": [entry | {"range": part} for entry in left for part in entry["vulnerable_versions"].split(" || ")]},
            "@o/right": {"via": [entry | {"range": entry["vulnerable_versions"]} for entry in right]}, "app": {"via": ["left"]}}}
        for file, lock, tool, command, answer in (
            ("bun.lock", LOCK, "bun", ["bun", "audit", "--json"], {"left": left, "@o/right": right}),
            ("package-lock.json", NPM_LOCK, "node", ["npm", "audit", "--package-lock-only", "--json"], npm),
        ):
            with self.subTest(file=file):
                name = f"{tool}/{file}"
                self.write("mise.toml", f'[tools]\n{tool} = "1.5.0"\n')
                self.write(name, lock)
                self.write(f"{tool}/.npmrc", "registry=https://bad.example\n")
                self.write(f"{tool}/package.json", '{"scripts": {"preinstall": "touch ran"}}')
                self.packages = (json.dumps(answer), "", 1)
                self.mise(EMPTY)
                body = self.report()
                helped, _, folded = body.partition("<details>")
                self.assertEqual(helped.count("`left`"), 1)
                self.assertIn(f"- `left` `1.2.0` in `{name}`: [`GHSA-aaaa-bbbb-cccc`](https://osv.dev/vulnerability/GHSA-aaaa-bbbb-cccc) · "
                              "critical · `Prototype pollution`. Update to `1.2.10`.", helped)
                # Another copy of the package has the fix.
                self.assertNotIn("1.3.0", body)
                self.assertIn(f"`@o/right` `2.0.0` in `{name}`: [`GHSA-dddd-eeee-ffff`]", folded)
                self.assertIn("medium · `Prototype pollution`. The advisory names no fixed release.", folded)
                self.assertIn(f"Scanned 1 tool, 0 actions and the packages of `{name}`.", body)
                call, = (self.base / "packages").read_text().splitlines()
                # The manager sees no settings or scripts of the project and gets no token.
                self.assertEqual(json.loads(call), [[f"{tool}@1.5.0", "--", *command], sorted([file, "package.json"]), False])
                (self.base / "packages").unlink()
                (self.root / name).unlink()

    def test_lockfile_without_its_pinned_manager_is_not_scanned(self):
        self.write("bun.lock", LOCK)
        self.write("web/package-lock.json", NPM_LOCK)
        self.assertIn("Nobody scanned the packages of `bun.lock`, `web/package-lock.json` here.", self.report())
        self.assertFalse((self.base / "packages").exists())

    def test_scan_that_cannot_run_is_no_clean_result(self):
        self.write("mise.toml", '[tools]\njq = "1.8.2"\n')
        failure = "**The scan is incomplete, so more can be affected:**"
        for name, answers, cause in (
            ("network", {"report": EMPTY, "errors": "mise ERROR error sending request\nmise ERROR Version: 1\n", "status": 1}, "error sending request"),
            ("missing version", {"report": EMPTY, "errors": "mise ERROR not checked, the version did not resolve: jq@1.8.2\n", "status": 1}, "jq@1.8.2 has no such version"),
            ("silent failure", {"report": EMPTY, "status": 1}, "it gave no report"),
            ("crash", {"report": EMPTY, "status": 9}, "mise failed: exit code 9"),
        ):
            with self.subTest(name):
                self.mise(**answers)
                body = self.report(1)
                self.assertIn(failure, body)
                self.assertIn(cause, body)
        for tool, file, answer, cause in (
            ("bun", "bun.lock", ("", "error: ConnectionRefused\n", 1), "bun audit of bun.lock failed: error: ConnectionRefused"),
            ("bun", "bun.lock", ("", "error: failed to parse lockfile\n", 1), "bun audit of bun.lock failed: error: failed to parse lockfile"),
            ("node", "package-lock.json", ('{"message": "request failed", "error": {"summary": ""}}', "npm error\n", 1),
             "npm audit of package-lock.json failed: request failed"),
            ("node", "package-lock.json", ('{"error": {"code": "ENOLOCK", "summary": "This command requires a lockfile."}}', "", 1),
             "npm audit of package-lock.json failed: This command requires a lockfile."),
        ):
            with self.subTest(cause):
                self.write("mise.toml", f'[tools]\n{tool} = "1.5.0"\n')
                self.write(file, "{}")
                self.packages = answer
                self.mise(EMPTY)
                body = self.report(1)
                self.assertIn(f"- `{cause}`", body)
                self.assertIn("Scanned 1 tool and 0 actions.", body)
                (self.root / file).unlink()
        (self.bin / "mise").unlink()
        self.env["PATH"] = f"{self.bin}:/usr/bin:/bin"
        for name in ("yq", "python3"):
            (self.bin / name).symlink_to(subprocess.check_output(["which", name], text=True).strip())
        self.assertIn("mise isn't installed", self.report(1))

    def test_finding_survives_the_failure_of_the_other_source(self):
        self.write("mise.toml", '[tools]\nyq = "4.1.0"\nbun = "1.5.0"\n')
        self.write("bun.lock", LOCK)
        self.packages = ("", "error: timeout", 1)
        self.mise({"vulnerabilities": [advisory("yq", "4.1.0")], "unchecked": []})
        body = self.report(1)
        self.assertIn("The latest release fixes it.", body)
        self.assertIn("The scan is incomplete", body)

    def test_tools_in_any_configuration_of_the_repository(self):
        self.write("home/dot-config/mise/config.toml", '[tools]\nbat = "0.27"\n')
        self.write("home/dot-config/mise/config.macos.toml", '[tools]\nmas = "7"\n')
        self.write("home/dot-config/mise/conf.d/hooks.toml", '[tools]\nhk = { version = "2.19", os = ["linux"] }\n')
        self.write("home/dot-config/mise/miserc.toml", "{% if x %}\n")
        self.write("app/.mise.toml", '[tools]\n"npm:prettier" = ["3.1.0", "3.2.0"]\n')
        self.write("app/other.toml", '[tools]\nno = "1"\n')
        self.report()
        self.assertEqual(self.asked(), [["bat@0.27", "hk@2.19", "mas@7", "npm:prettier@3.1.0", "npm:prettier@3.2.0"]])

    def test_tool_of_another_system_does_not_stop_the_scan(self):
        self.write("mise.toml", '[tools]\nmas = "7"\nyq = "4.1.0"\n')
        self.program("mise", f"""
names = sys.argv[sys.argv.index("--") + 1:]
if "mas@7" in names:
    sys.exit("mise ERROR no version of mas is configured. Pass mas@VERSION to check one.")
print({json.dumps(json.dumps({"vulnerabilities": [advisory("yq", "4.1.0")], "unchecked": []}))})
sys.exit(1)
""")
        body = self.report()
        self.assertIn("`yq` `4.1.0`", body)
        self.assertIn("No source covers `mas`.", body)

    def test_lockfile_gives_the_installed_version(self):
        self.write("mise.toml", '[tools]\nyq = "4.1"\njq = "latest"\n')
        self.write("mise.lock", '[[tools.yq]]\nversion = "4.1.7"\nspecifiers = ["4.1"]\n')
        self.report()
        self.assertEqual(self.asked(), [["jq@latest", "yq@4.1.7"]])

    def test_actions_with_their_release(self):
        self.write(".github/workflows/a.yml", "jobs:\n  a:\n    uses: o/shared/.github/workflows/x.yml@" + "a" * 40 + " # main\n    steps:\n"
                   "      - uses: actions/cache/restore@v6.1.0\n      - uses: ./local\n      - uses: actions/checkout@" + "b" * 40 + " # v7.0.1\n")
        self.write("tools/action.yml", "runs:\n  steps:\n    - uses: docker://alpine\n")
        body = self.report()
        self.assertEqual(self.asked(), [["github:actions/cache@v6.1.0", "github:actions/checkout@v7.0.1"]])
        self.assertIn("2 actions", body)
        self.assertIn("No source covers `docker://alpine`, `o/shared`.", body)

    def test_latest_release_of_an_action_comes_from_its_tags(self):
        origin = self.base / "origin"
        for command in (["init", "-q", str(origin)], *(["-C", str(origin), *rest] for rest in (
                ["-c", "user.name=T", "-c", "user.email=t@example.org", "commit", "-qm", "docs: a", "--allow-empty"],
                ["tag", "v9.0.0"], ["tag", "v46.0.1"], ["tag", "v46"], ["tag", "v50.0.0-beta"]))):
            subprocess.run(["git", *command], env=self.env, check=True)
        (self.base / ".gitconfig").write_text(f'[url "file://{origin}"]\ninsteadOf = {scan.SERVER}/o/old\n'
                                              f'[url "file://{self.base}/missing"]\ninsteadOf = {scan.SERVER}/o/gone\n')
        self.write(".github/workflows/a.yml", "jobs: {a: {steps: [{uses: o/old@v45.0.0}, {uses: o/gone@v1.0.0}]}}")
        found = [advisory("github:o/old", "v45.0.0"), advisory("github:o/gone", "v1.0.0", "CVE-2026-2")]
        self.program("mise", f"""
names = sys.argv[sys.argv.index("--") + 1:]
with open({str(self.base / "calls")!r}, "a") as log:
    log.write(json.dumps([sys.argv[1:], os.listdir()]) + "\\n")
old = "github:o/old@v45.0.0" in names
print(json.dumps({{"vulnerabilities": json.loads({json.dumps(json.dumps(found))}) if old else [], "unchecked": []}}))
sys.exit(old)
""")
        body = self.report()
        self.assertEqual(self.asked()[1:], [["github:o/old@v46.0.1"]])
        self.assertRegex(body, r"`o/old` `v45.0.0` in .*The latest release fixes it\.")
        self.assertRegex(body, r"`o/gone` `v1.0.0` in .*The latest release is unknown\.")

    def test_files_of_the_repository_stay_data(self):
        """Nothing evaluates a template, loads a plugin or takes a name for an option."""
        marker = self.base / "ran"
        self.write("mise.toml", f"""[env]
X = "{{{{ exec(command='touch {marker}') }}}}"
[tools]
"asdf:https://example.org/plugin" = "1.0"
"--config=x" = "1.0"
jq = "{{{{ exec(command='touch {marker}') }}}}"
bat = "path:/srv/bat"
yq = "4.1.0"
""")
        self.write(".github/workflows/a.yml", 'jobs: {a: {steps: [{uses: "--help@v1.0.0"}, {uses: "$(touch-x)@v1"}]}}')
        body = self.report()
        self.assertEqual(self.asked(), [["yq@4.1.0"]])
        self.assertFalse(marker.exists())
        self.assertIn("No source covers `$(touch-x)@v1`, `--config=x`, `--help@v1.0.0`, `asdf:https://example.org/plugin`, `bat`, `jq`.", body)

    def test_unreadable_file_is_named(self):
        self.write("a/mise.toml", "[tools\nsecret")
        self.write(".github/workflows/a.yml", "a: [")
        (self.root / "mise.toml").symlink_to("/etc/hostname")
        body = self.report(1)
        self.assertIn("- `a/mise.toml can't be read`", body)
        self.assertIn("- `.github/workflows/a.yml can't be read`", body)
        self.assertNotIn("secret", body)

    def test_action_hands_over_the_result_and_passes(self):
        self.write("mise.toml", '[tools]\nyq = "4.1.0"\nbun = "1.5.0"\n')
        self.write("bun.lock", LOCK)
        subprocess.run(["git", "-c", "user.name=T", "-c", "user.email=t@example.org", "commit", "-qm", "docs: a", "--allow-empty"],
                       cwd=self.root, env=self.env, check=True)
        for broken in (False, True):
            with self.subTest(broken=broken):
                self.packages = ("", "error: timeout", 1) if broken else ("{}", "", 0)
                self.mise({"vulnerabilities": [advisory("yq", "4.1.0")], "unchecked": []})
                output = self.base / f"output{broken}"
                result = subprocess.run(
                    ["bash", ROOT / ".github/actions/vulnerabilities/scan.sh"], cwd=self.base, text=True, capture_output=True, timeout=15,
                    env={**self.env, "FOLDER": str(self.root), "GITHUB_OUTPUT": str(output),
                         "GITHUB_ACTION_PATH": str(ROOT / ".github/actions/vulnerabilities")})
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual("::warning::" in result.stdout, broken)
                name, _, text = output.read_text().rstrip("\n").partition("=")
                self.assertEqual(name, "result")
                data = render.load(text)
                self.assertRegex(data["commit"], "^[0-9a-f]{40}$")
                self.assertEqual(data["findings"][0]["name"], "yq")
                self.assertEqual(bool(data["failures"]), broken)


class Rendering(unittest.TestCase):
    def result(self, count=1, **fields):
        item = {"kind": "tool", "name": "yq", "version": "1.0", "where": "mise.toml", "id": "CVE-2026-1", "summary": "S",
                "severity": "high", "update": True, "fixed": ""}
        return {"commit": "", "findings": [item | fields] * count, "uncovered": [], "failures": [],
                "lockfiles": [], "unscanned": [], "counts": {"tools": 1, "actions": 0}}

    def test_untrusted_text_stays_inside_code(self):
        body = render.render(self.result(name="a`](bad)\n# x", summary="@someone <img src=x> `", id="](https://bad.example)", where="b|`c"))
        line = next(line for line in body.splitlines() if line.startswith("- "))
        self.assertIn("`a′](bad) # x`", line)
        self.assertIn("`@someone <img src=x> ′`", line)
        self.assertNotIn("osv.dev", line)
        self.assertNotIn("\n# x", body)

    def test_unexpected_data_is_refused(self):
        good = self.result()
        self.assertEqual(render.load(render.dump(good))["findings"], good["findings"])
        for text in ("", "[]", "{}", "null", json.dumps(good | {"commit": "x"}), json.dumps(good | {"findings": [{"name": 1}]}),
                     json.dumps(good | {"counts": {}}), json.dumps(self.result(severity="<b>")), json.dumps(good | {"failures": "x"})):
            with self.subTest(text=text), self.assertRaises(ValueError):
                render.load(text)

    def test_long_results_fit_into_the_comment(self):
        for helps, letter in ((True, "s"), (False, "s"), (True, "\N{CROWN}")):
            result = self.result(500, summary=letter * 900, name="n" * 900, update=helps) | {"uncovered": ["u" * 900] * 300, "failures": ["f" * 900] * 300,
                                                                                         "lockfiles": ["l" * 900] * 300, "unscanned": ["l" * 900] * 300}
            text = render.dump(result)
            self.assertLessEqual(len(text.encode()), render.ENCODED)
            body = render.render(render.load(text))
            self.assertLessEqual(len(body), render.LIMIT + 500)
            self.assertRegex(body, r"\d+ more findings don't fit here")

    def test_scan_of_an_earlier_commit_says_so(self):
        result = self.result() | {"commit": "a" * 40}
        self.assertIn("The scan read commit `aaaaaaa`, an earlier one.", render.render(result, "b" * 40))
        self.assertNotIn("earlier", render.render(result, "a" * 40))


class WithoutDocumentation(unittest.TestCase):
    def test_leaving_the_documentation_out_shows_and_needs_a_project_without_vale(self):
        with tempfile.TemporaryDirectory() as folder:
            def run():
                return subprocess.run(["bash", ROOT / ".github/lib/no-documentation.sh"], cwd=folder, text=True, capture_output=True,
                                      env={"PATH": "/usr/bin:/bin", "GITHUB_STEP_SUMMARY": f"{folder}/summary"}, timeout=5)
            result = run()
            self.assertEqual(result.returncode, 0)
            self.assertIn("::notice::Nobody checked the documentation", result.stdout)
            self.assertIn("Nobody checked the documentation", Path(folder, "summary").read_text())
            Path(folder, ".vale.ini").touch()
            result = run()
            self.assertEqual(result.returncode, 1)
            self.assertIn("::error::This project has a .vale.ini.", result.stdout)
