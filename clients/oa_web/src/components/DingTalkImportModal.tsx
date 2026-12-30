import React, { useMemo, useRef, useState } from "react";
import {
  AlertCircle,
  Check,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Copy,
  Download,
  FileJson,
  KeyRound,
  Layers,
  Loader2,
  Upload,
  X,
} from "lucide-react";
import { OaApiClient } from "../api";

export interface DingTalkPreviewItem {
  key: string;
  process_code: string;
  code: string;
  name: string;
  category: string;
  icon: string;
  color: string;
  description: string;
  recommended: boolean;
  skip_reason: string;
  has_full_schema: boolean;
  has_full_process: boolean;
  field_count: number;
  field_labels: string[];
  node_count: number;
  branch_count: number;
  unmatched_assignees: number;
  matched_assignees: number;
  conflict: {
    template_id: number;
    name: string;
    code: string;
    is_builtin: boolean;
  } | null;
  warnings: string[];
  summary_fields: string[];
  form_schema: any[];
  process_model: any;
}

interface DingTalkPreviewResponse {
  summary: {
    category_count: number;
    template_count: number;
    recommended_count: number;
    full_schema_count: number;
    full_process_count: number;
    unmatched_assignee_nodes: number;
  };
  categories: { name: string; total: number; recommended: number }[];
  items: DingTalkPreviewItem[];
}

interface DingTalkImportModalProps {
  api: OaApiClient;
  open: boolean;
  onClose: () => void;
  onImported: () => void;
  onToast: (msg: string) => void;
}

