"""
浪潮 NF5280M5 + Debian 13 (Trixie) 物理机全链路自动化部署演练与混沌测试套件。

严格遵循本地安全红线：
- 绝不连接任何现网服务器；
- 在 Windows 宿主机上强制使用 Git Bash (C:\\Program Files\\Git\\bin\\bash.exe)，
  并注入 MSYS_NO_PATHCONV=1 与 MSYS2_ARG_CONV_EXCL=* 防止类 Unix 路径被篡改；
- 所有演练均在 pytest tmp_path 隔离目录与本机回环临时端口中完成。
"""

from __future__ import annotations

import base64
import hashlib
import http.server
import json
import os
import re
import shutil
import subprocess
import tarfile
import threading
from pathlib import Path
from typing import Any

SERVER_DIR = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SERVER_DIR / "scripts"
OA_REQUIREMENTS = SERVER_DIR / "oa" / "requirements.txt"
GIT_BASH_WINDOWS = Path(r"C:\Program Files\Git\bin\bash.exe")


# ---------------------------------------------------------------------------
# 通用工具：Git Bash 执行器、POSIX 路径转换、软链构造、Caddyfile 解析与 Mock IM
# ---------------------------------------------------------------------------

def get_bash_executable() -> str:
    """获取可靠的 Bash 可执行路径（Windows 强制 Git Bash，禁止命中 WSL 存根）。"""
    if os.name == "nt":
        assert GIT_BASH_WINDOWS.is_file(), (
            f"未找到 Git Bash：{GIT_BASH_WINDOWS}，Windows 下严禁调用裸 bash 命中 WSL 存根"
        )
        return str(GIT_BASH_WINDOWS)
    bash = shutil.which("bash")
    assert bash is not None, "当前 Linux/POSIX 环境未找到 bash"
    return bash


def to_bash_path(path: Path | str) -> str:
    """将宿主机路径转换为 Git Bash 可直接识别的 POSIX 路径（/c/...）。"""
    raw = str(path)
    if os.name != "nt":
        return raw
    normalized = raw.replace("\\", "/")
    if len(normalized) >= 2 and normalized[1] == ":":
        drive = normalized[0].lower()
        rest = normalized[2:]
        if not rest.startswith("/"):
            rest = "/" + rest
        return f"/{drive}{rest}"
    return normalized


def build_bash_env(extra_env: dict[str, str] | None = None) -> dict[str, str]:
    """构造带 MSYS2 路径保护的环境变量，避免 /etc、/opt/tsdd、/data 被改写。"""
    env = os.environ.copy()
    env["MSYS_NO_PATHCONV"] = "1"
    env["MSYS2_ARG_CONV_EXCL"] = "*"
    env.setdefault("LANG", "C.UTF-8")
    env.setdefault("LC_ALL", "C.UTF-8")
    if extra_env:
        env.update(extra_env)
    return env


def run_git_bash(
    args: list[str],
    extra_env: dict[str, str] | None = None,
    cwd: Path | None = None,
    timeout: int = 90,
) -> subprocess.CompletedProcess[str]:
    """通过 Git Bash 执行脚本并返回 CompletedProcess。"""
    cmd = [get_bash_executable(), *args]
    return subprocess.run(
        cmd,
        env=build_bash_env(extra_env),
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )


def create_directory_symlink(target: Path, link_path: Path) -> str:
    """创建指向 RAID1 模拟数据目录的软链接。

    - Linux/POSIX：原生 os.symlink
    - Windows：优先 os.symlink；若非管理员触发 WinError 1314，则使用 NTFS 目录联接
      (mklink /J)，Git Bash 与 GNU tar 会将其识别为真实符号链接 (lrwxrwxrwx / SYMTYPE)。
    """
    if os.name != "nt":
        os.symlink(target, link_path)
        return "posix-symlink"
    try:
        os.symlink(target, link_path, target_is_directory=True)
        return "win-symlink"
    except OSError:
        res = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link_path), str(target)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        assert res.returncode == 0, f"创建 NTFS 目录联接失败：{res.stdout}\n{res.stderr}"
        return "ntfs-junction"


def parse_caddy_top_level_blocks(caddyfile_text: str) -> dict[str, str]:
    """按花括号深度解析 Caddyfile 顶层站点块与公共片段，返回 {header: body}。"""
    blocks: dict[str, str] = {}
    lines = caddyfile_text.splitlines()
    current_header: str | None = None
    depth = 0
    buf: list[str] = []

    for raw_line in lines:
        stripped = raw_line.split("#", 1)[0].strip()
        if current_header is None:
            if not stripped:
                continue
            if stripped.endswith("{"):
                current_header = stripped[:-1].strip()
                depth = stripped.count("{") - stripped.count("}")
                buf = [raw_line]
                if depth <= 0:
                    blocks[current_header] = "\n".join(buf)
                    current_header = None
                    buf = []
        else:
            buf.append(raw_line)
            depth += stripped.count("{") - stripped.count("}")
            if depth <= 0:
                blocks[current_header] = "\n".join(buf)
                current_header = None
                buf = []
                depth = 0

    return blocks


def find_caddy_block(blocks: dict[str, str], key_token: str) -> str:
    """从顶层块字典中查找包含指定域名或片段名的块内容。"""
    for header, body in blocks.items():
        tokens = [t.strip(",") for t in header.split()]
        if key_token in tokens or header == key_token:
            return body
    raise AssertionError(f"Caddyfile 中未找到目标块：{key_token}，已有顶层块：{list(blocks.keys())}")


def strip_comments(text: str) -> str:
    """剔除 # 开头注释行，仅保留有效指令文本。"""
    return "\n".join(
        line for line in text.splitlines() if not line.lstrip().startswith("#")
    )


