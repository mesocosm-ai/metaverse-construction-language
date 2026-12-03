import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))

from mcl_sdk.domain.contract.pages import (
    ENTRY_ROUTE,
    PageRouteError,
    derive_page_index,
    is_external_href,
    is_internal_href,
    join_route_query,
    normalize_route,
    resolve_navigation_target,
    route_for_source_path,
    source_path_for_route,
    split_route,
)


class PageRouteTests(unittest.TestCase):
    def test_entry_and_sub_pages_map_to_paths(self) -> None:
        self.assertEqual(route_for_source_path("main.mcl"), "/")
        self.assertEqual(route_for_source_path("sub_pages/kb.mcl"), "/sub_pages/kb")
        self.assertEqual(route_for_source_path("sub_pages/kb/detail.mcl"), "/sub_pages/kb/detail")
        self.assertEqual(route_for_source_path("reports/monthly.mcl"), "/reports/monthly")

    def test_source_path_round_trip(self) -> None:
        for path in ("main.mcl", "sub_pages/kb.mcl", "sub_pages/kb/detail.mcl", "settings.mcl"):
            self.assertEqual(source_path_for_route(route_for_source_path(path)), path)

    def test_route_validation_rejects_unsafe_paths(self) -> None:
        for route in ("sub_pages/kb", "/sub_pages/../kb", "/a//b", "/a/b/", "/main", "/a/<b>"):
            with self.assertRaises(PageRouteError):
                normalize_route(route)
        with self.assertRaises(PageRouteError):
            normalize_route("/" + "/".join(["a"] * 9))

    def test_relative_navigation_uses_route_directory(self) -> None:
        self.assertEqual(resolve_navigation_target("/sub_pages/kb", "./detail"), "/sub_pages/detail")
        self.assertEqual(resolve_navigation_target("/sub_pages/kb/detail", "./edit"), "/sub_pages/kb/edit")
        self.assertEqual(resolve_navigation_target("/sub_pages/kb", "../list"), "/list")
        self.assertEqual(resolve_navigation_target("/sub_pages/kb", "/"), "/")
        self.assertEqual(resolve_navigation_target("/a/b", "./c?x=1"), "/a/c?x=1")
        with self.assertRaises(PageRouteError):
            resolve_navigation_target("/", "../escape")

    def test_external_links_are_not_routes(self) -> None:
        self.assertTrue(is_external_href("https://example.com"))
        self.assertTrue(is_external_href("mailto:a@b.c"))
        self.assertTrue(is_external_href("//cdn/x.png"))
        self.assertFalse(is_external_href("/sub_pages/kb"))
        self.assertTrue(is_internal_href("/sub_pages/kb"))
        self.assertFalse(is_internal_href("https://example.com"))

    def test_query_string_helpers(self) -> None:
        self.assertEqual(split_route("/a/b?x=1&y=2"), ("/a/b", {"x": "1", "y": "2"}))
        self.assertEqual(join_route_query("/a/b", {"id": "n1"}), "/a/b?id=n1")
        self.assertEqual(join_route_query("/a/b", {}), "/a/b")


class PageIndexTests(unittest.TestCase):
    def test_index_is_derived_and_ordered(self) -> None:
        index = derive_page_index(
            [
                "main.mcl",
                "main.mcs",
                "SPACE.md",
                "sub_pages/kb.mcl",
                "sub_pages/kb/detail.mcl",
                "reports/monthly.mcl",
                "settings.mcl",
            ],
            route_sources={
                "main.mcl": "<view>\n[class: heading]\n    [text: \"主界面\"]\n",
                "sub_pages/kb.mcl": "<view>\n[class: heading]\n    [text: \"知识库\"]\n",
            },
        )
        self.assertEqual(index.routes(), ["/", "/reports/monthly", "/settings", "/sub_pages/kb", "/sub_pages/kb/detail"])
        self.assertEqual(index.entry, ENTRY_ROUTE)
        self.assertTrue(index.pages["/"].is_entry)
        self.assertEqual(index.pages["/sub_pages/kb"].title, "知识库")
        self.assertEqual(index.diagnostics, [])

    def test_reserved_directories_do_not_route(self) -> None:
        index = derive_page_index(
            [
                "main.mcl",
                "assets/icon.mcl",
                "skills/demo/main.mcl",
                "tests/fixture.mcl",
            ]
        )
        self.assertEqual(index.routes(), ["/"])
        self.assertEqual(
            sorted(item["code"] for item in index.diagnostics),
            ["PAGE_IN_RESERVED_DIR", "PAGE_IN_RESERVED_DIR", "PAGE_IN_RESERVED_DIR"],
        )

    def test_case_conflict_is_reported(self) -> None:
        index = derive_page_index(["main.mcl", "sub_pages/Kb.mcl", "sub_pages/kb.mcl"])
        self.assertIn("/sub_pages/Kb", index.pages)
        self.assertEqual(
            [item["code"] for item in index.diagnostics],
            ["ROUTE_CONFLICT"],
        )


if __name__ == "__main__":
    unittest.main()


class NavigationLinkTests(unittest.TestCase):
    def test_literal_links_are_resolved_against_the_route_directory(self) -> None:
        from mcl_sdk.domain.contract.pages import (
            literal_navigation_targets,
            navigation_link_diagnostics,
        )

        source = """
<view>
[a]
    {
        "href": "/sub_pages/kb/detail",
        "text": "ok"
    }
[b]
    {
        "href": "/sub_pages/missing",
        "text": "stale"
    }
[c]
    {
        "href": "https://example.com/docs",
        "text": "external"
    }
[d]
    {
        "href": "$node.href",
        "text": "dynamic"
    }
</view>
<script>
def go:
    @flow:
        self.navigate("./detail", {"id": "1"})
        self.navigate("/nope")
        self.replace("/")
</script>
"""
        targets = literal_navigation_targets(source)
        self.assertIn("/sub_pages/kb/detail", targets)
        self.assertIn("./detail", targets)
        self.assertNotIn("https://example.com/docs", targets)
        self.assertNotIn("$node.href", targets)

        diagnostics = navigation_link_diagnostics(
            source,
            current_route="/sub_pages/kb",
            routes=["/", "/sub_pages/kb", "/sub_pages/kb/detail"],
        )
        codes = [item["code"] for item in diagnostics]
        self.assertEqual(
            codes,
            ["PAGE_LINK_TARGET_NOT_FOUND"] * 3,
        )
        self.assertEqual(
            [item["target"] for item in diagnostics],
            ["./detail", "/nope", "/sub_pages/missing"],
        )
        self.assertTrue(all(item["severity"] == "warning" for item in diagnostics))

    def test_links_that_resolve_are_silent(self) -> None:
        from mcl_sdk.domain.contract.pages import navigation_link_diagnostics

        source = '<view>\n[a]\n    {\n        "href": "/settings"\n    }\n</view>\n'
        self.assertEqual(
            navigation_link_diagnostics(source, current_route="/", routes=["/", "/settings"]),
            [],
        )
