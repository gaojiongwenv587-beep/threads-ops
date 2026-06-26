# Contributing

Thanks for your interest in improving Threads Ops!

## Ground rules

- **Never commit secrets or personal data** — credentials, cookies, real account/brand handles, DingTalk webhooks, proxy nodes, or database files. Runtime state belongs in `~/.threads-app/`.
- Keep PRs focused and small where possible.
- Match the existing style. Python is linted with `ruff` (config in `pyproject.toml`).

## Dev setup

```bash
uv sync                       # backend deps (incl. dev extras: uv sync --extra dev)
cd web && npm install && cd ..

# Backend (auto-reload off by design — it holds live browser handles)
uv run python -m app.main

# Frontend dev server (proxies to the API)
cd web && npm run dev
```

## Before opening a PR

```bash
uv run ruff check .
uv run python -m py_compile $(git ls-files '*.py')
```

## Reporting issues

Please include reproduction steps, expected vs. actual behavior, and your OS / Python / Node versions. Do **not** paste tokens or other secrets into issues.
