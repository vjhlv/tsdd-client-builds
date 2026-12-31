#!/usr/bin/env python3
"""
恩普内部通信（EnpuIM）原生管理后台（tsdd-manager / admin.<域名>）统一 OA 视觉与冲突治理补丁工具
核心能力：
1. 视觉 100% 对齐 OA 雾光淡蓝（#4A90E2 / #EFF3F8 / #DCE6F0 / 圆角卡片 / 零断字表格与按钮）；
2. 自动屏蔽 4 个与 OA 冲突或无用的冗余菜单（新增用户、APP升级、红包、工作台），防止双后台抢写 app_version 或造成用户档案割裂；
3. 顶部导航栏注入「返回 OA 统一管理中心 ↗」按钮，并在用户/群组/首页展示清晰的分工引导条；
4. 若通过书签直达被合并的旧路由，展示优雅的 OA 快捷跳转卡片，引导前往 OA 对应模块。
支持两种模式：
- 打包归档模式（默认）：直接幂等升级 server/dist/enpu-manager-dist.tar.gz
- 目录热更新模式（--dir /opt/tsdd/manager-dist）：直接热修宿主机挂载目录，无需重启容器
"""

from __future__ import annotations

import argparse
import re
import tarfile
import tempfile
from pathlib import Path

ENPU_OA_THEME_CSS = r"""/* EnpuIM 统一 OA 雾光淡蓝视觉主题（对齐 /oa-web/） */
:root,
html,
body {
  --el-color-primary: #4A90E2 !important;
  --el-color-primary-light-3: #7BB1EC !important;
  --el-color-primary-light-5: #A3C8F2 !important;
  --el-color-primary-light-7: #C5DDF8 !important;
  --el-color-primary-light-8: #DCEBFB !important;
  --el-color-primary-light-9: #EBF4FD !important;
  --el-color-primary-dark-2: #3B7CC9 !important;
  --el-bg-color-page: #EFF3F8 !important;
  --el-border-color: #DCE6F0 !important;
  --el-border-color-light: #E6EEF6 !important;
  --el-border-color-lighter: #EEF3F8 !important;
  --el-text-color-primary: #172A3E !important;
  --el-text-color-regular: #334155 !important;
  --el-text-color-secondary: #52657A !important;
  --el-border-radius-base: 8px !important;
  --el-font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", "Segoe UI", Roboto, sans-serif !important;
}

body {
  background-color: #EFF3F8 !important;
  color: #172A3E !important;
  font-family: var(--el-font-family) !important;
  -webkit-font-smoothing: antialiased;
}

/* 左侧菜单栏与顶部栏统一雾光洁净风格 */
.el-aside,
.el-menu {
  border-right-color: #DCE6F0 !important;
}

.el-menu-item,
.el-sub-menu__title {
  border-radius: 8px !important;
  margin: 3px 8px !important;
  height: 42px !important;
  line-height: 42px !important;
  font-weight: 500 !important;
}

.el-menu-item.is-active {
  background-color: #EBF4FD !important;
  color: #2563EB !important;
  font-weight: 700 !important;
}

.el-header {
  background: #FFFFFF !important;
  border-bottom: 1px solid #DCE6F0 !important;
  box-shadow: 0 1px 6px rgba(23, 42, 62, 0.04) !important;
}

/* 卡片、表格与按钮统一 OA 呼吸感与零断字规范 */
.el-card {
  border-radius: 12px !important;
  border: 1px solid #DCE6F0 !important;
  box-shadow: 0 2px 10px rgba(23, 42, 62, 0.05) !important;
}

.el-table {
  border-radius: 10px !important;
  overflow: hidden;
  --el-table-header-bg-color: #F6F9FC !important;
  --el-table-row-hover-bg-color: #F8FBFF !important;
  --el-table-border-color: #DCE6F0 !important;
}

.el-table th.el-table__cell {
  background-color: #F6F9FC !important;
  color: #52657A !important;
  font-weight: 600 !important;
  white-space: nowrap !important;
}

.el-tag {
  border-radius: 99px !important;
  white-space: nowrap !important;
  font-weight: 600 !important;
}

.el-button {
  border-radius: 8px !important;
  font-weight: 600 !important;
}

.el-button--primary {
  background-color: #4A90E2 !important;
  border-color: #4A90E2 !important;
}

.el-button--primary:hover {
  background-color: #3B7CC9 !important;
  border-color: #3B7CC9 !important;
}

/* 隐藏与 OA 冲突或无用的菜单项标记 */
.enpu-hidden-menu {
  display: none !important;
}

/* 顶部统一 OA 管理中心协同横幅 */
#enpu-oa-top-banner {
  position: fixed;
  top: 0;
  left: 0;
  right: 0;
  height: 44px;
  z-index: 9999;
  background: linear-gradient(90deg, #EBF4FD 0%, #FFFFFF 55%, #F4F8FD 100%);
  border-bottom: 1px solid #C5DDF8;
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 0 20px;
  gap: 12px;
  font-size: 13px;
  color: #172A3E;
  box-shadow: 0 2px 8px rgba(23, 42, 62, 0.05);
}

body.enpu-has-top-banner #app {
  padding-top: 44px !important;
  box-sizing: border-box !important;
  height: 100vh !important;
}

.enpu-banner-left {
  display: flex;
  align-items: center;
  gap: 10px;
  min-width: 0;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.enpu-banner-badge {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 2px 9px;
  border-radius: 99px;
  background: #4A90E2;
  color: #FFFFFF;
  font-size: 11.5px;
  font-weight: 700;
  flex-shrink: 0;
}

.enpu-banner-actions {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  flex-shrink: 0;
}

.enpu-oa-pill-btn {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  padding: 5px 12px;
  border-radius: 8px;
  font-size: 12.5px;
  font-weight: 600;
  text-decoration: none;
  border: 1px solid #C5DDF8;
  background: #FFFFFF;
  color: #2563EB;
  cursor: pointer;
  transition: all 0.15s ease;
  white-space: nowrap;
}

.enpu-oa-pill-btn:hover {
  background: #EBF4FD;
  border-color: #4A90E2;
}

.enpu-oa-pill-btn.primary {
  background: #4A90E2;
  border-color: #4A90E2;
  color: #FFFFFF;
}

.enpu-oa-pill-btn.primary:hover {
  background: #3B7CC9;
  border-color: #3B7CC9;
}

/* 冲突旧路由重定向引导浮层 */
#enpu-oa-route-guard {
  position: fixed;
  inset: 44px 0 0 0;
  z-index: 9500;
  background: rgba(239, 243, 248, 0.94);
  backdrop-filter: blur(6px);
  display: none;
  align-items: center;
  justify-content: center;
  padding: 24px;
}

#enpu-oa-route-guard.show {
  display: flex;
}

.enpu-guard-card {
  width: 100%;
  max-width: 500px;
  background: #FFFFFF;
  border: 1px solid #C5DDF8;
  border-radius: 16px;
  padding: 28px 26px;
  box-shadow: 0 16px 40px rgba(23, 42, 62, 0.1);
  text-align: center;
}

.enpu-guard-card h3 {
  margin: 0 0 10px;
  font-size: 18px;
  font-weight: 800;
  color: #172A3E;
}

.enpu-guard-card p {
  margin: 0 0 20px;
  font-size: 13.5px;
  color: #52657A;
  line-height: 1.7;
}
"""

