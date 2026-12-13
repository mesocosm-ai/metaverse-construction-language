import unittest

from mcl_sdk.application.compiler.orchestrator import CompileOrchestrator, CompileRequest
from mcl_sdk.domain.contract.schema import LanguageType


class SvgStyleResolutionTests(unittest.TestCase):
    def test_svg_content_defined_by_json_id_is_bound_to_the_component(self) -> None:
        source = """
<view>
    [svg]
        {"id":"status_icon","class":"icon"}
</view>
<style>
{"id":"status_icon"}
    width: 24px
    height: 24px
    color: #22c55e
    content: <svg viewBox="0 0 24 24"><path d="M5 12l4 4L19 6"/></svg>
</style>
<script>
</script>
""".strip()

        snapshot = CompileOrchestrator().compile(
            CompileRequest(
                source_code=source,
                language_type=LanguageType.MCL,
                contract_version="2.0.0",
                profile_name="strict",
                target="browser",
            )
        )

        svg = self._find_svg(snapshot.ir_node.model_dump(mode="json"))
        self.assertIsNotNone(svg)
        self.assertEqual(svg["attributes"]["id"], "status_icon")
        self.assertEqual(svg["svgContent"], '<svg viewBox="0 0 24 24"><path d="M5 12l4 4L19 6"/></svg>')
        self.assertNotEqual(svg.get("fallback"), True)
        self.assertNotIn("content: <svg", snapshot.render_artifacts.style.css_text)

    def test_svg_content_defined_by_json_class_is_bound_to_the_component(self) -> None:
        source = """
<view>
    [svg]
        {"class":"icon-folder-plus"}
</view>
<style>
{"class":"icon-folder-plus"}
    width: 24px
    height: 24px
    color: #22c55e
    content: <svg viewBox="0 0 24 24"><path d="M5 12l4 4L19 6"/></svg>
</style>
<script>
</script>
""".strip()

        snapshot = CompileOrchestrator().compile(
            CompileRequest(
                source_code=source,
                language_type=LanguageType.MCL,
                contract_version="2.0.0",
                profile_name="strict",
                target="browser",
            )
        )

        svg = self._find_svg(snapshot.ir_node.model_dump(mode="json"))
        self.assertIsNotNone(svg)
        self.assertEqual(svg["svgContent"], '<svg viewBox="0 0 24 24"><path d="M5 12l4 4L19 6"/></svg>')
        self.assertNotEqual(svg.get("fallback"), True)
        self.assertNotIn("content: <svg", snapshot.render_artifacts.style.css_text)

    def test_css_class_selector_is_supported_for_svg_content(self) -> None:
        source = """
<view>
    [svg]
        {"id":"status_icon","class":"icon"}
</view>
<style>
.icon
    content: <svg viewBox="0 0 1 1"><path d="M0 0"/></svg>
</style>
<script>
</script>
""".strip()

        snapshot = CompileOrchestrator().compile(
            CompileRequest(
                source_code=source,
                language_type=LanguageType.MCL,
                contract_version="2.0.0",
                profile_name="strict",
                target="browser",
            )
        )

        svg = self._find_svg(snapshot.ir_node.model_dump(mode="json"))
        self.assertEqual(svg["svgContent"], '<svg viewBox="0 0 1 1"><path d="M0 0"/></svg>')

    def test_component_selector_can_define_shared_svg_content(self) -> None:
        source = """
<view>
    [svg]
        {"id":"shared_icon"}
</view>
<style>
[svg]
    width: 16px
    content: <svg viewBox="0 0 1 1"><circle cx="0.5" cy="0.5" r="0.5"/></svg>
</style>
<script>
</script>
""".strip()

        snapshot = CompileOrchestrator().compile(
            CompileRequest(
                source_code=source,
                language_type=LanguageType.MCL,
                contract_version="2.0.0",
                profile_name="strict",
                target="browser",
            )
        )

        svg = self._find_svg(snapshot.ir_node.model_dump(mode="json"))
        self.assertEqual(svg["svgContent"], '<svg viewBox="0 0 1 1"><circle cx="0.5" cy="0.5" r="0.5"/></svg>')
        self.assertNotEqual(svg.get("fallback"), True)
        self.assertNotIn("content: <svg", snapshot.render_artifacts.style.css_text)

    def test_svg_click_event_reaches_the_render_ir(self) -> None:
        source = """
<view>
    [svg]
        {"class": "icon", "onClick": "open_detail"}
</view>
""".strip()

        snapshot = CompileOrchestrator().compile(
            CompileRequest(
                source_code=source,
                language_type=LanguageType.MCL,
                contract_version="2.2.0",
                profile_name="strict",
                target="browser",
                runtime_mode="compat",
            )
        )

        svg = self._find_svg(snapshot.ir_node.model_dump(mode="json"))
        self.assertIsNotNone(svg)
        self.assertEqual(svg.get("events"), {"onClick": "open_detail"})

    def _find_svg(self, node: dict):
        if node.get("component_name") == "svg":
            return node
        for child in node.get("children") or []:
            found = self._find_svg(child)
            if found is not None:
                return found
        return None


if __name__ == "__main__":
    unittest.main()
