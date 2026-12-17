import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertCircle,
  ArrowLeft,
  Award,
  Ban,
  Bell,
  Briefcase,
  Building2,
  Calendar,
  Car,
  Check,
  CheckCircle2,
  Clock,
  Copy,
  CornerUpLeft,
  DollarSign,
  FileCheck,
  FileText,
  Filter,
  Forward,
  Layers,
  MessageSquare,
  Paperclip,
  PenTool,
  Plus,
  Printer,
  RefreshCw,
  Search,
  Send,
  ShoppingBag,
  Upload,
  UserPlus,
  Users,
  X,
  XCircle,
} from "lucide-react";
import { OaApiClient } from "../api";
import {
  AttachmentItem,
  DeptNode,
  MemberProfile,
  PreviewNodeItem,
  UserContextResponse,
  WfInstanceBrief,
  WfInstanceFullDetail,
  WfTemplateBrief,
  WfTemplateDetail,
} from "../types";
import { DynamicFormRenderer } from "./DynamicFormRenderer";
import { MemberPickerModal } from "./OrgPickerModal";
import { SignaturePadModal } from "./SignaturePadModal";

export interface ApprovalWorkspaceProps {
  api: OaApiClient;
  userCtx: UserContextResponse;
  members: MemberProfile[];
  deptTree: DeptNode[];
  initialInstanceId?: number;
  onRefreshContext: () => void;
  onToast: (msg: string) => void;
}

type QuickTabKey = "new" | "todo" | "done" | "initiated" | "cc";

interface TemplateGroup {
  category_id: number;
  category_code: string;
  category_name: string;
  templates: WfTemplateBrief[];
}

type ActionModalType =
  | null
  | "approve"
  | "reject"
  | "return"
  | "transfer"
  | "admin_intervene"
  | "add_sign"
  | "urge"
  | "cancel"
  | "comment";

const ACTION_LABELS: Record<string, { text: string; color: string; bg: string }> = {
  SUBMIT: { text: "发起申请", color: "#2563EB", bg: "#EBF4FD" },
  RESUBMIT: { text: "修改重提", color: "#2563EB", bg: "#EBF4FD" },
  APPROVE: { text: "审批同意", color: "#059669", bg: "#ECFDF5" },
  AUTO_PASS: { text: "自动通过", color: "#059669", bg: "#ECFDF5" },
  REJECT: { text: "审批驳回", color: "#DC2626", bg: "#FEF2F2" },
  RETURN: { text: "退回修改", color: "#D97706", bg: "#FFFBEB" },
  TRANSFER: { text: "转交他人", color: "#4A90E2", bg: "#EBF4FD" },
  ADMIN_TRANSFER: { text: "管理员干预转交", color: "#7C3AED", bg: "#F5F3FF" },
  ADD_SIGN: { text: "审批加签", color: "#4A90E2", bg: "#EBF4FD" },
  CANCEL: { text: "撤回申请", color: "#64748B", bg: "#F1F5F9" },
  URGE: { text: "催办提醒", color: "#D97706", bg: "#FFFBEB" },
  COMMENT: { text: "发表评论", color: "#52657A", bg: "#F1F5F9" },
  CC: { text: "自动抄送", color: "#0284C7", bg: "#E0F2FE" },
};

const MULTI_MODE_LABELS: Record<string, string> = {
  AND: "会签（需全员同意）",
  OR: "或签（任一人同意即可）",
  SEQ: "依次审批",
  SINGLE: "单人",
};

function formatDateTime(iso: string): string {
  if (!iso) return "-";
  const cleaned = iso.replace("T", " ");
  return cleaned.length > 16 ? cleaned.slice(0, 16) : cleaned;
}

function renderTemplateIcon(iconName: string, size = 20): React.ReactNode {
  const key = (iconName || "").toLowerCase();
  if (key.includes("calendar") || key.includes("leave") || key.includes("clock")) {
    return <Calendar size={size} />;
  }
  if (key.includes("dollar") || key.includes("money") || key.includes("coins") || key.includes("wallet") || key.includes("receipt")) {
    return <DollarSign size={size} />;
  }
  if (key.includes("shop") || key.includes("cart") || key.includes("bag") || key.includes("package")) {
    return <ShoppingBag size={size} />;
  }
  if (key.includes("car") || key.includes("plane") || key.includes("trip") || key.includes("map")) {
    return <Car size={size} />;
  }
  if (key.includes("award") || key.includes("seal") || key.includes("stamp") || key.includes("shield")) {
    return <Award size={size} />;
  }
  if (key.includes("user") || key.includes("person")) {
    return <UserPlus size={size} />;
  }
  if (key.includes("briefcase") || key.includes("work")) {
    return <Briefcase size={size} />;
  }
  return <FileCheck size={size} />;
}

function getWatermarkColor(status: string): string {
  switch (status) {
    case "APPROVED":
      return "#059669";
    case "REJECTED":
      return "#DC2626";
    case "RETURNED":
      return "#D97706";
    case "CANCELED":
      return "#64748B";
    default:
      return "#2563EB";
  }
}

