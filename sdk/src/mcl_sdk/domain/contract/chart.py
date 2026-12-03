from enum import Enum
from typing import Any, Dict, List, Optional, Set

from mcl_sdk.model import BaseModel, Field


SUPPORTED_CHART_TYPES = {"line", "bar", "area", "pie", "scatter", "radar", "candlestick"}
CHART_STYLE_PREFIX = "chart-"


class ChartContractType(str, Enum):
    SINGLE_SERIES_NUMERIC_LIST = "单序列数值列表"
    CATEGORY_SERIES = "类目序列契约"
    KLINE_SERIES = "K线数据契约"
    NATIVE_OPTION = "原生配置对象契约"
    UNKNOWN = "未知契约"


class ChartSelectorKind(str, Enum):
    COMPONENT = "组件名"
    CLASS = "类名"
    ID = "标识"


class ChartSeriesModel(BaseModel):
    series_name: Optional[str] = None
    values: List[Any] = Field(default_factory=list)


class ChartContractAnalysis(BaseModel):
    contract_type: ChartContractType
    is_valid: bool
    normalized_data: Dict[str, Any] = Field(default_factory=dict)
    diagnostics: List[Dict[str, Any]] = Field(default_factory=list)


class ChartStyleBinding(BaseModel):
    selector_source: str
    selector_kind: ChartSelectorKind
    priority: str
    order: int
    container_styles: Dict[str, Any] = Field(default_factory=dict)
    chart_styles: Dict[str, Any] = Field(default_factory=dict)
    target_node_ids: List[str] = Field(default_factory=list)


class ChartComponentArtifact(BaseModel):
    node_id: str
    component_id: Optional[str] = None
    component_class: Optional[str] = None
    chart_type: str = "line"
    title: Optional[str] = None
    empty_text: Optional[str] = None
    contract_type: ChartContractType = ChartContractType.UNKNOWN
    is_valid: bool = False
    normalized_data: Dict[str, Any] = Field(default_factory=dict)
    container_styles: Dict[str, Any] = Field(default_factory=dict)
    chart_styles: Dict[str, Any] = Field(default_factory=dict)
    data_binding_expression: Optional[str] = None


def is_chart_style_key(key: str) -> bool:
    return str(key).startswith(CHART_STYLE_PREFIX)


def parse_style_literal(value: Any) -> Any:
    text = str(value).strip()
    if not text:
        return ""
    if text in {"true", "false"}:
        return text == "true"
    if text.startswith("[") or text.startswith("{"):
        try:
            import json

            return json.loads(text)
        except Exception:
            return text
    if text.lstrip("-").isdigit():
        return int(text)
    try:
        return float(text)
    except ValueError:
        return text


def resolve_chart_data(value: Any, state_lookup: Dict[str, Any]) -> Any:
    if isinstance(value, list):
        return [resolve_chart_data(item, state_lookup) for item in value]
    if isinstance(value, dict):
        return {key: resolve_chart_data(item, state_lookup) for key, item in value.items()}
    if not isinstance(value, str):
        return value
    if not value.startswith("$"):
        return value
    return _resolve_path(state_lookup, value[1:].removeprefix("self."))


def analyze_chart_contract(
    chart_type: str,
    raw_data: Any,
    state_lookup: Dict[str, Any],
) -> ChartContractAnalysis:
    data = resolve_chart_data(raw_data, state_lookup)
    if chart_type == "candlestick" and isinstance(data, dict) and "labels" in data and "candles" in data:
        return _analyze_kline_series(data)
    if _is_native_option(data):
        return _native_option_analysis(data)
    if isinstance(data, list):
        return _analyze_numeric_list(chart_type, data)
    if isinstance(data, dict):
        return _analyze_category_series(chart_type, data)
    return ChartContractAnalysis(
        contract_type=ChartContractType.UNKNOWN,
        is_valid=False,
        diagnostics=[_diag("MCL-CHART-DATA-001", "图表数据必须为数组或对象。", "数据契约错误")],
    )


def merge_chart_style_bindings(
    chart_components: List[ChartComponentArtifact],
    style_bindings: List[ChartStyleBinding],
) -> List[ChartComponentArtifact]:
    priority_order = {"COMPONENT": 0, "CLASS": 1, "ID": 2}
    ordered = sorted(
        style_bindings,
        key=lambda item: (priority_order.get(item.priority, -1), item.order),
    )
    component_map = {item.node_id: item for item in chart_components}
    for binding in ordered:
        for node_id in binding.target_node_ids:
            component = component_map.get(node_id)
            if not component:
                continue
            component.container_styles.update(binding.container_styles)
            component.chart_styles.update(binding.chart_styles)
    return list(component_map.values())


