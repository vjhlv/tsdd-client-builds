import React, { useEffect, useState } from "react";
import ReactDOM from "react-dom";
import { Channel, ChannelTypePerson, WKSDK } from "wukongimjssdk";
import WKApp from "../App";
import { Menus } from "../Service/Menus";
import "./index.css";

const APPROVAL_BOT_UID = "u_enpu_approval";
const OA_INST_REGEX = /#OA_INST:(\d+)#/;

interface EnpuOaEndpoints {
  oaWebOrigin: string;
  apiOrigin: string;
}

interface EnpuOaModalState {
  visible: boolean;
  instanceId: number;
}

interface EnpuUpdateModalState {
  visible: boolean;
  latestVersion: string;
  currentVersion: string;
  title: string;
  notes: string[];
  downloadUrl: string;
  portalUrl: string;
  isForce: boolean;
  isWebMode: boolean;
}

function renderApprovalMenuIcon(selected: boolean): JSX.Element {
  return (
    <span className={`enpu-oa-menu-icon ${selected ? "selected" : ""}`}>
      <svg
        width="21"
        height="21"
        viewBox="0 0 24 24"
        fill={selected ? "rgba(74, 144, 226, 0.16)" : "none"}
        stroke="currentColor"
        strokeWidth={selected ? "2.05" : "1.85"}
        strokeLinecap="round"
        strokeLinejoin="round"
      >
        <path d="M9 4.5h6a1.5 1.5 0 0 1 1.5 1.5v1h1.75A2.25 2.25 0 0 1 20.5 9.25v9.5A2.25 2.25 0 0 1 18.25 21H5.75A2.25 2.25 0 0 1 3.5 18.75v-9.5A2.25 2.25 0 0 1 5.75 7H7.5V6A1.5 1.5 0 0 1 9 4.5z" />
        <path d="M9 14.25l2.1 2.1 4.15-4.35" />
      </svg>
    </span>
  );
}

function renderOrgMenuIcon(selected: boolean): JSX.Element {
  return (
    <span className={`enpu-oa-menu-icon ${selected ? "selected" : ""}`}>
      <svg
        width="21"
        height="21"
        viewBox="0 0 24 24"
        fill={selected ? "rgba(74, 144, 226, 0.16)" : "none"}
        stroke="currentColor"
        strokeWidth={selected ? "2.05" : "1.85"}
        strokeLinecap="round"
        strokeLinejoin="round"
      >
        <rect x="9" y="3" width="6" height="4.5" rx="1.2" />
        <rect x="3" y="16.5" width="6" height="4.5" rx="1.2" />
        <rect x="15" y="16.5" width="6" height="4.5" rx="1.2" />
        <path d="M12 7.5V12" />
        <path d="M6 16.5V13a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v3.5" />
      </svg>
    </span>
  );
}

export class EnpuOaBridge {
  public static shared = new EnpuOaBridge();

  private booted = false;
  private pendingBadge = 0;
  private pollTimer: number | null = null;
  private lastBadgeFetchAt = 0;
  private lastAuthedUid = "";
  private activeInstanceId = 0;
  private instanceSubscribers = new Set<(instId: number) => void>();
  private modalState: EnpuOaModalState = { visible: false, instanceId: 0 };
  private modalSubscribers = new Set<(s: EnpuOaModalState) => void>();
  private updateState: EnpuUpdateModalState = {
    visible: false,
    latestVersion: "",
    currentVersion: "",
    title: "",
    notes: [],
    downloadUrl: "",
    portalUrl: "",
    isForce: false,
    isWebMode: false,
  };
  private updateSubscribers = new Set<(s: EnpuUpdateModalState) => void>();
  private checkedUpdateOnce = false;

  private constructor() {}

