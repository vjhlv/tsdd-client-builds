"""
全平台版本号统一管理、五端在线检查更新（/v1/oa/releases/check）、
TangSengDaoDao 原生 app_version 表自动同步与下载中心更新日志联动刷新路由
"""

from __future__ import annotations

import base64
import datetime
import hashlib
import json
import logging
import os
import plistlib
import re
import struct
import subprocess
import sys
import unicodedata
import zipfile
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import RedirectResponse, Response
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
    ("android", "Android / 鸿蒙", ["IM-Android.apk", "EnpuIM-Android.apk", "*.apk"]),
    ("ios", "iPhone / iPad", ["IM-iOS-sideload.ipa", "EnpuIM-iOS-sideload.ipa", "*.ipa"]),
    ("windows", "Windows 10 / 11", ["IM-Windows-Setup.exe", "EnpuIM-Windows-Setup.exe"]),
    ("windows_win7", "Windows 7 兼容版", ["IM-Win7-Setup.exe", "EnpuIM-Win7-Setup.exe", "*Win7*.exe"]),
    ("macos", "macOS (Apple Silicon)", ["IM-macOS-arm64.dmg", "*arm64*.dmg"]),
    ("macos_intel", "macOS (Intel)", ["IM-macOS-x64.dmg", "*x64*.dmg", "*amd64*.dmg"]),
]

# 文件哈希与真实安装包版本号内存缓存: (path, mtime_ns, size) -> {"sha256": hex, "sha512_b64": base64, "binary_version": semver}
_SHA_CACHE: dict[tuple[str, int, int], dict[str, str]] = {}

PCUPDATER_MANIFEST_MAP: dict[str, str] = {
    "latest.yml": "windows",
    "latest-win7.yml": "windows_win7",
    "latest-mac.yml": "macos",
    "latest-mac-x64.yml": "macos_intel",
}

pcupdater_router = APIRouter(prefix="/common/pcupdater", tags=["pcupdater"])
common_version_router = APIRouter(prefix="/common", tags=["common-version"])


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


def _extract_package_binary_version(fpath: Path) -> str:
    """从真实的 .ipa / .apk 安装包元数据中提取内嵌语义化版本号（失败时安全返回空串）。"""
    suffix = fpath.suffix.lower()
    if suffix not in (".ipa", ".apk"):
        return ""
    try:
        with zipfile.ZipFile(fpath, "r") as zf:
            if suffix == ".ipa":
                plist_names = [n for n in zf.namelist() if n.endswith(".app/Info.plist")]
                if not plist_names:
                    return ""
                info = plistlib.loads(zf.read(plist_names[0]))
                ver = str(info.get("CFBundleShortVersionString") or "").strip().lstrip("v")
                return ver if re.fullmatch(r"\d+\.\d+\.\d+", ver) else ""
            if suffix == ".apk":
                axml = zf.read("AndroidManifest.xml")
                if len(axml) < 32:
                    return ""
                _sp_type, sp_hdr_size, _sp_size, str_cnt, _style_cnt, flags, str_start, _style_start = (
                    struct.unpack_from("<HHIIIIII", axml, 8)
                )
                if str_cnt <= 0 or str_cnt > 20000:
                    return ""
                is_utf8 = bool(flags & (1 << 8))
                offsets = struct.unpack_from(f"<{str_cnt}I", axml, 8 + sp_hdr_size)
                pool_base = 8 + str_start
                for off in offsets[:200]:
                    pos = pool_base + off
                    if pos >= len(axml):
                        continue
                    if is_utf8:
                        u16len = axml[pos]
                        pos += 2 if (u16len & 0x80) else 1
                        if pos >= len(axml):
                            continue
                        u8len = axml[pos]
                        pos += 2 if (u8len & 0x80) else 1
                        end = axml.find(b"\x00", pos)
                        if end == -1:
                            continue
                        s = axml[pos:end].decode("utf-8", "ignore")
                    else:
                        if pos + 2 > len(axml):
                            continue
                        u16len = struct.unpack_from("<H", axml, pos)[0]
                        pos += 2
                        if u16len & 0x8000:
                            if pos + 2 > len(axml):
                                continue
                            u16len = ((u16len & 0x7FFF) << 16) | struct.unpack_from("<H", axml, pos)[0]
                            pos += 2
                        s = axml[pos : pos + u16len * 2].decode("utf-16le", "ignore")
                    if re.fullmatch(r"\d+\.\d+\.\d+", s):
                        return s
    except Exception:
        return ""
    return ""


