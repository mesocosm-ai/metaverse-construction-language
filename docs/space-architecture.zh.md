# MCL Space 多空间架构

MCL SDK 不拥有 Space 数据库。它只定义 Space 的**选择语义**、**唯一路径名规则**和**宿主端口**；宿主（a host、a host、独立参考宿主）提供 Space 列表与文件根。

## 术语

| 术语 | 含义 |
| --- | --- |
| `id` | 宿主不透明标识；MCL 运行时收到它的 `workspaceId`。 |
| `path` | 稳定、唯一、文件系统安全的路径名；工具和模型用它选择 Space。 |
| `root` | 该 Space 的工作区绝对路径（只有文件宿主需要）。 |
| 绑定 | 一个 host 会话可绑定 0..N 个 Space；顺序第一个是主 Space。 |

## 路径名

合法路径名：1–64 字符，小写 ASCII，`[a-z0-9]` 开头结尾，中间允许 `.`、`_`、`-`；拒绝路径分隔符、`..`、NUL、Windows 保留名。

`slugify_space_path(name)` 从 Space 名称生成可读基名；`allocate_space_path(name, exists)` 在冲突时追加 `-2`、`-3`……。宿主必须再落一个大小写不敏感的唯一约束，防止并发创建。

路径名创建后不可变；改名不迁移目录。迁移旧 Space 时用其 `id` 作为 `path`，避免移动已有文件。

## 工具选择

`mcl_compile`、`mcl_diagnostics`、`mcs_invoke`、`mcl_schedule` 都接受可选 `space`（path 或 id）：

1. 未传且只绑定 1 个 → 使用它。
2. 未传且绑定 0 个 → `SPACE_REQUIRED`。
3. 未传且绑定多个 → `SPACE_REQUIRED`，`content` 列出全部 path。
4. 传了但不在绑定集合 → `SPACE_NOT_FOUND`。
5. 大小写不敏感匹配到多个 → `SPACE_AMBIGUOUS`。

工具输入只作为选择键；宿主用注册表把它解析成真实根目录，绝不把模型输入拼进文件系统路径。

## 插件配置

```yaml
- id: mcl
  name: '@mcl/extension'
  config:
    endpoint: 'http://127.0.0.1:8765/api/internal/mcl'
    spaces:
      - id: 'space-alpha'
        path: 'alpha'
        name: 'Alpha'
        description: 'First bound Space.'
        context: 'Optional SPACE.md excerpt.'
```

插件在第一个 `agent/pre-step` 发布 `<bound_spaces>` catalog，并按 digest 去重；绑定变化时发布替换 catalog。0 个 Space 时不发布。

## 文件宿主

`mcl_sdk.host.filesystem.FileSpaceRegistry` 把一个目录的直接子目录当作 Space，目录名就是 `path`，`SPACE.md` frontmatter 提供 name/description。

`FileSpaceSourceStore` 提供 `read_source`、`write_source`、`apply_edit`（`write` / `replace` / `insert_after`），所有相对路径都做越界和符号链接校验。开源宿主的文件编辑工具应调用这些原语，而不是在插件里再实现一份 MCL 编辑器。

## 宿主集成清单

1. 提供绑定 Space 列表（`id`、唯一 `path`、显示名）。
2. 把列表传给插件配置 `/ `MCL_SPACES`。
3. 用同一个 `id` 作为 MCL 运行时的 `workspaceId`。
4. 文件与运行时目录使用唯一 `path`，不要使用显示名。
5. 只允许一个 Space 的客户端应在 API 层拒绝多绑定；SDK 本身保持 N 个。


## 多级页面

一个 Space 可以有多个页面：`main.mcl` 是 `/`，其余 `.mcl` 的相对路径就是路由。
参考宿主已经按文件树派生产出页面索引：

- `GET /api/space/spaces/{id}/runtime/start` 返回 `entry` 与 `pages`（route、source_path、title）。
- `GET /api/space/spaces/{id}/runtime/page?route=/sub_pages/kb` 返回单页产物，按 `source_hash` 缓存。
- `POST .../runtime/invoke` 接受 `route`，方法内可用 `self.route`。

页面导航由 `self.navigate/back/replace` 发起的客户端动作表达，宿主负责 URL 与历史。
