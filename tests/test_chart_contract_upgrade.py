import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(__file__))))

from mcl_sdk.application.compiler.orchestrator import CompileOrchestrator, CompileRequest
from mcl_sdk.domain.contract.schema import LanguageType


class ChartContractUpgradeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.orchestrator = CompileOrchestrator()

    def test_compile_category_series_chart_with_style_binding(self) -> None:
        source = """
<view>
[chart]{
    "id": "monthly_sales_chart",
    "type": "bar",
    "title": "月度经营数据",
    "data": {
        "labels": "$month_labels",
        "series": [
            {
                "series_name": "销售额",
                "values": "$sales_values"
            },
            {
                "series_name": "利润额",
                "values": "$profit_values"
            }
        ]
    }
}
</view>
<style>
{"id":"monthly_sales_chart"}
    height: 320px
    chart-legend-show: true
    chart-color-palette: ["#1677ff", "#52c41a"]
</style>
<script>
state:
    month_labels(List): ["1月", "2月"]
    sales_values(List): [100, 120]
    profit_values(List): [20, 24]

def init:
    @flow:
        pass
</script>
""".strip()
        snapshot = self._compile(source)

        self.assertIsNotNone(snapshot.render_artifacts)
        chart_components = snapshot.render_artifacts.chart_components
        self.assertEqual(len(chart_components), 1)
        self.assertEqual(chart_components[0]["contract_type"], "类目序列契约")
        self.assertTrue(chart_components[0]["is_valid"])
        self.assertEqual(chart_components[0]["container_styles"]["height"], "320px")
        self.assertEqual(chart_components[0]["chart_styles"]["chart-legend-show"], True)
        self.assertEqual(
            chart_components[0]["chart_styles"]["chart-color-palette"],
            ["#1677ff", "#52c41a"],
        )

    def test_compile_rejects_pie_numeric_list_contract(self) -> None:
        source = """
<view>
[chart]{
    "id": "share_chart",
    "type": "pie",
    "data": "$share_values"
}
</view>
<style>
{"id":"share_chart"}
    height: 240px
</style>
<script>
state:
    share_values(List): [30, 70]

def init:
    @flow:
        pass
</script>
""".strip()
        snapshot = self._compile(source)

        codes = [item.code for item in snapshot.diagnostics]
        self.assertIn("MCL-CHART-DATA-PIE-001", codes)

    def test_compile_accepts_kline_contract(self) -> None:
        source = """
<view>
[chart]{
    "id": "market_kline_chart",
    "type": "candlestick",
    "data": {
        "labels": "$trade_dates",
        "candles": "$candles",
        "volumes": "$volumes"
    }
}
</view>
<style>
{"id":"market_kline_chart"}
    height: 360px
    chart-candlestick-up-color: #ef232a
    chart-candlestick-down-color: #14b143
</style>
<script>
state:
    trade_dates(List): ["2026-06-01", "2026-06-02"]
    candles(List): [
        {
            "open_price": 101.0,
            "close_price": 105.0,
            "lowest_price": 99.0,
            "highest_price": 108.0
        },
        {
            "open_price": 105.0,
            "close_price": 103.0,
            "lowest_price": 102.0,
            "highest_price": 109.0
        }
    ]
    volumes(List): [1200, 1500]

def init:
    @flow:
        pass
</script>
""".strip()
        snapshot = self._compile(source)

        self.assertIsNotNone(snapshot.render_artifacts)
        chart_components = snapshot.render_artifacts.chart_components
        self.assertEqual(chart_components[0]["contract_type"], "K线数据契约")
        self.assertTrue(chart_components[0]["is_valid"])
        self.assertEqual(chart_components[0]["chart_styles"]["chart-candlestick-up-color"], "#ef232a")
        self.assertEqual(chart_components[0]["chart_styles"]["chart-candlestick-down-color"], "#14b143")

    def test_compile_rejects_kline_missing_required_price_field(self) -> None:
        source = """
<view>
[chart]{
    "id": "market_kline_chart",
    "type": "candlestick",
    "data": {
        "labels": ["2026-06-01"],
        "candles": [
            {
                "open_price": 101.0,
                "close_price": 105.0,
                "lowest_price": 99.0
            }
        ]
    }
}
</view>
<script>
def init:
    @flow:
        pass
</script>
""".strip()
        snapshot = self._compile(source)

        codes = [item.code for item in snapshot.diagnostics]
        self.assertIn("MCL-CHART-KLINE-007", codes)

    def test_compile_warns_for_kline_alias_fields(self) -> None:
        source = """
<view>
[chart]{
    "id": "market_kline_chart",
    "type": "candlestick",
    "data": {
        "labels": ["2026-06-01"],
        "candles": [
            {
                "open": 101.0,
                "close": 105.0,
                "low": 99.0,
                "high": 108.0
            }
        ]
    }
}
</view>
<script>
def init:
    @flow:
        pass
</script>
""".strip()
        snapshot = self._compile(source)

        alias_diags = [item for item in snapshot.diagnostics if item.code == "MCL-CHART-KLINE-ALIAS-001"]
        self.assertTrue(alias_diags)
        self.assertTrue(all(item.severity.value == "Warning" for item in alias_diags))

    def test_compile_blocks_chart_style_on_non_chart_component(self) -> None:
        source = """
<view>
[text]{
    "id": "title_text",
    "text": "标题"
}
</view>
<style>
{"id":"title_text"}
    chart-legend-show: true
</style>
<script>
def init:
    @flow:
        pass
</script>
""".strip()
        snapshot = self._compile(source)

        codes = [item.code for item in snapshot.diagnostics]
        self.assertIn("MCL-CHART-STYLE-001", codes)

    def _compile(self, source: str):
        request = CompileRequest(
            source_code=source,
            language_type=LanguageType.MCL,
            contract_version="v2",
            profile_name="default",
            target="default",
        )
        return self.orchestrator.compile(request)


if __name__ == "__main__":
    unittest.main()
