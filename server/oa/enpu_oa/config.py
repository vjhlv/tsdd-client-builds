"""enpu-oa 运行时配置管理（自动兼容 /opt/tsdd/.env 与本地开发/测试环境）"""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote_plus


@dataclass
class OaSettings:
    listen_host: str
    listen_port: int
    db_url: str
    tsdd_internal_api: str
    wukongim_api_url: str
    admin_username: str
    admin_password: str
    jwt_secret: str
    upload_dir: Path
    static_web_dir: Path
    enable_tsdd_sync: bool
    approval_bot_uid: str
    approval_bot_name: str
    public_web_url: str = ""
    download_dir: Path = Path("/var/www/tsdd-download")
    release_json_path: Path = Path("RELEASE.json")
    render_download_script: Path = Path("render-download-page.py")
    logo_svg_path: Path = Path("enpu-logo-rounded.svg")


def build_settings() -> OaSettings:
    listen_host = os.environ.get("OA_LISTEN_HOST", "127.0.0.1").strip()
    listen_port = int(os.environ.get("OA_LISTEN_PORT", "8096"))

    db_url = os.environ.get("OA_DB_URL", "").strip()
    if not db_url:
        mysql_pwd = os.environ.get("MYSQL_ROOT_PASSWORD", "").strip()
        mysql_db = os.environ.get("MYSQL_DATABASE", "im").strip() or "im"
        mysql_host = os.environ.get("OA_MYSQL_HOST", "127.0.0.1").strip()
        mysql_port = os.environ.get("OA_MYSQL_PORT", "3306").strip()
        mysql_user = os.environ.get("OA_MYSQL_USER", "root").strip()
        if mysql_pwd:
            encoded_pwd = quote_plus(mysql_pwd)
            db_url = f"mysql+pymysql://{mysql_user}:{encoded_pwd}@{mysql_host}:{mysql_port}/{mysql_db}?charset=utf8mb4"
        else:
            default_sqlite = Path(os.environ.get("OA_DATA_DIR", "./oa_data")).resolve() / "enpu_oa.db"
            default_sqlite.parent.mkdir(parents=True, exist_ok=True)
            db_url = f"sqlite:///{default_sqlite.as_posix()}"

    tsdd_api = os.environ.get("TSDD_INTERNAL_API", "http://127.0.0.1:8090").strip().rstrip("/")
    wk_api = os.environ.get("TS_WUKONGIM_APIURL", os.environ.get("WUKONGIM_API_URL", "http://127.0.0.1:5001")).strip().rstrip("/")

    admin_user = os.environ.get("OA_ADMIN_USER", "superAdmin").strip() or "superAdmin"
    admin_pwd = os.environ.get("TS_ADMINPWD", os.environ.get("ADMIN_PWD", "EnpuAdmin2026!")).strip()

    raw_secret = os.environ.get("WK_JWT_SECRET", os.environ.get("OA_JWT_SECRET", "")).strip()
    if not raw_secret:
        raw_secret = hashlib.sha256(f"enpu-oa-{admin_pwd}".encode("utf-8")).hexdigest()

    base_dir = Path(__file__).resolve().parent.parent
    upload_dir = Path(os.environ.get("OA_UPLOAD_DIR", str(base_dir / "oa_uploads"))).resolve()
    upload_dir.mkdir(parents=True, exist_ok=True)

    static_web_dir = Path(os.environ.get("OA_STATIC_WEB_DIR", str(base_dir / "web_dist"))).resolve()
    enable_sync = os.environ.get("OA_ENABLE_TSDD_SYNC", "1").strip().lower() not in ("0", "false", "no")

    repo_root = base_dir.parent.parent
    public_web_url = (
        os.environ.get("OA_PUBLIC_WEB_URL", "").strip()
        or os.environ.get("TS_EXTERNAL_WEBLOGINURL", "").strip()
    ).rstrip("/")
    download_dir = Path(os.environ.get("OA_DOWNLOAD_DIR", "/var/www/tsdd-download")).resolve()

    default_release_json = base_dir / "RELEASE.json"
    if not default_release_json.exists() and (repo_root / "RELEASE.json").exists():
        default_release_json = repo_root / "RELEASE.json"
    release_json_path = Path(os.environ.get("OA_RELEASE_JSON", str(default_release_json))).resolve()

    default_render_script = Path("/opt/enpu-im/server/scripts/render-download-page.py")
    if not default_render_script.exists():
        default_render_script = repo_root / "server" / "scripts" / "render-download-page.py"
    render_download_script = Path(
        os.environ.get("OA_RENDER_DOWNLOAD_SCRIPT", str(default_render_script))
    ).resolve()

    default_logo_svg = Path("/opt/enpu-im/brand/enpu-logo-rounded.svg")
    if not default_logo_svg.exists():
        default_logo_svg = repo_root / "brand" / "enpu-logo-rounded.svg"
    logo_svg_path = Path(os.environ.get("OA_LOGO_SVG", str(default_logo_svg))).resolve()

    return OaSettings(
        listen_host=listen_host,
        listen_port=listen_port,
        db_url=db_url,
        tsdd_internal_api=tsdd_api,
        wukongim_api_url=wk_api,
        admin_username=admin_user,
        admin_password=admin_pwd,
        jwt_secret=raw_secret,
        upload_dir=upload_dir,
        static_web_dir=static_web_dir,
        enable_tsdd_sync=enable_sync,
        approval_bot_uid=os.environ.get("OA_BOT_UID", "u_enpu_approval").strip(),
        approval_bot_name=os.environ.get("OA_BOT_NAME", "审批通知").strip(),
        public_web_url=public_web_url,
        download_dir=download_dir,
        release_json_path=release_json_path,
        render_download_script=render_download_script,
        logo_svg_path=logo_svg_path,
    )