// 内置在浏览器钉钉审批后台运行的只读一键采集助手脚本（免开放平台权限）
const DINGTALK_COLLECTOR_SCRIPT = `(() => {
  if (document.getElementById('__enpu_dt_collector__')) {
    alert('恩普采集助手已在运行中，请查看页面右上角悬浮窗。');
    return;
  }
  const map = new Map();
  const procRe = /PROC-[A-Za-z0-9\\-_]{8,}/;

  const tryJson = (v) => {
    if (!v) return null;
    if (typeof v === 'object') return v;
    if (typeof v === 'string') {
      const s = v.trim();
      if (s[0] === '{' || s[0] === '[') { try { return JSON.parse(s); } catch { return null; } }
    }
    return null;
  };

  const merge = (cand) => {
    if (!cand || typeof cand !== 'object') return;
    const pcode = String(cand.processCode || cand.process_code || '').trim();
    const name = String(cand.name || cand.formName || cand.processName || cand.title || '').trim();
    if (!pcode && !name) return;
    const key = pcode || ('name::' + name);
    let cur = map.get(key);
    if (!cur && pcode && map.has('name::' + name)) {
      cur = map.get('name::' + name);
      map.delete('name::' + name);
      map.set(key, cur);
    }
    if (!cur) {
      cur = { processCode: pcode, name: name || pcode, category: '', description: '', items: [], processConfig: null };
      map.set(key, cur);
    }
    if (pcode) cur.processCode = pcode;
    if (name && (!cur.name || cur.name === cur.processCode)) cur.name = name;
    const cat = String(cand.category || cand.groupName || cand.dirName || cand.categoryName || '').trim();
    if (cat && (!cur.category || cur.category === '其他')) cur.category = cat;
    const desc = String(cand.description || cand.memo || '').trim();
    if (desc && !cur.description) cur.description = desc;

    let items = null;
    for (const k of ['items', 'formItems', 'formComponentList', 'components', 'formSchema']) {
      if (Array.isArray(cand[k]) && cand[k].length) { items = cand[k]; break; }
    }
    if (!items) {
      for (const sk of ['schemaContent', 'formContent', 'content']) {
        const parsed = tryJson(cand[sk]);
        if (parsed && Array.isArray(parsed.items) && parsed.items.length) {
          items = parsed.items;
          if (!cur.name && parsed.title) cur.name = String(parsed.title).trim();
          break;
        }
      }
    }
    if (items && items.length >= (cur.items || []).length) cur.items = items;

    const proc = tryJson(cand.processConfig || cand.process_config || cand.flowConfig);
    if (proc && (proc.type || proc.nodeId || proc.childNode)) cur.processConfig = proc;
    updateUI();
  };

  const scan = (obj, catHint = '', codeHint = '', depth = 0) => {
    if (depth > 8 || !obj) return;
    if (typeof obj === 'string') {
      const p = tryJson(obj);
      if (p) scan(p, catHint, codeHint, depth + 1);
      return;
    }
    if (Array.isArray(obj)) {
      obj.forEach((x) => scan(x, catHint, codeHint, depth + 1));
      return;
    }
    if (typeof obj !== 'object') return;
    const gName = String(obj.groupName || obj.dirName || obj.categoryName || '').trim() || catHint;
    const pCode = String(obj.processCode || obj.process_code || '').trim() || codeHint;
    if (obj.processCode || obj.process_code || obj.schemaContent || obj.processConfig || obj.formContent) {
      merge({ ...obj, category: obj.category || gName, processCode: pCode });
    }
    for (const k of ['result', 'data', 'module', 'list', 'processList', 'processes', 'formList', 'groups', 'categories', 'models', 'modelList', 'formVoList', 'content']) {
      if (obj[k]) scan(obj[k], gName, pCode, depth + 1);
    }
  };

  // 挂载实时 XHR / fetch 捕获器（零侵入，原样透传响应）
  const origFetch = window.fetch;
  window.fetch = async (...args) => {
    const res = await origFetch(...args);
    try {
      const url = String(args[0]?.url || args[0] || '');
      if (/dingtalk|workflow|process|form|aflow/i.test(url)) {
        const m = url.match(procRe);
        res.clone().text().then((t) => {
          const j = tryJson(t);
          if (j) scan(j, '', m ? m[0] : '');
        }).catch(() => {});
      }
    } catch {}
    return res;
  };
  const origOpen = XMLHttpRequest.prototype.open;
  const origSend = XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.open = function(m, u) { this.__enpuUrl = String(u || ''); return origOpen.apply(this, arguments); };
  XMLHttpRequest.prototype.send = function() {
    this.addEventListener('load', function() {
      try {
        if (/dingtalk|workflow|process|form|aflow/i.test(this.__enpuUrl || '')) {
          const m = (this.__enpuUrl || '').match(procRe);
          const j = tryJson(this.responseText);
          if (j) scan(j, '', m ? m[0] : '');
        }
      } catch {}
    });
    return origSend.apply(this, arguments);
  };

  // 扫描当前页面 React 内存中的列表卡片与 DOM 分组
  const scanDOM = () => {
    const textSections = document.querySelectorAll('section, [class*="group"], [class*="category"], [class*="block"]');
    textSections.forEach((sec) => {
      const heading = sec.querySelector('h1,h2,h3,h4,[class*="title"],[class*="header"]');
      const cat = heading ? heading.textContent.trim().split('\\n')[0] : '';
      if (!cat || cat.length > 24) return;
      sec.querySelectorAll('a, [class*="card"], [class*="item"]').forEach((el) => {
        const t = (el.textContent || '').trim().split('\\n')[0];
        if (!t || t === cat || t.length > 40 || /添加|创建|免费咨询/.test(t)) return;
        const href = el.getAttribute('href') || '';
        const m = href.match(procRe);
        merge({ name: t, category: cat, processCode: m ? m[0] : '' });
      });
    });
  };

  // 创建右上角悬浮控制面板
  const panel = document.createElement('div');
  panel.id = '__enpu_dt_collector__';
  panel.style.cssText = 'position:fixed;top:16px;right:16px;z-index:2147483647;width:300px;background:#fff;border:2px solid #2563EB;border-radius:12px;box-shadow:0 12px 36px rgba(15,23,42,.22);padding:14px;font-family:system-ui,sans-serif;font-size:13px;color:#1E293B;';
  panel.innerHTML = \`
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
      <strong style="color:#1E40AF;">恩普OA · 钉钉模板采集助手</strong>
      <button id="__enpu_dt_close__" style="border:none;background:none;font-size:16px;cursor:pointer;color:#64748B;">×</button>
    </div>
    <div id="__enpu_dt_stat__" style="background:#EFF6FF;border-radius:8px;padding:8px 10px;margin-bottom:10px;line-height:1.6;">
      已捕获模板：<b>0</b> 个（含表单明细：<b>0</b>，含流程树：<b>0</b>）
    </div>
    <div style="font-size:12px;color:#64748B;margin-bottom:10px;line-height:1.5;">
      提示：<b>刷新一次当前页</b>可自动抓全部分组列表；若需某模板的完整字段与条件分支，直接点开该模板编辑页即可自动补全。
    </div>
    <div style="display:flex;gap:8px;flex-wrap:wrap;">
      <button id="__enpu_dt_scan__" style="flex:1;padding:7px 10px;border-radius:7px;border:1px solid #CBD5E1;background:#F8FAFC;cursor:pointer;font-weight:600;">扫描页面</button>
      <button id="__enpu_dt_export__" style="flex:1;padding:7px 10px;border-radius:7px;border:none;background:#2563EB;color:#fff;cursor:pointer;font-weight:600;">下载 JSON</button>
    </div>
  \`;
  document.body.appendChild(panel);

  const updateUI = () => {
    const arr = Array.from(map.values());
    const fCnt = arr.filter((x) => x.items && x.items.length).length;
    const pCnt = arr.filter((x) => x.processConfig).length;
    const el = document.getElementById('__enpu_dt_stat__');
    if (el) el.innerHTML = \`已捕获模板：<b>\${arr.length}</b> 个（含表单明细：<b>\${fCnt}</b>，含流程树：<b>\${pCnt}</b>）\`;
  };

  document.getElementById('__enpu_dt_close__').onclick = () => panel.remove();
  document.getElementById('__enpu_dt_scan__').onclick = () => { scanDOM(); updateUI(); };
  document.getElementById('__enpu_dt_export__').onclick = () => {
    scanDOM();
    const out = {
      format: 'enpu_dingtalk_export_v1',
      exportedAt: new Date().toISOString(),
      sourceUrl: location.href,
      templates: Array.from(map.values()),
    };
    const blob = new Blob([JSON.stringify(out, null, 2)], { type: 'application/json' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = 'dingtalk-oa-templates-' + new Date().toISOString().slice(0, 10) + '.json';
    a.click();
    URL.revokeObjectURL(a.href);
  };
  scanDOM();
  updateUI();
})();`;

