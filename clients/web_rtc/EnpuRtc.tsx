import React, { useEffect, useRef, useState } from "react";
import ReactDOM from "react-dom";
import { Channel, ChannelTypePerson, MessageText, WKSDK } from "wukongimjssdk";
import { Toast } from "@douyinfe/semi-ui";
import WKApp from "../App";
import ConversationContext from "../Components/Conversation/context";
import "./index.css";

export type EnpuCallType = "audio" | "video";
export type EnpuCallStatus = "idle" | "calling" | "incoming" | "connecting" | "connected";

export interface EnpuGroupMember {
  uid: string;
  name: string;
  role: number;
  online: boolean;
  inRoom: boolean;
}

export interface EnpuGroupRoomInfo {
  roomId: string;
  channelId: string;
  groupName: string;
  callType: EnpuCallType;
  hostUid: string;
  hostName: string;
  participantCount: number;
  maxParticipants: number;
  participants: Array<{ uid: string; name: string; isHost?: boolean }>;
}

export interface EnpuGroupIncomingInvite {
  roomId: string;
  channelId: string;
  groupName: string;
  callType: EnpuCallType;
  fromUid: string;
  fromName: string;
  participantCount: number;
}

export interface EnpuGroupUiState {
  groupCallSupported: boolean;
  pickerOpen: boolean;
  pickerChannelId: string;
  pickerGroupName: string;
  pickerCallType: EnpuCallType;
  pickerLoading: boolean;
  pickerMembers: EnpuGroupMember[];
  incomingInvite: EnpuGroupIncomingInvite | null;
  activeRoom: {
    roomId: string;
    channelId: string;
    groupName: string;
    callType: EnpuCallType;
    iframeUrl: string;
    minimized: boolean;
    participantCount: number;
  } | null;
  watchedChannelId: string;
  activeBannerRoom: EnpuGroupRoomInfo | null;
}

const INITIAL_GROUP_STATE: EnpuGroupUiState = {
  groupCallSupported: false,
  pickerOpen: false,
  pickerChannelId: "",
  pickerGroupName: "",
  pickerCallType: "audio",
  pickerLoading: false,
  pickerMembers: [],
  incomingInvite: null,
  activeRoom: null,
  watchedChannelId: "",
  activeBannerRoom: null,
};

interface EnpuCallState {
  status: EnpuCallStatus;
  callId: string;
  callType: EnpuCallType;
  isCaller: boolean;
  peerUid: string;
  peerName: string;
  peerAvatar: string;
  muted: boolean;
  cameraOff: boolean;
  elapsedSec: number;
  errorText: string;
  localStream: MediaStream | null;
  remoteStream: MediaStream | null;
  remoteTrackVersion: number;
}

const INITIAL_STATE: EnpuCallState = {
  status: "idle",
  callId: "",
  callType: "audio",
  isCaller: false,
  peerUid: "",
  peerName: "",
  peerAvatar: "",
  muted: false,
  cameraOff: false,
  elapsedSec: 0,
  errorText: "",
  localStream: null,
  remoteStream: null,
  remoteTrackVersion: 0,
};

function formatDuration(sec: number): string {
  const m = Math.floor(sec / 60);
  const s = sec % 60;
  return `${m < 10 ? "0" : ""}${m}:${s < 10 ? "0" : ""}${s}`;
}

function makeCallId(): string {
  return `call_${Date.now()}_${Math.random().toString(36).slice(2, 10)}`;
}

class EnpuRingtone {
  private ctx: AudioContext | null = null;
  private timer: number | null = null;

  start(incoming: boolean) {
    this.stop();
    const playTone = () => {
      try {
        const AudioCtx = (window as any).AudioContext || (window as any).webkitAudioContext;
        if (!AudioCtx) return;
        if (!this.ctx) {
          this.ctx = new AudioCtx();
        }
        if (this.ctx && this.ctx.state === "suspended") {
          this.ctx.resume().catch(() => {});
        }
        if (!this.ctx) return;
        const now = this.ctx.currentTime;
        const osc = this.ctx.createOscillator();
        const gain = this.ctx.createGain();
        osc.type = "sine";
        osc.frequency.setValueAtTime(incoming ? 587.33 : 440, now);
        if (incoming) {
          osc.frequency.setValueAtTime(783.99, now + 0.18);
        }
        gain.gain.setValueAtTime(0.001, now);
        gain.gain.exponentialRampToValueAtTime(0.12, now + 0.03);
        gain.gain.exponentialRampToValueAtTime(0.001, now + 0.42);
        osc.connect(gain);
        gain.connect(this.ctx.destination);
        osc.start(now);
        osc.stop(now + 0.45);
      } catch (_e) {
        // 忽略自动播放限制错误
      }
    };
    playTone();
    this.timer = window.setInterval(playTone, incoming ? 1800 : 2400);
  }

  stop() {
    if (this.timer !== null) {
      window.clearInterval(this.timer);
      this.timer = null;
    }
    if (this.ctx) {
      try {
        this.ctx.close().catch(() => {});
      } catch (_e) {}
      this.ctx = null;
    }
  }
}

export class EnpuRtcManager {
  public static shared = new EnpuRtcManager();

  private booted = false;
  private state: EnpuCallState = { ...INITIAL_STATE };
  private listeners = new Set<(s: EnpuCallState) => void>();
  private groupState: EnpuGroupUiState = { ...INITIAL_GROUP_STATE };
  private groupListeners = new Set<(s: EnpuGroupUiState) => void>();
  private groupBannerTimer: number | null = null;
  private lastWatchedGroupId = "";
  private groupCapabilityChecked = false;

  private ws: WebSocket | null = null;
  private wsUid = "";
  private wsToken = "";
  private reconnectTimer: number | null = null;
  private reconnectDelay = 2000;
  private pingTimer: number | null = null;
  private watchTimer: number | null = null;

  private pc: RTCPeerConnection | null = null;
  private pendingCandidates: RTCIceCandidateInit[] = [];
  private durationTimer: number | null = null;
  private callCtx: ConversationContext | null = null;
  private ringtone = new EnpuRingtone();
  private summarySentForCall = "";
  private acquiringMedia = false;

  private constructor() {}

  public boot() {
    if (this.booted) return;
    this.booted = true;
    this.mountOverlay();
    this.bindIframeBridge();
    this.ensureConnected();
    this.probeGroupCapability();
    // 窗口最小化或后台不可见时智能降频休眠，大幅削减空闲轮询请求
    this.watchTimer = window.setInterval(() => {
      if (typeof document !== "undefined" && document.hidden && this.state.status === "idle") {
        return;
      }
      this.ensureConnected();
    }, 5000);
    this.groupBannerTimer = window.setInterval(() => {
      if (typeof document !== "undefined" && document.hidden) {
        return;
      }
      if (this.groupState.watchedChannelId) {
        this.refreshGroupActiveBanner(this.groupState.watchedChannelId);
      }
    }, 10000);
    if (typeof document !== "undefined") {
      document.addEventListener("visibilitychange", () => {
        if (!document.hidden) {
          this.ensureConnected();
          if (this.groupState.watchedChannelId) {
            this.refreshGroupActiveBanner(this.groupState.watchedChannelId);
          }
        }
      });
    }
  }

  private async probeGroupCapability() {
    if (this.groupCapabilityChecked) return;
    const { httpBase } = this.getRtcEndpoints();
    if (!httpBase) return;
    this.groupCapabilityChecked = true;
    try {
      const resp = await fetch(`${httpBase}/health`, { method: "GET" });
      if (!resp.ok) return;
      const data = await resp.json().catch(() => ({}));
      const supported = Boolean(data?.livekit_configured && data?.web_dist_ready);
      if (supported !== this.groupState.groupCallSupported) {
        this.setGroupState({ groupCallSupported: supported });
      }
    } catch (_e) {
      this.groupCapabilityChecked = false;
    }
  }

