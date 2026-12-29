"""Exercise the check of the markers against a real Git index."""

from checks_project import CONFIG, CROWN, SCALES, Project, toml


class Markers(Project):
    command = "check-markers"

    def test_index_and_default_paths(self):
        self.stage("docs/use.md", CROWN)
        self.stage("engineering/laws/db/queries.md", SCALES + "\ufe0f")
        self.run_check(0)
        for name in ("engineering/laws/db/queries.md", "engineering/docs/run.md", "docs/use.md"):
            self.stage(name, CROWN)
        self.run_check(0)
        self.stage("engineering/laws/db/queries.md", "clean")
        self.stage("src/notes.md", CROWN)
        self.stage("docs/use.md", SCALES)
        self.stage("other file.py", "\n" + SCALES).write_text("unstaged fix")
        errors = self.run_check(1)
        for location in ["src/notes.md:1", "use.md:1", "other file.py:2"]:
            self.assertIn(location, errors)

    def test_law_directory_does_not_grant_markers_to_guides(self):
        for name in ("README.md", "nested/AGENTS.md"):
            self.stage("engineering/laws/" + name, SCALES)
        errors = self.run_check(1)
        self.assertIn("README.md:1", errors)
        self.assertIn("nested/AGENTS.md:1", errors)

    def test_scoped_exception_and_removal(self):
        self.stage(CONFIG, toml({"decisions": ["AGENTS.md#Owner decisions"]}))
        decision = "### " + CROWN + " Owner decisions\n"
        self.stage("AGENTS.md", decision + "#### Details\n" + decision)
        self.run_check(0)
        self.stage("AGENTS.md", decision + "### Other\n" + CROWN)
        self.assertIn("AGENTS.md:3", self.run_check(1))
        self.stage("AGENTS.md", decision)
        self.stage(CONFIG, "")
        self.assertIn("AGENTS.md:1", self.run_check(1))
        self.stage(CONFIG, "decisions = 1")
        self.assertIn(CONFIG, self.run_check(1))

    def test_code_example_does_not_grant_marker_permission(self):
        self.stage(CONFIG, toml({"decisions": ["AGENTS.md#Choices"]}))
        self.stage("AGENTS.md", f"```md\n## Choices\n```\n{CROWN} Outside")
        self.assertIn("AGENTS.md:4", self.run_check(1))


    def test_settings_of_other_tools_stay_out_of_the_way(self):
        self.stage(CONFIG, toml({"platform": "team/platform", "record": {"appliedCommit": "1" * 40}}))
        self.run_check(0)
        for paths in ("docs/", ["/docs/"], ["../docs/"], [""], ["docs/#Heading"]):
            with self.subTest(paths=paths):
                self.stage(CONFIG, toml({"laws": paths}))
                self.assertIn(CONFIG, self.run_check(1))
