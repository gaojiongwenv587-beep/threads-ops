"""Threads 運營管理 App — FastAPI 入口（第一期：僅賬號管理 + 引擎）。"""

from __future__ import annotations

import logging

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api import (
    accounts, logs, monitor as monitor_api, nurture, plan, profiles, projects, seed, settings,
)
from app.config import APP_HOST, APP_PORT, WEB_DIST_DIR, ensure_dirs

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

app = FastAPI(title="Threads 運營管理", version="0.1.0")

# 開發模式前端跑在 5173
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(accounts.router)
app.include_router(seed.router)
app.include_router(nurture.router)
app.include_router(projects.router)
app.include_router(plan.router)
app.include_router(profiles.router)
app.include_router(monitor_api.router)
app.include_router(settings.router)
app.include_router(logs.router)


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.on_event("startup")
def _startup():
    ensure_dirs()
    from app import monitor, queue
    queue.start()
    monitor.start()


@app.on_event("shutdown")
def _shutdown():
    from app import monitor, ssproxy
    monitor.stop()
    ssproxy.stop_all()


# 靜態前端（web/dist 構建產物）。SPA：非 /api 路由一律回退 index.html。
if WEB_DIST_DIR.exists():
    _ASSETS = WEB_DIST_DIR / "assets"
    if _ASSETS.exists():
        app.mount("/assets", StaticFiles(directory=_ASSETS), name="assets")

    @app.get("/{full_path:path}")
    def spa(full_path: str):
        if full_path.startswith("api/"):
            return JSONResponse({"detail": "Not Found"}, status_code=404)
        candidate = WEB_DIST_DIR / full_path
        if full_path and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(WEB_DIST_DIR / "index.html")


def main():
    uvicorn.run("app.main:app", host=APP_HOST, port=APP_PORT, reload=False)


if __name__ == "__main__":
    main()
