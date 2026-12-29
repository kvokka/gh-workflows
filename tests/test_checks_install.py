"""Install the checks for hk with the lines of the README, then run them on a commit and in the Git hooks workflow."""

import json
import os
import re
import shutil
import subprocess
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread

from checks_project import CROWN, ROOT, Project

VERSION = json.loads((ROOT / ".release-please-manifest.json").read_text())["."]
ASSET = f"gh-workflows-{VERSION}.tar.gz"
README = (ROOT / "README.md").read_text().split("## Commands", 1)[1]
TOOLS, STEPS = (re.search(rf"```{language}\n(.*?)```", README, re.DOTALL)[1] for language in ("toml", "pkl"))


class Release(BaseHTTPRequestHandler):
    """The part of GitHub's interface that serves one release with one archive."""

    def do_GET(self):
        host = f"http://127.0.0.1:{self.server.server_address[1]}"
        asset = {"id": 1, "name": ASSET, "size": len(self.server.archive), "url": f"{host}/asset", "browser_download_url": f"{host}/{ASSET}"}
        release = {"id": 1, "tag_name": f"v{VERSION}", "name": f"v{VERSION}", "draft": False, "prerelease": False, "assets": [asset],
                   "created_at": "2026-01-01T00:00:00Z", "published_at": "2026-01-01T00:00:00Z"}
        data = {f"/repos/kvokka/gh-workflows/releases/tags/v{VERSION}": json.dumps(release).encode(),
                "/asset": self.server.archive, f"/{ASSET}": self.server.archive}.get(self.path)
        self.send_response(404 if data is None else 200)
        self.send_header("Content-Length", str(len(data or b"")))
        self.end_headers()
        if self.command == "GET":
            self.wfile.write(data or b"")

    do_HEAD = do_GET

    def log_message(self, *args):
        pass


class Install(Project):
    def setUp(self):
        super().setUp()
        server = HTTPServer(("127.0.0.1", 0), Release)
        server.archive = self.archive()
        thread = Thread(target=server.serve_forever)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = self.root.parent
        folder = base / "bin"
        folder.mkdir()
        for name in ("mise", "jq"):
            target = shutil.which(name) if name == "mise" else self.which(name)
            (folder / name).symlink_to(target)
        # The global layer: hk, and the Python and Gitleaks that come with the global hooks.
        tools = [f'{name} = "path:{Path(self.which(name)).parents[depth]}"' for name, depth in (("hk", 0), ("gitleaks", 0), ("python3", 1))]
        layer = base / "layer/hooks.toml"
        layer.parent.mkdir()
        layer.write_text("[tools]\n" + "\n".join(tools).replace("python3 =", "python =") + "\n")
        (base / "hk").mkdir()
        (base / "hk/config.pkl").write_text(
            'amends "hk:/Config.pkl"\nimport "hk:/Builtins.pkl"\nfail_fast = false\n'
            'hooks { ["commit-msg"] { steps { ["conventional_commit"] = Builtins.check_conventional_commit } } }\n')
        self.env = {
            "PATH": f"{folder}:/usr/bin:/bin", "HOME": str(base), "LANG": "C.UTF-8", "MISE_YES": "1",
            "MISE_TRUSTED_CONFIG_PATHS": str(base), "MISE_GLOBAL_CONFIG_FILE": str(layer), "HK_CONFIG_DIR": str(base / "hk"),
            "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.org",
            "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.org",
        }
        self.host = f"http://127.0.0.1:{server.server_address[1]}"

    def archive(self):
        """Build the archive of a release from the working tree, which can differ from the last commit."""
        copy = self.root.parent / "copy"
        copy.mkdir()
        env = {**os.environ, "GIT_INDEX_FILE": str(copy / "index")}
        for name in (".release-please-manifest.json", "LICENSE"):
            shutil.copy(ROOT / name, copy)
        subprocess.run(["git", "add", "checks"], cwd=ROOT, env=env, check=True)
        tree = subprocess.check_output(["git", "write-tree"], cwd=ROOT, env=env, text=True).strip()
        git = subprocess.check_output(["git", "rev-parse", "--absolute-git-dir"], cwd=ROOT, text=True).strip()
        subprocess.run(["bash", ROOT / ".github/lib/archive.sh", tree], cwd=copy, env={**os.environ, "GIT_DIR": git}, check=True)
        return (copy / "dist" / ASSET).read_bytes()

    def which(self, name):
        return os.path.realpath(subprocess.check_output(["mise", "-C", ROOT, "which", name], text=True).strip())

    def start(self):
        """Commit the example of the README and install what it declares."""
        self.stage("mise.toml", TOOLS.replace('"VERSION"', f'{{ version = "v{VERSION}", api_url = "{self.host}" }}'))
        self.stage("hk.pkl", STEPS)
        self.git("commit", "-qm", "docs: Start")
        result = subprocess.run(["mise", "install"], cwd=self.root, env=self.env, text=True, capture_output=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.git("config", "core.hooksPath", str(self.root.parent / "hooks"))
        hook = self.root.parent / "hooks/pre-commit"
        hook.parent.mkdir()
        hook.write_text("#!/bin/sh\nexec mise exec -- hk run pre-commit\n")
        hook.chmod(0o755)
        return self.git("rev-parse", "HEAD").decode().strip()

    def commit(self, *options):
        result = subprocess.run(["git", "commit", "-qm", "docs: Change", *options], cwd=self.root, env=self.env, text=True,
                                capture_output=True, timeout=15)
        return result.returncode, result.stdout + result.stderr

    def workflow(self, base):
        head = self.git("rev-parse", "HEAD").decode().strip()
        result = subprocess.run(["bash", ROOT / ".github/lib/git-hooks/check.sh"], cwd=self.root, text=True, timeout=15,
                                env={**self.env, "BASE": base, "HEAD_SHA": head}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        return result.returncode, result.stdout

    def test_commit_and_workflow_run_the_checks(self):
        base = self.start()
        file = self.stage("long.py", "pass\n" * 500)
        # The commit counts the staged lines.
        file.write_text("pass\n" * 501)
        self.assertEqual(self.commit()[0], 0)
        self.assertEqual(len(file.read_text().splitlines()), 501)
        self.git("checkout", "-q", "--", "long.py")
        status, output = self.workflow(base)
        self.assertEqual(status, 0, output)
        self.stage("long.py", "pass\n" * 501)
        self.stage("guide.md", f"{CROWN} Keep this.\n")
        for name, (status, output) in (("commit", self.commit()), ("workflow", (self.commit("--no-verify"), self.workflow(base))[1])):
            with self.subTest(run=name):
                self.assertNotEqual(status, 0)
                self.assertIn("long.py: 501 lines exceed the limit of 500", output)
                self.assertIn(f"guide.md:1: {CROWN} is reserved for decisions", output)