  public boot(): void {
    if (this.booted) return;
    this.booted = true;

    this.registerMenusAndRoutes();
    this.mountModalPortal();
    this.bindRealtimeListeners();

    // 定时轮询同步红点与登录状态切换（窗口最小化/隐藏时智能休眠暂停发请求）
    this.refreshBadgeFromServer();
    this.pollTimer = window.setInterval(() => {
      if (typeof document !== "undefined" && document.hidden) return;
      this.refreshBadgeFromServer();
    }, 45_000);
    if (typeof document !== "undefined") {
      document.addEventListener("visibilitychange", () => {
        if (!document.hidden && Date.now() - this.lastBadgeFetchAt > 15_000) {
          this.refreshBadgeFromServer();
        }
      });
    }
  }

  public subscribeUpdate(listener: (s: EnpuUpdateModalState) => void): () => void {
    this.updateSubscribers.add(listener);
    listener(this.updateState);
    return () => {
      this.updateSubscribers.delete(listener);
    };
  }

  public closeUpdateModal(): void {
    if (this.updateState.isForce) return;
    try {
      if (this.updateState.latestVersion) {
        sessionStorage.setItem(`enpu_skip_ver_${this.updateState.latestVersion}`, "1");
      }
    } catch (_e) {}
    this.updateState = { ...this.updateState, visible: false };
    this.updateSubscribers.forEach((fn) => fn(this.updateState));
  }

  public async checkForUpdates(manual = false): Promise<void> {
    if (!manual && this.checkedUpdateOnce) return;
    const isElectron = Boolean((window as any).__POWERED_ELECTRON__ || (window as any).__TAURI_IPC__);
    if (!manual) {
      // 纯浏览器网页端由服务端实时托管静态资源，不自动弹客户端升级窗；未登录时不在登录页抢跑弹窗
      if (!isElectron) return;
      const uid = (WKApp.loginInfo?.uid || "").trim();
      const token = (WKApp.loginInfo?.token || "").trim();
      if (!uid || !token) return;
    }
    const { apiOrigin, oaWebOrigin } = this.getEndpoints();
    const base = apiOrigin || oaWebOrigin;
    if (!base) return;
    this.checkedUpdateOnce = true;

    const ua = typeof navigator !== "undefined" ? navigator.userAgent || "" : "";
    const platform = !isElectron
      ? "web"
      : /Mac OS X|Macintosh/i.test(ua)
      ? "macos"
      : /Windows NT 6\.[123]\b|Electron\/22\.|Chrome\/108\./i.test(ua)
      ? "windows_win7"
      : "windows";
    const curVer = String((WKApp.config as any)?.appVersion || "0.0.0").trim() || "0.0.0";

    try {
      const resp = await fetch(
        `${base}/v1/oa/releases/check?platform=${encodeURIComponent(platform)}&current_version=${encodeURIComponent(curVer)}`
      );
      if (!resp.ok) return;
      const data = await resp.json();
      if (!data?.has_update) return;

      const latestVer = String(data.latest_version || "");
      const isForce = Boolean(data.is_force);
      // 桌面端普通更新由主框架 electron-updater 统一提示，此处仅在管理员开启强制更新时弹拦截窗，避免双重弹窗
      if (!manual && isElectron && !isForce) return;
      if (!manual && !isForce && latestVer) {
        try {
          if (sessionStorage.getItem(`enpu_skip_ver_${latestVer}`) === "1") {
            return;
          }
        } catch (_e) {}
      }

      this.updateState = {
        visible: true,
        latestVersion: latestVer,
        currentVersion: curVer,
        title: String(data.title || "发现新版本"),
        notes: Array.isArray(data.notes) ? data.notes.map(String) : [],
        downloadUrl: String(data.download_url || data.portal_url || `${oaWebOrigin}/download/`),
        portalUrl: String(data.portal_url || `${oaWebOrigin}/download/`),
        isForce,
        isWebMode: !isElectron,
      };
      this.updateSubscribers.forEach((fn) => fn(this.updateState));
    } catch (_e) {
      // 网络波动静默忽略
    }
  }

