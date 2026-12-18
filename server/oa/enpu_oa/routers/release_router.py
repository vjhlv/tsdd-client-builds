"""
全平台版本号统一管理、五端在线检查更新（/v1/oa/releases/check）、
TangSengDaoDao 原生 app_version 表自动同步与下载中心更新日志联动刷新路由
"""

from __future__ import annotations

import datetime
import hashlib
import json
import logging
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from ..auth import CurrentUser, require_perm
from ..config import OaSettings, build_settings
from ..db import get_db
from ..models import SysRelease, dumps_json, loads_json

logger = logging.getLogger("enpu-oa.release")

router = APIRouter(prefix="/releases", tags=["releases"])

PACKAGE_SPECS = [
    ("android", "Android / 鸿蒙", ["EnpuIM-Android.apk", "*.apk"]),
    ("ios", "iPhone / iPad", ["EnpuIM-iOS-sideload.ipa", "*.ipa"]),
    ("windows", "Windows 10 / 11", ["EnpuIM-Windows-Setup.exe"]),
    ("windows_win7", "Windows 7 兼容版", ["EnpuIM-Win7-Setup.exe", "*Win7*.exe"]),
    ("macos", "macOS (Apple Silicon)", ["*arm64*.dmg"]),
    ("macos_intel", "macOS (Intel)", ["*x64*.dmg", "*amd64*.dmg"]),
]

# 文件 SHA-256 内存缓存: (path, mtime_ns, size) -> sha256_hex
_SHA_CACHE: dict[tuple[str, int, int], str] = {}


class ReleasePayload(BaseModel):
    version: str
    version_code: int = 0
    release_date: str = ""
    title: str
    hero_tagline: str = ""
    notes: list[str] = Field(default_factory=list)
    is_force: bool = False
    set_as_current: bool = True


def parse_semver_tuple(ver: str) -> tuple[int, int, int]:
    cleaned = re.sub(r"^v", "", str(ver or "").strip(), flags=re.IGNORECASE)
    parts = re.findall(r"\d+", cleaned)
    nums = [int(x) for x in parts[:3]]
    while len(nums) < 3:
        nums.append(0)
    return (nums[0], nums[1], nums[2])


def has_newer_version(
    current_version: str,
    latest_version: str,
    current_code: int = 0,
    latest_code: int = 0,
) -> bool:
    cur_t = parse_semver_tuple(current_version)
    lat_t = parse_semver_tuple(latest_version)
    if lat_t != cur_t:
        return lat_t > cur_t
    if current_code > 0 and latest_code > 0:
        return latest_code > current_code
    return False


def _calc_file_sha256(fpath: Path) -> str:
    st = fpath.stat()
    key = (str(fpath), st.st_mtime_ns, st.st_size)
    if key in _SHA_CACHE:
        return _SHA_CACHE[key]
    h = hashlib.sha256()
    with fpath.open("rb") as fp:
        for chunk in iter(lambda: fp.read(1024 * 1024), b""):
            h.update(chunk)
    digest = h.hexdigest()
    _SHA_CACHE[key] = digest
    return digest


def scan_download_packages(settings: OaSettings, base_web_url: str) -> list[dict[str, Any]]:
    dl_dir = settings.download_dir
    out: list[dict[str, Any]] = []
    tz = datetime.timezone(datetime.timedelta(hours=8))

    for key, label, patterns in PACKAGE_SPECS:
        matched: Path | None = None
        if dl_dir.is_dir():
            for pat in patterns:
                hits = sorted(dl_dir.glob(pat))
                if hits:
                    matched = hits[0]
                    break
        if matched and matched.is_file():
            st = matched.stat()
            sha_full = _calc_file_sha256(matched)
            dt_str = datetime.datetime.fromtimestamp(st.st_mtime, tz=tz).strftime("%Y-%m-%d %H:%M")
            url = f"{base_web_url}/download/{matched.name}" if base_web_url else f"/download/{matched.name}"
            out.append(
                {
                    "platform": key,
                    "label": label,
                    "exists": True,
                    "filename": matched.name,
                    "size_bytes": st.st_size,
                    "size_mb": f"{st.st_size / (1024 * 1024):.2f} MB",
                    "updated_at": dt_str,
                    "sha256": sha_full,
                    "sha256_short": sha_full[:12],
                    "download_url": url,
                }
            )
        else:
            out.append(
                {
                    "platform": key,
                    "label": label,
                    "exists": False,
                    "filename": patterns[0],
                    "size_bytes": 0,
                    "size_mb": "未上传",
                    "updated_at": "",
                    "sha256": "",
                    "sha256_short": "",
                    "download_url": f"{base_web_url}/download/" if base_web_url else "/download/",
                }
            )
    return out