def find_rendered_file(root: Path, candidates: list[str]) -> Path:
    """按候选相对路径优先定位渲染产物，并回退按文件名递归查找。"""
    for rel in candidates:
        candidate = root / rel
        if candidate.is_file():
            return candidate
    target_names = {Path(c).name for c in candidates}
    for found in root.rglob("*"):
        if found.is_file() and found.name in target_names:
            return found
    all_files = [str(p.relative_to(root)) for p in sorted(root.rglob("*")) if p.is_file()]
    raise AssertionError(
        f"未在渲染输出目录找到预期文件 {candidates}；实际生成文件：{all_files}"
    )


class MockWuKongServer:
    """本地临时 Mock WuKongIM HTTP 服务，用于验证 ops-watchdog 告警推送与冷却去重。"""

    def __init__(self) -> None:
        self.received_requests: list[dict[str, Any]] = []
        self._lock = threading.Lock()
        self._server: http.server.ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def base_url(self) -> str:
        assert self._server is not None
        host, port = self._server.server_address
        return f"http://{host}:{port}"

    def __enter__(self) -> "MockWuKongServer":
        outer = self

        class _Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("Content-Length", "0"))
                raw_body = self.rfile.read(length)
                body_text = raw_body.decode("utf-8", errors="replace")
                parsed: Any = None
                decoded_payload: Any = None
                try:
                    parsed = json.loads(body_text)
                    if isinstance(parsed, dict) and isinstance(parsed.get("payload"), str):
                        raw_payload = base64.b64decode(parsed["payload"]).decode("utf-8", errors="replace")
                        try:
                            decoded_payload = json.loads(raw_payload)
                        except json.JSONDecodeError:
                            decoded_payload = raw_payload
                except json.JSONDecodeError:
                    parsed = None

                with outer._lock:
                    outer.received_requests.append(
                        {
                            "path": self.path,
                            "headers": dict(self.headers),
                            "raw_body": body_text,
                            "json": parsed,
                            "decoded_payload": decoded_payload,
                        }
                    )

                resp = json.dumps({"status": 200, "ok": True}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(resp)))
                self.end_headers()
                self.wfile.write(resp)

            def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
                return

        self._server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
        if self._thread is not None:
            self._thread.join(timeout=5)


# ===========================================================================
# 演练场景 1：全量 Shell 语法与 Debian 13 静态审计
# ===========================================================================

class TestScenario1ShellSyntaxAndDebian13Audit:
    """验证所有运维脚本零语法错误、LF 换行符，以及 Debian 13 / Python 3.13 兼容性。"""

    def test_all_shell_scripts_pass_bash_syntax_and_lf_check(self) -> None:
        scripts = sorted(
            list(SERVER_DIR.glob("*.sh")) + list(SCRIPTS_DIR.glob("*.sh"))
        )
        assert scripts, "未发现任何 Shell 脚本"

        expected_names = {
            "install.sh",
            "backup.sh",
            "healthcheck.sh",
            "uninstall.sh",
            "preflight-check.sh",
            "optimize-and-harden-debian13.sh",
            "ops-watchdog.sh",
            "create-user.sh",
        }
        actual_names = {p.name for p in scripts}
        missing = expected_names - actual_names
        assert not missing, f"缺少关键物理机部署/运维脚本：{sorted(missing)}"

        for script in scripts:
            raw_bytes = script.read_bytes()
            assert b"\r\n" not in raw_bytes, (
                f"脚本 {script.relative_to(SERVER_DIR)} 含 CRLF 换行符，将在 Linux 物理机报错退出"
            )
            assert b"154.36.185.215" not in raw_bytes, (
                f"脚本 {script.relative_to(SERVER_DIR)} 严禁硬编码现网服务器 IP"
            )
            res = run_git_bash(["-n", to_bash_path(script)])
            assert res.returncode == 0, (
                f"脚本语法校验失败：{script.relative_to(SERVER_DIR)}\n"
                f"stdout:\n{res.stdout}\nstderr:\n{res.stderr}"
            )

    def test_install_sh_debian13_package_compatibility(self) -> None:
        install_sh = SERVER_DIR / "install.sh"
        content = install_sh.read_text(encoding="utf-8")
        active_code = strip_comments(content)

        # Debian 13 (Trixie) 已彻底移除 lsb-release 包
        assert "lsb-release" not in active_code, (
            "install.sh 仍包含 Debian 13 已废弃的 lsb-release 软件包"
        )
        assert "chrony" in active_code, "install.sh 应安装 chrony 以保证物理机时钟同步"
        assert "python3-segno" in active_code, "install.sh 应包含 python3-segno 容错安装"

    def test_oa_requirements_python313_compatibility(self) -> None:
        assert OA_REQUIREMENTS.is_file(), f"未找到 {OA_REQUIREMENTS}"
        lines = [
            line.strip()
            for line in OA_REQUIREMENTS.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.strip().startswith("#")
        ]
        assert lines, "requirements.txt 为空"

        has_segno = False
        for req in lines:
            pkg_spec = req.split("#", 1)[0].strip()
            if pkg_spec.lower().startswith("segno"):
                has_segno = True
            assert "==" not in pkg_spec, (
                f"依赖 {pkg_spec} 锁死了固定版本 (==)，可能导致 Debian 13 Python 3.13 缺少 wheel"
            )
            assert ">=" in pkg_spec, f"依赖 {pkg_spec} 未使用 >= 兼容版本区间"

        assert has_segno, "server/oa/requirements.txt 必须包含 segno 依赖"


# ===========================================================================
# 演练场景 2：浪潮 NF5280M5（32GB 内存 + 企业机房双 IP NAT）渲染演练
# ===========================================================================