  public getEndpoints(): EnpuOaEndpoints {
    const rawApi = (WKApp.apiClient?.config?.apiURL || "/api/v1/").trim();
    let apiOrigin = "";
    if (/^https?:\/\//i.test(rawApi)) {
      apiOrigin = rawApi.replace(/\/+$/, "");
      if (/\/v1$/i.test(apiOrigin)) {
        apiOrigin = apiOrigin.slice(0, -3).replace(/\/+$/, "");
      }
    } else if (typeof window !== "undefined" && /^https?:\/\//i.test(window.location.origin)) {
      apiOrigin = window.location.origin.replace(/\/+$/, "");
    }

    let oaWebOrigin = apiOrigin;
    if (
      typeof window !== "undefined" &&
      /^https?:\/\//i.test(window.location.origin) &&
      !((window as any).__POWERED_ELECTRON__ || (window as any).__TAURI_IPC__)
    ) {
      oaWebOrigin = window.location.origin.replace(/\/+$/, "");
    }
    return { oaWebOrigin, apiOrigin };
  }

  public buildIframeUrl(tab: "approval" | "org", instanceId = 0): string {
    const uid = (WKApp.loginInfo?.uid || "").trim();
    const token = (WKApp.loginInfo?.token || "").trim();
    const { oaWebOrigin, apiOrigin } = this.getEndpoints();
    if (!uid || !token || !oaWebOrigin) {
      return "";
    }
    const qs = new URLSearchParams({
      embedded: "1",
      tab,
      uid,
      token,
      api: apiOrigin,
    });
    if (instanceId > 0) {
      qs.set("instance_id", String(instanceId));
    }
    return `${oaWebOrigin}/oa-web/?${qs.toString()}`;
  }

  public setBadgeCount(nextCount: number): void {
    const normalized = Math.max(0, Number(nextCount) || 0);
    if (normalized !== this.pendingBadge) {
      this.pendingBadge = normalized;
      try {
        WKApp.menus.refresh();
      } catch (_e) {}
    }
  }

  public async refreshBadgeFromServer(): Promise<void> {
    const uid = (WKApp.loginInfo?.uid || "").trim();
    const token = (WKApp.loginInfo?.token || "").trim();
    if (!uid || !token) {
      this.lastAuthedUid = "";
      this.setBadgeCount(0);
      return;
    }
    this.lastAuthedUid = uid;
    this.lastBadgeFetchAt = Date.now();
    if (!this.checkedUpdateOnce && Boolean((window as any).__POWERED_ELECTRON__ || (window as any).__TAURI_IPC__)) {
      window.setTimeout(() => {
        this.checkForUpdates(false);
      }, 3000);
    }
    const { apiOrigin } = this.getEndpoints();
    if (!apiOrigin) return;

    const reqHeaders = {
      token,
      Authorization: `Bearer ${token}`,
      "X-OA-UID": uid,
    };

    try {
      // 优先请求超轻量 /v1/oa/auth/badges 红点接口，若遇旧版服务端 404 自动回退 /v1/oa/auth/me
      let resp = await fetch(`${apiOrigin}/v1/oa/auth/badges`, {
        method: "GET",
        headers: reqHeaders,
      });
      if (resp.status === 404) {
        resp = await fetch(`${apiOrigin}/v1/oa/auth/me`, {
          method: "GET",
          headers: reqHeaders,
        });
      }
      if (!resp.ok) return;
      const data = await resp.json();
      const badge =
        typeof data?.badges?.total_attention === "number"
          ? data.badges.total_attention
          : Number(data?.badges?.pending_todo || 0);
      this.setBadgeCount(badge);
    } catch (_e) {
      // 网络波动或离线启动时静默忽略
    }
  }

  public subscribeWorkspaceInstance(fn: (instId: number) => void): () => void {
    this.instanceSubscribers.add(fn);
    if (this.activeInstanceId > 0) {
      fn(this.activeInstanceId);
    }
    return () => {
      this.instanceSubscribers.delete(fn);
    };
  }

  public subscribeModal(fn: (s: EnpuOaModalState) => void): () => void {
    this.modalSubscribers.add(fn);
    fn(this.modalState);
    return () => {
      this.modalSubscribers.delete(fn);
    };
  }