def _resolve_base_web_url(settings: OaSettings, request: Request | None = None) -> str:
    if settings.public_web_url:
        return settings.public_web_url.rstrip("/")
    if request is not None:
        host = request.headers.get("X-Forwarded-Host") or request.headers.get("Host") or ""
        proto = request.headers.get("X-Forwarded-Proto") or request.url.scheme or "https"
        if host:
            clean_host = host.split(",")[0].strip()
            if clean_host.startswith("api."):
                clean_host = clean_host[4:]
            elif clean_host.startswith("admin."):
                clean_host = clean_host[6:]
            return f"{proto}://{clean_host}"
    return ""


def _resolve_platform_download_url(platform: str, base_web_url: str, packages: list[dict[str, Any]]) -> str:
    plat = platform.strip().lower()
    portal_url = f"{base_web_url}/download/" if base_web_url else "/download/"
    if plat == "web":
        return f"{base_web_url}/" if base_web_url else "/"
    if plat == "ios":
        return portal_url
    pkg_map = {p["platform"]: p for p in packages}
    if plat in pkg_map and pkg_map[plat]["exists"]:
        return pkg_map[plat]["download_url"]
    return portal_url


def _serialize_release(r: SysRelease) -> dict[str, Any]:
    return {
        "id": r.id,
        "version": r.version,
        "version_code": r.version_code,
        "release_date": r.release_date,
        "title": r.title,
        "hero_tagline": r.hero_tagline,
        "notes": loads_json(r.notes_json, []),
        "is_force": bool(r.is_force),
        "is_current": bool(r.is_current),
        "published_by": r.published_by,
        "created_at": r.created_at.isoformat() if r.created_at else "",
        "updated_at": r.updated_at.isoformat() if r.updated_at else "",
    }


def _get_current_release(db: Session) -> SysRelease | None:
    cur = db.scalars(
        select(SysRelease)
        .where(SysRelease.is_current == 1)
        .order_by(SysRelease.version_code.desc(), SysRelease.id.desc())
    ).first()
    if cur:
        return cur
    return db.scalars(select(SysRelease).order_by(SysRelease.version_code.desc(), SysRelease.id.desc())).first()