class TestScenario2InspurNF5280M5DryRunRender:
    """模拟 32GB 内存与公网/内网双 IP NAT 拓扑，验证 install.sh 全量配置渲染。"""

    def test_dry_run_render_32gb_dual_ip_nat(self, tmp_path: Path) -> None:
        out_dir = tmp_path / "rendered_nf5280m5"
        out_dir.mkdir(parents=True, exist_ok=True)

        install_sh = SERVER_DIR / "install.sh"
        res = run_git_bash(
            [
                to_bash_path(install_sh),
                "--dry-run-render",
                to_bash_path(out_dir),
                "--ip",
                "203.0.113.88",
                "--lan-ip",
                "192.168.10.50",
                "--web-domain",
                "im.enpu.test",
                "--api-domain",
                "api.im.enpu.test",
                "--ws-domain",
                "ws.im.enpu.test",
                "--email",
                "ops@enpu.test",
            ],
            extra_env={"MOCK_MEM_MB": "32768"},
        )
        assert res.returncode == 0, (
            f"install.sh --dry-run-render 执行失败 (rc={res.returncode})\n"
            f"stdout:\n{res.stdout}\nstderr:\n{res.stderr}"
        )

        # 1) 验证 .env 内存档位与双 IP 参数
        env_file = find_rendered_file(out_dir, [".env"])
        env_text = env_file.read_text(encoding="utf-8")
        assert re.search(r"^OA_WORKERS=['\"]?3['\"]?$", env_text, re.MULTILINE), (
            f"32GB 内存下 .env 应生成 OA_WORKERS=3，实际内容：\n{env_text}"
        )
        assert re.search(r"^MYSQL_INNODB_POOL=['\"]?4096M['\"]?$", env_text, re.MULTILINE), (
            f"32GB 内存下 .env 应生成 MYSQL_INNODB_POOL=4096M，实际内容：\n{env_text}"
        )
        assert re.search(r"^LAN_IP=['\"]?192\.168\.10\.50['\"]?$", env_text, re.MULTILINE), (
            f".env 缺少 LAN_IP=192.168.10.50，实际内容：\n{env_text}"
        )
        assert re.search(r"^WK_WHITELISTOFFOFPERSON=['\"]?true['\"]?$", env_text, re.MULTILINE), (
            f"企业内部通信 .env 必须默认开启 WK_WHITELISTOFFOFPERSON=true 支持组织架构免加好友直聊，实际内容：\n{env_text}"
        )

        # 2) 验证 turnserver.conf 双 IP NAT 映射
        turn_file = find_rendered_file(out_dir, ["rtc/turnserver.conf", "turnserver.conf"])
        turn_text = turn_file.read_text(encoding="utf-8")
        assert "external-ip=203.0.113.88/192.168.10.50" in turn_text, (
            f"turnserver.conf 未正确渲染双 IP NAT external-ip=203.0.113.88/192.168.10.50：\n{turn_text}"
        )
        assert "__COTURN_EXTERNAL_IP__" not in turn_text and "__EXTERNAL_IP__" not in turn_text, (
            "turnserver.conf 残留未替换的模板占位符"
        )

        # 3) 验证 Caddyfile 安全头、敏感路径拦截与 iframe 嵌入兼容性铁律
        caddy_file = find_rendered_file(out_dir, ["caddy/Caddyfile", "Caddyfile"])
        caddy_text = caddy_file.read_text(encoding="utf-8")
        caddy_active = strip_comments(caddy_text)

        assert re.search(r"header\s+-Server\b|-Server\b", caddy_active), (
            f"Caddyfile 缺少隐藏 Server 指纹配置 (header -Server)：\n{caddy_text}"
        )
        assert "X-Content-Type-Options" in caddy_active, (
            "Caddyfile 缺少 X-Content-Type-Options 安全响应头"
        )
        assert "/.env*" in caddy_active and "/.git*" in caddy_active, (
            "Caddyfile 缺少对 /.env* 与 /.git* 扫描路径的拦截规则"
        )
        for placeholder in ("__WEB_DOMAIN__", "__API_DOMAIN__", "__WS_DOMAIN__", "__ACME_EMAIL__"):
            assert placeholder not in caddy_text, f"Caddyfile 残留未替换占位符 {placeholder}"

        blocks = parse_caddy_top_level_blocks(caddy_text)
        web_block = find_caddy_block(blocks, "im.enpu.test")
        web_block_active = strip_comments(web_block)
        assert "X-Frame-Options" not in web_block_active, (
            "严重兼容红线违规：im.enpu.test 站点块内绝对禁止配置 X-Frame-Options（会破坏五端 iframe 嵌入）！"
        )

        # 同时核查 im.enpu.test 所 import 的公共片段也不得携带 X-Frame-Options
        for imported_name in re.findall(r"^\s*import\s+([A-Za-z0-9_.-]+)", web_block_active, re.MULTILINE):
            snippet_key = f"({imported_name})"
            if snippet_key in blocks:
                snippet_active = strip_comments(blocks[snippet_key])
                assert "X-Frame-Options" not in snippet_active, (
                    f"严重兼容红线违规：im.enpu.test 引入的公共片段 {snippet_key} 包含 X-Frame-Options！"
                )

        # API 站点应独立携带 X-Frame-Options "DENY"
        api_block = find_caddy_block(blocks, "api.im.enpu.test")
        assert 'X-Frame-Options "DENY"' in strip_comments(api_block), (
            "api.im.enpu.test 站点块应单独配置 X-Frame-Options \"DENY\""
        )

        # 4) 验证 systemd 音视频服务文件描述符上限与安全隔离项
        rtc_service = find_rendered_file(out_dir, ["rtc/enpu-rtc.service", "enpu-rtc.service"])
        lk_service = find_rendered_file(out_dir, ["rtc/enpu-livekit.service", "enpu-livekit.service"])
        for svc_path in (rtc_service, lk_service):
            svc_text = svc_path.read_text(encoding="utf-8")
            assert "LimitNOFILE=65535" in svc_text, f"{svc_path.name} 缺少 LimitNOFILE=65535"
            assert "NoNewPrivileges=true" in svc_text, f"{svc_path.name} 缺少 NoNewPrivileges=true"
            assert "PrivateTmp=true" in svc_text, f"{svc_path.name} 缺少 PrivateTmp=true"

    def test_dry_run_render_single_public_ip_no_nat_slash(self, tmp_path: Path) -> None:
        """当公网 IP 与内网 IP 相同时（无 NAT 映射），external-ip 不应拼出多余斜杠。"""
        out_dir = tmp_path / "rendered_direct_ip"
        out_dir.mkdir(parents=True, exist_ok=True)

        res = run_git_bash(
            [
                to_bash_path(SERVER_DIR / "install.sh"),
                "--dry-run-render",
                to_bash_path(out_dir),
                "--ip",
                "203.0.113.88",
                "--lan-ip",
                "203.0.113.88",
                "--web-domain",
                "im.enpu.test",
                "--api-domain",
                "api.im.enpu.test",
                "--ws-domain",
                "ws.im.enpu.test",
                "--email",
                "ops@enpu.test",
            ],
            extra_env={"MOCK_MEM_MB": "32768"},
        )
        assert res.returncode == 0, f"直连公网 IP 演练失败：\n{res.stdout}\n{res.stderr}"
        turn_text = find_rendered_file(out_dir, ["rtc/turnserver.conf"]).read_text(encoding="utf-8")
        assert re.search(r"^external-ip=203\.0\.113\.88\s*$", turn_text, re.MULTILINE), (
            f"非 NAT 场景 turnserver.conf 应渲染单 IP external-ip=203.0.113.88：\n{turn_text}"
        )

    def test_dry_run_render_private_single_ip_internal_tls(self, tmp_path: Path) -> None:
        """纯内网单 IP (192.168.2.50) 部署应自动启用单站合并、tls internal、:8443/:9443 与内网 coturn 放行。"""
        out_dir = tmp_path / "rendered_lan_ip"
        out_dir.mkdir(parents=True, exist_ok=True)

        res = run_git_bash(
            [
                to_bash_path(SERVER_DIR / "install.sh"),
                "--dry-run-render",
                to_bash_path(out_dir),
                "--ip",
                "192.168.2.50",
                "--lan-ip",
                "192.168.2.50",
                "--email",
                "ops@enpu.local",
            ],
            extra_env={"MOCK_MEM_MB": "32768"},
        )
        assert res.returncode == 0, f"纯内网单 IP 演练失败：\n{res.stdout}\n{res.stderr}"

        # 1) .env 验证
        env_text = find_rendered_file(out_dir, [".env"]).read_text(encoding="utf-8")
        assert "USE_INTERNAL_TLS=1" in env_text
        assert "ADMIN_DOMAIN=192.168.2.50:8443" in env_text
        assert "TS_EXTERNAL_BASEURL=https://192.168.2.50" in env_text
        assert "TS_EXTERNAL_WEBLOGINURL=https://192.168.2.50" in env_text
        assert "TS_MINIO_DOWNLOADURL=https://192.168.2.50:9443" in env_text
        assert "sslip.io" not in env_text, "纯内网私有 IP 严禁再拼接 sslip.io"

        # 2) Caddyfile 验证：单主站块 + tls internal + 无重复块 + 无 X-Frame-Options
        caddy_text = find_rendered_file(out_dir, ["caddy/Caddyfile"]).read_text(encoding="utf-8")
        caddy_active = strip_comments(caddy_text)
        assert caddy_active.count("https://192.168.2.50 {") == 1, (
            f"单 IP 合并模式只能有 1 个 https://192.168.2.50 站点块：\n{caddy_text}"
        )
        assert "http://192.168.2.50:80 {" in caddy_active
        assert "https://192.168.2.50:8443 {" in caddy_active
        assert "https://192.168.2.50:9443 {" in caddy_active
        assert caddy_active.count("tls internal") >= 3
        assert "X-Frame-Options" not in caddy_active, (
            "单 IP 合并模式严禁配置 X-Frame-Options（会破坏五端 iframe 嵌入）"
        )
        assert "handle /v1/*" in caddy_active
        assert "reverse_proxy 127.0.0.1:8090" in caddy_active
        assert "reverse_proxy 127.0.0.1:18082" in caddy_active

        # 3) turnserver.conf 验证：移除私有网段限制但保留本机回环/链路本地 SSRF 防护
        turn_text = find_rendered_file(out_dir, ["rtc/turnserver.conf"]).read_text(encoding="utf-8")
        assert "denied-peer-ip=192.168.0.0-192.168.255.255" not in turn_text
        assert "denied-peer-ip=10.0.0.0-10.255.255.255" not in turn_text
        assert "denied-peer-ip=172.16.0.0-172.31.255.255" not in turn_text
        assert "no-loopback-peers" in turn_text
        assert "denied-peer-ip=127.0.0.0-127.255.255.255" in turn_text
        assert "denied-peer-ip=169.254.0.0-169.254.255.255" in turn_text

    def test_dry_run_render_custom_https_port_8443_with_dns01_cert(self, tmp_path: Path) -> None:
        """运营商封禁 80/443 时：使用 --https-port 8443 与 DNS-01 通配符证书应渲染真实 TLS 且保护 iframe。"""
        out_dir = tmp_path / "rendered_8443_dns01"
        out_dir.mkdir(parents=True, exist_ok=True)

        res = run_git_bash(
            [
                to_bash_path(SERVER_DIR / "install.sh"),
                "--dry-run-render",
                to_bash_path(out_dir),
                "--ip",
                "120.211.62.218",
                "--lan-ip",
                "120.211.62.218",
                "--domain",
                "im.hbepyy.test",
                "--https-port",
                "8443",
                "--tls-cert",
                "/etc/caddy/certs/im.hbepyy.test.crt",
                "--tls-key",
                "/etc/caddy/certs/im.hbepyy.test.key",
                "--email",
                "ops@hbepyy.test",
            ],
            extra_env={"MOCK_MEM_MB": "32768"},
        )
        assert res.returncode == 0, f"8443 DNS-01 演练失败：\n{res.stdout}\n{res.stderr}"

        env_text = find_rendered_file(out_dir, [".env"]).read_text(encoding="utf-8")
        assert "USE_INTERNAL_TLS=0" in env_text
        assert "HTTPS_PORT=8443" in env_text
        assert "TS_EXTERNAL_WEBLOGINURL=https://im.hbepyy.test:8443" in env_text
        assert "TS_EXTERNAL_BASEURL=https://api.im.hbepyy.test:8443" in env_text
        assert "ADMIN_DOMAIN=admin.im.hbepyy.test:8443" in env_text
        assert "TS_MINIO_DOWNLOADURL=https://minio.im.hbepyy.test:8443" in env_text
        assert "WK_EXTERNAL_WSSADDR=wss://im.hbepyy.test:8443/ws" in env_text
        assert "LIVEKIT_WS_URL=wss://api.im.hbepyy.test:8443/livekit" in env_text

        caddy_text = find_rendered_file(out_dir, ["caddy/Caddyfile"]).read_text(encoding="utf-8")
        caddy_active = strip_comments(caddy_text)
        assert "auto_https disable_redirects" in caddy_active
        assert "tls internal" not in caddy_active
        assert "tls /etc/caddy/certs/im.hbepyy.test.crt /etc/caddy/certs/im.hbepyy.test.key" in caddy_active
        for host in (
            "https://im.hbepyy.test:8443",
            "https://admin.im.hbepyy.test:8443",
            "https://api.im.hbepyy.test:8443",
            "https://minio.im.hbepyy.test:8443",
        ):
            assert f"{host} {{" in caddy_active, f"Caddyfile 缺少站点块 {host}"

        blocks = parse_caddy_top_level_blocks(caddy_text)
        web_block = strip_comments(find_caddy_block(blocks, "https://im.hbepyy.test:8443"))
        assert "X-Frame-Options" not in web_block
        api_block = strip_comments(find_caddy_block(blocks, "https://api.im.hbepyy.test:8443"))
        assert "@api_non_embed not path /oa-web* /rtc-web*" in api_block
        assert 'header @api_non_embed X-Frame-Options "DENY"' in api_block
        assert "handle /v1/common/appversion/*/*" in api_block
        assert "handle /v1/user/register" in api_block
        assert "handle /v1/user/current" in api_block
        assert "reverse_proxy 127.0.0.1:8096" in api_block
        assert "handle /v1/user/register" in web_block
        assert "handle /v1/user/current" in web_block


