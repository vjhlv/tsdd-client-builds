#!/usr/bin/env python3
"""
恩普内部通信（EnpuIM · 方案B 雾光淡蓝）单文件离线带图 HTML 手册生成器
- 100% Python 3 标准库实现（零第三方依赖），可直接在任何 Linux/Windows 环境运行或被 render-download-page.py 导入
- 自动将所有本地 PNG 截图转为 Base64 data-URI 内嵌进单个 .html 文件，彻底解决 .md 单文件发微信丢图问题
- 自动将 Mermaid 流程图转换为零外网 CDN 依赖的高清内联矢量 SVG
- 内置左侧固定目录导航（ScrollSpy + 关键词搜索）、图片点击全屏放大灯箱（Lightbox）、代码块一键复制、一键打印/导出 PDF
"""

from __future__ import annotations

import argparse
import base64
import datetime
import html
import json
import mimetypes
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple


def load_release_version(repo_root: Optional[Path] = None) -> str:
    """从仓库根目录 RELEASE.json 读取单一权威版本号（返回形如 v1.5.1）"""
    root = repo_root or Path(__file__).resolve().parent.parent.parent
    release_file = root / "RELEASE.json"
    if release_file.is_file():
        try:
            data = json.loads(release_file.read_text(encoding="utf-8"))
            ver = str(data.get("current_version", "")).strip()
            if ver:
                return ver if ver.startswith("v") else f"v{ver}"
        except Exception:
            pass
    return "v1.5.1"


def github_slugify(text: str) -> str:
    """对齐 GitHub / GFM 中文标题锚点规则"""
    clean = re.sub(r"[`*_\[\]()]", "", text).strip().lower()
    # 保留中英文、数字、连字符和空格，去掉标点符号（含全角括号、顿号、冒号等）
    clean = re.sub(r"[^\w\u4e00-\u9fff\- ]+", "", clean)
    clean = re.sub(r"\s+", "-", clean).strip("-")
    return clean or "section"


def make_ios_sideload_svg() -> str:
    """零 CDN 内联矢量 SVG：iPhone / iPad 免越狱自签安装 5 步流程图"""
    steps = [
        ("01", "电脑下载准备", "下载 .ipa 安装包", "安装 Sideloadly / 爱思", "#EFF6FF", "#3B82F6"),
        ("02", "数据线连手机", "连接 iPhone 与电脑", "手机点「信任此电脑」", "#F0FDF4", "#10B981"),
        ("03", "免费账号自签", "拖入 .ipa 到工具", "输入个人 Apple ID 安装", "#EFF6FF", "#2563EB"),
        ("04", "手机信任证书", "设置 → 通用 →", "VPN与设备管理点信任", "#FEFCE8", "#D97706"),
        ("05", "开开发者模式", "iOS 16+ 隐私与安全性", "开启开发者模式并重启", "#FDF2F8", "#DB2777"),
    ]
    parts = [
        '<div class="diagram-card">',
        '<div class="diagram-title">iPhone / iPad 免越狱个人自签安装 5 步流程</div>',
        '<svg class="diagram-svg" viewBox="0 0 1000 156" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="iPhone 侧载安装流程">',
        '<defs>',
        '<marker id="arrowBlue" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">',
        '<path d="M 0 1 L 10 5 L 0 9 z" fill="#64748B"/>',
        '</marker>',
        '</defs>',
    ]
    w, h, gap, x0, y0 = 176, 118, 24, 12, 18
    for idx, (num, title, l1, l2, bg, accent) in enumerate(steps):
        x = x0 + idx * (w + gap)
        parts.append(
            f'<g>'
            f'<rect x="{x}" y="{y0}" width="{w}" height="{h}" rx="12" fill="{bg}" stroke="{accent}" stroke-width="1.5"/>'
            f'<rect x="{x + 12}" y="{y0 + 12}" width="32" height="20" rx="10" fill="{accent}"/>'
            f'<text x="{x + 28}" y="{y0 + 26}" text-anchor="middle" font-size="11" font-weight="700" fill="#FFFFFF" font-family="system-ui,sans-serif">{num}</text>'
            f'<text x="{x + 52}" y="{y0 + 27}" font-size="13.5" font-weight="700" fill="#0F1D2E" font-family="system-ui,sans-serif">{html.escape(title)}</text>'
            f'<text x="{x + 14}" y="{y0 + 62}" font-size="12" fill="#334155" font-family="system-ui,sans-serif">{html.escape(l1)}</text>'
            f'<text x="{x + 14}" y="{y0 + 84}" font-size="12" fill="#475569" font-family="system-ui,sans-serif">{html.escape(l2)}</text>'
            f'</g>'
        )
        if idx < len(steps) - 1:
            ax1 = x + w + 2
            ax2 = x + w + gap - 4
            ay = y0 + h / 2
            parts.append(
                f'<line x1="{ax1}" y1="{ay}" x2="{ax2}" y2="{ay}" stroke="#64748B" stroke-width="2" marker-end="url(#arrowBlue)"/>'
            )
    parts.append("</svg>")
    parts.append("</div>")
    return "\n".join(parts)