  public getGroupState(): EnpuGroupUiState {
    return this.groupState;
  }

  public subscribeGroup(fn: (s: EnpuGroupUiState) => void): () => void {
    this.groupListeners.add(fn);
    fn(this.groupState);
    return () => {
      this.groupListeners.delete(fn);
    };
  }

  private setGroupState(patch: Partial<EnpuGroupUiState>) {
    this.groupState = { ...this.groupState, ...patch };
    this.groupListeners.forEach((fn) => {
      try {
        fn(this.groupState);
      } catch (_e) {}
    });
  }

  private bindIframeBridge() {
    if (typeof window === "undefined") return;
    window.addEventListener("message", (ev) => {
      const data = ev?.data;
      if (!data || typeof data !== "object") return;
      if (data.type === "ENPU_RTC_MINIMIZE") {
        if (this.groupState.activeRoom) {
          this.setGroupState({
            activeRoom: {
              ...this.groupState.activeRoom,
              minimized: true,
              participantCount: Number(data.participantCount) || this.groupState.activeRoom.participantCount,
            },
          });
        }
      } else if (data.type === "ENPU_RTC_LEFT") {
        const chId = this.groupState.activeRoom?.channelId || this.groupState.watchedChannelId;
        this.setGroupState({ activeRoom: null });
        if (chId) {
          this.refreshGroupActiveBanner(chId);
        }
      }
    });
  }

  private getRtcWebOrigin(): { rtcWebOrigin: string; apiOrigin: string } {
    const { httpBase } = this.getRtcEndpoints();
    const apiOrigin = httpBase.replace(/\/(?:api\/)?v1\/rtc$/i, "");
    const isElectron = Boolean((window as any).__POWERED_ELECTRON__ || (window as any).__TAURI_IPC__);
    const rtcWebOrigin =
      !isElectron && typeof window !== "undefined" && /^https?:\/\//i.test(window.location.origin)
        ? window.location.origin.replace(/\/+$/, "")
        : apiOrigin;
    return { rtcWebOrigin, apiOrigin };
  }

  private buildGroupRoomIframeUrl(roomId: string, channelId: string, callType: EnpuCallType): string {
    const uid = (WKApp.loginInfo?.uid || "").trim();
    const token = (WKApp.loginInfo?.token || "").trim();
    const name = (WKApp.loginInfo?.name || uid).trim();
    const { rtcWebOrigin, apiOrigin } = this.getRtcWebOrigin();
    const isElectron = Boolean((window as any).__POWERED_ELECTRON__ || (window as any).__TAURI_IPC__);
    const qs = new URLSearchParams({
      room_id: roomId,
      channel_id: channelId,
      call_type: callType,
      uid,
      token,
      name,
      api: apiOrigin,
      platform: isElectron ? "desktop" : "web",
      embedded: "1",
    });
    return `${rtcWebOrigin}/rtc-web/?${qs.toString()}`;
  }

  public watchGroupChannel(channelId: string) {
    if (!channelId || !this.groupState.groupCallSupported) return;
    if (this.lastWatchedGroupId !== channelId) {
      this.lastWatchedGroupId = channelId;
      this.setGroupState({ watchedChannelId: channelId, activeBannerRoom: null });
      this.sendSignal({ type: "room.subscribe_channel", channelId });
      this.refreshGroupActiveBanner(channelId);
    }
  }

  public async refreshGroupActiveBanner(channelId: string) {
    const uid = (WKApp.loginInfo?.uid || "").trim();
    const token = (WKApp.loginInfo?.token || "").trim();
    if (!uid || !token || !channelId) return;
    const { httpBase } = this.getRtcEndpoints();
    try {
      const resp = await fetch(
        `${httpBase}/rooms/active?channel_id=${encodeURIComponent(channelId)}&uid=${encodeURIComponent(uid)}`,
        { headers: { token, "X-RTC-UID": uid } }
      );
      if (!resp.ok) return;
      const data = await resp.json();
      if (this.groupState.watchedChannelId !== channelId) return;
      if (data?.hasActive && data?.room) {
        this.setGroupState({ activeBannerRoom: data.room as EnpuGroupRoomInfo });
      } else {
        this.setGroupState({ activeBannerRoom: null });
      }
    } catch (_e) {}
  }

  public closeGroupPicker() {
    this.setGroupState({ pickerOpen: false, pickerLoading: false });
  }

  public restoreGroupRoom() {
    if (this.groupState.activeRoom) {
      this.setGroupState({
        activeRoom: { ...this.groupState.activeRoom, minimized: false },
      });
    }
  }

  public openGroupRoom(roomId: string, channelId: string, groupName: string, callType: EnpuCallType, participantCount = 1) {
    this.ringtone.stop();
    const iframeUrl = this.buildGroupRoomIframeUrl(roomId, channelId, callType);
    this.setGroupState({
      pickerOpen: false,
      incomingInvite: null,
      activeRoom: {
        roomId,
        channelId,
        groupName,
        callType,
        iframeUrl,
        minimized: false,
        participantCount,
      },
    });
  }

  public async acceptGroupInvite() {
    const inv = this.groupState.incomingInvite;
    if (!inv) return;
    this.ringtone.stop();
    this.openGroupRoom(inv.roomId, inv.channelId, inv.groupName, inv.callType, Math.max(2, inv.participantCount + 1));
  }

  public async rejectGroupInvite() {
    const inv = this.groupState.incomingInvite;
    if (!inv) return;
    this.ringtone.stop();
    const uid = (WKApp.loginInfo?.uid || "").trim();
    const token = (WKApp.loginInfo?.token || "").trim();
    const { httpBase } = this.getRtcEndpoints();
    this.setGroupState({ incomingInvite: null });
    try {
      await fetch(`${httpBase}/rooms/${encodeURIComponent(inv.roomId)}/reject`, {
        method: "POST",
        headers: { "Content-Type": "application/json", token, "X-RTC-UID": uid },
        body: JSON.stringify({ uid, reason: "rejected" }),
      });
    } catch (_e) {}
  }

  public async confirmCreateGroupRoom(selectedUids: string[]) {
    const { pickerChannelId, pickerGroupName, pickerCallType } = this.groupState;
    if (!pickerChannelId) return;
    const uid = (WKApp.loginInfo?.uid || "").trim();
    const token = (WKApp.loginInfo?.token || "").trim();
    const { httpBase } = this.getRtcEndpoints();
    try {
      const resp = await fetch(`${httpBase}/rooms`, {
        method: "POST",
        headers: { "Content-Type": "application/json", token, "X-RTC-UID": uid },
        body: JSON.stringify({
          uid,
          channelId: pickerChannelId,
          groupName: pickerGroupName,
          callType: pickerCallType,
          inviteUids: selectedUids,
          callerName: WKApp.loginInfo?.name || uid,
        }),
      });
      if (!resp.ok) {
        const errObj = await resp.json().catch(() => ({}));
        Toast.error(errObj?.msg || "发起群通话失败");
        return;
      }
      const data = await resp.json();
      const room: EnpuGroupRoomInfo = data.room;
      this.openGroupRoom(room.roomId, room.channelId, room.groupName, room.callType, room.participantCount);
    } catch (_e) {
      Toast.error("网络异常，发起群通话失败");
    }
  }

