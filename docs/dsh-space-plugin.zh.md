# host 正式插件：MCL Space 侧栏与 `/` 引用

`@mcl/extension` 0.3.0 是一个正式 host bundle：一个包同时提供 Host 与浏览器半。

```text
host/
├─ package.json          host.bundle + host.client
├─ cordis.patch.yml      插入 id: mcl 行
├─ src/                  Host：工具、Space 注册表、会话默认、/api/mcl 代理
├─ lib/                  Host 构建产物
├─ client-src/client.js  浏览器半源码
├─ client/client.js      预构建的 host client bundle
└─ scripts/build-client.mjs
```

## 安装

```sh
cd host
npm pack
host plugin --profile desktop add ./extension-0.3.0.tgz
```

安装后重启 host。`engines.host` 对齐 `0.2.1-rc.5`；不需要手工编辑 profile。

## Host 路由

Host 半把浏览器请求代理到配置的宿主：

| 同源路由 | 宿主路径 |
| --- | --- |
| `GET /api/mcl/spaces` | `/spaces` |
| `GET /api/mcl/spaces/:id/context` | `/spaces/:id/context` |
| `GET /api/mcl/spaces/:id/runtime/start` | `/spaces/:id/runtime/start` |
| `POST /api/mcl/spaces/:id/runtime/invoke` | `/spaces/:id/runtime/invoke` |
| `POST /api/mcl/spaces/:id/runtime/invoke/stream` | `/spaces/:id/runtime/invoke/stream` |
| `PATCH /api/mcl/spaces/:id` | `/spaces/:id`（只改显示名） |
| `DELETE /api/mcl/spaces/:id` | `/spaces/:id`（递归删除 Space 目录） |
| `GET/PUT /api/mcl/sessions/:id/space` | 插件本地 `SessionSpaceStore` |
| `GET /api/mcl/spaces/:id/package/summary` | 插件本地：Space 包计数与 warning |
| `GET /api/mcl/spaces/:id/package` | 插件本地：下载 Space 包 zip |
| `POST /api/mcl/space-packages/inspect` | 插件本地：上传 zip，返回预览与 30 分钟 token |
| `POST /api/mcl/space-packages/import` | 插件本地：按 token 新建 Space |

代理只接受注册表里的 Space id；宿主不可达返回 `502 MCL_HOST_UNAVAILABLE`。SSE 逐块透传，客户端断开时 abort 上游。

## 右侧栏

客户端注册：

- tab kind `mcl-space`，定义 id `@mcl/extension/space`，`multiple: true`，可同时打开多个页签；
- `sidebar.right.pane.tab` body key 与定义 id 一致；
- `sidebar.right.pane.tab.title` 同 key 注册实时标题，显示该页签当前 Space 的名称；
- guide 入口 “MCL Space”；
- `/` input source `name: 'space'`；
- `/space-<path>` user-text rule + `conversation.user.text.node` 的 `mcl-space` chip。

面板顶部只保留一行 Space 下拉选择和刷新按钮；不再重复显示 “MCL Space” 标题。

下拉右侧的 `⋯` 菜单提供当前 Space 的操作：

- **重命名**：只更新 `SPACE.md` frontmatter 的 `name`，目录名/`path`/id 不变，已打开的页签和引用继续有效；
- **删除**：二次确认后递归删除该 Space 的目录（含 `main.mcl`/`main.mcs`/`data.json`），不可恢复；
- **导出 Space 包**：生成与 宿主同格式的 zip（工作区源码 + `data/data.json` + `data/manifest.json`），可勾选是否包含业务数据；
- 选择页与空态提供 **导入 Space 包**：选 zip → 预览计数/warning → 新建 Space 并切过去。

Space 包在插件进程内直接读写 `spacesRoot`（默认 `~/mcl-spaces`），不要求参考宿主新增接口。
Skills / `db` 集合 / 定时任务在这类宿主上是进程内数据，导出不包含、导入时转成 warning。

一次重命名或删除后，插件会刷新注册表并通知其他 MCL 页签；被删除 Space 的页签会自动回退到目录中的第一个 Space，没有剩余 Space 时回到空态。

每个页签维护自己的 Space：

