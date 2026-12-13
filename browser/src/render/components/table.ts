import { VirtualElement, VirtualTree } from "../virtualTree";
import {
  asArray,
  asBoolean,
  asString,
  el,
  mergeClass,
  normalizeColumns,
  part,
  rowKeyOf,
  selectedSet,
  valueOf,
} from "./utilities";

function cellText(value: any): string {
  if (value === null || value === undefined) return "";
  if (Array.isArray(value)) return value.map((item) => cellText(item)).join(", ");
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

function compareValues(left: any, right: any): number {
  if (left === right) return 0;
  if (left === null || left === undefined) return -1;
  if (right === null || right === undefined) return 1;
  const leftNumber = Number(left);
  const rightNumber = Number(right);
  if (Number.isFinite(leftNumber) && Number.isFinite(rightNumber)) {
    return leftNumber - rightNumber;
  }
  return String(left).localeCompare(String(right));
}

export function renderTable(virtualNode: VirtualElement, props: Record<string, any>): VirtualElement {
  const base = virtualNode.instanceKey || "table";
  const columns = normalizeColumns(props.columns);
  const rowKeyName = asString(props.row_key, "id") || "id";
  const selectable = asBoolean(props.selectable, false);
  const selected = selectedSet(props.input_context);
  const sortBy = asString(props.sort_by);
  const sortOrder = asString(props.sort_order, "asc").toLowerCase() === "desc" ? "desc" : "asc";
  const ariaLabel = asString(props.aria_label);
  const state = asString(props.state, "default") || "default";

  let rows = asArray(props.rows).filter((row: any) => row && typeof row === "object" && !Array.isArray(row));
  const keyedRows = rows.map((row: any, index: number) => ({
    row,
    key: rowKeyOf(row, rowKeyName, index),
  }));
  const allKeys = keyedRows.map((item) => item.key);
  if (sortBy) {
    keyedRows.sort((left, right) => {
      const result = compareValues(valueOf(left.row, sortBy), valueOf(right.row, sortBy));
      return sortOrder === "desc" ? -result : result;
    });
  }

  const emit = (eventName: string, payload: Record<string, any>) => {
    const emitter = props.__mclEmit;
    if (typeof emitter === "function") void emitter(eventName, payload);
  };

  const headerCells: VirtualTree[] = [];
  if (selectable) {
    const allSelected = allKeys.length > 0 && allKeys.every((key) => selected.has(key));
    headerCells.push(
      el(
        "th",
        { scope: "col", class: "mcl-table-select" },
        [
          el(
            "input",
            {
              type: "checkbox",
              "aria-label": asString(props.select_all_text, "选择全部"),
              checked: allSelected,
              onChange: (event: Event) => {
                event.stopPropagation();
                const next = allSelected ? [] : allKeys;
                emit("change", { input_context: next, selected: next, value: next });
              },
            },
            [],
            part(base, "head:select"),
            part(base, "head:select"),
          ),
        ],
        part(base, "head:select-cell"),
        part(base, "head:select-cell"),
      ),
    );
  }
  for (const column of columns) {
    const isSorted = Boolean(sortBy) && sortBy === column.key;
    const ariaSort = isSorted ? (sortOrder === "asc" ? "ascending" : "descending") : "none";
    const label: VirtualTree = column.sortable
      ? el(
          "button",
          {
            type: "button",
            class: "mcl-table-sort",
            onClick: () => {
              const nextOrder = isSorted && sortOrder === "asc" ? "desc" : "asc";
              emit("sort", { sort_by: column.key, sort_order: nextOrder });
            },
          },
          [column.label],
          part(base, `head:sort:${column.key}`),
          part(base, `head:sort:${column.key}`),
        )
      : column.label;
    const header = el(
      "th",
      {
        scope: "col",
        "aria-sort": ariaSort,
      },
      [label],
      part(base, `head:${column.key}`),
      part(base, `head:${column.key}`),
    );
    header.styles = { textAlign: column.align, width: column.width || undefined };
    headerCells.push(header);
  }

  const bodyRows: VirtualTree[] = [];
  if (state === "loading") {
    bodyRows.push(
      el(
        "tr",
        { class: "mcl-table-state-row" },
        [
          el(
            "td",
            { colspan: Math.max(1, headerCells.length), class: "mcl-table-loading", "aria-live": "polite" },
            [asString(props.loading_text, "加载中…")],
            part(base, "state:loading"),
            part(base, "state:loading"),
          ),
        ],
        part(base, "state:loading:row"),
        part(base, "state:loading:row"),
      ),
    );
  } else if (state === "error") {
    bodyRows.push(
      el(
        "tr",
        { class: "mcl-table-state-row" },
        [
          el(
            "td",
            { colspan: Math.max(1, headerCells.length), class: "mcl-table-error", role: "alert" },
            [asString(props.error_text, "加载失败")],
            part(base, "state:error"),
            part(base, "state:error"),
          ),
        ],
        part(base, "state:error:row"),
        part(base, "state:error:row"),
      ),
    );
  } else if (keyedRows.length === 0) {
    bodyRows.push(
      el(
        "tr",
        { class: "mcl-table-state-row" },
        [
          el(
            "td",
            { colspan: Math.max(1, headerCells.length), class: "mcl-table-empty" },
            [asString(props.empty_text, "暂无数据")],
            part(base, "state:empty"),
            part(base, "state:empty"),
          ),
        ],
        part(base, "state:empty:row"),
        part(base, "state:empty:row"),
      ),
    );
  } else {
    for (const item of keyedRows) {
      const rowSelected = selected.has(item.key);
      const cells: VirtualTree[] = [];
      if (selectable) {
        cells.push(
          el(
            "td",
            { class: "mcl-table-select" },
            [
              el(
                "input",
                {
                  type: "checkbox",
                  "aria-label": asString(props.select_row_text, "选择此行"),
                  checked: rowSelected,
                  onChange: (event: Event) => {
                    event.stopPropagation();
                    const next = new Set(selected);
                    if ((event.target as HTMLInputElement | null)?.checked) next.add(item.key);
                    else next.delete(item.key);
                    const nextKeys = Array.from(next);
                    emit("change", { input_context: nextKeys, selected: nextKeys, value: nextKeys });
                  },
                },
                [],
                part(base, `${item.key}:select`),
                part(base, `${item.key}:select`),
              ),
            ],
            part(base, `${item.key}:select-cell`),
            part(base, `${item.key}:select-cell`),
          ),
        );
      }
      for (const column of columns) {
        const cell = el(
          "td",
          { "data-column": column.key },
          [cellText(valueOf(item.row, column.key))],
          part(base, `${item.key}:${column.key}`),
          part(base, `${item.key}:${column.key}`),
        );
        cell.styles = { textAlign: column.align };
        cells.push(cell);
      }
      bodyRows.push(
        el(
          "tr",
          {
            class: "mcl-table-row",
            "data-row-key": item.key,
            "aria-selected": selectable ? rowSelected : undefined,
            onClick: () => emit("click", { row: item.row, value: item.key }),
          },
          cells,
          part(base, `row:${item.key}`),
          part(base, `row:${item.key}`),
        ),
      );
    }
  }

  virtualNode.tag = "table";
  virtualNode.props = {
    "data-mcl-instance-key": props["data-mcl-instance-key"],
    class: mergeClass("mcl-builtin-table", props.class),
    id: props.id,
    role: "table",
    "aria-label": ariaLabel || undefined,
    "aria-busy": state === "loading" ? true : undefined,
    "data-mcl-user-styled": props["data-mcl-user-styled"],
    "data-mcl-state": state,
  };
  virtualNode.children = [
    el("thead", {}, [el("tr", {}, headerCells, part(base, "head:row"), part(base, "head:row"))], part(base, "head"), part(base, "head")),
    el("tbody", {}, bodyRows, part(base, "body"), part(base, "body")),
  ];
  return virtualNode;
}
