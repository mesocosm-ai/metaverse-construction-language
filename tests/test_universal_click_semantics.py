import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))

from mcl_sdk.application.compiler.orchestrator import CompileOrchestrator, CompileRequest
from mcl_sdk.domain.contract.schema import LanguageType


class UniversalClickSemanticsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.orchestrator = CompileOrchestrator()

    def test_clickable_universal_component_keeps_identity_and_gets_button_role(self) -> None:
        snapshot = self._compile(
            self._source(
                '[semantic_action]{"id":"run_action","class":"cta","text":"运行","onClick":"handle_click"}'
            )
        )

        ir_node = self._find_ir_by_id(snapshot.ir_node.model_dump(mode="json"), "run_action")
        self.assertIsNotNone(ir_node)
        self.assertEqual(ir_node["component_name"], "semantic_action")
        self.assertFalse(ir_node["isBuiltIn"])
        self.assertEqual(ir_node["render_role"], "button")
        self.assertEqual(ir_node["events"], {"onClick": "handle_click"})

        view_node = self._find_view_by_id(snapshot.render_artifacts.view_ir_root, "run_action")
        self.assertIsNotNone(view_node)
        self.assertEqual(view_node.component_name, "semantic_action")
        self.assertEqual(view_node.render_role, "button")
        self.assertEqual(view_node.target_html_tag, "button")
        self.assertEqual(view_node.static_attributes["type"], "button")
        self.assertIn("mcl-button", view_node.default_css_classes)
        self.assertEqual(view_node.event_definitions[0]["event_name"], "click")
        self.assertTrue(view_node.event_definitions[0]["supported"])
        self.assertIn('<button', snapshot.render_artifacts.structure.template_text)
        self.assertIn('type="button"', snapshot.render_artifacts.structure.template_text)

    def test_non_clickable_universal_components_remain_divs(self) -> None:
        declarations = {
            "no_event": '[semantic_panel]{"id":"no_event","text":"A"}',
            "change_only": '[semantic_panel]{"id":"change_only","text":"B","onChange":"handle_click"}',
            "empty_click": '[semantic_panel]{"id":"empty_click","text":"C","onClick":""}',
        }

        for component_id, declaration in declarations.items():
            with self.subTest(component_id=component_id):
                snapshot = self._compile(self._source(declaration))
                ir_node = self._find_ir_by_id(snapshot.ir_node.model_dump(mode="json"), component_id)
                view_node = self._find_view_by_id(snapshot.render_artifacts.view_ir_root, component_id)

                self.assertIsNone(ir_node.get("render_role"))
                self.assertFalse(ir_node["isBuiltIn"])
                self.assertIsNone(view_node.render_role)
                self.assertEqual(view_node.target_html_tag, "div")
                self.assertIn("mcl-universal", view_node.default_css_classes)

    def test_builtin_button_is_not_reclassified(self) -> None:
        snapshot = self._compile(
            self._source('[button]{"id":"native_button","text":"运行","onClick":"handle_click"}')
        )
        ir_node = self._find_ir_by_id(snapshot.ir_node.model_dump(mode="json"), "native_button")
        view_node = self._find_view_by_id(snapshot.render_artifacts.view_ir_root, "native_button")

        self.assertTrue(ir_node["isBuiltIn"])
        self.assertIsNone(ir_node.get("render_role"))
        self.assertEqual(view_node.component_name, "button")
        self.assertIsNone(view_node.render_role)
        self.assertEqual(view_node.target_html_tag, "button")

    def test_unquoted_event_call_is_preserved_as_an_event_expression(self) -> None:
        source = """
<view>
{each: self.contact_list as contact}
    [button]{
        "id": "view_mails_$contact.id",
        "text": "View Emails",
        "onClick": handle_view_contact_emails($contact.id)
    }
</view>
<script>
state:
    contact_list(List): []

def handle_view_contact_emails:
    @input:
        contact_id(String): "联系人 ID"
    @flow:
        return {"contact_id": contact_id}
</script>
""".strip()

        snapshot = self._compile(source)

        self.assertFalse(
            [item for item in snapshot.diagnostics if item.severity.value == "error"],
            snapshot.diagnostics,
        )
        ir_node = self._find_ir_by_id(
            snapshot.ir_node.model_dump(mode="json"),
            "view_mails_$contact.id",
        )
        self.assertIsNotNone(ir_node)
        self.assertEqual(
            ir_node["events"],
            {"onClick": "handle_view_contact_emails($contact.id)"},
        )

    def test_original_name_class_and_id_styles_disable_button_defaults(self) -> None:
        source = """
<view>
[name_action]{"id":"styled_by_name","text":"名称样式","onClick":"handle_click"}
[class_action]{"id":"styled_by_class","class":"custom-action","text":"类样式","onClick":"handle_click"}
[id_action]{"id":"styled_by_id","text":"ID样式","onClick":"handle_click"}
</view>
<style>
[name_action]
    color: #111111
{"class":"custom-action"}
    color: #222222
{"id":"styled_by_id"}
    color: #333333
</style>
<script>
def handle_click:
    @flow:
        pass
</script>
""".strip()

        snapshot = self._compile(source)
        ir = snapshot.ir_node.model_dump(mode="json")
        styled_ids = set(snapshot.render_artifacts.style.styled_node_ids)

        for component_id in ("styled_by_name", "styled_by_class", "styled_by_id"):
            with self.subTest(component_id=component_id):
                node = self._find_ir_by_id(ir, component_id)
                self.assertEqual(node["render_role"], "button")
                self.assertIn(node["node_id"], styled_ids)
                self.assertEqual(node["attributes"]["data-mcl-user-styled"], "true")

        css_text = snapshot.render_artifacts.style.css_text
        self.assertIn('[data-mcl-component="name_action"]', css_text)
        self.assertNotIn('[data-mcl-component="button"]', css_text)
        self.assertIn(".custom-action", css_text)
        self.assertIn("#styled_by_id", css_text)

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

    def _source(self, declaration: str) -> str:
        return f"""
<view>
{declaration}
</view>
<script>
def handle_click:
    @flow:
        pass
</script>
""".strip()

    def _find_ir_by_id(self, node: dict, target_id: str):
        if (node.get("attributes") or {}).get("id") == target_id:
            return node
        for child in node.get("children") or []:
            found = self._find_ir_by_id(child, target_id)
            if found is not None:
                return found
        return None

    def _find_view_by_id(self, node, target_id: str):
        if node.static_attributes.get("id") == target_id:
            return node
        for child in node.children:
            found = self._find_view_by_id(child, target_id)
            if found is not None:
                return found
        return None


if __name__ == "__main__":
    unittest.main()
