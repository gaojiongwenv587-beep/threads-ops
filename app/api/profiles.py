"""種草 Campaign Profile API：列表 / 讀 / 存 / 刪 / AI 生成。"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app import profiles
from app.config import load_settings

router = APIRouter(prefix="/api/profiles", tags=["profiles"])


class SaveReq(BaseModel):
    content: str


class GenerateReq(BaseModel):
    name: str
    clinic_info: str


@router.get("")
def list_all():
    return {"profiles": profiles.list_profiles()}


@router.get("/{name}")
def read_one(name: str):
    content = profiles.read_profile(name)
    if content is None:
        raise HTTPException(404, "profile 不存在")
    return {"name": name, "content": content}


@router.put("/{name}")
def save_one(name: str, req: SaveReq):
    fname = profiles.save_profile(name, req.content)
    return {"status": "saved", "name": fname}


@router.delete("/{name}")
def delete_one(name: str):
    profiles.delete_profile(name)
    return {"status": "deleted"}


@router.post("/generate")
def generate(req: GenerateReq):
    if not req.name.strip():
        raise HTTPException(400, "請填文件名")
    try:
        content = profiles.generate_profile(req.name, req.clinic_info, load_settings())
    except RuntimeError as e:
        raise HTTPException(400, str(e)) from e
    except Exception as e:  # noqa: BLE001
        raise HTTPException(500, f"生成失敗：{e}") from e
    from app.profiles import _safe_name
    return {"status": "generated", "name": _safe_name(req.name), "content": content}