def make_ops_architecture_svg(version_badge: str = "v1.5.1") -> str:
    """零 CDN 内联矢量 SVG：恩普内部通信全栈私有化部署与端口拓扑图"""
    safe_ver = html.escape(version_badge)
    return f"""<div class="diagram-card">
<div class="diagram-title">恩普内部通信（EnpuIM {safe_ver}）全栈私有化服务与端口拓扑</div>
<svg class="diagram-svg" viewBox="0 0 1040 430" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="全栈服务拓扑">
  <defs>
    <marker id="arr" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
      <path d="M 0 1 L 10 5 L 0 9 z" fill="#4A90E2"/>
    </marker>
    <marker id="arrDash" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
      <path d="M 0 1 L 10 5 L 0 9 z" fill="#10B981"/>
    </marker>
  </defs>

  <!-- 背景分层区 -->
  <rect x="12" y="14" width="206" height="402" rx="14" fill="#F8FAFC" stroke="#CBD5E1" stroke-dasharray="5 4"/>
  <text x="115" y="38" text-anchor="middle" font-size="13" font-weight="700" fill="#334155" font-family="system-ui,sans-serif">六大免配置客户端</text>

  <rect x="242" y="14" width="212" height="402" rx="14" fill="#EFF6FF" stroke="#93C5FD"/>
  <text x="348" y="38" text-anchor="middle" font-size="13" font-weight="700" fill="#1D4ED8" font-family="system-ui,sans-serif">公网安全入口层</text>

  <rect x="478" y="14" width="318" height="402" rx="14" fill="#F8FAFC" stroke="#CBD5E1"/>
  <text x="637" y="38" text-anchor="middle" font-size="13" font-weight="700" fill="#0F1D2E" font-family="system-ui,sans-serif">核心业务、协同与音视频引擎（内网）</text>

  <rect x="820" y="14" width="208" height="402" rx="14" fill="#F0FDF4" stroke="#86EFAC"/>
  <text x="924" y="38" text-anchor="middle" font-size="13" font-weight="700" fill="#15803D" font-family="system-ui,sans-serif">数据持久化与存储层</text>

  <!-- 客户端节点 -->
  <rect x="28" y="66" width="174" height="82" rx="10" fill="#FFFFFF" stroke="#4A90E2" stroke-width="1.5"/>
  <text x="115" y="96" text-anchor="middle" font-size="13.5" font-weight="700" fill="#0F1D2E" font-family="system-ui,sans-serif">Android / 鸿蒙 / iOS</text>
  <text x="115" y="118" text-anchor="middle" font-size="11.5" fill="#475569" font-family="system-ui,sans-serif">原生手机客户端</text>
  <text x="115" y="135" text-anchor="middle" font-size="11" fill="#2563EB" font-family="monospace">TCP :5100 + HTTPS :443</text>

  <rect x="28" y="182" width="174" height="82" rx="10" fill="#FFFFFF" stroke="#4A90E2" stroke-width="1.5"/>
  <text x="115" y="212" text-anchor="middle" font-size="13.5" font-weight="700" fill="#0F1D2E" font-family="system-ui,sans-serif">Windows / macOS</text>
  <text x="115" y="234" text-anchor="middle" font-size="11.5" fill="#475569" font-family="system-ui,sans-serif">Win10·11 / Win7 / M·Intel</text>
  <text x="115" y="251" text-anchor="middle" font-size="11" fill="#2563EB" font-family="monospace">WSS /ws + HTTPS :443</text>

  <rect x="28" y="298" width="174" height="82" rx="10" fill="#FFFFFF" stroke="#4A90E2" stroke-width="1.5"/>
  <text x="115" y="328" text-anchor="middle" font-size="13.5" font-weight="700" fill="#0F1D2E" font-family="system-ui,sans-serif">电脑网页版 &amp; 后台</text>
  <text x="115" y="350" text-anchor="middle" font-size="11.5" fill="#475569" font-family="system-ui,sans-serif">聊天 / OA / 下载中心</text>
  <text x="115" y="367" text-anchor="middle" font-size="11" fill="#2563EB" font-family="monospace">HTTPS :443 (HTTP/3)</text>

  <!-- 网关层节点 -->
  <rect x="258" y="66" width="180" height="108" rx="10" fill="#FFFFFF" stroke="#2563EB" stroke-width="1.8"/>
  <text x="348" y="96" text-anchor="middle" font-size="14" font-weight="700" fill="#1E3A8A" font-family="system-ui,sans-serif">Caddy 自动 HTTPS</text>
  <text x="348" y="118" text-anchor="middle" font-size="11.5" fill="#475569" font-family="monospace">:80/tcp · :443/tcp+udp</text>
  <text x="348" y="138" text-anchor="middle" font-size="11" fill="#64748B" font-family="system-ui,sans-serif">自动证书 / 统一反代</text>
  <text x="348" y="156" text-anchor="middle" font-size="11" fill="#64748B" font-family="system-ui,sans-serif">/download 静态发行站</text>

  <rect x="258" y="198" width="180" height="90" rx="10" fill="#FFFFFF" stroke="#0EA5E9" stroke-width="1.6"/>
  <text x="348" y="226" text-anchor="middle" font-size="13.5" font-weight="700" fill="#0369A1" font-family="system-ui,sans-serif">WuKongIM v2</text>
  <text x="348" y="246" text-anchor="middle" font-size="11.5" fill="#475569" font-family="monospace">TCP :5100 · WS :5200</text>
  <text x="348" y="266" text-anchor="middle" font-size="11" fill="#64748B" font-family="system-ui,sans-serif">实时消息路由与持久化</text>

  <rect x="258" y="310" width="180" height="84" rx="10" fill="#ECFDF5" stroke="#10B981" stroke-width="1.6"/>
  <text x="348" y="336" text-anchor="middle" font-size="13.5" font-weight="700" fill="#065F46" font-family="system-ui,sans-serif">coturn &amp; LiveKit 媒体</text>
  <text x="348" y="356" text-anchor="middle" font-size="10.8" fill="#047857" font-family="monospace">3478 · 7881/tcp</text>
  <text x="348" y="374" text-anchor="middle" font-size="10.5" fill="#047857" font-family="monospace">UDP 49160-49600 / 50000-50200</text>

  <!-- 核心服务层 -->
  <rect x="496" y="66" width="282" height="68" rx="10" fill="#FFFFFF" stroke="#64748B" stroke-width="1.4"/>
  <text x="512" y="92" font-size="13" font-weight="700" fill="#0F1D2E" font-family="system-ui,sans-serif">tsdd-server (:8090) &amp; web/manager</text>
  <text x="512" y="114" font-size="11.5" fill="#475569" font-family="system-ui,sans-serif">IM 业务 API、网页聊天 (:18082) 与底层后台 (:18083)</text>

  <rect x="496" y="154" width="282" height="78" rx="10" fill="#EFF6FF" stroke="#3B82F6" stroke-width="1.6"/>
  <text x="512" y="180" font-size="13" font-weight="700" fill="#1D4ED8" font-family="system-ui,sans-serif">enpu-oa 微服务 (systemd :8096)</text>
  <text x="512" y="200" font-size="11.5" fill="#334155" font-family="system-ui,sans-serif">账号同屏联动 / 部门树 / RBAC + 5级 DataScope</text>
  <text x="512" y="218" font-size="11.5" fill="#334155" font-family="system-ui,sans-serif">12套内置审批 / 可视化设计器 / 全端版本发布</text>

  <rect x="496" y="252" width="282" height="64" rx="10" fill="#FFFFFF" stroke="#8B5CF6" stroke-width="1.5"/>
  <text x="512" y="278" font-size="13" font-weight="700" fill="#5B21B6" font-family="system-ui,sans-serif">enpu-rtc 信令网关 (systemd :8095)</text>
  <text x="512" y="298" font-size="11.5" fill="#475569" font-family="system-ui,sans-serif">1v1/多人房间信令、LiveKit JWT 与 TURN 凭证签发</text>

  <rect x="496" y="334" width="282" height="60" rx="10" fill="#ECFDF5" stroke="#10B981" stroke-width="1.5"/>
  <text x="512" y="359" font-size="13" font-weight="700" fill="#065F46" font-family="system-ui,sans-serif">enpu-livekit SFU (控制面 :7880)</text>
  <text x="512" y="379" font-size="11.5" fill="#047857" font-family="system-ui,sans-serif">25人多人语音/视频零转码转发与高清屏幕共享</text>

  <!-- 数据层 -->
  <rect x="836" y="72" width="176" height="88" rx="10" fill="#FFFFFF" stroke="#16A34A" stroke-width="1.6"/>
  <text x="924" y="102" text-anchor="middle" font-size="13.5" font-weight="700" fill="#166534" font-family="system-ui,sans-serif">MySQL 8.0 (:3306)</text>
  <text x="924" y="124" text-anchor="middle" font-size="11.5" fill="#475569" font-family="system-ui,sans-serif">IM 用户/群组 + OA 全表</text>
  <text x="924" y="143" text-anchor="middle" font-size="11" fill="#15803D" font-family="system-ui,sans-serif">建议部署在高速 SSD</text>

  <rect x="836" y="182" width="176" height="74" rx="10" fill="#FFFFFF" stroke="#16A34A" stroke-width="1.5"/>
  <text x="924" y="210" text-anchor="middle" font-size="13.5" font-weight="700" fill="#166534" font-family="system-ui,sans-serif">Redis 7.2 (:6379)</text>
  <text x="924" y="232" text-anchor="middle" font-size="11.5" fill="#475569" font-family="system-ui,sans-serif">高速会话缓存与限频</text>

  <rect x="836" y="278" width="176" height="108" rx="10" fill="#FFFFFF" stroke="#16A34A" stroke-width="1.6"/>
  <text x="924" y="308" text-anchor="middle" font-size="13.5" font-weight="700" fill="#166534" font-family="system-ui,sans-serif">MinIO (:9000) &amp; 备份</text>
  <text x="924" y="330" text-anchor="middle" font-size="11.5" fill="#475569" font-family="system-ui,sans-serif">图片/文件/审批附件</text>
  <text x="924" y="350" text-anchor="middle" font-size="11" fill="#15803D" font-family="system-ui,sans-serif">物理机挂载 4TB SAS RAID1</text>
  <text x="924" y="368" text-anchor="middle" font-size="10.5" fill="#64748B" font-family="monospace">/data/enpu-miniodata</text>

  <!-- 连线 -->
  <line x1="202" y1="106" x2="256" y2="106" stroke="#4A90E2" stroke-width="1.8" marker-end="url(#arr)"/>
  <line x1="202" y1="126" x2="256" y2="226" stroke="#4A90E2" stroke-width="1.8" marker-end="url(#arr)"/>
  <line x1="202" y1="222" x2="256" y2="128" stroke="#4A90E2" stroke-width="1.8" marker-end="url(#arr)"/>
  <line x1="202" y1="336" x2="256" y2="148" stroke="#4A90E2" stroke-width="1.8" marker-end="url(#arr)"/>
  <line x1="202" y1="248" x2="256" y2="352" stroke="#10B981" stroke-width="1.6" stroke-dasharray="4 3" marker-end="url(#arrDash)"/>

  <line x1="438" y1="100" x2="494" y2="100" stroke="#4A90E2" stroke-width="1.8" marker-end="url(#arr)"/>
  <line x1="438" y1="122" x2="494" y2="192" stroke="#4A90E2" stroke-width="1.8" marker-end="url(#arr)"/>
  <line x1="438" y1="142" x2="494" y2="282" stroke="#4A90E2" stroke-width="1.8" marker-end="url(#arr)"/>
  <line x1="438" y1="352" x2="494" y2="362" stroke="#10B981" stroke-width="1.6" stroke-dasharray="4 3" marker-end="url(#arrDash)"/>

  <line x1="778" y1="100" x2="834" y2="106" stroke="#4A90E2" stroke-width="1.8" marker-end="url(#arr)"/>
  <line x1="778" y1="192" x2="834" y2="126" stroke="#4A90E2" stroke-width="1.8" marker-end="url(#arr)"/>
  <line x1="778" y1="114" x2="834" y2="216" stroke="#4A90E2" stroke-width="1.5" marker-end="url(#arr)"/>
  <line x1="778" y1="122" x2="834" y2="316" stroke="#4A90E2" stroke-width="1.5" marker-end="url(#arr)"/>
</svg>
</div>"""


