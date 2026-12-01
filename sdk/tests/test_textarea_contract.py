import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))

from mcl_sdk.application.compiler.orchestrator import CompileOrchestrator, CompileRequest
from mcl_sdk.domain.contract.schema import LanguageType
from mcl_sdk.domain.parser.registry import ComponentRegistry


class TextareaContractTests(unittest.TestCase):
    def test_input_is_the_canonical_builtin_single_line_component(self) -> None:
        metadata = ComponentRegistry.get_metadata("input")

        self.assertEqual(metadata["target_tag"], "input")
        self.assertIn("input", metadata["supported_events"])
        self.assertIn("mcl-input", metadata["default_css_classes"])

    def test_text_input_remains_compatible_but_emits_deprecation_warning(self) -> None:
        source = """
<view>
    [text_input]{"id": "legacy"}
</view>
<script>
state:
    value: ""
</script>
""".strip()
        snapshot = self._compile(source)

        self.assertTrue(
            any(item.code == "MCL-INPUT-DEPRECATED-001" for item in snapshot.diagnostics)
        )

    def test_textarea_is_a_builtin_input_component(self) -> None:
        metadata = ComponentRegistry.get_metadata("textarea")

        self.assertEqual(metadata["target_tag"], "textarea")
        self.assertIn("input", metadata["supported_events"])
        self.assertIn("mcl-textarea", metadata["default_css_classes"])

    def test_compiler_emits_native_textarea_view_ir(self) -> None:
        source = """
<view>
    [textarea]
        {
            "id": "body",
            "rows": 8,
            "wrap": "soft",
            "value": "$self.content"
        }
</view>
<script>
state:
    content: ""
</script>
""".strip()
        snapshot = self._compile(source)

        self.assertIsNotNone(snapshot.render_artifacts)
        textarea = self._find_view_node(snapshot.render_artifacts.view_ir_root, "body")
        self.assertIsNotNone(textarea)
        self.assertEqual(textarea.component_name, "textarea")
        self.assertEqual(textarea.target_html_tag, "textarea")
        self.assertEqual(textarea.static_attributes["rows"], 8)
        self.assertEqual(textarea.static_attributes["wrap"], "soft")
        self.assertIn("mcl-textarea", textarea.default_css_classes)

    def test_compiler_emits_native_input_view_ir(self) -> None:
        source = """
<view>
    [input]{"id": "keyword", "value": "$self.keyword"}
</view>
<script>
state:
    keyword: ""
</script>
""".strip()
        snapshot = self._compile(source)
        input_node = self._find_view_node(snapshot.render_artifacts.view_ir_root, "keyword")

        self.assertIsNotNone(input_node)
        self.assertEqual(input_node.component_name, "input")
        self.assertEqual(input_node.target_html_tag, "input")
        self.assertEqual(input_node.static_attributes["type"], "text")
        self.assertIn("mcl-input", input_node.default_css_classes)

    def _compile(self, source: str):
        return CompileOrchestrator().compile(
            CompileRequest(
                source_code=source,
                language_type=LanguageType.MCL,
                contract_version="2.0.0",
                profile_name="strict",
                target="browser",
            )
        )

    def _find_view_node(self, node, target_id: str):
        if node.static_attributes.get("id") == target_id:
            return node
        for child in node.children:
            found = self._find_view_node(child, target_id)
            if found is not None:
                return found
        return None


if __name__ == "__main__":
    unittest.main()
