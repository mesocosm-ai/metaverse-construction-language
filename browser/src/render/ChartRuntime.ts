export interface ChartSpec {
  type?: string;
  data?: any;
  title?: string;
  emptyText?: string;
  styles?: Record<string, any>;
  meta?: Record<string, any>;
}

export interface ChartRenderModel {
  option: Record<string, any> | null;
  contractType: string;
  state: "Ideal" | "Empty" | "Partial" | "Error";
  diagnostics: string[];
  emptyText: string;
}

type ChartAnalysis = {
  contractType: string;
  option: Record<string, any> | null;
  diagnostics: string[];
  empty: boolean;
  valid: boolean;
};

const SUPPORTED_TYPES = new Set(["line", "bar", "area", "pie", "scatter", "radar", "candlestick"]);

export function buildChartRenderModel(spec: ChartSpec): ChartRenderModel {
  const chartType = String(spec.type || "line").toLowerCase();
  const emptyText = spec.emptyText || "暂无图表数据";
  if (!SUPPORTED_TYPES.has(chartType)) {
    return makeErrorModel(emptyText, [`不支持的图表类型: ${chartType}`]);
  }
  const analysis = analyzeChartData(chartType, spec.data);
  if (!analysis.valid || !analysis.option) {
    return makeErrorModel(emptyText, analysis.diagnostics);
  }
  if (analysis.empty) {
    return {
      option: null,
      contractType: analysis.contractType,
      state: "Empty",
      diagnostics: analysis.diagnostics,
      emptyText,
    };
  }
  const styleResult = applyChartStyles(analysis.option, spec.styles || {}, spec.title);
  return {
    option: styleResult.option,
    contractType: analysis.contractType,
    state: styleResult.diagnostics.length ? "Partial" : "Ideal",
    diagnostics: [...analysis.diagnostics, ...styleResult.diagnostics],
    emptyText,
  };
}

function analyzeChartData(chartType: string, chartData: any): ChartAnalysis {
  if (isNativeOption(chartData)) {
    return {
      contractType: "原生配置对象契约",
      option: chartData,
      diagnostics: Array.isArray(chartData.series) && chartData.series.length === 0 ? ["原生配置对象的 series 不能为空。"] : [],
      empty: !Array.isArray(chartData.series) || chartData.series.length === 0,
      valid: Array.isArray(chartData.series) ? chartData.series.length > 0 : true,
    };
  }
  if (Array.isArray(chartData)) {
    return analyzeNumericList(chartType, chartData);
  }
  if (chartData && typeof chartData === "object") {
    if (chartType === "candlestick") {
      return analyzeKlineSeries(chartData);
    }
    return analyzeCategorySeries(chartType, chartData);
  }
  return {
    contractType: "未知契约",
    option: null,
    diagnostics: ["图表数据必须为数组或对象。"],
    empty: false,
    valid: false,
  };
}

function analyzeNumericList(chartType: string, chartData: any[]): ChartAnalysis {
  if (!chartData.every((item) => typeof item === "number")) {
    return invalidAnalysis("单序列图表数据必须是数值列表。");
  }
  if (chartType === "pie") {
    return invalidAnalysis("饼图不允许直接绑定裸数值列表。", "单序列数值列表");
  }
  if (chartType === "candlestick") {
    return invalidAnalysis("K线图不允许直接绑定裸数值列表。", "单序列数值列表");
  }
  if (chartType === "scatter" || chartType === "radar") {
    return invalidAnalysis(`${chartType} 推荐使用原生配置对象契约。`, "单序列数值列表");
  }
  return {
    contractType: "单序列数值列表",
    option: buildCartesianOption(chartType, chartData.map((_, index) => String(index + 1)), [
      { series_name: null, values: chartData },
    ]),
    diagnostics: [],
    empty: chartData.length === 0,
    valid: true,
  };
}