def sync_to_tsdd_app_version(db: Session, settings: OaSettings, current_rel: SysRelease | None = None) -> None:
    """
    将当前正式版本双向同步写入 TangSengDaoDao 原生 MySQL app_version 表，
    使 Android/Web 原生「检查新版本」（/v1/common/appversion/{os}/{ver}）即时生效！
    """
    bind = db.get_bind()
    if bind.dialect.name != "mysql":
        return
    rel = current_rel or _get_current_release(db)
    if not rel:
        return

    base_web_url = _resolve_base_web_url(settings)
    packages = scan_download_packages(settings, base_web_url)
    notes = loads_json(rel.notes_json, [])
    desc_lines = [f"v{rel.version} {rel.title}".strip()]
    for idx, line in enumerate(notes[:6], start=1):
        desc_lines.append(f"{idx}. {str(line).strip()}")
    full_desc = "\n".join(desc_lines)

    try:
        # 扩展原生 app_version.update_desc 长度（原生仅 100 字节，扩展至 1000 字节以便展示完整更新说明）
        try:
            db.execute(text("ALTER TABLE `app_version` MODIFY COLUMN `update_desc` VARCHAR(1000) NOT NULL DEFAULT ''"))
            db.commit()
        except Exception:
            db.rollback()

        safe_desc = full_desc[:950]
        pkg_by_plat = {p["platform"]: p for p in packages}
        for os_name in ("android", "ios", "web", "windows", "macos"):
            dl_url = _resolve_platform_download_url(os_name, base_web_url, packages)
            sig = pkg_by_plat.get(os_name, {}).get("sha256", "")
            existing = db.execute(
                text("SELECT id FROM `app_version` WHERE `os` = :os AND `app_version` = :ver LIMIT 1"),
                {"os": os_name, "ver": rel.version},
            ).fetchone()
            if existing:
                db.execute(
                    text(
                        "UPDATE `app_version` SET `is_force` = :is_force, `update_desc` = :desc, "
                        "`download_url` = :dl_url, `signature` = :sig, `updated_at` = NOW(), `created_at` = NOW() "
                        "WHERE `id` = :id"
                    ),
                    {
                        "is_force": int(rel.is_force),
                        "desc": safe_desc,
                        "dl_url": dl_url[:250],
                        "sig": sig[:950],
                        "id": existing[0],
                    },
                )
            else:
                db.execute(
                    text(
                        "INSERT INTO `app_version` (`app_version`, `os`, `is_force`, `update_desc`, `download_url`, `signature`) "
                        "VALUES (:ver, :os, :is_force, :desc, :dl_url, :sig)"
                    ),
                    {
                        "ver": rel.version,
                        "os": os_name,
                        "is_force": int(rel.is_force),
                        "desc": safe_desc,
                        "dl_url": dl_url[:250],
                        "sig": sig[:950],
                    },
                )
        db.commit()
        logger.info("已同步正式版本 v%s 至 TangSengDaoDao 原生 app_version 表", rel.version)
    except Exception as exc:
        db.rollback()
        logger.warning("同步 TangSengDaoDao app_version 表跳过: %s", exc)


