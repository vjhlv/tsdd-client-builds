import React, { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  Ban,
  Bell,
  CheckCircle2,
  ExternalLink,
  MessageSquareOff,
  Plus,
  RefreshCw,
  Save,
  Search,
  Send,
  Settings,
  ShieldAlert,
  Users,
  X,
} from "lucide-react";
import { OaApiClient } from "../api";
import { UserContextResponse } from "../types";

interface Props {
  api: OaApiClient;
  userCtx: UserContextResponse;
  auditAdminUrl: string;
  onToast: (msg: string) => void;
}

type ImSubTab = "groups" | "words" | "config" | "notices";

interface ImGroupItem {
  group_no: string;
  name: string;
  status: number;
  forbidden?: number;
  member_count: number;
  creator: string;
  create_name: string;
  create_at: string;
}

interface ImGroupMemberItem {
  uid: string;
  name: string;
  role: number;
  remark?: string;
  created_at?: string;
}

interface ProhibitWordItem {
  id: number;
  content: string;
  is_deleted: number;
  created_at: string;
}

interface ImAppConfig {
  welcome_message: string;
  revoke_second: number;
  new_user_join_system_group: number;
  search_by_phone: number;
  send_welcome_message_on: number;
  register_invite_on: number;
  invite_system_account_join_group_on: number;
  register_user_must_complete_info_on: number;
}

interface SystemNoticeItem {
  id?: number;
  sender_name?: string;
  receiver_name?: string;
  receiver_channel_type?: number;
  handler_name?: string;
  content: string;
  created_at?: string;
}

interface ReportItem {
  id?: number;
  uid?: string;
  name?: string;
  channel_id?: string;
  channel_name?: string;
  category_name?: string;
  remark?: string;
  created_at?: string;
}

const DEFAULT_CONFIG: ImAppConfig = {
  welcome_message: "欢迎使用恩普内部通信。",
  revoke_second: 120,
  new_user_join_system_group: 1,
  search_by_phone: 1,
  send_welcome_message_on: 1,
  register_invite_on: 0,
  invite_system_account_join_group_on: 1,
  register_user_must_complete_info_on: 0,
};

