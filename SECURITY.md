# Security Policy

## 报告方式

请**不要**通过公开 issue 报告安全问题。用本仓 GitHub 的 **Security → Report a vulnerability**
私下提交，附上复现步骤、影响版本（`mcl-sdk` 版本号）与宿主类型。

## 范围

参考宿主（`python -m mcl_sdk.server`）会：

- 以普通 HTTP 服务暴露 `/api/internal/mcl/*` 与 `/api/space/*`，默认只监听 loopback；
- 把 Space 当成 `<spaces-root>` 下的普通目录读写；
- 读写 `self.data` 的 JSON 文档与进程内 `db` 集合。

因此以下情况属于安全问题：路径穿越（`../`、符号链接、大小写冲突）、跨 Space 读写、
把不受信内容当代码执行、在未经宿主实现层校验的情况下信任客户端传入的 id。

## 版本支持

只对最新的 `0.2.x` 提供修复。
