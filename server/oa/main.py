#!/usr/bin/env python3
"""恩普内部通信（EnpuIM）组织架构、RBAC 权限与审批流服务启动入口"""

import uvicorn

from enpu_oa.app import create_app
from enpu_oa.config import build_settings

settings = build_settings()
app = create_app(settings)

if __name__ == "__main__":
    uvicorn.run(
        app,
        host=settings.listen_host,
        port=settings.listen_port,
        log_level="info",
    )
