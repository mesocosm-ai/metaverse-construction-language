import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))

from mcl_sdk.application.compiler.orchestrator import CompileOrchestrator, CompileRequest
from mcl_sdk.domain.contract.schema import LanguageType


class ChartStyleDeliveryTests(unittest.TestCase):
    """验证 chart 样式（container_styles + chart_styles）与“用户已定义样式”标记被合入浏览器端 IR。"""

    def setUp(self) -> None:
        self.orchestrator = CompileOrchestrator()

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

    def _find_by_component(self, node: dict, name: str):
        if node.get("component_name") == name:
            return node
        for child in node.get("children") or []:
            found = self._find_by_component(child, name)
            if found is not None:
                return found
        return None

    def test_chart_ir_node_carries_container_and_chart_styles(self) -> None:
        source = """
<view>
[chart]{
    "id": "market_kline_chart",
    "type": "candlestick",
    "data": {
        "labels": ["2026-06-01", "2026-06-02"],
        "candles": [
            {"open_price": 101.0, "close_price": 105.0, "lowest_price": 99.0, "highest_price": 108.0},
            {"open_price": 105.0, "close_price": 103.0, "lowest_price": 102.0, "highest_price": 109.0}
        ],
        "volumes": [1200, 1500]
    }
}
</view>
<style>
{"id":"market_kline_chart"}
    height: 360px
    min-height: 360px
    chart-candlestick-up-color: #ef232a
    chart-candlestick-down-color: #14b143
</style>
<script>
def init:
    @flow:
        pass
</script>
""".strip()

        snapshot = self._compile(source)
        ir = snapshot.ir_node.model_dump(mode="json")
        chart = self._find_by_component(ir, "chart")

        self.assertIsNotNone(chart)
        # 容器样式（内联 node.styles）
        self.assertEqual(chart.get("styles", {}).get("height"), "360px")
        self.assertEqual(chart.get("styles", {}).get("min-height"), "360px")
        # chart-* 样式（extensions.chart.chart_styles）
        ext = (chart.get("extensions") or {}).get("chart") or {}
        self.assertEqual(ext.get("chart_type"), "candlestick")
        self.assertEqual(ext.get("chart_styles", {}).get("chart-candlestick-up-color"), "#ef232a")
        self.assertEqual(ext.get("chart_styles", {}).get("chart-candlestick-down-color"), "#14b143")

    def test_styled_nodes_are_marked_and_unstyled_are_not(self) -> None:
        source = """
<view>
[button]{"id":"primary_tab","class":"tab-active","text":"标的详情"}
[text]{"id":"plain_text","text":"无样式文本"}
[chart]{
    "id": "share_chart",
    "type": "pie",
    "data": {"labels": ["A", "B"], "series": [30, 70]}
}
</view>
<style>
[button]
    padding: 6px 14px
{"id":"share_chart"}
    height: 240px
    chart-legend-show: true
</style>
<script>
def init:
    @flow:
        pass
</script>
""".strip()

        snapshot = self._compile(source)
        styled = set(snapshot.render_artifacts.style.styled_node_ids)
        ir = snapshot.ir_node.model_dump(mode="json")

        button = self._find_by_component(ir, "button")
        chart = self._find_by_component(ir, "chart")
        text = self._find_by_component(ir, "text")

        self.assertIsNotNone(button)
        self.assertIsNotNone(chart)
        self.assertIsNotNone(text)

        self.assertIn(button["node_id"], styled)
        self.assertIn(chart["node_id"], styled)
        self.assertNotIn(text["node_id"], styled)

        self.assertEqual(button.get("attributes", {}).get("data-mcl-user-styled"), "true")
        self.assertEqual(chart.get("attributes", {}).get("data-mcl-user-styled"), "true")
        self.assertIsNone(text.get("attributes", {}).get("data-mcl-user-styled"))


if __name__ == "__main__":
    unittest.main()