  public async startGroupCall(ctx: ConversationContext, callType: EnpuCallType) {
    this.ensureConnected();
    if (this.state.status !== "idle" || this.groupState.activeRoom) {
      if (this.groupState.activeRoom?.minimized) {
        this.restoreGroupRoom();
        return;
      }
      Toast.warning("当前正在通话中");
      return;
    }
    const ch = ctx.channel();
    if (!ch || ch.channelType !== 2) return;
    const uid = (WKApp.loginInfo?.uid || "").trim();
    const token = (WKApp.loginInfo?.token || "").trim();
    const chInfo = WKSDK.shared().channelManager.getChannelInfo(ch);
    const groupName = chInfo?.title || `群聊 ${ch.channelID.slice(0, 8)}`;
    const { httpBase } = this.getRtcEndpoints();

    // 1. 先检查该群是否已有进行中的通话，有则直接一键加入
    try {
      const activeResp = await fetch(
        `${httpBase}/rooms/active?channel_id=${encodeURIComponent(ch.channelID)}&uid=${encodeURIComponent(uid)}`,
        { headers: { token, "X-RTC-UID": uid } }
      );
      if (activeResp.ok) {
        const activeData = await activeResp.json();
        if (activeData?.hasActive && activeData?.room?.roomId) {
          const r: EnpuGroupRoomInfo = activeData.room;
          this.openGroupRoom(r.roomId, r.channelId, r.groupName || groupName, r.callType || callType, r.participantCount);
          return;
        }
      }
    } catch (_e) {}

    // 2. 打开群成员选择器，合并本地 WKSDK 群成员与服务端在线状态
    this.setGroupState({
      pickerOpen: true,
      pickerChannelId: ch.channelID,
      pickerGroupName: groupName,
      pickerCallType: callType,
      pickerLoading: true,
      pickerMembers: [],
    });

    const mergedMap = new Map<string, EnpuGroupMember>();
    try {
      const localSubs: any[] = (WKSDK.shared().channelManager as any).getSubscribes?.(ch) || [];
      for (const s of localSubs) {
        const mUid = String(s?.uid || "").trim();
        if (!mUid || mUid === uid || s?.isDeleted) continue;
        mergedMap.set(mUid, {
          uid: mUid,
          name: String(s?.remark || s?.name || mUid),
          role: Number(s?.role || 0),
          online: false,
          inRoom: false,
        });
      }
    } catch (_e) {}

    try {
      const resp = await fetch(
        `${httpBase}/groups/${encodeURIComponent(ch.channelID)}/members?uid=${encodeURIComponent(uid)}`,
        { headers: { token, "X-RTC-UID": uid } }
      );
      if (resp.ok) {
        const data = await resp.json();
        const serverMembers: any[] = Array.isArray(data?.members) ? data.members : [];
        for (const m of serverMembers) {
          const mUid = String(m?.uid || "").trim();
          if (!mUid || mUid === uid) continue;
          const prev = mergedMap.get(mUid);
          mergedMap.set(mUid, {
            uid: mUid,
            name: String(m?.name || prev?.name || mUid),
            role: Number(m?.role ?? prev?.role ?? 0),
            online: Boolean(m?.online),
            inRoom: Boolean(m?.inRoom),
          });
        }
      }
    } catch (_e) {}

    const list = Array.from(mergedMap.values()).sort((a, b) => {
      if (a.online !== b.online) return a.online ? -1 : 1;
      return a.name.localeCompare(b.name);
    });
    this.setGroupState({ pickerMembers: list, pickerLoading: false });
  }

  public getState(): EnpuCallState {
    return this.state;
  }

  public subscribe(fn: (s: EnpuCallState) => void): () => void {
    this.listeners.add(fn);
    fn(this.state);
    return () => {
      this.listeners.delete(fn);
    };
  }

  private setState(patch: Partial<EnpuCallState>) {
    this.state = { ...this.state, ...patch };
    this.listeners.forEach((fn) => {
      try {
        fn(this.state);
      } catch (_e) {}
    });
  }

  private mountOverlay() {
    if (typeof document === "undefined") return;
    let host = document.getElementById("enpu-rtc-portal");
    if (!host) {
      host = document.createElement("div");
      host.id = "enpu-rtc-portal";
      document.body.appendChild(host);
    }
    ReactDOM.render(<EnpuRtcOverlay />, host);
  }

  private getRtcEndpoints(): { httpBase: string; wsBase: string } {
    const rawApi = (WKApp.apiClient?.config?.apiURL || "/api/v1/").trim();
    let httpBase = "";
    if (/^https?:\/\//i.test(rawApi)) {
      httpBase = `${rawApi.replace(/\/+$/, "")}/rtc`;
    } else {
      const clean = rawApi.replace(/^\/+|\/+$/g, "");
      httpBase = `${window.location.origin}/${clean}/rtc`;
    }
    const wsBase = httpBase.replace(/^https:/i, "wss:").replace(/^http:/i, "ws:");
    return { httpBase, wsBase };
  }

  private ensureConnected() {
    const uid = WKApp.loginInfo?.uid || "";
    const token = WKApp.loginInfo?.token || "";
    if (!uid || !token) {
      if (this.ws) {
        this.closeSocket();
      }
      if (this.state.status !== "idle") {
        this.cleanupCall(false);
      }
      return;
    }

    if (
      this.ws &&
      (this.ws.readyState === WebSocket.OPEN || this.ws.readyState === WebSocket.CONNECTING) &&
      this.wsUid === uid &&
      this.wsToken === token
    ) {
      return;
    }

    this.connectSocket(uid, token);
  }

