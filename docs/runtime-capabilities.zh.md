# 宿主能力端口使用手册（Runtime 2.2）

本文面向 MCL/MCS 作者与宿主维护者，说明结构化方法如何通过能力端口访问
HTTP、URL、文件、文档、环境变量与声明式任务。完整调用契约见
[`runtime-v2-contract.zh.md`](./runtime-v2-contract.zh.md) §10。

## 1. 设计原则

- **默认关闭**：`http`/`files`/`env`/`tasks` 只有在宿主配置白名单后才可用；
  `urls` 与标准库文档解析始终可用。
- **端口不是标准库**：Space 拿到的是端口对象，不是 `urllib`/`os`/`subprocess`。
- **预期失败是数据**：越界/未配置/超限/超时返回 `ok: false` + 稳定错误码；
  不会把宿主异常直接抛进沙箱。
- **一次调用共享预算**：端口调用计入 `io_calls`，有效超时受剩余墙钟约束；
  取消/超时/预算耗尽抛 `ExecutionControlError`，业务 `except Exception` 吞不掉。

## 2. 快速示例

```python
# MCS 方法体内（strict 或 compat）
def fetch_title:
    @input:
        url(String): "公开只读 JSON 地址"
    @return:
        title(String): "标题"
    @flow:
        result = http.get_json(url)
        if not result.ok:
            return {"title": ""}
        hits = result.value.get("hits") or []
        if len(hits) == 0:
            return {"title": ""}
        return {"title": str(hits[0].get("title") or "")}
```

```python
def read_note:
    @input:
        path(String): "允许根目录内的文件"
    @flow:
        result = files.read_text(path, encoding="utf-8")
        if not result.ok:
            return {"ok": False, "code": result.error.code}
        return {"ok": True, "text": result.value}
```

## 3. 端口与返回

| 端口 | 方法 | 成功值 |
| :--- | :--- | :--- |
| `http` | `get_text(url, headers, timeout_ms)` | `str` |
| | `get_json(...)` | 解析后的 JSON |
| | `get_bytes(...)` | `bytes` |
| `urls` | `quote` / `unquote` / `urlencode` / `parse_qs` / `urlsplit` / `urljoin` | 纯函数返回值 |
| `files` | `read_bytes(path, max_bytes)` / `read_text(path, encoding, max_bytes)` | `bytes` / `str` |
| | `exists(path)` / `stat(path)` | `bool` / `{size, mtime, is_file, is_dir}` |
| `documents` | `xlsx_sheets(path)` | `[{name, columns, rows}]` |
| | `csv_rows(text, delimiter, max_rows)` | `{columns, rows}` |
| | `html_to_text(text)` | `str` |
| | `docx_to_markdown(path)` / `pdf_to_text(path)` | `str`（需适配器） |
| `env` | `get(key)` / `keys()` | `str` / `[str]` |
| `tasks` | `run(name, args, timeout_ms)` | `{returncode, stdout, stderr, truncated}` |

统一结果：

```python
result.ok        # bool
result.value     # 成功值
result.error     # None 或 {code, message, retryable, details}
result.meta      # duration_ms / bytes / status / encoding ...
```

## 4. 宿主配置

| 环境变量 | 缺省 | 说明 |
| :--- | ---: | :--- |
| `MCL_CAP_HTTP_HOSTS` | 空 | 允许访问的域名（逗号分隔，支持 `host:port`） |
| `MCL_CAP_HTTP_ALLOW_PRIVATE` | `0` | 允许 loopback/私有地址（仅测试/内网） |
| `MCL_CAP_HTTP_ALLOW_HTTP` | `0` | 允许明文 http（默认只允许 https） |
| `MCL_CAP_HTTP_MAX_BYTES` | 2000000 | 响应体上限 |
| `MCL_CAP_HTTP_TIMEOUT_MS` | 30000 | 单次请求默认/最大超时 |
| `MCL_CAP_HTTP_MAX_REDIRECTS` | 3 | 重定向上限（每跳重校验） |
| `MCL_CAP_HTTP_UA` | `MCL-Capability/1.0` | `User-Agent`，宿主可改成自己的标识；留空回落中性默认 |
| `MCL_CAP_FILES_ROOTS` | 空 | 允许读取的根目录（绝对路径或 `~`） |
| `MCL_CAP_FILES_MAX_BYTES` | 64000000 | 单文件上限 |
| `MCL_CAP_DOCUMENTS_MAX_BYTES` | 64000000 | 文档/解压上限 |
| `MCL_CAP_DOCX_ADAPTER` / `MCL_CAP_PDF_ADAPTER` | 空 | 可选适配器 `module:function` |
| `MCL_CAP_ENV_KEYS` | 空 | 可读环境变量键名 |
| `MCL_CAP_TASKS_FILE` | 空 | 声明式任务注册表 JSON 路径 |
| `MCL_CAP_AUDIT` | `1` | 审计日志 |
| `MCL_CAP_COMPAT_IMPORTS` | `0` | 兼容 lowering（见 §6） |

