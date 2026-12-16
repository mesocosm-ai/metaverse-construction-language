# Metaverse Construction Language (MCL)

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![CI](https://github.com/mesocosm-ai/metaverse-construction-language/actions/workflows/ci.yml/badge.svg)](https://github.com/mesocosm-ai/metaverse-construction-language/actions/workflows/ci.yml)
[![Release](https://github.com/mesocosm-ai/metaverse-construction-language/actions/workflows/release.yml/badge.svg)](https://github.com/mesocosm-ai/metaverse-construction-language/actions/workflows/release.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://www.python.org/)
[![Node.js 20 or 22](https://img.shields.io/badge/node-20%20%7C%2022-green.svg)](https://nodejs.org/)
[![SDK 0.7.0](https://img.shields.io/badge/sdk-0.7.0-blue.svg)](https://www.mesocosm.im/docs/sdk/python)
[![Contract 2.2.0](https://img.shields.io/badge/contract-2.2.0-informational.svg)](https://www.mesocosm.im/docs/mcl/runtime)

**English | [简体中文](README.zh-CN.md)**

> **Context is code, code is context.**

![MCL social preview: Context is code, code is context.](assets/social-preview.png)

MCL is an open-source language and core SDK for software that human and Agents
can read, change, run, and verify together. A Space keeps the interface, state,
service methods, routes, data access, and capability calls in one
agent-readable structure. The SDK compiles that structure, executes its methods,
and returns state and data patches for a renderer and for agents.

## Try MCL in Mesocosm

Mesocosm ships a dedicated harness for MCL with a better experience and a
faster path to try MCL's capabilities. One workspace combines Spaces, the MCL
runtime, rendering, and an agent that can write, change, run, and verify the
same application. Try MCL directly in Mesocosm without assembling the SDK,
reference host, and renderer yourself.

[Download Mesocosm](https://www.mesocosm.im/download) · [Explore MCL](https://www.mesocosm.im/mcl)

## Build it, then use it

Both recordings show the same Space: a Go (weiqi) teaching application built and
run in [Mesocosm](https://www.mesocosm.im/download), the MCL harness. It keeps the
same structure the reference host in this repository serves.

**Building: an agent writes the application.** The agent reads the Space, edits
its MCL and MCS sources, compiles them, invokes page actions and service methods,
and checks the diagnostics the runtime returns. In the recording it starts from a
short product brief, loads the MCL authoring guidance, writes the page and
service sources, repairs the compile errors, and reports what it verified. The
preview renders the same Space it just changed, with no separate build or deploy
step.

![An agent building an MCL Space in Mesocosm: it reads a product brief, loads the authoring guidance, writes and repairs the page and service sources, runs the checks, and reports what it verified while the preview renders the same Space.](assets/mcl-build-loop.gif)

**Using: the same Space is the product.** It runs as an ordinary Go course:
board, tabs, a lesson list with saved progress, and an AI practice match with
position review, all rendered from the sources the agent edited.

![The finished Go-teaching Space in use: board, lesson tabs, a lesson list, an AI practice match, and position review.](assets/mcl-use-loop.gif)

## Contents

- [Try MCL in Mesocosm](#try-mcl-in-mesocosm)
- [Build it, then use it](#build-it-then-use-it)
- [Why MCL](#why-mcl)
- [What is MCL, MCS, and Space](#what-is-mcl-mcs-and-space)
- [How it works](#how-it-works)
- [Architecture and repository layout](#architecture-and-repository-layout)
- [Quick start](#quick-start)
- [Docs, examples, and versioning](#docs-examples-and-versioning)
- [Contributing, security, and license](#contributing-security-and-license)

## Why MCL

MCL answers two problems that show up when agents take part in both writing and
using software.

### 1. Context quality when AI writes most of the code

Ask an agent to change the "overdue invoices" card in a research app. In a
typical stack, the interface lives in one component file, state in another, the
query in an API service, and the meaning in a wiki page. The agent reads a slice
and edits only that slice. It changes the label but not the filter, or writes a
query that disagrees with the schema it saw an hour ago. The result is a loop of
plausible fixes, stale assumptions, and new bugs.

MCL writes the interface, state, methods, routes, and data access in one
structure. The agent can read the whole context instead of guessing at it, and
the same code runs the application it changed.

### 2. Application context when an agent is a software user

Now ask the agent to "move every overdue invoice to review" on behalf of a user.
It needs to know which screen shows invoices, what "overdue" means, where the
selection state lives, what the review action calls, and what that action is
allowed to change.

A screenshot or a hand-written prompt leaves those answers outside the
application. Teams then maintain side documents that drift from the product.
MCL makes the application context part of the application: the interface,
state, methods, routes, and data types are the same source an agent reads and
the runtime executes.

### The design principle

**Context is code, code is context.**

Anything an agent must understand about the application is written in the code
that runs it. That code is enough context for a confident change, and the change
is verifiable by running the same application. MCL optimizes for that loop, not
for syntax novelty.

MCL is not a chatbot, a drag-and-drop low-code builder, or a prompt layer over a
fixed template. It does not replace React or Python: a host can use either. MCL
defines the application model and the contract between the page, the runtime,
and the renderer. It is also not finished: SDK 0.7.0 is the current baseline,
DOM rendering is stable, Canvas is an opt-in preview, and native rendering is a
contract prototype.

## What is MCL, MCS, and Space

| Part | What it describes |
| :--- | :--- |
| MCL | The declarative page language: `<view>`, `<style>`, and page `<script>` |
| MCS | The paired service language: methods, data, and schedules |
| Space | A directory with `SPACE.md`, `main.mcl`, `main.mcs`, sub-pages, and data |
| Runtime | Compiles sources, executes methods, and returns state and data patches |
| Renderer | Turns compiled IR and state into DOM, Canvas, or a native surface |
| Core SDK | The Python package `mcl-sdk` plus `@mcl/browser-renderer` |

A **host** owns Spaces, storage, accounts, and the mount point. It implements the
ports it needs and embeds the core SDK. The **reference host** in this repository
serves file-backed Spaces over loopback and is the smallest working example of
that wiring.

### A runnable example

This is the `hello` example. `main.mcl` renders state, a button calls a page
method, and the page method calls an MCS service method.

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

The page starts with `Ready`. A click calls the page method `say_hello`, which
calls the service method `hello` through `mcs`, and the returned state patch sets
`message` to `Hello, MCL from MCS`. Page methods and service methods use separate
namespaces.

## How it works

1. A person or agent edits the Space sources.
2. The SDK compiles the page and service methods and reports diagnostics.
3. A page action or a direct call executes a method.
4. The runtime returns the method result, a state patch, a data patch, and any
   client actions.
5. The renderer updates the view; a person checks it, and an agent can inspect
   state, data, and diagnostics.

There is no separate deployment step in the reference host: a changed source
file is picked up by the next compile. The agent edits the same structure it
later reads when it uses the application, so the authoring and using loops share
one representation.

Runtime contract 2.2.0 supports three execution modes. `compat` is the default:
methods that can run on the structured interpreter do so, and the rest fall back
to the legacy executor with the mode reported. `strict` accepts only the
structured subset, and `legacy` restores the pre-V2 behavior. A Space selects its
mode in `SPACE.md`; a host can change its default with `MCL_RUNTIME_MODE`.

Host capabilities are ports, not ambient standard-library access. `http`,
`urls`, `files`, `documents`, `env`, and `tasks` are deny-by-default, allowlisted,
bounded, and audited. See the
[runtime documentation](https://www.mesocosm.im/docs/mcl/runtime).

## Architecture and repository layout

```text
host (Spaces, storage, accounts, UI shell)
  ├─ implements the ports it needs
  └─ Python SDK: compile → execute → state/data patches
        ↕ contracts / IR
     browser renderer: IR + state → DOM | Canvas | native surface
```

| Path | Contents |
| :--- | :--- |
| `sdk/` | Python package `mcl-sdk`: contracts, parser, compiler, runtime, scheduler, host ports, tests, and the reference host. See the [Python SDK guide](https://www.mesocosm.im/docs/sdk/python). |
| `browser/` | `@mcl/browser-renderer`: the browser rendering package. See the [renderer guide](https://www.mesocosm.im/docs/sdk/renderer). |
| `contracts/` | Generated component and renderer-capability contracts. See the [component reference](https://www.mesocosm.im/docs/mcl/components). |
| `docs/` | Design notes and the public release scope. See the [official documentation](https://www.mesocosm.im/docs/mcl). |
| `examples/` | Runnable Spaces for the core SDK. See the [getting started guide](https://www.mesocosm.im/docs/mcl/getting-started). |
| `scripts/` | Reference-host control, artifact checks, example verification, and repository hygiene. See the [reference host guide](https://www.mesocosm.im/docs/sdk/reference-host). |
| `.github/` | CI, issue and PR templates, code owners, and dependency updates. |

The Python SDK does not import a specific host. A host supplies Spaces, storage,
and execution through the published surfaces: `FileSpaceRegistry` and
`FileSpaceSourceStore`, `SnapshotRepository`, `DataStorePort` (with
`InMemoryDataStore` as the reference adapter), `ScheduleService`, capability
configuration, and optional skill, MCP, and agent-session callbacks. The
reference host is the working example of those pieces; a production host adds
authentication, TLS, quotas, and durable storage.

## Quick start

Prefer a ready-to-use environment? [Download Mesocosm](https://www.mesocosm.im/download)
for its dedicated MCL harness. The steps below install the core SDK from source
for local development.

Requirements: Python 3.11 or newer. Node.js 20 or 22 is needed only for the
browser package.

### 1. Install the SDK from source

Install from PyPI:

```sh
pip install mcl-sdk
```

Until the first registry release, install the packages from this repository.

```sh
git clone https://github.com/mesocosm-ai/metaverse-construction-language.git
cd metaverse-construction-language
python3.11 -m venv .venv
. .venv/bin/activate
pip install -e 'sdk[dev]'
python -c "import mcl_sdk; print(mcl_sdk.__file__)"
```

On Windows, activate with `.venv\Scripts\activate`.

### 2. Start the reference host and run a Space

```sh
python -m mcl_sdk.server --spaces-root examples --port 8765
```

In a second terminal:

```sh
curl -s http://127.0.0.1:8765/api/space/spaces
curl -s http://127.0.0.1:8765/api/space/spaces/hello/runtime/start
curl -s -X POST http://127.0.0.1:8765/api/internal/mcl/invoke \
  -H 'content-type: application/json' \
  -d '{"workspaceId":"hello","type":"TRIGGER_ACTION","elementId":"hello_btn","event":"click"}'
```

Expected result: the last response has `ok: true` and
`statePatch.message == "Hello, MCL from MCS"`. The
[getting started guide](https://www.mesocosm.im/docs/mcl/getting-started) walks
through a complete Space, and the runnable `examples/` directory in this
repository contains the same structure. To verify every example, run:

```sh
python scripts/verify_examples.py
```

### 3. Run the SDK tests and checks

```sh
pytest sdk -q
python sdk/tests/run_golden_cases.py
python scripts/generate-component-contract.py --check
python scripts/generate-renderer-capability.py --check
python scripts/check_repo_hygiene.py
```

### 4. Build the browser renderer

```sh
cd browser
npm ci
npm test
npm run build
```

The browser package consumes compiled IR from the Python runtime; it does not
compile raw MCL source. Install it from this repository through a workspace or
`file:` dependency until a registry release is available. The renderer guide is
at <https://www.mesocosm.im/docs/sdk/renderer>.

## Docs, examples, and versioning

- **Language documentation:** <https://www.mesocosm.im/docs/mcl>
- **Getting started and examples:** <https://www.mesocosm.im/docs/mcl/getting-started>
- **Core SDK and embedding documentation:** <https://www.mesocosm.im/docs/sdk>
- **Python SDK:** <https://www.mesocosm.im/docs/sdk/python>
- **Renderer:** <https://www.mesocosm.im/docs/sdk/renderer>
- **Versioning and compatibility:** <https://www.mesocosm.im/docs/sdk/compatibility>
- **MCL overview:** <https://www.mesocosm.im/mcl>

Current baseline:

| Component | Version | Status |
| :--- | :--- | :--- |
| `mcl-sdk` | 0.7.0 | Current SDK |
| `@mcl/browser-renderer` | 1.3.0 | Current renderer |
| Runtime contract | 2.2.0 | Current contract |
| DOM renderer | default | Stable |
| Canvas renderer | opt-in | Preview |
| Native surface | contract spike | Prototype |

Keep the SDK and renderer on the same baseline. A newer contract loaded into an
older renderer is not supported. The contract version is broadcast by the
runtime: `strict` and `compat` use 2.2.0, and `legacy` uses 2.0.0.

## Contributing, security, and license

- Read [`CONTRIBUTING.md`](CONTRIBUTING.md) for setup, checks, and boundaries.
- Questions and ideas: use GitHub Discussions.
- Security reports: follow [`SECURITY.md`](SECURITY.md); do not open a public
  issue.
- Community standards: [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md).
- Support and supported versions: [`SUPPORT.md`](SUPPORT.md).
- License: MIT, see [`LICENSE`](LICENSE). Third-party components keep their own
  licenses; see [`THIRD-PARTY.md`](THIRD-PARTY.md) and [`NOTICE`](NOTICE).
