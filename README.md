<div align="center">

# Threads Ops

**A self-hosted operations console for Threads (Meta).**

Stealth multi-account login · scheduled nurturing · seeding campaigns · anonymous public-account monitoring with DingTalk + AI.

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Vue 3](https://img.shields.io/badge/Vue-3-4FC08D?logo=vuedotjs&logoColor=white)](https://vuejs.org/)
[![PRs Welcome](https://img.shields.io/badge/PRs-welcome-brightgreen.svg)](#contributing)

简体中文：一套自托管的 Threads 运营控制台 —— 指纹浏览器多账号登录、定时养号、种草投放、公开账号匿名监控并推送钉钉（含 AI 建议评论）。

</div>

---

## ✨ Features

- 🕵️ **Stealth multi-account login** — drives a fingerprint browser (Playwright-compatible) so each account keeps an isolated, persistent profile. Per-account SOCKS5 proxy support.
- 🌱 **Seeding campaigns** — search → filter relevant posts → generate human-sounding promotional comments from a **campaign profile**, then publish. Fully profile-driven; swap brands by swapping the profile.
- 💤 **Nurturing (养号)** — keep accounts warm with scheduled browsing, likes, and replies, paced by your active-hours windows.
- 📅 **Operations scheduler** — set "N actions/day within active hours" and a single global queue auto-distributes the work across one shared browser (no overlap, watchdog-protected).
- 📡 **Anonymous monitoring** — watch any public account's new posts and replies **without logging in**, dedupe, and push each event to **DingTalk** (@-mention supported). Optional AI-drafted reply suggestions via a pluggable skill.
- 🤖 **AI assist** — profile generation and comment drafting via the Claude API (any Anthropic-compatible endpoint / gateway).
- 🖥️ **Web UI** — Vue 3 + Element Plus single-page console.

> Privacy by design: all runtime data (accounts, cookies, tokens, DingTalk config, database) lives in `~/.threads-app/`, **outside the source tree**.

## 🏗️ Architecture

```
┌─────────────────────────────────────────────────────────┐
│  Vue 3 + Element Plus  (web/ → built to static assets)   │
└───────────────────────────┬─────────────────────────────┘
                            │  HTTP (FastAPI, :5678)
┌───────────────────────────▼─────────────────────────────┐
│  FastAPI app (app/)                                       │
│   • api/        REST endpoints                            │
│   • queue       single global task scheduler + watchdog   │
│   • monitor     anonymous public-account watcher          │
│   • db          SQLite  (~/.threads-app/data.db)          │
│   • llm         Anthropic client (configurable base_url)  │
├───────────────────────────────────────────────────────────┤
│  engine/     fingerprint-browser launcher (persistent /   │
│              anonymous contexts, per-account profiles)    │
│  threads/    Threads read/write (feed, profile, login…)   │
│  campaigns/  seed & nurture pipelines                     │
│  skills/     parameterized prompt packs (seeding, etc.)   │
└───────────────────────────────────────────────────────────┘
```

## 🧰 Tech Stack

| Layer | Stack |
|---|---|
| Backend | Python 3.11+, FastAPI, Uvicorn, SQLite |
| Frontend | Vue 3, Vue Router, Element Plus, Vite, Axios |
| Browser | CloakBrowser (stealth, Playwright-compatible) |
| AI | Anthropic Claude SDK (works with any compatible endpoint) |
| Proxy | SOCKS5 (e.g. shadowsocks-rust `sslocal`) |

## 🚀 Quick Start

### Prerequisites

- Python **3.11+** and [`uv`](https://github.com/astral-sh/uv)
- Node.js **18+** (to build the web UI)
- A fingerprint browser engine compatible with the `cloakbrowser` package
- (Optional) An Anthropic API key or a compatible gateway token for AI features
- (Optional) A SOCKS5 proxy / `sslocal` if you need to route traffic

### Install & run

```bash
# 1. Backend deps
uv sync

# 2. Build the web UI
cd web && npm install && npm run build && cd ..

# 3. Start (FastAPI on http://127.0.0.1:5678)
uv run python -m app.main
```

Open <http://127.0.0.1:5678> and configure your credentials in **Settings**.

## ⚙️ Configuration

Everything is configured at runtime via the **Settings** tab and stored in `~/.threads-app/settings.json` — **nothing sensitive lives in the repo.** Key options:

| Setting | Purpose |
|---|---|
| `api_key` / `auth_token` | Anthropic credential (`x-api-key`, or `Bearer` for gateways) |
| `api_base_url` | Leave empty for the official endpoint, or point at a gateway |
| `model` | Claude model id |
| `dingtalk_webhook` / `dingtalk_secret` | DingTalk robot push (monitoring alerts) |
| `monitor_node` | Proxy node for the anonymous monitor |

### Campaign profiles & skills

Seeding/nurturing are **profile-driven**: drop a Markdown profile in `profiles/` (or generate one in the **Profiles** tab from your brand info), following the schema in `skills/suren-seed-comment/references/profile_schema.md`. The repo ships the generic skill packs; brand-specific profiles are intentionally **not** included — bring your own.

To enable AI reply suggestions in the monitor, add an `skills/adapt-reply/` skill pack (a `SKILL.md` + `references/`) describing your account's voice; the feature is skipped automatically when absent.

## 📁 Project Structure

```
app/         FastAPI backend (api, queue, monitor, db, llm, …)
engine/      fingerprint-browser launcher & page adapter
threads/     Threads platform read/write
campaigns/   seed & nurture pipelines
skills/      parameterized prompt packs (profile-driven)
web/         Vue 3 + Element Plus frontend
```

## ⚖️ Disclaimer

This project is provided for **educational and research purposes**. Automating social platforms may violate the Terms of Service of Threads/Meta and other services. **You are solely responsible** for how you use it, for complying with all applicable laws and platform policies, and for any content you publish. The authors assume no liability.

## 🤝 Contributing

Issues and PRs are welcome. Please keep changes focused, match the existing code style (`ruff` config in `pyproject.toml`), and avoid committing any secrets or personal data.

## 📄 License

[MIT](LICENSE)
