# Loom — Complete Project Status

> **Generated:** 2026-12-27  
> **Repository:** `/Users/nitin/Documents/loom copy` (`https://github.com/sri-venkat-22/loom`)  
> **Branch / HEAD:** `main` at `1a44d14` (75 commits total; 2 commits ahead of `origin/main` at `df0bf21`)  
> **Installed version:** `0.88.1.dev63+gdf0bf21de.d20261220`  
> **License:** Apache-2.0  
> **Python support:** 3.10 – 3.14 (local `.venv` runs Python `3.11.8` on macOS Intel `x86_64`)

---

## 1. Executive Summary

**Loom** is an open-source, git-native AI pair programmer and autonomous coding agent that runs inside a git repository from either the **terminal** (`loom`) or a **local browser UI** (`loom --web`).

What has been built to date spans five major layers:
1. **Classic AI Pair Programmer Core** — Multi-provider LLM access via LiteLLM, tree-sitter + PageRank repo map, git auto-commits/undo, auto-lint/test, and classic edit formats (`diff`, `whole`, `udiff`, `patch`, `architect`, `ask`, `context`, `help`).
2. **Autonomous Coding Agent** — Tool-calling loop with 15 built-in tools, 4 permission modes (`ask`, `accept-edits`, `plan`, `bypass`), plan approval (`exit_plan_mode`), allow rules, secret scrubbing, auto-compaction, saved sessions, byte-exact `/rewind` checkpoints, `LOOM.md` memory, MCP client (stdio + streamable HTTP), Google Stitch integration, `PreToolUse`/`PostToolUse`/`Task`/`SubagentStop` hooks, custom slash commands, and web search/fetch.
3. **Parallel Sub-Agents** — `task` tool spawning concurrent child agents with fresh contexts (`explore`, `general`, `plan`, plus user-defined `.loom/agents/*.md`), live nested UI cards, individual cancellation, and transcript inspection (`/tasks`).
4. **Six-Phase `/project` Orchestrator** — End-to-end idea-to-deployment state machine (`Idea Check → Planning → Design → Building → Testing → Launch`) with human approval checkpoints, SQLite + ChromaDB/BM25 shared memory, 3 project templates, test-driven Building (TDD with locked acceptance tests), parallel builders on git worktrees, project reports (MD/HTML/DOCX/PDF), and shipping/rollback via Fly.io and GitHub.
5. **Browser Web UI (`loom --web`)** — FastAPI + WebSocket (`PROTOCOL_VERSION = 1`) backend with a React 19 + TypeScript + Vite 8 + Tailwind 4 + Zustand + Monaco + Shiki frontend, committed pre-built to `loom/web/static/` so pip installs need no Node.js.

---

## 2. Repository Metrics

| Area | Files | Size / Lines |
|---|---:|---:|
| `loom/` (all Python) | 137 | 40,997 lines |
| `loom/coders/` (Python) | 38 | 8,855 lines |
| `loom/web/backend/` (Python) | 11 | 2,333 lines |
| `loom/web/frontend/src/` (`.ts`, `.tsx`, `.css`) | 34 | 5,644 lines |
| `loom/web/static/` (built frontend bundle) | 139 | 6.52 MB |
| `loom/docs/` (user documentation) | 18 | 3,722 lines |
| `loom/templates/` (project skeletons + `template.yml`) | 44 | 857 lines |
| `loom/queries/` (tree-sitter `.scm` tag queries) | 58 | 2,271 lines |
| `tests/basic/` | 60 | 25,034 lines |
| `tests/web/` | 12 | 2,192 lines |
| `tests/browser/` | 5 | 565 lines |
| `tests/help/` | 1 | 134 lines |
| `tests/scrape/` | 2 | 315 lines |
| `scripts/` (`.py`, `.sh`) | 8 | 1,376 lines |
| `benchmark/` (untracked/ignored harness) | 12 | 2,227 lines |
| `docs/learn/` (untracked/ignored study docs) | 27 | 5,288 lines |
| `.github/workflows/` | 7 | 377 lines |
| **Total test functions (`def test_`)** | — | **1,555** |

*Note:* Loom is distributed **only from GitHub** — the `loom` package on PyPI is an unrelated project. Never run `pip install loom`.

---

## 3. Git History, Tags, Branches & Working Tree Status

### 3.1 Tags
- `v0.87.0` (`df6af1d`)
- `v0.87.1.dev` (`9e9cef9`)
- `v0.88.0` (`95bbefa`)
- `v0.88.1.dev` (`66c06a5`)