export const ImAdminView: React.FC<Props> = ({ api, userCtx, auditAdminUrl, onToast }) => {
  const [subTab, setSubTab] = useState<ImSubTab>("groups");

  // 1. 群组监管状态
  const [groupFilterTab, setGroupFilterTab] = useState<"all" | "disabled">("all");
  const [groupKeyword, setGroupKeyword] = useState("");
  const [groups, setGroups] = useState<ImGroupItem[]>([]);
  const [groupsLoading, setGroupsLoading] = useState(false);
  const [actingGroupNo, setActingGroupNo] = useState("");
  const [memberModalGroup, setMemberModalGroup] = useState<ImGroupItem | null>(null);
  const [groupMembers, setGroupMembers] = useState<ImGroupMemberItem[]>([]);
  const [groupMembersLoading, setGroupMembersLoading] = useState(false);

  // 2. 违禁词状态
  const [wordKeyword, setWordKeyword] = useState("");
  const [newWordContent, setNewWordContent] = useState("");
  const [words, setWords] = useState<ProhibitWordItem[]>([]);
  const [wordsLoading, setWordsLoading] = useState(false);
  const [addingWord, setAddingWord] = useState(false);

  // 3. 通用安全策略状态
  const [appConfig, setAppConfig] = useState<ImAppConfig>(DEFAULT_CONFIG);
  const [configLoading, setConfigLoading] = useState(false);
  const [savingConfig, setSavingConfig] = useState(false);

  // 4. 系统通知与举报状态
  const [notices, setNotices] = useState<SystemNoticeItem[]>([]);
  const [noticesLoading, setNoticesLoading] = useState(false);
  const [broadcastContent, setBroadcastContent] = useState("");
  const [sendingBroadcast, setSendingBroadcast] = useState(false);
  const [reportType, setReportType] = useState<1 | 2>(1);
  const [reports, setReports] = useState<ReportItem[]>([]);
  const [reportsLoading, setReportsLoading] = useState(false);

  const loadGroups = useCallback(async () => {
    setGroupsLoading(true);
    try {
      const qs = new URLSearchParams({
        tab: groupFilterTab,
        keyword: groupKeyword.trim(),
        page_index: "1",
        page_size: "50",
      });
      const res = await api.request<{ list: ImGroupItem[]; count: number }>(`/im-admin/groups?${qs.toString()}`);
      setGroups(res.list || []);
    } catch (err: any) {
      onToast(err.message || "加载群组列表失败");
    } finally {
      setGroupsLoading(false);
    }
  }, [api, groupFilterTab, groupKeyword, onToast]);

  const loadWords = useCallback(async () => {
    setWordsLoading(true);
    try {
      const qs = new URLSearchParams({
        search_key: wordKeyword.trim(),
        page_index: "1",
        page_size: "100",
      });
      const res = await api.request<{ list: ProhibitWordItem[]; count: number }>(
        `/im-admin/prohibit-words?${qs.toString()}`
      );
      setWords(res.list || []);
    } catch (err: any) {
      onToast(err.message || "加载违禁词失败");
    } finally {
      setWordsLoading(false);
    }
  }, [api, wordKeyword, onToast]);

  const loadAppConfig = useCallback(async () => {
    setConfigLoading(true);
    try {
      const res = await api.request<Partial<ImAppConfig>>("/im-admin/app-config");
      setAppConfig({
        welcome_message: res.welcome_message ?? DEFAULT_CONFIG.welcome_message,
        revoke_second: Number(res.revoke_second ?? DEFAULT_CONFIG.revoke_second),
        new_user_join_system_group: Number(res.new_user_join_system_group ?? 1),
        search_by_phone: Number(res.search_by_phone ?? 1),
        send_welcome_message_on: Number(res.send_welcome_message_on ?? 1),
        register_invite_on: Number(res.register_invite_on ?? 0),
        invite_system_account_join_group_on: Number(res.invite_system_account_join_group_on ?? 1),
        register_user_must_complete_info_on: Number(res.register_user_must_complete_info_on ?? 0),
      });
    } catch (err: any) {
      onToast(err.message || "加载 IM 通用安全配置失败");
    } finally {
      setConfigLoading(false);
    }
  }, [api, onToast]);

  const loadNoticesAndReports = useCallback(async () => {
    setNoticesLoading(true);
    setReportsLoading(true);
    try {
      const [nRes, rRes] = await Promise.all([
        api.request<{ list: SystemNoticeItem[] }>("/im-admin/notices?page_index=1&page_size=20"),
        api.request<{ list: ReportItem[] }>(`/im-admin/reports?channel_type=${reportType}&page_index=1&page_size=20`),
      ]);
      setNotices(nRes.list || []);
      setReports(rRes.list || []);
    } catch (err: any) {
      onToast(err.message || "加载系统通知或举报记录失败");
    } finally {
      setNoticesLoading(false);
      setReportsLoading(false);
    }
  }, [api, reportType, onToast]);

  useEffect(() => {
    if (subTab === "groups") loadGroups();
    else if (subTab === "words") loadWords();
    else if (subTab === "config") loadAppConfig();
    else if (subTab === "notices") loadNoticesAndReports();
  }, [subTab, loadGroups, loadWords, loadAppConfig, loadNoticesAndReports]);

  const handleOpenGroupMembers = async (g: ImGroupItem) => {
    setMemberModalGroup(g);
    setGroupMembers([]);
    setGroupMembersLoading(true);
    try {
      const res = await api.request<{ list: ImGroupMemberItem[] }>(
        `/im-admin/groups/${encodeURIComponent(g.group_no)}/members`
      );
      setGroupMembers(res.list || []);
    } catch (err: any) {
      onToast(err.message || "获取群成员失败");
    } finally {
      setGroupMembersLoading(false);
    }
  };

  const handleToggleGroupStatus = async (g: ImGroupItem) => {
    const nextStatus = g.status === 1 ? 0 : 1;
    const actionLabel = nextStatus === 0 ? "封禁" : "解封";
    if (!window.confirm(`确认${actionLabel}群组「${g.name}」吗？`)) return;
    setActingGroupNo(g.group_no);
    try {
      await api.request(`/im-admin/groups/${encodeURIComponent(g.group_no)}/status`, {
        method: "PUT",
        body: JSON.stringify({ status: nextStatus }),
      });
      onToast(`已${actionLabel}群组「${g.name}」`);
      await loadGroups();
    } catch (err: any) {
      onToast(err.message || `${actionLabel}群组失败`);
    } finally {
      setActingGroupNo("");
    }
  };

  const handleToggleGroupForbidden = async (g: ImGroupItem) => {
    const nextForbid = Number(g.forbidden || 0) === 1 ? 0 : 1;
    const actionLabel = nextForbid === 1 ? "开启全员禁言" : "解除全员禁言";
    setActingGroupNo(g.group_no);
    try {
      await api.request(`/im-admin/groups/${encodeURIComponent(g.group_no)}/forbidden`, {
        method: "PUT",
        body: JSON.stringify({ forbidden: nextForbid }),
      });
      onToast(`已为群组「${g.name}」${actionLabel}`);
      await loadGroups();
    } catch (err: any) {
      onToast(err.message || `${actionLabel}失败`);
    } finally {
      setActingGroupNo("");
    }
  };

  const handleAddWord = async () => {
    const content = newWordContent.trim();
    if (!content) {
      onToast("请输入要添加的违禁词");
      return;
    }
    setAddingWord(true);
    try {
      await api.request("/im-admin/prohibit-words", {
        method: "POST",
        body: JSON.stringify({ content }),
      });
      setNewWordContent("");
      onToast(`已添加违禁词「${content}」`);
      await loadWords();
    } catch (err: any) {
      onToast(err.message || "添加违禁词失败");
    } finally {
      setAddingWord(false);
    }
  };

  const handleToggleWord = async (w: ProhibitWordItem) => {
    const nextDeleted = w.is_deleted === 0 ? 1 : 0;
    try {
      await api.request(`/im-admin/prohibit-words/${w.id}/toggle`, {
        method: "PUT",
        body: JSON.stringify({ is_deleted: nextDeleted }),
      });
      onToast(nextDeleted === 1 ? `已停用违禁词「${w.content}」` : `已恢复启用「${w.content}」`);
      await loadWords();
    } catch (err: any) {
      onToast(err.message || "更新违禁词状态失败");
    }
  };

  const handleSaveAppConfig = async () => {
    setSavingConfig(true);
    try {
      await api.request("/im-admin/app-config", {
        method: "PUT",
        body: JSON.stringify(appConfig),
      });
      onToast("IM 通用安全策略已保存并实时生效");
    } catch (err: any) {
      onToast(err.message || "保存安全策略失败");
    } finally {
      setSavingConfig(false);
    }
  };

  const handleSendBroadcast = async () => {
    const content = broadcastContent.trim();
    if (!content) {
      onToast("请输入全员系统通知内容");
      return;
    }
    if (!window.confirm("确认向全公司所有员工推送该系统通知吗？")) return;
    setSendingBroadcast(true);
    try {
      await api.request("/im-admin/notices/broadcast", {
        method: "POST",
        body: JSON.stringify({ content }),
      });
      setBroadcastContent("");
      onToast("全员系统通知已发送");
      await loadNoticesAndReports();
    } catch (err: any) {
      onToast(err.message || "发送系统通知失败");
    } finally {
      setSendingBroadcast(false);
    }
  };

  const toggleItems: {
    key: keyof ImAppConfig;
    title: string;
    desc: string;
  }[] = [
    {
      key: "register_invite_on",
      title: "新用户注册需填写邀请码",
      desc: "开启后外部人员无法随意自由注册，建议企业私有部署按需启用（推荐由人事在 OA 统一开号）。",
    },
    {
      key: "search_by_phone",
      title: "允许通过手机号搜索添加同事",
      desc: "关闭后员工仅可通过恩普号或企业组织架构通讯录发起聊天。",
    },
    {
      key: "new_user_join_system_group",
      title: "新开通账号自动加入全员默认群",
      desc: "新员工入职开号后自动加入公司系统官方群组。",
    },
    {
      key: "send_welcome_message_on",
      title: "新员工首次登录发送欢迎语",
      desc: "开启后系统号会自动向新入职同事推送下方配置的欢迎消息。",
    },
    {
      key: "invite_system_account_join_group_on",
      title: "允许拉取系统服务号进群",
      desc: "控制普通成员是否可将系统通知类内置账号邀请至普通群聊。",
    },
    {
      key: "register_user_must_complete_info_on",
      title: "新用户注册后强制完善个人资料",
      desc: "要求新注册用户在首次进入聊天前补齐姓名与基础信息。",
    },
  ];

  return (
    <div className="oa-container" style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      {/* 顶部子页签与底层审计入口 */}
      <div
        className="oa-card"
        style={{
          padding: "12px 18px",
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          flexWrap: "wrap",
          gap: 10,
        }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          <button
            type="button"
            className={`oa-btn ${subTab === "groups" ? "oa-btn-primary" : ""}`}
            onClick={() => setSubTab("groups")}
          >
            <Users size={16} /> 群组监管
          </button>
          <button
            type="button"
            className={`oa-btn ${subTab === "words" ? "oa-btn-primary" : ""}`}
            onClick={() => setSubTab("words")}
          >
            <MessageSquareOff size={16} /> 违禁词风控
          </button>
          <button
            type="button"
            className={`oa-btn ${subTab === "config" ? "oa-btn-primary" : ""}`}
            onClick={() => setSubTab("config")}
          >
            <Settings size={16} /> IM 通用安全策略
          </button>
          <button
            type="button"
            className={`oa-btn ${subTab === "notices" ? "oa-btn-primary" : ""}`}
            onClick={() => setSubTab("notices")}
          >
            <Bell size={16} /> 全员通知与举报
          </button>
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
          {userCtx.security.is_super_admin && auditAdminUrl && (
            <a
              className="oa-btn oa-btn-sm"
              href={auditAdminUrl}
              target="_blank"
              rel="noreferrer"
              title="仅限超级管理员：前往底层 IM 审计后台调阅聊天记录与在线设备"
              style={{ textDecoration: "none", borderColor: "#C5DDF8", color: "#2563EB", background: "#F5F9FF" }}
            >
              <ExternalLink size={14} /> 底层聊天审计后台
            </a>
          )}
        </div>
      </div>

      {/* ==================== 1. 群组监管 ==================== */}
      {subTab === "groups" && (
        <div className="oa-card">
          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              flexWrap: "wrap",
              gap: 10,
              paddingBottom: 14,
              marginBottom: 14,
              borderBottom: "1px solid #DCE6F0",
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
              <button
                type="button"
                className={`oa-btn oa-btn-sm ${groupFilterTab === "all" ? "oa-btn-primary" : ""}`}
                onClick={() => setGroupFilterTab("all")}
              >
                全部群组
              </button>
              <button
                type="button"
                className={`oa-btn oa-btn-sm ${groupFilterTab === "disabled" ? "oa-btn-primary" : ""}`}
                onClick={() => setGroupFilterTab("disabled")}
              >
                已封禁群组
              </button>
              <div style={{ position: "relative", width: 250 }}>
                <Search size={14} style={{ position: "absolute", left: 10, top: 10, color: "#8798AD" }} />
                <input
                  className="oa-input"
                  style={{ paddingLeft: 30, paddingTop: 6, paddingBottom: 6 }}
                  placeholder="搜索群名称、群编号..."
                  value={groupKeyword}
                  onChange={(e) => setGroupKeyword(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") loadGroups();
                  }}
                />
              </div>
              <button type="button" className="oa-btn oa-btn-sm" onClick={loadGroups} disabled={groupsLoading}>
                <RefreshCw size={14} /> {groupsLoading ? "加载中..." : "查询"}
              </button>
            </div>
            <div style={{ fontSize: 12.5, color: "#64748B" }}>共 {groups.length} 个群聊</div>
          </div>

          <div style={{ overflowX: "auto" }}>
            <table className="oa-table" style={{ minWidth: 880 }}>
              <thead>
                <tr>
                  <th>群名称 / 群编号</th>
                  <th>群状态</th>
                  <th>成员人数</th>
                  <th>群主</th>
                  <th>创建时间</th>
                  <th className="oa-col-sticky-right" style={{ width: 250 }}>
                    监管操作
                  </th>
                </tr>
              </thead>
              <tbody>
                {groups.length === 0 ? (
                  <tr>
                    <td colSpan={6} style={{ textAlign: "center", padding: 36, color: "#8798AD" }}>
                      {groupsLoading ? "正在加载群组列表..." : "暂无符合条件的企业群组"}
                    </td>
                  </tr>
                ) : (
                  groups.map((g) => (
                    <tr key={g.group_no}>
                      <td>
                        <div style={{ fontWeight: 700, color: "#172A3E" }}>{g.name || "未命名群聊"}</div>
                        <div style={{ fontSize: 12, color: "#64748B", fontFamily: "monospace" }}>{g.group_no}</div>
                      </td>
                      <td>
                        <div style={{ display: "inline-flex", gap: 6, flexWrap: "nowrap" }}>
                          {g.status === 1 ? (
                            <span className="oa-tag oa-tag-APPROVED">● 正常</span>
                          ) : (
                            <span className="oa-tag oa-tag-REJECTED">● 封禁中</span>
                          )}
                          {Number(g.forbidden || 0) === 1 && (
                            <span className="oa-tag oa-tag-RETURNED">全员禁言</span>
                          )}
                        </div>
                      </td>
                      <td style={{ fontWeight: 600 }}>{g.member_count ?? 0} 人</td>
                      <td>
                        <div>{g.create_name || "-"}</div>
                        <div style={{ fontSize: 11.5, color: "#8798AD", fontFamily: "monospace" }}>
                          {g.creator ? g.creator.slice(0, 12) : ""}
                        </div>
                      </td>
                      <td style={{ fontSize: 12.5, color: "#52657A", whiteSpace: "nowrap" }}>{g.create_at || "-"}</td>
                      <td className="oa-col-sticky-right">
                        <div style={{ display: "inline-flex", gap: 6, flexWrap: "nowrap" }}>
                          <button
                            type="button"
                            className="oa-btn oa-btn-sm"
                            onClick={() => handleOpenGroupMembers(g)}
                          >
                            <Users size={12} /> 成员
                          </button>
                          <button
                            type="button"
                            className="oa-btn oa-btn-sm"
                            disabled={actingGroupNo === g.group_no}
                            onClick={() => handleToggleGroupForbidden(g)}
                          >
                            <MessageSquareOff size={12} /> {Number(g.forbidden || 0) === 1 ? "解禁言" : "禁言"}
                          </button>
                          <button
                            type="button"
                            className={`oa-btn oa-btn-sm ${g.status === 1 ? "oa-btn-danger" : "oa-btn-primary"}`}
                            disabled={actingGroupNo === g.group_no}
                            onClick={() => handleToggleGroupStatus(g)}
                          >
                            <Ban size={12} /> {g.status === 1 ? "封禁" : "解封"}
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* ==================== 2. 违禁词风控 ==================== */}
      {subTab === "words" && (
        <div className="oa-card">
          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              flexWrap: "wrap",
              gap: 12,
              paddingBottom: 14,
              marginBottom: 14,
              borderBottom: "1px solid #DCE6F0",
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap", flex: "1 1 360px" }}>
              <input
                className="oa-input"
                style={{ maxWidth: 320 }}
                placeholder="输入新敏感词 / 违禁词，回车即刻拦截..."
                value={newWordContent}
                onChange={(e) => setNewWordContent(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") handleAddWord();
                }}
              />
              <button
                type="button"
                className="oa-btn oa-btn-primary"
                disabled={addingWord || !newWordContent.trim()}
                onClick={handleAddWord}
              >
                <Plus size={15} /> 添加违禁词
              </button>
            </div>

            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <div style={{ position: "relative", width: 200 }}>
                <Search size={14} style={{ position: "absolute", left: 10, top: 10, color: "#8798AD" }} />
                <input
                  className="oa-input"
                  style={{ paddingLeft: 30, paddingTop: 6, paddingBottom: 6 }}
                  placeholder="搜索违禁词..."
                  value={wordKeyword}
                  onChange={(e) => setWordKeyword(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") loadWords();
                  }}
                />
              </div>
              <button type="button" className="oa-btn oa-btn-sm" onClick={loadWords} disabled={wordsLoading}>
                <RefreshCw size={14} /> 刷新
              </button>
            </div>
          </div>

          <div style={{ overflowX: "auto" }}>
            <table className="oa-table">
              <thead>
                <tr>
                  <th style={{ width: 80 }}>ID</th>
                  <th>违禁词内容</th>
                  <th style={{ width: 140 }}>生效状态</th>
                  <th style={{ width: 200 }}>添加时间</th>
                  <th style={{ width: 120 }}>操作</th>
                </tr>
              </thead>
              <tbody>
                {words.length === 0 ? (
                  <tr>
                    <td colSpan={5} style={{ textAlign: "center", padding: 36, color: "#8798AD" }}>
                      {wordsLoading ? "正在加载违禁词库..." : "当前未配置违禁词"}
                    </td>
                  </tr>
                ) : (
                  words.map((w) => (
                    <tr key={w.id} style={{ opacity: w.is_deleted === 1 ? 0.6 : 1 }}>
                      <td style={{ fontFamily: "monospace" }}>#{w.id}</td>
                      <td style={{ fontWeight: 700 }}>{w.content}</td>
                      <td>
                        {w.is_deleted === 0 ? (
                          <span className="oa-tag oa-tag-APPROVED">拦截生效中</span>
                        ) : (
                          <span className="oa-tag oa-tag-CANCELED">已停用</span>
                        )}
                      </td>
                      <td style={{ fontSize: 12.5, color: "#52657A" }}>{w.created_at || "-"}</td>
                      <td>
                        <button
                          type="button"
                          className={`oa-btn oa-btn-sm ${w.is_deleted === 0 ? "oa-btn-danger" : "oa-btn-primary"}`}
                          onClick={() => handleToggleWord(w)}
                        >
                          {w.is_deleted === 0 ? "停用" : "恢复"}
                        </button>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* ==================== 3. IM 通用安全策略 ==================== */}
      {subTab === "config" && (
        <div className="oa-card">
          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              flexWrap: "wrap",
              gap: 10,
              paddingBottom: 14,
              marginBottom: 16,
              borderBottom: "1px solid #DCE6F0",
            }}
          >
            <div>
              <div style={{ fontWeight: 800, fontSize: 16 }}>IM 全局通信与安全策略</div>
              <div style={{ fontSize: 12.5, color: "#64748B", marginTop: 2 }}>
                统一管理全公司注册限制、好友搜索权限、消息撤回时限与入职欢迎语（实时同步至 IM 引擎）
              </div>
            </div>
            <button
              type="button"
              className="oa-btn oa-btn-primary"
              disabled={savingConfig || configLoading}
              onClick={handleSaveAppConfig}
            >
              <Save size={15} /> {savingConfig ? "正在保存..." : "保存安全策略"}
            </button>
          </div>

          {configLoading ? (
            <div style={{ padding: 36, textAlign: "center", color: "#8798AD" }}>正在读取 IM 安全策略...</div>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
              <div className="oa-form-grid-2">
                {toggleItems.map((item) => {
                  const enabled = Number(appConfig[item.key] || 0) === 1;
                  return (
                    <div
                      key={item.key}
                      style={{
                        padding: 14,
                        borderRadius: 10,
                        border: `1px solid ${enabled ? "#C5DDF8" : "#DCE6F0"}`,
                        background: enabled ? "#F8FBFF" : "#FFFFFF",
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        gap: 14,
                      }}
                    >
                      <div>
                        <div style={{ fontWeight: 700, fontSize: 14, color: "#172A3E" }}>{item.title}</div>
                        <div style={{ fontSize: 12, color: "#64748B", marginTop: 4, lineHeight: 1.5 }}>{item.desc}</div>
                      </div>
                      <button
                        type="button"
                        className={`oa-btn oa-btn-sm ${enabled ? "oa-btn-primary" : ""}`}
                        onClick={() =>
                          setAppConfig((prev) => ({
                            ...prev,
                            [item.key]: enabled ? 0 : 1,
                          }))
                        }
                      >
                        {enabled ? "已开启" : "已关闭"}
                      </button>
                    </div>
                  );
                })}
              </div>

              <div className="oa-form-grid-2">
                <div className="oa-field" style={{ marginBottom: 0 }}>
                  <label className="oa-label">消息允许撤回时限（秒）</label>
                  <input
                    type="number"
                    min={0}
                    max={86400}
                    className="oa-input"
                    value={appConfig.revoke_second}
                    onChange={(e) =>
                      setAppConfig((prev) => ({ ...prev, revoke_second: Math.max(0, Number(e.target.value) || 0) }))
                    }
                  />
                  <div style={{ fontSize: 12, color: "#8798AD", marginTop: 4 }}>
                    常见推荐：120 秒（2 分钟）或 300 秒（5 分钟）；设为 0 表示禁止撤回。
                  </div>
                </div>

                <div className="oa-field" style={{ marginBottom: 0 }}>
                  <label className="oa-label">新员工首次登录系统欢迎语</label>
                  <textarea
                    className="oa-textarea"
                    style={{ minHeight: 74 }}
                    value={appConfig.welcome_message}
                    onChange={(e) => setAppConfig((prev) => ({ ...prev, welcome_message: e.target.value }))}
                  />
                </div>
              </div>
            </div>
          )}
        </div>
      )}

      {/* ==================== 4. 全员通知与举报记录 ==================== */}
      {subTab === "notices" && (
        <div className="oa-form-grid-2" style={{ alignItems: "start", gap: 18 }}>
          {/* 左侧：全员公告发送与历史 */}
          <div className="oa-card">
            <div style={{ fontWeight: 800, fontSize: 15, marginBottom: 10, display: "flex", alignItems: "center", gap: 6 }}>
              <Bell size={16} color="#4A90E2" /> 全员系统通知推送
            </div>
            <textarea
              className="oa-textarea"
              placeholder="输入全公司通知内容（将由系统通知号实时送达全体员工的手机与电脑客户端）..."
              value={broadcastContent}
              onChange={(e) => setBroadcastContent(e.target.value)}
            />
            <div style={{ display: "flex", justifyContent: "flex-end", marginTop: 10, marginBottom: 16 }}>
              <button
                type="button"
                className="oa-btn oa-btn-primary"
                disabled={sendingBroadcast || !broadcastContent.trim()}
                onClick={handleSendBroadcast}
              >
                <Send size={14} /> {sendingBroadcast ? "推送中..." : "立即推送给全体员工"}
              </button>
            </div>

            <div style={{ fontWeight: 700, fontSize: 13.5, marginBottom: 10, color: "#52657A" }}>
              最近通知发送记录 ({notices.length})
            </div>
            {noticesLoading ? (
              <div style={{ padding: 24, textAlign: "center", color: "#8798AD" }}>加载中...</div>
            ) : notices.length === 0 ? (
              <div style={{ padding: 24, textAlign: "center", color: "#8798AD" }}>暂无通知记录</div>
            ) : (
              <div style={{ display: "flex", flexDirection: "column", gap: 8, maxHeight: 380, overflowY: "auto" }}>
                {notices.map((n, idx) => (
                  <div
                    key={n.id || idx}
                    style={{
                      padding: 12,
                      borderRadius: 9,
                      border: "1px solid #E2EAF2",
                      background: "#F8FBFF",
                    }}
                  >
                    <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12, color: "#64748B", marginBottom: 4 }}>
                      <span>
                        {n.sender_name || "系统通知"} → {n.receiver_name || "全体员工"}
                      </span>
                      <span>{n.created_at || ""}</span>
                    </div>
                    <div style={{ fontSize: 13.5, color: "#172A3E", lineHeight: 1.5 }}>{n.content}</div>
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* 右侧：举报风控记录 */}
          <div className="oa-card">
            <div
              style={{
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                marginBottom: 12,
                gap: 8,
              }}
            >
              <div style={{ fontWeight: 800, fontSize: 15, display: "flex", alignItems: "center", gap: 6 }}>
                <ShieldAlert size={16} color="#F59E0B" /> 员工与群聊举报记录
              </div>
              <div style={{ display: "inline-flex", gap: 6 }}>
                <button
                  type="button"
                  className={`oa-btn oa-btn-sm ${reportType === 1 ? "oa-btn-primary" : ""}`}
                  onClick={() => setReportType(1)}
                >
                  举报用户
                </button>
                <button
                  type="button"
                  className={`oa-btn oa-btn-sm ${reportType === 2 ? "oa-btn-primary" : ""}`}
                  onClick={() => setReportType(2)}
                >
                  举报群聊
                </button>
              </div>
            </div>

            {reportsLoading ? (
              <div style={{ padding: 36, textAlign: "center", color: "#8798AD" }}>正在加载举报记录...</div>
            ) : reports.length === 0 ? (
              <div style={{ padding: 48, textAlign: "center", color: "#8798AD" }}>
                <CheckCircle2 size={28} color="#10B981" style={{ marginBottom: 8 }} />
                <div>暂无{reportType === 1 ? "用户" : "群聊"}举报记录，内部沟通秩序良好</div>
              </div>
            ) : (
              <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                {reports.map((r, idx) => (
                  <div
                    key={r.id || idx}
                    style={{
                      padding: 12,
                      borderRadius: 9,
                      border: "1px solid #FDE68A",
                      background: "#FFFBEB",
                    }}
                  >
                    <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12.5, fontWeight: 700 }}>
                      <span style={{ display: "inline-flex", alignItems: "center", gap: 5, color: "#B45309" }}>
                        <AlertTriangle size={14} /> {r.category_name || "违规举报"} · 对象：{r.channel_name || r.channel_id}
                      </span>
                      <span style={{ fontWeight: 400, color: "#78716C" }}>{r.created_at || ""}</span>
                    </div>
                    <div style={{ fontSize: 13, color: "#44403C", marginTop: 6 }}>
                      举报人：{r.name || r.uid || "-"} · 说明：{r.remark || "无补充说明"}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {/* 群成员详情弹窗 */}
      {memberModalGroup && (
        <div className="oa-modal-mask" onClick={() => setMemberModalGroup(null)}>
          <div className="oa-modal" style={{ maxWidth: 660 }} onClick={(e) => e.stopPropagation()}>
            <div className="oa-modal-header">
              <span>群成员列表 · {memberModalGroup.name}</span>
              <button type="button" className="oa-btn oa-btn-sm" onClick={() => setMemberModalGroup(null)}>
                <X size={15} />
              </button>
            </div>
            <div className="oa-modal-body">
              {groupMembersLoading ? (
                <div style={{ padding: 32, textAlign: "center", color: "#8798AD" }}>正在加载群成员...</div>
              ) : groupMembers.length === 0 ? (
                <div style={{ padding: 32, textAlign: "center", color: "#8798AD" }}>暂无成员数据</div>
              ) : (
                <table className="oa-table">
                  <thead>
                    <tr>
                      <th>成员姓名</th>
                      <th>群内身份</th>
                      <th>UID</th>
                      <th>入群时间</th>
                    </tr>
                  </thead>
                  <tbody>
                    {groupMembers.map((gm) => (
                      <tr key={gm.uid}>
                        <td style={{ fontWeight: 600 }}>{gm.name || gm.uid}</td>
                        <td>
                          {gm.role === 1 ? (
                            <span className="oa-tag oa-tag-APPROVED">群主</span>
                          ) : gm.role === 2 ? (
                            <span className="oa-tag oa-tag-RETURNED">管理员</span>
                          ) : (
                            <span className="oa-tag oa-tag-CANCELED">成员</span>
                          )}
                        </td>
                        <td style={{ fontFamily: "monospace", fontSize: 12, color: "#64748B" }}>{gm.uid}</td>
                        <td style={{ fontSize: 12, color: "#64748B" }}>{gm.created_at || "-"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
            <div className="oa-modal-footer">
              <button type="button" className="oa-btn oa-btn-primary" onClick={() => setMemberModalGroup(null)}>
                关闭
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
