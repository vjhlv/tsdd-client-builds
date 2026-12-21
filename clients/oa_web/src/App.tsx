import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  BookOpen,
  Building2,
  CheckSquare,
  GitBranch,
  Lock,
  LogOut,
  RefreshCw,
  Rocket,
  Shield,
  ShieldCheck,
  User,
  Users,
} from "lucide-react";
import {
  AuthState,
  clearAuthSession,
  detectInitialAuth,
  notifyHostBadgeCount,
  OaApiClient,
  saveAuthSession,
} from "./api";
import { ApprovalWorkspace } from "./components/ApprovalWorkspace";
import { OrgDirectoryView } from "./components/OrgDirectoryView";
import { DeptNode, MemberProfile, UserContextResponse } from "./types";

// 后台重型设计器与组织权限模块按需异步懒加载，普通员工进入工作台首屏 JS 体积大幅瘦身
const AdminOrgRbacView = React.lazy(() =>
  import("./components/AdminOrgRbacView").then((m) => ({ default: m.AdminOrgRbacView }))
);
const FlowDesignerView = React.lazy(() =>
  import("./components/FlowDesignerView").then((m) => ({ default: m.FlowDesignerView }))
);
const ImAdminView = React.lazy(() =>
  import("./components/ImAdminView").then((m) => ({ default: m.ImAdminView }))
);
const ReleaseManagerView = React.lazy(() =>
  import("./components/ReleaseManagerView").then((m) => ({ default: m.ReleaseManagerView }))
);

type NavTabKey = "approval" | "org" | "designer" | "admin" | "im_admin" | "releases";

function extractRawOrigin(apiBase: string): string {
  if (!apiBase || !apiBase.startsWith("http")) return "";
  return apiBase.endsWith("/v1/oa") ? apiBase.slice(0, -"/v1/oa".length) : apiBase;
}

function resolveManualUrl(apiBase: string): string {
  try {
    const raw = extractRawOrigin(apiBase) || window.location.origin;
    const u = new URL(raw, window.location.origin);
    let host = u.hostname;
    if (host.startsWith("api.")) host = host.slice(4);
    else if (host.startsWith("admin.")) host = host.slice(6);
    const portPart = u.port ? `:${u.port}` : "";
    return `${u.protocol}//${host}${portPart}/download/manual.html`;
  } catch {
    return "/download/manual.html";
  }
}

// 纯 IPv4 地址（内网单 IP 模式）访问 :8443 底层管理后台
function resolveAuditAdminUrl(apiBase: string): string {
  try {
    const raw = extractRawOrigin(apiBase) || window.location.origin;
    const u = new URL(raw, window.location.origin);
    let host = u.hostname;
    if (host === "127.0.0.1" || host === "localhost") return "";
    if (/^(\d{1,3}\.){3}\d{1,3}$/.test(host)) {
      return `${u.protocol}//${host}:8443/home`;
    }
    if (host.startsWith("api.")) host = host.slice(4);
    else if (host.startsWith("admin.")) host = host.slice(6);
    const portPart = u.port ? `:${u.port}` : "";
    return `${u.protocol}//admin.${host}${portPart}/home`;
  } catch {
    return "";
  }
}