function analyzeCategorySeries(chartType: string, chartData: Record<string, any>): ChartAnalysis {
  const labels = chartData.labels;
  const series = chartData.series;
  if (!Array.isArray(labels) || series === undefined) {
    return invalidAnalysis("类目序列契约必须同时包含 labels 和 series。");
  }
  if (chartType === "scatter" || chartType === "radar") {
    return invalidAnalysis(`${chartType} 推荐使用原生配置对象契约。`, "类目序列契约");
  }
  if (Array.isArray(series) && series.every((item) => typeof item === "number")) {
    if (labels.length !== series.length) {
      return invalidAnalysis("labels 与 series 长度必须一致。", "类目序列契约");
    }
    return {
      contractType: "类目序列契约",
      option: chartType === "pie"
        ? buildPieOption(labels, series)
        : buildCartesianOption(chartType, labels, [{ series_name: null, values: series }]),
      diagnostics: [],
      empty: labels.length === 0 || series.length === 0,
      valid: true,
    };
  }
  if (!Array.isArray(series)) {
    return invalidAnalysis("series 必须为数值列表或序列对象列表。", "类目序列契约");
  }
  const diagnostics: string[] = [];
  const normalizedSeries = series
    .filter((item) => item && typeof item === "object")
    .map((item, index) => {
      if (!item.series_name) {
        diagnostics.push(`第 ${index + 1} 个序列缺少 series_name。`);
      }
      if (!Array.isArray(item.values) || !item.values.every((value: any) => typeof value === "number")) {
        diagnostics.push(`第 ${index + 1} 个序列 values 必须为数值列表。`);
      }
      if (Array.isArray(item.values) && item.values.length !== labels.length) {
        diagnostics.push("labels 与 values 长度必须一致。");
      }
      return item;
    });
  if (diagnostics.length) {
    return invalidAnalysis(diagnostics[0], "类目序列契约");
  }
  return {
    contractType: "类目序列契约",
    option: buildCartesianOption(chartType, labels, normalizedSeries),
    diagnostics: [],
    empty: labels.length === 0 || normalizedSeries.length === 0,
    valid: true,
  };
}

function analyzeKlineSeries(chartData: Record<string, any>): ChartAnalysis {
  const labels = chartData.labels;
  const candles = chartData.candles;
  const volumes = chartData.volumes;
  if (!Array.isArray(labels) || !labels.every((item) => typeof item === "string" || typeof item === "number")) {
    return invalidAnalysis("K线图 labels 必须为字符串或数字列表。", "K线数据契约");
  }
  if (!Array.isArray(candles)) {
    return invalidAnalysis("K线图 candles 必须为对象列表。", "K线数据契约");
  }
  if (labels.length !== candles.length) {
    return invalidAnalysis("labels 与 candles 长度必须一致。", "K线数据契约");
  }
  if (volumes !== undefined) {
    if (!Array.isArray(volumes) || !volumes.every((item) => typeof item === "number") || volumes.length !== labels.length) {
      return invalidAnalysis("volumes 若存在则必须为与 labels 等长的数值列表。", "K线数据契约");
    }
  }
  const diagnostics: string[] = [];
  const normalizedCandles = candles
    .map((candle, index) => normalizeCandle(candle, index, diagnostics))
    .filter((item): item is [number, number, number, number] => Array.isArray(item));
  if (diagnostics.some((item) => !item.startsWith("Warning:"))) {
    return {
      contractType: "K线数据契约",
      option: null,
      diagnostics,
      empty: false,
      valid: false,
    };
  }
  return {
    contractType: "K线数据契约",
    option: buildCandlestickOption(labels, normalizedCandles, volumes),
    diagnostics,
    empty: labels.length === 0 || normalizedCandles.length === 0,
    valid: true,
  };
}

function buildCartesianOption(
  type: string,
  labels: Array<string | number>,
  seriesList: Array<{ series_name?: string | null; values: Array<number> }>
): Record<string, any> {
  const echartsType = type === "area" ? "line" : type;
  return {
    tooltip: { trigger: "axis" },
    xAxis: { type: "category", data: labels },
    yAxis: { type: "value" },
    series: seriesList.map((item) => ({
      name: item.series_name || undefined,
      type: echartsType,
      data: item.values,
      smooth: type === "line" || type === "area",
      areaStyle: type === "area" ? {} : undefined,
    })),
  };
}

function buildPieOption(labels: Array<string | number>, series: number[]): Record<string, any> {
  return {
    tooltip: { trigger: "item" },
    series: [
      {
        type: "pie",
        radius: "60%",
        data: labels.map((label, index) => ({ name: String(label), value: series[index] ?? 0 })),
      },
    ],
  };
}

