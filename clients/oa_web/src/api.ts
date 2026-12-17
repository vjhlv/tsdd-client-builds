export interface AuthState {
  uid: string;
  token: string;
  apiBase: string;
  initialTab: "approval" | "org" | "admin";
  initialInstanceId: number;
  embedded: boolean;
}

const STORAGE_KEY = "enpu_oa_session_v1";

export function detectInitialAuth(): AuthState {
  const params = new URLSearchParams(window.location.search);
  const injected = (window as any).__ENPU_OA_AUTH__ || {};

  let saved: Partial<AuthState> = {};
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (raw) saved = JSON.parse(raw);
  } catch (_e) {}

  const uid = params.get("uid") || injected.uid || saved.uid || "";
  const token = params.get("token") || injected.token || saved.token || "";

  let rawApi = params.get("api") || injected.apiBase || saved.apiBase || "";
  if (rawApi) {
    rawApi = rawApi.replace(/\/+$/, "");
    if (rawApi.endsWith("/v1")) {
      rawApi = rawApi.slice(0, -3);
    }
  }
  const apiBase = rawApi ? `${rawApi}/v1/oa` : "/api/v1/oa";

  const tabParam = (params.get("tab") || injected.tab || "approval").toLowerCase();
  const initialTab: "approval" | "org" | "admin" =
    tabParam === "org" ? "org" : tabParam === "admin" ? "admin" : "approval";

  const instId = parseInt(params.get("instance_id") || injected.instanceId || "0", 10) || 0;
  const embedded = params.get("embedded") === "1" || Boolean(injected.embedded) || window.self !== window.top;

  if (uid && token) {
    saveAuthSession(uid, token, rawApi);
  }

  return {
    uid,
    token,
    apiBase,
    initialTab,
    initialInstanceId: instId,
    embedded,
  };
}

export function saveAuthSession(uid: string, token: string, rawOrigin = ""): void {
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify({ uid, token, apiBase: rawOrigin }));
  } catch (_e) {}
}

export function clearAuthSession(): void {
  try {
    localStorage.removeItem(STORAGE_KEY);
  } catch (_e) {}
}

export class OaApiClient {
  constructor(private auth: AuthState) {}

  public updateAuth(next: Partial<AuthState>) {
    this.auth = { ...this.auth, ...next };
  }

  public getAuth(): AuthState {
    return this.auth;
  }

  public resolveFileUrl(url: string): string {
    if (!url) return "";
    if (/^https?:\/\//i.test(url) || url.startsWith("data:")) return url;
    if (url.startsWith("/v1/oa/") && this.auth.apiBase.startsWith("http")) {
      return `${this.auth.apiBase}${url.slice("/v1/oa".length)}`;
    }
    if (url.startsWith("/v1/oa/") && this.auth.apiBase.startsWith("/api/v1/oa")) {
      return `/api${url}`;
    }
    return url;
  }

  public getExportCsvUrl(status = "", templateId = 0): string {
    const qs = new URLSearchParams({
      uid: this.auth.uid,
      token: this.auth.token,
    });
    if (status) qs.set("status", status);
    if (templateId > 0) qs.set("template_id", String(templateId));
    return `${this.auth.apiBase}/instances/export.csv?${qs.toString()}`;
  }

  public async request<T = any>(path: string, init: RequestInit = {}): Promise<T> {
    const headers: Record<string, string> = {
      ...(init.headers as Record<string, string> | undefined),
    };
    if (!(init.body instanceof FormData) && !headers["Content-Type"]) {
      headers["Content-Type"] = "application/json";
    }
    if (this.auth.token) {
      headers["token"] = this.auth.token;
      headers["Authorization"] = `Bearer ${this.auth.token}`;
    }
    if (this.auth.uid) {
      headers["X-OA-UID"] = this.auth.uid;
    }

    const resp = await fetch(`${this.auth.apiBase}${path}`, {
      ...init,
      headers,
    });

    if (!resp.ok) {
      let msg = `请求失败 (${resp.status})`;
      try {
        const errJson = await resp.json();
        if (errJson?.detail) {
          msg = typeof errJson.detail === "string" ? errJson.detail : JSON.stringify(errJson.detail);
        }
      } catch (_e) {}
      throw new Error(msg);
    }

    return (await resp.json()) as T;
  }

  public async uploadFile(file: File): Promise<{ name: string; stored_name: string; size: number; url: string }> {
    const fd = new FormData();
    fd.append("file", file);
    return this.request("/files/upload", { method: "POST", body: fd });
  }
}

/**
 * 通知外层五端宿主客户端打开指定同事的 IM 单聊会话
 */
export function notifyHostOpenChat(targetUid: string, targetName: string): boolean {
  const payload = { type: "ENPU_OA_OPEN_CHAT", uid: targetUid, name: targetName };
  try {
    if ((window as any).EnpuAndroidBridge?.openChat) {
      (window as any).EnpuAndroidBridge.openChat(targetUid, targetName);
      return true;
    }
    if ((window as any).webkit?.messageHandlers?.enpuOaBridge) {
      (window as any).webkit.messageHandlers.enpuOaBridge.postMessage(payload);
      return true;
    }
    if (window.parent && window.parent !== window) {
      window.parent.postMessage(payload, "*");
      return true;
    }
  } catch (_e) {}
  return false;
}

/**
 * 通知外层宿主刷新待办未读红点角标
 */
export function notifyHostBadgeCount(count: number): void {
  const payload = { type: "ENPU_OA_BADGE_UPDATE", count };
  try {
    if ((window as any).EnpuAndroidBridge?.updateBadge) {
      (window as any).EnpuAndroidBridge.updateBadge(count);
    }
    if ((window as any).webkit?.messageHandlers?.enpuOaBridge) {
      (window as any).webkit.messageHandlers.enpuOaBridge.postMessage(payload);
    }
    if (window.parent && window.parent !== window) {
      window.parent.postMessage(payload, "*");
    }
  } catch (_e) {}
}