def make_lan_network_plans_svg() -> str:
    """零 CDN 内联矢量 SVG：企业本地机房三大网络架构方案对比拓扑图"""
    return """<div class="diagram-card">
<div class="diagram-title">企业本地机房（浪潮 NF5280M5）三大网络架构方案拓扑对比</div>
<svg class="diagram-svg" viewBox="0 0 1040 468" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="企业本地机房三大网络架构方案">
  <defs>
    <marker id="netArrBlue" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
      <path d="M 0 1 L 10 5 L 0 9 z" fill="#2563EB"/>
    </marker>
    <marker id="netArrGreen" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
      <path d="M 0 1 L 10 5 L 0 9 z" fill="#059669"/>
    </marker>
    <marker id="netArrAmber" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
      <path d="M 0 1 L 10 5 L 0 9 z" fill="#D97706"/>
    </marker>
  </defs>

  <!-- 方案 A -->
  <rect x="12" y="12" width="1016" height="148" rx="14" fill="#EFF6FF" stroke="#93C5FD" stroke-width="1.5"/>
  <rect x="26" y="22" width="114" height="22" rx="11" fill="#2563EB"/>
  <text x="83" y="37" text-anchor="middle" font-size="11.5" font-weight="700" fill="#FFFFFF" font-family="system-ui,sans-serif">方案 A · 首选</text>
  <text x="150" y="38" font-size="13.5" font-weight="700" fill="#1E3A8A" font-family="system-ui,sans-serif">固定公网 IP + 出口防火墙端口映射 + 内网 Split-DNS / Hairpin NAT</text>

  <rect x="26" y="54" width="210" height="44" rx="9" fill="#FFFFFF" stroke="#60A5FA"/>
  <text x="131" y="73" text-anchor="middle" font-size="12.5" font-weight="700" fill="#0F1D2E" font-family="system-ui,sans-serif">外网出差员工（4G/5G）</text>
  <text x="131" y="90" text-anchor="middle" font-size="11" fill="#2563EB" font-family="monospace">im.enpu.com -&gt; 203.0.113.88</text>

  <rect x="26" y="106" width="210" height="44" rx="9" fill="#FFFFFF" stroke="#34D399"/>
  <text x="131" y="125" text-anchor="middle" font-size="12.5" font-weight="700" fill="#0F1D2E" font-family="system-ui,sans-serif">公司办公内网 / Wi-Fi</text>
  <text x="131" y="142" text-anchor="middle" font-size="11" fill="#047857" font-family="monospace">Split-DNS -&gt; 192.168.10.50</text>

  <rect x="330" y="58" width="248" height="86" rx="10" fill="#FFFFFF" stroke="#2563EB" stroke-width="1.6"/>
  <text x="454" y="83" text-anchor="middle" font-size="13" font-weight="700" fill="#1D4ED8" font-family="system-ui,sans-serif">企业出口防火墙 / 路由器</text>
  <text x="454" y="103" text-anchor="middle" font-size="11" fill="#475569" font-family="monospace">DNAT: 80/443/5100/3478/7881</text>
  <text x="454" y="122" text-anchor="middle" font-size="11" fill="#475569" font-family="monospace">UDP: 49160-49600 / 50000-50200</text>

  <rect x="682" y="58" width="330" height="86" rx="10" fill="#FFFFFF" stroke="#1D4ED8" stroke-width="1.8"/>
  <text x="847" y="83" text-anchor="middle" font-size="13.5" font-weight="700" fill="#0F1D2E" font-family="system-ui,sans-serif">浪潮 NF5280M5（192.168.10.50）</text>
  <text x="847" y="104" text-anchor="middle" font-size="11.5" fill="#334155" font-family="system-ui,sans-serif">双 IP NAT：203.0.113.88 / 192.168.10.50</text>
  <text x="847" y="124" text-anchor="middle" font-size="11" fill="#15803D" font-family="system-ui,sans-serif">480G SSD 热库 + 4TB SAS×2 RAID1 附件与备份</text>

  <line x1="236" y1="76" x2="328" y2="88" stroke="#2563EB" stroke-width="1.8" marker-end="url(#netArrBlue)"/>
  <line x1="236" y1="128" x2="328" y2="116" stroke="#059669" stroke-width="1.6" stroke-dasharray="4 3" marker-end="url(#netArrGreen)"/>
  <line x1="578" y1="101" x2="680" y2="101" stroke="#2563EB" stroke-width="2" marker-end="url(#netArrBlue)"/>
  <text x="629" y="92" text-anchor="middle" font-size="10.5" fill="#1E40AF" font-family="system-ui,sans-serif">精准映射</text>

  <!-- 方案 B -->
  <rect x="12" y="174" width="1016" height="136" rx="14" fill="#FFFBEB" stroke="#FCD34D" stroke-width="1.5"/>
  <rect x="26" y="184" width="114" height="22" rx="11" fill="#D97706"/>
  <text x="83" y="199" text-anchor="middle" font-size="11.5" font-weight="700" fill="#FFFFFF" font-family="system-ui,sans-serif">方案 B · 兜底</text>
  <text x="150" y="200" font-size="13.5" font-weight="700" fill="#92400E" font-family="system-ui,sans-serif">运营商封 80/443 或无固定公网 IP：轻量云主机公网入口 + WireGuard 四层隧道</text>

  <rect x="26" y="218" width="210" height="76" rx="10" fill="#FFFFFF" stroke="#F59E0B"/>
  <text x="131" y="246" text-anchor="middle" font-size="12.5" font-weight="700" fill="#0F1D2E" font-family="system-ui,sans-serif">全体公网 / 外网员工</text>
  <text x="131" y="268" text-anchor="middle" font-size="11" fill="#B45309" font-family="monospace">免端口 HTTPS :443 / :5100</text>

  <rect x="330" y="218" width="248" height="76" rx="10" fill="#FFFFFF" stroke="#D97706" stroke-width="1.6"/>
  <text x="454" y="242" text-anchor="middle" font-size="13" font-weight="700" fill="#92400E" font-family="system-ui,sans-serif">轻量云主机 2C2G（公网入口）</text>
  <text x="454" y="262" text-anchor="middle" font-size="11" fill="#475569" font-family="system-ui,sans-serif">隐藏机房真实宽带 IP · 抗直接扫描</text>
  <text x="454" y="280" text-anchor="middle" font-size="11" fill="#B45309" font-family="monospace">wg0: 10.88.0.1/24 (:51820)</text>

  <rect x="682" y="218" width="330" height="76" rx="10" fill="#FFFFFF" stroke="#D97706" stroke-width="1.6"/>
  <text x="847" y="242" text-anchor="middle" font-size="13" font-weight="700" fill="#0F1D2E" font-family="system-ui,sans-serif">浪潮 NF5280M5（本地机房回源）</text>
  <text x="847" y="262" text-anchor="middle" font-size="11" fill="#334155" font-family="system-ui,sans-serif">主动保活连云入口 · 全部计算与 4TB 存储留本地</text>
  <text x="847" y="280" text-anchor="middle" font-size="11" fill="#B45309" font-family="monospace">wg0: 10.88.0.2/24</text>

  <line x1="236" y1="256" x2="328" y2="256" stroke="#D97706" stroke-width="1.8" marker-end="url(#netArrAmber)"/>
  <line x1="578" y1="256" x2="680" y2="256" stroke="#D97706" stroke-width="2.2" stroke-dasharray="6 3" marker-end="url(#netArrAmber)"/>
  <text x="629" y="246" text-anchor="middle" font-size="10.5" font-weight="700" fill="#92400E" font-family="system-ui,sans-serif">WireGuard 隧道</text>

  <!-- 方案 C -->
  <rect x="12" y="324" width="1016" height="132" rx="14" fill="#F0FDF4" stroke="#86EFAC" stroke-width="1.5"/>
  <rect x="26" y="334" width="114" height="22" rx="11" fill="#059669"/>
  <text x="83" y="349" text-anchor="middle" font-size="11.5" font-weight="700" fill="#FFFFFF" font-family="system-ui,sans-serif">方案 C · 专网</text>
  <text x="150" y="350" font-size="13.5" font-weight="700" fill="#065F46" font-family="system-ui,sans-serif">纯内网隔离 / 政企 SSL VPN 专网（公网零端口暴露）</text>

  <rect x="26" y="368" width="286" height="72" rx="10" fill="#FFFFFF" stroke="#10B981"/>
  <text x="169" y="394" text-anchor="middle" font-size="12.5" font-weight="700" fill="#0F1D2E" font-family="system-ui,sans-serif">办公局域网 &amp; 外部 SSL VPN 客户端</text>
  <text x="169" y="416" text-anchor="middle" font-size="11" fill="#047857" font-family="monospace">内网 DNS -&gt; 192.168.10.50</text>

  <rect x="424" y="368" width="588" height="72" rx="10" fill="#FFFFFF" stroke="#059669" stroke-width="1.6"/>
  <text x="718" y="394" text-anchor="middle" font-size="13" font-weight="700" fill="#065F46" font-family="system-ui,sans-serif">浪潮 NF5280M5（公网零映射 · 物理级安全隔离）</text>
  <text x="718" y="416" text-anchor="middle" font-size="11.5" fill="#334155" font-family="system-ui,sans-serif">通过 Caddy DNS-01 自动续签全球信任泛域名证书，或企业内网私有 CA 签发</text>

  <line x1="312" y1="404" x2="422" y2="404" stroke="#059669" stroke-width="1.8" marker-end="url(#netArrGreen)"/>
  <text x="367" y="394" text-anchor="middle" font-size="10.5" fill="#065F46" font-family="system-ui,sans-serif">内网 / VPN 直达</text>
</svg>
</div>"""


