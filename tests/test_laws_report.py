"""Check the report on laws, owner decisions and documents of a repository."""

import os
import subprocess
from pathlib import Path

from laws_project import CONFIG, CROWN, WEB, LawsProject, law

PATH = "engineering/laws/example.md"
PAGE = "---\nscope: shared\n---\nSecret prose"


class LawsReport(LawsProject):
    def render(self, old, new, *, path=PATH, previous=None, config=None):
        # Each revision needs a file, also when it lacks the one under test.
        common = {"keep.txt": "keep"} | ({} if config is None else {CONFIG: config})
        before = common if old is None else common | {previous or path: old}
        return self.report(before, common if new is None else common | {path: new})

    def test_repository_without_laws(self):
        body = self.report({"app.py": "old"}, {"app.py": "new", "docs/guide.md": "# Guide"})
        self.assertEqual(body, "## Laws, decisions and documentation for `HEAD7`\n\n### Documentation\n\n#### Scope `self`\n\n"
                         f"- [`docs/guide.md`]({WEB}/blob/HEAD/docs/guide.md)\n")
        self.assertEqual(self.report({"app.py": "old"}, {"app.py": "new"}), "")

    def test_reads_nothing_outside_the_repository(self):
        """Watch each program that starts and each file that opens."""
        body = {PATH: law("Close the gate.", "house"), "engineering/presets.toml": '[guard]\nparent = "outside"\nrequired = ["house"]\n',
                CONFIG: 'platform = "team/platform"\n'}
        self.commit({"keep.txt": "keep"})
        self.commit(body)
        # Laws and presets that lie around must not reach the report.
        for name, text in {"laws/outside.md": law("Outside.", "house"), "engineering/presets.toml": '[outside]\nrequired = ["house"]\n'}.items():
            path = self.home / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text)
        log = self.home / "opened"
        hook = self.home / "watch/sitecustomize.py"
        hook.parent.mkdir()
        hook.write_text(f"""import os, sys
log = os.open({str(log)!r}, os.O_WRONLY | os.O_CREAT | os.O_APPEND)
def watch(event, args):
    if event == "open" and isinstance(args[0], (str, bytes)):
        os.write(log, f"open {{os.path.realpath(os.fsdecode(args[0]))}}\\n".encode())
    elif event == "subprocess.Popen":
        os.write(log, f"run {{os.path.basename(str(args[1][0]))}} {{args[1][1:2]}} {{args[2]}}\\n".encode())
    elif event.startswith("socket."):
        os.write(log, f"network {{event}}\\n".encode())
sys.addaudithook(watch)
""")
        self.env["PYTHONPATH"] = str(hook.parent)
        self.env["TMPDIR"] = str(self.home / "scratch")
        (self.home / "scratch").mkdir()
        output = self.run_report("--base", "HEAD~1")
        self.assertEqual(self.rows(output, "guard"), [["—", "15", "+15"]])
        self.assertNotIn("Outside", output)
        lines = set(log.read_text().splitlines())
        opened = {line.removeprefix("open ") for line in lines if line.startswith("open ")}
        code = str(Path(__file__).resolve().parents[1] / "checks")
        allowed = (code, str(self.root), os.path.realpath(os.path.dirname(os.__file__)), "/dev/", "/etc/", "/usr/", "/proc/", str(hook.parent), self.env["TMPDIR"])
        self.assertEqual([path for path in opened if not path.startswith(allowed)], [])
        self.assertTrue(any(line.startswith("run git") for line in lines))
        self.assertEqual({line.split()[1] for line in lines if line.startswith("run ")}, {"git", "yq"})
        self.assertFalse([line for line in lines if line.startswith("network ")])

    def test_working_tree_joins_the_report(self):
        base = self.commit({PATH: law("Close the gate.")})
        head = self.git("rev-parse", "HEAD")
        self.files({PATH: law("Close both gates."), "docs/new.md": "# New"})
        (self.root / ".git/info/exclude").write_text("ignored.md\n")
        (self.root / "ignored.md").write_text("# Ignored")
        (self.root / "nested").mkdir()
        before = self.git("status", "--porcelain"), self.git("count-objects", "-v")
        body = self.run_report("--base", base, cwd=self.root / "nested")
        self.assertIn(f"for `{head[:7]}` and uncommitted changes", body)
        self.assertIn("- Close the gate.\n+ Close both gates.", body)
        # A link to GitHub can't show an uncommitted file.
        self.assertIn("- [`docs/new.md`](docs/new.md)", body)
        self.assertNotIn("ignored.md", body)
        self.assertEqual((self.git("status", "--porcelain"), self.git("count-objects", "-v")), before)
        self.assertEqual(self.run_report("--base", base, "--head", "HEAD"), "")

    def test_branch_compares_with_the_commit_it_left(self):
        base = self.commit({"docs/a.md": "# A"})
        self.git("switch", "-qc", "topic")
        self.commit({"docs/a.md": "# A", "docs/topic.md": "# Topic"})
        self.git("switch", "-q", "main")
        self.commit({"docs/a.md": "# A", "docs/other.md": "# Other"})
        self.git("update-ref", "refs/remotes/origin/main", "main")
        self.git("symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
        self.git("switch", "-q", "topic")
        body = self.run_report()
        self.assertIn("docs/topic.md", body)
        self.assertNotIn("docs/other.md", body)
        self.assertNotIn(base, body)
        self.assertIn("No commit 'missing'", self.run_report("--base", "missing", status=1))

    def test_links_without_credentials_and_without_a_remote(self):
        self.commit({"keep.txt": ""})
        self.commit({"docs/a.md": "# A"})
        for remote, link in {
            "https://user:synthetic@example.org/o/project.git": f"{WEB}/blob/",
            "git@example.org:o/project.git": f"{WEB}/blob/", "ssh://git@example.org:22/o/project": f"{WEB}/blob/",
            "/srv/project.git": "](docs/a.md)",
        }.items():
            with self.subTest(remote=remote):
                self.git("remote", "set-url", "origin", remote)
                body = self.run_report("--base", "HEAD~1")
                self.assertIn(link, body)
                self.assertNotIn("synthetic", body)

    def test_one_complete_diff_for_a_law_with_several_paragraphs(self):
        title = "---\ntype: Laws\ntitle: House rules\n---\n\n## Garden\n\n"
        long_line = "Water the plants. " * 30 + "End of paragraph."
        old = title + "Old text.\n\n1. Keep\n2. Delete\n\n" + long_line + "\n\n## Other\nSkip."
        body = self.render(old, old.replace("Old text.", "New text.").replace("2. Delete", "2. Add\n   detail"))
        self.assertEqual(body.count("```diff"), 1)
        self.assertIn("House rules → Garden", body)
        self.assertIn("example.md#L6", body)
        self.assertIn("- Old text.\n+ New text.", body)
        self.assertIn("  1. Keep\n- 2. Delete\n+ 2. Add\n+    detail", body)
        self.assertIn(long_line, body)
        self.assertNotIn("Other", body)

    def test_law_without_heading_uses_title_and_first_body_line(self):
        header = '---\ntype: Laws\ntitle: "Questions: the house"\n---\n\n'
        old, new = header + "Old.", header + "New."
        for before, after, revision in ((None, new, "HEAD"), (old, new, "HEAD"), (old, None, "BASE")):
            with self.subTest(before=before, after=after):
                body = self.render(before, after)
                self.assertIn(f"[`Questions: the house`]({WEB}/blob/{revision}/{PATH}#L6)", body)
                self.assertEqual("type: Laws" in body, before is None or after is None)

    def test_title_change_keeps_section_identity(self):
        old = "---\ntitle: Old\n---\n\n## Setup\nUnchanged.\n## Remove\nGone."
        body = self.render(old, "---\ntitle: New\n---\n\n## Setup\nUnchanged.\n## Add\nAdded.")
        for text in ("New → Front matter", "- title: Old\n+ title: New", "Old → Remove", "New → Add"):
            self.assertIn(text, body)
        self.assertNotIn("Unchanged.", body)
        self.assertEqual(body.count("```diff"), 3)

    def test_removing_h1_keeps_nested_sections(self):
        header = "---\ntitle: The house\n---\n\n"
        sections = "## Setup\nUnchanged.\n### Details\nOld."
        body = self.render(header + "# Living here\n\n" + sections, header + sections.replace("Old.", "New."))
        self.assertIn("- # Living here", body)
        self.assertIn("The house → Setup → Details", body)
        self.assertNotIn("Unchanged.", body)

    def test_yaml_title_stays_inside_the_link_label(self):
        body = self.render(None, "---\ntitle: |-\n  Choices`](bad)\n  # Next\n---\nText.")
        self.assertIn("[`Choices′](bad) # Next`]", body)
        self.assertNotIn("\n# Next", body)
        for title in ("", "[]", "[broken"):
            body = self.render(None, f"---\ntitle: {title}\n---\nText.")
            self.assertIn(f"[`{PATH}`]", body)
            self.assertIn("+ Text.", body)

    def test_only_changed_descendants_of_permitted_sections(self):
        old = "# Guide\n## Choices\nIntro\n### Cache\nOld\n## Other\n### Cache\nPrivate"
        body = self.render(old, old.replace("Old", "New").replace("Private", "Unrelated"), path="AGENTS.md",
                           config='decisions = ["AGENTS.md#Choices"]')
        self.assertIn("Guide → Choices → Cache", body)
        self.assertIn("- Old\n+ New", body)
        for text in ("Intro", "Other", "Private", "Unrelated"):
            self.assertNotIn(text, body)

    def test_crowned_sections_outside_the_named_files(self):
        old = f"# Guide\n## Owner\n{CROWN} Keep it.\n## Plain\nOld.\n"
        body = self.render(old, old.replace("Keep it", "Drop it").replace("Old.", "New."), path="docs/guide.md")
        self.assertIn("### Owner decisions", body)
        self.assertIn(f"+ {CROWN} Drop it.", body)
        self.assertNotIn("New.", body)

    def test_pages_by_scope(self):
        pages = {"docs/shared.markdown": "---\nscope: shared\n---\nText", "docs/team.MD": "---\nscope: shared:o/project\n---\nText",
                 "docs/own.md": "Text", "docs/named.md": "---\nscope: o/project\n---\nText"}
        docs = self.report({"keep.txt": ""}, pages).partition("### Documentation")[2]
        self.assertIn("#### Scope `shared`\n\n- [`docs/shared.markdown`]", docs)
        self.assertIn("#### Scope `shared:o/project`\n\n- [`docs/team.MD`]", docs)
        self.assertEqual(docs.count("#### Scope `self`"), 1)

    def test_document_moves_scope_changes_and_deletions(self):
        body = self.render(PAGE, PAGE.replace("shared", "self"), previous="old.md", path="new.md")
        self.assertIn("#### Scope `shared` → Scope `self`", body)
        self.assertIn("/BASE/old.md) → [`new.md`]", body)
        self.assertIn("/HEAD/new.md)", body)
        self.assertNotIn("Secret prose", body)
        body = self.render(PAGE, None, path="old.md")
        self.assertIn("#### Scope `shared`\n\n- ~~[`old.md`]", body)
        self.assertIn("/BASE/old.md)~~", body)

    def test_document_path_and_invalid_header_cannot_inject_markdown(self):
        for header in ("scope: [broken", "scope: shared\nscope: self", "scope: '`](url)'", "scope: o/.."):
            body = self.render(None, f"---\n{header}\n---\nBody", path="a`](bad)\n# 1.md")
            self.assertIn("#### Invalid scope", body)
            self.assertIn("[`a′](bad) # 1.md`]", body)
            self.assertIn("/HEAD/a%60%5D%28bad%29%0A%23%201.md)", body)
            self.assertNotIn("\n# 1.md", body)

    def test_failure_of_yq_stops_the_report(self):
        folder = self.home / "bin"
        folder.mkdir()
        self.env["PATH"] = f"{folder}{os.pathsep}{self.env['PATH']}"
        self.commit({"keep.txt": ""})
        for path in ("docs/guide.md", PATH):
            self.commit({"keep.txt": ""})
            self.commit({"keep.txt": "", path: PAGE})
            for script, cause in {"echo 'unknown flag: --yaml' >&2; exit 1": "unknown flag", "kill -9 $$": "code -9"}.items():
                with self.subTest(script=script, path=path):
                    (folder / "yq").write_text(f"#!/bin/sh\n{script}\n")
                    (folder / "yq").chmod(0o755)
                    self.assertRegex(self.run_report("--base", "HEAD~1", status=1), f"program: yq.*mise[.]toml.*{cause}")
        for name in ("python3", "git", "env"):
            (folder / name).symlink_to(subprocess.check_output(["which", name], text=True).strip())
        (folder / "yq").unlink()
        self.env["PATH"] = str(folder)
        self.assertIn("Add yq to [tools] in mise.toml", self.run_report("--base", "HEAD~1", status=1))

    def test_assignments_are_data_even_on_rename(self):
        path = "engineering/presets.toml"
        self.assertIn("+ # New", self.render(None, "# New", path=path))
        self.assertIn("- Old", self.render("Old", None, path=path))
        body = self.render("same\n" * 9, "same\n" * 9, previous="engineering/platform-presets.toml", path=path)
        self.assertIn("- engineering/platform-presets.toml", body)
        self.assertIn("+ engineering/presets.toml", body)

    def test_changed_permissions_keep_both_sides(self):
        old = "## Choices\n- Keep\n- Replace\n## Other\nNothing\n"
        new = "## Choices\n- Keep\n- Change\n  this\n- Add\n## Other\nUnrelated\n"
        body = self.report({"AGENTS.md": old, CONFIG: 'decisions = ["AGENTS.md#Choices"]'}, {"AGENTS.md": new, CONFIG: ""})
        self.assertIn("Marker permissions changed.", body)
        self.assertIn("  - Keep\n- - Replace\n+ - Change\n+   this\n+ - Add", body)
        self.assertNotIn("Unrelated", body)

    def test_other_settings_are_not_marker_permissions(self):
        body = self.report({"keep.txt": ""}, {"keep.txt": "", CONFIG: 'platform = "team/platform"'})
        self.assertIn("Platform changed", body)
        self.assertNotIn("permissions changed", body)
        self.assertEqual(self.report({CONFIG: ""}, {CONFIG: 'groupAfter = 5\nsourceFiles = {maxLines = 420}'}), "")
        self.assertIn("The list of preset files changed.", self.report({CONFIG: ""}, {CONFIG: 'presets = ["a.toml"]'}))
        self.commit({CONFIG: 'presets = ["config/"]'})
        self.assertIn("presets must name files", self.run_report("--base", "HEAD~1", status=1))
