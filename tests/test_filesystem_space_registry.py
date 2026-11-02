from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from mcl_sdk.host.filesystem import (
    FileSpaceRegistry,
    FileSpaceSourceStore,
    SourceEditError,
    apply_source_edit,
    parse_space_md,
)
from mcl_sdk.host.space import SpaceSelectionError


class FileSpaceRegistryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        alpha = self.root / "alpha"
        alpha.mkdir()
        (alpha / "SPACE.md").write_text(
            '---\nname: "Alpha"\ndescription: "First space"\n---\n\n# Alpha\n',
            encoding="utf-8",
        )
        beta = self.root / "beta"
        beta.mkdir()
        (beta / "SPACE.md").write_text("---\nname: Beta\n---\n", encoding="utf-8")
        (self.root / "Bad Name").mkdir()
        (self.root / "file.txt").write_text("ignored", encoding="utf-8")

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_lists_only_valid_directories(self) -> None:
        registry = FileSpaceRegistry(self.root)
        spaces = registry.list_spaces()
        self.assertEqual([space.path for space in spaces], ["alpha", "beta"])
        self.assertEqual(spaces[0].name, "Alpha")
        self.assertEqual(spaces[0].description, "First space")
        self.assertEqual(spaces[1].name, "Beta")

    def test_selection_resolves_by_path(self) -> None:
        registry = FileSpaceRegistry(self.root)
        self.assertEqual(registry.get("alpha").path, "alpha")
        with self.assertRaises(SpaceSelectionError):
            registry.get("missing")

    def test_registry_exposes_bound_selection(self) -> None:
        registry = FileSpaceRegistry(self.root)
        selection = registry.selection()
        self.assertEqual(selection.paths, ("alpha", "beta"))

    def test_parse_space_md_without_frontmatter(self) -> None:
        manifest = parse_space_md("# Just a body\n")
        self.assertEqual(manifest.name, "")
        self.assertIn("Just a body", manifest.body)


class SourceEditingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        space_root = self.root / "alpha"
        space_root.mkdir()
        (space_root / "SPACE.md").write_text("---\nname: Alpha\n---\n", encoding="utf-8")
        (space_root / "main.mcl").write_text("<view>\n</view>\n", encoding="utf-8")
        self.registry = FileSpaceRegistry(self.root)
        self.store = FileSpaceSourceStore(self.registry)
        self.space = self.registry.get("alpha")

    def tearDown(self) -> None:
        self.temp.cleanup()

    def test_read_and_write_source(self) -> None:
        self.assertIn("<view>", self.store.read_source(self.space))
        self.store.write_source(self.space, "<view>\n  [text]\n</view>\n")
        self.assertIn("[text]", self.store.read_source(self.space))

    def test_replace_requires_unique_match(self) -> None:
        self.store.write_source(self.space, "a\na\n")
        with self.assertRaises(SourceEditError) as raised:
            self.store.apply_edit(self.space, edit_type="replace", exist_content="a", input_content="b")
        self.assertEqual(raised.exception.code, "MULTIPLE_MATCHES")
        result = self.store.apply_edit(
            self.space, edit_type="replace", exist_content="a", input_content="b", replace_all=True
        )
        self.assertEqual(result.content, "b\nb\n")

    def test_insert_after_requires_anchor(self) -> None:
        self.store.write_source(self.space, "<view>\n</view>\n")
        result = self.store.apply_edit(
            self.space, edit_type="insert_after", exist_content="<view>", input_content="  [text]"
        )
        self.assertIn("<view>\n  [text]", result.content)

    def test_missing_anchor_is_structured(self) -> None:
        with self.assertRaises(SourceEditError) as raised:
            self.store.apply_edit(self.space, edit_type="replace", exist_content="nope", input_content="x")
        self.assertEqual(raised.exception.code, "NO_MATCH_FOUND")

    def test_write_mode_replaces_the_file(self) -> None:
        result = self.store.apply_edit(self.space, edit_type="write", input_content="<view />\n")
        self.assertEqual(result.content, "<view />\n")

    def test_path_traversal_is_rejected(self) -> None:
        with self.assertRaises(Exception):
            self.store.read_source(self.space, "../outside.txt")

    def test_list_sources(self) -> None:
        self.assertEqual(self.store.list_sources(self.space), ["SPACE.md", "main.mcl"])

    def test_apply_source_edit_invalid_type(self) -> None:
        with self.assertRaises(SourceEditError) as raised:
            apply_source_edit("a", edit_type="nope")
        self.assertEqual(raised.exception.code, "INVALID_EDIT_TYPE")


if __name__ == "__main__":
    unittest.main()
