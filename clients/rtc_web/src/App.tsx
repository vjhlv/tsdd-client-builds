import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  LocalVideoTrack,
  Participant,
  RemoteParticipant,
  RemoteTrackPublication,
  Room,
  RoomEvent,
  Track,
  VideoPresets,
} from "livekit-client";
import {
  ChevronLeft,
  ChevronRight,
  Grid,
  Maximize2,
  Mic,
  MicOff,
  Minimize2,
  MonitorUp,
  PhoneOff,
  RefreshCw,
  ShieldCheck,
  UserPlus,
  Users,
  Video,
  VideoOff,
  Volume2,
  VolumeX,
  X,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import {
  GroupMemberItem,
  JoinRoomResponse,
  RoomSnapshot,
  RtcCallType,
  RtcPlatform,
} from "./types";

interface QueryParams {
  roomId: string;
  channelId: string;
  callType: RtcCallType;
  uid: string;
  token: string;
  apiOrigin: string;
  platform: RtcPlatform;
  embedded: boolean;
  userName: string;
}

function parseQuery(): QueryParams {
  const qs = new URLSearchParams(window.location.search);
  const rawApi = (qs.get("api") || window.location.origin).trim().replace(/\/+$/, "");
  const platformRaw = (qs.get("platform") || "web").toLowerCase();
  const platform: RtcPlatform =
    platformRaw === "android" || platformRaw === "ios" || platformRaw === "desktop"
      ? platformRaw
      : "web";
  return {
    roomId: (qs.get("room_id") || "").trim(),
    channelId: (qs.get("channel_id") || "").trim(),
    callType: (qs.get("call_type") || "audio").toLowerCase() === "video" ? "video" : "audio",
    uid: (qs.get("uid") || "").trim(),
    token: (qs.get("token") || "").trim(),
    apiOrigin: rawApi,
    platform,
    embedded: qs.get("embedded") === "1",
    userName: (qs.get("name") || "").trim(),
  };
}

function formatMMSS(sec: number): string {
  const safe = Math.max(0, sec);
  const h = Math.floor(safe / 3600);
  const m = Math.floor((safe % 3600) / 60);
  const s = safe % 60;
  if (h > 0) {
    return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  }
  return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

function parseParticipantMeta(p: Participant): { name: string; isHost: boolean } {
  let name = p.name || p.identity;
  let isHost = false;
  if (p.metadata) {
    try {
      const m = JSON.parse(p.metadata);
      if (m && typeof m === "object") {
        if (m.name) name = String(m.name);
        if (m.isHost) isHost = true;
      }
    } catch {
      // 忽略非法 metadata
    }
  }
  return { name, isHost };
}

function notifyNativeLeave(platform: RtcPlatform, roomId: string) {
  try {
    if (platform === "android" && window.EnpuRtcAndroidBridge?.leaveRoom) {
      window.EnpuRtcAndroidBridge.leaveRoom();
      return;
    }
    if (platform === "ios" && window.webkit?.messageHandlers?.enpuRtcBridge) {
      window.webkit.messageHandlers.enpuRtcBridge.postMessage({
        type: "ENPU_RTC_LEFT",
        roomId,
      });
      return;
    }
    if (window.parent && window.parent !== window) {
      window.parent.postMessage({ type: "ENPU_RTC_LEFT", roomId }, "*");
    }
  } catch {
    // 忽略桥接异常
  }
}

function notifyNativeSpeaker(platform: RtcPlatform, on: boolean) {
  try {
    if (platform === "android" && window.EnpuRtcAndroidBridge?.setSpeakerphone) {
      window.EnpuRtcAndroidBridge.setSpeakerphone(on);
    } else if (platform === "ios" && window.webkit?.messageHandlers?.enpuRtcBridge) {
      window.webkit.messageHandlers.enpuRtcBridge.postMessage({
        type: "ENPU_RTC_SPEAKER",
        on,
      });
    }
  } catch {
    // 忽略音频桥接异常
  }
}

interface TrackVideoProps {
  track?: Track;
  mirror?: boolean;
  className?: string;
  style?: React.CSSProperties;
}

const TrackVideoView: React.FC<TrackVideoProps> = ({ track, mirror, className, style }) => {
  const videoRef = useRef<HTMLVideoElement | null>(null);

  useEffect(() => {
    const el = videoRef.current;
    if (!el || !track) return;
    track.attach(el);
    el.muted = true;
    el.playsInline = true;
    el.play().catch(() => {});
    return () => {
      track.detach(el);
    };
  }, [track]);

  return (
    <video
      ref={videoRef}
      autoPlay
      playsInline
      muted
      className={`${className || "rtc-tile-video"} ${mirror ? "mirror" : ""}`}
      style={style}
    />
  );
};

const RemoteAudioTrackPlayer: React.FC<{ track: Track }> = ({ track }) => {
  const audioRef = useRef<HTMLAudioElement | null>(null);
  useEffect(() => {
    const el = audioRef.current;
    if (!el) return;
    track.attach(el);
    el.play().catch(() => {});
    return () => {
      track.detach(el);
    };
  }, [track]);
  return <audio ref={audioRef} autoPlay />;
};

const ParticipantTile: React.FC<{
  participant: Participant;
  isLocal: boolean;
  isSpeaking: boolean;
  isHost: boolean;
  isPinned: boolean;
  onPin: () => void;
}> = ({ participant, isLocal, isSpeaking, isHost, isPinned, onPin }) => {
  const camPub = participant.getTrackPublication(Track.Source.Camera);
  const micPub = participant.getTrackPublication(Track.Source.Microphone);
  const hasVideo = Boolean(camPub?.track && !camPub.isMuted);
  const isMuted = !micPub || micPub.isMuted;
  const meta = parseParticipantMeta(participant);
  const displayName = isLocal ? `${meta.name} (我)` : meta.name;

  return (
    <div
      className={`rtc-tile ${isSpeaking ? "speaking" : ""} ${isPinned ? "pinned" : ""}`}
      onClick={onPin}
      title="点击放大/取消聚焦"
    >
      {hasVideo && camPub?.track ? (
        <TrackVideoView track={camPub.track} mirror={isLocal} />
      ) : (
        <div className="rtc-tile-avatar-box">
          <div className="rtc-avatar-circle">{(meta.name || "同").slice(0, 1)}</div>
        </div>
      )}

      <div className="rtc-tile-footer">
        <div className="rtc-name-tag">
          {isSpeaking && (
            <span className="rtc-soundwave" aria-hidden>
              <span />
              <span />
              <span />
            </span>
          )}
          <span>{displayName}</span>
          {isHost && <span className="rtc-host-badge">主持人</span>}
        </div>
        {isMuted && (
          <span className="rtc-muted-icon" title="已静音">
            <MicOff size={12} />
          </span>
        )}
      </div>
    </div>
  );
};

export default function App() {
  const params = useMemo(() => parseQuery(), []);
  const roomRef = useRef<Room | null>(null);
  const wsRef = useRef<WebSocket | null>(null);
  const leftOnceRef = useRef(false);

  const [status, setStatus] = useState<"connecting" | "connected" | "error" | "ended">("connecting");
  const [errorMsg, setErrorMsg] = useState("");
  const [roomSnap, setRoomSnap] = useState<RoomSnapshot | null>(null);
  const [elapsedSec, setElapsedSec] = useState(0);

  const [participants, setParticipants] = useState<Participant[]>([]);
  const [speakerIds, setSpeakerIds] = useState<Set<string>>(new Set());
  const [trackTick, setTrackTick] = useState(0);

  const [micOn, setMicOn] = useState(true);
  const [camOn, setCamOn] = useState(params.callType === "video");
  const [screenOn, setScreenOn] = useState(false);
  const [speakerPhone, setSpeakerPhone] = useState(true);
  const [facingMode, setFacingMode] = useState<"user" | "environment">("user");

  const [layoutMode, setLayoutMode] = useState<"grid" | "spotlight">("grid");
  const [pinnedIdentity, setPinnedIdentity] = useState<string>("");
  const [pageIndex, setPageIndex] = useState(0);
  const [zoomScale, setZoomScale] = useState(1);

  const [drawer, setDrawer] = useState<"none" | "members" | "invite">("none");
  const [groupMembers, setGroupMembers] = useState<GroupMemberItem[]>([]);
  const [inviteSelected, setInviteSelected] = useState<Set<string>>(new Set());
  const [inviteSearch, setInviteSearch] = useState("");
  const [inviteLoading, setInviteLoading] = useState(false);
  const [showHostLeaveDialog, setShowHostLeaveDialog] = useState(false);

  const [toastText, setToastText] = useState("");
  const toastTimerRef = useRef<number | null>(null);

  const showToast = useCallback((text: string) => {
    setToastText(text);
    if (toastTimerRef.current) {
      window.clearTimeout(toastTimerRef.current);
    }
    toastTimerRef.current = window.setTimeout(() => {
      setToastText("");
    }, 2800);
  }, []);

  const isMobile = params.platform === "android" || params.platform === "ios";
  const isHost = Boolean(roomSnap && roomSnap.hostUid === params.uid);

  const syncParticipants = useCallback(() => {
    const lkRoom = roomRef.current;
    if (!lkRoom) return;
    const list: Participant[] = [
      lkRoom.localParticipant,
      ...Array.from(lkRoom.remoteParticipants.values()),
    ];
    setParticipants(list);
    setTrackTick((n) => n + 1);
    try {
      window.EnpuRtcAndroidBridge?.onRoomStateChanged?.(list.length);
    } catch {
      // 忽略
    }
  }, []);

  const performLeave = useCallback(
    async (endAll = false) => {
      if (leftOnceRef.current) return;
      leftOnceRef.current = true;
      try {
        if (roomRef.current) {
          await roomRef.current.disconnect();
          roomRef.current = null;
        }
      } catch {
        // 忽略断开异常
      }
      try {
        if (wsRef.current) {
          wsRef.current.close();
          wsRef.current = null;
        }
      } catch {
        // 忽略
      }
      if (params.roomId && params.apiOrigin && params.token) {
        try {
          await fetch(`${params.apiOrigin}/v1/rtc/rooms/${encodeURIComponent(params.roomId)}/leave`, {
            method: "POST",
            headers: {
              "Content-Type": "application/json",
              token: params.token,
              "X-RTC-UID": params.uid,
            },
            body: JSON.stringify({ uid: params.uid, endAll }),
          });
        } catch {
          // 忽略网络异常
        }
      }
      setStatus("ended");
      notifyNativeLeave(params.platform, params.roomId);
    },
    [params]
  );

  // 启动入房、连接 LiveKit 与绑定信令 WS
  useEffect(() => {
    if (!params.roomId || !params.uid || !params.token) {
      setStatus("error");
      setErrorMsg("缺少会议室参数（room_id / uid / token），请从群聊重新发起或加入通话。");
      return;
    }

    let cancelled = false;

    const connectAll = async () => {
      try {
        const joinResp = await fetch(
          `${params.apiOrigin}/v1/rtc/rooms/${encodeURIComponent(params.roomId)}/join`,
          {
            method: "POST",
            headers: {
              "Content-Type": "application/json",
              token: params.token,
              "X-RTC-UID": params.uid,
            },
            body: JSON.stringify({
              uid: params.uid,
              userName: params.userName || undefined,
            }),
          }
        );

        if (!joinResp.ok) {
          const errObj = await joinResp.json().catch(() => ({}));
          throw new Error(errObj?.msg || `加入会议室失败（HTTP ${joinResp.status}）`);
        }

        const joinData: JoinRoomResponse = await joinResp.json();
        if (cancelled) return;

        setRoomSnap(joinData.room);
        setElapsedSec(joinData.room.elapsedSec || 0);

        const lkRoom = new Room({
          adaptiveStream: true,
          dynacast: true,
          videoCaptureDefaults: {
            resolution: VideoPresets.h720.resolution,
            facingMode: "user",
          },
          publishDefaults: {
            simulcast: true,
            videoCodec: "vp8",
          },
        });
        roomRef.current = lkRoom;

        lkRoom
          .on(RoomEvent.ParticipantConnected, syncParticipants)
          .on(RoomEvent.ParticipantDisconnected, syncParticipants)
          .on(RoomEvent.TrackSubscribed, syncParticipants)
          .on(RoomEvent.TrackUnsubscribed, syncParticipants)
          .on(RoomEvent.TrackMuted, syncParticipants)
          .on(RoomEvent.TrackUnmuted, syncParticipants)
          .on(RoomEvent.LocalTrackPublished, syncParticipants)
          .on(RoomEvent.LocalTrackUnpublished, syncParticipants)
          .on(RoomEvent.ActiveSpeakersChanged, (speakers) => {
            setSpeakerIds(new Set(speakers.map((s) => s.identity)));
          })
          .on(RoomEvent.Reconnecting, () => {
            showToast("网络波动，正在自动重连会议室...");
          })
          .on(RoomEvent.Reconnected, () => {
            showToast("会议室连接已恢复");
            syncParticipants();
          })
          .on(RoomEvent.Disconnected, () => {
            if (!leftOnceRef.current) {
              performLeave(false);
            }
          });

        const connectOpts =
          Array.isArray(joinData.iceServers) && joinData.iceServers.length > 0
            ? { rtcConfig: { iceServers: joinData.iceServers } }
            : undefined;

        await lkRoom.connect(joinData.livekitUrl, joinData.livekitToken, connectOpts);
        if (cancelled) {
          await lkRoom.disconnect();
          return;
        }

        // 开启麦克风，按通话类型决定是否默认开启摄像头
        try {
          await lkRoom.localParticipant.setMicrophoneEnabled(true);
          setMicOn(true);
        } catch {
          setMicOn(false);
          showToast("未获取到麦克风权限，当前处于静音听讲模式");
        }

        if (params.callType === "video") {
          try {
            await lkRoom.localParticipant.setCameraEnabled(true);
            setCamOn(true);
          } catch {
            setCamOn(false);
            showToast("未检测到摄像头或无权限，已切换为语音参会");
          }
        } else {
          setCamOn(false);
        }

        if (isMobile) {
          notifyNativeSpeaker(params.platform, true);
        }

        syncParticipants();
        setStatus("connected");

        // 连接 enpu-rtc WS 绑定房间（用于接收主持人静音与结束全员通话指令）
        const wsOrigin = params.apiOrigin
          .replace(/^https:/i, "wss:")
          .replace(/^http:/i, "ws:");
        const wsUrl = `${wsOrigin}/v1/rtc/ws?uid=${encodeURIComponent(params.uid)}&token=${encodeURIComponent(
          params.token
        )}&device=room_${params.platform}`;
        const ws = new WebSocket(wsUrl);
        wsRef.current = ws;

        ws.onopen = () => {
          ws.send(JSON.stringify({ type: "room.bind", roomId: params.roomId }));
        };
        ws.onmessage = async (ev) => {
          try {
            const msg = JSON.parse(ev.data);
            if (!msg || typeof msg !== "object") return;
            if (msg.type === "room.state" && msg.roomId === params.roomId && msg.room) {
              setRoomSnap(msg.room);
            } else if (msg.type === "room.mute" && msg.roomId === params.roomId) {
              if (msg.targetUid === "*" || msg.targetUid === params.uid) {
                try {
                  await roomRef.current?.localParticipant.setMicrophoneEnabled(false);
                  setMicOn(false);
                  showToast(
                    msg.targetUid === "*"
                      ? `主持人 ${msg.byName || ""} 已开启全员静音`
                      : `主持人 ${msg.byName || ""} 已将您静音`
                  );
                } catch {
                  // 忽略
                }
              }
            } else if (msg.type === "room.ended" && msg.roomId === params.roomId) {
              showToast("主持人已结束本次群通话");
              window.setTimeout(() => {
                performLeave(false);
              }, 500);
            }
          } catch {
            // 忽略解析异常
          }
        };
      } catch (err: unknown) {
        if (cancelled) return;
        const message = err instanceof Error ? err.message : "连接多人会议室失败";
        setStatus("error");
        setErrorMsg(message);
      }
    };

    connectAll();

    const handleBeforeUnload = () => {
      if (!leftOnceRef.current && params.roomId) {
        try {
          navigator.sendBeacon?.(
            `${params.apiOrigin}/v1/rtc/rooms/${encodeURIComponent(params.roomId)}/leave?uid=${encodeURIComponent(
              params.uid
            )}&token=${encodeURIComponent(params.token)}`,
            JSON.stringify({ uid: params.uid, endAll: false })
          );
        } catch {
          // 忽略
        }
      }
    };
    window.addEventListener("beforeunload", handleBeforeUnload);

    return () => {
      cancelled = true;
      window.removeEventListener("beforeunload", handleBeforeUnload);
      if (wsRef.current) {
        try {
          wsRef.current.close();
        } catch {
          // 忽略
        }
        wsRef.current = null;
      }
      if (roomRef.current) {
        roomRef.current.disconnect().catch(() => {});
        roomRef.current = null;
      }
    };
  }, [isMobile, params, performLeave, showToast, syncParticipants]);

  // 通话时长计时器
  useEffect(() => {
    if (status !== "connected") return;
    const timer = window.setInterval(() => {
      setElapsedSec((prev) => prev + 1);
    }, 1000);
    return () => window.clearInterval(timer);
  }, [status]);

  // 检测屏幕共享流（任意成员开启屏幕共享时自动进入聚焦模式）
  const activeScreenShare = useMemo(() => {
    void trackTick;
    for (const p of participants) {
      const pub = p.getTrackPublication(Track.Source.ScreenShare);
      if (pub?.track && !pub.isMuted) {
        return { participant: p, track: pub.track };
      }
    }
    return null;
  }, [participants, trackTick]);

  // 收集所有远端音频轨道统一渲染
  const remoteAudioTracks = useMemo(() => {
    void trackTick;
    const tracks: { key: string; track: Track }[] = [];
    for (const p of participants) {
      if (!(p instanceof RemoteParticipant)) continue;
      for (const source of [Track.Source.Microphone, Track.Source.ScreenShareAudio]) {
        const pub = p.getTrackPublication(source);
        if (pub?.track && !pub.isMuted) {
          tracks.push({ key: `${p.identity}_${source}_${pub.trackSid}`, track: pub.track });
        }
      }
    }
    return tracks;
  }, [participants, trackTick]);

  const toggleMic = async () => {
    const lk = roomRef.current;
    if (!lk) return;
    const next = !micOn;
    try {
      await lk.localParticipant.setMicrophoneEnabled(next);
      setMicOn(next);
    } catch {
      showToast("无法切换麦克风，请检查系统麦克风权限");
    }
  };

  const toggleCamera = async () => {
    const lk = roomRef.current;
    if (!lk) return;
    const next = !camOn;
    try {
      await lk.localParticipant.setCameraEnabled(next);
      setCamOn(next);
      syncParticipants();
    } catch {
      showToast("无法打开摄像头，请检查摄像头权限或设备连接");
    }
  };

  const flipCamera = async () => {
    const lk = roomRef.current;
    if (!lk) return;
    const camPub = lk.localParticipant.getTrackPublication(Track.Source.Camera);
    const track = camPub?.track as LocalVideoTrack | undefined;
    if (!track) return;
    const nextMode = facingMode === "user" ? "environment" : "user";
    try {
      await track.restartTrack({ facingMode: nextMode });
      setFacingMode(nextMode);
      showToast(nextMode === "environment" ? "已切换为后置摄像头" : "已切换为前置摄像头");
    } catch {
      showToast("当前设备不支持前后摄像头切换");
    }
  };

  const toggleSpeaker = () => {
    const next = !speakerPhone;
    setSpeakerPhone(next);
    notifyNativeSpeaker(params.platform, next);
    showToast(next ? "已切换为扬声器外放" : "已切换为听筒模式");
  };

  const toggleScreenShare = async () => {
    const lk = roomRef.current;
    if (!lk) return;
    const next = !screenOn;
    try {
      await lk.localParticipant.setScreenShareEnabled(next, { audio: false });
      if (next) {
        // 屏幕共享开启文字清晰优先（detail），PPT/报表/代码边缘锐利且静止画面码率极低
        const screenPub = lk.localParticipant.getTrackPublication(Track.Source.ScreenShare);
        const rawTrack = screenPub?.track?.mediaStreamTrack;
        if (rawTrack && "contentHint" in rawTrack) {
          try {
            (rawTrack as MediaStreamTrack & { contentHint: string }).contentHint = "detail";
          } catch {
            // 忽略浏览器不支持该属性
          }
        }
      }
      setScreenOn(next);
      syncParticipants();
      if (next) {
        showToast("已开始共享桌面屏幕，所有群成员均可实时观看");
      }
    } catch {
      setScreenOn(false);
      showToast("未开启屏幕共享或已取消选择");
    }
  };

  const handleMinimize = () => {
    try {
      window.parent?.postMessage(
        {
          type: "ENPU_RTC_MINIMIZE",
          roomId: params.roomId,
          groupName: roomSnap?.groupName || "群通话",
          participantCount: participants.length,
        },
        "*"
      );
    } catch {
      // 忽略
    }
  };

  const openInviteDrawer = async () => {
    setDrawer("invite");
    setInviteSelected(new Set());
    setInviteSearch("");
    const chId = roomSnap?.channelId || params.channelId;
    if (!chId) return;
    setInviteLoading(true);
    try {
      const resp = await fetch(
        `${params.apiOrigin}/v1/rtc/groups/${encodeURIComponent(chId)}/members?uid=${encodeURIComponent(
          params.uid
        )}`,
        {
          headers: { token: params.token, "X-RTC-UID": params.uid },
        }
      );
      if (resp.ok) {
        const data = await resp.json();
        setGroupMembers(Array.isArray(data?.members) ? data.members : []);
      }
    } catch {
      showToast("获取群成员列表失败");
    } finally {
      setInviteLoading(false);
    }
  };

  const submitInviteMore = async () => {
    const uids = Array.from(inviteSelected);
    if (uids.length === 0) return;
    try {
      const resp = await fetch(
        `${params.apiOrigin}/v1/rtc/rooms/${encodeURIComponent(params.roomId)}/invite`,
        {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            token: params.token,
            "X-RTC-UID": params.uid,
          },
          body: JSON.stringify({
            uid: params.uid,
            inviteUids: uids,
            inviterName: params.userName || roomSnap?.hostName || params.uid,
          }),
        }
      );
      if (resp.ok) {
        showToast(`已向 ${uids.length} 位同事发送通话邀请`);
        setDrawer("none");
      } else {
        showToast("发送邀请失败，请稍后重试");
      }
    } catch {
      showToast("网络异常，邀请发送失败");
    }
  };

  const sendHostMute = async (targetUid: string) => {
    try {
      const resp = await fetch(
        `${params.apiOrigin}/v1/rtc/rooms/${encodeURIComponent(params.roomId)}/mute`,
        {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            token: params.token,
            "X-RTC-UID": params.uid,
          },
          body: JSON.stringify({ uid: params.uid, targetUid, muted: true }),
        }
      );
      if (resp.ok) {
        showToast(targetUid === "*" ? "已向全员下发静音指令" : "已将该成员静音");
      }
    } catch {
      showToast("静音指令发送失败");
    }
  };

  const effectiveSpotlight = Boolean(activeScreenShare) || (layoutMode === "spotlight" && Boolean(pinnedIdentity));
  const pinnedParticipant =
    participants.find((p) => p.identity === pinnedIdentity) || participants[0] || null;

  // 九宫格分页（单页最多 9 路画面，保护移动端解码性能）
  const pageSize = 9;
  const totalPages = Math.max(1, Math.ceil(participants.length / pageSize));
  const safePage = Math.min(pageIndex, totalPages - 1);
  const pageParticipants = participants.slice(safePage * pageSize, (safePage + 1) * pageSize);

  // 超过 1 页（10~25 人大会议）时自动暂停订阅非当前可见页的远端摄像头视频流（始终保留语音与屏幕共享），显著降低解码耗电与带宽
  useEffect(() => {
    if (status !== "connected") return;
    const visibleIds = new Set<string>();
    if (effectiveSpotlight) {
      if (activeScreenShare?.participant?.identity) {
        visibleIds.add(activeScreenShare.participant.identity);
      }
      if (pinnedParticipant?.identity) {
        visibleIds.add(pinnedParticipant.identity);
      }
      for (const p of participants.slice(0, 6)) {
        visibleIds.add(p.identity);
      }
    } else {
      for (const p of pageParticipants) {
        visibleIds.add(p.identity);
      }
    }

    const needThrottle = participants.length > pageSize;
    for (const p of participants) {
      if (!(p instanceof RemoteParticipant)) continue;
      const camPub = p.getTrackPublication(Track.Source.Camera);
      if (camPub instanceof RemoteTrackPublication) {
        const shouldSub = !needThrottle || visibleIds.has(p.identity);
        if (camPub.isSubscribed !== shouldSub) {
          try {
            camPub.setSubscribed(shouldSub);
          } catch {
            // 忽略切流瞬态异常
          }
        }
      }
    }
  }, [status, participants, safePage, effectiveSpotlight, pinnedParticipant, activeScreenShare, pageParticipants, trackTick]);

  const gridColsClass =
    pageParticipants.length <= 1
      ? "cols-1"
      : pageParticipants.length <= 4
      ? "cols-2"
      : "cols-3";

  const filteredInvitees = groupMembers.filter((m) => {
    if (m.uid === params.uid) return false;
    if (!inviteSearch.trim()) return true;
    const kw = inviteSearch.trim().toLowerCase();
    return m.name.toLowerCase().includes(kw) || m.uid.toLowerCase().includes(kw);
  });

  return (
    <div className="rtc-shell">
      {/* 隐藏的远端音频播放器 */}
      <div style={{ display: "none" }}>
        {remoteAudioTracks.map((item) => (
          <RemoteAudioTrackPlayer key={item.key} track={item.track} />
        ))}
      </div>

      {/* 顶部栏 */}
      <div className="rtc-topbar">
        <div className="rtc-topbar-left">
          <div className="rtc-shield">
            <ShieldCheck size={14} />
            <span>恩普加密会议</span>
          </div>
          <div className="rtc-title-group">
            <div className="rtc-room-title">{roomSnap?.groupName || "恩普群语音/视频会议"}</div>
            <div className="rtc-room-sub">
              <span className="rtc-live-dot" />
              <span>{formatMMSS(elapsedSec)}</span>
              <span>· {Math.max(1, participants.length)} 人在会</span>
              {(roomSnap?.ringingInvitees?.length || 0) > 0 && (
                <span>· {roomSnap?.ringingInvitees.length} 人呼叫中</span>
              )}
            </div>
          </div>
        </div>

        <div className="rtc-topbar-actions">
          {status === "connected" && !activeScreenShare && (
            <button
              className={`rtc-pill-btn ${layoutMode === "spotlight" ? "active" : ""}`}
              onClick={() => {
                if (layoutMode === "grid") {
                  setLayoutMode("spotlight");
                  if (!pinnedIdentity && participants[0]) {
                    setPinnedIdentity(participants[0].identity);
                  }
                } else {
                  setLayoutMode("grid");
                  setPinnedIdentity("");
                }
              }}
            >
              {layoutMode === "grid" ? <Maximize2 size={14} /> : <Grid size={14} />}
              <span>{layoutMode === "grid" ? "主讲视图" : "宫格视图"}</span>
            </button>
          )}
          {params.embedded && !isMobile && (
            <button className="rtc-pill-btn" onClick={handleMinimize} title="收起为悬浮小窗">
              <Minimize2 size={14} />
              <span>收起</span>
            </button>
          )}
        </div>
      </div>

      {/* 自己正在共享屏幕提醒条 */}
      {screenOn && (
        <div className="rtc-share-banner">
          <span>您正在向群内共享桌面屏幕</span>
          <button className="rtc-share-stop-btn" onClick={toggleScreenShare}>
            停止共享
          </button>
        </div>
      )}

      {/* 主会议画布 */}
      {status === "connecting" && (
        <div className="rtc-center-state">
          <div className="rtc-spinner" />
          <div style={{ fontSize: 15, fontWeight: 600 }}>正在接入恩普加密多人会议室...</div>
          <div style={{ fontSize: 13, color: "var(--enpu-text-muted)" }}>
            正在协商 LiveKit SFU 媒体通道与音视频设备
          </div>
        </div>
      )}

      {status === "error" && (
        <div className="rtc-center-state">
          <div style={{ fontSize: 16, fontWeight: 600, color: "#FCA5A5" }}>无法进入多人会议室</div>
          <div style={{ fontSize: 13, color: "var(--enpu-text-muted)", maxWidth: 420 }}>{errorMsg}</div>
          <button className="rtc-btn-primary" style={{ maxWidth: 160, flex: "none", padding: "0 20px" }} onClick={() => performLeave(false)}>
            返回聊天
          </button>
        </div>
      )}

      {status === "connected" && (
        <div className="rtc-stage">
          {effectiveSpotlight ? (
            <div className="rtc-spotlight-wrap">
              {/* 顶部横向参会人缩略带 */}
              <div className="rtc-spotlight-strip">
                {participants.map((p) => {
                  const meta = parseParticipantMeta(p);
                  return (
                    <ParticipantTile
                      key={p.identity}
                      participant={p}
                      isLocal={p.identity === params.uid}
                      isSpeaking={speakerIds.has(p.identity)}
                      isHost={meta.isHost || p.identity === roomSnap?.hostUid}
                      isPinned={!activeScreenShare && p.identity === pinnedParticipant?.identity}
                      onPin={() => {
                        setPinnedIdentity(p.identity);
                        setLayoutMode("spotlight");
                      }}
                    />
                  );
                })}
              </div>

              {/* 聚焦主画面（共享屏幕或选定主讲人） */}
              <div className="rtc-spotlight-main">
                <div className="rtc-spotlight-tools">
                  {activeScreenShare && (
                    <>
                      <button
                        className="rtc-pill-btn"
                        onClick={() => setZoomScale((z) => Math.max(1, Number((z - 0.25).toFixed(2))))}
                        title="缩小"
                      >
                        <ZoomOut size={14} />
                      </button>
                      <button
                        className="rtc-pill-btn"
                        onClick={() => setZoomScale((z) => Math.min(2.5, Number((z + 0.25).toFixed(2))))}
                        title="放大"
                      >
                        <ZoomIn size={14} />
                      </button>
                    </>
                  )}
                  {!activeScreenShare && (
                    <button
                      className="rtc-pill-btn"
                      onClick={() => {
                        setLayoutMode("grid");
                        setPinnedIdentity("");
                      }}
                    >
                      <Grid size={14} />
                      <span>退出聚焦</span>
                    </button>
                  )}
                </div>

                {activeScreenShare ? (
                  <>
                    <TrackVideoView
                      track={activeScreenShare.track}
                      className="rtc-spotlight-video"
                      style={{ transform: `scale(${zoomScale})` }}
                    />
                    <div className="rtc-tile-footer">
                      <div className="rtc-name-tag">
                        <MonitorUp size={13} color="#4ADE80" />
                        <span>{parseParticipantMeta(activeScreenShare.participant).name} 正在共享屏幕</span>
                      </div>
                    </div>
                  </>
                ) : pinnedParticipant ? (
                  <ParticipantTile
                    participant={pinnedParticipant}
                    isLocal={pinnedParticipant.identity === params.uid}
                    isSpeaking={speakerIds.has(pinnedParticipant.identity)}
                    isHost={pinnedParticipant.identity === roomSnap?.hostUid}
                    isPinned={true}
                    onPin={() => {
                      setLayoutMode("grid");
                      setPinnedIdentity("");
                    }}
                  />
                ) : null}
              </div>
            </div>
          ) : (
            <>
              <div className={`rtc-grid ${gridColsClass}`}>
                {pageParticipants.map((p) => {
                  const meta = parseParticipantMeta(p);
                  return (
                    <ParticipantTile
                      key={p.identity}
                      participant={p}
                      isLocal={p.identity === params.uid}
                      isSpeaking={speakerIds.has(p.identity)}
                      isHost={meta.isHost || p.identity === roomSnap?.hostUid}
                      isPinned={false}
                      onPin={() => {
                        setPinnedIdentity(p.identity);
                        setLayoutMode("spotlight");
                      }}
                    />
                  );
                })}
              </div>
              {totalPages > 1 && (
                <div className="rtc-pager">
                  <button
                    className="rtc-pill-btn"
                    disabled={safePage <= 0}
                    onClick={() => setPageIndex((p) => Math.max(0, p - 1))}
                  >
                    <ChevronLeft size={14} />
                    <span>上一页</span>
                  </button>
                  <span style={{ fontSize: 12, color: "var(--enpu-text-muted)" }}>
                    {safePage + 1} / {totalPages}
                  </span>
                  <button
                    className="rtc-pill-btn"
                    disabled={safePage >= totalPages - 1}
                    onClick={() => setPageIndex((p) => Math.min(totalPages - 1, p + 1))}
                  >
                    <span>下一页</span>
                    <ChevronRight size={14} />
                  </button>
                </div>
              )}
            </>
          )}
        </div>
      )}

      {/* 底部全功能控制坞 */}
      {status === "connected" && (
        <div className="rtc-dock">
          <div className="rtc-ctrl-item">
            <button className={`rtc-ctrl-btn ${!micOn ? "warn" : ""}`} onClick={toggleMic}>
              {micOn ? <Mic size={20} /> : <MicOff size={20} />}
            </button>
            <span className="rtc-ctrl-label">{micOn ? "静音" : "取消静音"}</span>
          </div>

          <div className="rtc-ctrl-item">
            <button className={`rtc-ctrl-btn ${camOn ? "active" : ""}`} onClick={toggleCamera}>
              {camOn ? <Video size={20} /> : <VideoOff size={20} />}
            </button>
            <span className="rtc-ctrl-label">{camOn ? "关闭视频" : "开启视频"}</span>
          </div>

          {isMobile && camOn && (
            <div className="rtc-ctrl-item">
              <button className="rtc-ctrl-btn" onClick={flipCamera}>
                <RefreshCw size={19} />
              </button>
              <span className="rtc-ctrl-label">翻转镜头</span>
            </div>
          )}

          {isMobile && (
            <div className="rtc-ctrl-item">
              <button className={`rtc-ctrl-btn ${speakerPhone ? "active" : ""}`} onClick={toggleSpeaker}>
                {speakerPhone ? <Volume2 size={20} /> : <VolumeX size={20} />}
              </button>
              <span className="rtc-ctrl-label">{speakerPhone ? "扬声器" : "听筒"}</span>
            </div>
          )}

          {!isMobile && (
            <div className="rtc-ctrl-item">
              <button className={`rtc-ctrl-btn ${screenOn ? "active" : ""}`} onClick={toggleScreenShare}>
                <MonitorUp size={20} />
              </button>
              <span className="rtc-ctrl-label">{screenOn ? "停止共享" : "共享屏幕"}</span>
            </div>
          )}

          <div className="rtc-ctrl-item">
            <button className="rtc-ctrl-btn" onClick={openInviteDrawer}>
              <UserPlus size={20} />
            </button>
            <span className="rtc-ctrl-label">邀请成员</span>
          </div>

          <div className="rtc-ctrl-item">
            <button
              className={`rtc-ctrl-btn ${drawer === "members" ? "active" : ""}`}
              onClick={() => setDrawer(drawer === "members" ? "none" : "members")}
            >
              <Users size={20} />
            </button>
            <span className="rtc-ctrl-label">成员({participants.length})</span>
          </div>

          <div className="rtc-ctrl-item">
            <button
              className="rtc-ctrl-btn danger"
              onClick={() => {
                if (isHost && participants.length > 1) {
                  setShowHostLeaveDialog(true);
                } else {
                  performLeave(false);
                }
              }}
            >
              <PhoneOff size={20} />
            </button>
            <span className="rtc-ctrl-label">离开</span>
          </div>
        </div>
      )}

      {/* 成员管理抽屉（支持主持人单人静音/全员静音） */}
      {drawer === "members" && (
        <div className="rtc-drawer-backdrop" onClick={() => setDrawer("none")}>
          <div className="rtc-drawer" onClick={(e) => e.stopPropagation()}>
            <div className="rtc-drawer-head">
              <span>参会成员（{participants.length}）</span>
              <button className="rtc-pill-btn" onClick={() => setDrawer("none")}>
                <X size={15} />
              </button>
            </div>
            <div className="rtc-drawer-body">
              {participants.map((p) => {
                const meta = parseParticipantMeta(p);
                const micPub = p.getTrackPublication(Track.Source.Microphone);
                const muted = !micPub || micPub.isMuted;
                const pIsHost = meta.isHost || p.identity === roomSnap?.hostUid;
                return (
                  <div key={p.identity} className="rtc-member-row">
                    <div className="rtc-member-left">
                      <div className="rtc-mini-avatar">{(meta.name || "同").slice(0, 1)}</div>
                      <div>
                        <div style={{ fontSize: 14, fontWeight: 500 }}>
                          {meta.name}
                          {p.identity === params.uid ? " (我)" : ""}
                          {pIsHost && (
                            <span className="rtc-host-badge" style={{ marginLeft: 6 }}>
                              主持人
                            </span>
                          )}
                        </div>
                        <div style={{ fontSize: 12, color: "var(--enpu-text-muted)" }}>
                          {muted ? "已静音" : "发言中 / 麦克风已开"}
                        </div>
                      </div>
                    </div>
                    {isHost && p.identity !== params.uid && !muted && (
                      <button className="rtc-pill-btn" onClick={() => sendHostMute(p.identity)}>
                        <MicOff size={13} />
                        <span>静音</span>
                      </button>
                    )}
                  </div>
                );
              })}

              {(roomSnap?.ringingInvitees?.length || 0) > 0 && (
                <>
                  <div style={{ fontSize: 12, color: "var(--enpu-text-muted)", marginTop: 8 }}>
                    正在呼叫中（{roomSnap?.ringingInvitees.length}）
                  </div>
                  {roomSnap?.ringingInvitees.map((inv) => (
                    <div key={inv.uid} className="rtc-member-row">
                      <div className="rtc-member-left">
                        <div className="rtc-mini-avatar" style={{ background: "#334155" }}>
                          {(inv.name || "同").slice(0, 1)}
                        </div>
                        <div>
                          <div style={{ fontSize: 13 }}>{inv.name}</div>
                          <div style={{ fontSize: 11, color: "#93C5FD" }}>等待接听...</div>
                        </div>
                      </div>
                    </div>
                  ))}
                </>
              )}
            </div>
            {isHost && (
              <div className="rtc-drawer-foot">
                <button className="rtc-btn-primary" onClick={() => sendHostMute("*")}>
                  全员静音
                </button>
              </div>
            )}
          </div>
        </div>
      )}

      {/* 会中继续邀请成员抽屉 */}
      {drawer === "invite" && (
        <div className="rtc-drawer-backdrop" onClick={() => setDrawer("none")}>
          <div className="rtc-drawer" onClick={(e) => e.stopPropagation()}>
            <div className="rtc-drawer-head">
              <span>邀请群成员加入通话</span>
              <button className="rtc-pill-btn" onClick={() => setDrawer("none")}>
                <X size={15} />
              </button>
            </div>
            <div className="rtc-drawer-body">
              <input
                className="rtc-search-input"
                placeholder="搜索群成员姓名..."
                value={inviteSearch}
                onChange={(e) => setInviteSearch(e.target.value)}
              />
              {inviteLoading ? (
                <div style={{ padding: 20, textAlign: "center", color: "var(--enpu-text-muted)", fontSize: 13 }}>
                  正在加载群成员...
                </div>
              ) : filteredInvitees.length === 0 ? (
                <div style={{ padding: 20, textAlign: "center", color: "var(--enpu-text-muted)", fontSize: 13 }}>
                  暂无可邀请的其他群成员
                </div>
              ) : (
                filteredInvitees.map((m) => {
                  const checked = inviteSelected.has(m.uid);
                  const disabled = m.inRoom;
                  return (
                    <div
                      key={m.uid}
                      className={`rtc-member-row ${disabled ? "" : "clickable"} ${checked ? "selected" : ""}`}
                      onClick={() => {
                        if (disabled) return;
                        setInviteSelected((prev) => {
                          const next = new Set(prev);
                          if (next.has(m.uid)) next.delete(m.uid);
                          else next.add(m.uid);
                          return next;
                        });
                      }}
                    >
                      <div className="rtc-member-left">
                        <div className="rtc-mini-avatar">{(m.name || "同").slice(0, 1)}</div>
                        <div>
                          <div style={{ fontSize: 14, fontWeight: 500 }}>{m.name}</div>
                          <div style={{ fontSize: 12, color: "var(--enpu-text-muted)" }}>
                            <span className={m.online ? "rtc-online-dot" : "rtc-offline-dot"} />
                            {m.inRoom ? "已在通话中" : m.online ? "在线" : "离线"}
                          </div>
                        </div>
                      </div>
                      <input
                        type="checkbox"
                        checked={disabled || checked}
                        disabled={disabled}
                        readOnly
                        style={{ width: 17, height: 17, accentColor: "#4A90E2" }}
                      />
                    </div>
                  );
                })
              )}
            </div>
            <div className="rtc-drawer-foot">
              <button className="rtc-btn-ghost" onClick={() => setDrawer("none")}>
                取消
              </button>
              <button
                className="rtc-btn-primary"
                disabled={inviteSelected.size === 0}
                onClick={submitInviteMore}
              >
                发送呼叫 ({inviteSelected.size})
              </button>
            </div>
          </div>
        </div>
      )}

      {/* 主持人离开 / 结束全员通话确认弹窗 */}
      {showHostLeaveDialog && (
        <div className="rtc-dialog-backdrop" onClick={() => setShowHostLeaveDialog(false)}>
          <div className="rtc-dialog" onClick={(e) => e.stopPropagation()}>
            <h3>离开多人通话</h3>
            <p>您是本次群通话发起人，可以选择仅自己退出（其他人继续通话），或直接结束全员通话。</p>
            <div className="rtc-dialog-actions">
              <button className="rtc-btn-primary" onClick={() => performLeave(false)}>
                仅自己离开
              </button>
              <button className="rtc-btn-danger" onClick={() => performLeave(true)}>
                结束全员通话
              </button>
              <button className="rtc-btn-ghost" onClick={() => setShowHostLeaveDialog(false)}>
                取消
              </button>
            </div>
          </div>
        </div>
      )}

      {toastText && <div className="rtc-toast">{toastText}</div>}
    </div>
  );
}