def _calc_file_hashes(fpath: Path) -> dict[str, str]:
    st = fpath.stat()
    key = (str(fpath), st.st_mtime_ns, st.st_size)
    if key in _SHA_CACHE:
        return _SHA_CACHE[key]
    h256 = hashlib.sha256()
    h512 = hashlib.sha512()
    with fpath.open("rb") as fp:
        for chunk in iter(lambda: fp.read(1024 * 1024), b""):
            h256.update(chunk)
            h512.update(chunk)
    digests = {
        "sha256": h256.hexdigest(),
        "sha512_b64": base64.b64encode(h512.digest()).decode("ascii"),
        "binary_version": _extract_package_binary_version(fpath),
    }
    _SHA_CACHE[key] = digests
    return digests


def _detect_live_client_binary_version(settings: OaSettings | None) -> str:
    """从下载目录已上架的真实 APK / IPA 中识别当前可下载客户端的最高语义化版本号。"""
    if settings is None or not settings.download_dir.is_dir():
        return ""
    found: list[str] = []
    for fname in ("IM-Android.apk", "IM-iOS-sideload.ipa", "EnpuIM-Android.apk", "EnpuIM-iOS-sideload.ipa"):
        fpath = settings.download_dir / fname
        if fpath.is_file():
            ver = _calc_file_hashes(fpath).get("binary_version", "")
            if ver:
                found.append(ver)
    if not found:
        return ""
    found.sort(key=parse_semver_tuple, reverse=True)
    return found[0]


def _calc_file_sha256(fpath: Path) -> str:
    return _calc_file_hashes(fpath)["sha256"]


def _wrap_cjk_line(line: str, max_width: int = 48) -> list[str]:
    """按东亚显示宽度软换行，避免桌面端旧版更新弹窗出现横向滚动条与文字截断。"""
    s = line.strip()
    if not s:
        return []
    out: list[str] = []
    buf: list[str] = []
    width = 0
    for ch in s:
        cw = 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
        if width + cw > max_width and buf:
            out.append("".join(buf))
            buf = [ch]
            width = cw
        else:
            buf.append(ch)
            width += cw
    if buf:
        out.append("".join(buf))
    return out


def _resolve_desktop_binary_version(cur_rel: SysRelease, settings: OaSettings | None = None) -> str:
    """
    结合下载目录真实 APK/IPA 内嵌版本号与 OA_HOTFIX_CLIENT_BASE 环境变量，
    计算实际可下载客户端的目标基线版本号，防止服务端/网页热更新后或基线误配导致客户端反复/降级弹窗。
    """
    cur_ver = cur_rel.version.lstrip("v")
    cur_t = parse_semver_tuple(cur_ver)
    resolved_ver = cur_ver

    hotfix_pair = os.environ.get("OA_HOTFIX_CLIENT_BASE", "").strip()
    if hotfix_pair:
        if ":" in hotfix_pair:
            base_ver, hotfix_ver = [x.strip().lstrip("v") for x in hotfix_pair.split(":", 1)]
            if base_ver and hotfix_ver:
                base_t = parse_semver_tuple(base_ver)
                hotfix_t = parse_semver_tuple(hotfix_ver)
                if base_t <= cur_t <= hotfix_t:
                    resolved_ver = base_ver
        else:
            base_ver = hotfix_pair.lstrip("v")
            if base_ver and cur_t >= parse_semver_tuple(base_ver):
                resolved_ver = base_ver

    detected_ver = _detect_live_client_binary_version(settings)
    if detected_ver and parse_semver_tuple(detected_ver) <= cur_t:
        return detected_ver
    return resolved_ver


