# Metaverse Construction Language（MCL）

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![CI](https://github.com/mesocosm-ai/metaverse-construction-language/actions/workflows/ci.yml/badge.svg)](https://github.com/mesocosm-ai/metaverse-construction-language/actions/workflows/ci.yml)
[![Release](https://github.com/mesocosm-ai/metaverse-construction-language/actions/workflows/release.yml/badge.svg)](https://github.com/mesocosm-ai/metaverse-construction-language/actions/workflows/release.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/)
[![Node.js 20 or 22](https://img.shields.io/badge/node-20%20%7C%2022-green.svg)](https://nodejs.org/)
[![SDK 0.7.0](https://img.shields.io/badge/sdk-0.7.0-blue.svg)](https://www.mesocosm.im/zh/docs/sdk/python)
[![Contract 2.2.0](https://img.shields.io/badge/contract-2.2.0-informational.svg)](https://www.mesocosm.im/zh/docs/mcl/runtime)

**[English](README.md) | 简体中文**

> **Context is code, code is context.**（上下文即代码，代码即上下文。）

![MCL 社交预览图：Context is code, code is context.](assets/social-preview.png)

MCL 是一门开源语言与核心 SDK，用来构建人和 Agent 能一起阅读、修改、运行和验证的
软件。一个 Space 把界面、状态、服务方法、路由、数据访问和能力调用放在同一个
Agent 可读的结构里。SDK 负责编译这个结构、执行其中的方法，并把状态补丁与数据补丁
交给渲染器和 Agent。

## 在 Mesocosm 中体验 MCL

Mesocosm 针对 MCL 做了专用 harness，使用体验更好，能更快上手体验 MCL 的能力。
同一个工作空间提供 Space、MCL 运行时、渲染与 Agent，可以直接编写、修改、运行并
验证同一个应用。不必先自己搭 SDK、参考宿主和渲染器，直接在 Mesocosm 里体验 MCL。

[下载 Mesocosm](https://www.mesocosm.im/zh/download) · [在官网了解 MCL](https://www.mesocosm.im/zh/mcl)

## 构建与使用

两段录屏来自同一个 Space：一个在 [Mesocosm](https://www.mesocosm.im/zh/download)（MCL
专用 harness）里构建并运行的围棋教学应用。它使用的结构与本仓参考宿主提供的结构完全
一致。

**构建：Agent 从需求写成可运行的应用。** Agent 读取 Space，修改 MCL 与 MCS 源码，
编译，调用页面动作与服务方法，并检查运行时返回的诊断。录屏里它从一段简短需求出发，
加载 MCL 编写规范，写出页面与服务源码，修掉编译问题，最后汇报验证了什么。预览渲染
的就是它刚改过的同一个 Space，没有单独的构建或部署步骤。

![Agent 在 Mesocosm 中构建 MCL Space：读取需求、加载编写规范、编写并修复页面与服务源码、跑检查并汇报验证结果，右侧预览同步渲染同一个 Space。](assets/mcl-build-loop.gif)

**使用：同一个 Space 就是产品本身。** 它作为普通的围棋课程应用运行：棋盘、标签页、
带已保存进度的课程列表、AI 对练与形势复盘，全部由 Agent 改过的那份源码渲染。

![构建完成的围棋教学 Space 正在使用：棋盘、课程标签页、课程列表、AI 对练与形势复盘。](assets/mcl-use-loop.gif)

## 目录

- [在 Mesocosm 中体验 MCL](#在-mesocosm-中体验-mcl)
- [构建与使用](#构建与使用)
- [为什么需要 MCL](#为什么需要-mcl)
- [MCL、MCS 与 Space](#mclmcs-与-space)
- [如何工作](#如何工作)
- [架构与仓库结构](#架构与仓库结构)
- [快速开始](#快速开始)
- [文档、示例与版本](#文档示例与版本)
- [贡献、安全与许可](#贡献安全与许可)

## 为什么需要 MCL

MCL 回答两个问题：这两个问题会在 Agent 同时参与编写和使用软件时出现。

### 1. AI 成为编程主力后的上下文质量

让 Agent 改一下研究应用里的“逾期发票”卡片。典型栈里，界面在一个组件文件，状态在
另一个，查询在接口服务，含义又在 wiki 里。Agent 只读到其中一块，也只改一块。
它可能改了标题没改筛选条件，或者写了和它一小时前看到的表结构不一致的查询。人
看到的是反复出现、看似合理的修改和新 bug。

MCL 把界面、状态、方法、路由和数据访问写在同一个结构里。Agent 能读到完整上下文，
不用猜；同一份代码也运行着它刚改过的应用。

### 2. Agent 成为软件使用者后的应用上下文

再让 Agent 替用户“把所有逾期发票移到待审核”。它需要知道哪一页显示发票、“逾期”
是什么意思、选中状态在哪里、审核动作调用什么，以及这个动作允许改什么。

截图或手写提示词把这些答案留在应用外面。团队只好维护一套会与产品漂移的旁路文档。
MCL 把应用上下文放进应用本身：界面、状态、方法、路由和数据类型，既是 Agent 读取
的源码，也是运行时执行的同一份代码。

### 设计原则

**Context is code, code is context.**

Agent 需要理解的关于应用的东西，写在运行它的代码里。这份代码足以支持可靠的修改，
改完也能通过运行同一个应用来验证。MCL 优化的是这个循环，不是语法新奇。

MCL 不是聊天框、拖拽式低代码搭建器，也不是套在固定模板外的提示词层。它不替代
React 或 Python，宿主可以继续使用它们。MCL 定义的是应用模型，以及页面、运行时和
渲染器之间的契约。它还不成熟：SDK 0.7.0 是当前基线，DOM 渲染是 Stable，Canvas 是
显式开启的 Preview，Native 渲染是契约 Prototype。

## MCL、MCS 与 Space

| 部分 | 描述什么 |
| :--- | :--- |
| MCL | 声明式页面语言：`<view>`、`<style>` 与页面 `<script>` |
| MCS | 配套服务语言：方法、数据与调度 |
| Space | 包含 `SPACE.md`、`main.mcl`、`main.mcs`、子页与数据的目录 |
| Runtime | 编译源码、执行方法，返回状态与数据补丁 |
| Renderer | 把编译后的 IR 与状态渲染为 DOM、Canvas 或原生表面 |
| 核心 SDK | Python 包 `mcl-sdk` 与 `@mcl/browser-renderer` |

**宿主**负责 Space、存储、账号和挂载点。它实现所需端口并嵌入核心 SDK。本仓的
**参考宿主**通过 loopback 提供文件型 Space，是这套接法的最小可用示例。

### 一个可运行示例

这是 `hello` 示例。`main.mcl` 渲染状态，按钮调用页面方法，页面方法再调用 MCS
服务方法。

```mcl
<view>
[page]
    [heading]
        {"text": "Hello MCL"}
    [text]
        {"id": "greeting", "text": "$self.message"}
    [button]
        {"id": "hello_btn", "text": "Say hello", "onClick": "say_hello"}
</page>
</view>

<script>
state:
    message(String): "Ready"

def say_hello:
    @flow:
        data = await mcs.hello(name="MCL")
        self.message = data["text"]
</script>
```

```mcs
def hello:
    @input:
        name(String): "Name to greet"
    @return:
        text(String): "The greeting"
    @flow:
        return {"text": "Hello, " + name + " from MCS"}
```

页面先显示 `Ready`。点击后调用页面方法 `say_hello`，它通过 `mcs` 调用服务方法
`hello`，返回的状态补丁把 `message` 设为 `Hello, MCL from MCS`。页面方法与服务
方法使用各自的命名空间。

## 如何工作

1. 人或 Agent 修改 Space 源码。
2. SDK 编译页面与服务方法，并报告诊断。
3. 页面动作或直接调用执行方法。
4. 运行时返回方法结果、状态补丁、数据补丁与客户端动作。
5. 渲染器更新视图；人检查结果，Agent 可以查看状态、数据与诊断。

参考宿主没有单独的部署步骤：源码改动下一次编译就会生效。Agent 改代码时用的结构，
和它之后使用应用时读到的结构是同一个，因此编写循环和使用循环共享同一份表示。

运行时契约 2.2.0 支持三种执行模式。缺省是 `compat`：能走结构化解释器的方法走
解释器，其余回退到旧执行器并回报模式；`strict` 只接受结构化子集；`legacy` 恢复
V2 之前的行为。Space 在 `SPACE.md` 中选择模式，宿主可以用 `MCL_RUNTIME_MODE`
改变默认值。

宿主能力是端口，不是环境里的标准库。`http`、`urls`、`files`、`documents`、
`env`、`tasks` 默认拒绝，需要白名单，受限且可审计。见
[运行时文档](https://www.mesocosm.im/zh/docs/mcl/runtime)。

## 架构与仓库结构

```text
host (Spaces, storage, accounts, UI shell)
  ├─ implements the ports it needs
  └─ Python SDK: compile → execute → state/data patches
        ↕ contracts / IR
     browser renderer: IR + state → DOM | Canvas | native surface
```

| 路径 | 内容 |
| :--- | :--- |
| `sdk/` | Python 包 `mcl-sdk`：契约、解析器、编译器、运行时、调度、宿主端口、测试与参考宿主。见 [Python SDK 指南](https://www.mesocosm.im/zh/docs/sdk/python)。 |
| `browser/` | `@mcl/browser-renderer`：浏览器渲染包。见 [渲染器指南](https://www.mesocosm.im/zh/docs/sdk/renderer)。 |
| `contracts/` | 生成的组件契约与渲染器能力矩阵。见 [组件参考](https://www.mesocosm.im/zh/docs/mcl/components)。 |
| `docs/` | 设计说明与公开发布范围。见 [官方文档](https://www.mesocosm.im/zh/docs/mcl)。 |
| `examples/` | 只依赖核心 SDK 的可运行 Space。见 [入门指南](https://www.mesocosm.im/zh/docs/mcl/getting-started)。 |
| `scripts/` | 参考宿主控制、生成物检查、示例验证与仓库卫生检查。见 [参考宿主指南](https://www.mesocosm.im/zh/docs/sdk/reference-host)。 |
| `.github/` | CI、Issue / PR 模板、代码负责人与依赖更新。 |

Python SDK 不 import 任何具体宿主。宿主通过公开接口提供 Space、存储和执行：
`FileSpaceRegistry` 与 `FileSpaceSourceStore`、`SnapshotRepository`、
`DataStorePort`（参考实现为 `InMemoryDataStore`）、`ScheduleService`、能力配置，
以及可选的 Skill、MCP 与 Agent 会话回调。本仓参考宿主是这些部件的可运行示例；
生产宿主还要提供认证、TLS、配额与持久化存储。

## 快速开始

想直接上手？[下载 Mesocosm](https://www.mesocosm.im/zh/download) 体验为 MCL 打造的
专用 harness。下面的步骤从源码安装核心 SDK，适合本地开发。

要求 Python 3.11 或更新版本。只有浏览器包需要 Node.js 20 或 22。

### 1. 从源码安装 SDK

在 registry 首次发布之前，从本仓安装这些包。

```sh
git clone https://github.com/mesocosm-ai/metaverse-construction-language.git
cd metaverse-construction-language
python3.11 -m venv .venv
. .venv/bin/activate
pip install -e 'sdk[dev]'
python -c "import mcl_sdk; print(mcl_sdk.__file__)"
```

Windows 上使用 `.venv\Scripts\activate` 激活环境。

### 2. 启动参考宿主并运行一个 Space

```sh
python -m mcl_sdk.server --spaces-root examples --port 8765
```

在第二个终端：

```sh
curl -s http://127.0.0.1:8765/api/space/spaces
curl -s http://127.0.0.1:8765/api/space/spaces/hello/runtime/start
curl -s -X POST http://127.0.0.1:8765/api/internal/mcl/invoke \
  -H 'content-type: application/json' \
  -d '{"workspaceId":"hello","type":"TRIGGER_ACTION","elementId":"hello_btn","event":"click"}'
```

预期结果：最后一个响应有 `ok: true`，且
`statePatch.message == "Hello, MCL from MCS"`。
[入门指南](https://www.mesocosm.im/zh/docs/mcl/getting-started) 会完整走一遍一个
Space；本仓 `examples/` 目录提供同样结构的可运行示例。要验证全部示例，运行：

```sh
python scripts/verify_examples.py
```

### 3. 运行 SDK 测试与检查

```sh
pytest sdk -q
python sdk/tests/run_golden_cases.py
python scripts/generate-component-contract.py --check
python scripts/generate-renderer-capability.py --check
python scripts/check_repo_hygiene.py
```

### 4. 构建浏览器渲染包

```sh
cd browser
npm ci
npm test
npm run build
```

浏览器包消费 Python 运行时编译出的 IR，不编译原始 MCL 源码。在 registry 发布前，
请通过 workspace 或 `file:` 依赖从本仓安装。渲染器指南见
<https://www.mesocosm.im/zh/docs/sdk/renderer>。

## 文档、示例与版本

- **语言文档：** <https://www.mesocosm.im/zh/docs/mcl>
- **入门与示例：** <https://www.mesocosm.im/zh/docs/mcl/getting-started>
- **核心 SDK 与嵌入文档：** <https://www.mesocosm.im/zh/docs/sdk>
- **Python SDK：** <https://www.mesocosm.im/zh/docs/sdk/python>
- **渲染器：** <https://www.mesocosm.im/zh/docs/sdk/renderer>
- **版本与兼容：** <https://www.mesocosm.im/zh/docs/sdk/compatibility>
- **MCL 介绍页：** <https://www.mesocosm.im/zh/mcl>

当前基线：

| 组件 | 版本 | 状态 |
| :--- | :--- | :--- |
| `mcl-sdk` | 0.7.0 | 当前 SDK |
| `@mcl/browser-renderer` | 1.3.0 | 当前渲染包 |
| 运行时契约 | 2.2.0 | 当前契约 |
| DOM 渲染器 | 默认 | Stable |
| Canvas 渲染器 | 显式开启 | Preview |
| Native surface | 契约原型 | Prototype |

SDK 与渲染包请保持同一基线。不能把更新的契约加载进旧渲染器。契约版本由运行时
广播：`strict` 与 `compat` 使用 2.2.0，`legacy` 使用 2.0.0。

## 贡献、安全与许可

- 阅读 [`CONTRIBUTING.md`](CONTRIBUTING.md) 了解环境、检查与边界。
- 问题与想法：使用 GitHub Discussions。
- 安全报告：按 [`SECURITY.md`](SECURITY.md) 私下提交，不要开公开 issue。
- 社区规范：[`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md)。
- 支持范围与支持版本：[`SUPPORT.md`](SUPPORT.md)。
- 许可：MIT，见 [`LICENSE`](LICENSE)。第三方组件保留各自许可，见
  [`THIRD-PARTY.md`](THIRD-PARTY.md) 与 [`NOTICE`](NOTICE)。