def make_five_layer_security_svg() -> str:
    """零 CDN 内联矢量 SVG：五层纵深网络安全与防攻击防御体系"""
    layers = [
        ("L1", "L3/L4 防火墙 + DOCKER-USER", "仅开必要公网端口，内核级拦截 Docker 绕过", "封死 3306/6379/5001/7880/8090/8095/8096/9000", "#EFF6FF", "#2563EB"),
        ("L2", "SSH 运维零裸露隔离", "禁用口令登录，强制 ED25519 密钥认证", "仅允许管理内网段 / 跳板机访问，严禁映射 iBMC", "#F0F9FF", "#0284C7"),
        ("L3", "Caddy 边缘安全网关", "隐藏 Server / 拦截 .env .git .php 返回 403", "100MB 限流 · 主站严禁 X-Frame-Options 保五端 iframe", "#F0FDF4", "#059669"),
        ("L4", "应用防爆破 + fail2ban 联动", "OA 后台 5 次错密锁 15 分钟 (429) / RTC 防刷", "受信代理校验防伪造 XFF · fail2ban 自动拉黑源 IP", "#FFFBEB", "#D97706"),
        ("L5", "DDoS 应急与数据兜底", "云入口隧道藏源 / 3-2-1 异机同步备份", "5 分钟 ops-watchdog 巡检 RAID/UPS 直推聊天告警", "#FEF2F2", "#DC2626"),
    ]
    parts = [
        '<div class="diagram-card">',
        '<div class="diagram-title">恩普内部通信（EnpuIM）物理服务器五层纵深安全与防攻击防御体系</div>',
        '<svg class="diagram-svg" viewBox="0 0 1040 370" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="五层纵深安全与防攻击体系">',
        '<defs>',
        '<marker id="secArr" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">',
        '<path d="M 0 1 L 10 5 L 0 9 z" fill="#64748B"/>',
        '</marker>',
        '</defs>',
        '<rect x="14" y="128" width="152" height="114" rx="12" fill="#0F172A" stroke="#334155" stroke-width="1.5"/>',
        '<text x="90" y="168" text-anchor="middle" font-size="13.5" font-weight="700" fill="#F8FAFC" font-family="system-ui,sans-serif">公网访问流量</text>',
        '<text x="90" y="192" text-anchor="middle" font-size="11.5" fill="#94A3B8" font-family="system-ui,sans-serif">正常员工 / 扫描器</text>',
        '<text x="90" y="212" text-anchor="middle" font-size="11.5" fill="#FCA5A5" font-family="system-ui,sans-serif">爆破撞库 / 恶意探测</text>',
        '<line x1="166" y1="185" x2="212" y2="185" stroke="#64748B" stroke-width="2" marker-end="url(#secArr)"/>',
    ]
    y0, h, gap = 14, 58, 12
    for idx, (tag, title, line1, line2, bg, accent) in enumerate(layers):
        y = y0 + idx * (h + gap)
        parts.append(
            f'<g>'
            f'<rect x="216" y="{y}" width="808" height="{h}" rx="11" fill="{bg}" stroke="{accent}" stroke-width="1.5"/>'
            f'<rect x="230" y="{y + 15}" width="44" height="28" rx="8" fill="{accent}"/>'
            f'<text x="252" y="{y + 34}" text-anchor="middle" font-size="12.5" font-weight="800" fill="#FFFFFF" font-family="system-ui,sans-serif">{tag}</text>'
            f'<text x="290" y="{y + 26}" font-size="13.5" font-weight="700" fill="#0F1D2E" font-family="system-ui,sans-serif">{html.escape(title)}</text>'
            f'<text x="290" y="{y + 46}" font-size="11.8" fill="#334155" font-family="system-ui,sans-serif">{html.escape(line1)}</text>'
            f'<text x="1008" y="{y + 34}" text-anchor="end" font-size="11.3" font-weight="600" fill="{accent}" font-family="system-ui,sans-serif">{html.escape(line2)}</text>'
            f'</g>'
        )
    parts.append("</svg>")
    parts.append("</div>")
    return "\n".join(parts)