def _build_pcupdater_yaml(
    *,
    version: str,
    file_url: str,
    sha512_b64: str,
    size_bytes: int,
    release_date_iso: str,
    release_notes: str,
) -> str:
    notes_lines = release_notes.splitlines() if release_notes else []
    indented_notes = "\n".join(f"  {ln}" for ln in notes_lines) if notes_lines else "  常规体验优化与问题修复"
    return (
        f"version: {json.dumps(version, ensure_ascii=False)}\n"
        f"files:\n"
        f"  - url: {json.dumps(file_url, ensure_ascii=False)}\n"
        f"    sha512: {json.dumps(sha512_b64)}\n"
        f"    size: {int(size_bytes)}\n"
        f"path: {json.dumps(file_url, ensure_ascii=False)}\n"
        f"sha512: {json.dumps(sha512_b64)}\n"
        f"releaseDate: {json.dumps(release_date_iso)}\n"
        f"releaseNotes: |-\n"
        f"{indented_notes}\n"
    )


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
            hashes = _calc_file_hashes(matched)
            sha_full = hashes["sha256"]
            dt_str = datetime.datetime.fromtimestamp(st.st_mtime, tz=tz).strftime("%Y-%m-%d %H:%M")
            dt_iso = datetime.datetime.fromtimestamp(st.st_mtime, tz=datetime.timezone.utc).strftime(
                "%Y-%m-%dT%H:%M:%S.000Z"
            )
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
                    "updated_iso": dt_iso,
                    "sha256": sha_full,
                    "sha256_short": sha_full[:12],
                    "sha512_b64": hashes["sha512_b64"],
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
                    "updated_iso": "",
                    "sha256": "",
                    "sha256_short": "",
                    "sha512_b64": "",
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


def _is_legacy_win7_request(request: Request | None) -> bool:
    """根据 User-Agent 识别 Windows 7 / 8 / 8.1 或 Electron 22 / Chrome 108 兼容版客户端请求。"""
    if request is None:
        return False
    ua = request.headers.get("User-Agent") or ""
    return bool(re.search(r"Windows NT 6\.[123]\b|Electron/22\.|Chrome/108\.", ua, re.IGNORECASE))


def _resolve_windows_channel_key(platform: str, request: Request | None, packages: list[dict[str, Any]]) -> str:
    norm = platform.strip().lower()
    if norm == "windows" and _is_legacy_win7_request(request):
        win7_pkg = next((p for p in packages if p["platform"] == "windows_win7" and p["exists"]), None)
        if win7_pkg:
            return "windows_win7"
    return norm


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
    target_ver = _resolve_desktop_binary_version(rel, settings)
    target_t = parse_semver_tuple(target_ver)
    rel_t = parse_semver_tuple(rel.version)
    desc_rel = db.scalars(select(SysRelease).where(SysRelease.version == target_ver)).first() or rel
    notes = loads_json(desc_rel.notes_json, [])
    desc_lines = [f"v{desc_rel.version} {desc_rel.title}".strip()]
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
            pkg = pkg_by_plat.get(os_name, {})
            # Electron autoUpdater 要求 Base64 编码的 SHA-512，移动端/Web 保留 SHA-256
            sig = pkg.get("sha512_b64", "") if os_name in ("windows", "macos") else pkg.get("sha256", "")
            # 若处于热更新基线模式，清理原生 app_version 表中高于基线的虚高版本行，防止客户端误弹升级提示
            if target_t < rel_t:
                all_os_rows = db.execute(
                    text("SELECT id, app_version FROM `app_version` WHERE `os` = :os"),
                    {"os": os_name},
                ).fetchall()
                stale_ids = [r[0] for r in all_os_rows if parse_semver_tuple(str(r[1] or "")) > target_t]
                for stale_id in stale_ids:
                    db.execute(text("DELETE FROM `app_version` WHERE `id` = :id"), {"id": stale_id})
            existing = db.execute(
                text("SELECT id FROM `app_version` WHERE `os` = :os AND `app_version` = :ver LIMIT 1"),
                {"os": os_name, "ver": target_ver},
            ).fetchone()
            if existing:
                db.execute(
                    text(
                        "UPDATE `app_version` SET `is_force` = :is_force, `update_desc` = :desc, "
                        "`download_url` = :dl_url, `signature` = :sig, `updated_at` = NOW(), `created_at` = NOW() "
                        "WHERE `id` = :id"
                    ),
                    {
                        "is_force": int(desc_rel.is_force),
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
                        "ver": target_ver,
                        "os": os_name,
                        "is_force": int(desc_rel.is_force),
                        "desc": safe_desc,
                        "dl_url": dl_url[:250],
                        "sig": sig[:950],
                    },
                )
        db.commit()
        logger.info("已同步客户端基线版本 v%s（当前系统版本 v%s）至 TangSengDaoDao 原生 app_version 表", target_ver, rel.version)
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
    effective_platform = _resolve_windows_channel_key(platform, request, packages)
    download_url = _resolve_platform_download_url(effective_platform, base_web_url, packages)
    portal_url = f"{base_web_url}/download/" if base_web_url else "/download/"

    need_update = has_newer_version(
        current_version=current_version,
        latest_version=cur_rel.version,
        current_code=version_code,
        latest_code=cur_rel.version_code,
    )
    binary_target_ver = _resolve_desktop_binary_version(cur_rel, settings)
    if need_update and binary_target_ver != cur_rel.version.lstrip("v"):
        if parse_semver_tuple(current_version) >= parse_semver_tuple(binary_target_ver):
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


