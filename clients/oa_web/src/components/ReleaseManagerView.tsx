import React, { useCallback, useEffect, useState } from "react";
import {
  CheckCircle2,
  Copy,
  Download,
  Edit3,
  ExternalLink,
  Plus,
  RefreshCw,
  Rocket,
  ShieldAlert,
  Trash2,
  X,
} from "lucide-react";
import { OaApiClient } from "../api";
import { UserContextResponse } from "../types";

export interface ReleaseItem {
  id: number;
  version: string;
  version_code: number;
  release_date: string;
  title: string;
  hero_tagline: string;
  notes: string[];
  is_force: boolean;
  is_current: boolean;
  published_by: string;
  created_at: string;
  updated_at: string;
}

export interface PackageStatusItem {
  platform: string;
  label: string;
  exists: boolean;
  filename: string;
  size_bytes: number;
  size_mb: string;
  updated_at: string;
  sha256: string;
  sha256_short: string;
  download_url: string;
}

export interface ReleaseListResponse {
  current: ReleaseItem | null;
  items: ReleaseItem[];
  packages: PackageStatusItem[];
  web_url: string;
  portal_url: string;
}

interface Props {
  api: OaApiClient;
  userCtx: UserContextResponse;
  onVersionChanged?: (ver: string) => void;
  onToast: (msg: string) => void;
}

function buildWeChatNotice(rel: ReleaseItem, webUrl: string, portalUrl: string): string {
  const safeWeb = webUrl || window.location.origin;
  const safePortal = portalUrl || `${safeWeb}/download/`;
  const bullets = (rel.notes || []).map((line, i) => `${i + 1}️⃣ ${line}`).join("\n");
  const forceTip = rel.is_force
    ? "\n⚠️ 本次包含重要更新，打开客户端时将自动提示升级，请各位同事及时完成更新。"
    : "";
  return [
    `【恩普内部通信 · v${rel.version} 升级通知】`,
    "各位领导、同事：",
    `公司内部通信系统已正式升级至 v${rel.version}（${rel.title}），服务端及手机/电脑端均已同步更新上线：`,
    "",
    bullets,
    forceTip,
    "",
    "🔗 立即体验与升级入口：",
    `• 电脑网页版直连：${safeWeb}`,
    `• 手机端（安卓/苹果）与桌面端新版下载：${safePortal}`,
    `• 审批与组织管理中心：${safeWeb}/oa-web/`,
  ]
    .filter((x, idx, arr) => !(x === "" && arr[idx - 1] === ""))
    .join("\n");
}

function copyText(text: string): Promise<boolean> {
  if (navigator.clipboard && navigator.clipboard.writeText) {
    return navigator.clipboard
      .writeText(text)
      .then(() => true)
      .catch(() => false);
  }
  try {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand("copy");
    document.body.removeChild(ta);
    return Promise.resolve(ok);
  } catch {
    return Promise.resolve(false);
  }
}