  private closeSocket() {
    if (this.reconnectTimer !== null) {
      window.clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    if (this.pingTimer !== null) {
      window.clearInterval(this.pingTimer);
      this.pingTimer = null;
    }
    if (this.ws) {
      try {
        this.ws.onclose = null;
        this.ws.onmessage = null;
        this.ws.close();
      } catch (_e) {}
      this.ws = null;
    }
    this.wsUid = "";
    this.wsToken = "";
  }

  private connectSocket(uid: string, token: string) {
    this.closeSocket();
    this.wsUid = uid;
    this.wsToken = token;
    const { wsBase } = this.getRtcEndpoints();
    const isElectron = Boolean((window as any).__POWERED_ELECTRON__);
    const device = isElectron ? "desktop" : "web";
    const wsUrl = `${wsBase}/ws?uid=${encodeURIComponent(uid)}&token=${encodeURIComponent(token)}&device=${device}`;

    try {
      const ws = new WebSocket(wsUrl);
      this.ws = ws;

      ws.onopen = () => {
        this.reconnectDelay = 2000;
        if (this.pingTimer !== null) {
          window.clearInterval(this.pingTimer);
        }
        this.pingTimer = window.setInterval(() => {
          this.sendSignal({ type: "ping" });
        }, 25000);
      };

      ws.onmessage = (ev) => {
        try {
          const msg = JSON.parse(ev.data);
          if (msg && typeof msg === "object") {
            this.handleSignal(msg);
          }
        } catch (_e) {}
      };

      ws.onerror = () => {};

      ws.onclose = () => {
        if (this.ws === ws) {
          this.ws = null;
        }
        if (this.pingTimer !== null) {
          window.clearInterval(this.pingTimer);
          this.pingTimer = null;
        }
        if (WKApp.loginInfo?.uid && WKApp.loginInfo?.token) {
          const delay = this.reconnectDelay;
          this.reconnectDelay = Math.min(this.reconnectDelay * 1.6, 15000);
          this.reconnectTimer = window.setTimeout(() => {
            this.ensureConnected();
          }, delay);
        }
      };
    } catch (_e) {}
  }

  private sendSignal(payload: Record<string, any>): boolean {
    if (!this.ws || this.ws.readyState !== WebSocket.OPEN) {
      return false;
    }
    try {
      this.ws.send(JSON.stringify(payload));
      return true;
    } catch (_e) {
      return false;
    }
  }

  private async fetchIceServers(): Promise<RTCIceServer[]> {
    const { httpBase } = this.getRtcEndpoints();
    const uid = WKApp.loginInfo?.uid || "";
    const token = WKApp.loginInfo?.token || "";
    try {
      const resp = await fetch(`${httpBase}/iceservers?uid=${encodeURIComponent(uid)}`, {
        headers: { token },
      });
      if (resp.ok) {
        const data = await resp.json();
        if (Array.isArray(data?.iceServers) && data.iceServers.length > 0) {
          return data.iceServers;
        }
      }
    } catch (_e) {}
    return [];
  }

  private async acquireLocalMedia(callType: EnpuCallType): Promise<MediaStream> {
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
      throw new Error("当前浏览器环境不支持音视频采集（需 HTTPS 或桌面端）");
    }
    if (callType === "video") {
      try {
        return await navigator.mediaDevices.getUserMedia({
          audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
          video: { width: { ideal: 1280 }, height: { ideal: 720 }, facingMode: "user" },
        });
      } catch (_videoErr) {
        Toast.warning("未检测到摄像头或无摄像头权限，将仅开启麦克风参与通话");
        return await navigator.mediaDevices.getUserMedia({
          audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
          video: false,
        });
      }
    }
    return await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      video: false,
    });
  }

  private resolvePeerInfo(peerUid: string, fallbackName?: string, fallbackAvatar?: string): { name: string; avatar: string } {
    const ch = new Channel(peerUid, ChannelTypePerson);
    const info = WKSDK.shared().channelManager.getChannelInfo(ch);
    const name = info?.orgData?.remark || info?.title || fallbackName || peerUid;
    let avatar = fallbackAvatar || "";
    try {
      avatar = WKApp.shared.avatarChannel(ch) || avatar;
    } catch (_e) {}
    return { name, avatar };
  }

  public async startCall(ctx: ConversationContext, callType: EnpuCallType) {
    this.ensureConnected();
    if (this.state.status !== "idle" || this.acquiringMedia) {
      Toast.warning("当前正在通话中");
      return;
    }
    const ch = ctx.channel();
    if (!ch) {
      return;
    }
    if (ch.channelType === 2) {
      await this.startGroupCall(ctx, callType);
      return;
    }
    if (ch.channelType !== ChannelTypePerson) {
      Toast.info("当前会话暂不支持音视频通话");
      return;
    }
    if (ch.channelID === WKApp.loginInfo?.uid) {
      Toast.info("不能给自己拨打电话");
      return;
    }
    if (!this.ws || this.ws.readyState !== WebSocket.OPEN) {
      Toast.error("通话信令正在重连，请稍后再试");
      this.ensureConnected();
      return;
    }

    const peer = this.resolvePeerInfo(ch.channelID);
    const callId = makeCallId();
    this.callCtx = ctx;
    this.summarySentForCall = "";

    let localStream: MediaStream;
    this.acquiringMedia = true;
    try {
      localStream = await this.acquireLocalMedia(callType);
    } catch (err: any) {
      Toast.error(err?.message || "无法获取麦克风或摄像头权限");
      return;
    } finally {
      this.acquiringMedia = false;
    }

    if (this.state.status !== "idle") {
      this.stopStream(localStream);
      return;
    }

    this.setState({
      ...INITIAL_STATE,
      status: "calling",
      callId,
      callType,
      isCaller: true,
      peerUid: ch.channelID,
      peerName: peer.name,
      peerAvatar: peer.avatar,
      localStream,
    });

    this.ringtone.start(false);
    const ok = this.sendSignal({
      type: "call.invite",
      callId,
      to: ch.channelID,
      callType,
      callerName: WKApp.loginInfo?.name || WKApp.loginInfo?.uid || "同事",
      callerAvatar: "",
    });
    if (!ok) {
      Toast.error("呼叫发送失败，请检查网络连接");
      this.cleanupCall(false);
    }
  }

  public async acceptCall() {
    if (this.state.status !== "incoming" || this.acquiringMedia) return;
    this.ringtone.stop();
    const { callId, callType, peerUid } = this.state;

    let localStream: MediaStream;
    this.acquiringMedia = true;
    try {
      localStream = await this.acquireLocalMedia(callType);
    } catch (err: any) {
      Toast.error(err?.message || "无法获取麦克风或摄像头权限");
      if (this.state.status === "incoming" && this.state.callId === callId) {
        this.rejectCall("media_denied");
      }
      return;
    } finally {
      this.acquiringMedia = false;
    }

    if (this.state.status !== "incoming" || this.state.callId !== callId) {
      this.stopStream(localStream);
      return;
    }

    this.setState({ status: "connecting", localStream, errorText: "" });
    try {
      await this.setupPeerConnection(localStream, callId);
      if (this.state.callId !== callId || !this.pc) return;
      this.sendSignal({ type: "call.accept", callId, to: peerUid });
    } catch (err: any) {
      if (this.state.callId !== callId) return;
      Toast.error(err?.message || "建立通话连接失败");
      this.hangup("setup_failed");
    }
  }

  public rejectCall(reason = "rejected") {
    if (this.state.status !== "incoming") return;
    this.ringtone.stop();
    this.sendSignal({
      type: "call.reject",
      callId: this.state.callId,
      to: this.state.peerUid,
      reason,
    });
    this.cleanupCall(false);
  }

  public hangup(reason = "hangup") {
    const { status, callId, peerUid, isCaller, callType, elapsedSec } = this.state;
    if (status === "idle") return;
    this.ringtone.stop();

    if (status === "calling" && isCaller) {
      this.sendSignal({ type: "call.cancel", callId, to: peerUid });
      this.sendCallerSummary(callId, peerUid, callType, "已取消");
    } else if (status === "incoming") {
      this.sendSignal({ type: "call.reject", callId, to: peerUid, reason });
    } else {
      this.sendSignal({ type: "call.hangup", callId, to: peerUid, reason });
      if (isCaller) {
        const label = elapsedSec > 0 ? `通话时长 ${formatDuration(elapsedSec)}` : "已结束";
        this.sendCallerSummary(callId, peerUid, callType, label);
      }
    }
    this.cleanupCall(false);
  }

  public toggleMute() {
    const stream = this.state.localStream;
    const nextMuted = !this.state.muted;
    if (stream) {
      stream.getAudioTracks().forEach((t) => {
        t.enabled = !nextMuted;
      });
    }
    this.setState({ muted: nextMuted });
  }

  public toggleCamera() {
    const stream = this.state.localStream;
    const videoTracks = stream ? stream.getVideoTracks() : [];
    if (videoTracks.length === 0) {
      Toast.info("当前未启用本地摄像头");
      return;
    }
    const nextOff = !this.state.cameraOff;
    videoTracks.forEach((t) => {
      t.enabled = !nextOff;
    });
    this.setState({ cameraOff: nextOff });
  }

  private async setupPeerConnection(localStream: MediaStream, expectedCallId: string) {
    this.closePeerConnection();
    this.pendingCandidates = [];
    const iceServers = await this.fetchIceServers();
    if (this.state.callId !== expectedCallId || this.state.status === "idle") {
      return;
    }
    const pc = new RTCPeerConnection({ iceServers });
    this.pc = pc;

    localStream.getTracks().forEach((track) => {
      pc.addTrack(track, localStream);
    });

    const remoteStream = new MediaStream();
    pc.ontrack = (ev) => {
      if (this.pc !== pc || this.state.callId !== expectedCallId) return;
      if (ev.streams && ev.streams[0]) {
        ev.streams[0].getTracks().forEach((t) => {
          if (!remoteStream.getTracks().some((x) => x.id === t.id)) {
            remoteStream.addTrack(t);
          }
        });
      } else if (ev.track) {
        if (!remoteStream.getTracks().some((x) => x.id === ev.track.id)) {
          remoteStream.addTrack(ev.track);
        }
      }
      this.setState({
        remoteStream,
        remoteTrackVersion: this.state.remoteTrackVersion + 1,
      });
      this.markConnected();
    };

    pc.onicecandidate = (ev) => {
      if (this.pc !== pc || this.state.callId !== expectedCallId) return;
      if (ev.candidate && this.state.status !== "idle") {
        this.sendSignal({
          type: "call.ice",
          callId: this.state.callId,
          to: this.state.peerUid,
          candidate: {
            candidate: ev.candidate.candidate,
            sdpMid: ev.candidate.sdpMid,
            sdpMLineIndex: ev.candidate.sdpMLineIndex,
          },
        });
      }
    };

    pc.oniceconnectionstatechange = () => {
      if (this.pc !== pc || this.state.callId !== expectedCallId) return;
      const s = pc.iceConnectionState;
      if (s === "connected" || s === "completed") {
        if (this.state.errorText) {
          this.setState({ errorText: "" });
        }
        this.markConnected();
      } else if (s === "failed") {
        this.setState({ errorText: "媒体连接失败，请检查网络或防火墙端口" });
      }
    };
  }

  private markConnected() {
    if (this.state.status === "connected") return;
    this.ringtone.stop();
    this.setState({ status: "connected", errorText: "" });
    if (this.durationTimer === null) {
      this.durationTimer = window.setInterval(() => {
        this.setState({ elapsedSec: this.state.elapsedSec + 1 });
      }, 1000);
    }
  }

  private async flushPendingCandidates() {
    if (!this.pc || !this.pc.remoteDescription) return;
    const queue = this.pendingCandidates.splice(0, this.pendingCandidates.length);
    for (const cand of queue) {
      try {
        await this.pc.addIceCandidate(new RTCIceCandidate(cand));
      } catch (_e) {}
    }
  }

  private async handleSignal(msg: any) {
    const type = String(msg.type || "");
    const callId = String(msg.callId || "");

    if (type === "hello" || type === "pong") {
      return;
    }

    // 处理多人房间信令事件
    if (type === "room.invite") {
      const roomId = String(msg.roomId || "");
      const channelId = String(msg.channelId || "");
      if (!roomId) return;
      if (this.state.status !== "idle" || this.groupState.activeRoom) {
        return;
      }
      const callType: EnpuCallType = msg.callType === "video" ? "video" : "audio";
      const groupName = String(msg.groupName || "群聊通话");
      const fromName = String(msg.fromName || msg.from || "同事");
      this.setGroupState({
        incomingInvite: {
          roomId,
          channelId,
          groupName,
          callType,
          fromUid: String(msg.from || ""),
          fromName,
          participantCount: Number(msg.participantCount || 1),
        },
      });
      this.ringtone.start(true);
      this.notifyIncoming(`${fromName} (${groupName})`, callType);
      return;
    }

    if (type === "room.handled" || type === "room.cancel" || type === "room.timeout") {
      const roomId = String(msg.roomId || "");
      if (this.groupState.incomingInvite && (!roomId || this.groupState.incomingInvite.roomId === roomId)) {
        this.ringtone.stop();
        this.setGroupState({ incomingInvite: null });
      }
      return;
    }

    if (type === "room.state") {
      const channelId = String(msg.channelId || "");
      if (channelId && channelId === this.groupState.watchedChannelId) {
        this.setGroupState({
          activeBannerRoom: msg.active && msg.room ? (msg.room as EnpuGroupRoomInfo) : null,
        });
      }
      if (this.groupState.activeRoom && msg.roomId === this.groupState.activeRoom.roomId && msg.room) {
        this.setGroupState({
          activeRoom: {
            ...this.groupState.activeRoom,
            participantCount: Number(msg.room.participantCount || this.groupState.activeRoom.participantCount),
          },
        });
      }
      return;
    }

    if (type === "room.ended") {
      const roomId = String(msg.roomId || "");
      const channelId = String(msg.channelId || "");
      if (this.groupState.incomingInvite?.roomId === roomId) {
        this.ringtone.stop();
        this.setGroupState({ incomingInvite: null });
      }
      if (channelId && channelId === this.groupState.watchedChannelId) {
        this.setGroupState({ activeBannerRoom: null });
      }
      return;
    }

    if (type === "call.invite") {
      if (this.state.status !== "idle" || this.groupState.activeRoom) {
        this.sendSignal({ type: "call.reject", callId, to: msg.from, reason: "busy" });
        return;
      }
      const peerUid = String(msg.from || "");
      const callType: EnpuCallType = msg.callType === "video" ? "video" : "audio";
      const peer = this.resolvePeerInfo(peerUid, msg.fromName, msg.fromAvatar);
      this.callCtx = null;
      this.summarySentForCall = "";
      this.setState({
        ...INITIAL_STATE,
        status: "incoming",
        callId,
        callType,
        isCaller: false,
        peerUid,
        peerName: peer.name,
        peerAvatar: peer.avatar,
      });
      this.ringtone.start(true);
      this.notifyIncoming(peer.name, callType);
      return;
    }

    if (!this.state.callId || (callId && callId !== this.state.callId)) {
      return;
    }

    if (type === "call.ringing") {
      return;
    }

    if (type === "call.offline") {
      Toast.info("对方当前不在线");
      if (this.state.isCaller) {
        this.sendCallerSummary(this.state.callId, this.state.peerUid, this.state.callType, "对方暂不在线");
      }
      this.cleanupCall(false);
      return;
    }

    if (type === "call.busy") {
      Toast.info("对方正在通话中");
      if (this.state.isCaller) {
        this.sendCallerSummary(this.state.callId, this.state.peerUid, this.state.callType, "对方忙线中");
      }
      this.cleanupCall(false);
      return;
    }

    if (type === "call.timeout") {
      Toast.info("对方无人接听");
      if (this.state.isCaller) {
        this.sendCallerSummary(this.state.callId, this.state.peerUid, this.state.callType, "无人接听");
      }
      this.cleanupCall(false);
      return;
    }

    if (type === "call.reject") {
      Toast.info("对方已拒绝通话");
      if (this.state.isCaller) {
        this.sendCallerSummary(this.state.callId, this.state.peerUid, this.state.callType, "对方已拒绝");
      }
      this.cleanupCall(false);
      return;
    }

    if (type === "call.cancel") {
      Toast.info("对方已取消呼叫");
      this.cleanupCall(false);
      return;
    }

    if (type === "call.handled") {
      this.cleanupCall(false);
      return;
    }

    if (type === "call.hangup") {
      if (this.state.isCaller) {
        const label = this.state.elapsedSec > 0 ? `通话时长 ${formatDuration(this.state.elapsedSec)}` : "已挂断";
        this.sendCallerSummary(this.state.callId, this.state.peerUid, this.state.callType, label);
      }
      Toast.info("通话已结束");
      this.cleanupCall(false);
      return;
    }

    if (type === "call.accept" && this.state.isCaller) {
      const activeCallId = this.state.callId;
      const peerUid = this.state.peerUid;
      this.ringtone.stop();
      this.setState({ status: "connecting", errorText: "" });
      try {
        let stream = this.state.localStream;
        if (!stream) {
          stream = await this.acquireLocalMedia(this.state.callType);
          if (this.state.callId !== activeCallId) {
            this.stopStream(stream);
            return;
          }
          this.setState({ localStream: stream });
        }
        await this.setupPeerConnection(stream, activeCallId);
        if (!this.pc || this.state.callId !== activeCallId) return;
        const offer = await this.pc.createOffer();
        if (!this.pc || this.state.callId !== activeCallId) return;
        await this.pc.setLocalDescription(offer);
        if (this.state.callId !== activeCallId) return;
        this.sendSignal({
          type: "call.offer",
          callId: activeCallId,
          to: peerUid,
          sdp: { type: offer.type, sdp: offer.sdp },
        });
      } catch (err: any) {
        if (this.state.callId !== activeCallId) return;
        Toast.error(err?.message || "创建通话协商失败");
        this.hangup("offer_failed");
      }
      return;
    }

    if (type === "call.offer") {
      const activeCallId = this.state.callId;
      const peerUid = this.state.peerUid;
      try {
        if (!this.pc) {
          let stream = this.state.localStream;
          if (!stream) {
            stream = await this.acquireLocalMedia(this.state.callType);
            if (this.state.callId !== activeCallId) {
              this.stopStream(stream);
              return;
            }
            this.setState({ localStream: stream });
          }
          await this.setupPeerConnection(stream, activeCallId);
        }
        if (!this.pc || !msg.sdp || this.state.callId !== activeCallId) return;
        await this.pc.setRemoteDescription(new RTCSessionDescription(msg.sdp));
        if (!this.pc || this.state.callId !== activeCallId) return;
        await this.flushPendingCandidates();
        if (!this.pc || this.state.callId !== activeCallId) return;
        const answer = await this.pc.createAnswer();
        if (!this.pc || this.state.callId !== activeCallId) return;
        await this.pc.setLocalDescription(answer);
        if (this.state.callId !== activeCallId) return;
        this.sendSignal({
          type: "call.answer",
          callId: activeCallId,
          to: peerUid,
          sdp: { type: answer.type, sdp: answer.sdp },
        });
      } catch (err: any) {
        if (this.state.callId !== activeCallId) return;
        Toast.error(err?.message || "应答通话协商失败");
        this.hangup("answer_failed");
      }
      return;
    }

    if (type === "call.answer") {
      try {
        if (!this.pc || !msg.sdp) return;
        await this.pc.setRemoteDescription(new RTCSessionDescription(msg.sdp));
        await this.flushPendingCandidates();
      } catch (_e) {}
      return;
    }

    if (type === "call.ice" && msg.candidate) {
      const cand: RTCIceCandidateInit = {
        candidate: msg.candidate.candidate,
        sdpMid: msg.candidate.sdpMid,
        sdpMLineIndex: msg.candidate.sdpMLineIndex,
      };
      if (this.pc && this.pc.remoteDescription) {
        try {
          await this.pc.addIceCandidate(new RTCIceCandidate(cand));
        } catch (_e) {}
      } else {
        this.pendingCandidates.push(cand);
      }
    }
  }

  private notifyIncoming(peerName: string, callType: EnpuCallType) {
    const title = callType === "video" ? "视频通话来电" : "语音通话来电";
    const body = `${peerName} 邀请您进行${callType === "video" ? "视频" : "语音"}通话`;
    // 桌面端 Electron 强提醒：立刻触发任务栏闪烁、系统托盘闪烁与原生来电横幅（点击自动从托盘唤起窗口）
    try {
      const win: any = window;
      if (win.__POWERED_ELECTRON__) {
        win.ipc?.send?.("enpu-attention-notify", { kind: "call", urgent: true });
        if (win.electronNotification && typeof win.electronNotification.show === "function") {
          win.electronNotification
            .show({
              title,
              body,
              tag: "enpu-rtc-incoming-call",
              silent: false,
              urgency: "critical",
              timeoutType: "never",
            })
            .catch(() => {});
          return;
        }
      }
    } catch (_e) {}
    try {
      if (typeof Notification !== "undefined" && Notification.permission === "granted") {
        const n = new Notification(title, { body });
        n.onclick = () => {
          window.focus();
          n.close();
        };
      }
    } catch (_e) {}
  }

  private sendCallerSummary(callId: string, peerUid: string, callType: EnpuCallType, detail: string) {
    if (!peerUid || this.summarySentForCall === callId) return;
    this.summarySentForCall = callId;
    const prefix = callType === "video" ? "[视频通话]" : "[语音通话]";
    const msg = new MessageText(`${prefix} ${detail}`);
    const ch = new Channel(peerUid, ChannelTypePerson);
    try {
      if (this.callCtx) {
        this.callCtx.sendMessage(msg, ch).catch(() => {});
      } else {
        WKSDK.shared().chatManager.send(msg, ch).catch(() => {});
      }
    } catch (_e) {}
  }

  private closePeerConnection() {
    if (this.pc) {
      try {
        this.pc.ontrack = null;
        this.pc.onicecandidate = null;
        this.pc.oniceconnectionstatechange = null;
        this.pc.close();
      } catch (_e) {}
      this.pc = null;
    }
    this.pendingCandidates = [];
  }

  private stopStream(stream: MediaStream | null) {
    if (!stream) return;
    stream.getTracks().forEach((t) => {
      try {
        t.stop();
      } catch (_e) {}
    });
  }

  private cleanupCall(_keepError: boolean) {
    this.ringtone.stop();
    if (this.durationTimer !== null) {
      window.clearInterval(this.durationTimer);
      this.durationTimer = null;
    }
    this.stopStream(this.state.localStream);
    this.stopStream(this.state.remoteStream);
    this.closePeerConnection();
    this.callCtx = null;
    this.setState({ ...INITIAL_STATE });
  }
}

