import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))

from mcl_sdk.application.compiler.page_compiler import (
    PageArtifactCache,
    PageArtifactCompiler,
    build_page_index,
    page_namespace_for,
)

MAIN_SOURCE = """
<view>
[div]
    {"class": "heading"}
    [text: "主界面"]
[div]
    {"class": "link_button"}
    [href: "/sub_pages/kb"]
    [text: "打开知识库"]
</view>
<style>
{"class":"heading"}
    font-size: 20px
</style>
<script>
state:
    selected_id: ""
</script>
"""

KB_SOURCE = """
<view>
[div]
    {"class": "heading"}
    [text: "知识库"]
</view>
<script>
state:
    node_id: ""
</script>
"""


class PageArtifactTests(unittest.TestCase):
    def setUp(self) -> None:
        self.compiler = PageArtifactCompiler()

    def test_page_artifact_carries_ir_style_and_state(self) -> None:
        artifact = self.compiler.compile_page(
            route="/",
            source=MAIN_SOURCE,
            contract_version="2.0.0",
        )
        self.assertEqual(artifact.route, "/")
        self.assertEqual(artifact.source_path, "main.mcl")
        self.assertTrue(artifact.ir)
        self.assertTrue(artifact.page_namespace.startswith("mcl-page-main-"))
        self.assertIn("font-size: 20px", artifact.style_text)
        self.assertEqual(artifact.initial_state.get("selected_id"), "")
        self.assertEqual(artifact.diagnostics, [])

    def test_artifacts_are_cached_by_route_and_source_hash(self) -> None:
        first = self.compiler.compile_page(route="/sub_pages/kb", source=KB_SOURCE, contract_version="2.0.0")
        second = self.compiler.compile_page(route="/sub_pages/kb", source=KB_SOURCE, contract_version="2.0.0")
        self.assertIs(first, second)
        self.assertEqual(self.compiler.cache.stats()["hits"], 1)
        changed = self.compiler.compile_page(
            route="/sub_pages/kb",
            source=KB_SOURCE.replace("知识库", "知识库 V2"),
            contract_version="2.0.0",
        )
        self.assertNotEqual(changed.source_hash, first.source_hash)
        self.assertNotEqual(changed.page_namespace, first.page_namespace)

    def test_page_namespace_is_per_page(self) -> None:
        main = page_namespace_for("/", "2.0.0", "abc")
        kb = page_namespace_for("/sub_pages/kb", "2.0.0", "abc")
        self.assertNotEqual(main, kb)
        self.assertTrue(kb.startswith("mcl-page-sub_pages-kb-"))

    def test_cache_is_bounded(self) -> None:
        cache = PageArtifactCache(max_entries=2)
        compiler = PageArtifactCompiler(cache=cache)
        for index in range(4):
            compiler.compile_page(route=f"/p{index}", source=KB_SOURCE, contract_version="2.0.0")
        self.assertEqual(cache.stats()["entries"], 2)

    def test_page_index_from_sources(self) -> None:
        index = build_page_index(
            {"main.mcl": MAIN_SOURCE, "sub_pages/kb.mcl": KB_SOURCE},
            extra_paths=["assets/icon.mcl"],
        )
        self.assertEqual(index.routes(), ["/", "/sub_pages/kb"])
        self.assertEqual(index.pages["/sub_pages/kb"].title, "知识库")


if __name__ == "__main__":
    unittest.main()
