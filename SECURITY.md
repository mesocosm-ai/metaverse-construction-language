# Security Policy

## Reporting a vulnerability

Please do **not** report security issues through a public issue or discussion.

Use GitHub's **Security → Report a vulnerability** form for this repository:

<https://github.com/mesocosm-ai/metaverse-construction-language/security/advisories/new>

Include reproduction steps, the affected version (`mcl-sdk`, browser renderer,
or runtime contract), the host type, and the impact. We will acknowledge the
report, investigate privately, and coordinate disclosure.

## Supported versions

Security fixes are provided for the current baseline:

| Component | Version |
| :--- | :--- |
| `mcl-sdk` | 0.6.x |
| `@mcl/browser-renderer` | 1.3.x |
| Runtime contract | 2.2.x |

Older versions are not supported. If a report affects an older line, reproduce
it on the current baseline if possible.

## Scope

The reference host (`python -m mcl_sdk.server`) is a single-user reference
implementation. It:

- exposes `/api/internal/mcl/*` and `/api/space/*` over HTTP and binds loopback
  by default;
- treats each child directory of the spaces root as one Space;
- reads and writes source files, `self.data`, and in-process `db` collections.

Security issues in scope include path traversal (`../`, symlinks, case
collisions), cross-Space reads or writes, executing untrusted content as code,
trusting a client-supplied identifier without host-side validation, capability
port bypasses, and sandbox escapes.

The reference host is not a production deployment. Authentication, TLS, quotas,
and durable storage must be provided by a real host. Keep it on loopback unless
an authenticating proxy is in front of it.

## 中文摘要

请**不要**通过公开 issue 报告安全问题，而是使用本仓 GitHub 的
**Security → Report a vulnerability** 私下提交。当前支持 `mcl-sdk` 0.6.x、
`@mcl/browser-renderer` 1.3.x 与运行时契约 2.2.x；更早版本不再提供安全修复。
参考宿主默认只监听 loopback，不是生产部署；路径穿越、跨 Space 读写、沙箱
逃逸与能力端口绕过都属于安全问题。