### 3.2 Branches
| Branch | HEAD | Relation to `main` | Summary |
|---|---|---|---|
| `main` *(current)* | `1a44d14` | ahead 2 of `origin/main` (`df0bf21`) | Active branch with all core, agent, orchestrator, web UI, sub-agent, and security features |
| `terminal-ui` | `2efdf50` | unmerged (on `origin/terminal-ui`) | Themed terminal UI (`loom/tui/` — theme with `.loom/theme.toml`, palette, widgets, status line, `/effort`, `/cost`, 33 files, +4,258/−294) |
| `pipeline-roadmap` | `1dda9cd` | unmerged (local only) | Planning doc (`ROADMAP.md`, 303 lines) for structured phase results, feasibility rubric, pivot step, research tools, declarative pipeline graph |
| `claude/cranky-cartwright-64bc78` | `66c06a5` | stale worktree | Points to old path `/Users/srivenkatreddy/Downloads/loom/.claude/worktrees/cranky-cartwright-64bc78` |

### 3.3 Development Timeline (`main`, 75 commits)
| Milestone | Key Commits | What Was Built |
|---|---|---|
| **Base Import** | `386b5ff` → `9e9cef9` | Imported Apache-2.0 pair-programmer codebase renamed to Loom; tagged `v0.87.0` |
| **Agent Mode (`v0.88.0`)** | `72038a3` → `95bbefa` | Tool-calling loop, permissions, allow rules, sessions, auto-compaction, MCP client, hooks, custom commands, `LOOM.md`, NVIDIA NIM defaults, `~/.loom/credentials.json`, thinking token support, Windows CI fixes |
| **Six-Phase Orchestrator** | `fc1224b`, `0ca7ec9`, `7b7c23c`, `33467c2` | 6-phase `/project` state machine, hardening, bypass mode, approval checkpoints, SQLite + ChromaDB/BM25 shared memory |
| **Bedrock Tuning** | `299271a`, `f5f7b22` | Disabled temperature, capped output (`max_tokens: 8192`), and fail-fast streaming timeouts for `bedrock/global.moonshotai.kimi-k3` and `bedrock/deepseek.v3.2` |
| **Web UI (`loom --web`)** | `74456db` → `bef5c2e` | FastAPI backend, WebSocket protocol, React UI, tool cards, inline diffs, slash menu, phase breadcrumb, checkpoints, side pane (files, Monaco, terminal, memory, model), sessions sidebar, changes pane, Markdown, `⌘K` palette, light/dark themes, committed `loom/web/static/` |
| **Dashboard, Metrics & Reports** | `90bc9a9` → `bb6e1c6` | Per-phase run logging (time, cost, tokens, commits), design-specified test commands, `/project report` (MD/HTML/DOCX/PDF), dashboard timeline API & UI |
| **Templates, TDD & Parallel Builders** | `e477219` → `e9a7542` | 3 templates (`python-cli`, `fastapi-react`, `ml-pipeline`), TDD spec mode + locked acceptance tests, Design YAML work plan, git worktree parallel builders with thread-safe IO/WAL, lane UI, Windows process-tree cleanup |
| **Shipping & Rollback** | `764bec2`, `e4422ff` | `/project ship` (Fly.io via `flyctl`, GitHub PR/release via `gh`), `/project rollback`, local checks, typed confirmation, dashboard/report deployment display |
| **Plan Mode, Rewind, Web & Stitch** | `ad19755` → `bbd24e0` | `exit_plan_mode` plan approval, `/rewind` byte-exact snapshots, `web_search` + SSRF-safe `web_fetch`, Google Stitch built-in MCP + `save_stitch_screen` |
| **Sub-Agents** | `d332403` → `d2a3da7` | `task` tool, built-in `explore`/`general`/`plan`, custom `.loom/agents/*.md`, parallel task execution, rolling terminal board + deadlock fix, live nested web UI Task cards, context compaction at 64k, phase sub-agent support |
| **Cleanup & Hardening** | `5777c21` → `df0bf21` | Removed dead coders/helpers, stopped tracking `benchmark/`, `loom/gui.py`, `.claude/worktrees/`, `docs/learn/`, removed `--gui` and `browser` extra, `--no-ext-diff`, preserved file modes on atomic writes, masked secrets in logs/`/settings`, project-config approval gate (`PROJECT_SAFE_OPTIONS`), EOF answers "no" on prompts, README rewrite |
| **Local Auto-Commits** | `3a9b588`, `1a44d14` | Created/edited `landing.html` (454 lines) on `main` via Loom (`bedrock/global.moonshotai.kimi-k3`) during a test run inside this repo |