export const ReleaseManagerView: React.FC<Props> = ({
  api,
  userCtx,
  onVersionChanged,
  onToast,
}) => {
  const canManage =
    userCtx.security.is_super_admin || userCtx.security.perm_codes.includes("sys:release:manage");

  const [data, setData] = useState<ReleaseListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<ReleaseItem | null>(null);
  const [saving, setSaving] = useState(false);

  const [formVer, setFormVer] = useState("");
  const [formCode, setFormCode] = useState<number>(0);
  const [formDate, setFormDate] = useState("");
  const [formTitle, setFormTitle] = useState("");
  const [formTagline, setFormTagline] = useState("");
  const [formNotesText, setFormNotesText] = useState("");
  const [formForce, setFormForce] = useState(false);
  const [formCurrent, setFormCurrent] = useState(true);

  const loadData = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.request<ReleaseListResponse>("/releases");
      setData(res);
      if (res.current?.version) {
        onVersionChanged?.(res.current.version);
      }
    } catch (err: any) {
      onToast(err.message || "加载版本清单失败");
    } finally {
      setLoading(false);
    }
  }, [api, onToast, onVersionChanged]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const openCreateModal = () => {
    const cur = data?.current;
    let nextVer = "1.4.1";
    if (cur?.version) {
      const parts = cur.version.split(".").map((n) => parseInt(n, 10) || 0);
      if (parts.length >= 3) {
        nextVer = `${parts[0]}.${parts[1]}.${parts[2] + 1}`;
      }
    }
    const today = new Date().toISOString().slice(0, 10);
    setEditing(null);
    setFormVer(nextVer);
    setFormCode((cur?.version_code || 0) + 1);
    setFormDate(today);
    setFormTitle("");
    setFormTagline(cur?.hero_tagline || "");
    setFormNotesText("");
    setFormForce(false);
    setFormCurrent(true);
    setModalOpen(true);
  };

  const openEditModal = (rel: ReleaseItem) => {
    setEditing(rel);
    setFormVer(rel.version);
    setFormCode(rel.version_code);
    setFormDate(rel.release_date);
    setFormTitle(rel.title);
    setFormTagline(rel.hero_tagline);
    setFormNotesText((rel.notes || []).join("\n"));
    setFormForce(rel.is_force);
    setFormCurrent(rel.is_current);
    setModalOpen(true);
  };

  const handleSubmit = async () => {
    const notes = formNotesText
      .split(/\r?\n/)
      .map((s) => s.trim())
      .filter(Boolean);
    if (!formVer.trim() || !formTitle.trim() || notes.length === 0) {
      onToast("请填写版本号、版本标题及至少一条更新说明");
      return;
    }
    setSaving(true);
    try {
      const payload = {
        version: formVer.trim(),
        version_code: Number(formCode) || 0,
        release_date: formDate.trim(),
        title: formTitle.trim(),
        hero_tagline: formTagline.trim(),
        notes,
        is_force: formForce,
        set_as_current: formCurrent,
      };
      if (editing) {
        await api.request(`/releases/${editing.id}`, {
          method: "PUT",
          body: JSON.stringify(payload),
        });
        onToast(`版本 v${formVer.trim()} 已更新并同步刷新客户端更新源与下载中心`);
      } else {
        await api.request("/releases", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        onToast(`新版本 v${formVer.trim()} 发布成功，五端客户端将自动检测升级`);
      }
      setModalOpen(false);
      await loadData();
    } catch (err: any) {
      onToast(err.message || "保存版本失败");
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async (rel: ReleaseItem) => {
    if (!window.confirm(`确定删除历史版本 v${rel.version} 的更新记录吗？`)) return;
    try {
      await api.request(`/releases/${rel.id}`, { method: "DELETE" });
      onToast(`已删除版本 v${rel.version}`);
      await loadData();
    } catch (err: any) {
      onToast(err.message || "删除失败");
    }
  };

  const handleCopyWeChat = async (rel: ReleaseItem) => {
    const text = buildWeChatNotice(rel, data?.web_url || "", data?.portal_url || "");
    const ok = await copyText(text);
    onToast(ok ? `已复制 v${rel.version} 微信群汇报文案，可直接粘贴发送` : "复制失败，请检查浏览器剪贴板权限");
  };

  const currentRel = data?.current;

  return (
    <div className="oa-container">
      {/* 顶部当前版本概览卡片 */}
      <div
        className="oa-card"
        style={{
          marginBottom: 16,
          background: "linear-gradient(135deg, #EBF4FD 0%, #FFFFFF 65%)",
          borderColor: "#C5DDF8",
        }}
      >
        <div
          style={{
            display: "flex",
            flexWrap: "wrap",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 12,
          }}
        >
          <div>
            <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 6 }}>
              <Rocket size={20} color="#4A90E2" />
              <span style={{ fontSize: 18, fontWeight: 800 }}>
                当前线上正式版：v{currentRel?.version || "-"}
              </span>
              {currentRel && (
                <span className="oa-tag oa-tag-APPROVED">
                  Build {currentRel.version_code} · {currentRel.release_date}
                </span>
              )}
              {currentRel?.is_force && (
                <span className="oa-tag oa-tag-REJECTED">
                  <ShieldAlert size={12} /> 已开启强制更新
                </span>
              )}
            </div>
            <div style={{ color: "#52657A", fontSize: 13 }}>
              {currentRel?.hero_tagline || "全平台统一版本号管理与客户端在线检查更新分发中心"}
            </div>
          </div>

          <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            {data?.portal_url && (
              <a
                className="oa-btn oa-btn-sm"
                href={data.portal_url}
                target="_blank"
                rel="noreferrer"
                style={{ textDecoration: "none" }}
              >
                <ExternalLink size={14} /> 打开下载中心
              </a>
            )}
            {currentRel && (
              <button
                type="button"
                className="oa-btn oa-btn-sm"
                onClick={() => handleCopyWeChat(currentRel)}
              >
                <Copy size={14} /> 复制微信群更新文案
              </button>
            )}
            <button type="button" className="oa-btn oa-btn-sm" onClick={loadData}>
              <RefreshCw size={14} /> 刷新状态
            </button>
            {canManage && (
              <button type="button" className="oa-btn oa-btn-primary oa-btn-sm" onClick={openCreateModal}>
                <Plus size={14} /> 发布新版本
              </button>
            )}
          </div>
        </div>
      </div>

      {/* 五端安装包实时状态表 */}
      <div className="oa-card" style={{ marginBottom: 16 }}>
        <div style={{ fontWeight: 700, fontSize: 15, marginBottom: 12, display: "flex", alignItems: "center", gap: 8 }}>
          <Download size={16} color="#4A90E2" />
          五端安装包在线分发状态
        </div>
        {loading && !data ? (
          <div style={{ padding: 24, textAlign: "center", color: "#8798AD" }}>正在扫描发行目录...</div>
        ) : (
          <div style={{ overflowX: "auto" }}>
            <table className="oa-table">
              <thead>
                <tr>
                  <th>平台</th>
                  <th>安装包文件名</th>
                  <th>状态 / 体积</th>
                  <th>更新时间</th>
                  <th>SHA-256 摘要</th>
                  <th>操作</th>
                </tr>
              </thead>
              <tbody>
                {(data?.packages || []).map((pkg) => (
                  <tr key={pkg.platform}>
                    <td style={{ fontWeight: 600 }}>{pkg.label}</td>
                    <td style={{ fontFamily: "monospace", fontSize: 12 }}>{pkg.filename}</td>
                    <td>
                      {pkg.exists ? (
                        <span className="oa-tag oa-tag-APPROVED">
                          <CheckCircle2 size={12} /> {pkg.size_mb}
                        </span>
                      ) : (
                        <span className="oa-tag oa-tag-CANCELED">未上传</span>
                      )}
                    </td>
                    <td style={{ fontSize: 12, color: "#52657A" }}>{pkg.updated_at || "-"}</td>
                    <td style={{ fontFamily: "monospace", fontSize: 12, color: "#52657A" }}>
                      {pkg.sha256_short ? `sha256:${pkg.sha256_short}` : "-"}
                    </td>
                    <td>
                      {pkg.exists ? (
                        <a
                          className="oa-btn oa-btn-sm"
                          href={pkg.download_url}
                          target="_blank"
                          rel="noreferrer"
                          style={{ textDecoration: "none" }}
                        >
                          下载
                        </a>
                      ) : (
                        <span style={{ fontSize: 12, color: "#8798AD" }}>-</span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* 历史版本与更新日志时间轴 */}
      <div className="oa-card">
        <div style={{ fontWeight: 700, fontSize: 15, marginBottom: 14 }}>历史版本与更新记录</div>
        <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
          {(data?.items || []).map((rel) => (
            <div
              key={rel.id}
              style={{
                padding: 16,
                borderRadius: 10,
                border: `1px solid ${rel.is_current ? "#93C5FD" : "#DCE6F0"}`,
                background: rel.is_current ? "#F8FBFF" : "#FFFFFF",
              }}
            >
              <div
                style={{
                  display: "flex",
                  flexWrap: "wrap",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: 8,
                  marginBottom: 8,
                }}
              >
                <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                  <span style={{ fontSize: 16, fontWeight: 800, color: rel.is_current ? "#2563EB" : "#172A3E" }}>
                    v{rel.version}
                  </span>
                  <span style={{ fontSize: 12, color: "#8798AD" }}>
                    Build {rel.version_code} · {rel.release_date}
                  </span>
                  {rel.is_current ? (
                    <span className="oa-tag oa-tag-APPROVED">当前正式版</span>
                  ) : (
                    <span className="oa-tag oa-tag-CANCELED">历史版本</span>
                  )}
                  {rel.is_force && <span className="oa-tag oa-tag-REJECTED">强制更新</span>}
                  <span style={{ fontWeight: 700, color: "#172A3E" }}>{rel.title}</span>
                </div>

                <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                  <button
                    type="button"
                    className="oa-btn oa-btn-sm"
                    onClick={() => handleCopyWeChat(rel)}
                    title="生成并复制适合发微信群的老板可读版文案"
                  >
                    <Copy size={13} /> 微信群文案
                  </button>
                  {canManage && (
                    <button type="button" className="oa-btn oa-btn-sm" onClick={() => openEditModal(rel)}>
                      <Edit3 size={13} /> 编辑
                    </button>
                  )}
                  {canManage && !rel.is_current && (
                    <button
                      type="button"
                      className="oa-btn oa-btn-sm oa-btn-danger"
                      onClick={() => handleDelete(rel)}
                    >
                      <Trash2 size={13} />
                    </button>
                  )}
                </div>
              </div>

              <ul style={{ margin: "6px 0 0 18px", padding: 0, color: "#334155", lineHeight: 1.75 }}>
                {(rel.notes || []).map((line, i) => (
                  <li key={i} style={{ marginBottom: 4 }}>
                    {line}
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      </div>

      {/* 发布 / 编辑版本弹窗 */}
      {modalOpen && (
        <div className="oa-modal-mask" onClick={() => setModalOpen(false)}>
          <div className="oa-modal" onClick={(e) => e.stopPropagation()}>
            <div className="oa-modal-header">
              <span>{editing ? `编辑版本 v${editing.version}` : "发布新版本并同步五端更新源"}</span>
              <button type="button" className="oa-btn oa-btn-sm" onClick={() => setModalOpen(false)}>
                <X size={15} />
              </button>
            </div>
            <div className="oa-modal-body">
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 10 }}>
                <div className="oa-field">
                  <label className="oa-label">
                    语义化版本号<span className="oa-req">*</span>
                  </label>
                  <input
                    className="oa-input"
                    disabled={Boolean(editing)}
                    placeholder="如 1.4.1"
                    value={formVer}
                    onChange={(e) => setFormVer(e.target.value)}
                  />
                </div>
                <div className="oa-field">
                  <label className="oa-label">构建号 (versionCode)</label>
                  <input
                    type="number"
                    className="oa-input"
                    value={formCode}
                    onChange={(e) => setFormCode(Number(e.target.value))}
                  />
                </div>
                <div className="oa-field">
                  <label className="oa-label">发布日期</label>
                  <input
                    type="date"
                    className="oa-input"
                    value={formDate}
                    onChange={(e) => setFormDate(e.target.value)}
                  />
                </div>
              </div>

              <div className="oa-field">
                <label className="oa-label">
                  版本主题标题<span className="oa-req">*</span>
                </label>
                <input
                  className="oa-input"
                  placeholder="例如：审批体验优化与财务导出增强"
                  value={formTitle}
                  onChange={(e) => setFormTitle(e.target.value)}
                />
              </div>

              <div className="oa-field">
                <label className="oa-label">下载中心首屏一句话标语</label>
                <input
                  className="oa-input"
                  placeholder="展示在下载中心首屏版本号右侧"
                  value={formTagline}
                  onChange={(e) => setFormTagline(e.target.value)}
                />
              </div>

              <div className="oa-field">
                <label className="oa-label">
                  更新日志条目（每行一条）<span className="oa-req">*</span>
                </label>
                <textarea
                  className="oa-textarea"
                  style={{ minHeight: 130 }}
                  placeholder={"优化移动端审批卡片展示效果\n修复已知问题，提升消息接收稳定性"}
                  value={formNotesText}
                  onChange={(e) => setFormNotesText(e.target.value)}
                />
              </div>

              <div style={{ display: "flex", gap: 20, flexWrap: "wrap", paddingTop: 4 }}>
                <label style={{ display: "inline-flex", alignItems: "center", gap: 8, cursor: "pointer" }}>
                  <input
                    type="checkbox"
                    checked={formCurrent}
                    onChange={(e) => setFormCurrent(e.target.checked)}
                  />
                  设为当前全员生效正式版（同步刷新五端更新接口与下载中心）
                </label>
                <label style={{ display: "inline-flex", alignItems: "center", gap: 8, cursor: "pointer", color: "#DC2626" }}>
                  <input
                    type="checkbox"
                    checked={formForce}
                    onChange={(e) => setFormForce(e.target.checked)}
                  />
                  开启强制更新（旧版客户端启动后必须升级）
                </label>
              </div>
            </div>
            <div className="oa-modal-footer">
              <button type="button" className="oa-btn" onClick={() => setModalOpen(false)}>
                取消
              </button>
              <button type="button" className="oa-btn oa-btn-primary" disabled={saving} onClick={handleSubmit}>
                {saving ? "正在发布同步..." : "保存并同步下载页"}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