function buildCandlestickOption(
  labels: Array<string | number>,
  candles: Array<[number, number, number, number]>,
  volumes?: number[],
): Record<string, any> {
  if (Array.isArray(volumes) && volumes.length > 0) {
    return {
      animation: false,
      tooltip: { trigger: "axis" },
      axisPointer: { link: [{ xAxisIndex: [0, 1] }] },
      grid: [
        { left: "10%", right: "8%", top: 48, height: "55%" },
        { left: "10%", right: "8%", top: "75%", height: "14%" },
      ],
      xAxis: [
        { type: "category", data: labels, scale: true, boundaryGap: false, axisLine: { onZero: false } },
        { type: "category", gridIndex: 1, data: labels, scale: true, boundaryGap: false, axisLine: { onZero: false } },
      ],
      yAxis: [
        { scale: true },
        { gridIndex: 1, scale: true },
      ],
      series: [
        { type: "candlestick", data: candles },
        { type: "bar", xAxisIndex: 1, yAxisIndex: 1, data: volumes },
      ],
    };
  }
  return {
    animation: false,
    tooltip: { trigger: "axis" },
    xAxis: { type: "category", data: labels, scale: true, boundaryGap: false, axisLine: { onZero: false } },
    yAxis: { scale: true },
    series: [{ type: "candlestick", data: candles }],
  };
}

function applyChartStyles(
  option: Record<string, any>,
  styles: Record<string, any>,
  title?: string,
): { option: Record<string, any>; diagnostics: string[] } {
  const nextOption = deepClone(option);
  const diagnostics: string[] = [];
  if (title) {
    nextOption.title = nextOption.title || {};
    assignIfMissing(nextOption.title, "text", title);
  }
  for (const [key, value] of Object.entries(styles)) {
    switch (key) {
      case "chart-background-color":
        assignIfMissing(nextOption, "backgroundColor", expectString(value, key, diagnostics));
        break;
      case "chart-color-palette":
        assignIfMissing(nextOption, "color", expectStringArray(value, key, diagnostics));
        break;
      case "chart-title-color":
        ensureObject(nextOption, "title");
        ensureObject(nextOption.title, "textStyle");
        assignIfMissing(nextOption.title.textStyle, "color", expectString(value, key, diagnostics));
        break;
      case "chart-title-font-size":
        ensureObject(nextOption, "title");
        ensureObject(nextOption.title, "textStyle");
        assignIfMissing(nextOption.title.textStyle, "fontSize", expectPrimitive(value, key, diagnostics));
        break;
      case "chart-title-font-weight":
        ensureObject(nextOption, "title");
        ensureObject(nextOption.title, "textStyle");
        assignIfMissing(nextOption.title.textStyle, "fontWeight", expectPrimitive(value, key, diagnostics));
        break;
      case "chart-title-align":
        ensureObject(nextOption, "title");
        assignIfMissing(nextOption.title, "left", expectAlign(value, key, diagnostics));
        break;
      case "chart-legend-show":
        ensureObject(nextOption, "legend");
        assignIfMissing(nextOption.legend, "show", expectBoolean(value, key, diagnostics));
        break;
      case "chart-legend-position":
        ensureObject(nextOption, "legend");
        applyLegendPosition(nextOption.legend, value, key, diagnostics);
        break;
      case "chart-grid-top":
      case "chart-grid-right":
      case "chart-grid-bottom":
      case "chart-grid-left":
        ensureObject(nextOption, "grid");
        assignIfMissing(nextOption.grid, key.replace("chart-grid-", ""), expectPrimitive(value, key, diagnostics));
        break;
      case "chart-axis-label-color":
        applyAxisStyle(nextOption, "axisLabel", "color", value, key, diagnostics);
        break;
      case "chart-axis-line-color":
        applyAxisStyle(nextOption, "axisLine", "lineStyle.color", value, key, diagnostics);
        break;
      case "chart-split-line-color":
        applyAxisStyle(nextOption, "splitLine", "lineStyle.color", value, key, diagnostics);
        break;
      case "chart-y-axis-label-formatter":
        applyYAxisLabelFormatter(nextOption, value, key, diagnostics);
        break;
      case "chart-tooltip-trigger":
        ensureObject(nextOption, "tooltip");
        applyTooltipTrigger(nextOption.tooltip, value, key, diagnostics);
        break;
      case "chart-tooltip-background-color":
        ensureObject(nextOption, "tooltip");
        assignIfMissing(nextOption.tooltip, "backgroundColor", expectString(value, key, diagnostics));
        break;
      case "chart-tooltip-text-color":
        ensureObject(nextOption, "tooltip");
        ensureObject(nextOption.tooltip, "textStyle");
        assignIfMissing(nextOption.tooltip.textStyle, "color", expectString(value, key, diagnostics));
        break;
      case "chart-line-width":
        applySeriesPatch(nextOption, ["line"], (series) => assignNested(series, "lineStyle.width", expectPrimitive(value, key, diagnostics)));
        break;
      case "chart-line-smooth":
        applySeriesPatch(nextOption, ["line"], (series) => assignIfMissing(series, "smooth", expectBoolean(value, key, diagnostics)));
        break;
      case "chart-bar-border-radius":
        applySeriesPatch(nextOption, ["bar"], (series) => assignNested(series, "itemStyle.borderRadius", expectPrimitive(value, key, diagnostics)));
        break;
      case "chart-pie-radius":
        applySeriesPatch(nextOption, ["pie"], (series) => assignIfMissing(series, "radius", expectPrimitive(value, key, diagnostics)));
        break;
      case "chart-candlestick-up-color":
        applySeriesPatch(nextOption, ["candlestick"], (series) => {
          assignNested(series, "itemStyle.color", expectString(value, key, diagnostics));
          assignNested(series, "itemStyle.borderColor", expectString(value, key, diagnostics));
        });
        break;
      case "chart-candlestick-down-color":
        applySeriesPatch(nextOption, ["candlestick"], (series) => {
          assignNested(series, "itemStyle.color0", expectString(value, key, diagnostics));
          assignNested(series, "itemStyle.borderColor0", expectString(value, key, diagnostics));
        });
        break;
      default:
        break;
    }
  }
  return { option: nextOption, diagnostics: diagnostics.filter(Boolean) };
}

