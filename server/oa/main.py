#!/usr/bin/env python3
"""恩普内部通信（EnpuIM）组织架构、RBAC 权限与审批流服务启动入口（支持高配机多 Worker 并发）"""

import os
import uvicorn

from enpu_oa.app import create_app
from enpu_oa.config import build_settings

settings = build_settings()
app = create_app(settings)

if __name__ == "__main__":
    workers = max(1, int(os.environ.get("OA_WORKERS", "1") or "1"))
    if workers > 1:
        uvicorn.run(
            "enpu_oa.app:create_app",
            factory=True,
            host=settings.listen_host,
            port=settings.listen_port,
            workers=workers,
            log_level="info",
        )
    else:
        uvicorn.run(
            app,
            host=settings.listen_host,
            port=settings.listen_port,
            log_level="info",
        )
