"""Check the sizes of laws and the moves of instructions in the report."""

from laws_project import CONFIG, CROWN, TWO_FOLDERS, LawsProject, law

PRESETS = """
[main]
required = ["base"]

[helper]
required = ["base", "extra"]
"""
MOVES = "### Instruction moves"


class LawSizes(LawsProject):
    def two(self, before, after):
        """Report on a repository whose settings list two folders of laws, one of them for every repository."""
        # One law of 1,000 characters keeps every group in use at both revisions.
        shared = {"config/presets.toml": PRESETS, "laws/all.md": law("x" * 1000, "base, extra", "shared"), CONFIG: TWO_FOLDERS}
        return self.report(shared | before, shared | after)

    def moves(self, before, after):
        return self.two(before, after).partition(MOVES)[2].partition("### Documentation")[0].partition("### Laws")[0]

    def test_repository_with_the_default_folder_alone(self):
        before = {"engineering/laws/a.md": law("four", "house"), "engineering/laws/README.md": "Index",
                  "laws/act.md": law("Not a law of the settings")}
        body = self.report(before, before | {"engineering/laws/a.md": law("fourteen", "house")})
        self.assertIn("This repository has no presets", body)
        self.assertEqual(self.rows(body, "house"), [["**4**", "**8**", "**+4**", "No preset of this repository"]])
        self.assertEqual(self.rows(body, "engineering/laws/a.md"), [["4", "8", "+4", ""]])
        self.assertNotIn("act.md", body)
        self.assertNotIn("`shared`", body)

    def test_two_folders_have_a_table_for_each_audience(self):
        before = {"engineering/laws/b.md": law("seventy")}
        body = self.two(before, {"engineering/laws/b.md": law("seven")})
        self.assertEqual(self.rows(body, "main"), [["1,000", "1,000", "0"], ["7", "5", "-2"]])
        self.assertLess(body.index("**Scope `shared`**"), body.index("**Scope `self`**"))
        self.assertIn("The sizes count only the laws and presets of this repository.", body)

    def test_preset_that_builds_on_one_from_elsewhere(self):
        before = {"engineering/laws/a.md": law("four", "house")}
        presets = '[reviewer]\nparent = "outside"\nrequired = ["house", "core"]\n[strict]\nparent = "reviewer"\n'
        body = self.report(before, before | {"engineering/presets.toml": presets})
        self.assertEqual(self.rows(body, "reviewer"), [["—", "4", "+4"]])
        self.assertEqual(self.rows(body, "strict"), [["—", "4", "+4"]])
        self.assertEqual(self.rows(body, "outside"), [])
        self.assertIn("Some presets build on one from elsewhere, so they load more than this: `reviewer` on `outside`, `strict` on `outside`.", body)
        self.assertIn("No law of this repository has the groups `core`, which its presets name.", body)

    def test_later_preset_file_extends_an_earlier_one(self):
        before = {"engineering/laws/a.md": law("four", "house", "shared:o/project"),
                  "engineering/platform-presets.toml": "[coder]\nrequired = []\n"}
        body = self.report(before, before | {"engineering/presets.toml": '[coder]\nmainAgent = ["house"]\n'})
        self.assertIn("**Scope `shared:o/project`**", body)
        self.assertEqual(self.rows(body, "coder"), [["0", "4", "+4"]])

    def test_text_change_counts_characters_without_the_header(self):
        before = {"laws/a.md": law("🧩 four", scope="shared"), "laws/b.md": law("seventy", "extra", "shared")}
        body = self.two(before, before | {"laws/a.md": law("🧩 four more", scope="shared")})
        self.assertEqual(self.rows(body, "main"), [["1,006", "1,011", "+5"]])
        self.assertEqual(self.rows(body, "helper"), [["1,013", "1,018", "+5"]])
        self.assertEqual(self.rows(body, "laws/a.md"), [["6", "11", "+5", ""]])
        self.assertEqual(self.rows(body, "extra"), [["**7**", "**7**", "**0**", "Loaded: `helper`"]])
        self.assertLess(body.index("### Law sizes"), body.index("### Laws"))

    def test_laws_for_specific_changes_have_their_own_section(self):
        before = {"engineering/laws/a.md": law("four", "", files="'*.tf'"),
                  "engineering/laws/b.md": law("seventy", "extra", files="'*.md'")}
        body = self.two(before, before | {"engineering/laws/a.md": law("fourteen", "", files="'*.tf'")})
        self.assertIn("| **For specific changes** | **4** | **8** | **+4** |  |", body)
        self.assertEqual(self.rows(body, "engineering/laws/b.md"), [["7", "7", "0", "other presets list it for specific changes"]])
        self.assertNotIn("invalid header", body)
        body = self.two(before, before | {"engineering/laws/a.md": law("four")})
        self.assertIn(["4", "—", "-4", "now in `base`"], self.rows(body, "engineering/laws/a.md"))
        self.assertIn(["—", "4", "+4", "was in For specific changes"], self.rows(body, "engineering/laws/a.md"))

    def test_new_and_removed_laws(self):
        # Git takes two similar files for a move.
        body = self.two({"engineering/laws/a.md": law("a" * 500)}, {"engineering/laws/nested/b.md": law("b\n" * 300)})
        self.assertEqual(self.rows(body, "engineering/laws/a.md"), [["500", "—", "-500", "removed"]])
        self.assertEqual(self.rows(body, "engineering/laws/nested/b.md"), [["—", "599", "+599", "new"]])
        self.assertIn("/blob/BASE/engineering/laws/a.md)", body)

    def test_group_change_and_move_keep_group_totals_additive(self):
        text = "Water the plants on Monday.\n" * 9
        before = {"engineering/laws/a.md": law(text), "engineering/laws/b.md": law("seventy")}
        size = f"{len(text) - 1}"
        body = self.two(before, {"engineering/laws/b.md": law("seventy"), "engineering/laws/c.md": law(text, "extra")})
        self.assertEqual(self.rows(body, "extra")[-1][:3], ["**—**", f"**{size}**", f"**+{size}**"])
        self.assertEqual(self.rows(body, "engineering/laws/a.md"), [[size, "—", f"-{size}", "now in `extra`"]])
        [(*change, note)] = self.rows(body, "engineering/laws/c.md")
        self.assertEqual(change, ["—", size, f"+{size}"])
        self.assertIn("was in `base`, moved from [`engineering/laws/a.md`]", note)

    def test_preset_change_without_a_law_change(self):
        laws = {"engineering/laws/a.md": law("four"), "engineering/laws/b.md": law("seventy", "extra")}
        new = PRESETS.replace('required = ["base"]', 'required = ["base", "extra"]').replace("[helper]", "[renamed]")
        body = self.report(laws | {"engineering/presets.toml": PRESETS}, laws | {"engineering/presets.toml": new})
        self.assertEqual(self.rows(body, "main"), [["4", "11", "+7"]])
        self.assertEqual(self.rows(body, "helper"), [["11", "—", "-11"]])
        self.assertEqual(self.rows(body, "renamed"), [["—", "11", "+11"]])
        self.assertIn("Loaded: `helper` → Loaded: `main`, `renamed`", body)
        self.assertIn("### Reading and check assignments", body)

    def test_new_law_folder_in_the_settings_compares_both_sides_alike(self):
        files = {"engineering/laws/a.md": law("four"), "rules/b.md": law("seventy"), "engineering/presets.toml": PRESETS}
        body = self.report(files, files | {CONFIG: 'laws = ["engineering/laws/", "rules/"]\n', "rules/b.md": law("seven")})
        self.assertIn("Marker permissions changed.", body)
        self.assertEqual(self.rows(body, "main"), [["11", "9", "-2"]])

    def test_broken_files_keep_the_other_sections(self):
        before = {"engineering/laws/a.md": law("four"), "engineering/laws/b.md": law("seventy", "extra"),
                  "engineering/presets.toml": PRESETS}
        for text in ("---\ntitle: [broken\n---\nBody", "No header", "---\ntype: Laws\n---\n", ""):
            with self.subTest(text=text):
                body = self.report(before, before | {"engineering/laws/a.md": text})
                self.assertEqual(self.rows(body, "main"), [["4", "0", "-4"]])
                self.assertIn("The sizes leave out law files", body)
                self.assertIn(["4", "—", "-4", "now in Invalid files"], self.rows(body, "engineering/laws/a.md"))
        for text in ("[broken", "main = 1", '[main]\nrequired = "base"', '[a]\nparent = "b"\n[b]\nparent = "a"', "x = " + "[" * 5000):
            with self.subTest(text=text[:20]):
                body = self.report(before, before | {"engineering/presets.toml": text})
                self.assertEqual(self.rows(body, "main"), [["4", "—", "—"]])
                self.assertIn("The preset settings after this change are invalid", body)
                self.assertIn("### Reading and check assignments", body)

    def test_no_table_without_law_changes(self):
        before = {"engineering/laws/a.md": law("four"), "engineering/laws/README.md": "Old", "app.py": "old"}
        self.assertEqual(self.report(before, before | {"app.py": "new"}), "")
        body = self.report(before, before | {"engineering/laws/README.md": "New"})
        self.assertIn("engineering/laws/README.md", body)
        self.assertNotIn("### Law sizes", body)

    def test_long_diffs_and_many_files_leave_the_tables_whole(self):
        before = {"engineering/laws/a.md": law("four"), "engineering/presets.toml": PRESETS}
        body = self.report(before, before | {"engineering/laws/a.md": law("X\n" * 65000)})
        self.assertEqual(self.rows(body, "main"), [["4", "129,999", "+129,995"]])
        self.assertTrue(body.endswith("[See the remaining changes](https://example.org/o/project/compare/BASE...HEAD)\n"))
        self.assertLessEqual(len(self.run_report("--base", self.base)), 60000)
        body = self.report(before, before | {f"engineering/laws/{'long-' * 20}{n}.md": law("four") for n in range(100)})
        self.assertEqual(self.rows(body, "main"), [["4", "404", "+400"]])
        self.assertIn("The remaining rows don't fit in this report.\n\n</details>", body)

    def test_untrusted_path_stays_inside_one_table_cell(self):
        before = {"engineering/laws/a.md": law("four")}
        body = self.report(before, before | {"engineering/laws/x`](bad) | 9\n# 1.md": law("seven")})
        self.assertIn("| [`engineering/laws/x′](bad) ¦ 9 # 1.md`](https://example.org/o/project/blob/HEAD/"
                      "engineering/laws/x%60%5D%28bad%29%20%7C%209%0A%23%201.md) | — | 5 | +5 | new |", body)

    def test_rule_moves_from_a_law_to_repository_instructions(self):
        path = "engineering/laws/kitchen.md"
        rule = "Keep the spare cups beside the [kettle](../../kettle.md)."
        before = {path: law("Wash the plates.\n" + rule, files="'**/*.md'"),
                  "AGENTS.md": "## Kitchen\n- Dry the plates. Close the window."}
        after = {path: before[path].replace(rule, ""),
                 "AGENTS.md": "## Kitchen\n- Dry the plates. Keep the spare\n  cups beside the `kettle`. Close the window."}
        moves = self.moves(before, after)
        self.assertIn("Possible wider audience", moves)
        self.assertIn(f"/blob/BASE/{path}#L11", moves)
        self.assertIn("/blob/HEAD/AGENTS.md#L2", moves)
        for text in ("Scope `self`", "`base`", "`**/*.md`"):
            self.assertIn(text, moves)
        self.assertNotIn("Close the window", moves)

    def test_matches_across_folders_and_back_from_nested_instructions(self):
        before = {"engineering/laws/garden.md": law("Water the old apple trees.", "", files="'logs/**'"),
                  "src/AGENTS.md": "1. Закрывай калитку вечером."}
        after = {"laws/trees.md": law(f"{CROWN} **Water** the old\napple trees.\n\nЗакрывай калитку вечером.", "extra", "shared")}
        moves = self.moves(before, after)
        for text in ("/blob/BASE/engineering/laws/garden.md#L10", "/blob/BASE/src/AGENTS.md#L1", "/blob/HEAD/laws/trees.md#L10",
                     "/blob/HEAD/laws/trees.md#L13", "Scope `shared`", "`extra`", "Possible wider audience"):
            self.assertIn(text, moves)

    def test_copies_rewrapping_examples_and_ordinary_pages_do_not_move_rules(self):
        rule = "Keep a spare key."
        self.assertEqual(self.moves(
            {"laws/a.md": law(rule + "\n\n~~~md\nCheck the lock.\n~~~\n## Read this first"),
             "docs/how.md": "Open the gate.", "AGENTS.md": "Keep the old door."},
            {"laws/a.md": law("Keep a\nspare **key**."), "laws/b.md": law("Keep the new door. Open the gate."),
             "AGENTS.md": rule + " Check the lock. Read this first."}), "")
        self.assertEqual(self.moves({"laws/a.md": law(rule)}, {"laws/b.md": law(rule)}), "")

    def test_move_to_a_group_loaded_by_more_presets(self):
        text = "Keep the gate open.\nFeed both cats."
        a, b = {"laws/one.md": law(text, "extra")}, {"laws/two.md": law(text) + "\nMore.\n" * 40}
        forward = self.moves(a, b)
        for expected in ("Possible wider audience", "Added at startup: `main`", "2 sentences"):
            self.assertIn(expected, forward)
        self.assertNotIn("Possible wider audience", self.moves(b, a))

    def test_ambiguous_sources_do_not_invent_a_move(self):
        text = "Keep this rule."
        self.assertEqual(self.moves({"laws/a.md": law(text), "laws/b.md": law(text)}, {"AGENTS.md": text}), "")