def embed_image_as_data_uri(md_dir: Path, rel_src: str) -> str:
    """将本地图片编码为 data:image/...;base64,... 内联串"""
    clean_src = rel_src.strip().split("?")[0]
    if clean_src.startswith(("http://", "https://", "data:")):
        return clean_src
    img_path = (md_dir / clean_src).resolve()
    if not img_path.is_file():
        raise FileNotFoundError(f"手册引用的图片文件不存在: {img_path} (来自 {rel_src})")
    mime, _ = mimetypes.guess_type(str(img_path))
    if not mime:
        mime = "image/png"
    b64 = base64.b64encode(img_path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{b64}"


def split_table_row(line: str) -> List[str]:
    """按非转义管道符切分 Markdown 表格单元格"""
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|") and not s.endswith(r"\|"):
        s = s[:-1]
    cells: List[str] = []
    buf: List[str] = []
    i = 0
    while i < len(s):
        if s[i] == "\\" and i + 1 < len(s) and s[i + 1] == "|":
            buf.append("|")
            i += 2
        elif s[i] == "|":
            cells.append("".join(buf).strip())
            buf = []
            i += 1
        else:
            buf.append(s[i])
            i += 1
    cells.append("".join(buf).strip())
    return cells


class MarkdownHtmlCompiler:
    def __init__(self, md_dir: Path, portal_mode: bool = False, version_badge: str = "v1.5.1") -> None:
        self.md_dir = md_dir
        self.portal_mode = portal_mode
        self.version_badge = version_badge
        self.toc: List[Dict[str, str]] = []
        self.used_ids: Dict[str, int] = {}
        self.doc_title: str = "恩普内部通信使用手册"
        self.embedded_image_count: int = 0

    def _unique_id(self, raw_title: str) -> str:
        base = github_slugify(raw_title)
        cnt = self.used_ids.get(base, 0)
        self.used_ids[base] = cnt + 1
        return base if cnt == 0 else f"{base}-{cnt}"

    def render_inline(self, text: str) -> str:
        # 保护行内 `<br>` 与 `<br/>`
        placeholders: List[str] = []

        def _stash(raw_html: str) -> str:
            idx = len(placeholders)
            placeholders.append(raw_html)
            return f"\x00PH{idx}\x00"

        # 1. 行内代码 `...`
        def _code_repl(m: re.Match[str]) -> str:
            return _stash(f"<code>{html.escape(m.group(1))}</code>")

        text = re.sub(r"`([^`]+)`", _code_repl, text)

        # 2. 换行标签 <br> / <br/>
        text = re.sub(r"<br\s*/?>", lambda _m: _stash("<br/>"), text, flags=re.I)

        # 3. 图片 ![alt](src)
        def _img_repl(m: re.Match[str]) -> str:
            alt = m.group(1).strip()
            src = m.group(2).strip()
            data_uri = embed_image_as_data_uri(self.md_dir, src)
            self.embedded_image_count += 1
            safe_alt = html.escape(alt)
            fig = (
                f'<figure class="img-card">'
                f'<img src="{data_uri}" alt="{safe_alt}" onclick="openLightbox(this)" />'
                f'<figcaption><span>{safe_alt}</span><span class="zoom-tip">点击图片可全屏放大查看</span></figcaption>'
                f"</figure>"
            )
            return _stash(fig)

        text = re.sub(r"!\[([^\]]*)\]\(([^)]+)\)", _img_repl, text)

        # 4. 链接 [label](href)
        def _link_repl(m: re.Match[str]) -> str:
            label = m.group(1)
            href = m.group(2).strip()
            # 去掉外层加粗标记在链接内重新渲染
            inner_html = self.render_inline(label)
            base_href, frag = (href.split("#", 1) + [""])[:2]
            if base_href.endswith(".md"):
                if self.portal_mode and ("05-" in base_href or "06-" in base_href or "03-" in base_href or "IT运维" in base_href or "物理服务器" in base_href):
                    return _stash(f'<span class="ops-ref">{inner_html}（请联系公司 IT 运维查阅）</span>')
                if "04-" in base_href or "05-" in base_href or "06-" in base_href:
                    href = base_href[:-3] + ".html" + (f"#{frag}" if frag else "")
            if href.startswith(("http://", "https://")):
                return _stash(
                    f'<a href="{html.escape(href)}" target="_blank" rel="noopener">{inner_html}</a>'
                )
            return _stash(f'<a href="{html.escape(href)}">{inner_html}</a>')

        text = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", _link_repl, text)

        # 5. HTML 转义其余普通文本
        escaped = html.escape(text)

        # 6. 粗体 **...** 与斜体 *...*
        escaped = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", escaped)
        escaped = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<em>\1</em>", escaped)

        # 7. 还原占位符
        for idx, raw_html in enumerate(placeholders):
            escaped = escaped.replace(f"\x00PH{idx}\x00", raw_html)
        return escaped

    def compile(self, md_text: str) -> str:
        lines = md_text.replace("\r\n", "\n").split("\n")
        out: List[str] = []
        i = 0
        n = len(lines)

        while i < n:
            line = lines[i]
            stripped = line.strip()

            # 空行
            if not stripped:
                i += 1
                continue

            # 分隔线
            if re.fullmatch(r"[-*_]{3,}", stripped):
                out.append('<hr class="sec-divider" />')
                i += 1
                continue

            # 围栏代码块 ```lang
            fence_m = re.match(r"^```([a-zA-Z0-9_+-]*)\s*$", stripped)
            if fence_m:
                lang = fence_m.group(1).lower()
                code_lines: List[str] = []
                i += 1
                while i < n and not lines[i].strip().startswith("```"):
                    code_lines.append(lines[i])
                    i += 1
                if i < n:
                    i += 1
                raw_code = "\n".join(code_lines)
                if lang == "mermaid":
                    if "Sideloadly" in raw_code or "iPhone" in raw_code:
                        out.append(make_ios_sideload_svg())
                    elif "PLAN_A" in raw_code or "WireGuard" in raw_code or "Hairpin" in raw_code:
                        out.append(make_lan_network_plans_svg())
                    elif "DOCKER-USER" in raw_code or "fail2ban" in raw_code or "五层" in raw_code:
                        out.append(make_five_layer_security_svg())
                    else:
                        out.append(make_ops_architecture_svg(self.version_badge))
                else:
                    lang_badge = lang.upper() if lang else "CODE"
                    out.append(
                        '<div class="code-box">'
                        f'<div class="code-head"><span>{html.escape(lang_badge)}</span>'
                        '<button type="button" class="copy-code-btn" onclick="copyCode(this)">复制命令</button></div>'
                        f"<pre><code>{html.escape(raw_code)}</code></pre>"
                        "</div>"
                    )
                continue

            # 标题 # ~ ####
            hd_m = re.match(r"^(#{1,4})\s+(.+)$", stripped)
            if hd_m:
                level = len(hd_m.group(1))
                raw_title = hd_m.group(2).strip()
                if level == 1:
                    self.doc_title = raw_title
                    i += 1
                    continue
                # 跳过手工 "## 目录" 小节（侧边栏已有实时悬浮目录，正文不再重复堆静态目录）
                if level == 2 and raw_title == "目录":
                    i += 1
                    while i < n and not lines[i].strip().startswith("---") and not lines[i].strip().startswith("## "):
                        i += 1
                    continue
                hid = self._unique_id(raw_title)
                if level in (2, 3):
                    self.toc.append({"level": str(level), "id": hid, "title": raw_title})
                out.append(f'<h{level} id="{hid}">{self.render_inline(raw_title)}</h{level}>')
                i += 1
                continue

            # 独立图片行
            if re.fullmatch(r"!\[[^\]]*\]\([^)]+\)", stripped):
                out.append(self.render_inline(stripped))
                i += 1
                continue

            # 引用块 > ...
            if stripped.startswith(">"):
                q_lines: List[str] = []
                while i < n and lines[i].strip().startswith(">"):
                    q_lines.append(re.sub(r"^>\s?", "", lines[i].strip()))
                    i += 1
                q_html = "<br/>".join(self.render_inline(ql) for ql in q_lines if ql != "")
                out.append(f'<blockquote class="callout">{q_html}</blockquote>')
                continue

            # GFM 表格
            if "|" in stripped and i + 1 < n and re.fullmatch(r"[\s|:\-]+", lines[i + 1].strip()) and "-" in lines[i + 1]:
                headers = split_table_row(lines[i])
                i += 2
                rows: List[List[str]] = []
                while i < n and "|" in lines[i] and lines[i].strip():
                    rows.append(split_table_row(lines[i]))
                    i += 1
                th_html = "".join(f"<th>{self.render_inline(c)}</th>" for c in headers)
                tr_list = []
                for row in rows:
                    tds = "".join(f"<td>{self.render_inline(c)}</td>" for c in row)
                    tr_list.append(f"<tr>{tds}</tr>")
                out.append(
                    '<div class="table-wrap"><table>'
                    f"<thead><tr>{th_html}</tr></thead>"
                    f'<tbody>{"".join(tr_list)}</tbody>'
                    "</table></div>"
                )
                continue

            # 无序/有序列表（支持缩进子项、引用、独立图片与续行代码块）
            if re.match(r"^\s*([-*+]|\d+\.)\s+", line):
                is_ordered = bool(re.match(r"^\s*\d+\.\s+", line))
                tag = "ol" if is_ordered else "ul"
                items_html: List[str] = []
                while i < n:
                    cur = lines[i]
                    cur_st = cur.strip()
                    if not cur_st:
                        # 向后探测是否仍有同一列表项或嵌套内容
                        if i + 1 < n and (
                            re.match(r"^\s*([-*+]|\d+\.)\s+", lines[i + 1])
                            or re.fullmatch(r"!\[[^\]]*\]\([^)]+\)", lines[i + 1].strip())
                        ):
                            if re.fullmatch(r"!\[[^\]]*\]\([^)]+\)", lines[i + 1].strip()):
                                i += 1
                                items_html[-1] += self.render_inline(lines[i].strip())
                                i += 1
                                continue
                            # 若下一行仍是同类型顶级列表项则继续
                            next_ord = bool(re.match(r"^\d+\.\s+", lines[i + 1]))
                            next_unord = bool(re.match(r"^[-*+]\s+", lines[i + 1]))
                            if (is_ordered and next_ord) or (not is_ordered and next_unord):
                                i += 1
                                continue
                        break

                    top_ord = re.match(r"^(\d+)\.\s+(.*)$", cur)
                    top_unord = re.match(r"^[-*+]\s+(.*)$", cur)
                    if is_ordered and top_ord:
                        items_html.append(self.render_inline(top_ord.group(2).strip()))
                        i += 1
                    elif not is_ordered and top_unord:
                        items_html.append(self.render_inline(top_unord.group(1).strip()))
                        i += 1
                    elif cur.startswith(("  ", "\t")):
                        sub_st = cur.strip()
                        if sub_st.startswith("```"):
                            lang = sub_st[3:].strip().lower()
                            c_lines: List[str] = []
                            i += 1
                            while i < n and not lines[i].strip().startswith("```"):
                                c_lines.append(re.sub(r"^\s{2,5}", "", lines[i]))
                                i += 1
                            if i < n:
                                i += 1
                            raw_c = "\n".join(c_lines)
                            badge = lang.upper() if lang else "CODE"
                            items_html[-1] += (
                                '<div class="code-box">'
                                f'<div class="code-head"><span>{html.escape(badge)}</span>'
                                '<button type="button" class="copy-code-btn" onclick="copyCode(this)">复制命令</button></div>'
                                f"<pre><code>{html.escape(raw_c)}</code></pre></div>"
                            )
                        elif sub_st.startswith(">"):
                            q_text = re.sub(r"^>\s?", "", sub_st)
                            items_html[-1] += f'<blockquote class="callout">{self.render_inline(q_text)}</blockquote>'
                            i += 1
                        elif re.match(r"^([-*+]|\d+\.)\s+", sub_st):
                            sub_body = re.sub(r"^([-*+]|\d+\.)\s+", "", sub_st)
                            items_html[-1] += f'<div class="sub-li">• {self.render_inline(sub_body)}</div>'
                            i += 1
                        else:
                            items_html[-1] += f"<br/>{self.render_inline(sub_st)}"
                            i += 1
                    else:
                        break
                li_str = "".join(f"<li>{it}</li>" for it in items_html)
                out.append(f"<{tag}>{li_str}</{tag}>")
                continue

            # 普通段落
            para_lines: List[str] = [stripped]
            i += 1
            while i < n:
                nxt = lines[i].strip()
                if (
                    not nxt
                    or nxt.startswith(("#", ">", "```", "|"))
                    or re.fullmatch(r"[-*_]{3,}", nxt)
                    or re.match(r"^([-*+]|\d+\.)\s+", nxt)
                    or re.fullmatch(r"!\[[^\]]*\]\([^)]+\)", nxt)
                ):
                    break
                para_lines.append(nxt)
                i += 1
            out.append(f'<p>{" ".join(self.render_inline(pl) for pl in para_lines)}</p>')

        return "\n".join(out)


HTML_SHELL = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>__DOC_TITLE__</title>
  <style>
    :root {
      --primary: #4A90E2;
      --primary-deep: #2563EB;
      --primary-soft: #EFF6FF;
      --ink: #0F1D2E;
      --ink-2: #334155;
      --muted: #64748B;
      --bg: #F4F7FB;
      --card: #FFFFFF;
      --rule: #DCE6F0;
      --sidebar-w: 288px;
      --topbar-h: 60px;
    }
    * { box-sizing: border-box; }
    html { scroll-behavior: smooth; }
    body {
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
      color: var(--ink);
      background: var(--bg);
      line-height: 1.72;
      font-size: 15px;
    }
    a { color: var(--primary-deep); text-decoration: none; }
    a:hover { text-decoration: underline; }

    /* 顶部栏 */
    .topbar {
      position: fixed;
      top: 0; left: 0; right: 0;
      height: var(--topbar-h);
      background: rgba(255, 255, 255, 0.94);
      backdrop-filter: blur(12px);
      border-bottom: 1px solid var(--rule);
      z-index: 40;
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 0 22px;
      gap: 14px;
    }
    .brand {
      display: flex;
      align-items: center;
      gap: 10px;
      font-weight: 800;
      font-size: 15.5px;
      color: var(--ink);
      min-width: 0;
    }
    .brand-title {
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }
    .ver-pill {
      font-size: 11.5px;
      font-weight: 700;
      padding: 2px 9px;
      border-radius: 999px;
      background: var(--primary-soft);
      color: var(--primary-deep);
      border: 1px solid #BFDBFE;
      flex-shrink: 0;
    }
    .top-actions {
      display: flex;
      align-items: center;
      gap: 8px;
      flex-shrink: 0;
    }
    .btn {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 7px 13px;
      border-radius: 9px;
      border: 1px solid var(--rule);
      background: #FFFFFF;
      color: var(--ink-2);
      font-size: 13px;
      font-weight: 600;
      cursor: pointer;
      transition: all 0.15s ease;
      text-decoration: none !important;
    }
    .btn:hover { background: #F8FAFC; border-color: #93C5FD; color: var(--primary-deep); }
    .btn-primary {
      background: var(--primary);
      border-color: var(--primary);
      color: #FFFFFF;
    }
    .btn-primary:hover { background: var(--primary-deep); border-color: var(--primary-deep); color: #FFFFFF; }
    .toc-toggle-btn { display: none; }

    /* 主体双栏 */
    .layout {
      display: flex;
      padding-top: var(--topbar-h);
      min-height: 100vh;
    }
    .sidebar {
      position: fixed;
      top: var(--topbar-h);
      left: 0;
      bottom: 0;
      width: var(--sidebar-w);
      background: #FFFFFF;
      border-right: 1px solid var(--rule);
      display: flex;
      flex-direction: column;
      z-index: 30;
    }
    .toc-search-wrap {
      padding: 14px 14px 10px;
      border-bottom: 1px solid #EEF2F6;
    }
    .toc-search {
      width: 100%;
      padding: 8px 11px;
      border: 1px solid var(--rule);
      border-radius: 9px;
      font-size: 13px;
      background: #F8FAFC;
      color: var(--ink);
      outline: none;
    }
    .toc-search:focus { border-color: var(--primary); background: #FFFFFF; box-shadow: 0 0 0 3px rgba(74, 144, 226, 0.14); }
    .toc-list {
      flex: 1;
      overflow-y: auto;
      padding: 10px 10px 24px;
    }
    .toc-item {
      display: block;
      padding: 7px 10px;
      margin-bottom: 2px;
      border-radius: 8px;
      font-size: 13.5px;
      color: var(--ink-2);
      font-weight: 600;
      border-left: 3px solid transparent;
      transition: all 0.14s ease;
    }
    .toc-item.lvl-3 {
      padding-left: 22px;
      font-size: 12.8px;
      font-weight: 500;
      color: var(--muted);
    }
    .toc-item:hover { background: #F1F5F9; color: var(--primary-deep); text-decoration: none; }
    .toc-item.active {
      background: var(--primary-soft);
      color: var(--primary-deep);
      border-left-color: var(--primary);
      font-weight: 700;
    }
    .toc-item.hidden { display: none; }

    /* 正文卡片 */
    .main-wrap {
      margin-left: var(--sidebar-w);
      flex: 1;
      padding: 28px 34px 72px;
      min-width: 0;
    }
    .doc-sheet {
      max-width: 980px;
      margin: 0 auto;
      background: var(--card);
      border: 1px solid var(--rule);
      border-radius: 18px;
      padding: 40px 48px 54px;
      box-shadow: 0 12px 36px rgba(15, 29, 46, 0.05);
    }
    .hero-head {
      padding-bottom: 22px;
      margin-bottom: 26px;
      border-bottom: 2px solid #EBF4FD;
    }
    .hero-head h1 {
      margin: 0 0 10px;
      font-size: 27px;
      line-height: 1.32;
      color: var(--ink);
      letter-spacing: -0.01em;
    }
    .hero-meta {
      display: flex;
      flex-wrap: wrap;
      gap: 10px 18px;
      font-size: 12.5px;
      color: var(--muted);
    }

    .doc-body h2 {
      margin: 36px 0 16px;
      padding: 10px 14px;
      border-left: 4px solid var(--primary);
      background: linear-gradient(90deg, #EFF6FF 0%, rgba(239, 246, 255, 0) 100%);
      border-radius: 0 10px 10px 0;
      font-size: 20px;
      color: var(--ink);
      scroll-margin-top: calc(var(--topbar-h) + 18px);
    }
    .doc-body h3 {
      margin: 26px 0 12px;
      font-size: 16.5px;
      color: #1E3A5F;
      padding-bottom: 6px;
      border-bottom: 1px dashed #E2E8F0;
      scroll-margin-top: calc(var(--topbar-h) + 18px);
    }
    .doc-body h4 {
      margin: 18px 0 10px;
      font-size: 15px;
      color: var(--ink);
    }
    .doc-body p { margin: 10px 0; color: var(--ink-2); }
    .doc-body ul, .doc-body ol { margin: 10px 0 14px; padding-left: 24px; color: var(--ink-2); }
    .doc-body li { margin: 7px 0; }
    .sub-li { margin: 4px 0 4px 12px; color: var(--ink-2); font-size: 14.2px; }
    .sec-divider { border: none; border-top: 1px solid #E2E8F0; margin: 28px 0; }

    .doc-body code {
      font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      font-size: 13px;
      padding: 2px 6px;
      border-radius: 5px;
      background: #F1F5F9;
      color: #1D4ED8;
      border: 1px solid #E2E8F0;
    }

    .callout {
      margin: 14px 0 18px;
      padding: 13px 16px;
      border-radius: 11px;
      background: #F4F9FF;
      border: 1px solid #CBE0FA;
      border-left: 4px solid var(--primary);
      color: #1E3A5F;
      font-size: 14px;
    }
    .ops-ref {
      display: inline-block;
      padding: 1px 8px;
      border-radius: 6px;
      background: #F1F5F9;
      color: #475569;
      font-size: 13px;
    }

    /* 表格 */
    .table-wrap {
      width: 100%;
      overflow-x: auto;
      margin: 16px 0 20px;
      border: 1px solid var(--rule);
      border-radius: 11px;
    }
    table {
      width: 100%;
      border-collapse: collapse;
      font-size: 13.8px;
    }
    th {
      background: #F4F8FD;
      color: #1E3A5F;
      font-weight: 700;
      text-align: left;
      padding: 11px 14px;
      border-bottom: 1px solid var(--rule);
      white-space: nowrap;
    }
    td {
      padding: 10px 14px;
      border-bottom: 1px solid #EEF2F6;
      color: var(--ink-2);
      vertical-align: top;
    }
    tbody tr:last-child td { border-bottom: none; }
    tbody tr:nth-child(even) { background: #FAFBFD; }

    /* 代码块 */
    .code-box {
      margin: 14px 0 18px;
      border-radius: 11px;
      overflow: hidden;
      border: 1px solid #1E293B;
      background: #0F172A;
    }
    .code-head {
      display: flex;
      align-items: center;
      justify-content: space-between;
      padding: 7px 14px;
      background: #1E293B;
      color: #94A3B8;
      font-size: 11.5px;
      font-weight: 700;
      letter-spacing: 0.05em;
    }
    .copy-code-btn {
      padding: 3px 10px;
      border-radius: 6px;
      border: 1px solid #475569;
      background: #334155;
      color: #F8FAFC;
      font-size: 12px;
      cursor: pointer;
    }
    .copy-code-btn:hover { background: var(--primary); border-color: var(--primary); }
    .code-box pre {
      margin: 0;
      padding: 14px 16px;
      overflow-x: auto;
      line-height: 1.55;
    }
    .code-box pre code {
      background: transparent;
      border: none;
      padding: 0;
      color: #E2E8F0;
      font-size: 13px;
    }

    /* 高清截图卡片 */
    .img-card {
      margin: 18px 0 22px;
      padding: 12px;
      background: #F8FAFC;
      border: 1px solid var(--rule);
      border-radius: 14px;
      box-shadow: 0 6px 20px rgba(15, 29, 46, 0.05);
      page-break-inside: avoid;
    }
    .img-card img {
      display: block;
      width: 100%;
      height: auto;
      border-radius: 9px;
      border: 1px solid #E2E8F0;
      cursor: zoom-in;
      transition: transform 0.16s ease, box-shadow 0.16s ease;
    }
    .img-card img:hover {
      box-shadow: 0 8px 26px rgba(37, 99, 235, 0.15);
    }
    .img-card figcaption {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      margin-top: 9px;
      padding: 0 4px;
      font-size: 12.8px;
      color: var(--muted);
    }
    .zoom-tip {
      font-size: 11.5px;
      color: var(--primary-deep);
      background: var(--primary-soft);
      padding: 2px 8px;
      border-radius: 999px;
      flex-shrink: 0;
    }

    /* 内联矢量图表 */
    .diagram-card {
      margin: 18px 0 22px;
      padding: 16px;
      background: #FFFFFF;
      border: 1px solid var(--rule);
      border-radius: 14px;
      box-shadow: 0 6px 20px rgba(15, 29, 46, 0.04);
      page-break-inside: avoid;
    }
    .diagram-title {
      font-size: 13.5px;
      font-weight: 700;
      color: #1E3A5F;
      margin-bottom: 10px;
    }
    .diagram-svg {
      width: 100%;
      height: auto;
      display: block;
    }

    /* 图片放大灯箱 */
    .lightbox {
      position: fixed;
      inset: 0;
      background: rgba(10, 19, 32, 0.88);
      backdrop-filter: blur(4px);
      display: none;
      align-items: center;
      justify-content: center;
      padding: 28px;
      z-index: 100;
      cursor: zoom-out;
    }
    .lightbox.open { display: flex; }
    .lightbox-inner {
      max-width: 95vw;
      max-height: 92vh;
      display: flex;
      flex-direction: column;
      align-items: center;
      gap: 10px;
    }
    .lightbox img {
      max-width: 94vw;
      max-height: 84vh;
      border-radius: 10px;
      box-shadow: 0 20px 60px rgba(0, 0, 0, 0.55);
      background: #FFFFFF;
    }
    .lightbox-cap {
      color: #E2E8F0;
      font-size: 13.5px;
    }
    .lightbox-close {
      position: fixed;
      top: 18px;
      right: 22px;
      width: 38px;
      height: 38px;
      border-radius: 999px;
      border: 1px solid rgba(255, 255, 255, 0.3);
      background: rgba(15, 29, 46, 0.8);
      color: #FFFFFF;
      font-size: 22px;
      cursor: pointer;
    }

    .toast {
      position: fixed;
      left: 50%;
      bottom: 26px;
      transform: translateX(-50%) translateY(10px);
      background: #0F1D2E;
      color: #F8FAFC;
      padding: 9px 18px;
      border-radius: 999px;
      font-size: 13px;
      opacity: 0;
      pointer-events: none;
      transition: all 0.16s ease;
      z-index: 120;
    }
    .toast.show { opacity: 1; transform: translateX(-50%) translateY(0); }

    .doc-footer {
      margin-top: 36px;
      padding-top: 18px;
      border-top: 1px solid var(--rule);
      display: flex;
      justify-content: space-between;
      flex-wrap: wrap;
      gap: 10px;
      font-size: 12.5px;
      color: var(--muted);
    }

    /* 移动端自适应 */
    @media (max-width: 980px) {
      .toc-toggle-btn { display: inline-flex; }
      .sidebar {
        transform: translateX(-100%);
        transition: transform 0.2s ease;
        box-shadow: 8px 0 30px rgba(15, 29, 46, 0.18);
      }
      .sidebar.open { transform: translateX(0); }
      .main-wrap { margin-left: 0; padding: 16px 12px 48px; }
      .doc-sheet { padding: 22px 18px 34px; border-radius: 14px; }
      .hero-head h1 { font-size: 21px; }
      .topbar { padding: 0 12px; }
      .ver-pill { display: none; }
    }

    /* 一键打印 / 另存为 PDF 样式 */
    @media print {
      body { background: #FFFFFF; font-size: 12pt; }
      .topbar, .sidebar, .lightbox, .toast, .copy-code-btn, .zoom-tip { display: none !important; }
      .layout { padding-top: 0; display: block; }
      .main-wrap { margin-left: 0; padding: 0; }
      .doc-sheet { border: none; box-shadow: none; padding: 0; max-width: 100%; }
      .img-card, .diagram-card, .code-box, .table-wrap { break-inside: avoid; }
    }
  </style>
</head>
<body>
  <header class="topbar">
    <div class="brand">
      <button type="button" class="btn toc-toggle-btn" onclick="toggleSidebar()">☰ 目录</button>
      __LOGO_SVG__
      <span class="brand-title">__SHORT_TITLE__</span>
      <span class="ver-pill">__VERSION_BADGE__</span>
    </div>
    <div class="top-actions">
      __PORTAL_ACTIONS__
      <button type="button" class="btn btn-primary" onclick="window.print()">🖨️ 打印 / 导出 PDF</button>
    </div>
  </header>

  <div class="layout">
    <aside class="sidebar" id="sidebar">
      <div class="toc-search-wrap">
        <input type="text" class="toc-search" id="tocSearch" placeholder="🔍 搜索章节关键词..." oninput="filterToc(this.value)" />
      </div>
      <nav class="toc-list" id="tocList">
        __TOC_ITEMS__
      </nav>
    </aside>

    <main class="main-wrap">
      <article class="doc-sheet">
        <div class="hero-head">
          <h1>__DOC_TITLE__</h1>
          <div class="hero-meta">
            <span>📘 单文件离线图文版（图片全部内嵌，离线秒开）</span>
            <span>🕒 生成时间：__BUILD_TIME__ UTC+8</span>
            <span>✅ __IMG_COUNT__</span>
          </div>
        </div>

        <div class="doc-body">
          __DOC_BODY__
        </div>

        <footer class="doc-footer">
          <span>恩普内部通信（EnpuIM）官方配套手册</span>
          <span>提示：点击任意截图可全屏放大 · 点击右上角可一键打印或另存为 PDF</span>
        </footer>
      </article>
    </main>
  </div>

  <div class="lightbox" id="lightbox" onclick="closeLightbox()">
    <button type="button" class="lightbox-close" aria-label="关闭预览" onclick="closeLightbox()">×</button>
    <div class="lightbox-inner" onclick="event.stopPropagation()">
      <img id="lightboxImg" src="" alt="" />
      <div class="lightbox-cap" id="lightboxCap"></div>
    </div>
  </div>

  <div class="toast" id="toast">已复制到剪贴板</div>

  <script>
    function showToast(msg) {
      var t = document.getElementById("toast");
      t.textContent = msg;
      t.classList.add("show");
      clearTimeout(window.__toastTimer);
      window.__toastTimer = setTimeout(function () { t.classList.remove("show"); }, 1800);
    }

    function copyCode(btn) {
      var codeEl = btn.closest(".code-box").querySelector("pre code");
      var text = codeEl ? codeEl.innerText : "";
      if (!text) return;
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).then(function () { showToast("命令已复制到剪贴板"); });
      } else {
        var ta = document.createElement("textarea");
        ta.value = text;
        ta.style.position = "fixed";
        ta.style.opacity = "0";
        document.body.appendChild(ta);
        ta.select();
        document.execCommand("copy");
        document.body.removeChild(ta);
        showToast("命令已复制到剪贴板");
      }
    }

    function openLightbox(img) {
      document.getElementById("lightboxImg").src = img.src;
      document.getElementById("lightboxCap").textContent = img.alt || "";
      document.getElementById("lightbox").classList.add("open");
    }

    function closeLightbox() {
      document.getElementById("lightbox").classList.remove("open");
    }

    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape") closeLightbox();
    });

    function toggleSidebar() {
      document.getElementById("sidebar").classList.toggle("open");
    }

    function filterToc(kw) {
      var q = (kw || "").trim().toLowerCase();
      document.querySelectorAll("#tocList .toc-item").forEach(function (a) {
        var hit = !q || a.textContent.toLowerCase().indexOf(q) !== -1;
        a.classList.toggle("hidden", !hit);
      });
    }

    // 点击目录后在移动端自动收起抽屉
    document.querySelectorAll("#tocList .toc-item").forEach(function (a) {
      a.addEventListener("click", function () {
        document.getElementById("sidebar").classList.remove("open");
      });
    });

    // 滚动自动高亮当前章节（ScrollSpy）
    (function () {
      var headings = Array.from(document.querySelectorAll(".doc-body h2[id], .doc-body h3[id]"));
      var links = Array.from(document.querySelectorAll("#tocList .toc-item"));
      if (!headings.length || !links.length) return;
      function updateActive() {
        var pos = window.scrollY + 110;
        var current = headings[0].id;
        for (var i = 0; i < headings.length; i++) {
          if (headings[i].offsetTop <= pos) current = headings[i].id;
        }
        links.forEach(function (l) {
          l.classList.toggle("active", l.getAttribute("href") === "#" + current);
        });
      }
      window.addEventListener("scroll", updateActive, { passive: true });
      updateActive();
    })();
  </script>
</body>
</html>
"""


def build_manual_html(
    md_path: Path,
    out_html_path: Path,
    logo_path: Optional[Path] = None,
    web_url: str = "https://im.enpu.com",
    version_badge: Optional[str] = None,
    portal_mode: bool = False,
) -> Tuple[Path, int]:
    """将指定 Markdown 手册编译为自包含单文件离线带图 HTML，返回 (输出路径, 内嵌图片数)"""
    resolved_ver = version_badge or load_release_version()
    md_text = md_path.read_text(encoding="utf-8")

    # 线上下载站模式自动替换示例域名为服务器真实主域名
    clean_web_url = (web_url or "https://im.enpu.com").rstrip("/")
    if portal_mode and clean_web_url and clean_web_url != "https://im.enpu.com":
        real_host = re.sub(r"^https?://", "", clean_web_url)
        md_text = md_text.replace("https://im.enpu.com", clean_web_url)
        md_text = md_text.replace("https://<贵司主域名>", clean_web_url)
        md_text = md_text.replace("https://<主域名>", clean_web_url)
        md_text = md_text.replace("im.enpu.com", real_host)

    compiler = MarkdownHtmlCompiler(
        md_dir=md_path.parent,
        portal_mode=portal_mode,
        version_badge=resolved_ver,
    )
    body_html = compiler.compile(md_text)

    if logo_path and logo_path.is_file():
        logo_svg = logo_path.read_text(encoding="utf-8").replace(
            'width="1024" height="1024"', 'width="28" height="28"'
        )
    else:
        logo_svg = (
            '<span style="display:inline-flex;width:28px;height:28px;border-radius:8px;'
            'background:#4A90E2;color:#fff;font-size:12px;font-weight:800;'
            'align-items:center;justify-content:center;">EP</span>'
        )

    toc_html = "\n".join(
        f'<a class="toc-item lvl-{item["level"]}" href="#{html.escape(item["id"])}">{html.escape(item["title"].replace("`", ""))}</a>'
        for item in compiler.toc
    )

    if portal_mode:
        portal_actions = (
            '<a class="btn" href="./">← 返回下载中心</a>'
            f'<a class="btn" href="{html.escape(clean_web_url)}/oa-web/" target="_blank" rel="noopener">审批管理中心 ↗</a>'
        )
    else:
        portal_actions = ""

    short_title = compiler.doc_title
    if len(short_title) > 26:
        short_title = re.sub(r"（EnpuIM v[\d.]+）", " · ", short_title)
        short_title = re.sub(r"^(04|05|06)\s*-\s*", "", short_title)

    now_str = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).strftime("%Y-%m-%d %H:%M")
    img_note = (
        f"内嵌高清实景截图：{compiler.embedded_image_count} 张（含矢量流程图）"
        if compiler.embedded_image_count > 0
        else "内嵌零外网依赖高清矢量架构图"
    )

    rendered = HTML_SHELL
    replacements = {
        "__DOC_TITLE__": html.escape(compiler.doc_title),
        "__SHORT_TITLE__": html.escape(short_title),
        "__VERSION_BADGE__": html.escape(resolved_ver),
        "__LOGO_SVG__": logo_svg,
        "__PORTAL_ACTIONS__": portal_actions,
        "__TOC_ITEMS__": toc_html,
        "__BUILD_TIME__": now_str,
        "__IMG_COUNT__": img_note,
        "__DOC_BODY__": body_html,
    }
    for k, v in replacements.items():
        rendered = rendered.replace(k, v)

    out_html_path.parent.mkdir(parents=True, exist_ok=True)
    out_html_path.write_text(rendered, encoding="utf-8", newline="\n")
    return out_html_path, compiler.embedded_image_count


def main() -> None:
    repo_root = Path(__file__).resolve().parent.parent.parent
    default_ver = load_release_version(repo_root)
    parser = argparse.ArgumentParser(description="生成恩普内部通信单文件离线带图 HTML 手册")
    parser.add_argument("--web-url", default="https://im.enpu.com", help="替换文档示例域名的主网址")
    parser.add_argument("--version", default=default_ver, help=f"顶部版本徽章（默认自动读取 RELEASE.json: {default_ver}）")
    parser.add_argument("--portal-out", default="", help="仅生成下载中心在线版 manual.html 到指定路径")
    args = parser.parse_args()

    logo_path = repo_root / "brand" / "enpu-logo-rounded.svg"
    admin_md = repo_root / "docs" / "04-管理员与全端软件安装使用手册.md"
    ops_md = repo_root / "docs" / "05-IT运维部署迁移与排障手册.md"
    phys_md = repo_root / "docs" / "06-物理服务器Debian13上线演练与网络安全方案.md"

    if args.portal_out:
        out_p, cnt = build_manual_html(
            md_path=admin_md,
            out_html_path=Path(args.portal_out),
            logo_path=logo_path,
            web_url=args.web_url,
            version_badge=args.version,
            portal_mode=True,
        )
        print(f"[OK] 已生成下载站在线图文手册: {out_p} ({out_p.stat().st_size / 1024:.1f} KB, 内嵌图片={cnt})")
        return

    targets = [
        (admin_md, repo_root / "docs" / "04-管理员与全端软件安装使用手册.html"),
        (ops_md, repo_root / "docs" / "05-IT运维部署迁移与排障手册.html"),
        (phys_md, repo_root / "docs" / "06-物理服务器Debian13上线演练与网络安全方案.html"),
    ]
    for src_md, dst_html in targets:
        out_p, cnt = build_manual_html(
            md_path=src_md,
            out_html_path=dst_html,
            logo_path=logo_path,
            web_url=args.web_url,
            version_badge=args.version,
            portal_mode=False,
        )
        print(f"[OK] 已生成单文件离线手册: {out_p} ({out_p.stat().st_size / 1024:.1f} KB, 内嵌图片={cnt})")


if __name__ == "__main__":
    main()