export const App: React.FC = () => {
  const initialAuth = useMemo(() => detectInitialAuth(), []);
  const [auth, setAuth] = useState<AuthState>(initialAuth);
  const apiRef = useRef<OaApiClient>(new OaApiClient(initialAuth));

  const [activeTab, setActiveTab] = useState<NavTabKey>(() => {
    const params = new URLSearchParams(window.location.search);
    const rawTab = (params.get("tab") || "").toLowerCase();
    if (rawTab === "designer" || rawTab === "ledger") return "designer";
    if (rawTab === "im_admin" || rawTab === "im") return "im_admin";
    if (rawTab === "releases" || rawTab === "version") return "releases";
    return initialAuth.initialTab;
  });

  const [targetInstanceId, setTargetInstanceId] = useState<number>(initialAuth.initialInstanceId || 0);
  const [userCtx, setUserCtx] = useState<UserContextResponse | null>(null);
  const [deptTree, setDeptTree] = useState<DeptNode[]>([]);
  const [members, setMembers] = useState<MemberProfile[]>([]);
  const [liveVersion, setLiveVersion] = useState<string>("");
  const [bootLoading, setBootLoading] = useState<boolean>(Boolean(initialAuth.token));

  // 独立管理后台登录表单状态
  const [loginUsername, setLoginUsername] = useState("superAdmin");
  const [loginPassword, setLoginPassword] = useState("");
  const [loginSubmitting, setLoginSubmitting] = useState(false);
  const [loginError, setLoginError] = useState("");

  // 全局轻提示 Toast
  const [toastMsg, setToastMsg] = useState<string>("");
  const toastTimerRef = useRef<number | null>(null);

  const showToast = useCallback((msg: string) => {
    setToastMsg(msg);
    if (toastTimerRef.current) {
      window.clearTimeout(toastTimerRef.current);
    }
    toastTimerRef.current = window.setTimeout(() => {
      setToastMsg("");
    }, 2800);
  }, []);

  // 加载完整上下文与组织架构数据
  const loadFullSessionData = useCallback(async (silent = false) => {
    const client = apiRef.current;
    if (!client.getAuth().token) {
      setBootLoading(false);
      setUserCtx(null);
      return;
    }
    if (!silent) setBootLoading(true);
    try {
      const [meRes, deptRes, memRes, relRes] = await Promise.all([
        client.request<UserContextResponse>("/auth/me"),
        client.request<{ tree: DeptNode[] }>("/org/depts/tree"),
        client.request<{ items: MemberProfile[] }>("/org/members"),
        client.request<{ current?: { version?: string } }>("/releases").catch(() => ({ current: undefined })),
      ]);
      setUserCtx(meRes);
      setDeptTree(deptRes.tree || []);
      setMembers(memRes.items || []);
      if (relRes?.current?.version) {
        setLiveVersion(relRes.current.version);
      }
      setLoginError("");
    } catch (err: any) {
      clearAuthSession();
      client.updateAuth({ uid: "", token: "" });
      setAuth((prev) => ({ ...prev, uid: "", token: "" }));
      setUserCtx(null);
      if (err?.message) {
        setLoginError(err.message);
      }
    } finally {
      if (!silent) setBootLoading(false);
    }
  }, []);

  // 仅轻量刷新当前登录人待办红点与安全上下文
  const refreshUserContext = useCallback(async () => {
    const client = apiRef.current;
    if (!client.getAuth().token) return;
    try {
      const meRes = await client.request<UserContextResponse>("/auth/me");
      setUserCtx(meRes);
    } catch (_e) {}
  }, []);

  // 重新加载组织部门树、员工列表及个人上下文
  const reloadOrgData = useCallback(async () => {
    await loadFullSessionData(true);
  }, [loadFullSessionData]);

  useEffect(() => {
    if (initialAuth.token) {
      loadFullSessionData(false);
    }
  }, [initialAuth.token, loadFullSessionData]);

  // 同步通知外层五端宿主刷新待办未读角标
  useEffect(() => {
    if (userCtx?.badges) {
      notifyHostBadgeCount(userCtx.badges.total_attention || 0);
    }
  }, [userCtx]);

  // 监听宿主客户端 postMessage 动态跳转指定审批单或切换视图
  useEffect(() => {
    const onHostMessage = (ev: MessageEvent) => {
      const data = ev.data;
      if (!data || typeof data !== "object") return;

      // 支持宿主动态推送新的鉴权会话
      if (data.type === "ENPU_OA_AUTH" && data.token && data.uid) {
        const rawOrigin = extractRawOrigin(apiRef.current.getAuth().apiBase);
        saveAuthSession(String(data.uid), String(data.token), rawOrigin);
        apiRef.current.updateAuth({ uid: String(data.uid), token: String(data.token) });
        setAuth((prev) => ({ ...prev, uid: String(data.uid), token: String(data.token) }));
        loadFullSessionData(false);
      }

      // 支持宿主点击 IM 审批通知卡片动态跳转指定 instance_id
      const incomingId = Number(data.instance_id ?? data.instanceId ?? 0);
      if (incomingId > 0) {
        setActiveTab("approval");
        setTargetInstanceId(incomingId);
        refreshUserContext();
        return;
      }

      if (data.tab && ["approval", "org", "designer", "admin", "im_admin", "releases"].includes(String(data.tab))) {
        setActiveTab(data.tab as NavTabKey);
      }
    };

    window.addEventListener("message", onHostMessage);
    return () => window.removeEventListener("message", onHostMessage);
  }, [loadFullSessionData, refreshUserContext]);

  const hasPerm = useCallback(
    (code: string): boolean => {
      if (!userCtx) return false;
      return userCtx.security.is_super_admin || userCtx.security.perm_codes.includes(code);
    },
    [userCtx]
  );

  const showDesignerTab = useMemo(
    () =>
      hasPerm("wf:template:view") ||
      hasPerm("wf:template:design") ||
      hasPerm("wf:instance:ledger"),
    [hasPerm]
  );

  const showAdminOrgTab = useMemo(
    () =>
      hasPerm("org:dept:manage") ||
      hasPerm("org:member:manage") ||
      hasPerm("rbac:role:view"),
    [hasPerm]
  );

  const showImAdminTab = useMemo(
    () => hasPerm("sys:im:manage") || Boolean(userCtx?.security.is_super_admin),
    [hasPerm, userCtx]
  );

  const showReleaseTab = useMemo(
    () => hasPerm("sys:release:manage") || Boolean(userCtx?.security.is_super_admin),
    [hasPerm, userCtx]
  );

  // 若初始 URL 请求了无权限的管理标签，自动回退到审批中心
  useEffect(() => {
    if (!userCtx) return;
    if (activeTab === "designer" && !showDesignerTab) {
      setActiveTab("approval");
    } else if (activeTab === "admin" && !showAdminOrgTab) {
      setActiveTab("approval");
    } else if (activeTab === "im_admin" && !showImAdminTab) {
      setActiveTab("approval");
    }
  }, [userCtx, activeTab, showDesignerTab, showAdminOrgTab, showImAdminTab]);

  // 独立后台管理员登录提交
  const handleAdminLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!loginUsername.trim() || !loginPassword.trim()) {
      setLoginError("请输入管理员账号与密码");
      return;
    }
    setLoginSubmitting(true);
    setLoginError("");
    try {
      const res = await apiRef.current.request<{
        uid: string;
        token: string;
        name: string;
      }>("/auth/admin-login", {
        method: "POST",
        body: JSON.stringify({
          username: loginUsername.trim(),
          password: loginPassword.trim(),
        }),
      });
      const rawOrigin = extractRawOrigin(apiRef.current.getAuth().apiBase);
      saveAuthSession(res.uid, res.token, rawOrigin);
      apiRef.current.updateAuth({ uid: res.uid, token: res.token });
      setAuth((prev) => ({ ...prev, uid: res.uid, token: res.token }));
      setLoginPassword("");
      await loadFullSessionData(false);
      showToast(`欢迎回来，${res.name}`);
    } catch (err: any) {
      setLoginError(err.message || "登录验证失败，请检查账号密码");
    } finally {
      setLoginSubmitting(false);
    }
  };

  const handleLogout = () => {
    clearAuthSession();
    apiRef.current.updateAuth({ uid: "", token: "" });
    setAuth((prev) => ({ ...prev, uid: "", token: "" }));
    setUserCtx(null);
    showToast("已安全退出当前管理会话");
  };

  // ==================== 启动加载态 ====================
  if (bootLoading) {
    return (
      <div
        style={{
          height: "100%",
          display: "flex",
          flexDirection: "column",
          alignItems: "center",
          justifyContent: "center",
          gap: 12,
          background: "#EFF3F8",
          color: "#52657A",
        }}
      >
        <div className="oa-brand-logo" style={{ width: 44, height: 44, fontSize: 16 }}>
          EP
        </div>
        <div style={{ fontWeight: 600 }}>正在接入恩普审批与组织架构中心...</div>
      </div>
    );
  }

  // ==================== 未登录或 Token 失效：展示方案B雾光淡蓝管理员登录卡片 ====================
  if (!userCtx || !auth.token) {
    return (
      <div
        style={{
          minHeight: "100%",
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          padding: 20,
          background: "linear-gradient(145deg, #EBF4FD 0%, #EFF3F8 55%, #E2ECF7 100%)",
        }}
      >
        {toastMsg && <div className="oa-toast">{toastMsg}</div>}

        <div
          className="oa-card"
          style={{
            width: "100%",
            maxWidth: 420,
            padding: "32px 30px",
            borderRadius: 16,
            boxShadow: "0 16px 40px rgba(23, 42, 62, 0.08)",
          }}
        >
          <div style={{ display: "flex", flexDirection: "column", alignItems: "center", marginBottom: 24 }}>
            <div
              className="oa-brand-logo"
              style={{ width: 48, height: 48, borderRadius: 13, fontSize: 18, marginBottom: 12 }}
            >
              EP
            </div>
            <div style={{ fontSize: 19, fontWeight: 800, color: "#172A3E", textAlign: "center" }}>
              恩普内部通信 · 审批与组织管理中心
            </div>
            <div style={{ fontSize: 13, color: "#52657A", marginTop: 6, textAlign: "center" }}>
              企业工作流引擎、可视化表单设计与 RBAC 权限管理后台
            </div>
          </div>

          {loginError && (
            <div
              style={{
                padding: "10px 12px",
                borderRadius: 8,
                background: "#FEF2F2",
                border: "1px solid #FECACA",
                color: "#DC2626",
                fontSize: 13,
                marginBottom: 16,
              }}
            >
              {loginError}
            </div>
          )}

          <form onSubmit={handleAdminLogin}>
            <div className="oa-field">
              <label className="oa-label">管理员账号</label>
              <div style={{ position: "relative" }}>
                <User size={16} style={{ position: "absolute", left: 11, top: 11, color: "#8798AD" }} />
                <input
                  className="oa-input"
                  style={{ paddingLeft: 34 }}
                  placeholder="请输入管理员账号 (默认 admin)"
                  value={loginUsername}
                  onChange={(e) => setLoginUsername(e.target.value)}
                  autoFocus
                />
              </div>
            </div>

            <div className="oa-field" style={{ marginBottom: 22 }}>
              <label className="oa-label">登录密码</label>
              <div style={{ position: "relative" }}>
                <Lock size={16} style={{ position: "absolute", left: 11, top: 11, color: "#8798AD" }} />
                <input
                  type="password"
                  className="oa-input"
                  style={{ paddingLeft: 34 }}
                  placeholder="请输入管理员登录密码"
                  value={loginPassword}
                  onChange={(e) => setLoginPassword(e.target.value)}
                />
              </div>
            </div>

            <button
              type="submit"
              className="oa-btn oa-btn-primary"
              disabled={loginSubmitting}
              style={{ width: "100%", padding: "11px 16px", fontSize: 15 }}
            >
              {loginSubmitting ? "正在登录验证..." : "登录管理中心"}
            </button>
          </form>

          <div
            style={{
              marginTop: 18,
              paddingTop: 14,
              borderTop: "1px solid #EEF2F6",
              fontSize: 12,
              color: "#8798AD",
              textAlign: "center",
              lineHeight: 1.5,
            }}
          >
            普通员工请直接从「恩普内部通信」客户端工作台免密进入审批中心
          </div>
        </div>
      </div>
    );
  }

  const primaryRoleName = userCtx.security.is_super_admin
    ? "超级管理员"
    : userCtx.profile.roles?.[0]?.name || "正式员工";

  // ==================== 已认证主应用壳 (.oa-shell) ====================
  return (
    <div className="oa-shell">
      {toastMsg && <div className="oa-toast">{toastMsg}</div>}

      <header className="oa-topbar">
        <div className="oa-brand">
          <span className="oa-brand-logo">EP</span>
          <span>恩普审批工作台</span>
          {liveVersion && (
            <button
              type="button"
              className="oa-tag oa-tag-RUNNING"
              style={{ border: "none", cursor: "pointer", fontFamily: "monospace" }}
              title="查看历史版本与在线更新状态"
              onClick={() => setActiveTab("releases")}
            >
              v{liveVersion}
            </button>
          )}
          <span
            className="oa-brand-sub"
            style={{ fontSize: 12, fontWeight: 500, color: "#8798AD" }}
          >
            · 协同与组织中心
          </span>
        </div>

        <nav className="oa-nav-tabs">
          <button
            type="button"
            className={`oa-nav-tab ${activeTab === "approval" ? "active" : ""}`}
            onClick={() => setActiveTab("approval")}
          >
            <CheckSquare size={16} />
            审批中心
            {userCtx.badges.total_attention > 0 && (
              <span className="oa-badge">{userCtx.badges.total_attention}</span>
            )}
          </button>

          <button
            type="button"
            className={`oa-nav-tab ${activeTab === "org" ? "active" : ""}`}
            onClick={() => setActiveTab("org")}
          >
            <Users size={16} />
            企业通讯录
          </button>

          {showDesignerTab && (
            <button
              type="button"
              className={`oa-nav-tab ${activeTab === "designer" ? "active" : ""}`}
              onClick={() => setActiveTab("designer")}
            >
              <GitBranch size={16} />
              流程设计与台账
            </button>
          )}

          {showAdminOrgTab && (
            <button
              type="button"
              className={`oa-nav-tab ${activeTab === "admin" ? "active" : ""}`}
              onClick={() => setActiveTab("admin")}
            >
              <Building2 size={16} />
              用户与组织权限
            </button>
          )}

          {showImAdminTab && (
            <button
              type="button"
              className={`oa-nav-tab ${activeTab === "im_admin" ? "active" : ""}`}
              onClick={() => setActiveTab("im_admin")}
            >
              <Shield size={16} />
              IM 管控与安全
            </button>
          )}

          {showReleaseTab && (
            <button
              type="button"
              className={`oa-nav-tab ${activeTab === "releases" ? "active" : ""}`}
              onClick={() => setActiveTab("releases")}
            >
              <Rocket size={16} />
              版本与更新
            </button>
          )}
        </nav>

        <div style={{ display: "flex", alignItems: "center", gap: 10, flexShrink: 0 }}>
          <div
            style={{
              display: "flex",
              alignItems: "center",
              gap: 8,
              padding: "4px 10px",
              borderRadius: 9,
              background: "#F6F9FC",
              border: "1px solid #DCE6F0",
            }}
          >
            <span style={{ fontWeight: 700, fontSize: 13 }}>{userCtx.profile.real_name}</span>
            {userCtx.profile.primary_dept_name && (
              <span style={{ fontSize: 12, color: "#52657A" }}>
                {userCtx.profile.primary_dept_name}
              </span>
            )}
            <span className="oa-tag oa-tag-RUNNING" style={{ padding: "2px 7px", fontSize: 11 }}>
              <ShieldCheck size={11} />
              {primaryRoleName}
            </span>
          </div>

          <a
            className="oa-btn oa-btn-sm"
            href={resolveManualUrl(apiRef.current.getAuth().apiBase)}
            target="_blank"
            rel="noreferrer"
            title="打开图文版《管理员与全端软件安装使用手册》"
            style={{ textDecoration: "none" }}
          >
            <BookOpen size={14} /> 使用手册
          </a>

          <button
            type="button"
            className="oa-btn oa-btn-sm"
            title="刷新待办与组织架构数据"
            onClick={async () => {
              await loadFullSessionData(true);
              showToast("数据已同步刷新");
            }}
          >
            <RefreshCw size={14} />
          </button>

          {!auth.embedded && (
            <button
              type="button"
              className="oa-btn oa-btn-sm oa-btn-danger"
              title="退出独立管理会话"
              onClick={handleLogout}
            >
              <LogOut size={14} /> 退出
            </button>
          )}
        </div>
      </header>

      <main className="oa-main">
        {activeTab === "approval" && (
          <ApprovalWorkspace
            api={apiRef.current}
            userCtx={userCtx}
            members={members}
            deptTree={deptTree}
            initialInstanceId={targetInstanceId}
            onRefreshContext={refreshUserContext}
            onToast={showToast}
          />
        )}

        {activeTab === "org" && (
          <OrgDirectoryView
            api={apiRef.current}
            userCtx={userCtx}
            members={members}
            deptTree={deptTree}
            onToast={showToast}
          />
        )}

        <React.Suspense
          fallback={
            <div className="oa-card" style={{ padding: 40, textAlign: "center", color: "#64748B", fontWeight: 600 }}>
              正在加载管理模块...
            </div>
          }
        >
          {activeTab === "designer" && showDesignerTab && (
            <FlowDesignerView
              api={apiRef.current}
              userCtx={userCtx}
              members={members}
              deptTree={deptTree}
              onRefreshContext={refreshUserContext}
              onToast={showToast}
            />
          )}

          {activeTab === "admin" && showAdminOrgTab && (
            <AdminOrgRbacView
              api={apiRef.current}
              userCtx={userCtx}
              members={members}
              deptTree={deptTree}
              onReloadOrgData={reloadOrgData}
              onToast={showToast}
            />
          )}

          {activeTab === "im_admin" && showImAdminTab && (
            <ImAdminView
              api={apiRef.current}
              userCtx={userCtx}
              auditAdminUrl={resolveAuditAdminUrl(apiRef.current.getAuth().apiBase)}
              onToast={showToast}
            />
          )}

          {activeTab === "releases" && (
            <ReleaseManagerView
              api={apiRef.current}
              userCtx={userCtx}
              onVersionChanged={(v) => setLiveVersion(v)}
              onToast={showToast}
            />
          )}
        </React.Suspense>
      </main>
    </div>
  );
};

export default App;