ENPU_OA_BRIDGE_JS = r"""(function () {
  function resolvePortalOrigin() {
    var host = window.location.hostname || "";
    var proto = window.location.protocol || "https:";
    var port = window.location.port ? ":" + window.location.port : "";
    if (host.indexOf("admin.") === 0) {
      host = host.slice(6);
    }
    return proto + "//" + host + port;
  }

  var PORTAL_ORIGIN = resolvePortalOrigin();
  var OA_BASE = PORTAL_ORIGIN + "/oa-web/";
  var MANUAL_URL = PORTAL_ORIGIN + "/download/manual.html";

  // 隐藏与 OA 冲突或无用的菜单标题（防止双后台抢写与档案割裂）
  var HIDDEN_MENU_TEXTS = {
    "新增用户": true,
    "添加用户": true,
    "APP升级": true,
    "红包": true,
    "红包记录": true,
    "工作台": true,
    "工作台设置": true,
    "应用管理": true
  };

  // 被合并至 OA 统一管理的冲突路由映射
  var REDIRECT_RULES = [
    {
      prefix: "/user/adduser",
      title: "「新增员工与开通账号」已整合至 OA 统一管理中心",
      desc: "为避免双后台用户档案割裂与部门丢失，新员工开通聊天账号、设初始密码、分配部门与角色请统一在 OA「用户与组织权限」中一屏完成。",
      target: OA_BASE + "?tab=admin",
      btnText: "前往 OA 用户与组织权限 ↗"
    },
    {
      prefix: "/tool/appupdate",
      title: "「APP 版本升级」已整合至 OA 版本与更新中心",
      desc: "为避免双后台抢写版本表导致客户端更新错乱，版本发布、更新日志与下载中心同步请统一在 OA「版本与更新」中操作。",
      target: OA_BASE + "?tab=releases",
      btnText: "前往 OA 版本与更新中心 ↗"
    },
    {
      prefix: "/redpacket",
      title: "企业内部私有通信已停用红包模块",
      desc: "当前企业版未启用红包功能，请返回首页或前往 OA 统一管理中心处理日常业务。",
      target: OA_BASE,
      btnText: "前往 OA 统一管理中心 ↗"
    },
    {
      prefix: "/workplace",
      title: "旧版工作台配置已由 IM 审批工作台原生替代",
      desc: "IM 已深度原生集成审批工作台、组织通讯录与自定义流程设计器，请直接在 OA 后台管理。",
      target: OA_BASE + "?tab=designer",
      btnText: "前往 OA 流程设计与审批中心 ↗"
    }
  ];

  function getCurrentRoutePath() {
    var hash = window.location.hash || "";
    if (hash.indexOf("#/") === 0) {
      return hash.slice(1).split("?")[0];
    }
    return (window.location.pathname || "/").split("?")[0];
  }

  function ensureTopBanner() {
    var path = getCurrentRoutePath();
    var isLogin = path === "/login" || path.indexOf("/login") === 0;
    var existing = document.getElementById("enpu-oa-top-banner");

    if (isLogin) {
      if (existing) existing.style.display = "none";
      document.body.classList.remove("enpu-has-top-banner");
      return;
    }

    document.body.classList.add("enpu-has-top-banner");
    if (existing) {
      existing.style.display = "flex";
      return;
    }

    var bar = document.createElement("div");
    bar.id = "enpu-oa-top-banner";
    bar.innerHTML =
      '<div class="enpu-banner-left">' +
      '  <span class="enpu-banner-badge">底层风控审计后台</span>' +
      '  <span>日常员工开号、改密、部门离职、群组策略、审批与版本发布请统一在 <strong>OA 统一管理中心</strong> 操作；本页保留用于底层聊天记录合规审计与在线设备查看。</span>' +
      "</div>" +
      '<div class="enpu-banner-actions">' +
      '  <a class="enpu-oa-pill-btn" href="' + MANUAL_URL + '" target="_blank" rel="noreferrer">使用手册 ↗</a>' +
      '  <a class="enpu-oa-pill-btn primary" href="' + OA_BASE + '?tab=admin" target="_blank" rel="noreferrer">返回 OA 统一管理中心 ↗</a>' +
      "</div>";
    document.body.appendChild(bar);
  }

  function ensureRouteGuard() {
    var guard = document.getElementById("enpu-oa-route-guard");
    if (!guard) {
      guard = document.createElement("div");
      guard.id = "enpu-oa-route-guard";
      guard.innerHTML =
        '<div class="enpu-guard-card">' +
        '  <h3 id="enpu-guard-title"></h3>' +
        '  <p id="enpu-guard-desc"></p>' +
        '  <div style="display:flex;justify-content:center;gap:10px;flex-wrap:wrap;">' +
        '    <a id="enpu-guard-go" class="enpu-oa-pill-btn primary" target="_blank" rel="noreferrer"></a>' +
        '    <button type="button" id="enpu-guard-home" class="enpu-oa-pill-btn">返回审计首页</button>' +
        "  </div>" +
        "</div>";
      document.body.appendChild(guard);
      var homeBtn = document.getElementById("enpu-guard-home");
      if (homeBtn) {
        homeBtn.addEventListener("click", function () {
          if (window.location.hash && window.location.hash.indexOf("#/") === 0) {
            window.location.hash = "#/home";
          } else {
            window.location.href = "/home";
          }
        });
      }
    }

    var path = getCurrentRoutePath();
    var matched = null;
    for (var i = 0; i < REDIRECT_RULES.length; i++) {
      if (path.indexOf(REDIRECT_RULES[i].prefix) === 0) {
        matched = REDIRECT_RULES[i];
        break;
      }
    }

    if (matched) {
      var t = document.getElementById("enpu-guard-title");
      var d = document.getElementById("enpu-guard-desc");
      var a = document.getElementById("enpu-guard-go");
      if (t) t.textContent = matched.title;
      if (d) d.textContent = matched.desc;
      if (a) {
        a.setAttribute("href", matched.target);
        a.textContent = matched.btnText;
      }
      guard.classList.add("show");
    } else {
      guard.classList.remove("show");
    }
  }

  function pruneConflictMenus() {
    var nodes = document.querySelectorAll(".el-menu-item, .el-sub-menu");
    for (var i = 0; i < nodes.length; i++) {
      var el = nodes[i];
      if (el.classList.contains("enpu-hidden-menu")) continue;
      var labelNode = el.classList.contains("el-sub-menu")
        ? el.querySelector(":scope > .el-sub-menu__title")
        : el;
      var txt = ((labelNode && labelNode.textContent) || "").replace(/\s+/g, "").trim();
      if (HIDDEN_MENU_TEXTS[txt]) {
        el.classList.add("enpu-hidden-menu");
      }
    }
  }

  function applyAll() {
    ensureTopBanner();
    ensureRouteGuard();
    pruneConflictMenus();
  }

  window.addEventListener("hashchange", applyAll);
  window.addEventListener("popstate", applyAll);

  var origPush = history.pushState;
  history.pushState = function () {
    var ret = origPush.apply(this, arguments);
    setTimeout(applyAll, 30);
    return ret;
  };
  var origReplace = history.replaceState;
  history.replaceState = function () {
    var ret = origReplace.apply(this, arguments);
    setTimeout(applyAll, 30);
    return ret;
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", applyAll);
  } else {
    applyAll();
  }

  var observer = new MutationObserver(function () {
    pruneConflictMenus();
    ensureTopBanner();
    ensureRouteGuard();
  });
  observer.observe(document.documentElement, { childList: true, subtree: true });
})();
"""


