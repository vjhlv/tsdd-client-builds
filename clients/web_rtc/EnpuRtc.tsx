import React, { useEffect, useRef, useState } from "react";
import ReactDOM from "react-dom";
import { Channel, ChannelTypePerson, MessageText, WKSDK } from "wukongimjssdk";
import { Toast } from "@douyinfe/semi-ui";
import WKApp from "../App";
import ConversationContext from "../Components/Conversation/context";
import "./index.css";

export type EnpuCallType = "audio" | "video";
export type EnpuCallStatus = "idle" | "calling" | "incoming" | "connecting" | "connected";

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
    this.ensureConnected();
    this.watchTimer = window.setInterval(() => {
      this.ensureConnected();
    }, 3000);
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
    if (!ch || ch.channelType !== ChannelTypePerson) {
      Toast.info("当前仅支持单聊语音/视频通话");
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

    if (type === "call.invite") {
      if (this.state.status !== "idle") {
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
    try {
      if (typeof Notification !== "undefined" && Notification.permission === "granted") {
        const title = callType === "video" ? "视频通话来电" : "语音通话来电";
        const n = new Notification(title, {
          body: `${peerName} 邀请您进行${callType === "video" ? "视频" : "语音"}通话`,
        });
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
  return (
    <div
      className="enpu-rtc-toolbar-btn"
      title="语音通话"
      onClick={() => EnpuRtcManager.shared.startCall(ctx, "audio")}
    >
      <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
        <path d="M22 16.92v3a2 2 0 0 1-2.18 2 19.79 19.79 0 0 1-8.63-3.07 19.5 19.5 0 0 1-6-6 19.79 19.79 0 0 1-3.07-8.67A2 2 0 0 1 4.11 2h3a2 2 0 0 1 2 1.72 12.84 12.84 0 0 0 .7 2.81 2 2 0 0 1-.45 2.11L8.09 9.91a16 16 0 0 0 6 6l1.27-1.27a2 2 0 0 1 2.11-.45 12.84 12.84 0 0 0 2.81.7A2 2 0 0 1 22 16.92z" />
      </svg>
    </div>
  );
};

export const EnpuVideoToolbarButton: React.FC<{ ctx: ConversationContext }> = ({ ctx }) => {
  return (
    <div
      className="enpu-rtc-toolbar-btn"
      title="视频通话"
      onClick={() => EnpuRtcManager.shared.startCall(ctx, "video")}
    >
      <svg width="21" height="21" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round">
        <polygon points="23 7 16 12 23 17 23 7" />
        <rect x="1" y="5" width="15" height="14" rx="2" ry="2" />
      </svg>
    </div>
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
    return null;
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