@pcupdater_router.get("/{filename:path}", include_in_schema=False)
def serve_electron_pcupdater(
    filename: str,
    request: Request,
    db: Session = Depends(get_db),
) -> Response:
    """
    接管桌面端 electron-updater 更新清单请求（/v1/common/pcupdater/latest*.yml）。
    修复原生 TangSengDaoDao 返回双重拼接地址（/v1/https://...）及 SHA-256 误充当 SHA-512
    导致已安装桌面端静默下载/校验失败、弹窗长期缺少「更新」按钮的问题。
    """
    clean_name = filename.strip().lstrip("/")
    if not clean_name or ".." in clean_name or "/" in clean_name:
        raise HTTPException(status_code=404, detail="更新资源不存在")

    settings: OaSettings = getattr(request.app.state, "settings", None) or build_settings()
    base_web_url = _resolve_base_web_url(settings, request)
    lower_name = clean_name.lower()

    # 若旧版客户端相对路径请求安装包本体，302 跳转至真实下载中心静态文件
    if lower_name not in PCUPDATER_MANIFEST_MAP:
        dl_root = settings.download_dir.resolve()
        candidate = (dl_root / clean_name).resolve()
        if dl_root in candidate.parents and candidate.is_file():
            target = f"{base_web_url}/download/{candidate.name}" if base_web_url else f"/download/{candidate.name}"
            return RedirectResponse(url=target, status_code=302)
        return Response(status_code=204)

    plat_key = PCUPDATER_MANIFEST_MAP[lower_name]
    cur_rel = _get_current_release(db)
    if not cur_rel:
        return Response(status_code=204)

    packages = scan_download_packages(settings, base_web_url)
    if lower_name == "latest.yml":
        plat_key = _resolve_windows_channel_key(plat_key, request, packages)
    pkg = next((p for p in packages if p["platform"] == plat_key), None)
    if not pkg or not pkg["exists"] or not pkg["sha512_b64"]:
        return Response(status_code=204)

    desktop_ver = _resolve_desktop_binary_version(cur_rel, settings)
    target_rel = db.scalars(select(SysRelease).where(SysRelease.version == desktop_ver)).first() or cur_rel
    notes = loads_json(target_rel.notes_json, [])
    wrapped_lines: list[str] = []
    wrapped_lines.extend(_wrap_cjk_line(f"v{target_rel.version} {target_rel.title}".strip(), max_width=46))
    for idx, line in enumerate(notes[:6], start=1):
        wrapped_lines.extend(_wrap_cjk_line(f"{idx}. {str(line).strip()}", max_width=46))

    release_date_iso = pkg["updated_iso"] or datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%S.000Z"
    )
    yml_body = _build_pcupdater_yaml(
        version=desktop_ver,
        file_url=pkg["download_url"],
        sha512_b64=pkg["sha512_b64"],
        size_bytes=pkg["size_bytes"],
        release_date_iso=release_date_iso,
        release_notes="\n".join(wrapped_lines),
    )
    return Response(
        content=yml_body,
        media_type="text/yaml; charset=utf-8",
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
    )