export const EnpuVoiceToolbarButton: React.FC<{ ctx: ConversationContext }> = ({ ctx }) => {
  const ch = ctx.channel();
  const isGroup = ch?.channelType === 2;
  const [groupSupported, setGroupSupported] = useState<boolean>(() => EnpuRtcManager.shared.getGroupState().groupCallSupported);
  useEffect(() => {
    if (!isGroup) return;
    return EnpuRtcManager.shared.subscribeGroup((gs) => {
      setGroupSupported(gs.groupCallSupported);
    });
  }, [isGroup]);
  useEffect(() => {
    if (isGroup && groupSupported && ch?.channelID) {
      EnpuRtcManager.shared.watchGroupChannel(ch.channelID);
    }
  }, [isGroup, groupSupported, ch?.channelID]);
  if (isGroup && !groupSupported) {
    return null;
  }
  return (
    <div
      className="enpu-rtc-toolbar-btn"
      title={isGroup ? "发起群语音通话" : "语音通话"}
      onClick={() => EnpuRtcManager.shared.startCall(ctx, "audio")}
    >
      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
        <path d="M22 16.92v3a2 2 0 0 1-2.18 2 19.79 19.79 0 0 1-8.63-3.07 19.5 19.5 0 0 1-6-6 19.79 19.79 0 0 1-3.07-8.67A2 2 0 0 1 4.11 2h3a2 2 0 0 1 2 1.72 12.84 12.84 0 0 0 .7 2.81 2 2 0 0 1-.45 2.11L8.09 9.91a16 16 0 0 0 6 6l1.27-1.27a2 2 0 0 1 2.11-.45 12.84 12.84 0 0 0 2.81.7A2 2 0 0 1 22 16.92z" />
      </svg>
    </div>
  );
};