function applyAxisStyle(
  option: Record<string, any>,
  section: string,
  fieldPath: string,
  value: any,
  key: string,
  diagnostics: string[],
): void {
  for (const axisName of ["xAxis", "yAxis"]) {
    const axisValue = option[axisName];
    const axisList = Array.isArray(axisValue) ? axisValue : axisValue ? [axisValue] : [];
    axisList.forEach((axis) => {
      ensureObject(axis, section);
      assignNested(axis[section], fieldPath, expectString(value, key, diagnostics));
    });
  }
}

function applyYAxisLabelFormatter(
  option: Record<string, any>,
  value: any,
  key: string,
  diagnostics: string[],
): void {
  const formatter = expectString(value, key, diagnostics);
  if (!formatter) {
    return;
  }
  const yAxis = option.yAxis;
  const axisList = Array.isArray(yAxis) ? yAxis : yAxis ? [yAxis] : [];
  axisList.forEach((axis) => {
    ensureObject(axis, "axisLabel");
    assignIfMissing(axis.axisLabel, "formatter", formatter);
  });
}

function applySeriesPatch(
  option: Record<string, any>,
  seriesTypes: string[],
  patch: (series: Record<string, any>) => void,
): void {
  const seriesList = Array.isArray(option.series) ? option.series : [];
  seriesList
    .filter((series) => !series.type || seriesTypes.includes(series.type))
    .forEach((series) => patch(series));
}

function applyLegendPosition(
  legend: Record<string, any>,
  value: any,
  key: string,
  diagnostics: string[],
): void {
  const position = expectString(value, key, diagnostics);
  if (!position) {
    return;
  }
  if (position === "top" || position === "bottom") {
    assignIfMissing(legend, position, 0);
    return;
  }
  assignIfMissing(legend, position, 0);
}

function applyTooltipTrigger(
  tooltip: Record<string, any>,
  value: any,
  key: string,
  diagnostics: string[],
): void {
  const trigger = expectString(value, key, diagnostics);
  if (!trigger) {
    return;
  }
  if (trigger === "none") {
    assignIfMissing(tooltip, "show", false);
    return;
  }
  assignIfMissing(tooltip, "trigger", trigger);
}

function expectString(value: any, key: string, diagnostics: string[]): string | undefined {
  if (typeof value === "string") {
    return value;
  }
  diagnostics.push(`${key} 必须为字符串。`);
  return undefined;
}