def _analyze_numeric_list(chart_type: str, data: List[Any]) -> ChartContractAnalysis:
    if not _is_numeric_list(data):
        return ChartContractAnalysis(
            contract_type=ChartContractType.UNKNOWN,
            is_valid=False,
            diagnostics=[_diag("MCL-CHART-DATA-002", "单序列图表数据必须是数值列表。", "数据契约错误")],
        )
    if chart_type == "pie":
        return ChartContractAnalysis(
            contract_type=ChartContractType.SINGLE_SERIES_NUMERIC_LIST,
            is_valid=False,
            normalized_data={"series": data},
            diagnostics=[_diag("MCL-CHART-DATA-PIE-001", "饼图不允许直接绑定裸数值列表。", "数据契约错误")],
        )
    if chart_type == "candlestick":
        return ChartContractAnalysis(
            contract_type=ChartContractType.SINGLE_SERIES_NUMERIC_LIST,
            is_valid=False,
            normalized_data={"series": data},
            diagnostics=[_diag("MCL-CHART-DATA-KLINE-001", "K线图不允许直接绑定裸数值列表。", "数据契约错误")],
        )
    return ChartContractAnalysis(
        contract_type=ChartContractType.SINGLE_SERIES_NUMERIC_LIST,
        is_valid=True,
        normalized_data={"labels": [str(index + 1) for index in range(len(data))], "series": data},
    )


def _analyze_category_series(chart_type: str, data: Dict[str, Any]) -> ChartContractAnalysis:
    labels = data.get("labels")
    series = data.get("series")
    if chart_type == "candlestick":
        return ChartContractAnalysis(
            contract_type=ChartContractType.UNKNOWN,
            is_valid=False,
            diagnostics=[_diag("MCL-CHART-DATA-KLINE-002", "K线图必须使用 labels + candles 或原生配置对象。", "数据契约错误")],
        )
    if not isinstance(labels, list) or series is None:
        return _native_option_analysis(data)
    if not all(isinstance(label, (str, int, float)) for label in labels):
        return ChartContractAnalysis(
            contract_type=ChartContractType.CATEGORY_SERIES,
            is_valid=False,
            diagnostics=[_diag("MCL-CHART-DATA-003", "labels 必须为字符串或数字列表。", "数据契约错误")],
        )
    if isinstance(series, list) and _is_numeric_list(series):
        if len(labels) != len(series):
            return _length_mismatch_analysis()
        return ChartContractAnalysis(
            contract_type=ChartContractType.CATEGORY_SERIES,
            is_valid=True,
            normalized_data={"labels": labels, "series": [{"series_name": None, "values": series}]},
        )
    if isinstance(series, list):
        return _analyze_multi_series(labels, series)
    return ChartContractAnalysis(
        contract_type=ChartContractType.CATEGORY_SERIES,
        is_valid=False,
        diagnostics=[_diag("MCL-CHART-DATA-004", "series 必须为数值列表或序列对象列表。", "数据契约错误")],
    )


def _analyze_multi_series(labels: List[Any], series: List[Any]) -> ChartContractAnalysis:
    normalized_series = []
    diagnostics: List[Dict[str, Any]] = []
    for index, item in enumerate(series):
        if not isinstance(item, dict):
            diagnostics.append(_diag("MCL-CHART-DATA-005", "多序列必须使用对象列表。", "数据契约错误"))
            continue
        name = item.get("series_name")
        values = item.get("values")
        if not name:
            diagnostics.append(
                _diag(
                    "MCL-CHART-DATA-006",
                    f"第 {index + 1} 个序列缺少 series_name。",
                    "数据契约错误",
                )
            )
        if not _is_numeric_list(values):
            diagnostics.append(
                _diag("MCL-CHART-DATA-007", f"第 {index + 1} 个序列 values 必须为数值列表。", "数据契约错误")
            )
            continue
        if len(labels) != len(values):
            diagnostics.append(_diag("MCL-CHART-DATA-008", "labels 与 values 长度必须一致。", "长度不一致"))
        normalized_series.append({"series_name": name, "values": values})
    return ChartContractAnalysis(
        contract_type=ChartContractType.CATEGORY_SERIES,
        is_valid=not diagnostics,
        normalized_data={"labels": labels, "series": normalized_series},
        diagnostics=diagnostics,
    )


def _native_option_analysis(data: Dict[str, Any]) -> ChartContractAnalysis:
    diagnostics: List[Dict[str, Any]] = []
    if "series" in data and not data.get("series"):
        diagnostics.append(_diag("MCL-CHART-DATA-009", "原生配置对象中的 series 不能为空。", "数据契约错误"))
    return ChartContractAnalysis(
        contract_type=ChartContractType.NATIVE_OPTION,
        is_valid=not diagnostics,
        normalized_data={"option": data},
        diagnostics=diagnostics,
    )