export const DingTalkImportModal: React.FC<DingTalkImportModalProps> = ({
  api,
  open,
  onClose,
  onImported,
  onToast,
}) => {
  const [sourceMode, setSourceMode] = useState<"file" | "openapi">("file");
  const [loading, setLoading] = useState(false);
  const [committing, setCommitting] = useState(false);
  const [preview, setPreview] = useState<DingTalkPreviewResponse | null>(null);
  const [selectedKeys, setSelectedKeys] = useState<Set<string>>(new Set());
  const [expandedCat, setExpandedCat] = useState<Set<string>>(new Set());
  const [expandedItem, setExpandedItem] = useState<Set<string>>(new Set());
  const [defaultStatus, setDefaultStatus] = useState<0 | 1>(0);
  const [conflictMode, setConflictMode] = useState<"overwrite" | "skip" | "copy">("overwrite");
  const [disableBuiltin, setDisableBuiltin] = useState(true);
  const [copiedScript, setCopiedScript] = useState(false);
  const [appKey, setAppKey] = useState("");
  const [appSecret, setAppSecret] = useState("");
  const [errorMsg, setErrorMsg] = useState("");
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const groupedItems = useMemo(() => {
    if (!preview) return [];
    const map = new Map<string, DingTalkPreviewItem[]>();
    for (const item of preview.items) {
      const list = map.get(item.category) || [];
      list.push(item);
      map.set(item.category, list);
    }
    return Array.from(map.entries()).map(([category, items]) => ({ category, items }));
  }, [preview]);

  if (!open) return null;

  const applyPreview = (res: DingTalkPreviewResponse) => {
    setPreview(res);
    setErrorMsg("");
    const recKeys = new Set(res.items.filter((x) => x.recommended).map((x) => x.key));
    setSelectedKeys(recKeys);
    setExpandedCat(new Set(res.categories.slice(0, 6).map((c) => c.name)));
  };

  const handleReset = () => {
    setPreview(null);
    setSelectedKeys(new Set());
    setExpandedItem(new Set());
    setErrorMsg("");
  };

  const handleCopyScript = async () => {
    try {
      await navigator.clipboard.writeText(DINGTALK_COLLECTOR_SCRIPT);
      setCopiedScript(true);
      onToast("已复制钉钉采集脚本，请粘贴至钉钉审批管理后台浏览器控制台（F12）运行");
      setTimeout(() => setCopiedScript(false), 3000);
    } catch (_e) {
      const ta = document.createElement("textarea");
      ta.value = DINGTALK_COLLECTOR_SCRIPT;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      document.body.removeChild(ta);
      setCopiedScript(true);
      onToast("已复制钉钉采集脚本");
      setTimeout(() => setCopiedScript(false), 3000);
    }
  };

  const handleUploadFile = async (file: File | undefined) => {
    if (!file) return;
    setLoading(true);
    setErrorMsg("");
    try {
      const fd = new FormData();
      fd.append("file", file);
      const res = await api.request<DingTalkPreviewResponse>("/dingtalk/parse", {
        method: "POST",
        body: fd,
      });
      applyPreview(res);
      onToast(`解析成功：共识别 ${res.summary.category_count} 个分组、${res.summary.template_count} 个模板`);
    } catch (err: any) {
      setErrorMsg(err.message || "解析文件失败");
    } finally {
      setLoading(false);
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  };

  const handleFetchOpenApi = async () => {
    if (!appKey.trim() || !appSecret.trim()) {
      setErrorMsg("请输入完整的 AppKey 和 AppSecret");
      return;
    }
    setLoading(true);
    setErrorMsg("");
    try {
      const res = await api.request<DingTalkPreviewResponse>("/dingtalk/fetch-openapi", {
        method: "POST",
        body: JSON.stringify({ app_key: appKey.trim(), app_secret: appSecret.trim() }),
      });
      applyPreview(res);
      onToast(`在线拉取成功：共获取 ${res.summary.template_count} 个模板`);
    } catch (err: any) {
      setErrorMsg(err.message || "在线拉取钉钉模板失败");
    } finally {
      setLoading(false);
    }
  };

  const toggleGroup = (items: DingTalkPreviewItem[]) => {
    const allSel = items.every((x) => selectedKeys.has(x.key));
    const next = new Set(selectedKeys);
    for (const it of items) {
      if (allSel) next.delete(it.key);
      else next.add(it.key);
    }
    setSelectedKeys(next);
  };

  const toggleItem = (key: string) => {
    const next = new Set(selectedKeys);
    if (next.has(key)) next.delete(key);
    else next.add(key);
    setSelectedKeys(next);
  };

  const handleCommit = async () => {
    if (!preview) return;
    const picked = preview.items.filter((x) => selectedKeys.has(x.key));
    if (!picked.length) {
      onToast("请至少勾选 1 个要导入的审批模板");
      return;
    }
    setCommitting(true);
    setErrorMsg("");
    try {
      const res = await api.request<{
        created_categories: string[];
        created_count: number;
        updated_count: number;
        skipped_count: number;
        disabled_builtins: string[];
        failed_items: { name: string; reason: string }[];
      }>("/dingtalk/commit", {
        method: "POST",
        body: JSON.stringify({
          items: picked,
          default_status: defaultStatus,
          conflict_mode: conflictMode,
          disable_replaced_builtin: disableBuiltin,
        }),
      });
      const msgParts = [`新增 ${res.created_count} 个`];
      if (res.updated_count > 0) msgParts.push(`更新 ${res.updated_count} 个`);
      if (res.created_categories.length > 0) msgParts.push(`新建分组 ${res.created_categories.length} 个`);
      if (res.disabled_builtins.length > 0) msgParts.push(`已停用同名示例模板 ${res.disabled_builtins.length} 个`);
      if (res.skipped_count > 0) msgParts.push(`跳过 ${res.skipped_count} 个`);
      if (res.failed_items.length > 0) msgParts.push(`失败 ${res.failed_items.length} 个`);
      onToast(`钉钉模板导入完成：${msgParts.join("，")}`);
      handleReset();
      onImported();
      onClose();
    } catch (err: any) {
      setErrorMsg(err.message || "批量导入失败");
    } finally {
      setCommitting(false);
    }
  };

  return (
    <div className="oa-modal-mask" onClick={onClose}>
      <div
        className="oa-modal"
        style={{ maxWidth: 920, width: "95%", maxHeight: "90vh", display: "flex", flexDirection: "column" }}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="oa-modal-header">
          <div style={{ display: "flex", alignItems: "center", gap: 8, fontWeight: 700, fontSize: 16 }}>
            <FileJson size={18} color="#2563EB" />
            从钉钉批量导入审批模板
          </div>
          <button type="button" className="oa-btn oa-btn-sm" onClick={onClose} title="关闭">
            <X size={15} />
          </button>
        </div>

        <div className="oa-modal-body" style={{ overflowY: "auto", flex: 1, display: "flex", flexDirection: "column", gap: 14 }}>
          {errorMsg && (
            <div
              style={{
                display: "flex",
                alignItems: "flex-start",
                gap: 8,
                padding: "10px 12px",
                borderRadius: 8,
                background: "#FEF2F2",
                border: "1px solid #FECACA",
                color: "#B91C1C",
                fontSize: 13,
              }}
            >
              <AlertCircle size={16} style={{ flexShrink: 0, marginTop: 1 }} />
              <span>{errorMsg}</span>
            </div>
          )}

          {!preview ? (
            <>
              {/* 数据源模式切换 */}
              <div style={{ display: "flex", gap: 8 }}>
                <button
                  type="button"
                  className={`oa-btn ${sourceMode === "file" ? "oa-btn-primary" : ""}`}
                  onClick={() => setSourceMode("file")}
                >
                  <Upload size={15} /> 上传采集包 / HAR 文件（推荐 · 免API权限）
                </button>
                <button
                  type="button"
                  className={`oa-btn ${sourceMode === "openapi" ? "oa-btn-primary" : ""}`}
                  onClick={() => setSourceMode("openapi")}
                >
                  <KeyRound size={15} /> 开放平台 API 在线拉取（备用）
                </button>
              </div>

              {sourceMode === "file" ? (
                <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                  {/* 采集脚本引导卡片 */}
                  <div
                    style={{
                      background: "#F4F8FD",
                      border: "1px solid #C5DDF8",
                      borderRadius: 10,
                      padding: 14,
                    }}
                  >
                    <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 10, flexWrap: "wrap", marginBottom: 8 }}>
                      <strong style={{ color: "#1E3A5F", fontSize: 14 }}>
                        方法一（最省心）：使用内置脚本在钉钉审批后台一键导出 .json
                      </strong>
                      <button
                        type="button"
                        className="oa-btn oa-btn-sm oa-btn-primary"
                        onClick={handleCopyScript}
                      >
                        {copiedScript ? <Check size={14} /> : <Copy size={14} />}
                        {copiedScript ? "已复制脚本" : "一键复制采集脚本"}
                      </button>
                    </div>
                    <ol style={{ margin: 0, paddingLeft: 18, fontSize: 13, color: "#334155", lineHeight: 1.75 }}>
                      <li>用电脑浏览器登录钉钉管理后台 → 进入「<strong>OA审批 → 审批管理</strong>」（看到全部分组卡片页面）。</li>
                      <li>按键盘 <strong>F12</strong> 打开控制台（Console）；如提示安全限制，输入 <code>allow pasting</code> 回车，再粘贴运行上面复制的脚本。</li>
                      <li>页面右上角出现「<strong>恩普OA · 钉钉模板采集助手</strong>」悬浮窗 → <strong>按 F5 刷新前先点开需要保留的模板</strong>（或直接点「下载 JSON」），然后把下载的文件上传到下方。</li>
                    </ol>
                  </div>

                  {/* HAR 零代码备选说明 */}
                  <div
                    style={{
                      background: "#FFFBEB",
                      border: "1px solid #FDE68A",
                      borderRadius: 10,
                      padding: "10px 14px",
                      fontSize: 12.5,
                      color: "#92400E",
                      lineHeight: 1.65,
                    }}
                  >
                    <strong>方法二（不想粘贴脚本？零代码导出 .har）：</strong>
                    在钉钉审批管理页面按 <strong>F12 → 网络（Network）→ 勾选「保留日志」→ 刷新页面并逐个点开想迁移的模板</strong> → 右键请求列表选择 <strong>「将所有内容另存为 HAR」</strong>，直接上传该 <code>.har</code> 文件即可自动提取全部表单与流程树！
                  </div>

                  {/* 拖拽上传区域 */}
                  <div
                    onDragOver={(e) => e.preventDefault()}
                    onDrop={(e) => {
                      e.preventDefault();
                      handleUploadFile(e.dataTransfer.files?.[0]);
                    }}
                    onClick={() => fileInputRef.current?.click()}
                    style={{
                      border: "2px dashed #93C5FD",
                      borderRadius: 12,
                      padding: "36px 20px",
                      textAlign: "center",
                      background: "#F8FBFF",
                      cursor: "pointer",
                    }}
                  >
                    <input
                      ref={fileInputRef}
                      type="file"
                      accept=".json,.har,application/json"
                      style={{ display: "none" }}
                      onChange={(e) => handleUploadFile(e.target.files?.[0])}
                    />
                    {loading ? (
                      <div style={{ color: "#2563EB", fontWeight: 600 }}>
                        <Loader2 size={28} style={{ marginBottom: 8 }} />
                        <div>正在解析钉钉审批模板与流程分支...</div>
                      </div>
                    ) : (
                      <>
                        <Download size={28} color="#2563EB" style={{ marginBottom: 8 }} />
                        <div style={{ fontWeight: 700, fontSize: 15, color: "#1E3A5F" }}>
                          点击选择或拖拽上传 .json / .har 文件
                        </div>
                        <div style={{ fontSize: 12.5, color: "#64748B", marginTop: 4 }}>
                          自动识别分组、表单控件、明细子表、条件分支，并默认跳过「智能财务」冗余套件（上限 50MB）
                        </div>
                      </>
                    )}
                  </div>
                </div>
              ) : (
                <div style={{ display: "flex", flexDirection: "column", gap: 12, padding: 6 }}>
                  <div style={{ fontSize: 13, color: "#475569", lineHeight: 1.6 }}>
                    如贵司已在钉钉开放平台（open.dingtalk.com）创建企业内部应用并开通 <code>Workflow.Form.Read</code>（工作流模板读权限），可直接填写凭据在线拉取全部审批表单。注：公开 API 不返回复杂条件分支树。
                  </div>
                  <div>
                    <label className="oa-label">AppKey</label>
                    <input
                      className="oa-input"
                      placeholder="请输入钉钉企业内部应用 AppKey"
                      value={appKey}
                      onChange={(e) => setAppKey(e.target.value)}
                    />
                  </div>
                  <div>
                    <label className="oa-label">AppSecret</label>
                    <input
                      type="password"
                      className="oa-input"
                      placeholder="请输入钉钉企业内部应用 AppSecret"
                      value={appSecret}
                      onChange={(e) => setAppSecret(e.target.value)}
                    />
                  </div>
                  <div>
                    <button
                      type="button"
                      className="oa-btn oa-btn-primary"
                      disabled={loading}
                      onClick={handleFetchOpenApi}
                    >
                      {loading ? "正在连接钉钉拉取..." : "在线拉取全部审批模板"}
                    </button>
                  </div>
                </div>
              )}
            </>
          ) : (
            <>
              {/* 解析结果统计条 */}
              <div
                style={{
                  display: "grid",
                  gridTemplateColumns: "repeat(auto-fit, minmax(135px, 1fr))",
                  gap: 10,
                }}
              >
                <div style={{ background: "#F8FAFC", border: "1px solid #E2E8F0", borderRadius: 8, padding: "8px 12px" }}>
                  <div style={{ fontSize: 11.5, color: "#64748B" }}>识别分组</div>
                  <div style={{ fontSize: 20, fontWeight: 700, color: "#0F172A" }}>{preview.summary.category_count}</div>
                </div>
                <div style={{ background: "#F8FAFC", border: "1px solid #E2E8F0", borderRadius: 8, padding: "8px 12px" }}>
                  <div style={{ fontSize: 11.5, color: "#64748B" }}>模板总数 / 已勾选</div>
                  <div style={{ fontSize: 20, fontWeight: 700, color: "#2563EB" }}>
                    {selectedKeys.size} / {preview.summary.template_count}
                  </div>
                </div>
                <div style={{ background: "#F8FAFC", border: "1px solid #E2E8F0", borderRadius: 8, padding: "8px 12px" }}>
                  <div style={{ fontSize: 11.5, color: "#64748B" }}>完整表单 / 含流程树</div>
                  <div style={{ fontSize: 20, fontWeight: 700, color: "#059669" }}>
                    {preview.summary.full_schema_count} / {preview.summary.full_process_count}
                  </div>
                </div>
                <div style={{ background: "#FFFBEB", border: "1px solid #FDE68A", borderRadius: 8, padding: "8px 12px" }}>
                  <div style={{ fontSize: 11.5, color: "#92400E" }}>待核对原审批人节点</div>
                  <div style={{ fontSize: 20, fontWeight: 700, color: "#B45309" }}>
                    {preview.summary.unmatched_assignee_nodes}
                  </div>
                </div>
              </div>

              {/* 快捷操作条 */}
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
                <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                  <button
                    type="button"
                    className="oa-btn oa-btn-sm oa-btn-primary"
                    onClick={() => setSelectedKeys(new Set(preview.items.filter((x) => x.recommended).map((x) => x.key)))}
                  >
                    仅选核心业务推荐项 ({preview.summary.recommended_count})
                  </button>
                  <button
                    type="button"
                    className="oa-btn oa-btn-sm"
                    onClick={() => setSelectedKeys(new Set(preview.items.map((x) => x.key)))}
                  >
                    全选
                  </button>
                  <button
                    type="button"
                    className="oa-btn oa-btn-sm"
                    onClick={() => setSelectedKeys(new Set())}
                  >
                    清空
                  </button>
                </div>
                <button type="button" className="oa-btn oa-btn-sm" onClick={handleReset}>
                  重新选择文件
                </button>
              </div>

              {/* 按分组勾选预览列表 */}
              <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                {groupedItems.map(({ category, items }) => {
                  const isOpen = expandedCat.has(category);
                  const selCnt = items.filter((x) => selectedKeys.has(x.key)).length;
                  const allSel = selCnt === items.length && items.length > 0;
                  return (
                    <div
                      key={category}
                      style={{ border: "1px solid #E2E8F0", borderRadius: 10, overflow: "hidden", background: "#fff" }}
                    >
                      <div
                        style={{
                          display: "flex",
                          alignItems: "center",
                          justifyContent: "space-between",
                          padding: "9px 12px",
                          background: "#F8FAFC",
                          cursor: "pointer",
                        }}
                        onClick={() => {
                          const next = new Set(expandedCat);
                          if (next.has(category)) next.delete(category);
                          else next.add(category);
                          setExpandedCat(next);
                        }}
                      >
                        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                          {isOpen ? <ChevronDown size={15} /> : <ChevronRight size={15} />}
                          <input
                            type="checkbox"
                            checked={allSel}
                            onClick={(e) => e.stopPropagation()}
                            onChange={() => toggleGroup(items)}
                          />
                          <Layers size={14} color="#4A90E2" />
                          <strong style={{ fontSize: 13.5 }}>{category}</strong>
                          <span style={{ fontSize: 12, color: "#64748B" }}>
                            ({selCnt}/{items.length})
                          </span>
                        </div>
                        {items.every((x) => !x.recommended) && (
                          <span className="oa-tag oa-tag-CANCELED" style={{ fontSize: 11 }}>
                            默认跳过套件组
                          </span>
                        )}
                      </div>

                      {isOpen && (
                        <div style={{ display: "flex", flexDirection: "column" }}>
                          {items.map((it) => {
                            const checked = selectedKeys.has(it.key);
                            const detailOpen = expandedItem.has(it.key);
                            return (
                              <div
                                key={it.key}
                                style={{
                                  borderTop: "1px solid #F1F5F9",
                                  padding: "9px 14px",
                                  background: checked ? "#FFFFFF" : "#FAFAFA",
                                  opacity: checked ? 1 : 0.72,
                                }}
                              >
                                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}>
                                  <div style={{ display: "flex", alignItems: "center", gap: 8, flex: 1, minWidth: 220 }}>
                                    <input
                                      type="checkbox"
                                      checked={checked}
                                      onChange={() => toggleItem(it.key)}
                                    />
                                    <span style={{ fontWeight: 600, fontSize: 13.5 }}>{it.name}</span>
                                    <span className="oa-tag oa-tag-RUNNING" style={{ fontSize: 11 }}>
                                      {it.has_full_schema ? `${it.field_count} 个字段` : "通用3字段"}
                                    </span>
                                    {it.has_full_process ? (
                                      <span className="oa-tag oa-tag-APPROVED" style={{ fontSize: 11 }}>
                                        含原流程{it.branch_count > 0 ? `(${it.branch_count}分支)` : ""}
                                      </span>
                                    ) : (
                                      <span className="oa-tag oa-tag-CANCELED" style={{ fontSize: 11 }}>
                                        默认主管流
                                      </span>
                                    )}
                                    {it.unmatched_assignees > 0 && (
                                      <span className="oa-tag oa-tag-RETURNED" style={{ fontSize: 11 }}>
                                        {it.unmatched_assignees} 节点待核对人
                                      </span>
                                    )}
                                    {it.conflict && (
                                      <span className="oa-tag" style={{ background: "#FEF3C7", color: "#92400E", fontSize: 11 }}>
                                        {it.conflict.is_builtin ? "同名内置示例" : "同名已存在"}
                                      </span>
                                    )}
                                  </div>
                                  <button
                                    type="button"
                                    className="oa-btn oa-btn-sm"
                                    style={{ padding: "2px 8px", fontSize: 11.5 }}
                                    onClick={() => {
                                      const next = new Set(expandedItem);
                                      if (next.has(it.key)) next.delete(it.key);
                                      else next.add(it.key);
                                      setExpandedItem(next);
                                    }}
                                  >
                                    {detailOpen ? "收起" : "明细"}
                                  </button>
                                </div>
                                {it.skip_reason && !checked && (
                                  <div style={{ fontSize: 11.5, color: "#64748B", marginLeft: 24, marginTop: 4 }}>
                                    提示：{it.skip_reason}
                                  </div>
                                )}
                                {detailOpen && (
                                  <div style={{ marginLeft: 24, marginTop: 8, padding: 8, background: "#F8FAFC", borderRadius: 6, fontSize: 12, color: "#475569" }}>
                                    <div>
                                      <strong>识别字段：</strong>
                                      {it.field_labels.length ? it.field_labels.join("、") : "通用表单字段"}
                                    </div>
                                    {it.warnings.length > 0 && (
                                      <div style={{ marginTop: 4, color: "#B45309" }}>
                                        <strong>转换提示：</strong>
                                        {it.warnings.join("；")}
                                      </div>
                                    )}
                                  </div>
                                )}
                              </div>
                            );
                          })}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>

              {/* 底部导入策略选项 */}
              <div
                style={{
                  background: "#F4F8FD",
                  border: "1px solid #C5DDF8",
                  borderRadius: 10,
                  padding: "10px 14px",
                  display: "flex",
                  flexDirection: "column",
                  gap: 8,
                  fontSize: 13,
                }}
              >
                <div style={{ display: "flex", alignItems: "center", gap: 16, flexWrap: "wrap" }}>
                  <strong>导入后初始状态：</strong>
                  <label style={{ display: "inline-flex", alignItems: "center", gap: 5, cursor: "pointer" }}>
                    <input
                      type="radio"
                      checked={defaultStatus === 0}
                      onChange={() => setDefaultStatus(0)}
                    />
                    先设为「已停用」（核对审批人后启用，推荐）
                  </label>
                  <label style={{ display: "inline-flex", alignItems: "center", gap: 5, cursor: "pointer" }}>
                    <input
                      type="radio"
                      checked={defaultStatus === 1}
                      onChange={() => setDefaultStatus(1)}
                    />
                    直接设为「已启用」
                  </label>
                </div>
                <div style={{ display: "flex", alignItems: "center", gap: 16, flexWrap: "wrap" }}>
                  <strong>同名模板处理：</strong>
                  <label style={{ display: "inline-flex", alignItems: "center", gap: 5, cursor: "pointer" }}>
                    <input
                      type="radio"
                      checked={conflictMode === "overwrite"}
                      onChange={() => setConflictMode("overwrite")}
                    />
                    覆盖更新（推荐）
                  </label>
                  <label style={{ display: "inline-flex", alignItems: "center", gap: 5, cursor: "pointer" }}>
                    <input
                      type="radio"
                      checked={conflictMode === "skip"}
                      onChange={() => setConflictMode("skip")}
                    />
                    跳过同名模板
                  </label>
                  <label style={{ display: "inline-flex", alignItems: "center", gap: 5, cursor: "pointer" }}>
                    <input
                      type="radio"
                      checked={conflictMode === "copy"}
                      onChange={() => setConflictMode("copy")}
                    />
                    另存为新模板
                  </label>
                  <label style={{ display: "inline-flex", alignItems: "center", gap: 5, cursor: "pointer", marginLeft: 8 }}>
                    <input
                      type="checkbox"
                      checked={disableBuiltin}
                      onChange={(e) => setDisableBuiltin(e.target.checked)}
                    />
                    自动停用系统自带的同名示例模板
                  </label>
                </div>
              </div>
            </>
          )}
        </div>

        <div className="oa-modal-footer">
          <button type="button" className="oa-btn" onClick={onClose}>
            取消
          </button>
          {preview && (
            <button
              type="button"
              className="oa-btn oa-btn-primary"
              disabled={committing || selectedKeys.size === 0}
              onClick={handleCommit}
            >
              <CheckCircle2 size={15} />
              {committing ? "正在批量导入..." : `一键导入已选模板 (${selectedKeys.size})`}
            </button>
          )}
        </div>
      </div>
    </div>
  );
};
