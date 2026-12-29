"""Run the commands of the pull request reports as GitHub does, with the real tools and a local GitHub API."""

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread

ROOT = Path(__file__).resolve().parents[1]
PULL = {"number": 3, "state": "closed", "head": {"sha": "head", "repo": {"full_name": "o/project"}}, "user": {"login": "someone"}, "base": {"sha": "base"},
        "html_url": "https://example.org/o/project/pull/3"}


class Api(BaseHTTPRequestHandler):
    def answer(self, body, status=200):
        data = body.encode() if isinstance(body, str) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = self.path.partition("/repos/o/project/")[2]
        self.server.requests.append(path)
        answers = {
            "pulls/3": PULL,
            "pulls/3/files?per_page=100": [{"filename": "mise.toml", "status": "added"}],
            "compare/base...head?per_page=1": {"merge_base_commit": {"sha": "base"}},
            "contents/mise.toml?ref=head": '[env]\nCI_BUDGET_SECONDS = "7"\n',
            "issues/3/comments?per_page=100": [],
        }
        if path in answers:
            self.answer(answers[path])
        else:
            self.answer({"message": "Not Found"}, 404)

    def do_POST(self):
        # gh sends its standard input in chunks, since it can't know the length.
        body = b""
        while size := int(self.rfile.readline(), 16):
            body += self.rfile.read(size)
            self.rfile.readline()
        self.rfile.readline()
        self.server.comments.append(json.loads(body)["body"])
        self.answer({})

    def log_message(self, *args):
        pass


class ReportActions(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.workspace = self.base / "workspace"
        self.workspace.mkdir()
        # The settings and programs of the caller must not reach the report.
        (self.workspace / "mise.toml").write_text('[tools]\nyq = "4.1.0"\n[env]\nGH_HOST = "example.org"\n')
        (self.workspace / "standards.toml").write_text('[CI_BUDGET_SECONDS]\ndefault = 300\ndescription = "Seconds"\n')
        self.programs = self.base / "bin"
        self.programs.mkdir()
        for name in ("python3", "yq", "gh"):
            (self.programs / name).write_text("#!/bin/sh\necho 'wrong program' >&2\nexit 9\n")
            (self.programs / name).chmod(0o755)
        self.server = HTTPServer(("127.0.0.1", 0), Api)
        self.server.requests, self.server.comments = [], []
        thread = Thread(target=self.server.serve_forever)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def run_action(self, name, event, inputs=None):
        action = ROOT / ".github/actions" / name
        definition = json.loads(subprocess.check_output(["yq", "-o=json", ".", action / "action.yml"]))
        step = definition["runs"]["steps"][-1]
        event_file = self.base / "event.json"
        event_file.write_text(json.dumps(event))
        values = {"github.action_path": str(action), "github.token": "synthetic"}
        given = {"targets": "{}", **(inputs or {})}
        for key, entry in definition["inputs"].items():
            values[f"inputs.{key}"] = given.get(key, entry.get("default"))
        environment = {}
        for key, text in step["env"].items():
            for expression, value in values.items():
                text = text.replace(f"${{{{ {expression} }}}}", value)
            environment[key] = text
        # A runner has no tools of mise on PATH yet. mise would keep the caller's order for those already there.
        path = f"{self.programs}:{Path(shutil.which('mise')).parent}:/usr/bin:/bin"
        # gh reaches this host over plain HTTP, so the proxy can answer for it.
        host, port = self.server.server_address
        proxy = f"http://{host}:{port}"
        return subprocess.run(
            ["bash", "-eo", "pipefail", "-c", step["run"]], cwd=self.workspace, text=True, capture_output=True, timeout=15,
            env={
                "HOME": os.environ["HOME"], "PATH": path, "MISE_CONFIG_DIR": str(self.base), "MISE_OFFLINE": "1",
                "GH_CONFIG_DIR": str(self.base), "GH_HOST": "github.localhost", "HTTP_PROXY": proxy, "http_proxy": proxy,
                "GITHUB_ACTION_PATH": str(action), "GITHUB_WORKSPACE": str(self.workspace),
                "GITHUB_EVENT_PATH": str(event_file), "GITHUB_REPOSITORY": "o/project",
                "GITHUB_SERVER_URL": "https://example.org", **environment,
            },
        )

    def test_environment_uses_the_tools_of_this_repository(self):
        result = self.run_action("environment", {"pull_request": PULL}, {"standards": "standards.toml"})
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(self.server.comments), 1)
        self.assertIn("| Added | Yes | `300` | — | `7` |", self.server.comments[0])

    def test_performance_uses_the_tools_of_this_repository(self):
        event = {"inputs": {"pull_request": "3"}}
        result = self.run_action("performance", event)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.server.requests, ["pulls/3"])
        self.assertIn("history must be a positive integer", self.run_action("performance", event, {"history": "0"}).stderr)