def _analyze_kline_series(data: Dict[str, Any]) -> ChartContractAnalysis:
    labels = data.get("labels")
    candles = data.get("candles")
    volumes = data.get("volumes")
    if not isinstance(labels, list) or not all(isinstance(label, (str, int, float)) for label in labels):
        return ChartContractAnalysis(
            contract_type=ChartContractType.KLINE_SERIES,
            is_valid=False,
            diagnostics=[_diag("MCL-CHART-KLINE-001", "K线图 labels 必须为字符串或数字列表。", "数据契约错误")],
        )
    if not isinstance(candles, list):
        return ChartContractAnalysis(
            contract_type=ChartContractType.KLINE_SERIES,
            is_valid=False,
            diagnostics=[_diag("MCL-CHART-KLINE-002", "K线图 candles 必须为对象列表。", "数据契约错误")],
        )
    if len(labels) != len(candles):
        return ChartContractAnalysis(
            contract_type=ChartContractType.KLINE_SERIES,
            is_valid=False,
            diagnostics=[_diag("MCL-CHART-KLINE-003", "labels 与 candles 长度必须一致。", "长度不一致")],
        )
    if volumes is not None and (not _is_numeric_list(volumes) or len(volumes) != len(labels)):
        return ChartContractAnalysis(
            contract_type=ChartContractType.KLINE_SERIES,
            is_valid=False,
            diagnostics=[_diag("MCL-CHART-KLINE-004", "volumes 若存在则必须为与 labels 等长的数值列表。", "长度不一致")],
        )
    normalized_candles: List[Dict[str, float]] = []
    diagnostics: List[Dict[str, str]] = []
    for index, candle in enumerate(candles):
        normalized, issues = _normalize_candle(candle, index)
        diagnostics.extend(issues)
        if normalized is None:
            continue
        if normalized["lowest_price"] > normalized["highest_price"]:
            diagnostics.append(
                _diag(
                    "MCL-CHART-KLINE-005",
                    f"第 {index + 1} 条 K线最低价不能高于最高价。",
                    "数据契约错误",
                )
            )
        normalized_candles.append(normalized)
    return ChartContractAnalysis(
        contract_type=ChartContractType.KLINE_SERIES,
        is_valid=not any(item["severity"] == "Error" for item in diagnostics),
        normalized_data={
            "labels": labels,
            "candles": normalized_candles,
            "volumes": volumes or [],
        },
        diagnostics=diagnostics,
    )


def _length_mismatch_analysis() -> ChartContractAnalysis:
    return ChartContractAnalysis(
        contract_type=ChartContractType.CATEGORY_SERIES,
        is_valid=False,
        diagnostics=[_diag("MCL-CHART-DATA-010", "labels 与 series 长度必须一致。", "长度不一致")],
    )


def _is_numeric_list(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(item, (int, float)) for item in value)


def _is_native_option(value: Any) -> bool:
    if not isinstance(value, dict):
        return False
    if "labels" in value and "series" in value:
        return False
    if any(key in value for key in {"xAxis", "yAxis", "tooltip", "legend", "radar"}):
        return True
    series = value.get("series")
    return isinstance(series, list) and any(isinstance(item, dict) and "type" in item for item in series)


def _resolve_path(source: Dict[str, Any], path: str) -> Any:
    current: Any = source
    for part in path.split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
            continue
        return None
    return current


def _normalize_candle(
    candle: Any,
    index: int,
) -> tuple[Optional[Dict[str, float]], List[Dict[str, str]]]:
    diagnostics: List[Dict[str, str]] = []
    if not isinstance(candle, dict):
        diagnostics.append(
            _diag("MCL-CHART-KLINE-006", f"第 {index + 1} 条 K线数据必须为对象。", "数据契约错误")
        )
        return None, diagnostics
    field_map = {
        "open_price": ["open_price", "open"],
        "close_price": ["close_price", "close"],
        "lowest_price": ["lowest_price", "low"],
        "highest_price": ["highest_price", "high"],
    }
    normalized: Dict[str, float] = {}
    for target_field, aliases in field_map.items():
        selected_key = next((alias for alias in aliases if alias in candle), None)
        if not selected_key:
            diagnostics.append(
                _diag(
                    "MCL-CHART-KLINE-007",
                    f"第 {index + 1} 条 K线缺少 {target_field}。",
                    "K线字段缺失",
                )
            )
            continue
        value = candle[selected_key]
        if not isinstance(value, (int, float)):
            diagnostics.append(
                _diag(
                    "MCL-CHART-KLINE-008",
                    f"第 {index + 1} 条 K线字段 {selected_key} 必须为数值。",
                    "数据契约错误",
                )
            )
            continue
        if selected_key != target_field:
            diagnostics.append(
                _diag(
                    "MCL-CHART-KLINE-ALIAS-001",
                    f"第 {index + 1} 条 K线使用了兼容别名字段 {selected_key}，请改为 {target_field}。",
                    "兼容提醒",
                    severity="Warning",
                )
            )
        normalized[target_field] = float(value)
    if any(item["severity"] == "Error" for item in diagnostics):
        return None, diagnostics
    return normalized, diagnostics


def _diag(code: str, message: str, category: str, severity: str = "Error") -> Dict[str, str]:
    return {"code": code, "message": message, "category": category, "severity": severity}


def collect_selector_targets(
    selector_kind: ChartSelectorKind,
    selector_value: str,
    component_index: Dict[str, Dict[str, Set[str]]],
) -> Set[str]:
    if selector_kind == ChartSelectorKind.COMPONENT:
        return set(component_index.get("component", {}).get(selector_value, set()))
    if selector_kind == ChartSelectorKind.CLASS:
        return set(component_index.get("class", {}).get(selector_value, set()))
    return set(component_index.get("id", {}).get(selector_value, set()))