def trigger_rerender_download_page(db: Session, settings: OaSettings, base_web_url: str = "") -> bool:
    """将数据库版本列表导出为 .releases.json 并即时重渲染下载中心静态 HTML 页面"""
    all_rels = list(
        db.scalars(select(SysRelease).order_by(SysRelease.version_code.desc(), SysRelease.id.desc())).all()
    )
    if not all_rels:
        return False
    cur = next((r for r in all_rels if r.is_current == 1), all_rels[0])
    manifest = {
        "current_version": cur.version,
        "version_code": cur.version_code,
        "release_date": cur.release_date,
        "hero_tagline": cur.hero_tagline,
        "is_force": bool(cur.is_force),
        "releases": [
            {
                "version": r.version,
                "version_code": r.version_code,
                "date": r.release_date,
                "title": r.title,
                "hero_tagline": r.hero_tagline,
                "is_force": bool(r.is_force),
                "is_current": bool(r.is_current),
                "notes": loads_json(r.notes_json, []),
            }
            for r in all_rels
        ],
    }

    web_url = base_web_url or settings.public_web_url
    dl_dir = settings.download_dir
    if not dl_dir.is_dir():
        return False

    runtime_manifest = dl_dir / ".releases.json"
    try:
        runtime_manifest.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except Exception as exc:
        logger.warning("写入 %s 失败: %s", runtime_manifest, exc)
        return False

    # 若仓库 RELEASE.json 存在且可写也一并同步
    try:
        if settings.release_json_path.parent.is_dir():
            settings.release_json_path.write_text(
                json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
    except Exception:
        pass

    render_script = settings.render_download_script
    if not render_script.is_file() or not web_url:
        return False

    try:
        cmd = [
            sys.executable,
            str(render_script),
            "--web-url",
            web_url,
            "--download-dir",
            str(dl_dir),
            "--logo",
            str(settings.logo_svg_path),
            "--releases-json",
            str(runtime_manifest),
            "--version",
            f"v{cur.version}",
        ]
        subprocess.run(cmd, check=True, capture_output=True, text=True, timeout=30)
        logger.info("已实时重新渲染下载中心页面 (version=v%s)", cur.version)
        return True
    except Exception as exc:
        logger.warning("重渲染下载中心页面失败: %s", exc)
        return False


@router.get("/check")
def check_client_update(
    request: Request,
    platform: str = Query("web"),
    current_version: str = Query("0.0.0"),
    version_code: int = Query(0),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """五端客户端启动自动检查更新与手动检查版本统一公开接口"""
    settings: OaSettings = getattr(request.app.state, "settings", None) or build_settings()
    cur_rel = _get_current_release(db)
    if not cur_rel:
        return {
            "platform": platform,
            "current_version": current_version,
            "latest_version": current_version,
            "latest_version_code": version_code,
            "has_update": False,
            "is_force": False,
            "notes": [],
            "download_url": "",
            "portal_url": "",
            "changelog": [],
        }

    base_web_url = _resolve_base_web_url(settings, request)
    packages = scan_download_packages(settings, base_web_url)
    download_url = _resolve_platform_download_url(platform, base_web_url, packages)
    portal_url = f"{base_web_url}/download/" if base_web_url else "/download/"

    need_update = has_newer_version(
        current_version=current_version,
        latest_version=cur_rel.version,
        current_code=version_code,
        latest_code=cur_rel.version_code,
    )
    hotfix_pair = os.environ.get("OA_HOTFIX_CLIENT_BASE", "").strip()
    if need_update and ":" in hotfix_pair:
        base_client_ver, hotfix_ver = [x.strip().lstrip("v") for x in hotfix_pair.split(":", 1)]
        if base_client_ver and hotfix_ver and cur_rel.version == hotfix_ver:
            if parse_semver_tuple(current_version) >= parse_semver_tuple(base_client_ver):
                need_update = False

    all_rels = db.scalars(
        select(SysRelease).order_by(SysRelease.version_code.desc(), SysRelease.id.desc()).limit(15)
    ).all()

    return {
        "platform": platform.lower(),
        "current_version": current_version.lstrip("v"),
        "latest_version": cur_rel.version,
        "latest_version_code": cur_rel.version_code,
        "has_update": need_update,
        "is_force": bool(cur_rel.is_force) if need_update else False,
        "release_date": cur_rel.release_date,
        "title": cur_rel.title,
        "hero_tagline": cur_rel.hero_tagline,
        "notes": loads_json(cur_rel.notes_json, []),
        "download_url": download_url,
        "portal_url": portal_url,
        "changelog": [_serialize_release(r) for r in all_rels],
    }


@router.get("")
def list_releases(
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """查询历史发行版本列表及五端安装包实时状态（支持员工查阅与后台管理）"""
    settings: OaSettings = getattr(request.app.state, "settings", None) or build_settings()
    base_web_url = _resolve_base_web_url(settings, request)
    all_rels = list(
        db.scalars(select(SysRelease).order_by(SysRelease.version_code.desc(), SysRelease.id.desc())).all()
    )
    cur = next((r for r in all_rels if r.is_current == 1), all_rels[0] if all_rels else None)
    packages = scan_download_packages(settings, base_web_url)
    return {
        "current": _serialize_release(cur) if cur else None,
        "items": [_serialize_release(r) for r in all_rels],
        "packages": packages,
        "web_url": base_web_url,
        "portal_url": f"{base_web_url}/download/" if base_web_url else "/download/",
    }


@router.post("")
def publish_new_release(
    body: ReleasePayload,
    request: Request,
    user: CurrentUser = Depends(require_perm("sys:release:manage")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    settings: OaSettings = getattr(request.app.state, "settings", None) or build_settings()
    ver = body.version.strip().lstrip("v")
    if not re.fullmatch(r"\d+\.\d+\.\d+(?:[-+][A-Za-z0-9.]+)?", ver):
        raise HTTPException(status_code=400, detail="版本号格式不正确，请使用语义化版本号（例如 1.4.1 或 1.5.0）")
    if db.scalars(select(SysRelease).where(SysRelease.version == ver)).first():
        raise HTTPException(status_code=400, detail=f"版本号 v{ver} 已存在，请修改版本号或直接编辑已有记录")

    notes = [str(n).strip() for n in body.notes if str(n).strip()]
    if not notes:
        raise HTTPException(status_code=400, detail="请至少填写 1 条更新日志说明")

    existing_max = (
        db.scalars(select(SysRelease.version_code).order_by(SysRelease.version_code.desc()).limit(1)).first() or 0
    )
    vcode = body.version_code if body.version_code > 0 else (existing_max + 1)
    rel_date = body.release_date.strip() or datetime.datetime.now(
        datetime.timezone(datetime.timedelta(hours=8))
    ).strftime("%Y-%m-%d")

    if body.set_as_current:
        for old in db.scalars(select(SysRelease).where(SysRelease.is_current == 1)).all():
            old.is_current = 0

    rel = SysRelease(
        version=ver,
        version_code=vcode,
        release_date=rel_date,
        title=body.title.strip() or f"版本 {ver}",
        hero_tagline=body.hero_tagline.strip() or f"版本 v{ver} · {body.title.strip()}",
        notes_json=dumps_json(notes),
        is_force=1 if body.is_force else 0,
        is_current=1 if body.set_as_current else 0,
        published_by=user.real_name,
    )
    db.add(rel)
    db.commit()

    base_web_url = _resolve_base_web_url(settings, request)
    if rel.is_current == 1:
        sync_to_tsdd_app_version(db, settings, rel)
    rerendered = trigger_rerender_download_page(db, settings, base_web_url=base_web_url)
    return {"release": _serialize_release(rel), "download_page_rerendered": rerendered}


@router.put("/{release_id}")
def update_release(
    release_id: int,
    body: ReleasePayload,
    request: Request,
    user: CurrentUser = Depends(require_perm("sys:release:manage")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    settings: OaSettings = getattr(request.app.state, "settings", None) or build_settings()
    rel = db.get(SysRelease, release_id)
    if not rel:
        raise HTTPException(status_code=404, detail="版本记录不存在")

    notes = [str(n).strip() for n in body.notes if str(n).strip()]
    if not notes:
        raise HTTPException(status_code=400, detail="请至少保留 1 条更新日志说明")

    if body.version_code > 0:
        rel.version_code = body.version_code
    if body.release_date.strip():
        rel.release_date = body.release_date.strip()
    rel.title = body.title.strip() or rel.title
    if body.hero_tagline.strip():
        rel.hero_tagline = body.hero_tagline.strip()
    rel.notes_json = dumps_json(notes)
    rel.is_force = 1 if body.is_force else 0
    rel.published_by = user.real_name

    if body.set_as_current:
        for old in db.scalars(select(SysRelease).where(SysRelease.is_current == 1)).all():
            if old.id != rel.id:
                old.is_current = 0
        rel.is_current = 1

    db.commit()

    base_web_url = _resolve_base_web_url(settings, request)
    if rel.is_current == 1:
        sync_to_tsdd_app_version(db, settings, rel)
    rerendered = trigger_rerender_download_page(db, settings, base_web_url=base_web_url)
    return {"release": _serialize_release(rel), "download_page_rerendered": rerendered}


@router.delete("/{release_id}")
def delete_release(
    release_id: int,
    request: Request,
    _user: CurrentUser = Depends(require_perm("sys:release:manage")),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    settings: OaSettings = getattr(request.app.state, "settings", None) or build_settings()
    rel = db.get(SysRelease, release_id)
    if not rel:
        raise HTTPException(status_code=404, detail="版本记录不存在")
    if rel.is_current == 1:
        raise HTTPException(status_code=400, detail="当前线上生效的正式版本不可删除，请先切换其他版本为当前正式版")
    db.delete(rel)
    db.commit()
    base_web_url = _resolve_base_web_url(settings, request)
    trigger_rerender_download_page(db, settings, base_web_url=base_web_url)
    return {"deleted": release_id}
