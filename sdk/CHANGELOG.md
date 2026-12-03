# Changelog

## 0.2.1 — 2026-12-03

### Changed

- **零第三方依赖**：`mcl_sdk` 不再依赖 pydantic。新增 `mcl_sdk/model.py` 提供 SDK 实际用到的那一小块模型能力（字段默认值与 `default_factory`、`model_dump`、`model_validator(mode="after")`、`ConfigDict(extra=...)`、`model_copy` / `model_validate`），其余全部走标准库。
- `pyproject.toml` 的 `dependencies` 清空；`dev` 只剩 `pytest`。

### Why

host 插件要自带宿主：它得在目标机上直接跑 `python -m mcl_sdk.server`。host 桌面运行时自带的 Python 是带 hardened runtime 签名的，拒绝加载未签名的扩展模块（`pydantic_core` 会报 `different Team IDs`），所以宿主要么捆绑一个独立运行时（几十 MB），要么彻底不依赖任何 C 扩展。后者更小、更稳，也符合"参考宿主只用标准库"的原始定位。

### Deliberate limits

- 构造时不做类型强制转换（JSON 进来本来就是正确类型）；未知字段默认忽略，`extra="forbid"` 时报错。
- after-validator 可以改 `self`；没有 before-validator、alias 之外的 pydantic 特性。

### Tests

`sdk/tests/test_model.py` 8 项；全量 127 项通过。