def patch_directory(target_dir: Path) -> None:
    index_html = target_dir / "index.html"
    if not index_html.is_file():
        raise FileNotFoundError(f"未找到 {index_html}")

    (target_dir / "enpu-oa-theme.css").write_text(ENPU_OA_THEME_CSS, encoding="utf-8", newline="\n")
    (target_dir / "enpu-oa-bridge.js").write_text(ENPU_OA_BRIDGE_JS, encoding="utf-8", newline="\n")

    html = index_html.read_text(encoding="utf-8")
    # 幂等移除旧注入标签再重新插入
    html = re.sub(r'<link[^>]+href="/enpu-oa-theme\.css[^"]*"[^>]*>', "", html)
    html = re.sub(r'<script[^>]+src="/enpu-oa-bridge\.js[^"]*"[^>]*></script>', "", html)

    inject_head = '<link rel="stylesheet" href="/enpu-oa-theme.css?v=145"/>'
    inject_body = '<script defer src="/enpu-oa-bridge.js?v=145"></script>'

    if "</head>" in html:
        html = html.replace("</head>", inject_head + "</head>", 1)
    else:
        html = inject_head + html

    if "</body>" in html:
        html = html.replace("</body>", inject_body + "</body>", 1)
    else:
        html = html + inject_body

    index_html.write_text(html, encoding="utf-8", newline="\n")
    # 幂等将底层原生后台静态包中的旧中文品牌名统一替换为 IM / IM号
    brand_replaced = 0
    for asset_file in list(target_dir.rglob("*.html")) + list(target_dir.rglob("*.js")):
        if asset_file.name == "enpu-oa-bridge.js":
            continue
        raw_txt = asset_file.read_text(encoding="utf-8", errors="ignore")
        new_txt = (
            raw_txt.replace("恩普内部通信", "IM")
                   .replace("恩普通信", "IM")
                   .replace("恩普账号", "IM号")
                   .replace("恩普号", "IM号")
        )
        if new_txt != raw_txt:
            asset_file.write_text(new_txt, encoding="utf-8", newline="\n")
            brand_replaced += 1
    print(f"[OK] 已为管理后台目录注入统一 OA 样式与冲突菜单治理: {target_dir} (品牌替换={brand_replaced})")


