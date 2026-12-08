# 多级页面与集合数据（SDK 契约）

本文说明多页 Space 与 `db` 集合查询的 SDK 契约。核心只有两句话：

1. **页面由路径自解释**：`main.mcl` 是 `/`，其余 `.mcl` 的相对路径就是路由；没有 `routes.yaml`，没有 `pages.md`。
2. **数据由访问模式驱动**：`self.data` 只放小配置，大集合走 `db`；每次调用只读写它真正访问的根/记录。

## 1. 页面与路由

```text
SPACE.md
main.mcl                      -> /
main.mcs                      # 所有页面共用的后端方法
sub_pages/
  kb.mcl                      -> /sub_pages/kb
  kb/
    detail.mcl                -> /sub_pages/kb/detail
settings.mcl                  -> /settings
assets/icon.mcl               # 保留目录，不路由
```

规则：

- 路由 = 相对路径去掉 `.mcl`；`main.mcl` 固定 `/`。
- **不引入 `index.mcl`** 之类的目录默认页：需要 `/sub_pages/kb` 就写 `sub_pages/kb.mcl`。
- 保留目录（`assets/ data/ skills/ tests/ runtime/ references/ scripts/ node_modules/` 与 `.` 开头目录）下的 `.mcl` 不参与路由，编译期给出 `PAGE_IN_RESERVED_DIR` 诊断。
- 路由大小写敏感；只接受安全字符，层级上限 8，长度上限 256；冲突报 `ROUTE_CONFLICT`。
- 页面清单是**编译期派生**的内存索引，随 snapshot / `runtime/start` 下发，不落盘。

SDK 入口：

```python
from mcl_sdk.domain.contract.pages import (
    derive_page_index,           # 文件路径集合 -> SpacePageIndex
    route_for_source_path,       # sub_pages/kb.mcl -> /sub_pages/kb
    source_path_for_route,       # /sub_pages/kb -> sub_pages/kb.mcl
    resolve_navigation_target,   # ./detail 相对当前路由目录
)
from mcl_sdk.application.compiler.page_compiler import PageArtifactCompiler

artifact = PageArtifactCompiler().compile_page(
    route="/sub_pages/kb",
    source=source_text,
    contract_version="2.1.0",
)
```

`PageArtifact` 含 `ir / style_text / page_namespace / initial_state /
poll_manifests / script_methods / diagnostics`；缓存键是
`(contract_version, route, source_hash)`，源文件不变时不重编译。CSS 命名空间按
页面派生成 `mcl-page-<route>-<hash8>`，切页只注入当前页样式。

## 2. 页面脚本 API

```mcl
<script>
def open_detail:
    @flow:
        self.navigate("/sub_pages/kb/detail", {"id": self.selected_id})

def go_back:
    @flow:
        self.back()

def open_sibling:
    @flow:
        self.navigate("./edit", {"id": self.selected_id})
</script>
```

| 写法 | 含义 |
| --- | --- |
| `self.navigate("/a/b")` | 绝对路由 |
| `self.navigate("./edit")` | 相对当前**路由目录**：`/sub_pages/kb` + `./edit` → `/sub_pages/edit` |
| `self.navigate("../list")` | 上一级 |
| `self.navigate("/", replace=True)` / `self.replace("/")` | 替换当前历史 |
| `self.back()` | 宿主历史后退 |
| `self.route.path` / `self.route.query` | 当前路由与 query |

导航是宿主职责：SDK 校验目标并把它作为客户端动作返回
（`clientActionList: [{type: "navigate", path, query, replace}]`），宿主负责 URL、
历史栈与页面卸载。`link_button` 的内部链接（以 `/` 开头且无 scheme）由渲染器拦截为
同一动作，外链保持原生行为。

## 3. 数据分层

| 层 | 用途 | 成本 |
| --- | --- | --- |
| `self.data[root]` | 小配置、页面少量状态 | 只读/写本次访问的根 |
| `db.get/query/count/insert/update/delete/batch` | 大集合、树、列表 | 只读写本次记录 |

`self.data = {...}` 是**整份文档替换**：新文档中不存在的根会被删除；只更新部分根请用
`self.data["key"] = value` 或 `self.data.update({...})`，避免误删其它根。

宿主提供存储适配器（`mcl_sdk.application.runtime.datastore.DataStorePort`）。
参考实现是 `InMemoryDataStore`；桌面端用按根文档 + 记录表实现。未配置适配器时
`db` 返回结构化错误 `DATA_STORE_UNAVAILABLE`。

```python
page = db.query("kb_nodes", where={"parent_id": "root"}, fields=["id", "name"],
                order=[("name", "asc")], limit=50, cursor=cursor)
list(page)          # 行数组，可直接放进返回值
page.next_cursor    # 继续翻页
db.update("kb_nodes", node_id, {"name": "x"}, expected_version=3)  # 冲突抛 CONFLICT
```

约束：`limit` 默认 50、最大 500；分页用游标；`fields` 是投影白名单；排序最多 3 个
字段；`where` 支持 `$eq/$ne/$gt/$gte/$lt/$lte/$in/$nin/$like/$exists`；一个方法内的
写入是一个事务。

## 4. 页面/服务命名空间与路由解析

Runtime V2 起，页面脚本方法与 MCS 方法各自一个命名空间：

| 写法 | 解析到 |
| --- | --- |
| 页面方法里的 `self.foo(...)` | 当前路由的页面方法 |
| 页面方法里的 `mcs.foo(...)` / `self.call("foo")` | 服务方法 |
| MCS 方法里的 `self.foo(...)` / `self.call("foo")` | 服务方法 |

同名不再互相覆盖；页面 `self.<服务方法>` 与 `mcs.<页面方法>` 都是编译期错误
（`MCL-DISPATCH-002/003`），运行期返回 `METHOD_NAMESPACE_MISMATCH`。

页面动作按 `(space, route)` 解析快照：未打开过的子页会在首次动作时按需编译，
**不会**回退入口快照；页面不存在返回 `PAGE_NOT_FOUND`。

## 5. 运行时返回值

`statePatch` 默认是**差异补丁**（只含本次变更的根），`stateRemovedKeys` 列出
删除的根；`returnData` 是方法返回值。`legacy` 模式下两者都回到整份页面状态的
旧语义。

```json
{
  "isSuccess": true,
  "statePatch": { "view_mode": "detail" },
  "stateRemovedKeys": [],
  "dataPatch": { "reports": { "count": 2 } },
  "dataRemovedRoots": [],
  "recordChanges": [{ "collection": "kb_nodes", "op": "insert", "record_id": "n2", "version": 1 }],
  "dataVersion": 7,
  "isPersisted": true,
  "clientActionList": []
}
```

完整文档只在 bootstrap（`runtime/start`）、显式状态读取（`get_state`）或调用方
主动要求时返回。`statePatch` 同时包含脚本状态与数据根的变化，因此旧的浏览器补丁管线
无需改动。

`runtime/start` / `runtime/page` 的响应带 `runtime` 块（模式、契约版本、
`state_patch` 粒度、事件分派策略、方法能力统计）。完整契约见
[`runtime-v2-contract.zh.md`](./runtime-v2-contract.zh.md)，灰度与回退见
[`runtime-v2-migration.zh.md`](./runtime-v2-migration.zh.md)。
