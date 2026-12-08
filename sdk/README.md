# MCL SDK (Python)

这是 MCL 最底层的 Python SDK：语言契约、解析器、编译器、渲染产物、运行时、调度、Space 注册表，以及独立参考宿主 `python -m mcl_sdk.server`。

它不依赖 host、a host 或浏览器；`@mcl/browser-renderer` 在本仓 `browser/`，host 插件在独立仓 [mesocosm-ai](https://github.com/mesocosm-ai)。

```sh
cd sdk
python3.11 -m venv .venv
. .venv/bin/activate
pip install -e '.[dev]'
pytest
python tests/run_golden_cases.py
```

页面路由、页面产物与 `db` 集合查询的契约见
[../docs/multi-page-and-collections.zh.md](../docs/multi-page-and-collections.zh.md)。

运行时 V2（页面/服务命名空间、路由按需编译、差异补丁、结构化执行 IR、三种运行
模式与回退）见：

- [../docs/runtime-v2-contract.zh.md](../docs/runtime-v2-contract.zh.md)
- [../docs/runtime-v2-migration.zh.md](../docs/runtime-v2-migration.zh.md)
- [../docs/runtime-v2-baseline.zh.md](../docs/runtime-v2-baseline.zh.md)

Space 用 `SPACE.md` 的 `runtime: strict | compat | legacy` 选择执行模式；缺省
`compat`（能结构化的走解释器，其余走旧 `exec` 并回报执行器）。

参考宿主：

```sh
python -m mcl_sdk.server --spaces-root ./spaces --port 8765
```

仓库结构：

```text
sdk/          # 本包：pyproject.toml + src/mcl_sdk + tests
browser/      # @mcl/browser-renderer
scripts/      # mcl-reference-host.sh：独立起停参考宿主
```
