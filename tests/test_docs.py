"""Run check-docs in a disposable project with the real Vale and Lychee."""

import os
import re
import shutil
import signal
import subprocess
import tempfile
import time
import tomllib
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread

from programs import assert_stopped

ROOT = Path(__file__).resolve().parents[1]
CHECK = ROOT / "checks/bin/check-docs"
TOOLS = tomllib.loads((ROOT / "mise.toml").read_text())["tools"]
# A child in the background outlives a parent killed alone.
HANG = 'echo partial report\nsleep 60 &\necho $! $$ > "{pids}"\nwait\n'


class CheckDocs(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.project = self.base / "test project"
        self.project.mkdir()
        self.env = {
            "PATH": os.environ["PATH"], "HOME": temp.name, "LANG": "C.UTF-8", "GIT_CONFIG_NOSYSTEM": "1",
            "VALE_CACHE_DIR": str(self.base / "vale-cache"), "XDG_CACHE_HOME": str(self.base / "cache"),
        }
        self.git("init", "-q")
        self.write("mise.toml", "[tools]\n" + "".join(f'{name} = "{TOOLS[name]}"\n' for name in ("vale", "lychee")))
        self.write(".gitignore", "/.vale/styles/\n/.lycheecache\n/ignored/\n")
        self.write(".vale.ini", """StylesPath = .vale/styles
[*.{md,markdown}]
BasedOnStyles = Vale
Vale.Repetition = suggestion
""")

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.project, env=self.env, check=True)

    def write(self, name, text):
        path = self.project / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def check(self, *names, status=0, offline=False):
        options = ["--offline"] if offline else []
        result = subprocess.run([CHECK, *options, "--", *names], cwd=self.project, env=self.env, text=True,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=15)
        self.assertEqual(result.returncode, status, result.stdout)
        self.assertNotIn("Traceback", result.stdout)
        return result.stdout

    def program(self, folder, name, script):
        path = self.base / folder / name
        path.parent.mkdir(exist_ok=True)
        path.write_text(f"#!/bin/sh\n{script}\n")
        path.chmod(0o755)
        return path.parent

    def test_output_of_vale_fails_even_with_exit_code_zero(self):
        # Vale reports a rule of a package that it skips this way.
        folder = self.program("bin", "vale", 'case "$1" in --version) echo 3.33.2 ;; sync) ;; *) echo "guide.md:1:1:W101 Skipped" ;; esac')
        self.write("mise.toml", "")
        self.write("guide.md", "Read the guide.\n")
        self.env["PATH"] = f"{folder}:{self.env['PATH']}"
        self.assertIn("W101 Skipped", self.check(status=1))

    def test_versions_come_from_the_project_alone(self):
        base = self.base / "base"
        base.mkdir()
        for name in ("sh", "python3", "git", "env"):
            (base / name).symlink_to(shutil.which(name))
        self.write("guide.md", "Read the the [guide](missing.md).\n")
        self.env["PATH"] = str(base)
        report = self.check(status=1)
        for name in ("vale", "lychee"):
            self.assertIn(f"{name} {TOOLS[name]} isn't on PATH. Install the version from {self.project / 'mise.toml'}.", report)
            other = self.program("other", name, f"echo {name} version 1.2.3")
            (self.base / "pinned").mkdir(exist_ok=True)
            (self.base / "pinned" / name).symlink_to(shutil.which(name))
        self.env["PATH"] = f"{other}:{base}"
        self.assertIn(f"Found 1.2.3 at {other / 'vale'}", self.check(status=1))
        # The caller's first programs can be broken or have the wrong version.
        self.program("broken", "vale", "").joinpath("vale").write_text("#!/missing/interpreter\n")
        self.env["PATH"] = f"{self.base / 'broken'}:{other}:{self.base / 'pinned'}:{base}"
        report = self.check(status=1)
        self.assertIn("Vale.Repetition", report)
        self.assertIn("missing.md", report)
        # One missing program must not hide the findings of the other.
        (self.base / "pinned/vale").unlink()
        report = self.check(status=1)
        self.assertIn(f"vale {TOOLS['vale']} isn't on PATH", report)
        self.assertIn("missing.md", report)
        # Without a pin, any version works. Without the program, the project has to name it.
        self.write("mise.toml", "")
        self.env["PATH"] = str(base)
        self.assertIn(f"vale isn't on PATH. Add it to [tools] in {self.project / 'mise.toml'}.", self.check(status=1))

    def test_pin_formats_of_mise(self):
        self.env["PATH"] = f"{self.base / 'bin'}:{self.env['PATH']}"
        self.write("guide.md", "Read the guide.\n")
        for pin, version, accepted in (
            ('"1.2.3"', "1.2.3", True), ('"1.2.3"', "1.2.30", False), ('"1.2"', "1.2.30", True), ('"1"', "12.0.0", False),
            ('"v1.2.3"', "1.2.3", True), ('{version = "1.2.3"}', "1.2.4", False), ('["1.2.3", "1.2.4"]', "1.2.4", False),
            ('"latest"', "1.2.4", True), ('"path:/opt/lychee"', "1.2.4", True),
        ):
            with self.subTest(pin=pin, version=version):
                self.write("mise.toml", f'[tools]\nvale = "{TOOLS["vale"]}"\nlychee = {pin}\n')
                self.program("bin", "lychee", f"echo lychee {version}")
                output = self.check(status=0 if accepted else 1)
                self.assertEqual(f"Found {version} at" in output, not accepted)

    def test_report_includes_both_tools_and_untracked_files(self):
        self.write("laws/new law.markdown", "Read the the guide.\n")
        self.git("add", ".")
        self.write("README.md", "[Broken](missing.md)\n")
        self.write("ignored/old.md", "[Broken](ignored.md)\n")
        output = self.check(status=1)
        self.assertIn("laws/new law.markdown:1:6:Vale.Repetition", output)
        self.assertIn("missing.md", output)
        self.assertNotIn("ignored.md", output)
        self.write("README.md", "Read the guide.\n")
        self.check("README.md")
        self.assertIn("Vale.Repetition", self.check(status=1))
        self.write("laws/new law.markdown", "Read the guide.\n")
        self.check()

    def test_binary_files_are_skipped(self):
        self.write(".vale.ini", "StylesPath = .vale/styles\n[*.ttf]\nBasedOnStyles = Vale\nVale.Repetition = suggestion\n")
        (self.project / "font.ttf").write_bytes(b"\0\1 F F the the\n")
        self.assertNotIn("font.ttf", self.check())

    def test_links_in_source_and_exact_exclusions(self):
        first = (self.project / "first.txt").as_uri()
        second = (self.project / "second.txt").as_uri()
        self.write("source.py", f"# See {first}\n# See {second}\n")
        report = self.check(status=1)
        self.assertIn("source.py", report)
        self.assertIn("first.txt", report)
        self.assertIn("second.txt", report)
        pattern = re.escape(first).replace(":", "[:]", 1)
        self.write(".lycheeignore", f"# Fixture target\n^{pattern}$\n")
        report = self.check(status=1)
        self.assertNotIn("first.txt", report)
        self.assertIn("second.txt", report)
        self.write("second.txt", "Local target\n")
        self.check()

    def test_web_links_are_cached_and_stay_out_of_an_offline_check(self):
        requests = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                requests.append(self.path)
                self.send_response(200 if self.path == "/guide" else 404)
                self.end_headers()

            def log_message(self, *args):
                pass

        with HTTPServer(("127.0.0.1", 0), Handler) as server:
            thread = Thread(target=server.serve_forever)
            thread.start()
            try:
                host, port = server.server_address
                base = f"http://{host}:{port}"
                self.write("guide.md", f"[Guide]({base}/guide)\n")
                self.write("index.md", "[Local](local.md)\nRead the the guide.\n")
                report = self.check(offline=True, status=1)
                self.assertIn("local.md", report)
                self.assertIn("Vale.Repetition", report)
                self.write("index.md", "[Local](guide.md)\n")
                self.check(offline=True)
                self.assertEqual(requests, [])
                self.check()
                self.assertEqual(requests, ["/guide"])
                self.assertTrue((self.project / ".lycheecache").stat().st_size)
                self.write("example.py", f"# See {base}/missing\n")
                self.assertIn(f"{base}/missing", self.check(status=1))
                self.assertEqual(requests.count("/guide"), 1)
                self.assertIn("/missing", requests)
            finally:
                server.shutdown()
                thread.join()

    def test_nothing_to_check_fails(self):
        for name in ("mise.toml", ".gitignore", ".vale.ini"):
            (self.project / name).unlink()
        self.assertIn("No file to check", self.check(status=1))
        # Vale and Lychee can't read a binary file as prose.
        (self.project / "logo.png").write_bytes(b"\0\1")
        self.assertIn("No file to check", self.check(status=1))

    def test_line_that_installs_the_commands_is_no_broken_link(self):
        """The line of the README has a template where Lychee ends the address."""
        line = re.search(r"```toml\n(\[tools\]\n.*?)```", (ROOT / "README.md").read_text(), re.DOTALL)[1]
        asked = []

        class Proxy(BaseHTTPRequestHandler):
            def do_CONNECT(self):
                asked.append(self.path)
                self.send_error(403)

            def log_message(self, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), Proxy)
        thread = Thread(target=server.serve_forever)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        # No request leaves this machine, and every one fails.
        proxy = f"http://127.0.0.1:{server.server_address[1]}"
        self.env |= {name: proxy for name in ("HTTPS_PROXY", "https_proxy", "ALL_PROXY", "all_proxy")}
        self.write("mise.toml", line + "".join(f'{name} = "{TOOLS[name]}"\n' for name in ("vale", "lychee")))
        self.check()
        self.assertEqual(asked, [])
        address = re.search(r'url = "([^{]+)', line)[1]
        for link in (f"{address}missing.tar.gz", address.replace("gh-workflows", "other")):
            with self.subTest(link=link):
                self.write("guide.md", f"[Broken]({link})\n")
                self.assertIn(link, self.check(status=1))
        self.assertTrue(asked)

    def test_links_of_generated_lockfiles_stay_out(self):
        broken = (self.project / "missing.txt").as_uri()
        self.write("mise.lock", f'# @generated - this file is auto-generated by `mise lock`\n\nurl = "{broken}"\n')
        self.write("app/Cargo.lock", f'# This file is automatically @generated by Cargo.\nsource = "{broken}"\n')
        self.write("app/package-lock.json", f'{{"resolved": "{broken}"}}\n')
        self.write(".gitattributes", "package-lock.json linguist-generated\n")
        self.check()
        self.check("mise.lock")
        # The name or the mark alone doesn't make a lockfile.
        for name, text in {
            "door-lock.md": f"[Door]({broken})\n", "reference.md": f"<!-- @generated -->\n[Page]({broken})\n",
            "guide.md": f"[Guide]({broken})\n", "pnpm-lock.yaml": f"url: {broken}\n",
        }.items():
            with self.subTest(name=name):
                self.write(name, text)
                report = self.check(status=1)
                self.assertIn(f"[{name}]", report)
                self.assertNotIn("Cargo.lock", report)
                (self.project / name).unlink()

    def test_vale_still_reads_lockfiles(self):
        self.write(".vale.ini", "StylesPath = .vale/styles\n[*.lock]\nBasedOnStyles = Vale\nVale.Repetition = suggestion\n")
        self.write("mise.lock", "# @generated by the the tool\n")
        self.assertIn("mise.lock:1:17:Vale.Repetition", self.check(status=1))

    def test_links_and_fragments(self):
        name = "laws/new law.md"
        self.write("guide.md", "# Getting started\n")
        self.write("laws/other law.md", "# Required reading\n")
        self.write(name, """# Start

[Self](#start) [Other](other%20law.md#required-reading)
[Guide](../guide.md#getting-started)
""")
        self.check(name)
        for link in ("#unknown", "other%20law.md#unknown", "../guide.md#unknown", "../missing.md"):
            with self.subTest(link=link):
                self.write(name, f"# Start\n\n[Broken]({link})\n")
                self.assertIn(name, self.check(name, status=1))

    def test_failure_does_not_hide_link_errors(self):
        self.write(".vale.ini", "StylesPath = .vale/styles\n[*.md]\nBasedOnStyles = Missing\n")
        self.write("README.md", "[Broken](missing.md)\n")
        report = self.check(status=1)
        self.assertIn("Missing", report)
        self.assertIn("missing.md", report)

    def test_rechecks_links_when_only_the_target_changes(self):
        self.write("guide.md", "[Section](target.md#section)\n")
        self.write("target.md", "# Section\n")
        self.check()
        self.write("target.md", "# Introduction\n")
        self.assertIn("target.md#section", self.check(status=1))
        self.write("target.md", "# Section\n")
        self.check()

    def hanging(self, *options):
        """Start the check with a Lychee that hangs after its first words."""
        self.write("mise.toml", "")
        self.write("guide.md", "Read the guide.\n")
        pids = self.base / "pids"
        pids.unlink(missing_ok=True)
        self.program("bin", "vale", "exit 0")
        self.program("bin", "lychee", HANG.format(pids=pids))
        self.env["PATH"] = f"{self.base / 'bin'}:{os.environ['PATH']}"
        return pids, subprocess.Popen([*options, "guide.md"], cwd=self.project, env=self.env, text=True,
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    def test_timeout_keeps_the_output_and_stops_the_tools(self):
        copy = self.base / "checks"
        shutil.copytree(ROOT / "checks", copy, symlinks=True, ignore=shutil.ignore_patterns("__pycache__"))
        script = copy / "docs.py"
        script.write_text(re.sub(r"(?m)^LIMIT = .*$", "LIMIT = 0.5", script.read_text()))
        pids, process = self.hanging(copy / "bin/check-docs")
        output, errors = process.communicate(timeout=10)
        self.assertEqual(process.returncode, 1)
        self.assertEqual(output, "partial report\n")
        self.assertIn("Stopped lychee. The documentation check timed out after 0.5 seconds.", errors)
        assert_stopped(self, [int(pid) for pid in pids.read_text().split()])

    def test_interruption_keeps_the_output_and_stops_the_tools(self):
        for number in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            with self.subTest(signal=number.name):
                pids, process = self.hanging(CHECK)
                deadline = time.monotonic() + 10
                while not (pids.exists() and pids.read_text().endswith("\n")) and process.poll() is None:
                    self.assertLess(time.monotonic(), deadline, "Lychee never started")
                    time.sleep(0.02)
                process.send_signal(number)
                output, errors = process.communicate(timeout=10)
                self.assertEqual(process.returncode, 128 + number, errors)
                self.assertEqual(output, "partial report\n")
                assert_stopped(self, [int(pid) for pid in pids.read_text().split()])
