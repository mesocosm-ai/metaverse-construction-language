import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))

from mcl_sdk.application.compiler.orchestrator import CompileOrchestrator, CompileRequest
from mcl_sdk.domain.contract.schema import LanguageType


class StyleSelectorPriorityRegressionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.orchestrator = CompileOrchestrator()

    def test_selector_styles_are_not_lowered_into_inline_ir_styles(self) -> None:
        source = """
<view>
    [button]{"id":"primary_tab","class":"tab-active","text":"标的详情"}
</view>
<style>
[button]
    padding: 6px 14px
    background-color: #ffffff

{"class":"tab-active"}
    color: #2563EB

{"id":"primary_tab"}
    border-bottom: 2px solid #2563EB

{"class":"tab-active"}:hover
    color: #1D4ED8
</style>
<script>
def init:
    @flow:
        pass
</script>
""".strip()

        snapshot = self._compile(source)

        self.assertIsNotNone(snapshot.ir_node)
        button_node = self._find_node_by_id(snapshot.ir_node.model_dump(mode="json"), "primary_tab")
        self.assertIsNotNone(button_node)
        self.assertEqual(button_node.get("styles", {}), {})

        self.assertIsNotNone(snapshot.render_artifacts)
        css_text = snapshot.render_artifacts.style.css_text
        self.assertIn('[data-mcl-component="button"]', css_text)
        self.assertIn(".tab-active", css_text)
        self.assertIn("#primary_tab", css_text)
        self.assertIn(".tab-active:hover", css_text)

    def _compile(self, source: str):
        return self.orchestrator.compile(
            CompileRequest(
                source_code=source,
                language_type=LanguageType.MCL,
                contract_version="2.0.0",
                profile_name="strict",
                target="browser",
            )
        )

    def _find_node_by_id(self, node: dict, target_id: str):
        attrs = node.get("attributes") or {}
        if attrs.get("id") == target_id:
            return node
        for child in node.get("children") or []:
            found = self._find_node_by_id(child, target_id)
            if found is not None:
                return found
        return None


if __name__ == "__main__":
    unittest.main()