function expectStringArray(value: any, key: string, diagnostics: string[]): string[] | undefined {
  if (Array.isArray(value) && value.every((item) => typeof item === "string")) {
    return value;
  }
  diagnostics.push(`${key} 必须为字符串数组。`);
  return undefined;
}

function expectBoolean(value: any, key: string, diagnostics: string[]): boolean | undefined {
  if (typeof value === "boolean") {
    return value;
  }
  diagnostics.push(`${key} 必须为布尔值。`);
  return undefined;
}

function expectPrimitive(value: any, key: string, diagnostics: string[]): string | number | string[] | undefined {
  if (typeof value === "string" || typeof value === "number") {
    return value;
  }
  if (Array.isArray(value) && value.every((item) => typeof item === "string")) {
    return value;
  }
  diagnostics.push(`${key} 的值类型不合法。`);
  return undefined;
}

function expectAlign(value: any, key: string, diagnostics: string[]): string | undefined {
  const align = expectString(value, key, diagnostics);
  if (!align) {
    return undefined;
  }
  return align === "center" ? "center" : align === "right" ? "right" : "left";
}

function assignIfMissing(target: Record<string, any>, key: string, value: any): void {
  if (value === undefined || target[key] !== undefined) {
    return;
  }
  target[key] = value;
}

function assignNested(target: Record<string, any>, path: string, value: any): void {
  if (value === undefined) {
    return;
  }
  const parts = path.split(".");
  let current = target;
  parts.slice(0, -1).forEach((part) => {
    current[part] = current[part] || {};
    current = current[part];
  });
  if (current[parts[parts.length - 1]] === undefined) {
    current[parts[parts.length - 1]] = value;
  }
}

function ensureObject(target: Record<string, any>, key: string): void {
  target[key] = target[key] || {};
}

function isNativeOption(value: any): boolean {
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    return false;
  }
  if ("labels" in value && "series" in value) {
    return false;
  }
  if (["xAxis", "yAxis", "tooltip", "legend", "radar"].some((key) => key in value)) {
    return true;
  }
  return Array.isArray(value.series) && value.series.some((item: any) => item && typeof item === "object" && "type" in item);
}

function normalizeCandle(
  candle: any,
  index: number,
  diagnostics: string[],
): [number, number, number, number] | null {
  if (!candle || typeof candle !== "object" || Array.isArray(candle)) {
    diagnostics.push(`第 ${index + 1} 条 K线数据必须为对象。`);
    return null;
  }
  const openPrice = pickCandleValue(candle, "open_price", "open", index, diagnostics);
  const closePrice = pickCandleValue(candle, "close_price", "close", index, diagnostics);
  const lowestPrice = pickCandleValue(candle, "lowest_price", "low", index, diagnostics);
  const highestPrice = pickCandleValue(candle, "highest_price", "high", index, diagnostics);
  if ([openPrice, closePrice, lowestPrice, highestPrice].some((item) => item === null)) {
    return null;
  }
  if ((lowestPrice as number) > (highestPrice as number)) {
    diagnostics.push(`第 ${index + 1} 条 K线最低价不能高于最高价。`);
    return null;
  }
  return [openPrice as number, closePrice as number, lowestPrice as number, highestPrice as number];
}

function pickCandleValue(
  candle: Record<string, any>,
  field: string,
  alias: string,
  index: number,
  diagnostics: string[],
): number | null {
  const pickedField = field in candle ? field : alias in candle ? alias : null;
  if (!pickedField) {
    diagnostics.push(`第 ${index + 1} 条 K线缺少 ${field}。`);
    return null;
  }
  const value = candle[pickedField];
  if (typeof value !== "number") {
    diagnostics.push(`第 ${index + 1} 条 K线字段 ${pickedField} 必须为数值。`);
    return null;
  }
  if (pickedField !== field) {
    diagnostics.push(`Warning: 第 ${index + 1} 条 K线使用了兼容别名字段 ${pickedField}，请改为 ${field}。`);
  }
  return value;
}

function invalidAnalysis(message: string, contractType = "未知契约"): ChartAnalysis {
  return {
    contractType,
    option: null,
    diagnostics: [message],
    empty: false,
    valid: false,
  };
}

function makeErrorModel(emptyText: string, diagnostics: string[]): ChartRenderModel {
  return {
    option: null,
    contractType: "未知契约",
    state: "Error",
    diagnostics,
    emptyText,
  };
}

function deepClone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value));
}