def _format_release_desc(rel: SysRelease) -> str:
    notes = loads_json(rel.notes_json, [])
    lines = [f"v{rel.version} {rel.title}".strip()]
    for idx, line in enumerate(notes[:6], start=1):
        lines.append(f"{idx}. {str(line).strip()}")
    return "\n".join(lines)[:950]


@common_version_router.get("/appversion/{os_name}/{client_version}", include_in_schema=False)
def serve_native_appversion_check(
    os_name: str,
    client_version: str,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """
    接管 TangSengDaoDao 原生移动端/通用更新检查（/v1/common/appversion/{os}/{version}）。
    上游 Go 实现仅做字符串 != 判断，会导致低版本记录或热更基线误触发死循环/降级弹窗；
    此处统一按语义化版本号严格比大小，并保证版本号与 update_desc 说明完全一致。
    """
    norm_os = os_name.strip().lower()
    if not norm_os or norm_os == "web":
        return {}
    cur_rel = _get_current_release(db)
    if not cur_rel:
        return {}
    settings: OaSettings = getattr(request.app.state, "settings", None) or build_settings()
    target_ver = _resolve_desktop_binary_version(cur_rel, settings)
    if not has_newer_version(client_version, target_ver):
        return {}

    base_web_url = _resolve_base_web_url(settings, request)
    packages = scan_download_packages(settings, base_web_url)
    effective_os = _resolve_windows_channel_key(norm_os, request, packages)
    dl_url = _resolve_platform_download_url(effective_os, base_web_url, packages)
    if not dl_url:
        return {}
    target_rel = db.scalars(select(SysRelease).where(SysRelease.version == target_ver)).first() or cur_rel
    created_at = f"{target_rel.release_date} 00:00:00" if target_rel.release_date else ""
    return {
        "app_version": target_ver,
        "os": norm_os,
        "is_force": int(target_rel.is_force),
        "update_desc": _format_release_desc(target_rel),
        "download_url": dl_url,
        "created_at": created_at,
    }


@common_version_router.get("/updater/{os_name}/{client_version}", include_in_schema=False)
def serve_native_updater_check(
    os_name: str,
    client_version: str,
    request: Request,
    db: Session = Depends(get_db),
) -> Response:
    """接管 /v1/common/updater/{os}/{version}，按语义化版本号严格比大小防止误弹窗。"""
    norm_os = os_name.strip().lower()
    cur_rel = _get_current_release(db)
    if not cur_rel or not norm_os or norm_os == "web":
        return Response(status_code=204)
    settings: OaSettings = getattr(request.app.state, "settings", None) or build_settings()
    target_ver = _resolve_desktop_binary_version(cur_rel, settings)
    if not has_newer_version(client_version, target_ver):
        return Response(status_code=204)

    base_web_url = _resolve_base_web_url(settings, request)
    packages = scan_download_packages(settings, base_web_url)
    effective_os = _resolve_windows_channel_key(norm_os, request, packages)
    pkg = next((p for p in packages if p["platform"] == effective_os), None)
    dl_url = _resolve_platform_download_url(effective_os, base_web_url, packages)
    if not dl_url:
        return Response(status_code=204)
    target_rel = db.scalars(select(SysRelease).where(SysRelease.version == target_ver)).first() or cur_rel
    sig = (pkg or {}).get("sha512_b64", "") if norm_os in ("windows", "macos") else (pkg or {}).get("sha256", "")
    pub_date = (pkg or {}).get("updated_iso") or (
        f"{target_rel.release_date}T00:00:00Z" if target_rel.release_date else ""
    )
    payload = {
        "url": dl_url,
        "version": target_ver,
        "notes": _format_release_desc(target_rel),
        "pub_date": pub_date,
        "signature": sig,
    }
    return Response(
        content=json.dumps(payload, ensure_ascii=False),
        media_type="application/json; charset=utf-8",
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
    )