export const EnpuVideoToolbarButton: React.FC<{ ctx: ConversationContext }> = ({ ctx }) => {
  const ch = ctx.channel();
  const isGroup = ch?.channelType === 2;
  const [groupSupported, setGroupSupported] = useState<boolean>(() => EnpuRtcManager.shared.getGroupState().groupCallSupported);
  useEffect(() => {
    if (!isGroup) return;
    return EnpuRtcManager.shared.subscribeGroup((gs) => {
      setGroupSupported(gs.groupCallSupported);
    });
  }, [isGroup]);
  if (isGroup && !groupSupported) {
    return null;
  }
  return (
    <div
      className="enpu-rtc-toolbar-btn"
      title={isGroup ? "发起群视频通话" : "视频通话"}
      onClick={() => EnpuRtcManager.shared.startCall(ctx, "video")}
    >
      <svg width="21" height="21" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
        <polygon points="23 7 16 12 23 17 23 7" />
        <rect x="1" y="5" width="15" height="14" rx="2" ry="2" />
      </svg>
    </div>
  );
};

const EnpuGroupOverlay: React.FC = () => {
  const [gState, setGState] = useState<EnpuGroupUiState>(() => EnpuRtcManager.shared.getGroupState());
  const [keyword, setKeyword] = useState("");
  const [selectedUids, setSelectedUids] = useState<string[]>([]);

  useEffect(() => {
    return EnpuRtcManager.shared.subscribeGroup(setGState);
  }, []);

  useEffect(() => {
    if (gState.pickerOpen) {
      setKeyword("");
      const onlineUids = gState.pickerMembers.filter((m) => m.online && !m.inRoom).map((m) => m.uid);
      setSelectedUids(onlineUids.slice(0, 12));
    }
  }, [gState.pickerOpen, gState.pickerMembers]);

  const filteredMembers = gState.pickerMembers.filter((m) => {
    if (!keyword.trim()) return true;
    const kw = keyword.trim().toLowerCase();
    return m.name.toLowerCase().includes(kw) || m.uid.toLowerCase().includes(kw);
  });

  const toggleSelect = (uid: string) => {
    setSelectedUids((prev) => (prev.includes(uid) ? prev.filter((x) => x !== uid) : [...prev, uid]));
  };

  const toggleSelectAll = () => {
    const selectable = filteredMembers.filter((m) => !m.inRoom).map((m) => m.uid);
    if (selectedUids.length >= selectable.length && selectable.length > 0) {
      setSelectedUids([]);
    } else {
      setSelectedUids(selectable.slice(0, 24));
    }
  };

  return (
    <>
      {/* 1. 群聊顶部「正在通话中 · 点击加入」横幅 */}
      {gState.activeBannerRoom && !gState.activeRoom && (
        <div className="enpu-group-active-banner">
          <span>
            🔊 {gState.activeBannerRoom.groupName} · 群
            {gState.activeBannerRoom.callType === "video" ? "视频" : "语音"}通话进行中（
            {gState.activeBannerRoom.participantCount}人）
          </span>
          <button
            className="enpu-group-banner-join"
            onClick={() =>
              EnpuRtcManager.shared.openGroupRoom(
                gState.activeBannerRoom!.roomId,
                gState.activeBannerRoom!.channelId,
                gState.activeBannerRoom!.groupName,
                gState.activeBannerRoom!.callType,
                gState.activeBannerRoom!.participantCount
              )
            }
          >
            立即加入
          </button>
        </div>
      )}

      {/* 2. 发起群通话选人弹窗 */}
      {gState.pickerOpen && (
        <div className="enpu-rtc-backdrop" onClick={() => EnpuRtcManager.shared.closeGroupPicker()}>
          <div className="enpu-group-picker-modal" onClick={(e) => e.stopPropagation()}>
            <div className="enpu-group-picker-header">
              <div>
                <div className="enpu-group-picker-title">
                  发起群{gState.pickerCallType === "video" ? "视频" : "语音"}通话
                </div>
                <div className="enpu-group-picker-sub">
                  {gState.pickerGroupName} · 已选 {selectedUids.length} 位同事
                </div>
              </div>
              <button className="enpu-group-btn-cancel" onClick={() => EnpuRtcManager.shared.closeGroupPicker()}>
                关闭
              </button>
            </div>

            <div className="enpu-group-picker-search-bar">
              <input
                className="enpu-group-picker-input"
                placeholder="搜索群成员姓名..."
                value={keyword}
                onChange={(e) => setKeyword(e.target.value)}
              />
              <button className="enpu-group-picker-all-btn" onClick={toggleSelectAll}>
                全选/取消
              </button>
            </div>

            <div className="enpu-group-picker-list">
              {gState.pickerLoading ? (
                <div style={{ padding: 28, textAlign: "center", color: "#64748B", fontSize: 13 }}>
                  正在加载群成员...
                </div>
              ) : filteredMembers.length === 0 ? (
                <div style={{ padding: 28, textAlign: "center", color: "#64748B", fontSize: 13 }}>
                  暂无其他群成员（可直接点击下方开启房间等待同事加入）
                </div>
              ) : (
                filteredMembers.map((m) => {
                  const checked = selectedUids.includes(m.uid);
                  return (
                    <div
                      key={m.uid}
                      className={`enpu-group-member-item ${checked ? "selected" : ""}`}
                      onClick={() => !m.inRoom && toggleSelect(m.uid)}
                    >
                      <div className="enpu-group-member-left">
                        <div className="enpu-group-member-avatar">{(m.name || "同").slice(0, 1)}</div>
                        <div>
                          <div className="enpu-group-member-name">{m.name}</div>
                          <div className="enpu-group-member-status">
                            <span className={m.online ? "enpu-group-online-dot" : "enpu-group-offline-dot"} />
                            <span>{m.inRoom ? "已在通话中" : m.online ? "在线" : "离线"}</span>
                          </div>
                        </div>
                      </div>
                      <input
                        type="checkbox"
                        checked={checked || m.inRoom}
                        disabled={m.inRoom}
                        readOnly
                        style={{ width: 17, height: 17, accentColor: "#4A90E2" }}
                      />
                    </div>
                  );
                })
              )}
            </div>

            <div className="enpu-group-picker-footer">
              <button className="enpu-group-btn-cancel" onClick={() => EnpuRtcManager.shared.closeGroupPicker()}>
                取消
              </button>
              <button
                className="enpu-group-btn-confirm"
                onClick={() => EnpuRtcManager.shared.confirmCreateGroupRoom(selectedUids)}
              >
                发起{gState.pickerCallType === "video" ? "群视频" : "群语音"} ({selectedUids.length})
              </button>
            </div>
          </div>
        </div>
      )}

      {/* 3. 收到多人通话邀请振铃弹窗 */}
      {gState.incomingInvite && (
        <div className="enpu-rtc-backdrop">
          <div className="enpu-rtc-modal">
            <div className="enpu-rtc-header">
              <div className="enpu-rtc-badge">
                <span className="enpu-rtc-dot" />
                <span>恩普群{gState.incomingInvite.callType === "video" ? "视频" : "语音"}通话邀请</span>
              </div>
            </div>
            <div className="enpu-rtc-center">
              <div className="enpu-rtc-avatar-wrap">
                <div className="enpu-rtc-avatar">{(gState.incomingInvite.groupName || "群").slice(0, 1)}</div>
              </div>
              <div className="enpu-rtc-name">{gState.incomingInvite.groupName}</div>
              <div className="enpu-rtc-status">
                {gState.incomingInvite.fromName} 邀请您加入多人
                {gState.incomingInvite.callType === "video" ? "视频" : "语音"}通话（当前{" "}
                {gState.incomingInvite.participantCount} 人）
              </div>
            </div>
            <div className="enpu-rtc-controls">
              <div className="enpu-rtc-btn-group">
                <button className="enpu-rtc-btn hangup" onClick={() => EnpuRtcManager.shared.rejectGroupInvite()}>
                  <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2">
                    <path d="M18 6L6 18M6 6l12 12" />
                  </svg>
                </button>
                <span className="enpu-rtc-btn-label">暂不加入</span>
              </div>
              <div className="enpu-rtc-btn-group">
                <button className="enpu-rtc-btn accept" onClick={() => EnpuRtcManager.shared.acceptGroupInvite()}>
                  <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2">
                    <path d="M22 16.92v3a2 2 0 0 1-2.18 2 19.79 19.79 0 0 1-8.63-3.07 19.5 19.5 0 0 1-6-6 19.79 19.79 0 0 1-3.07-8.67A2 2 0 0 1 4.11 2h3a2 2 0 0 1 2 1.72 12.84 12.84 0 0 0 .7 2.81 2 2 0 0 1-.45 2.11L8.09 9.91a16 16 0 0 0 6 6l1.27-1.27a2 2 0 0 1 2.11-.45 12.84 12.84 0 0 0 2.81.7A2 2 0 0 1 22 16.92z" />
                  </svg>
                </button>
                <span className="enpu-rtc-btn-label">接听加入</span>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* 4. 多人会议室嵌入式 iframe 容器（支持最小化为胶囊且不断流） */}
      {gState.activeRoom && (
        <div className={`enpu-group-room-backdrop ${gState.activeRoom.minimized ? "minimized" : ""}`}>
          <div className="enpu-group-room-shell">
            <iframe
              className="enpu-group-room-iframe"
              src={gState.activeRoom.iframeUrl}
              allow="camera *; microphone *; display-capture *; autoplay *; fullscreen *"
              allowFullScreen
              title="恩普多人音视频会议室"
            />
          </div>
          {gState.activeRoom.minimized && (
            <div
              className="enpu-group-mini-pill"
              onClick={() => EnpuRtcManager.shared.restoreGroupRoom()}
              title="点击展开多人会议窗口"
            >
              <span className="enpu-rtc-dot" />
              <span>
                {gState.activeRoom.groupName} · {gState.activeRoom.participantCount}人通话中（点击展开）
              </span>
            </div>
          )}
        </div>
      )}
    </>
  );
};

const EnpuRtcOverlay: React.FC = () => {
  const [call, setCall] = useState<EnpuCallState>(() => EnpuRtcManager.shared.getState());
  const localVideoRef = useRef<HTMLVideoElement | null>(null);
  const remoteVideoRef = useRef<HTMLVideoElement | null>(null);
  const remoteAudioRef = useRef<HTMLAudioElement | null>(null);

  useEffect(() => {
    return EnpuRtcManager.shared.subscribe(setCall);
  }, []);

  useEffect(() => {
    const el = localVideoRef.current;
    if (!el) return;
    if (call.localStream && !call.cameraOff) {
      if (el.srcObject !== call.localStream) {
        el.srcObject = call.localStream;
      }
      el.muted = true;
      el.play().catch(() => {});
    } else {
      el.srcObject = null;
    }
  }, [call.localStream, call.status, call.callType, call.cameraOff]);

  useEffect(() => {
    const videoEl = remoteVideoRef.current;
    const audioEl = remoteAudioRef.current;
    if (call.remoteStream) {
      if (call.callType === "video" && videoEl) {
        if (videoEl.srcObject !== call.remoteStream) {
          videoEl.srcObject = call.remoteStream;
        }
        videoEl.muted = true;
        videoEl.play().catch(() => {});
      }
      if (audioEl) {
        if (audioEl.srcObject !== call.remoteStream) {
          audioEl.srcObject = call.remoteStream;
        }
        audioEl.play().catch(() => {});
      }
    } else {
      if (videoEl) {
        videoEl.srcObject = null;
      }
      if (audioEl) {
        audioEl.srcObject = null;
      }
    }
  }, [call.remoteStream, call.remoteTrackVersion, call.status, call.callType]);

  if (call.status === "idle") {
    return <EnpuGroupOverlay />;
  }

  const isVideo = call.callType === "video";
  const isVideoActive = isVideo && (call.status === "connected" || call.status === "connecting" || call.status === "calling");
  const hasLocalVideo = Boolean(call.localStream && call.localStream.getVideoTracks().length > 0);

  let statusText = "";
  if (call.status === "calling") {
    statusText = isVideo ? "正在等待对方接受视频邀请..." : "正在等待对方接听...";
  } else if (call.status === "incoming") {
    statusText = isVideo ? "邀请您进行视频通话" : "邀请您进行语音通话";
  } else if (call.status === "connecting") {
    statusText = "正在建立加密音视频连接...";
  } else if (call.status === "connected") {
    statusText = formatDuration(call.elapsedSec);
  }

  return (
    <div className="enpu-rtc-backdrop">
      <div className={`enpu-rtc-modal ${isVideoActive ? "video-active" : ""}`}>
        {isVideoActive && (
          <video ref={remoteVideoRef} className="enpu-rtc-remote-video" autoPlay playsInline muted />
        )}
        <audio ref={remoteAudioRef} autoPlay />
        {isVideo && hasLocalVideo && !call.cameraOff && (
          <video ref={localVideoRef} className="enpu-rtc-local-video" autoPlay playsInline muted />
        )}

        <div className="enpu-rtc-header">
          <div className="enpu-rtc-badge">
            <span className="enpu-rtc-dot" />
            <span>{isVideo ? "恩普加密视频通话" : "恩普加密语音通话"}</span>
          </div>
        </div>

        <div className="enpu-rtc-center">
          {!isVideoActive && (
            <div className="enpu-rtc-avatar-wrap">
              {call.peerAvatar ? (
                <img className="enpu-rtc-avatar" src={call.peerAvatar} alt={call.peerName} />
              ) : (
                <div className="enpu-rtc-avatar">{(call.peerName || "同").slice(0, 1)}</div>
              )}
            </div>
          )}
          <div className="enpu-rtc-name">{call.peerName}</div>
          <div className="enpu-rtc-status">{statusText}</div>
          {call.errorText && <div className="enpu-rtc-error">{call.errorText}</div>}
        </div>

        <div className="enpu-rtc-controls">
          {call.status === "incoming" ? (
            <>
              <div className="enpu-rtc-btn-group">
                <button className="enpu-rtc-btn hangup" onClick={() => EnpuRtcManager.shared.rejectCall()}>
                  <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2">
                    <path d="M18 6L6 18M6 6l12 12" />
                  </svg>
                </button>
                <span className="enpu-rtc-btn-label">拒绝</span>
              </div>
              <div className="enpu-rtc-btn-group">
                <button className="enpu-rtc-btn accept" onClick={() => EnpuRtcManager.shared.acceptCall()}>
                  <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2">
                    <path d="M22 16.92v3a2 2 0 0 1-2.18 2 19.79 19.79 0 0 1-8.63-3.07 19.5 19.5 0 0 1-6-6 19.79 19.79 0 0 1-3.07-8.67A2 2 0 0 1 4.11 2h3a2 2 0 0 1 2 1.72 12.84 12.84 0 0 0 .7 2.81 2 2 0 0 1-.45 2.11L8.09 9.91a16 16 0 0 0 6 6l1.27-1.27a2 2 0 0 1 2.11-.45 12.84 12.84 0 0 0 2.81.7A2 2 0 0 1 22 16.92z" />
                  </svg>
                </button>
                <span className="enpu-rtc-btn-label">接听</span>
              </div>
            </>
          ) : (
            <>
              <div className="enpu-rtc-btn-group">
                <button
                  className={`enpu-rtc-btn ${call.muted ? "active" : ""}`}
                  onClick={() => EnpuRtcManager.shared.toggleMute()}
                >
                  <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                    <path d="M12 1a3 3 0 0 0-3 3v8a3 3 0 0 0 6 0V4a3 3 0 0 0-3-3z" />
                    <path d="M19 10v2a7 7 0 0 1-14 0v-2" />
                    <line x1="12" y1="19" x2="12" y2="23" />
                    {call.muted && <line x1="2" y1="2" x2="22" y2="22" />}
                  </svg>
                </button>
                <span className="enpu-rtc-btn-label">{call.muted ? "取消静音" : "静音"}</span>
              </div>

              {isVideo && (
                <div className="enpu-rtc-btn-group">
                  <button
                    className={`enpu-rtc-btn ${call.cameraOff ? "active" : ""}`}
                    onClick={() => EnpuRtcManager.shared.toggleCamera()}
                  >
                    <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2">
                      <polygon points="23 7 16 12 23 17 23 7" />
                      <rect x="1" y="5" width="15" height="14" rx="2" ry="2" />
                      {call.cameraOff && <line x1="2" y1="2" x2="22" y2="22" />}
                    </svg>
                  </button>
                  <span className="enpu-rtc-btn-label">{call.cameraOff ? "开启镜头" : "关闭镜头"}</span>
                </div>
              )}

              <div className="enpu-rtc-btn-group">
                <button className="enpu-rtc-btn hangup" onClick={() => EnpuRtcManager.shared.hangup()}>
                  <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2">
                    <path d="M18 6L6 18M6 6l12 12" />
                  </svg>
                </button>
                <span className="enpu-rtc-btn-label">{call.status === "calling" ? "取消" : "挂断"}</span>
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
};