export const ApprovalWorkspace: React.FC<ApprovalWorkspaceProps> = ({
  api,
  userCtx,
  members,
  deptTree,
  initialInstanceId,
  onRefreshContext,
  onToast,
}) => {
  const [activeTab, setActiveTab] = useState<QuickTabKey>(() =>
    userCtx.badges.pending_todo > 0 ? "todo" : "new"
  );

  // 模板分组与搜索
  const [templateGroups, setTemplateGroups] = useState<TemplateGroup[]>([]);
  const [loadingTemplates, setLoadingTemplates] = useState(false);
  const [tplKeyword, setTplKeyword] = useState("");

  // 发起审批页状态
  const [activeTemplate, setActiveTemplate] = useState<WfTemplateDetail | null>(null);
  const [initiateDeptId, setInitiateDeptId] = useState<number>(
    userCtx.profile.primary_dept_id || userCtx.profile.depts[0]?.dept_id || 0
  );
  const [initiateFormData, setInitiateFormData] = useState<Record<string, any>>({});
  const [applicantSelected, setApplicantSelected] = useState<Record<string, string[]>>({});
  const [previewNodes, setPreviewNodes] = useState<PreviewNodeItem[]>([]);
  const [loadingPreview, setLoadingPreview] = useState(false);
  const [submittingNew, setSubmittingNew] = useState(false);
  const [myApprovedInstances, setMyApprovedInstances] = useState<WfInstanceBrief[]>([]);
  const [selectingPreviewNode, setSelectingPreviewNode] = useState<PreviewNodeItem | null>(null);

  // 列表视图状态
  const [instances, setInstances] = useState<WfInstanceBrief[]>([]);
  const [loadingList, setLoadingList] = useState(false);
  const [listKeyword, setListKeyword] = useState("");
  const [listStatus, setListStatus] = useState("");
  const [ccUnreadOnly, setCcUnreadOnly] = useState(false);

  // 审批单详情状态
  const [detail, setDetail] = useState<WfInstanceFullDetail | null>(null);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [detailFormData, setDetailFormData] = useState<Record<string, any>>({});
  const [resubmitComment, setResubmitComment] = useState("");

  // 底部审批操作弹窗与控件状态
  const [actionModal, setActionModal] = useState<ActionModalType>(null);
  const [actionComment, setActionComment] = useState("");
  const [actionAttachments, setActionAttachments] = useState<AttachmentItem[]>([]);
  const [uploadingActionFile, setUploadingActionFile] = useState(false);
  const [returnTargetNodeId, setReturnTargetNodeId] = useState("START");
  const [transferTargetUid, setTransferTargetUid] = useState("");
  const [showTransferPicker, setShowTransferPicker] = useState(false);
  const [addSignUids, setAddSignUids] = useState<string[]>([]);
  const [addSignPosition, setAddSignPosition] = useState<"BEFORE" | "AFTER">("BEFORE");
  const [addSignMultiMode, setAddSignMultiMode] = useState<"AND" | "OR" | "SEQ">("AND");
  const [showAddSignPicker, setShowAddSignPicker] = useState(false);
  const [showSignatureModal, setShowSignatureModal] = useState(false);
  const [submittingAction, setSubmittingAction] = useState(false);

  const handledInitialIdRef = useRef<number>(0);

  const memberMap = useMemo(() => new Map(members.map((m) => [m.uid, m])), [members]);

  const userDepts = useMemo(() => {
    const flatMap = new Map<number, string>();
    const walk = (nodes: DeptNode[]) => {
      for (const n of nodes) {
        flatMap.set(n.id, n.name);
        if (n.children?.length) walk(n.children);
      }
    };
    walk(deptTree);

    if (userCtx.profile.depts && userCtx.profile.depts.length > 0) {
      return userCtx.profile.depts.map((d) => ({
        dept_id: d.dept_id,
        dept_name: d.dept_name || flatMap.get(d.dept_id) || `部门#${d.dept_id}`,
        is_primary: d.is_primary,
      }));
    }
    if (userCtx.profile.primary_dept_id) {
      return [
        {
          dept_id: userCtx.profile.primary_dept_id,
          dept_name:
            userCtx.profile.primary_dept_name ||
            flatMap.get(userCtx.profile.primary_dept_id) ||
            `部门#${userCtx.profile.primary_dept_id}`,
          is_primary: 1,
        },
      ];
    }
    return [];
  }, [userCtx.profile, deptTree]);

  // 加载审批模板宫格
  const loadTemplates = useCallback(async () => {
    setLoadingTemplates(true);
    try {
      const res = await api.request<{ groups: TemplateGroup[]; items: WfTemplateBrief[] }>("/templates");
      setTemplateGroups(res.groups || []);
    } catch (err: any) {
      onToast(err.message || "加载审批模板失败");
    } finally {
      setLoadingTemplates(false);
    }
  }, [api, onToast]);

  // 加载审批单列表
  const loadInstances = useCallback(
    async (tab: QuickTabKey, kw: string, status: string, unreadOnly: boolean) => {
      if (tab === "new") return;
      setLoadingList(true);
      try {
        const qs = new URLSearchParams({ scope: tab, limit: "100" });
        if (status) qs.set("status", status);
        if (kw.trim()) qs.set("keyword", kw.trim());
        if (tab === "cc" && unreadOnly) qs.set("unread_only", "true");
        const res = await api.request<{ items: WfInstanceBrief[]; total: number }>(
          `/instances?${qs.toString()}`
        );
        setInstances(res.items || []);
      } catch (err: any) {
        onToast(err.message || "加载审批列表失败");
      } finally {
        setLoadingList(false);
      }
    },
    [api, onToast]
  );

  // 打开审批单详情
  const openInstanceDetail = useCallback(
    async (instanceId: number) => {
      if (!instanceId || instanceId <= 0) return;
      setLoadingDetail(true);
      try {
        const res = await api.request<WfInstanceFullDetail>(`/instances/${instanceId}`);
        setDetail(res);
        setDetailFormData(JSON.parse(JSON.stringify(res.instance.form_data || {})));
        setResubmitComment("");
        setActiveTemplate(null);
        onRefreshContext();
      } catch (err: any) {
        onToast(err.message || "获取审批单详情失败");
      } finally {
        setLoadingDetail(false);
      }
    },
    [api, onRefreshContext, onToast]
  );

  // 初始化或外部传入 initialInstanceId 自动打开详情
  useEffect(() => {
    if (
      initialInstanceId &&
      initialInstanceId > 0 &&
      handledInitialIdRef.current !== initialInstanceId
    ) {
      handledInitialIdRef.current = initialInstanceId;
      openInstanceDetail(initialInstanceId);
    }
  }, [initialInstanceId, openInstanceDetail]);

  // 切换顶部胶囊时加载对应数据
  useEffect(() => {
    if (activeTab === "new") {
      loadTemplates();
    } else {
      loadInstances(activeTab, listKeyword, listStatus, ccUnreadOnly);
    }
  }, [activeTab, listStatus, ccUnreadOnly, loadTemplates, loadInstances]);

  // 点击模板进入新发起页（支持携带复制的历史表单数据）
  const startInitiateTemplate = async (
    templateId: number,
    prefillFormData?: Record<string, any>,
    prefillSelected?: Record<string, string[]>,
    prefillDeptId?: number
  ) => {
    try {
      const [tplDetail, approvedRes] = await Promise.all([
        api.request<WfTemplateDetail>(`/templates/${templateId}`),
        api
          .request<{ items: WfInstanceBrief[] }>("/instances?scope=initiated&status=APPROVED&limit=50")
          .catch(() => ({ items: [] })),
      ]);
      const defaultDept =
        prefillDeptId && userDepts.some((d) => d.dept_id === prefillDeptId)
          ? prefillDeptId
          : userCtx.profile.primary_dept_id || userDepts[0]?.dept_id || 0;

      setMyApprovedInstances(approvedRes.items || []);
      setDetail(null);
      setActiveTab("new");
      setInitiateDeptId(defaultDept);
      setInitiateFormData(prefillFormData ? JSON.parse(JSON.stringify(prefillFormData)) : {});
      setApplicantSelected(prefillSelected ? JSON.parse(JSON.stringify(prefillSelected)) : {});
      setPreviewNodes([]);
      setActiveTemplate(tplDetail);
    } catch (err: any) {
      onToast(err.message || "加载模板定义失败");
    }
  };

  // 填写表单或切换发起部门/自选审批人时，防抖实时推演流程时间轴
  useEffect(() => {
    if (!activeTemplate) return;
    let cancelled = false;
    const timer = window.setTimeout(async () => {
      setLoadingPreview(true);
      try {
        const res = await api.request<{
          enriched_form_data: Record<string, any>;
          preview_nodes: PreviewNodeItem[];
        }>(`/templates/${activeTemplate.id}/preview`, {
          method: "POST",
          body: JSON.stringify({
            dept_id: initiateDeptId,
            form_data: initiateFormData,
            applicant_selected: applicantSelected,
          }),
        });
        if (!cancelled) {
          setPreviewNodes(res.preview_nodes || []);
        }
      } catch (_err) {
        // 预览在输入不完整时静默容错
      } finally {
        if (!cancelled) {
          setLoadingPreview(false);
        }
      }
    }, 280);

    return () => {
      cancelled = true;
      window.clearTimeout(timer);
    };
  }, [activeTemplate, initiateDeptId, initiateFormData, applicantSelected, api]);

  // 提交新审批单
  const handleSubmitNewInstance = async () => {
    if (!activeTemplate) return;
    for (const w of activeTemplate.form_schema) {
      if (!w.required || w.type === "notice") continue;
      const v = initiateFormData[w.key];
      const empty =
        v === undefined ||
        v === null ||
        v === "" ||
        (Array.isArray(v) && (v.length === 0 || (w.type === "date_range" && (!v[0] || !v[1]))));
      if (empty) {
        onToast(`请完整填写必填项：「${w.label}」`);
        return;
      }
    }
    for (const pn of previewNodes) {
      if (
        pn.node_type === "APPROVAL" &&
        pn.assignee_type === "INITIATOR_SELECT" &&
        pn.assignees.length === 0
      ) {
        onToast(`请为节点「${pn.node_name}」选择审批人`);
        return;
      }
    }

    setSubmittingNew(true);
    try {
      const created = await api.request<WfInstanceBrief>("/instances", {
        method: "POST",
        body: JSON.stringify({
          template_id: activeTemplate.id,
          dept_id: initiateDeptId,
          form_data: initiateFormData,
          applicant_selected: applicantSelected,
        }),
      });
      onToast(`提交成功，单号：${created.serial_no}`);
      setActiveTemplate(null);
      setActiveTab("initiated");
      onRefreshContext();
      await openInstanceDetail(created.id);
    } catch (err: any) {
      onToast(err.message || "提交审批申请失败");
    } finally {
      setSubmittingNew(false);
    }
  };

  // 上传审批操作/评论附件
  const handleUploadActionFiles = async (files: FileList | null) => {
    if (!files || files.length === 0) return;
    setUploadingActionFile(true);
    try {
      const added: AttachmentItem[] = [];
      for (const f of Array.from(files)) {
        const uploaded = await api.uploadFile(f);
        added.push(uploaded);
      }
      setActionAttachments((prev) => [...prev, ...added]);
    } catch (err: any) {
      onToast(err.message || "附件上传失败");
    } finally {
      setUploadingActionFile(false);
    }
  };

  const openActionDialog = (type: ActionModalType) => {
    setActionModal(type);
    setActionComment("");
    setActionAttachments([]);
    if (type === "return") {
      setReturnTargetNodeId(detail?.returnable_nodes?.[0]?.node_id || "START");
    }
    if (type === "transfer" || type === "admin_intervene") {
      setTransferTargetUid("");
    }
    if (type === "add_sign") {
      setAddSignUids([]);
      setAddSignPosition("BEFORE");
      setAddSignMultiMode("AND");
    }
  };

  // 收集当前节点 WRITE 字段到 form_patch
  const collectEditableFormPatch = (): Record<string, any> => {
    if (!detail) return {};
    const patch: Record<string, any> = {};
    for (const [key, perm] of Object.entries(detail.field_perms || {})) {
      if (perm === "WRITE" && key in detailFormData) {
        patch[key] = detailFormData[key];
      }
    }
    return patch;
  };

  // 执行审批同意（支持手写签名拦截）
  const executeApprove = async (signatureData = "") => {
    if (!detail) return;
    setSubmittingAction(true);
    try {
      await api.request(`/instances/${detail.instance.id}/approve`, {
        method: "POST",
        body: JSON.stringify({
          task_id: detail.my_pending_task_id,
          comment: actionComment.trim() || "同意",
          signature_data: signatureData,
          attachments: actionAttachments,
          form_patch: collectEditableFormPatch(),
        }),
      });
      setShowSignatureModal(false);
      setActionModal(null);
      onToast("已同意该审批申请");
      onRefreshContext();
      await openInstanceDetail(detail.instance.id);
    } catch (err: any) {
      onToast(err.message || "审批操作失败");
    } finally {
      setSubmittingAction(false);
    }
  };

  // 提交弹窗中的各类动作
  const handleConfirmModalAction = async () => {
    if (!detail || !actionModal) return;
    const instId = detail.instance.id;

    if (actionModal === "approve") {
      if (detail.template_settings?.requireSignature) {
        setShowSignatureModal(true);
        return;
      }
      await executeApprove("");
      return;
    }

    if ((actionModal === "transfer" || actionModal === "admin_intervene") && !transferTargetUid) {
      onToast("请先选择转交目标成员");
      return;
    }
    if (actionModal === "add_sign" && addSignUids.length === 0) {
      onToast("请至少选择 1 名加签审批人");
      return;
    }
    if (actionModal === "comment" && !actionComment.trim() && actionAttachments.length === 0) {
      onToast("请输入评论内容或上传附件");
      return;
    }

    setSubmittingAction(true);
    try {
      if (actionModal === "reject") {
        await api.request(`/instances/${instId}/reject`, {
          method: "POST",
          body: JSON.stringify({
            task_id: detail.my_pending_task_id,
            comment: actionComment.trim() || "不同意，予以驳回",
            attachments: actionAttachments,
          }),
        });
        onToast("已驳回该审批单");
      } else if (actionModal === "return") {
        await api.request(`/instances/${instId}/return`, {
          method: "POST",
          body: JSON.stringify({
            task_id: detail.my_pending_task_id,
            target_node_id: returnTargetNodeId || "START",
            comment: actionComment.trim() || "请补充修改后重新提交",
          }),
        });
        onToast("已退回该审批单");
      } else if (actionModal === "transfer" || actionModal === "admin_intervene") {
        await api.request(`/instances/${instId}/transfer`, {
          method: "POST",
          body: JSON.stringify({
            task_id: detail.my_pending_task_id,
            target_uid: transferTargetUid,
            comment: actionComment.trim(),
            admin_intervene: actionModal === "admin_intervene",
          }),
        });
        onToast("已成功转交审批任务");
      } else if (actionModal === "add_sign") {
        await api.request(`/instances/${instId}/add-sign`, {
          method: "POST",
          body: JSON.stringify({
            task_id: detail.my_pending_task_id,
            add_uids: addSignUids,
            position: addSignPosition,
            multi_mode: addSignMultiMode,
            comment: actionComment.trim(),
          }),
        });
        onToast(addSignPosition === "BEFORE" ? "已完成前加签" : "已完成后加签");
      } else if (actionModal === "urge") {
        await api.request(`/instances/${instId}/urge`, {
          method: "POST",
          body: JSON.stringify({ comment: actionComment.trim() }),
        });
        onToast("已向当前审批人发送催办卡片提醒");
      } else if (actionModal === "cancel") {
        await api.request(`/instances/${instId}/cancel`, {
          method: "POST",
          body: JSON.stringify({ comment: actionComment.trim() || "申请人主动撤回" }),
        });
        onToast("已撤回该审批申请");
      } else if (actionModal === "comment") {
        await api.request(`/instances/${instId}/comment`, {
          method: "POST",
          body: JSON.stringify({
            comment: actionComment.trim(),
            attachments: actionAttachments,
          }),
        });
        onToast("评论已发表");
      }

      setActionModal(null);
      onRefreshContext();
      await openInstanceDetail(instId);
    } catch (err: any) {
      onToast(err.message || "操作执行失败");
    } finally {
      setSubmittingAction(false);
    }
  };

  // 被退回后发起人原地编辑重新提交
  const handleResubmitReturned = async () => {
    if (!detail) return;
    setSubmittingAction(true);
    try {
      await api.request(`/instances/${detail.instance.id}/resubmit`, {
        method: "POST",
        body: JSON.stringify({
          form_data: detailFormData,
          applicant_selected: detail.instance.applicant_selected,
          comment: resubmitComment.trim() || "已修改表单内容并重新提交",
        }),
      });
      onToast("已重新提交审批");
      onRefreshContext();
      await openInstanceDetail(detail.instance.id);
    } catch (err: any) {
      onToast(err.message || "重新提交失败");
    } finally {
      setSubmittingAction(false);
    }
  };

  // 过滤后的模板分组
  const filteredGroups = useMemo(() => {
    const kw = tplKeyword.trim().toLowerCase();
    if (!kw) return templateGroups;
    return templateGroups
      .map((g) => ({
        ...g,
        templates: g.templates.filter(
          (t) =>
            t.name.toLowerCase().includes(kw) ||
            t.description.toLowerCase().includes(kw) ||
            t.category_name.toLowerCase().includes(kw)
        ),
      }))
      .filter((g) => g.templates.length > 0);
  }, [templateGroups, tplKeyword]);

  const switchQuickTab = (tab: QuickTabKey) => {
    setDetail(null);
    setActiveTemplate(null);
    setActiveTab(tab);
  };

  const isReturnedSelf = Boolean(
    detail &&
      detail.instance.status === "RETURNED" &&
      detail.instance.initiator_uid === userCtx.profile.uid
  );

  const hasWritableNodeFields = useMemo(() => {
    if (!detail || isReturnedSelf) return false;
    return Object.values(detail.field_perms || {}).some((p) => p === "WRITE");
  }, [detail, isReturnedSelf]);

  return (
    <div className="oa-container">
      {/* 顶部 5 个企业微信风切换入口胶囊 */}
      <div className="oa-quick-grid oa-no-print">
        <div
          className={`oa-quick-pill ${activeTab === "new" && !detail ? "active" : ""}`}
          onClick={() => switchQuickTab("new")}
        >
          <div>
            <div style={{ fontWeight: 700, fontSize: 15 }}>发起新审批</div>
            <div style={{ fontSize: 12, color: "#8798AD", marginTop: 2 }}>请假 / 报销 / 采购等</div>
          </div>
          <div
            style={{
              width: 34,
              height: 34,
              borderRadius: 9,
              background: "#EBF4FD",
              color: "#4A90E2",
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
            }}
          >
            <Plus size={18} />
          </div>
        </div>

        <div
          className={`oa-quick-pill ${activeTab === "todo" && !detail ? "active" : ""}`}
          onClick={() => switchQuickTab("todo")}
        >
          <div>
            <div style={{ display: "flex", alignItems: "center", gap: 6, fontWeight: 700, fontSize: 15 }}>
              <span>待我审批</span>
              {userCtx.badges.pending_todo > 0 && (
                <span className="oa-badge">{userCtx.badges.pending_todo}</span>
              )}
            </div>
            <div style={{ fontSize: 12, color: "#8798AD", marginTop: 2 }}>待处理审批任务</div>
          </div>
          <Clock size={20} color="#4A90E2" />
        </div>

        <div
          className={`oa-quick-pill ${activeTab === "done" && !detail ? "active" : ""}`}
          onClick={() => switchQuickTab("done")}
        >
          <div>
            <div style={{ fontWeight: 700, fontSize: 15 }}>我已审批</div>
            <div style={{ fontSize: 12, color: "#8798AD", marginTop: 2 }}>经我审批办结记录</div>
          </div>
          <CheckCircle2 size={20} color="#10B981" />
        </div>

        <div
          className={`oa-quick-pill ${activeTab === "initiated" && !detail ? "active" : ""}`}
          onClick={() => switchQuickTab("initiated")}
        >
          <div>
            <div style={{ display: "flex", alignItems: "center", gap: 6, fontWeight: 700, fontSize: 15 }}>
              <span>我发起的</span>
              {userCtx.badges.my_returned > 0 && (
                <span
                  className="oa-badge"
                  style={{ background: "#F59E0B" }}
                  title="有被退回待修改的申请"
                >
                  退回 {userCtx.badges.my_returned}
                </span>
              )}
            </div>
            <div style={{ fontSize: 12, color: "#8798AD", marginTop: 2 }}>
              {userCtx.badges.my_returned > 0
                ? `${userCtx.badges.my_returned} 单待修改重提`
                : `审批中 ${userCtx.badges.my_running || 0} 单`}
            </div>
          </div>
          <Send size={19} color="#4A90E2" />
        </div>

        <div
          className={`oa-quick-pill ${activeTab === "cc" && !detail ? "active" : ""}`}
          onClick={() => switchQuickTab("cc")}
        >
          <div>
            <div style={{ display: "flex", alignItems: "center", gap: 6, fontWeight: 700, fontSize: 15 }}>
              <span>抄送我的</span>
              {userCtx.badges.unread_cc > 0 && (
                <span className="oa-badge">{userCtx.badges.unread_cc}</span>
              )}
            </div>
            <div style={{ fontSize: 12, color: "#8798AD", marginTop: 2 }}>知会归档与查阅</div>
          </div>
          <Bell size={19} color="#4A90E2" />
        </div>
      </div>

      {/* ==================== 1. 审批单详情页视图 ==================== */}
      {loadingDetail ? (
        <div className="oa-card" style={{ padding: 48, textAlign: "center", color: "#8798AD" }}>
          正在加载审批单详情...
        </div>
      ) : detail ? (
        <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          {/* 顶部返回与工具栏 */}
          <div
            className="oa-card oa-no-print"
            style={{
              padding: "12px 18px",
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              flexWrap: "wrap",
              gap: 10,
            }}
          >
            <button
              className="oa-btn"
              onClick={() => {
                setDetail(null);
                if (activeTab !== "new") {
                  loadInstances(activeTab, listKeyword, listStatus, ccUnreadOnly);
                }
              }}
            >
              <ArrowLeft size={16} /> 返回{activeTab === "new" ? "模板中心" : "审批列表"}
            </button>

            <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
              <button
                className="oa-btn"
                onClick={() => openInstanceDetail(detail.instance.id)}
                title="刷新单据最新流转状态"
              >
                <RefreshCw size={15} /> 刷新
              </button>
              <button
                className="oa-btn"
                onClick={() =>
                  startInitiateTemplate(
                    detail.instance.template_id,
                    detail.instance.form_data,
                    detail.instance.applicant_selected,
                    detail.instance.initiator_dept_id
                  )
                }
              >
                <Copy size={15} /> 再次提交（复制本单）
              </button>
              {detail.template_settings?.enablePrint !== false && (
                <button className="oa-btn" onClick={() => window.print()}>
                  <Printer size={15} /> 打印审批单
                </button>
              )}
            </div>
          </div>

          {/* 单据头部与表单主体卡片 */}
          <div className="oa-card" style={{ position: "relative", overflow: "hidden" }}>
            {/* 右上角旋转状态印章 */}
            <div
              className="oa-watermark-stamp"
              style={{ color: getWatermarkColor(detail.instance.status) }}
            >
              {detail.instance.status_label}
            </div>

            <div
              style={{
                display: "flex",
                alignItems: "flex-start",
                gap: 14,
                paddingBottom: 16,
                marginBottom: 18,
                borderBottom: "1px solid #DCE6F0",
              }}
            >
              <div
                className="oa-tpl-icon"
                style={{
                  background: detail.instance.template_color || "#4A90E2",
                  width: 46,
                  height: 46,
                }}
              >
                {renderTemplateIcon(detail.instance.template_icon, 22)}
              </div>
              <div style={{ flex: 1, minWidth: 0 }}>
                <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
                  <h2 style={{ margin: 0, fontSize: 19, fontWeight: 800 }}>
                    {detail.instance.title}
                  </h2>
                  <span className={`oa-tag oa-tag-${detail.instance.status}`}>
                    {detail.instance.status_label}
                  </span>
                </div>
                <div
                  style={{
                    display: "flex",
                    flexWrap: "wrap",
                    gap: "6px 20px",
                    marginTop: 8,
                    fontSize: 13,
                    color: "#52657A",
                  }}
                >
                  <span>
                    单据编号：<b style={{ color: "#172A3E" }}>{detail.instance.serial_no}</b>
                  </span>
                  <span>
                    申请人：<b style={{ color: "#172A3E" }}>{detail.instance.initiator_name}</b>
                  </span>
                  <span>
                    所属部门：<b style={{ color: "#172A3E" }}>{detail.instance.initiator_dept_name}</b>
                  </span>
                  <span>提交时间：{formatDateTime(detail.instance.submitted_at)}</span>
                  {detail.instance.finished_at && (
                    <span>办结时间：{formatDateTime(detail.instance.finished_at)}</span>
                  )}
                </div>
                {detail.instance.status === "RUNNING" && detail.instance.current_node_names && (
                  <div
                    style={{
                      marginTop: 8,
                      fontSize: 13,
                      color: "#2563EB",
                      display: "inline-flex",
                      alignItems: "center",
                      gap: 6,
                      background: "#EBF4FD",
                      padding: "4px 10px",
                      borderRadius: 6,
                    }}
                  >
                    <Clock size={14} />
                    当前节点：{detail.instance.current_node_names}
                    {detail.instance.current_assignee_names
                      ? `（待 ${detail.instance.current_assignee_names} 处理）`
                      : ""}
                  </div>
                )}
              </div>
            </div>

            {/* 退回修改提示横幅 */}
            {isReturnedSelf && (
              <div
                className="oa-no-print"
                style={{
                  padding: "12px 14px",
                  borderRadius: 10,
                  background: "#FFFBEB",
                  border: "1px solid #FDE68A",
                  color: "#92400E",
                  marginBottom: 16,
                  display: "flex",
                  alignItems: "center",
                  gap: 10,
                }}
              >
                <AlertCircle size={18} color="#D97706" />
                <div>
                  <b>该审批单已被退回待修改</b>：您可以直接在下方修改表单字段内容，完成后点击底部「重新提交审批」继续流转。
                </div>
              </div>
            )}

            {/* 节点可写字段提示 */}
            {hasWritableNodeFields && detail.my_pending_task_id > 0 && (
              <div
                className="oa-no-print"
                style={{
                  padding: "10px 14px",
                  borderRadius: 10,
                  background: "#EBF4FD",
                  border: "1px solid #C5DDF8",
                  color: "#1E40AF",
                  marginBottom: 16,
                  fontSize: 13,
                }}
              >
                提示：当前审批节点拥有部分表单字段的修订权限（已标注「当前节点可修订」），您修改后的内容将在点击「同意」时一并保存写回。
              </div>
            )}

            {/* 动态表单详情 / 节点修订 / 退回原地重填 */}
            <DynamicFormRenderer
              api={api}
              schema={detail.form_schema}
              value={detailFormData}
              onChange={setDetailFormData}
              readOnly={!isReturnedSelf}
              fieldPerms={detail.field_perms}
              members={members}
              deptTree={deptTree}
              onToast={onToast}
            />

            {/* 退回状态下的重提备注输入 */}
            {isReturnedSelf && (
              <div
                className="oa-no-print"
                style={{
                  marginTop: 16,
                  paddingTop: 14,
                  borderTop: "1px dashed #DCE6F0",
                }}
              >
                <label className="oa-label">修改说明（选填）</label>
                <input
                  className="oa-input"
                  placeholder="可填写本次补充或修正的说明..."
                  value={resubmitComment}
                  onChange={(e) => setResubmitComment(e.target.value)}
                />
              </div>
            )}
          </div>

          {/* 抄送人已读/未读状态卡片 */}
          {detail.ccs && detail.ccs.length > 0 && (
            <div className="oa-card">
              <div style={{ fontWeight: 700, fontSize: 15, marginBottom: 12, display: "flex", alignItems: "center", gap: 8 }}>
                <Bell size={16} color="#4A90E2" />
                抄送记录（共 {detail.ccs.length} 人）
              </div>
              <div style={{ display: "flex", flexWrap: "wrap", gap: 10 }}>
                {detail.ccs.map((cc) => (
                  <div
                    key={cc.id}
                    style={{
                      display: "inline-flex",
                      alignItems: "center",
                      gap: 8,
                      padding: "6px 12px",
                      borderRadius: 9,
                      border: "1px solid #DCE6F0",
                      background: "#F8FAFC",
                      fontSize: 13,
                    }}
                  >
                    <span style={{ fontWeight: 600 }}>{cc.cc_name}</span>
                    <span style={{ color: "#8798AD", fontSize: 12 }}>({cc.node_name})</span>
                    {cc.is_read === 1 ? (
                      <span className="oa-tag oa-tag-APPROVED" title={cc.read_at ? `阅读时间: ${formatDateTime(cc.read_at)}` : ""}>
                        已读
                      </span>
                    ) : (
                      <span className="oa-tag oa-tag-RETURNED">未读</span>
                    )}
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* 完整审批流转时间轴 */}
          <div className="oa-card">
            <div style={{ fontWeight: 700, fontSize: 15, marginBottom: 16, display: "flex", alignItems: "center", gap: 8 }}>
              <Layers size={16} color="#4A90E2" />
              审批流转时间轴
            </div>

            <div className="oa-timeline">
              {detail.timelines.map((tl) => {
                const actMeta = ACTION_LABELS[tl.action] || {
                  text: tl.action,
                  color: "#4A90E2",
                  bg: "#EBF4FD",
                };
                return (
                  <div className="oa-tl-item" key={tl.id}>
                    <div
                      className="oa-tl-dot"
                      style={{
                        background: actMeta.color,
                        boxShadow: `0 0 0 1px ${actMeta.color}`,
                      }}
                    />
                    <div
                      style={{
                        background: "#F8FAFC",
                        border: "1px solid #E2E8F0",
                        borderRadius: 10,
                        padding: "11px 14px",
                      }}
                    >
                      <div
                        style={{
                          display: "flex",
                          alignItems: "center",
                          justifyContent: "space-between",
                          flexWrap: "wrap",
                          gap: 8,
                        }}
                      >
                        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                          <span style={{ fontWeight: 700, color: "#172A3E" }}>
                            {tl.operator_name}
                          </span>
                          {tl.node_name && (
                            <span style={{ fontSize: 12, color: "#52657A" }}>· {tl.node_name}</span>
                          )}
                          <span
                            className="oa-tag"
                            style={{ background: actMeta.bg, color: actMeta.color }}
                          >
                            {actMeta.text}
                          </span>
                          {tl.target_names && (
                            <span style={{ fontSize: 12, color: "#52657A" }}>
                              → {tl.target_names}
                            </span>
                          )}
                        </div>
                        <span style={{ fontSize: 12, color: "#8798AD" }}>
                          {formatDateTime(tl.created_at)}
                        </span>
                      </div>

                      {tl.comment && (
                        <div
                          style={{
                            marginTop: 8,
                            color: "#334155",
                            fontSize: 13,
                            whiteSpace: "pre-wrap",
                            lineHeight: 1.5,
                          }}
                        >
                          {tl.comment}
                        </div>
                      )}

                      {/* 手写电子签名图片 */}
                      {tl.signature_data && (
                        <div style={{ marginTop: 8 }}>
                          <div style={{ fontSize: 12, color: "#8798AD", marginBottom: 4 }}>
                            手写电子签名：
                          </div>
                          <img
                            src={tl.signature_data}
                            alt="手写签名"
                            style={{
                              height: 64,
                              borderRadius: 8,
                              border: "1px solid #DCE6F0",
                              background: "#FFFFFF",
                              padding: 4,
                            }}
                          />
                        </div>
                      )}

                      {/* 审批或评论附件链接 */}
                      {tl.attachments && tl.attachments.length > 0 && (
                        <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginTop: 8 }}>
                          {tl.attachments.map((att, idx) => (
                            <a
                              key={idx}
                              href={api.resolveFileUrl(att.url)}
                              target="_blank"
                              rel="noreferrer"
                              style={{
                                display: "inline-flex",
                                alignItems: "center",
                                gap: 5,
                                padding: "4px 10px",
                                borderRadius: 6,
                                background: "#FFFFFF",
                                border: "1px solid #DCE6F0",
                                color: "#2563EB",
                                fontSize: 12,
                                textDecoration: "none",
                              }}
                            >
                              <Paperclip size={12} />
                              {att.name}
                            </a>
                          ))}
                        </div>
                      )}
                    </div>
                  </div>
                );
              })}

              {/* 当前待审任务节点提示 */}
              {detail.instance.status === "RUNNING" &&
                detail.tasks.some((t) => t.status === "PENDING") && (
                  <div className="oa-tl-item" style={{ paddingBottom: 0 }}>
                    <div
                      className="oa-tl-dot"
                      style={{ background: "#F59E0B", boxShadow: "0 0 0 1px #F59E0B" }}
                    />
                    <div
                      style={{
                        padding: "10px 14px",
                        borderRadius: 10,
                        border: "1px dashed #FCD34D",
                        background: "#FFFBEB",
                        fontSize: 13,
                        color: "#92400E",
                      }}
                    >
                      <b>等待审批处理：</b>
                      {detail.tasks
                        .filter((t) => t.status === "PENDING")
                        .map(
                          (t) =>
                            `${t.node_name} - ${t.assignee_name}（${
                              MULTI_MODE_LABELS[t.multi_mode] || t.multi_mode
                            }）`
                        )
                        .join("；")}
                    </div>
                  </div>
                )}
            </div>
          </div>

          {/* 详情页底部动态操作栏 */}
          <div
            className="oa-card oa-no-print"
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              flexWrap: "wrap",
              gap: 10,
              position: "sticky",
              bottom: 0,
              zIndex: 10,
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
              {detail.available_actions.includes("comment") && (
                <button className="oa-btn" onClick={() => openActionDialog("comment")}>
                  <MessageSquare size={15} /> 发表评论
                </button>
              )}
              {detail.available_actions.includes("transfer") && (
                <button className="oa-btn" onClick={() => openActionDialog("transfer")}>
                  <Forward size={15} /> 转交
                </button>
              )}
              {detail.available_actions.includes("add_sign") && (
                <button className="oa-btn" onClick={() => openActionDialog("add_sign")}>
                  <UserPlus size={15} /> 加签
                </button>
              )}
              {detail.available_actions.includes("urge") && (
                <button className="oa-btn" onClick={() => openActionDialog("urge")}>
                  <Bell size={15} /> 催办
                </button>
              )}
              {detail.available_actions.includes("cancel") && (
                <button className="oa-btn oa-btn-danger" onClick={() => openActionDialog("cancel")}>
                  <Ban size={15} /> 撤回申请
                </button>
              )}
              {detail.available_actions.includes("admin_intervene") &&
                !detail.available_actions.includes("transfer") && (
                  <button className="oa-btn" onClick={() => openActionDialog("admin_intervene")}>
                    <Forward size={15} /> 管理员干预转交
                  </button>
                )}
              <button
                className="oa-btn"
                onClick={() =>
                  startInitiateTemplate(
                    detail.instance.template_id,
                    detail.instance.form_data,
                    detail.instance.applicant_selected,
                    detail.instance.initiator_dept_id
                  )
                }
              >
                <Copy size={15} /> 再次提交
              </button>
            </div>

            <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
              {detail.available_actions.includes("resubmit") && isReturnedSelf && (
                <button
                  className="oa-btn oa-btn-primary"
                  disabled={submittingAction}
                  onClick={handleResubmitReturned}
                >
                  <Send size={15} /> {submittingAction ? "提交中..." : "重新提交审批"}
                </button>
              )}
              {detail.available_actions.includes("return") && (
                <button className="oa-btn" onClick={() => openActionDialog("return")}>
                  <CornerUpLeft size={15} /> 退回修改
                </button>
              )}
              {detail.available_actions.includes("reject") && (
                <button className="oa-btn oa-btn-danger" onClick={() => openActionDialog("reject")}>
                  <XCircle size={15} /> 驳回
                </button>
              )}
              {detail.available_actions.includes("approve") && (
                <button
                  className="oa-btn oa-btn-success"
                  onClick={() => openActionDialog("approve")}
                >
                  {detail.template_settings?.requireSignature ? (
                    <PenTool size={15} />
                  ) : (
                    <Check size={15} />
                  )}
                  同意{detail.template_settings?.requireSignature ? "（需手写签名）" : ""}
                </button>
              )}
            </div>
          </div>
        </div>
      ) : activeTab === "new" && activeTemplate ? (
        /* ==================== 2. 发起新审批表单与实时路径预览页 ==================== */
        <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          <div className="oa-card">
            <div
              style={{
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                paddingBottom: 14,
                marginBottom: 18,
                borderBottom: "1px solid #DCE6F0",
                flexWrap: "wrap",
                gap: 12,
              }}
            >
              <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
                <button className="oa-btn oa-btn-sm" onClick={() => setActiveTemplate(null)}>
                  <ArrowLeft size={15} /> 返回模板宫格
                </button>
                <div
                  className="oa-tpl-icon"
                  style={{
                    background: activeTemplate.color || "#4A90E2",
                    width: 38,
                    height: 38,
                  }}
                >
                  {renderTemplateIcon(activeTemplate.icon, 19)}
                </div>
                <div>
                  <div style={{ fontWeight: 800, fontSize: 17 }}>
                    发起「{activeTemplate.name}」
                    <span
                      style={{
                        fontSize: 12,
                        fontWeight: 500,
                        color: "#8798AD",
                        marginLeft: 8,
                      }}
                    >
                      v{activeTemplate.current_version}
                    </span>
                  </div>
                  {activeTemplate.description && (
                    <div style={{ fontSize: 12, color: "#52657A", marginTop: 2 }}>
                      {activeTemplate.description}
                    </div>
                  )}
                </div>
              </div>

              {/* 多部门员工切换发起部门 */}
              <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                <Building2 size={16} color="#4A90E2" />
                <span style={{ fontSize: 13, color: "#52657A", fontWeight: 600 }}>发起身份部门：</span>
                {userDepts.length > 1 ? (
                  <select
                    className="oa-select"
                    style={{ width: 210 }}
                    value={initiateDeptId}
                    onChange={(e) => setInitiateDeptId(Number(e.target.value))}
                  >
                    {userDepts.map((d) => (
                      <option key={d.dept_id} value={d.dept_id}>
                        {d.dept_name}
                        {d.is_primary ? "（主部门）" : "（兼职）"}
                      </option>
                    ))}
                  </select>
                ) : (
                  <span className="oa-tag oa-tag-RUNNING">
                    {userDepts[0]?.dept_name || userCtx.profile.primary_dept_name || "默认部门"}
                  </span>
                )}
              </div>
            </div>

            {/* 动态表单填写 */}
            <DynamicFormRenderer
              api={api}
              schema={activeTemplate.form_schema}
              value={initiateFormData}
              onChange={setInitiateFormData}
              readOnly={false}
              members={members}
              deptTree={deptTree}
              myApprovedInstances={myApprovedInstances}
              onToast={onToast}
            />
          </div>

          {/* 页面下半部分：企业微信同款实时「预计审批流程时间轴」 */}
          <div className="oa-card">
            <div
              style={{
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                marginBottom: 14,
              }}
            >
              <div style={{ fontWeight: 700, fontSize: 15, display: "flex", alignItems: "center", gap: 8 }}>
                <Layers size={17} color="#4A90E2" />
                预计审批流程
                <span style={{ fontSize: 12, fontWeight: 400, color: "#8798AD" }}>
                  （随表单条件与发起部门自动实时推演）
                </span>
              </div>
              {loadingPreview && (
                <span style={{ fontSize: 12, color: "#4A90E2" }}>正在推演流程路径...</span>
              )}
            </div>

            {previewNodes.length === 0 ? (
              <div style={{ padding: 18, color: "#8798AD", fontSize: 13 }}>
                填写表单信息后将自动计算审批流转节点...
              </div>
            ) : (
              <div className="oa-timeline">
                {previewNodes.map((pn, idx) => {
                  const dotColor =
                    pn.node_type === "START"
                      ? "#4A90E2"
                      : pn.node_type === "CC"
                      ? "#0284C7"
                      : "#10B981";
                  return (
                    <div
                      className="oa-tl-item"
                      key={`${pn.node_id}_${idx}`}
                      style={{ paddingBottom: idx === previewNodes.length - 1 ? 4 : 18 }}
                    >
                      <div
                        className="oa-tl-dot"
                        style={{ background: dotColor, boxShadow: `0 0 0 1px ${dotColor}` }}
                      />
                      <div
                        style={{
                          display: "flex",
                          alignItems: "center",
                          justifyContent: "space-between",
                          flexWrap: "wrap",
                          gap: 10,
                          padding: "10px 14px",
                          borderRadius: 10,
                          background: "#F8FAFC",
                          border: "1px solid #E2E8F0",
                        }}
                      >
                        <div>
                          <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                            <span style={{ fontWeight: 700 }}>{pn.node_name}</span>
                            <span
                              className="oa-tag"
                              style={{
                                background:
                                  pn.node_type === "CC"
                                    ? "#E0F2FE"
                                    : pn.node_type === "START"
                                    ? "#EBF4FD"
                                    : "#ECFDF5",
                                color:
                                  pn.node_type === "CC"
                                    ? "#0369A1"
                                    : pn.node_type === "START"
                                    ? "#2563EB"
                                    : "#059669",
                              }}
                            >
                              {pn.node_type === "START"
                                ? "发起"
                                : pn.node_type === "CC"
                                ? "抄送"
                                : "审批"}
                            </span>
                            {pn.node_type === "APPROVAL" && pn.assignees.length > 1 && (
                              <span style={{ fontSize: 12, color: "#52657A" }}>
                                {MULTI_MODE_LABELS[pn.multi_mode] || pn.multi_mode}
                              </span>
                            )}
                            {pn.parallel_group && (
                              <span className="oa-tag oa-tag-RUNNING">{pn.parallel_group}</span>
                            )}
                          </div>

                          <div
                            style={{
                              display: "flex",
                              flexWrap: "wrap",
                              gap: 6,
                              marginTop: 8,
                              alignItems: "center",
                            }}
                          >
                            {pn.assignees.length > 0 ? (
                              pn.assignees.map((a) => (
                                <span
                                  key={a.uid}
                                  style={{
                                    display: "inline-flex",
                                    alignItems: "center",
                                    gap: 5,
                                    padding: "3px 9px",
                                    borderRadius: 6,
                                    background: "#FFFFFF",
                                    border: "1px solid #DCE6F0",
                                    fontSize: 12,
                                    fontWeight: 600,
                                  }}
                                >
                                  {a.name}
                                  {a.job_title && (
                                    <span style={{ color: "#8798AD", fontWeight: 400 }}>
                                      ({a.job_title})
                                    </span>
                                  )}
                                </span>
                              ))
                            ) : pn.need_initiator_select ? (
                              <span style={{ fontSize: 12, color: "#D97706" }}>
                                请点击右侧按钮自选{pn.node_type === "CC" ? "抄送人" : "审批人"}
                              </span>
                            ) : (
                              <span style={{ fontSize: 12, color: "#8798AD" }}>
                                无匹配人员（按模板规则自动跳过或转管理员）
                              </span>
                            )}
                          </div>
                        </div>

                        {pn.need_initiator_select && (
                          <button
                            type="button"
                            className="oa-btn oa-btn-sm"
                            onClick={() => setSelectingPreviewNode(pn)}
                          >
                            <Users size={13} />
                            {pn.node_type === "CC" ? "添加自选抄送人" : "选择审批人"}
                          </button>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}

            <div
              style={{
                display: "flex",
                justifyContent: "flex-end",
                gap: 10,
                marginTop: 18,
                paddingTop: 14,
                borderTop: "1px solid #DCE6F0",
              }}
            >
              <button className="oa-btn" onClick={() => setActiveTemplate(null)}>
                取消
              </button>
              <button
                className="oa-btn oa-btn-primary"
                disabled={submittingNew}
                onClick={handleSubmitNewInstance}
              >
                <Send size={15} />
                {submittingNew ? "正在提交..." : "立即提交审批"}
              </button>
            </div>
          </div>
        </div>
      ) : activeTab === "new" ? (
        /* ==================== 3. 「发起新审批」分组模板宫格 ==================== */
        <div className="oa-card">
          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              marginBottom: 18,
              flexWrap: "wrap",
              gap: 12,
            }}
          >
            <div>
              <div style={{ fontWeight: 800, fontSize: 17 }}>选择审批类型发起申请</div>
              <div style={{ fontSize: 12, color: "#8798AD", marginTop: 2 }}>
                点击下方任意模板卡片即可填写表单并实时预览审批路径
              </div>
            </div>
            <div style={{ position: "relative", width: 260 }}>
              <Search size={15} style={{ position: "absolute", left: 11, top: 11, color: "#8798AD" }} />
              <input
                className="oa-input"
                style={{ paddingLeft: 33 }}
                placeholder="搜索审批模板名称..."
                value={tplKeyword}
                onChange={(e) => setTplKeyword(e.target.value)}
              />
            </div>
          </div>

          {loadingTemplates ? (
            <div style={{ padding: 40, textAlign: "center", color: "#8798AD" }}>
              正在加载企业审批模板库...
            </div>
          ) : filteredGroups.length === 0 ? (
            <div style={{ padding: 40, textAlign: "center", color: "#8798AD" }}>
              未找到匹配的可用审批模板
            </div>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 22 }}>
              {filteredGroups.map((grp) => (
                <div key={grp.category_id}>
                  <div
                    style={{
                      fontWeight: 700,
                      fontSize: 14,
                      color: "#52657A",
                      marginBottom: 10,
                      display: "flex",
                      alignItems: "center",
                      gap: 8,
                    }}
                  >
                    <span
                      style={{
                        width: 4,
                        height: 14,
                        borderRadius: 2,
                        background: "#4A90E2",
                        display: "inline-block",
                      }}
                    />
                    {grp.category_name}
                    <span style={{ fontSize: 12, color: "#8798AD", fontWeight: 400 }}>
                      ({grp.templates.length})
                    </span>
                  </div>

                  <div className="oa-tpl-grid">
                    {grp.templates.map((tpl) => (
                      <div
                        className="oa-tpl-item"
                        key={tpl.id}
                        onClick={() => startInitiateTemplate(tpl.id)}
                      >
                        <div
                          className="oa-tpl-icon"
                          style={{ background: tpl.color || "#4A90E2" }}
                        >
                          {renderTemplateIcon(tpl.icon, 20)}
                        </div>
                        <div style={{ minWidth: 0, flex: 1 }}>
                          <div
                            style={{
                              fontWeight: 700,
                              fontSize: 14,
                              whiteSpace: "nowrap",
                              overflow: "hidden",
                              textOverflow: "ellipsis",
                            }}
                          >
                            {tpl.name}
                          </div>
                          <div
                            style={{
                              fontSize: 12,
                              color: "#8798AD",
                              marginTop: 3,
                              whiteSpace: "nowrap",
                              overflow: "hidden",
                              textOverflow: "ellipsis",
                            }}
                            title={tpl.description}
                          >
                            {tpl.description || grp.category_name}
                          </div>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      ) : (
        /* ==================== 4. 审批列表视图（todo / done / initiated / cc） ==================== */
        <div className="oa-card">
          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              marginBottom: 16,
              flexWrap: "wrap",
              gap: 10,
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap", flex: 1 }}>
              <div style={{ position: "relative", minWidth: 240, maxWidth: 340, flex: 1 }}>
                <Search size={15} style={{ position: "absolute", left: 11, top: 11, color: "#8798AD" }} />
                <input
                  className="oa-input"
                  style={{ paddingLeft: 33 }}
                  placeholder="搜索标题、单据流水号、申请人、摘要..."
                  value={listKeyword}
                  onChange={(e) => setListKeyword(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") {
                      loadInstances(activeTab, listKeyword, listStatus, ccUnreadOnly);
                    }
                  }}
                />
              </div>

              <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                <Filter size={15} color="#8798AD" />
                <select
                  className="oa-select"
                  style={{ width: 150 }}
                  value={listStatus}
                  onChange={(e) => setListStatus(e.target.value)}
                >
                  <option value="">全部审批状态</option>
                  <option value="RUNNING">审批中</option>
                  <option value="RETURNED">已退回待修改</option>
                  <option value="APPROVED">已通过</option>
                  <option value="REJECTED">已驳回</option>
                  <option value="CANCELED">已撤回</option>
                </select>
              </div>

              {activeTab === "cc" && (
                <label
                  style={{
                    display: "inline-flex",
                    alignItems: "center",
                    gap: 6,
                    fontSize: 13,
                    color: "#52657A",
                    cursor: "pointer",
                  }}
                >
                  <input
                    type="checkbox"
                    checked={ccUnreadOnly}
                    onChange={(e) => setCcUnreadOnly(e.target.checked)}
                  />
                  仅看未读抄送
                </label>
              )}

              <button
                className="oa-btn"
                onClick={() => loadInstances(activeTab, listKeyword, listStatus, ccUnreadOnly)}
              >
                查询
              </button>
            </div>

            <span style={{ fontSize: 13, color: "#8798AD" }}>共 {instances.length} 条记录</span>
          </div>

          {loadingList ? (
            <div style={{ padding: 44, textAlign: "center", color: "#8798AD" }}>
              正在查询审批单列表...
            </div>
          ) : instances.length === 0 ? (
            <div style={{ padding: 48, textAlign: "center", color: "#8798AD" }}>
              <FileText size={34} style={{ opacity: 0.35, marginBottom: 8 }} />
              <div>暂无符合条件的审批单据</div>
            </div>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
              {instances.map((item) => (
                <div
                  key={item.id}
                  onClick={() => openInstanceDetail(item.id)}
                  style={{
                    padding: "14px 16px",
                    borderRadius: 11,
                    border: "1px solid #DCE6F0",
                    background: "#FFFFFF",
                    cursor: "pointer",
                    transition: "all 0.15s ease",
                  }}
                  onMouseEnter={(e) => {
                    e.currentTarget.style.borderColor = "#4A90E2";
                    e.currentTarget.style.background = "#FAFCFF";
                  }}
                  onMouseLeave={(e) => {
                    e.currentTarget.style.borderColor = "#DCE6F0";
                    e.currentTarget.style.background = "#FFFFFF";
                  }}
                >
                  <div
                    style={{
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "space-between",
                      gap: 10,
                      flexWrap: "wrap",
                    }}
                  >
                    <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                      <div
                        className="oa-tpl-icon"
                        style={{
                          width: 34,
                          height: 34,
                          borderRadius: 9,
                          background: item.template_color || "#4A90E2",
                        }}
                      >
                        {renderTemplateIcon(item.template_icon, 17)}
                      </div>
                      <div>
                        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                          <span style={{ fontWeight: 700, fontSize: 15, color: "#172A3E" }}>
                            {item.title}
                          </span>
                          <span className={`oa-tag oa-tag-${item.status}`}>
                            {item.status_label}
                          </span>
                          {activeTab === "cc" && (
                            <span
                              className={`oa-tag ${
                                item.cc_is_read === 0 ? "oa-tag-RETURNED" : "oa-tag-CANCELED"
                              }`}
                            >
                              {item.cc_is_read === 0 ? "未读" : "已读"}
                            </span>
                          )}
                        </div>
                        <div style={{ fontSize: 12, color: "#8798AD", marginTop: 2 }}>
                          流水号：{item.serial_no} · 申请人：{item.initiator_name}（
                          {item.initiator_dept_name}）
                        </div>
                      </div>
                    </div>

                    <div style={{ textAlign: "right", fontSize: 12, color: "#8798AD" }}>
                      <div>{formatDateTime(item.submitted_at)}</div>
                      {item.current_node_names && (
                        <div style={{ color: "#4A90E2", marginTop: 3 }}>
                          {item.current_node_names}
                          {item.current_assignee_names ? ` · ${item.current_assignee_names}` : ""}
                        </div>
                      )}
                    </div>
                  </div>

                  {/* 3 项摘要字段展示 */}
                  {item.summary_items && item.summary_items.length > 0 && (
                    <div
                      style={{
                        display: "grid",
                        gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))",
                        gap: 8,
                        marginTop: 10,
                        padding: "8px 12px",
                        borderRadius: 8,
                        background: "#F8FAFC",
                        fontSize: 13,
                      }}
                    >
                      {item.summary_items.slice(0, 3).map((s, idx) => (
                        <div
                          key={idx}
                          style={{
                            whiteSpace: "nowrap",
                            overflow: "hidden",
                            textOverflow: "ellipsis",
                          }}
                        >
                          <span style={{ color: "#8798AD" }}>{s.label}：</span>
                          <span style={{ color: "#172A3E", fontWeight: 500 }}>
                            {s.value || "-"}
                          </span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* ==================== 发起页自选审批人/抄送人弹窗 ==================== */}
      {selectingPreviewNode && (
        <MemberPickerModal
          title={`选择「${selectingPreviewNode.node_name}」人员`}
          members={members}
          deptTree={deptTree}
          multiple={selectingPreviewNode.select_multiple !== false}
          selectedUids={applicantSelected[selectingPreviewNode.node_id] || []}
          onClose={() => setSelectingPreviewNode(null)}
          onConfirm={(uids) => {
            setApplicantSelected((prev) => ({
              ...prev,
              [selectingPreviewNode.node_id]: uids,
            }));
            setSelectingPreviewNode(null);
          }}
        />
      )}

      {/* ==================== 详情页审批动作统一弹窗 ==================== */}
      {actionModal && detail && (
        <div className="oa-modal-mask" onClick={() => setActionModal(null)}>
          <div
            className="oa-modal"
            style={{ maxWidth: 520 }}
            onClick={(e) => e.stopPropagation()}
          >
            <div className="oa-modal-header">
              <span>
                {actionModal === "approve" && "审批同意"}
                {actionModal === "reject" && "驳回审批单"}
                {actionModal === "return" && "退回审批单"}
                {actionModal === "transfer" && "转交审批任务"}
                {actionModal === "admin_intervene" && "管理员强制干预转交"}
                {actionModal === "add_sign" && "审批前/后加签"}
                {actionModal === "urge" && "催办当前审批人"}
                {actionModal === "cancel" && "撤回审批申请"}
                {actionModal === "comment" && "发表审批评论"}
              </span>
              <button className="oa-btn oa-btn-sm" onClick={() => setActionModal(null)}>
                <X size={15} />
              </button>
            </div>

            <div className="oa-modal-body">
              {/* 退回节点选择 */}
              {actionModal === "return" && (
                <div className="oa-field">
                  <label className="oa-label">退回目标节点</label>
                  <select
                    className="oa-select"
                    value={returnTargetNodeId}
                    onChange={(e) => setReturnTargetNodeId(e.target.value)}
                  >
                    {(detail.returnable_nodes || []).map((rn) => (
                      <option key={rn.node_id} value={rn.node_id}>
                        {rn.node_name}
                      </option>
                    ))}
                  </select>
                </div>
              )}

              {/* 转交人员单选 */}
              {(actionModal === "transfer" || actionModal === "admin_intervene") && (
                <div className="oa-field">
                  <label className="oa-label">
                    转交目标成员<span className="oa-req">*</span>
                  </label>
                  <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                    {transferTargetUid ? (
                      <span className="oa-tag oa-tag-RUNNING">
                        {memberMap.get(transferTargetUid)?.real_name || transferTargetUid}
                      </span>
                    ) : (
                      <span style={{ color: "#8798AD", fontSize: 13 }}>尚未选择转交接收人</span>
                    )}
                    <button
                      type="button"
                      className="oa-btn oa-btn-sm"
                      onClick={() => setShowTransferPicker(true)}
                    >
                      <Users size={14} /> 选择转交人
                    </button>
                  </div>
                </div>
              )}

              {/* 加签配置（前加签/后加签 + 会签/或签/依次 + 选人） */}
              {actionModal === "add_sign" && (
                <>
                  <div className="oa-field">
                    <label className="oa-label">加签方式</label>
                    <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
                      <label
                        style={{
                          display: "inline-flex",
                          alignItems: "center",
                          gap: 6,
                          padding: "8px 12px",
                          borderRadius: 8,
                          border: `1px solid ${addSignPosition === "BEFORE" ? "#4A90E2" : "#DCE6F0"}`,
                          background: addSignPosition === "BEFORE" ? "#EBF4FD" : "#FFFFFF",
                          cursor: "pointer",
                          flex: 1,
                        }}
                      >
                        <input
                          type="radio"
                          checked={addSignPosition === "BEFORE"}
                          onChange={() => setAddSignPosition("BEFORE")}
                        />
                        <span>前加签（加签人先审，审完回到我）</span>
                      </label>
                      <label
                        style={{
                          display: "inline-flex",
                          alignItems: "center",
                          gap: 6,
                          padding: "8px 12px",
                          borderRadius: 8,
                          border: `1px solid ${addSignPosition === "AFTER" ? "#4A90E2" : "#DCE6F0"}`,
                          background: addSignPosition === "AFTER" ? "#EBF4FD" : "#FFFFFF",
                          cursor: "pointer",
                          flex: 1,
                        }}
                      >
                        <input
                          type="radio"
                          checked={addSignPosition === "AFTER"}
                          onChange={() => setAddSignPosition("AFTER")}
                        />
                        <span>后加签（我先通过，再交加签人）</span>
                      </label>
                    </div>
                  </div>

                  <div className="oa-field">
                    <label className="oa-label">多人审批规则</label>
                    <select
                      className="oa-select"
                      value={addSignMultiMode}
                      onChange={(e) => setAddSignMultiMode(e.target.value as "AND" | "OR" | "SEQ")}
                    >
                      <option value="AND">会签（所有加签人全部同意）</option>
                      <option value="OR">或签（任一加签人同意即可）</option>
                      <option value="SEQ">依次审批（按选择顺序逐人审批）</option>
                    </select>
                  </div>

                  <div className="oa-field">
                    <label className="oa-label">
                      加签审批人<span className="oa-req">*</span>
                    </label>
                    <div style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center" }}>
                      {addSignUids.map((u) => (
                        <span key={u} className="oa-tag oa-tag-RUNNING">
                          {memberMap.get(u)?.real_name || u}
                        </span>
                      ))}
                      <button
                        type="button"
                        className="oa-btn oa-btn-sm"
                        onClick={() => setShowAddSignPicker(true)}
                      >
                        <Users size={14} /> 选择加签人员
                      </button>
                    </div>
                  </div>
                </>
              )}

              {/* 意见/说明文本域 */}
              <div className="oa-field">
                <label className="oa-label">
                  {actionModal === "comment"
                    ? "评论内容"
                    : actionModal === "urge"
                    ? "催办留言（选填）"
                    : actionModal === "cancel"
                    ? "撤回原因（选填）"
                    : "审批意见 / 备注"}
                </label>
                <textarea
                  className="oa-textarea"
                  placeholder={
                    actionModal === "approve"
                      ? "同意（可补充审批意见）"
                      : actionModal === "reject"
                      ? "请填写驳回理由..."
                      : actionModal === "return"
                      ? "请说明需要申请人补充修改的内容..."
                      : "请输入内容..."
                  }
                  value={actionComment}
                  onChange={(e) => setActionComment(e.target.value)}
                />
              </div>

              {/* 附件上传（同意、驳回、发表评论支持附件） */}
              {(actionModal === "approve" ||
                actionModal === "reject" ||
                actionModal === "comment") && (
                <div className="oa-field" style={{ marginBottom: 0 }}>
                  <label className="oa-btn oa-btn-sm" style={{ display: "inline-flex" }}>
                    <Upload size={14} />
                    {uploadingActionFile ? "上传中..." : "上传附件"}
                    <input
                      type="file"
                      multiple
                      style={{ display: "none" }}
                      onChange={(e) => handleUploadActionFiles(e.target.files)}
                    />
                  </label>
                  {actionAttachments.length > 0 && (
                    <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginTop: 8 }}>
                      {actionAttachments.map((att, idx) => (
                        <span
                          key={idx}
                          style={{
                            display: "inline-flex",
                            alignItems: "center",
                            gap: 6,
                            padding: "4px 9px",
                            borderRadius: 6,
                            background: "#F8FAFC",
                            border: "1px solid #DCE6F0",
                            fontSize: 12,
                          }}
                        >
                          <Paperclip size={12} color="#4A90E2" />
                          {att.name}
                          <button
                            type="button"
                            onClick={() =>
                              setActionAttachments((prev) => prev.filter((_, i) => i !== idx))
                            }
                            style={{
                              border: "none",
                              background: "none",
                              color: "#EF4444",
                              cursor: "pointer",
                            }}
                          >
                            ×
                          </button>
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>

            <div className="oa-modal-footer">
              <button className="oa-btn" onClick={() => setActionModal(null)}>
                取消
              </button>
              <button
                className={`oa-btn ${
                  actionModal === "reject" || actionModal === "cancel"
                    ? "oa-btn-danger"
                    : actionModal === "approve"
                    ? "oa-btn-success"
                    : "oa-btn-primary"
                }`}
                disabled={submittingAction}
                onClick={handleConfirmModalAction}
              >
                {submittingAction
                  ? "处理中..."
                  : actionModal === "approve" && detail.template_settings?.requireSignature
                  ? "下一步：手写签名"
                  : "确认提交"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* 转交单选选人弹窗 */}
      {showTransferPicker && (
        <MemberPickerModal
          title="选择转交接收人"
          members={members}
          deptTree={deptTree}
          multiple={false}
          selectedUids={transferTargetUid ? [transferTargetUid] : []}
          onClose={() => setShowTransferPicker(false)}
          onConfirm={(uids) => {
            setTransferTargetUid(uids[0] || "");
            setShowTransferPicker(false);
          }}
        />
      )}

      {/* 加签多选选人弹窗 */}
      {showAddSignPicker && (
        <MemberPickerModal
          title="选择加签审批人员"
          members={members}
          deptTree={deptTree}
          multiple={true}
          selectedUids={addSignUids}
          onClose={() => setShowAddSignPicker(false)}
          onConfirm={(uids) => {
            setAddSignUids(uids);
            setShowAddSignPicker(false);
          }}
        />
      )}

      {/* 强制手写电子签名弹窗 */}
      {showSignatureModal && (
        <SignaturePadModal
          title="审批同意 · 请手写签署电子签名"
          onClose={() => setShowSignatureModal(false)}
          onConfirm={(dataUrl) => executeApprove(dataUrl)}
        />
      )}
    </div>
  );
};