### 3.4 Uncommitted Working Tree Changes (33 modified + 2 untracked files)
There are **+879 / −98 lines** of uncommitted security hardening and regression fixes currently sitting in the working tree (not yet committed):
- **`loom/checkpoints.py`** (+88/−?): Added `drop_ignored()` and `ignored_at()` so `/rewind` respects both current `.gitignore` and the checkpoint's `.gitignore` (preventing accidental deletion of un-snapshotted ignored files).
- **`loom/coders/base_coder.py`**: Blocks reading tracked symlinks pointing outside the project; adds `edit_risk()` requiring explicit user yes (even under `--yes-always`) for protected/out-of-project files.
- **`loom/coders/patch_coder.py`**: Adds `file_lines()` helper and applies protected/outside-project approval checks to patch targets; accompanied by new untracked **`tests/basic/test_patch_coder.py`**.
- **`loom/commands.py`**: Prevents leading `!`/`/` in forwarded messages from being executed as commands (`preproc` guard); adds `--no-ext-diff` to git diff calls.
- **`loom/linter.py`**: Passes `--` separator / guards so files named like CLI flags (e.g. `--output-file=x.py`) aren't interpreted as linter flags.
- **`loom/main.py`**: Tightened `PROJECT_SAFE_OPTIONS` & `PROJECT_SAFE_ENV` (`LOOM_*` only — non-`LOOM_*` variables in a project `.env` now wait for approval); added `home_in_project()`, `trusted_env_files()`, `hold` parameter in `load_credentials_file()`; resets environment when switching repos; guards session folder against symlinks.
- **`loom/onboarding.py`**: Added `save_oauth_key()` to tighten file permissions on `~/.loom/oauth-keys.env` (older Loom created it world-readable).
- **`loom/permissions.py` & `loom/tools.py`**: Added `is_secret()` (reading `.env`/secret files asks even in accept-edits/plan mode; `grep` skips them unless allowed); fixed shell `#` comment parsing in `split_command()`; added `strict=False` to `read_text_file()`.
- **`loom/project_templates.py`**: Added `stays_inside()` path-traversal check to `copy_skeleton()`.
- **`loom/repo.py`**: Safe custom `--commit-prompt` formatting (avoids `str.format` crashes on template braces).
- **`loom/repomap.py`**: Moved tags cache from project directory to `~/.loom/caches` (`TAGS_CACHES`, `tags_cache_path()`) so a cloned repo cannot ship a malicious pickled diskcache; accompanied by new untracked **`tests/conftest.py`** redirecting caches to `tmp_path` during tests.
- **`loom/sessions.py`**: Added `checked_checkpoints()` and `checked_plan()` validation so tampered session JSON cannot trigger arbitrary folder deletion during pruning.
- **`loom/web/backend/app.py`**: Added `SECURITY_HEADERS` middleware (`X-Frame-Options: DENY`, `Content-Security-Policy: frame-ancestors 'none'`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`).
- **`loom/worktrees.py`**: Added `safe_folder()`, `deletable()`, and `make_worktrees_dir()` checks before creating/deleting worktree directories.
- **`docker/Dockerfile`**: Changed `ENV HOME=/app` to `ENV HOME=/home/appuser` so mounted repos cannot impersonate user-trusted `~/`.
- **Docs & tests updated:** `loom/docs/{agent,config,models}.md`, 13 modified `tests/basic/*.py` files, and `tests/web/test_app.py`.

---

## 4. Complete Architecture & Module Inventory

### 4.1 Core Package (`loom/`)
| Module | Responsibility |
|---|---|
| `__init__.py`, `__main__.py`, `_version.py` | Package version (`setuptools_scm`) and `python -m loom` entry point |
| `main.py` | CLI bootstrap: option parsing, `.env`/`credentials.json` loading, project-config trust gate, IO/model/repo/session/MCP/hooks setup, coder loop, `--web` startup |
| `args.py`, `args_formatter.py` | `configargparse` CLI flags (`LOOM_*` env vars + YAML config) and Markdown/YAML/dotenv formatters |
| `io.py`, `display.py`, `mdstream.py`, `esc.py`, `waiting.py` | Terminal IO, Rich streaming Markdown, spinner, Esc interrupt listener |
| `models.py`, `llm.py`, `sendchat.py`, `openrouter.py`, `onboarding.py` | LiteLLM wrapper (lazy import), model metadata/aliases/settings, key checks, prompt caching, OpenRouter OAuth, default model picker |
| `commands.py`, `custom_commands.py` | All built-in `/slash` commands + Markdown custom commands from `.loom/commands/` and `~/.loom/commands/` |
| `repo.py`, `repomap.py`, `linter.py`, `run_cmd.py`, `diffs.py` | GitPython wrapper (`--no-ext-diff`, attribution, dirty commits, `/undo`), tree-sitter + PageRank repo map (58 `.scm` queries), isolated flake8/custom linting, PTY shell runner (`/run`), diff rendering |
| `tools.py` | All 15 built-in agent tools + MCP tool adapter, secret-scrubbed `bash` subprocess runner, truncation & line paging |
| `permissions.py` | Modes (`ask`, `accept-edits`, `plan`, `bypass`), glob/prefix allow rules, protected paths, secret-file detection, project rule approvals |
| `sessions.py`, `history.py`, `checkpoints.py`, `plans.py` | Saved conversations (`.loom.sessions/*.json`), chat summarization, byte-exact `/rewind` snapshots on private git index, plan mode artifacts (`.loom/plans/`) |
| `mcp.py`, `stitch.py`, `hooks.py` | Hand-written JSON-RPC MCP client (stdio + streamable HTTP), Google Stitch built-in MCP server & screen saver, shell hooks (`PreToolUse`, `PostToolUse`, `Task`, `SubagentStop`) |
| `subagents.py`, `subagent_io.py` | `task` tool, built-in & custom `.loom/agents/*.md` agent types, threaded parallel execution, rolling terminal display |
| `websearch.py`, `webfetch.py`, `scrape.py` | `web_search` (Brave, Tavily, SearXNG, DuckDuckGo), SSRF-hardened `web_fetch`, Playwright/BeautifulSoup/pandoc scraping |
| `orchestrator.py`, `phases.py`, `memory.py` | Six-phase `/project` state machine, phase definitions & verdict/command parsers, SQLite (`project.db`) + ChromaDB/BM25 shared memory |
| `tdd.py`, `workplan.py`, `parallel.py`, `workers.py`, `worktrees.py` | TDD spec-mode acceptance test locking & retry loop, YAML work-package parser, wave-based parallel builders in `.loom/worktrees/`, thread-safe worker IO |
| `project_templates.py`, `project_report.py`, `ship.py` | Template loader & skeleton copier, Markdown/HTML/DOCX/PDF report generator, `/project ship` & `/project rollback` |
| `deploy/__init__.py`, `deploy/fly.py`, `deploy/github.py` | Deployment provider abstraction: Fly.io (`flyctl`) and GitHub (`gh` PR/release) |
| `analytics.py`, `versioncheck.py`, `report.py`, `format_settings.py` | Inert-by-default analytics, GitHub Releases update check, crash issue reporter, secret masking |
| `editor.py`, `copypaste.py`, `voice.py`, `watch.py`, `watch_prompts.py` | External `$EDITOR`, clipboard image/text paste, Whisper `/voice`, file watcher (`AI!` / `AI?`) |
| `help.py`, `urls.py`, `utils.py`, `exceptions.py`, `deprecated.py`, `prompts.py`, `reasoning_tags.py`, `special.py`, `dump.py` | `/help` RAG over `loom/docs/`, docs URLs, utilities, exceptions, reasoning tag extraction |
| `gui.py` *(untracked leftover)* | Legacy Streamlit UI — no longer wired to CLI (`--gui` removed) |

### 4.2 Coders (`loom/coders/`)
15 classes exported from `loom/coders/__init__.py`:
- **Agent & orchestration:** `AgentCoder`, plus `PhaseCoder` (`phase_coder.py`) and `SubagentCoder` (`subagent_coder.py`)
- **Classic edit formats:** `EditBlockCoder`, `EditBlockFencedCoder`, `WholeFileCoder`, `PatchCoder`, `UnifiedDiffCoder`, `UnifiedDiffSimpleCoder`
- **Architect / Editor:** `ArchitectCoder`, `EditorEditBlockCoder`, `EditorWholeFileCoder`, `EditorDiffFencedCoder`
- **Read-only / helper modes:** `AskCoder`, `ContextCoder`, `HelpCoder`
- Supporting modules: `base_coder.py`, `chat_chunks.py`, `search_replace.py`, `shell.py`, and paired `*_prompts.py` files.

### 4.3 Web Backend (`loom/web/backend/`)
11 Python files:
- `server.py` — Runs `uvicorn` on a daemon thread bound strictly to `127.0.0.1` (default port `8765`), keeping the `Coder` on the main thread so `Ctrl+C` / `Esc` work identically to CLI.
- `app.py` — FastAPI app, localhost `TrustedHostMiddleware`, origin checks, security headers middleware, `/api/health`, static SPA serving from `loom/web/static/`.
- `api.py` — REST endpoints (see Section 5.6).
- `protocol.py` — WebSocket protocol contract (`PROTOCOL_VERSION = 1`).
- `session.py`, `webio.py`, `transcript.py`, `changes.py`, `project.py`, `tasks.py` — Web session state, `WebIO` bridge, message replay, git diff computation, read-only SQLite dashboard timeline watcher, sub-agent task streaming.

### 4.4 Web Frontend (`loom/web/frontend/src/`)
Stack: **React 19.3, TypeScript 7, Vite 8.3, Tailwind CSS 4.3, Zustand 5, Monaco Editor 0.57, Shiki 4.5, react-markdown + remark-gfm, Geist Sans, JetBrains Mono**.
- **19 Components:** `Chat`, `Composer`, `Messages`, `Markdown`, `DiffView`, `MonacoView`, `ToolCard`, `TaskCard`, `PlanCard`, `CheckpointCard`, `PhaseBreadcrumb`, `ProjectDashboard`, `RewindDialog`, `SidePane`, `PaneParts`, `Sidebar`, `SlashMenu`, `StatusLine`, `Buttons`.
- **9 Lib modules:** `api.ts`, `asks.ts`, `changes.ts`, `highlight.ts`, `localCommands.ts`, `protocol.ts`, `socket.ts`, `theme.ts`, `web.ts`.
- **2 Zustand stores:** `store/session.ts`, `store/ui.ts`.
- **Styles & entry:** `main.tsx`, `App.tsx`, `monaco.d.ts`, `styles/index.css`.

---

## 5. Detailed Feature Status

### 5.1 Built-in Agent Tools (15 + MCP)
From `loom/tools.py` (`TOOLS`):
1. `read_file` — Numbered, paged file reading (up to line limit; asks on secret files)
2. `list_dir` — Directory listing
3. `glob` — Pattern matching skipping `.gitignore`
4. `grep` — Python regex content search (skips ignored, binary, and secret files)
5. `edit_file` — Exact unique search/replace edits (preserves file mode)
6. `write_file` — Full file creation/overwrite (preserves existing mode)
7. `bash` — Shell execution in project root (2-min timeout, own process group, secrets scrubbed via `scrub_env()`)
8. `todo_write` — Persistent live to-do list (`/todos`)
9. `recall` — Semantic/keyword search over `/project` shared memory
10. `record_decision` — Logs architectural/product decisions to SQLite + memory index
11. `exit_plan_mode` — Presents Markdown plan for user approval (`plan` mode)
12. `web_search` — Web search via Brave, Tavily, SearXNG, or DuckDuckGo fallback
13. `web_fetch` — Fetches web pages as Markdown with private/loopback IP SSRF protection
14. `save_stitch_screen` — Saves designed UI screens/assets from Google Stitch MCP
15. `task` — Spawns parallel or sequential sub-agents (`explore`, `general`, `plan`, custom)
16. **Dynamic MCP tools** — `mcp__<server>__<tool>` from any connected stdio or streamable-HTTP MCP server

### 5.2 Permission System & Security Controls
- **4 Modes:** `ask` (default), `accept-edits`, `plan` (read-only → `exit_plan_mode`), `bypass` (`Shift+Tab` cycles modes).
- **Allow rules:** `bash(pytest*)`, `edit(tests/**)`, `web_fetch(domain:docs.python.org)`, `mcp(SERVER)`.
- **Protected & secret files:** `.git/` and `.loom*` always require explicit approval; `.env`/secret files trigger prompts on read and are skipped by `grep`.
- **Untrusted repo protection:** Project-level `.loom.conf.yml` options outside `PROJECT_SAFE_OPTIONS`, non-`LOOM_*` `.env` vars, `.loom.permissions.json`, `.mcp.json`, `.loom/hooks.json`, `.loom/agents/`, and project model metadata/settings files require one-time approval stored by SHA-256 digest in `~/.loom/*-approvals.json`.
- **Command & web hardening:** Secret scrubbing in `bash`, `--no-ext-diff` in git diffs, localhost-only binding with `TrustedHostMiddleware` + CSP/X-Frame-Options headers on `--web`, SSRF guard in `web_fetch`.

### 5.3 Six-Phase `/project` Orchestrator (`loom/phases.py`)
| # | Phase (`key`) | Output Document | Tools | Writable Scope | Verdict |
|---|---|---|---|---|---|
| 1 | Idea Check (`idea`) | `loom-project/1-idea-report.md` | read, web, write, memory, task, `todo_write` | Document only | `GO` / `GO WITH CHANGES` / `NO-GO` |
| 2 | Planning (`planning`) | `loom-project/2-prd.md` | read, web, write, memory, task, `todo_write` | Document only | — |
| 3 | Design (`design`) | `loom-project/3-architecture.md` | read, web, write, memory, `stitch`, task, `todo_write` | Document only | — |
| 4 | Building (`building`) | `loom-project/4-build-summary.md` | All tools + MCP (`None`) | All files (`None`) | — |
| 4a | Acceptance Tests (`SPEC`) | `loom-project/4a-acceptance-tests.md` | read, write, memory, `bash`, `todo_write` | `TEST_FILES` globs | TDD locked |
| 5 | Testing (`testing`) | `loom-project/5-test-report.md` | read, write, memory, task, `bash`, `todo_write` | `TEST_FILES` globs | `PASS` / `FAIL` |
| 6 | Launch (`launch`) | `loom-project/6-deployment.md` | read, write, memory, `bash`, `todo_write` | `DEPLOYMENT_FILES` globs | — |

- **Built-in Templates (`loom/templates/`):**
  - `python-cli` — `src/` layout, `argparse`, `pyproject.toml`, `pytest`
  - `fastapi-react` — FastAPI (`api/`) + React/Vite/TypeScript (`web/`) in a single container
  - `ml-pipeline` — Config-driven scikit-learn pipeline (`data`, `features`, `train`, `evaluate`)
- **Shared Memory (`loom/memory.py`):** SQLite source of truth (`.loom/memory/project.db`, WAL mode) + optional ChromaDB vector index with automatic BM25 keyword fallback.
- **Parallel Builders (`loom/parallel.py`, `loom/worktrees.py`, `loom/workplan.py`):** Scaffold → dependency-ordered waves of builders in `.loom/worktrees/<id>` (default `--build-workers 3`) → sequential merge with Integrator conflict resolution → final integration test pass.
- **Reports (`loom/project_report.py`):** Markdown (zero extra deps), HTML, DOCX (via `pandoc` + `report-reference.docx`), PDF (via `pandoc` + PDF engine such as `typst`).
- **Deploy (`loom/ship.py`, `loom/deploy/`):** `/project ship [fly] [--pr|--release]` and `/project rollback` with local checks and typed app-name confirmation (blocked unattended unless `--allow-deploy`).

### 5.4 Sub-Agents (`loom/subagents.py`)
- Built-in types: `explore` (read-only search), `general` (all tools except `task`), `plan` (read-only planning).
- Custom types: Markdown files with YAML front matter in `.loom/agents/` or `~/.loom/agents/`.
- Parallel threads (`--max-parallel-tasks 4`), per-sub-agent step cap (`--subagent-max-steps 40`), optional budget (`--subagent-budget`), automatic context compaction at 64k tokens, saved transcripts (`/tasks [N]`), and `Task` / `SubagentStop` hooks.

### 5.5 Slash Commands (`loom/docs/commands.md`)
56 built-in commands: `/add`, `/agent`, `/agents`, `/architect`, `/ask`, `/chat-mode`, `/clear`, `/code`, `/commit`, `/compact`, `/context`, `/copy`, `/copy-context`, `/diff`, `/drop`, `/edit`, `/editor`, `/editor-model`, `/exit`, `/git`, `/help`, `/hooks`, `/lint`, `/load`, `/ls`, `/map`, `/map-refresh`, `/mcp`, `/model`, `/models`, `/multiline-mode`, `/ok`, `/paste`, `/permissions`, `/plan`, `/project`, `/quit`, `/read-only`, `/reasoning-effort`, `/report`, `/reset`, `/resume`, `/rewind`, `/run` (`!`), `/save`, `/sessions`, `/settings`, `/tasks`, `/test`, `/think-tokens`, `/todos`, `/tokens`, `/undo`, `/voice`, `/weak-model`, `/web` — plus custom `.loom/commands/*.md` and web-UI-only `/phase`, `/dashboard`, `/files`, `/memory`, `/terminal`, `/theme`.

### 5.6 Web UI API & WebSocket Protocol
**REST Endpoints (`loom/web/backend/api.py` + `app.py`):**
- `GET /api/health` — `{ok, version, protocol}`
- `GET /api/files` — project files, in-chat files, read-only files
- `GET /api/file?path=...` — file contents (1 MB cap, binary detection)
- `GET /api/memory?q=...` — search shared memory or list decisions
- `GET /api/sessions` — saved conversations (up to 50)
- `GET /api/checkpoints/{checkpoint_id}` — file delta for `/rewind` dialog
- `GET /api/changes?base=session|branch` — diffs vs session start or branch base
- `GET /api/project/timeline` — full `/project` dashboard timeline
- `GET /api/project/phase/{key}/diff?run=N` — commit diff for a phase run
- `GET /api/project/report?format=md|html|docx|pdf` — downloadable report
- `GET /api/models` — model alias list for picker

**WebSocket (`/ws`, `PROTOCOL_VERSION = 1`):**
- **18 Server → Browser events:** `session`, `conversation`, `user`, `turn_start`, `turn_end`, `assistant_delta`, `assistant_end`, `system`, `tool_start`, `tool_output`, `tool_end`, `diff`, `ask`, `ask_resolved`, `terminal`, `timeline`, `checkpoints`, `task`.
- **5 Browser → Server events:** `input`, `answer`, `cancel`, `mode`, `stop_task`.
- Parallel builder events include `worker`; sub-agent events include `agent_id` and `parent_id`.

### 5.7 Models & Providers
- Uses LiteLLM (`1.82.3`) for Anthropic, OpenAI, Google Gemini, DeepSeek, NVIDIA NIM, OpenRouter, AWS Bedrock, xAI, Ollama, and any OpenAI-compatible server.
- Key sources (in load order): environment → `~/.loom/credentials.json` → `~/.loom/oauth-keys.env` → `.env` (home → git root → cwd → `--env-file`) → CLI `--api-key` / `--set-env`.
- Pre-configured model aliases in `loom/docs/model-aliases.md`: `sonnet`, `haiku`, `opus`, `4`, `4o`, `4-turbo`, `35turbo`, `35-turbo`, `3`, `deepseek`, `flash`, `flash-lite`, `quasar`, `r1`, `gemini-2.5-pro`, `gemini-3-pro-preview`, `gemini`, `gemini-exp`, `grok3`, `optimus`, `nemotron`, `nemotron-super`, `deepseek-flash`, `gemini-3.1`.
- *Note:* Bare names like `kimi` are **not** aliases; full `provider/model` names are required (e.g. `bedrock/global.moonshotai.kimi-k3` or `openrouter/moonshotai/kimi-k2`).

---

## 6. Dependencies, Packaging & CI/CD

### 6.1 Optional Extras (`pyproject.toml`)
| Extra | File | Contents | Local `.venv` Status |
|---|---|---|---|
| *(base)* | `requirements.txt` | `litellm`, `fastapi`, `GitPython`, `tree-sitter*`, `rich`, `prompt_toolkit`, `networkx`, `scipy`, `pypandoc`, `beautifulsoup4`, `sounddevice`, `soundfile`, `pydub`, `pillow`, `pexpect`, `psutil`, `diskcache`, `watchfiles`, `flake8`, etc. | **Installed** (0 missing for Python 3.11) |
| `web` | `requirements/requirements-web.txt` | `uvicorn[standard]` (`websockets`, `uvloop`, `httptools`, `watchfiles`) | **Installed** |
| `memory` | `requirements/requirements-memory.txt` | `chromadb>=1.0`, `numpy` | **Not installed** (see §8.1) |
| `help` | `requirements/requirements-help.txt` | `llama-index-embeddings-huggingface`, `torch`, `scikit-learn`, `numpy` | Not installed |
| `playwright` | `requirements/requirements-playwright.txt` | `playwright` | Not installed |
| `dev` | `requirements/requirements-dev.txt` | `pytest`, `pytest-cov`, `pytest-env`, `pre-commit`, `uv`, `codespell`, `matplotlib`, `pandas`, etc. | Not installed |

### 6.2 Packaging
- `pyproject.toml` uses `setuptools` + `setuptools_scm` (writes `loom/_version.py`).
- `MANIFEST.in` bundles `loom/web/static/` into wheels/sdists while excluding `loom/web/frontend/` and `loom/docs/images/`.
- Entry point: `loom = "loom.main:main"`.

### 6.3 GitHub Actions (`.github/workflows/`)
1. `ubuntu-tests.yml` — Test matrix Python `3.10`–`3.14` on Ubuntu (installs `libportaudio2` + `pandoc`, runs `pytest` with `LOOM_ANALYTICS=false`).
2. `windows-tests.yml` — Test matrix on Windows.
3. `web-frontend.yml` — Node 22: `npm ci`, `npm run format:check`, `npm run build`, verifies committed `loom/web/static/` matches source.
4. `pre-commit.yml` — Runs `black`, `isort`, `flake8`, `codespell`.
5. `docker-build-test.yml` — Builds Docker images on push/PR.
6. `docker-release.yml` — Manual workflow pushing to `ghcr.io/sri-venkat-22/loom{,-full}`.
7. `release.yml` — Triggered by `vX.Y.Z` tag; builds wheel/sdist and publishes GitHub Release.

### 6.4 Helper Scripts (`scripts/`)
`check_agent_models.py`, `clean_metadata.py`, `gen_docs.py` (regenerates `options.md`, `commands.md`, `model-aliases.md`), `make_report_reference.py`, `pip-compile.sh` (uses `uv`), `tsl_pack_langs.py`, `versionbump.py`.

---

## 7. Documentation Inventory

- **User docs (`loom/docs/`, 18 files, indexed by `/help`):** `agent.md`, `commands.md` *(gen)*, `config.md`, `custom-commands.md`, `git.md`, `hooks.md`, `index.md`, `lint-test.md`, `mcp.md`, `model-aliases.md` *(gen)*, `models.md`, `options.md` *(gen)*, `project.md`, `sessions.md`, `subagents.md`, `troubleshooting.md`, `usage.md`, `web.md`.
- **Internal study docs (`docs/learn/`, 27 files, git-ignored):** Deep-dive snapshot written against an earlier commit (`d2a3da7`) — useful for orientation, but predates `--gui` removal and latest security fixes.

---

## 8. Known Issues, Gaps & Local Environment Notes

1. **Intel macOS (`x86_64`) `memory` extra conflict:** `requirements/requirements-memory.txt` pins `onnxruntime==1.30.0 ; python_full_version >= '3.11'`, but PyPI only ships `onnxruntime` up to `1.23.2` for macOS `x86_64`. Loom runs cleanly without ChromaDB using its built-in BM25 keyword fallback.
2. **AWS Bedrock bearer token setup:**
   - `boto3` is **not** installed in `.venv` (LiteLLM imports `botocore` even when using `AWS_BEARER_TOKEN_BEDROCK`). Install with `pip install boto3`.
   - `loom/models.py` and `litellm.validate_environment()` (v1.82.3) only recognize `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, and `AWS_PROFILE` — not `AWS_BEARER_TOKEN_BEDROCK` — so startup may warn about missing AWS keys and requires an explicit `--model bedrock/<id>`.
   - `/Users/nitin/.loom/credentials.json` should contain `AWS_BEARER_TOKEN_BEDROCK` and `AWS_REGION_NAME` (or `AWS_REGION`).
3. **Accidental commits on `main`:** Commits `3a9b588` and `1a44d14` added/edited `landing.html` (454 lines) directly inside the Loom source repo.
4. **Stale references & leftover files:**
   - `docker/Dockerfile` (`loom-full` target, line 43) still references the removed `browser` extra (`loom[help,browser,playwright]`). Use `--target loom` when building Docker images.
   - `loom/gui.py` still sits on disk (git-ignored leftover Streamlit UI; `--gui` was removed).
   - `HISTORY.md` still mentions `.loom/project.json` under `main branch`, though state moved to `.loom/memory/project.db` (SQLite).
   - `CONTRIBUTING.md` says to install `pip-tools`, while `scripts/pip-compile.sh` uses `uv`.
   - `loom/args.py` help text for `--upgrade` mentions PyPI even though Loom is GitHub-only.
5. **Optional CLI tools not installed on this Mac:** `pandoc` (DOCX/PDF reports & scraping tests), `gh` (GitHub PR/release shipping), `flyctl` (Fly.io deploys), `ffmpeg` (`/voice` audio conversion), `portaudio` (if needed by `sounddevice`).
6. **Testing note:** `pytest` / `pytest-env` are not installed in the recreated `.venv`. When running tests after installing `dev`, set `LOOM_ANALYTICS=false` explicitly if `pytest-env` is absent.
7. **Uncommitted working tree:** 33 modified files + 2 untracked test files (`tests/basic/test_patch_coder.py`, `tests/conftest.py`) contain important security fixes awaiting commit.

---

## 9. Quick Command Reference

```bash
# Activate local venv (note space in folder name)
cd "/Users/nitin/Documents/loom copy"
source .venv/bin/activate

# Install core + web (already installed in current .venv)
pip install -e ".[web]"

# Optional extras
pip install boto3                                  # required for AWS Bedrock
pip install -e ".[dev]"                            # pytest, pre-commit, codespell, uv
pip install -e ".[playwright]" && python -m playwright install chromium
pip install -e ".[help]"                           # /help local embeddings
pip install "chromadb>=1.0" "onnxruntime<=1.23.2"  # Intel Mac semantic memory workaround

# Run Loom (Web UI / CLI)
loom --web --model bedrock/global.moonshotai.kimi-k3
loom --web --model openrouter/moonshotai/kimi-k2
loom --web --port 9000 --no-browser
loom --verbose --exit                              # verify config & loaded keys

# Run Loom inside a separate project repo
cd /path/to/your/project
"/Users/nitin/Documents/loom copy/.venv/bin/loom" --web --model <provider/model>

# Frontend dev & rebuild (only when editing loom/web/frontend/)
cd "/Users/nitin/Documents/loom copy/loom/web/frontend"
npm ci && npm run build     # updates loom/web/static/
npm run dev                 # http://127.0.0.1:5173/ (proxies to 127.0.0.1:8765)

# Run tests (after installing .[dev])
LOOM_ANALYTICS=false pytest tests/basic
LOOM_ANALYTICS=false pytest tests/web
LOOM_ANALYTICS=false pytest
```