# ===========================================================================
# 演练场景 3：RAID1 /data 软链接备份与字节级还原演练
# ===========================================================================

class TestScenario3Raid1SymlinkBackupAndRestore:
    """验证 backup.sh 正确解引用 /data 软链、校验 SHA-256、同步异机 NAS/钩子及空间保护。"""

    def test_backup_dereferences_raid1_symlink_and_verifies_sha256_and_hook(
        self, tmp_path: Path
    ) -> None:
        backup_sh = SERVER_DIR / "backup.sh"
        backup_src = backup_sh.read_text(encoding="utf-8")
        assert re.search(r"tar\s+-[a-zA-Z]*h[a-zA-Z]*\b|--dereference", backup_src), (
            "backup.sh 中 tar 打包命令未显式启用 -h/--dereference，会导致 RAID1 软链接备份为空壳！"
        )

        # 构造模拟 RAID1 /data 存储目录与随机二进制测试文件
        raid_minio_dir = tmp_path / "data" / "enpu-miniodata"
        bucket_dir = raid_minio_dir / "bucket"
        bucket_dir.mkdir(parents=True, exist_ok=True)
        payload_bytes = b"\x89PNG\r\n\x1a\nENPU-RAID1-TEST-" + os.urandom(32768) + b"\x00\xffEND"
        (bucket_dir / "chat_photo.bin").write_bytes(payload_bytes)

        # 构造模拟 INSTALL_DIR、本地备份目录与异机 NAS 目录
        install_dir = tmp_path / "opt_tsdd"
        backup_root = tmp_path / "backups"
        nas_dir = tmp_path / "nas_offsite"
        hook_marker = tmp_path / "remote_sync_triggered.txt"
        install_dir.mkdir(parents=True, exist_ok=True)
        backup_root.mkdir(parents=True, exist_ok=True)
        nas_dir.mkdir(parents=True, exist_ok=True)

        # 建立真实软链接（Windows 非管理员使用 NTFS Junction，Git Bash tar 识别为 SYMTYPE）
        miniodata_link = install_dir / "miniodata"
        link_kind = create_directory_symlink(raid_minio_dir, miniodata_link)

        # 其他必要数据目录与配置文件
        (install_dir / "wukongim").mkdir(parents=True, exist_ok=True)
        (install_dir / "wukongim" / "msg.dat").write_bytes(b"wukongim-wal-001")
        (install_dir / "tsdd").mkdir(parents=True, exist_ok=True)
        (install_dir / "tsdd" / "app.dat").write_bytes(b"tsdd-state-001")
        (install_dir / "oa" / "uploads").mkdir(parents=True, exist_ok=True)
        (install_dir / "oa" / "uploads" / "sign.png").write_bytes(b"oa-signature-bytes")
        (install_dir / "docker-compose.yaml").write_text("services: {}\n", encoding="utf-8")

        hook_marker_posix = to_bash_path(hook_marker)
        (install_dir / ".env").write_text(
            "\n".join(
                [
                    "MYSQL_DATABASE=tsdd_test",
                    "MYSQL_ROOT_PASSWORD=rehearsal_dummy_pwd",
                    f"BACKUP_NAS_DIR={to_bash_path(nas_dir)}",
                    (
                        "BACKUP_REMOTE_SYNC_CMD="
                        f"'printf \"archive=%s\\nsha=%s\\n\" \"${{BACKUP_ARCHIVE}}\" \"${{BACKUP_SHA256}}\" > \"{hook_marker_posix}\"'"
                    ),
                ]
            )
            + "\n",
            encoding="utf-8",
        )

        # 执行 backup.sh（跳过 Docker mysqldump，测试纯数据归档 + 校验 + NAS + 异机钩子）
        res = run_git_bash(
            [
                to_bash_path(backup_sh),
                to_bash_path(install_dir),
                to_bash_path(backup_root),
            ],
            extra_env={
                "BACKUP_SKIP_DB": "1",
                "BACKUP_MIN_FREE_MB": "1",
                "INSTALL_DIR": to_bash_path(install_dir),
                "BACKUP_ROOT": to_bash_path(backup_root),
            },
        )
        assert res.returncode == 0, (
            f"backup.sh 执行失败 (rc={res.returncode}, link_kind={link_kind})\n"
            f"stdout:\n{res.stdout}\nstderr:\n{res.stderr}"
        )

        # 1) 验证生成归档与 .sha256 校验文件
        archives = sorted(backup_root.glob("enpu-im-backup-*.tar.gz"))
        assert len(archives) == 1, f"预期生成 1 个备份归档，实际：{archives}"
        archive_path = archives[0]

        sha_path = Path(f"{archive_path}.sha256")
        assert sha_path.is_file(), f"缺少 SHA-256 校验文件：{sha_path}"
        recorded_hash = sha_path.read_text(encoding="utf-8").strip().split()[0].lower()
        actual_hash = hashlib.sha256(archive_path.read_bytes()).hexdigest().lower()
        assert recorded_hash == actual_hash, (
            f"SHA-256 校验值不匹配：记录={recorded_hash}，实算={actual_hash}"
        )

        # 2) 验证异机 NAS 同步副本一致
        nas_archive = nas_dir / archive_path.name
        nas_sha = nas_dir / sha_path.name
        assert nas_archive.is_file() and nas_sha.is_file(), "BACKUP_NAS_DIR 未同步归档与校验文件"
        assert hashlib.sha256(nas_archive.read_bytes()).hexdigest().lower() == actual_hash

        # 3) 完整解压外层归档与内层 data-dirs.tar.gz，执行字节级还原验证
        outer_extract = tmp_path / "restore_outer"
        inner_extract = tmp_path / "restore_inner"
        outer_extract.mkdir(parents=True, exist_ok=True)
        inner_extract.mkdir(parents=True, exist_ok=True)

        with tarfile.open(archive_path, "r:gz") as tf:
            tf.extractall(outer_extract)

        data_tar = outer_extract / "data-dirs.tar.gz"
        assert data_tar.is_file(), "外层备份归档中缺少 data-dirs.tar.gz"

        with tarfile.open(data_tar, "r:gz") as inner_tf:
            members = inner_tf.getmembers()
            minio_members = [m for m in members if m.name.rstrip("/") == "miniodata"]
            assert minio_members, "data-dirs.tar.gz 中缺少 miniodata 目录条目"
            assert not minio_members[0].issym(), (
                "严重缺陷：data-dirs.tar.gz 中的 miniodata 仍是符号链接空壳，未解引用真实 RAID1 文件！"
            )
            inner_tf.extractall(inner_extract)

        restored_photo = inner_extract / "miniodata" / "bucket" / "chat_photo.bin"
        assert restored_photo.is_file(), f"还原目录中未找到 {restored_photo}（软链解引用失败）"
        assert restored_photo.read_bytes() == payload_bytes, (
            "还原后的 chat_photo.bin 字节内容与 RAID1 源文件不一致！"
        )
        assert (inner_extract / "oa" / "uploads" / "sign.png").read_bytes() == b"oa-signature-bytes"

        # 4) 验证 BACKUP_REMOTE_SYNC_CMD 3-2-1 异机同步钩子被真实触发且收到归档环境变量
        assert hook_marker.is_file(), "BACKUP_REMOTE_SYNC_CMD 钩子未触发执行"
        marker_text = hook_marker.read_text(encoding="utf-8")
        assert archive_path.name in marker_text, f"钩子未收到 BACKUP_ARCHIVE：{marker_text}"
        assert sha_path.name in marker_text, f"钩子未收到 BACKUP_SHA256：{marker_text}"

    def test_backup_aborts_when_free_disk_space_below_threshold(self, tmp_path: Path) -> None:
        """混沌验证：当剩余磁盘空间低于 BACKUP_MIN_FREE_MB 阈值时必须立即中止并报错。"""
        install_dir = tmp_path / "opt_tsdd_lowdisk"
        backup_root = tmp_path / "backups_lowdisk"
        install_dir.mkdir(parents=True, exist_ok=True)
        backup_root.mkdir(parents=True, exist_ok=True)
        (install_dir / ".env").write_text("MYSQL_DATABASE=tsdd_test\n", encoding="utf-8")

        res = run_git_bash(
            [
                to_bash_path(SERVER_DIR / "backup.sh"),
                to_bash_path(install_dir),
                to_bash_path(backup_root),
            ],
            extra_env={
                "BACKUP_SKIP_DB": "1",
                "BACKUP_MIN_FREE_MB": "999999999",
            },
        )
        assert res.returncode != 0, "磁盘空间不足时 backup.sh 必须返回非零退出码阻止写入"
        assert list(backup_root.glob("enpu-im-backup-*.tar.gz")) == [], (
            "空间不足被拦截后不应残留半成品备份归档"
        )