def patch_tarball(tar_path: Path) -> None:
    if not tar_path.is_file():
        raise FileNotFoundError(f"未找到归档文件: {tar_path}")
    with tempfile.TemporaryDirectory(prefix="enpu_mgr_patch_") as tmp:
        tmp_dir = Path(tmp)
        with tarfile.open(tar_path, "r:gz") as tf:
            tf.extractall(tmp_dir)
        patch_directory(tmp_dir)
        new_tar = tar_path.with_suffix(".tmp.gz")
        with tarfile.open(new_tar, "w:gz") as tf:
            for p in sorted(tmp_dir.rglob("*")):
                if p.is_file():
                    tf.add(p, arcname="./" + p.relative_to(tmp_dir).as_posix())
        new_tar.replace(tar_path)
    print(f"[OK] 已更新归档包: {tar_path} ({tar_path.stat().st_size / 1024:.1f} KB)")


def main() -> None:
    parser = argparse.ArgumentParser(description="统一 tsdd-manager 原生后台与 OA 视觉风格并屏蔽冲突菜单")
    parser.add_argument("--tar", default="", help="目标 enpu-manager-dist.tar.gz 路径")
    parser.add_argument("--dir", default="", help="直接热修宿主机 manager-dist 目录路径")
    args = parser.parse_args()

    if args.dir:
        patch_directory(Path(args.dir))
        return

    tar_path = Path(args.tar) if args.tar else (Path(__file__).resolve().parent.parent / "dist" / "enpu-manager-dist.tar.gz")
    patch_tarball(tar_path)


if __name__ == "__main__":
    main()
