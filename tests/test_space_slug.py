from __future__ import annotations

import unittest

from mcl_sdk.host.space import (
    SpaceSelectionError,
    allocate_space_path,
    slugify_space_path,
    validate_space_path,
)


class SpacePathTests(unittest.TestCase):
    def test_validate_normalizes_case(self) -> None:
        self.assertEqual(validate_space_path("Stock-Monitor"), "stock-monitor")

    def test_validate_rejects_traversal_and_separators(self) -> None:
        for value in ("../alpha", "a/b", "a\\b", ".", "..", "", "alpha.."):
            with self.subTest(value=value), self.assertRaises(SpaceSelectionError):
                validate_space_path(value)

    def test_validate_rejects_reserved_names(self) -> None:
        with self.assertRaises(SpaceSelectionError):
            validate_space_path("con")

    def test_validate_caps_length(self) -> None:
        with self.assertRaises(SpaceSelectionError):
            validate_space_path("a" * 65)

    def test_slugify_readable_name(self) -> None:
        self.assertEqual(slugify_space_path("Stock Monitor!"), "stock-monitor")
        self.assertEqual(slugify_space_path("  A  B  "), "a-b")

    def test_slugify_non_ascii_falls_back(self) -> None:
        self.assertEqual(slugify_space_path("股票监控"), "space")

    def test_slugify_reserved_name_is_prefixed(self) -> None:
        self.assertEqual(slugify_space_path("CON"), "space-con")

    def test_slugify_truncates(self) -> None:
        value = slugify_space_path("a" * 100)
        self.assertLessEqual(len(value), 48)
        self.assertTrue(value.startswith("a"))

    def test_allocate_adds_suffix_on_conflict(self) -> None:
        taken = {"stock-monitor", "stock-monitor-2"}
        self.assertEqual(allocate_space_path("Stock Monitor", lambda value: value in taken), "stock-monitor-3")

    def test_allocate_returns_base_when_free(self) -> None:
        self.assertEqual(allocate_space_path("Stock Monitor", lambda value: False), "stock-monitor")


if __name__ == "__main__":
    unittest.main()