  public openApprovalModal(instanceId: number): void {
    if (!instanceId || instanceId <= 0) return;
    this.updateModalState({ visible: true, instanceId });
  }

  public closeApprovalModal(): void {
    this.updateModalState({ visible: false, instanceId: 0 });
  }

  public jumpToWorkspaceInstance(instanceId: number): void {
    this.closeApprovalModal();
    this.activeInstanceId = instanceId;
    this.instanceSubscribers.forEach((fn) => {
      try {
        fn(instanceId);
      } catch (_e) {}
    });
    this.activateSidebarMenuByTitle("审批工作台");
    this.broadcastToOaFrames({ type: "ENPU_OA_OPEN_INSTANCE", instance_id: instanceId });
  }

  private updateModalState(next: EnpuOaModalState): void {
    this.modalState = next;
    this.modalSubscribers.forEach((fn) => {
      try {
        fn(this.modalState);
      } catch (_e) {}
    });
  }

  private broadcastToOaFrames(payload: Record<string, any>): void {
    if (typeof document === "undefined") return;
    const frames = document.querySelectorAll<HTMLIFrameElement>("iframe.enpu-oa-iframe");
    frames.forEach((frame) => {
      try {
        frame.contentWindow?.postMessage(payload, "*");
      } catch (_e) {}
    });
  }

  private activateSidebarMenuByTitle(menuTitle: string): void {
    if (typeof document === "undefined") return;
    const item = document.querySelector<HTMLElement>(
      `.wk-main-sider-item[title="${menuTitle}"]`
    );
    if (item) {
      item.click();
    }
  }

  private registerMenusAndRoutes(): void {
    // 1. 左侧主导航栏：位于「会话」(1000) 与「通讯录」(4000) 之间注册「审批工作台」(2500) 与「组织架构」(3000)
    WKApp.menus.register(
      "enpu-oa",
      () => {
        const m = new Menus(
          "enpu-oa",
          "/workplace",
          "审批工作台",
          renderApprovalMenuIcon(false),
          renderApprovalMenuIcon(true)
        );
        m.badge = this.pendingBadge;
        if (WKApp.loginInfo?.uid && WKApp.loginInfo.uid !== this.lastAuthedUid) {
          this.refreshBadgeFromServer();
        }
        return m;
      },
      2500
    );

    WKApp.menus.register(
      "enpu-org",
      () => {
        return new Menus(
          "enpu-org",
          "/org",
          "组织架构",
          renderOrgMenuIcon(false),
          renderOrgMenuIcon(true)
        );
      },
      3000
    );

    // 2. 注册全高免登工作台与企业组织架构路由视图
    WKApp.route.register("/workplace", () => <EnpuOaRouteView tab="approval" />);
    WKApp.route.register("/org", () => <EnpuOaRouteView tab="org" />);
  }

  private mountModalPortal(): void {
    if (typeof document === "undefined") return;
    let host = document.getElementById("enpu-oa-portal");
    if (!host) {
      host = document.createElement("div");
      host.id = "enpu-oa-portal";
      document.body.appendChild(host);
    }
    ReactDOM.render(
      <>
        <EnpuOaDetailModal />
        <EnpuAppUpdateModal />
      </>,
      host
    );
  }