1. 打开页签时通过 `openTab(kind, { params: { spaceId, spaceName } })` 带入 Space；
2. 页签 id → Space 的映射写入 `localStorage`（`mcl-space.tab-spaces.v1`，按会话 + 页签 id 隔离），刷新/重启后仍能恢复；
3. 只有当前可见页签会把选择写回 `PUT /api/mcl/sessions/{sessionId}/space`，多个页签不会互相覆盖；
4. 页签首次可见时才 `GET runtime/start`；切换页签不重启已挂载的 SDK；
5. `BrowserRenderSDK` 加载 IR，`mountToContainer`，触发 `init`；
6. 事件走 `runtime/invoke`；有中间状态时走 SSE；
7. 切换/卸载时 `destroy()`、abort、清空容器。

`client/client.js` 由 `scripts/build-client.mjs` 生成：esbuild 把
`@mcl/browser-renderer` 与 `echarts`/`marked`/`dompurify` 打进 bundle，
`react` 和 host 客户端原语由模块表提供。产物约 3.5 MiB。

## `/` 引用

```text
用户输入 / → Spaces 分组 → 选择 alpha
  → 草稿 chip 与提交文本 /space-alpha
  → 打开右侧栏 MCL Space(alpha)
  → 当前 host 会话默认 Space = alpha
```

模型看到 `/space-alpha`；随后 `mcl_compile` / `mcl_diagnostics` /
`mcs_invoke` / `mcl_schedule` 省略 `space` 时使用该 Space。显式 `space`
仍然优先；未知/已删除的会话选择回退到单 Space/歧义规则。

## 宿主

### a host

新增 `/api/internal/space-ui/*`；只监听 loopback，设置
`HOST_INTERNAL_TOKEN` 后校验 `x-mcl-host-token`。工具的
`/api/internal/mcl` 不变。a host 的 `local/host_build/refresh.mjs` 会把
`client/` 一起复制进 host 闭包。

### 独立参考宿主

```sh
python -m mcl_sdk.server --spaces-root ./spaces --port 8765
```

每个直接子目录是一个 Space，包含 `SPACE.md`、`main.mcl`、`main.mcs`，
可选 `data.json`。宿主提供 `/api/space/*` 与 `/api/internal/mcl/*`，
用标准库 HTTP server，不增加运行时依赖。参考宿主的 `mcl_schedule` 只做内存登记/管理，不启动定时执行器；生产调度继续用 a host 宿主。

Space 名称修改走 `PATCH /api/space/spaces/{id}`（body `{"name": "..."}`，只改 `SPACE.md`），删除走 `DELETE /api/space/spaces/{id}`（只允许删除 Spaces 根目录的直接子目录）。

参考宿主是独立进程，host 重启不会自动拉起。用仓库脚本以脱离 host 的方式常驻：

```sh
scripts/mcl-reference-host.sh start    # 默认 ~/mcl-spaces，pid/日志在 ~/.host/mcl-space
scripts/mcl-reference-host.sh status
scripts/mcl-reference-host.sh stop
```

面板在 Space 列表为空时会每 5 秒自动重试；宿主恢复后自动出现 Space，无需手动刷新。

## 失败模式

- 宿主不可达：面板错误 + 重试，空列表每 5 秒自动重试；工具 `MCL_HOST_UNAVAILABLE`；catalog 保留上次快照。
- 0 个 Space：面板空态；工具 `SPACE_REQUIRED`。
- 多个 Space 且无选择：`SPACE_REQUIRED`，`available` 列出 path。
- 选择失效：会话选择被清除/回退，不硬失败。
- 编译失败：显示 diagnostics，不挂载旧树。
- runtime/SSE 失败：SDK structured error；abort 后不再写状态。

## 测试

```sh
cd host && npm test
cd sdk && ../.venv/bin/python -m pytest -q tests/test_reference_server.py
```

host 测试覆盖：resolver session default、`SessionSpaceStore`、`/api/mcl`
代理（JSON/502/trust fence）、客户端 bundle 注册（tab/source/rule）。

a host 测试：`local/test_internal_space_ui.py` 覆盖挂载与 token 拒绝；
`local/test_space_session_binding.py` 等既有测试保持通过。