# ===========================================================================
# 演练场景 4：Debian 13 后系统调优、防攻击规则与硬件巡检告警推送演练
# ===========================================================================

class TestScenario4HardeningAndWatchdogAlerting:
    """验证系统加固脚本 dry-run 配置树生成，以及硬件巡检告警推送与冷却去重。"""

    def test_optimize_and_harden_debian13_dry_run(self, tmp_path: Path) -> None:
        harden_out = tmp_path / "hardening_root"
        harden_out.mkdir(parents=True, exist_ok=True)

        script = SCRIPTS_DIR / "optimize-and-harden-debian13.sh"
        res = run_git_bash(
            [
                to_bash_path(script),
                "--dry-run",
                to_bash_path(harden_out),
                "--ssh-port",
                "2222",
                "--ssh-allow-cidr",
                "192.168.10.0/24",
            ]
        )
        assert res.returncode == 0, (
            f"optimize-and-harden-debian13.sh --dry-run 失败 (rc={res.returncode})\n"
            f"stdout:\n{res.stdout}\nstderr:\n{res.stderr}"
        )

        # 1) sysctl 内核调优参数
        sysctl_conf = find_rendered_file(harden_out, ["etc/sysctl.d/99-enpu-im.conf"])
        sysctl_text = sysctl_conf.read_text(encoding="utf-8")
        assert "26214400" in sysctl_text, "99-enpu-im.conf 缺少 UDP 缓冲区 26214400 调优"
        assert "bbr" in sysctl_text, "99-enpu-im.conf 缺少 BBR 拥塞控制配置"
        assert re.search(r"tcp_syncookies\s*=\s*1", sysctl_text), (
            "99-enpu-im.conf 缺少 tcp_syncookies = 1"
        )
        assert re.search(r"vm\.swappiness\s*=\s*10", sysctl_text), (
            "99-enpu-im.conf 缺少 vm.swappiness = 10"
        )

        # 2) journald 日志上限
        journald_conf = find_rendered_file(
            harden_out, ["etc/systemd/journald.conf.d/99-enpu-im.conf"]
        )
        assert "SystemMaxUse=1G" in journald_conf.read_text(encoding="utf-8"), (
            "journald 配置缺少 SystemMaxUse=1G"
        )

        # 3) limits.d 文件描述符上限
        limits_conf = find_rendered_file(harden_out, ["etc/security/limits.d/99-enpu-im.conf"])
        assert "65535" in limits_conf.read_text(encoding="utf-8"), (
            "limits.d 配置缺少 65535 文件句柄上限"
        )

        # 4) fail2ban 过滤器与 jail 配置（并校验 failregex 真正匹配安全告警日志）
        oa_filter = find_rendered_file(harden_out, ["etc/fail2ban/filter.d/enpu-oa-auth.conf"])
        rtc_filter = find_rendered_file(harden_out, ["etc/fail2ban/filter.d/enpu-rtc-auth.conf"])
        jail_local = find_rendered_file(harden_out, ["etc/fail2ban/jail.d/99-enpu-im.local"])

        oa_regex_match = re.search(r"^failregex\s*=\s*(.+)$", oa_filter.read_text(encoding="utf-8"), re.MULTILINE)
        rtc_regex_match = re.search(r"^failregex\s*=\s*(.+)$", rtc_filter.read_text(encoding="utf-8"), re.MULTILINE)
        assert oa_regex_match and rtc_regex_match, "fail2ban 过滤器缺少 failregex 定义"

        oa_py_pat = oa_regex_match.group(1).strip().replace("<HOST>", r"(?P<host>[0-9a-fA-F:.]+)")
        rtc_py_pat = rtc_regex_match.group(1).strip().replace("<HOST>", r"(?P<host>[0-9a-fA-F:.]+)")
        m_oa = re.search(oa_py_pat, "2026-12-18 WARNING [SECURITY][ADMIN_LOGIN_FAIL] ip=198.51.100.23 username=admin locked=1")
        m_rtc = re.search(rtc_py_pat, "2026-12-18 WARNING [SECURITY][RTC_AUTH_FAIL] ip=198.51.100.24 locked=1")
        assert m_oa and m_oa.group("host") == "198.51.100.23", "enpu-oa-auth failregex 无法匹配 OA 告警日志"
        assert m_rtc and m_rtc.group("host") == "198.51.100.24", "enpu-rtc-auth failregex 无法匹配 RTC 告警日志"

        jail_text = jail_local.read_text(encoding="utf-8")
        assert "enpu-oa-auth" in jail_text and "enpu-rtc-auth" in jail_text
        assert "port = 2222" in jail_text

        # 5) 校验生成的 DOCKER-USER 防绕过防火墙脚本语法无误且覆盖所有内部敏感端口
        fw_script = find_rendered_file(harden_out, ["etc/enpu-im/apply-firewall.sh"])
        fw_text = fw_script.read_text(encoding="utf-8")
        assert "DOCKER-USER" in fw_text, "apply-firewall.sh 缺少 Docker DOCKER-USER 防绕过链"
        assert "192.168.10.0/24" in fw_text, "apply-firewall.sh 未渲染 --ssh-allow-cidr"
        for blocked_port in ("3306", "6379", "5001", "7880", "8090", "8091", "8095", "9000", "9001"):
            assert blocked_port in fw_text, f"DOCKER-USER 封堵列表遗漏内部端口 {blocked_port}"
        assert "5100/tcp" in fw_text and "5200/tcp" not in fw_text, "apply-firewall.sh 必须放行 5100/tcp 而非误写的 5200/tcp"
        assert "49160:49600/udp" in fw_text and "49152:49400/udp" not in fw_text, "apply-firewall.sh 必须放行 49160:49600/udp"
        assert "8443/tcp" in fw_text and "9443/tcp" in fw_text, "apply-firewall.sh 必须放行 8443/tcp 与 9443/tcp"
        nft_text = find_rendered_file(harden_out, ["etc/nftables.d/99-enpu-im.nft"]).read_text(encoding="utf-8")
        assert "5100" in nft_text and "5200" not in nft_text
        assert "49160-49600" in nft_text and "49152-49400" not in nft_text
        assert "8443" in nft_text and "9443" in nft_text
        fw_syntax = run_git_bash(["-n", to_bash_path(fw_script)])
        assert fw_syntax.returncode == 0, f"生成的 apply-firewall.sh 语法错误：\n{fw_syntax.stderr}"

    def test_ops_watchdog_raid_alert_push_and_cooldown_dedup(self, tmp_path: Path) -> None:
        state_dir = tmp_path / "watchdog_state"
        state_dir.mkdir(parents=True, exist_ok=True)
        watchdog_sh = SCRIPTS_DIR / "ops-watchdog.sh"

        with MockWuKongServer() as mock_im:
            raid_args = [
                to_bash_path(watchdog_sh),
                "--simulate-fault",
                "raid",
                "--wukong-url",
                mock_im.base_url,
                "--state-dir",
                to_bash_path(state_dir),
                "--admin-uids",
                "oa_super_admin",
                "--cooldown",
                "3600",
            ]

            # 第 1 次触发：应真实向 Mock WuKongIM 推送 1 条 RAID 告警消息
            res1 = run_git_bash(raid_args)
            assert res1.returncode == 0, (
                f"ops-watchdog.sh 首次模拟 RAID 告警执行失败 (rc={res1.returncode})\n"
                f"stdout:\n{res1.stdout}\nstderr:\n{res1.stderr}"
            )
            assert len(mock_im.received_requests) == 1, (
                f"预期 Mock WuKongIM 收到 1 次推送，实际收到 {len(mock_im.received_requests)} 次\n"
                f"stdout:\n{res1.stdout}\nstderr:\n{res1.stderr}"
            )

            req = mock_im.received_requests[0]
            assert req["path"] == "/message/send", f"推送路径错误：{req['path']}"
            assert isinstance(req["json"], dict), f"请求体非合法 JSON：{req['raw_body']}"
            assert req["json"].get("from_uid") == "u_enpu_approval"
            assert req["json"].get("channel_id") == "oa_super_admin"
            assert req["json"].get("channel_type") == 1

            decoded = req["decoded_payload"]
            content_str = str(decoded.get("content", "")) if isinstance(decoded, dict) else str(decoded or "")
            assert "raid" in content_str.lower(), (
                f"解密后的推送消息未包含 RAID 告警关键字，实际内容：{content_str!r}"
            )

            # 第 2 次立即重复触发同一故障：冷却去重必须生效，不能刷屏
            res2 = run_git_bash(raid_args)
            assert res2.returncode == 0, (
                f"ops-watchdog.sh 二次执行失败 (rc={res2.returncode})\n"
                f"stdout:\n{res2.stdout}\nstderr:\n{res2.stderr}"
            )
            assert len(mock_im.received_requests) == 1, (
                f"冷却去重失效！相同 RAID 故障在冷却期内被重复推送，当前请求总数="
                f"{len(mock_im.received_requests)}"
            )

            # 第 3 次触发不同类型故障 (UPS)：验证按 fault_key 独立冷却，不会误静默其他故障
            ups_args = [
                to_bash_path(watchdog_sh),
                "--simulate-fault",
                "ups",
                "--wukong-url",
                mock_im.base_url,
                "--state-dir",
                to_bash_path(state_dir),
                "--admin-uids",
                "oa_super_admin",
                "--cooldown",
                "3600",
            ]
            res3 = run_git_bash(ups_args)
            assert res3.returncode == 0, f"UPS 模拟告警执行失败：\n{res3.stdout}\n{res3.stderr}"
            assert len(mock_im.received_requests) == 2, (
                "不同故障类型 (ups) 不应被 raid 冷却状态误拦截"
            )
            ups_decoded = mock_im.received_requests[1]["decoded_payload"]
            ups_content = str(ups_decoded.get("content", "")) if isinstance(ups_decoded, dict) else str(ups_decoded or "")
            assert "ups" in ups_content.lower(), f"UPS 告警内容异常：{ups_content!r}"


