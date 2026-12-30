"""FastAPI 应用组装、CORS 同域/多端支持、数据库自动建表与种子初始化、前端静态资源托管"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse

from .auth import invalidate_security_cache
from .config import OaSettings, build_settings
from .db import Base, get_session_factory, init_db_engine
from .im_notifier import ensure_approval_bot_in_tsdd
from .org_service import sync_users_from_tsdd_mysql
from .routers.auth_router import router as auth_router
from .routers.im_admin_router import router as im_admin_router
from .routers.im_user_hook_router import im_user_hook_router
from .routers.org_router import router as org_router
from .routers.rbac_router import router as rbac_router
from .routers.release_router import (
    common_version_router,
    pcupdater_router,
    router as release_router,
    sync_to_tsdd_app_version,
)
from .routers.workflow_router import router as workflow_router
from .seed import seed_all_defaults, seed_releases_from_manifest

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [enpu-oa] %(levelname)s %(message)s",
)
logger = logging.getLogger("enpu-oa")


def bootstrap_database(settings: OaSettings) -> None:
    invalidate_security_cache()
    engine = init_db_engine(settings.db_url)
    Base.metadata.create_all(bind=engine)
    session_factory = get_session_factory()
    with session_factory() as db:
        seed_all_defaults(db)
        cur_rel = seed_releases_from_manifest(db, manifest_path=settings.release_json_path)
        if settings.enable_tsdd_sync:
            ensure_approval_bot_in_tsdd(db, settings)
            sync_to_tsdd_app_version(db, settings, cur_rel)
            synced = sync_users_from_tsdd_mysql(db, bot_uid=settings.approval_bot_uid)
            if synced > 0:
                logger.info("已自动从 TangSengDaoDao 同步 %d 名存量员工至企业组织架构", synced)


def create_app(custom_settings: OaSettings | None = None) -> FastAPI:
    settings = custom_settings or build_settings()

    @asynccontextmanager
    async def lifespan(app_inst: FastAPI):
        bootstrap_database(settings)
        logger.info("enpu-oa 服务已就绪 (DB=%s)", settings.db_url.split("@")[-1])
        yield

    app = FastAPI(
        title="恩普内部通信 · 组织权限与审批工作流引擎 (enpu-oa)",
        version="1.0.0",
        lifespan=lifespan,
    )
    app.state.settings = settings

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    api_bundle = APIRouter()
    api_bundle.include_router(auth_router)
    api_bundle.include_router(im_admin_router)
    api_bundle.include_router(org_router)
    api_bundle.include_router(rbac_router)
    api_bundle.include_router(release_router)
    api_bundle.include_router(workflow_router)

    # 双前缀同时挂载，完美兼容 api.<域名>/v1/oa/* 与 <网页域名>/api/v1/oa/*
    app.include_router(api_bundle, prefix="/v1/oa")
    app.include_router(api_bundle, prefix="/api/v1/oa")

    # 接管桌面端 electron-updater 更新清单与移动端/通用版本检查（修复双重 URL、SHA-512 与版本号比大小防倒挂弹窗）
    app.include_router(pcupdater_router, prefix="/v1")
    app.include_router(pcupdater_router, prefix="/api/v1")
    app.include_router(common_version_router, prefix="/v1")
    app.include_router(common_version_router, prefix="/api/v1")

    # 透明接管自主注册（未填昵称默认取手机号）与修改个人昵称（0 延迟同步 OA 组织架构）
    app.include_router(im_user_hook_router, prefix="/v1")
    app.include_router(im_user_hook_router, prefix="/api/v1")

    @app.get("/oa-web", response_class=HTMLResponse, include_in_schema=False)
    @app.get("/oa-web/", response_class=HTMLResponse, include_in_schema=False)
    def serve_oa_spa_index():
        idx = settings.static_web_dir / "index.html"
        if idx.is_file():
            return FileResponse(idx, headers={"Cache-Control": "no-cache, no-store, must-revalidate"})
        return HTMLResponse(
            "<h3>恩普内部通信 OA 工作台前端尚未构建</h3><p>请运行 clients/oa_web 构建静态产物。</p>",
            status_code=200,
        )

    @app.get("/oa-web/{subpath:path}", include_in_schema=False)
    def serve_oa_spa_assets(subpath: str):
        web_root = settings.static_web_dir.resolve()
        candidate = (web_root / subpath).resolve()
        if web_root in candidate.parents and candidate.is_file():
            is_hashed_asset = "assets" in candidate.parts and candidate.suffix.lower() != ".html"
            hdrs = (
                {"Cache-Control": "public, max-age=31536000, immutable"}
                if is_hashed_asset
                else {"Cache-Control": "no-cache"}
            )
            return FileResponse(candidate, headers=hdrs)
        idx = web_root / "index.html"
        if idx.is_file():
            return FileResponse(idx, headers={"Cache-Control": "no-cache, no-store, must-revalidate"})
        raise HTTPException(status_code=404, detail="静态资源不存在")

    return app