  private bindRealtimeListeners(): void {
    // 1. 监听 WuKongIM 收到来自 u_enpu_approval 的审批通知消息时立即刷新待办角标
    try {
      WKSDK.shared().chatManager.addMessageListener((msg: any) => {
        const fromUid = String(msg?.fromUID || "");
        const chId = String(msg?.channel?.channelID || "");
        const digest = String(msg?.content?.conversationDigest || msg?.content?.text || "");
        if (
          fromUid === APPROVAL_BOT_UID ||
          chId === APPROVAL_BOT_UID ||
          OA_INST_REGEX.test(digest)
        ) {
          this.refreshBadgeFromServer();
        }
      });
    } catch (_e) {}

    if (typeof window === "undefined") return;

    // 2. 监听 OA 工作台 iframe 发来的 postMessage（打开单聊 / 同步待办红点 / 打开指定审批单）
    window.addEventListener("message", (ev: MessageEvent) => {
      const data = ev?.data;
      if (!data || typeof data !== "object") return;
      const msgType = String(data.type || "");

      if (msgType === "ENPU_OA_OPEN_CHAT") {
        const targetUid = String(data.uid || "").trim();
        if (!targetUid) return;
        this.closeApprovalModal();
        this.activateSidebarMenuByTitle("会话");
        window.setTimeout(() => {
          try {
            WKApp.endpoints.showConversation(new Channel(targetUid, ChannelTypePerson));
          } catch (_e) {}
        }, 20);
      } else if (msgType === "ENPU_OA_BADGE_UPDATE") {
        const count = Number(data.count);
        if (!Number.isNaN(count)) {
          this.setBadgeCount(count);
        } else {
          this.refreshBadgeFromServer();
        }
      } else if (msgType === "ENPU_OA_REFRESH_BADGE") {
        this.refreshBadgeFromServer();
      }
    });

    // 3. 全局监听聊天消息点击含有 #OA_INST:<id># 的「审批通知」卡片消息，自动弹出该审批单详情视图
    document.addEventListener(
      "click",
      (ev: MouseEvent) => {
        const target = ev.target as HTMLElement | null;
        if (!target) return;
        if (
          target.closest(".enpu-oa-modal-backdrop") ||
          target.closest(".enpu-oa-route-host") ||
          target.closest("textarea, input, [contenteditable='true']")
        ) {
          return;
        }
        const bubble = target.closest(
          ".wk-message-base-bubble, .wk-message-text, .wk-message-item"
        ) as HTMLElement | null;
        if (!bubble) return;

        const text = bubble.textContent || "";
        const match = OA_INST_REGEX.exec(text);
        if (!match) return;
        const instId = parseInt(match[1], 10);
        if (instId > 0) {
          ev.stopPropagation();
          this.openApprovalModal(instId);
        }
      },
      true
    );
  }
}

// 注意：TangSengDaoDaoWeb 主路由通过 historyRoutePaths + 外层 display:block/none 天然保活已访问路由，
// 因此将 iframe 直接渲染在 .enpu-oa-route-host 内即可同时实现「切回 0ms 保活」与「切换菜单 100% 立即隐藏不遮挡」。
const EnpuOaRouteView: React.FC<{ tab: "approval" | "org" }> = ({ tab }) => {
  const [targetInstId, setTargetInstId] = useState<number>(0);
  const [cred, setCred] = useState<{ uid: string; token: string }>(() => ({
    uid: (WKApp.loginInfo?.uid || "").trim(),
    token: (WKApp.loginInfo?.token || "").trim(),
  }));

  useEffect(() => {
    if (tab !== "approval") return;
    return EnpuOaBridge.shared.subscribeWorkspaceInstance((instId) => {
      setTargetInstId(instId);
    });
  }, [tab]);

  useEffect(() => {
    const syncCred = () => {
      const uid = (WKApp.loginInfo?.uid || "").trim();
      const token = (WKApp.loginInfo?.token || "").trim();
      setCred((prev) => (prev.uid === uid && prev.token === token ? prev : { uid, token }));
    };
    syncCred();
    if (cred.uid && cred.token) return;
    const timer = window.setInterval(syncCred, 1500);
    return () => window.clearInterval(timer);
  }, [cred.uid, cred.token]);

  const src = cred.uid && cred.token ? EnpuOaBridge.shared.buildIframeUrl(tab, tab === "approval" ? targetInstId : 0) : "";

  return (
    <div className="enpu-oa-route-host">
      {src ? (
        <iframe
          key={`enpu-oa-${tab}-${cred.uid}`}
          className="enpu-oa-iframe"
          src={src}
          title={tab === "approval" ? "审批工作台" : "企业组织架构"}
          allow="clipboard-read; clipboard-write"
        />
      ) : (
        <div className="enpu-oa-empty-tip">正在加载企业工作台身份凭证...</div>
      )}
    </div>
  );
};