```sh
# 参考宿主示例
MCL_CAP_FILES_ROOTS="$HOME/mcl-spaces,$HOME/Documents" \
MCL_CAP_HTTP_HOSTS="api.example.com" \
scripts/mcl-reference-host.sh restart

curl -s http://127.0.0.1:8765/api/internal/mcl/capabilities | head -c 1200
```

## 5. 错误码

| 码 | 含义 |
| :--- | :--- |
| `CAPABILITY_UNAVAILABLE` | 端口未配置/禁用 |
| `CAPABILITY_DENIED` | 域名/路径/环境键/任务不在白名单 |
| `CAPABILITY_INVALID_REQUEST` | 参数非法 |
| `CAPABILITY_LIMIT_EXCEEDED` | 响应/文件/解压/输出超限 |
| `CAPABILITY_TIMEOUT` | 端口调用超时 |
| `CAPABILITY_CANCELLED` | 端口内部取消 |
| `CAPABILITY_ADAPTER_MISSING` | docx/pdf 适配器缺失 |
| `CAPABILITY_FAILURE` | DNS/OSError/任务非零退出等底层失败 |
| `EXECUTION_CANCELLED` / `EXECUTION_TIMEOUT` / `EXECUTION_BUDGET_EXCEEDED` | 执行控制错误（不可被业务 `except Exception` 吞掉） |

## 6. 兼容 lowering

`MCL_CAP_COMPAT_IMPORTS=1` 时，旧 Space 中以下 import 会绑定到端口 façade，
无需改源码：

```python
import urllib.request
import urllib.parse
with urllib.request.urlopen(request, timeout=12) as response:
    data = json.loads(response.read().decode("utf-8"))
```

- `open(path, "rb")` 只读，写模式被拒。
- `os.path.exists/isfile/isdir/getsize` 走 files 端口。
- `zipfile` / `xml.etree.ElementTree` / `csv` / `io` / `html` / `zlib` 只暴露
  语料用到的子集，并有输入/解压上限。
- `subprocess`/`sys`/`tempfile`/`docx`/`pypdf`/`fitz` 不提供 façade。

默认关闭；打开前请确认文件根目录/HTTP 域名白名单，否则相应调用会稳定失败。

## 7. 审计

每次端口调用写一条 `mcl.capability` 日志，并在进程内保留最近 256 条：

```json
{
  "at": "2026-12-08T22:30:00.123+00:00",
  "capability": "http",
  "operation": "get_json",
  "ok": true,
  "code": "",
  "duration_ms": 7.2,
  "bytes": 512,
  "target": "https://hn.algolia.com/api/v1/search?...",
  "space_id": "sample-board",
  "method": "_collect_hn",
  "trace_id": "..."
}
```

`GET /api/internal/mcl/capabilities` 返回脱敏配置、启用状态、调用/失败计数与
最近记录；环境变量值不会进入审计。

## 8. 与 Agent/MCP/Skill 的边界

端口只覆盖「宿主基础设施」；Agent、MCP、Skill、数据库仍走既有端口：
`self.trigger_agent_session`、`self.call_mcp`、`self.execute_skill`、`db`。
`tasks` 不是通用 `subprocess`：只允许宿主注册的 argv 任务，无 shell、无动态
命令拼接。
