# Contributing

## 开发环境

```sh
cd sdk
python3.11 -m venv .venv
. .venv/bin/activate
pip install -e '.[dev]'
pytest
python tests/run_golden_cases.py
```

渲染包：

```sh
cd browser
npm ci
npm test
npm run build
```

## 提交前

1. `pytest` 通过，golden cases 通过；
2. 改页面/数据契约时同步 `docs/multi-page-and-collections.zh.md`；
3. 改 `browser/` 时 `npm test` 与 `npm run build` 通过；
4. 不提交 `.venv/`、`node_modules/`、`*.tgz`、密钥、本机绝对路径与内网地址。

## 边界

- SDK 是框架，不 import 任何具体宿主（a host）；
- 宿主差异通过 ports 实现，参考宿主只做最小可用；
- host 插件在独立仓 `mesocosm-ai`，本仓不依赖它。

## License

提交即表示同意以本仓的 MIT 许可证发布你的贡献。
