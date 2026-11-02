from __future__ import annotations

import unittest

from mcl_sdk.host.space import (
    SpaceRef,
    SpaceSelection,
    SpaceSelectionError,
    render_space_catalog,
    resolve_space,
)


def space(path: str, space_id: str | None = None, name: str = "", description: str = "") -> SpaceRef:
    return SpaceRef(id=space_id or path, path=path, name=name, description=description)


class SpaceSelectionTests(unittest.TestCase):
    def test_zero_spaces_requires_a_space(self) -> None:
        with self.assertRaises(SpaceSelectionError) as raised:
            resolve_space(SpaceSelection(()), None)
        self.assertEqual(raised.exception.code, "SPACE_REQUIRED")
        self.assertEqual(raised.exception.available, ())

    def test_single_space_is_the_default(self) -> None:
        selection = SpaceSelection((space("alpha", name="Alpha"),))
        self.assertEqual(resolve_space(selection, None).path, "alpha")
        self.assertEqual(resolve_space(selection, " alpha ").path, "alpha")

    def test_multiple_spaces_require_an_explicit_selector(self) -> None:
        selection = SpaceSelection((space("alpha"), space("beta")))
        with self.assertRaises(SpaceSelectionError) as raised:
            resolve_space(selection, None)
        self.assertEqual(raised.exception.code, "SPACE_REQUIRED")
        self.assertEqual(raised.exception.available, ("alpha", "beta"))

    def test_explicit_path_and_id_are_supported(self) -> None:
        alpha = space("alpha", space_id="space-a")
        beta = space("beta", space_id="space-b")
        selection = SpaceSelection((alpha, beta))
        self.assertEqual(resolve_space(selection, "alpha"), alpha)
        self.assertEqual(resolve_space(selection, "space-b"), beta)

    def test_case_insensitive_matching_is_unique(self) -> None:
        selection = SpaceSelection((space("alpha"), space("beta")))
        self.assertEqual(resolve_space(selection, "ALPHA").path, "alpha")

    def test_case_insensitive_collision_is_ambiguous(self) -> None:
        # One Space's path matches another Space's id after case folding.
        first = space("alpha", space_id="one")
        second = space("gamma", space_id="ALPHA")
        selection = SpaceSelection((first, second))
        with self.assertRaises(SpaceSelectionError) as raised:
            resolve_space(selection, "Alpha")
        self.assertEqual(raised.exception.code, "SPACE_AMBIGUOUS")

    def test_unknown_selector_returns_available_paths(self) -> None:
        selection = SpaceSelection((space("alpha"), space("beta")))
        with self.assertRaises(SpaceSelectionError) as raised:
            resolve_space(selection, "gamma")
        self.assertEqual(raised.exception.code, "SPACE_NOT_FOUND")
        self.assertEqual(raised.exception.available, ("alpha", "beta"))

    def test_duplicate_paths_are_rejected(self) -> None:
        with self.assertRaises(SpaceSelectionError) as raised:
            SpaceSelection((space("alpha"), space("Alpha", space_id="other")))
        self.assertEqual(raised.exception.code, "SPACE_PATH_DUPLICATE")

    def test_duplicate_ids_are_rejected(self) -> None:
        with self.assertRaises(SpaceSelectionError) as raised:
            SpaceSelection((space("alpha", space_id="same"), space("beta", space_id="same")))
        self.assertEqual(raised.exception.code, "SPACE_ID_DUPLICATE")

    def test_catalog_lists_every_path(self) -> None:
        selection = SpaceSelection(
            (space("alpha", name="Alpha", description="First\nspace"), space("beta"))
        )
        catalog = render_space_catalog(selection)
        self.assertIn("<bound_spaces>", catalog)
        self.assertIn("- `alpha`: Alpha — First space", catalog)
        self.assertIn("- `beta`: beta", catalog)
        self.assertNotIn("<system-reminder>", catalog)

    def test_primary_is_the_first_space(self) -> None:
        selection = SpaceSelection((space("alpha"), space("beta")))
        self.assertEqual(selection.primary.path, "alpha")


if __name__ == "__main__":
    unittest.main()
