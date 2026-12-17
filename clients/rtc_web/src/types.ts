export type RtcPlatform = "web" | "desktop" | "android" | "ios";
export type RtcCallType = "audio" | "video";

export interface RoomParticipantMeta {
  uid: string;
  name: string;
  avatar?: string;
  isHost?: boolean;
  joinedAt?: number;
}

export interface RoomInviteeMeta {
  uid: string;
  name: string;
  state: string;
}

export interface RoomSnapshot {
  roomId: string;
  channelId: string;
  channelType: number;
  groupName: string;
  callType: RtcCallType;
  hostUid: string;
  hostName: string;
  createdAt: number;
  elapsedSec: number;
  participantCount: number;
  maxParticipants: number;
  participants: RoomParticipantMeta[];
  ringingInvitees: RoomInviteeMeta[];
}

export interface GroupMemberItem {
  uid: string;
  name: string;
  role: number;
  avatar?: string;
  online: boolean;
  inRoom: boolean;
}

export interface JoinRoomResponse {
  room: RoomSnapshot;
  livekitUrl: string;
  livekitToken: string;
  iceServers?: RTCIceServer[];
}

declare global {
  interface Window {
    EnpuRtcAndroidBridge?: {
      setSpeakerphone?: (on: boolean) => void;
      leaveRoom?: () => void;
      onRoomStateChanged?: (count: number) => void;
    };
    webkit?: {
      messageHandlers?: {
        enpuRtcBridge?: {
          postMessage: (msg: Record<string, unknown>) => void;
        };
      };
    };
  }
}
