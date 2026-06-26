"""種草流水線 API。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app import accounts as acc
from app import tasks
from app.config import CAMPAIGN_PROFILES_DIR, load_settings
from app.llm import has_credential
from campaigns.seed import DEFAULT_PROFILE

router = APIRouter(prefix="/api/seed", tags=["seed"])


class RunSeedRequest(BaseModel):
    account: str
    query: str
    profile: str = ""          # profiles/ 下的文件名；空=用內置示例
    limit: int = 30
    search_type: str = "recent"
    max_comments: int = 10
    delay: float = 30
    dry_run: bool = True       # 默認預覽，避免誤發
    headless: bool = True


def _default_profile_path():
    """默認 profile：settings.default_profile 指向的項目 profile，找不到再退回 skill 示例。"""
    name = load_settings().get("default_profile") or ""
    if name:
        p = CAMPAIGN_PROFILES_DIR / name
        if p.exists():
            return p
    return DEFAULT_PROFILE


def _resolve_profile(name: str):
    if not name:
        return _default_profile_path()
    p = CAMPAIGN_PROFILES_DIR / name
    if not p.exists():
        raise HTTPException(400, f"profile 不存在：{name}")
    return p


@router.get("/profiles")
def list_profiles():
    CAMPAIGN_PROFILES_DIR.mkdir(parents=True, exist_ok=True)
    files = sorted(p.name for p in CAMPAIGN_PROFILES_DIR.glob("*.md"))
    return {"profiles": files, "default": _default_profile_path().name}


@router.post("/run")
def run_seed_endpoint(req: RunSeedRequest):
    a = acc.get_account(req.account)
    if a is None:
        raise HTTPException(404, f"賬號 '{req.account}' 不存在")

    profile_path = _resolve_profile(req.profile)
    settings = load_settings()
    if not req.dry_run and not has_credential(settings):
        raise HTTPException(400, "未配置憑證，請先在設定中填寫（或用 dry_run 預覽）")

    task_id = tasks.start_seed_task(
        account=req.account, proxy=a.get("proxy") or None, query=req.query,
        profile_path=profile_path, settings=settings, limit=req.limit,
        search_type=req.search_type, max_comments=req.max_comments,
        delay=req.delay, dry_run=req.dry_run, headless=req.headless,
    )
    return {"status": "started", "task_id": task_id}


@router.get("/tasks")
def list_seed_tasks():
    return {"tasks": tasks.list_tasks("seed")}


@router.get("/task/{task_id}")
def get_seed_task(task_id: str):
    t = tasks.get_task(task_id)
    if t is None:
        raise HTTPException(404, "任務不存在")
    return t.to_dict()
