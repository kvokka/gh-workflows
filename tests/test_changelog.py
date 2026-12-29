"""Exercise the check of the changelog against a real Git index."""

from checks_project import Project


class Changelog(Project):
    command = "check-changelog"

    def setUp(self):
        super().setUp()
        self.config = self.root / ".engineering-principles.toml"
        self.config.write_text("changelog = true")
        self.log = self.root / "CHANGELOG.md"
        self.history = self.root / "engineering/changelog_history"
        self.history.mkdir(parents=True)
        self.archive = self.history / "41.md"
        self.current = "## 42.0.0\n\n### Major Changes\n\n- Replace the old config.\n"
        self.link = "- [41.x](engineering/changelog_history/41.md)\n"

    def check(self, error=None, *, stage=True):
        if stage:
            self.git("add", "-A", "--", ".engineering-principles.toml", "CHANGELOG.md", "engineering")
        tree = self.git("write-tree")
        message = self.run_check(1 if error else 0)
        self.assertEqual(self.git("write-tree"), tree)
        if error:
            self.assertIn(error, message)

    def test_only_projects_that_ask_need_a_changelog(self):
        self.log.write_text("## Invalid\n")
        self.config.write_text("")
        self.check()
        self.config.write_text("changelog = true")
        self.check("release heading")
        self.config.write_text("changelog = false")
        self.check("release heading", stage=False)
        self.check()
        self.config.write_text('changelog = "false"')
        self.check("changelog must be true or false")

    def test_pending_notes_first_release_and_fenced_examples(self):
        for text in ("## Unreleased\n", "## v0.3.0\n\n- Fix.\n\n## 0.2.0\n\n- Add.\n",
                     "---\ntype: Changelog\n---\n# Changes\n\n## Unreleased\n\n"
                     + self.current + "\n```md\n## 1.0.0\n```\n"):
            self.log.write_text(text)
            self.check()

    def test_invalid_entries_remain_untouched(self):
        for text in ("# Empty\n", "## 2.0.0\n## 1.0.0\n", "## 2.0.0\n## 1.0\n",
                     "## 2.0.0\n## 3.0.0\n", "## 2.0.0\n## [1.0.0\n"):
            self.log.write_text(text)
            self.check("CHANGELOG.md")
            self.assertEqual(self.log.read_text(), text)
            self.assertFalse(list(self.history.iterdir()))

    def test_history_requires_matching_links_and_majors(self):
        self.archive.write_text("## [41.1.0] - 2026-12-19\n\n- Fix retries.\n")
        self.log.write_text(self.current)
        self.check("missing link")
        for links in (self.link * 2, self.link.replace("41.md", "40.md"), self.link.replace("41", "42")):
            self.log.write_text(self.current + "\n## Earlier releases\n\n" + links)
            self.check("link")
        self.log.write_text(self.current + "\n## Earlier releases\n\n" + self.link)
        self.check()
        self.archive.write_text("## 40.0.0\n")
        self.check(stage=False)
        self.check("41.md")
        self.archive.unlink()
        self.check("41.md")
        self.archive.symlink_to(self.log)
        self.check("regular file")