const EnpuOaDetailModal: React.FC = () => {
  const [modal, setModal] = useState<EnpuOaModalState>({ visible: false, instanceId: 0 });

  useEffect(() => {
    return EnpuOaBridge.shared.subscribeModal(setModal);
  }, []);

  if (!modal.visible || modal.instanceId <= 0) {
    return null;
  }

  const src = EnpuOaBridge.shared.buildIframeUrl("approval", modal.instanceId);

  return (
    <div
      className="enpu-oa-modal-backdrop"
      onClick={(e) => {
        if (e.target === e.currentTarget) {
          EnpuOaBridge.shared.closeApprovalModal();
        }
      }}
    >
      <div className="enpu-oa-modal-panel">
        <div className="enpu-oa-modal-header">
          <div className="enpu-oa-modal-title">
            <span>审批单详情 #{modal.instanceId}</span>
          </div>
          <div className="enpu-oa-modal-actions">
            <button
              type="button"
              className="enpu-oa-modal-btn"
              onClick={() => EnpuOaBridge.shared.jumpToWorkspaceInstance(modal.instanceId)}
            >
              在工作台中打开
            </button>
            <button
              type="button"
              className="enpu-oa-modal-close"
              title="关闭"
              onClick={() => EnpuOaBridge.shared.closeApprovalModal()}
            >
              ×
            </button>
          </div>
        </div>
        {src ? (
          <iframe
            key={`modal-inst-${modal.instanceId}`}
            className="enpu-oa-iframe"
            src={src}
            title={`审批单详情 #${modal.instanceId}`}
            allow="clipboard-read; clipboard-write"
          />
        ) : (
          <div className="enpu-oa-empty-tip">请先登录后查看审批单详情</div>
        )}
      </div>
    </div>
  );
};

const EnpuAppUpdateModal: React.FC = () => {
  const [upd, setUpd] = useState<EnpuUpdateModalState>({
    visible: false,
    latestVersion: "",
    currentVersion: "",
    title: "",
    notes: [],
    downloadUrl: "",
    portalUrl: "",
    isForce: false,
    isWebMode: false,
  });

  useEffect(() => {
    return EnpuOaBridge.shared.subscribeUpdate(setUpd);
  }, []);

  if (!upd.visible || !upd.latestVersion) {
    return null;
  }

  return (
    <div
      className="enpu-oa-modal-backdrop"
      onClick={(e) => {
        if (e.target === e.currentTarget && !upd.isForce) {
          EnpuOaBridge.shared.closeUpdateModal();
        }
      }}
    >
      <div className="enpu-update-card">
        <div className="enpu-update-header">
          <div>
            <div className="enpu-update-badge">发现新版本 v{upd.latestVersion}</div>
            <div className="enpu-update-title">{upd.title}</div>
          </div>
          {!upd.isForce && (
            <button
              type="button"
              className="enpu-oa-modal-close"
              title="稍后提醒"
              onClick={() => EnpuOaBridge.shared.closeUpdateModal()}
            >
              ×
            </button>
          )}
        </div>
        <div className="enpu-update-body">
          <div className="enpu-update-meta">
            当前版本：v{upd.currentVersion} → 最新版本：v{upd.latestVersion}
          </div>
          <ul className="enpu-update-notes">
            {upd.notes.map((line, i) => (
              <li key={i}>{line}</li>
            ))}
          </ul>
        </div>
        <div className="enpu-update-footer">
          {!upd.isForce && (
            <button
              type="button"
              className="enpu-update-secondary-btn"
              onClick={() => EnpuOaBridge.shared.closeUpdateModal()}
            >
              稍后提醒
            </button>
          )}
          {upd.isWebMode ? (
            <button
              type="button"
              className="enpu-update-primary-btn"
              onClick={() => window.location.reload()}
            >
              立即刷新体验新版
            </button>
          ) : (
            <a
              className="enpu-update-primary-btn"
              href={upd.downloadUrl}
              target="_blank"
              rel="noreferrer"
            >
              立即下载新版安装包
            </a>
          )}
        </div>
      </div>
    </div>
  );
};