# ===========================================================================
# 演练场景 5：到货预检脚本演练
# ===========================================================================

class TestScenario5PreflightCheckRehearsal:
    """验证浪潮物理机到货上线前一键预检脚本的通过路径与故障阻断路径。"""

    def test_preflight_check_dry_run_debian13_32gb(self, tmp_path: Path) -> None:
        mock_data_dir = tmp_path / "mock_raid1_data"
        mock_data_dir.mkdir(parents=True, exist_ok=True)

        preflight_sh = SCRIPTS_DIR / "preflight-check.sh"
        res = run_git_bash(
            [
                to_bash_path(preflight_sh),
                "--dry-run",
                "--domain",
                "im.enpu.test",
                "--public-ip",
                "203.0.113.88",
                "--lan-ip",
                "192.168.10.50",
            ],
            extra_env={
                "MOCK_OS_ID": "debian",
                "MOCK_OS_VERSION": "13",
                "MOCK_MEM_MB": "32768",
                "MOCK_CPU_CORES": "20",
                "MOCK_DATA_DIR": to_bash_path(mock_data_dir),
                "MOCK_RMEM_MAX": "26214400",
            },
        )
        assert res.returncode == 0, (
            f"preflight-check.sh --dry-run 执行失败 (rc={res.returncode})\n"
            f"stdout:\n{res.stdout}\nstderr:\n{res.stderr}"
        )
        combined_output = f"{res.stdout}\n{res.stderr}"
        assert "[PASS]" in combined_output, (
            f"preflight-check.sh 输出未包含 [PASS] 体检结论：\n{combined_output}"
        )
        assert "FAIL=0" in combined_output, f"预期 32GB Debian 13 模拟体检无 FAIL项：\n{combined_output}"

    def test_preflight_check_blocks_unsupported_os_and_low_memory(self, tmp_path: Path) -> None:
        """混沌验证：遇到不兼容系统或内存不足（1GB）时应输出 [FAIL] 并返回非零退出码。"""
        mock_data_dir = tmp_path / "mock_raid1_low"
        mock_data_dir.mkdir(parents=True, exist_ok=True)

        res = run_git_bash(
            [
                to_bash_path(SCRIPTS_DIR / "preflight-check.sh"),
                "--dry-run",
            ],
            extra_env={
                "MOCK_OS_ID": "centos",
                "MOCK_OS_VERSION": "7",
                "MOCK_MEM_MB": "1024",
                "MOCK_CPU_CORES": "2",
                "MOCK_DATA_DIR": to_bash_path(mock_data_dir),
                "MOCK_RMEM_MAX": "212992",
            },
        )
        assert res.returncode != 0, "不兼容系统与 1GB 内存应触发 preflight-check 阻断退出"
        combined_output = f"{res.stdout}\n{res.stderr}"
        assert "[FAIL]" in combined_output, f"应输出 [FAIL] 阻断原因：\n{combined_output}"
