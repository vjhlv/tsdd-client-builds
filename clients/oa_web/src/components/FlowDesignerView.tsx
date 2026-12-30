import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  AlignLeft,
  ArrowDown,
  ArrowUp,
  Award,
  BarChart3,
  Briefcase,
  Building2,
  Calendar,
  Car,
  Check,
  CheckCircle2,
  CheckSquare,
  ChevronLeft,
  ChevronRight,
  CircleDot,
  Clock,
  Copy,
  CreditCard,
  DollarSign,
  Download,
  Edit3,
  Eye,
  FileCheck,
  FileText,
  Gift,
  GitBranch,
  GitMerge,
  Hash,
  History,
  Image,
  Info,
  Laptop,
  Layers,
  Link2,
  List,
  Paperclip,
  PenTool,
  Plane,
  Plus,
  Power,
  Printer,
  RefreshCw,
  Search,
  Send,
  Settings,
  ShieldAlert,
  ShoppingCart,
  Sliders,
  Sparkles,
  Stamp,
  Table,
  Trash2,
  Type,
  UserCheck,
  UserPlus,
  Users,
  X,
  XCircle,
} from "lucide-react";
import { OaApiClient } from "../api";
import {
  ConditionRule,
  DeptNode,
  FormWidgetSchema,
  MemberProfile,
  PostItem,
  RbacRoleItem,
  SimpleFlowNode,
  TableColumnSchema,
  UserContextResponse,
  WfCategoryItem,
  WfInstanceBrief,
  WfInstanceFullDetail,
  WfTemplateBrief,
  WfTemplateDetail,
  WidgetType,
} from "../types";
import { DynamicFormRenderer } from "./DynamicFormRenderer";
import { DingTalkImportModal } from "./DingTalkImportModal";
import { DeptPickerModal, MemberPickerModal } from "./OrgPickerModal";

export interface FlowDesignerViewProps {
  api: OaApiClient;
  userCtx: UserContextResponse;
  members: MemberProfile[];
  deptTree: DeptNode[];
  onRefreshContext?: () => void;
  onToast: (msg: string) => void;
}

interface StatsOverviewData {
  total_count: number;
  by_status: Record<string, number>;
  avg_approve_hours: number;
  top_templates: { name: string; count: number }[];
}

interface TemplateSettingsState {
  allowWithdraw: boolean;
  autoDeduplicate: boolean;
  initiatorAutoPass: boolean;
  requireSignature: boolean;
  enablePrint: boolean;
}

const THEME_COLORS = [
  "#4A90E2",
  "#2563EB",
  "#0EA5E9",
  "#10B981",
  "#F59E0B",
  "#EF4444",
  "#8B5CF6",
  "#EC4899",
  "#6366F1",
  "#14B8A6",
];

const ICON_OPTIONS: { code: string; label: string }[] = [
  { code: "file-check", label: "通用审批" },
  { code: "calendar-clock", label: "假勤排班" },
  { code: "receipt", label: "费用报销" },
  { code: "plane", label: "差旅出行" },
  { code: "clock", label: "加班补卡" },
  { code: "shopping-cart", label: "采购申领" },
  { code: "stamp", label: "用印证照" },
  { code: "file-signature", label: "合同签署" },
  { code: "credit-card", label: "付款结算" },
  { code: "briefcase", label: "人事行政" },
  { code: "user-plus", label: "入职转正" },
  { code: "car", label: "用车派车" },
  { code: "laptop", label: "IT设备" },
  { code: "gift", label: "福利接待" },
  { code: "award", label: "立项嘉奖" },
  { code: "building", label: "资产场地" },
];

const WIDGET_LIBRARY: {
  group: string;
  items: { type: WidgetType; label: string; icon: React.ReactNode; defaultProps?: FormWidgetSchema["props"] }[];
}[] = [
  {
    group: "基础输入控件",
    items: [
      { type: "text", label: "单行文本", icon: <Type size={15} />, defaultProps: { placeholder: "请输入内容" } },
      { type: "textarea", label: "多行文本", icon: <AlignLeft size={15} />, defaultProps: { placeholder: "请输入详细说明" } },
      { type: "number", label: "数字输入", icon: <Hash size={15} />, defaultProps: { step: 1, min: 0 } },
      { type: "money", label: "金额(大写)", icon: <DollarSign size={15} />, defaultProps: { showChineseUpper: true, min: 0 } },
    ],
  },
  {
    group: "选择与日期控件",
    items: [
      { type: "radio", label: "单选框", icon: <CircleDot size={15} />, defaultProps: { options: ["选项1", "选项2"] } },
      { type: "checkbox", label: "多选框", icon: <CheckSquare size={15} />, defaultProps: { options: ["选项A", "选项B"] } },
      { type: "select", label: "下拉选择", icon: <List size={15} />, defaultProps: { options: ["选项一", "选项二"], placeholder: "请选择" } },
      { type: "date", label: "日期选择", icon: <Calendar size={15} />, defaultProps: {} },
      {
        type: "date_range",
        label: "起止时间区间",
        icon: <Clock size={15} />,
        defaultProps: { unit: "day", showTime: true, durationField: "" },
      },
    ],
  },
  {
    group: "子表与组织关联",
    items: [
      {
        type: "table",
        label: "明细子表",
        icon: <Table size={15} />,
        defaultProps: {
          summaryField: "",
          columns: [
            { key: "item_name", label: "明细项名称", type: "text", required: true },
            { key: "amount", label: "小计金额", type: "money", required: true, summary: true },
          ],
        },
      },
      { type: "member", label: "成员选择器", icon: <Users size={15} />, defaultProps: { multiple: false } },
      { type: "dept", label: "部门选择器", icon: <Building2 size={15} />, defaultProps: { multiple: false } },
      { type: "related_instance", label: "关联审批单", icon: <Link2 size={15} />, defaultProps: {} },
    ],
  },
  {
    group: "附件、说明与签署",
    items: [
      { type: "image", label: "图片上传", icon: <Image size={15} />, defaultProps: { maxCount: 6 } },
      { type: "file", label: "文件附件", icon: <Paperclip size={15} />, defaultProps: { maxCount: 5 } },
      { type: "notice", label: "说明文字", icon: <Info size={15} />, defaultProps: { content: "温馨提示：请如实填写申请信息并上传相关凭证。" } },
      { type: "signature", label: "手写电子签名", icon: <PenTool size={15} />, defaultProps: {} },
    ],
  },
];

const ASSIGNEE_STRATEGIES: { value: NonNullable<SimpleFlowNode["props"]>["assigneeType"]; label: string; desc: string }[] = [
  { value: "DEPT_LEADER", label: "第 N 级部门主管", desc: "按发起人组织架构向上查找指定层级负责人" },
  { value: "CONTINUOUS_LEADERS", label: "连续多级主管", desc: "从直属主管起逐级向上审批，直至达到设定层级或职级" },
  { value: "USERS", label: "指定固定成员", desc: "由指定的具体企业员工进行审批" },
  { value: "ROLE", label: "指定 RBAC 角色", desc: "由拥有指定角色（如财务审核员、人事管理员）的成员审批" },
  { value: "POST", label: "指定标准岗位", desc: "由担任指定岗位（如总经理、法务、HRBP）的成员审批" },
  { value: "INITIATOR_SELECT", label: "发起人提交时自选", desc: "由申请人在发起审批单时手动挑选审批人" },
  { value: "INITIATOR_SELF", label: "发起人本人", desc: "由发起人自己确认处理（常用于申请人复核节点）" },
  { value: "FORM_MEMBER", label: "表单内成员控件", desc: "动态读取审批表单内“成员选择器”字段所选人员" },
  { value: "FORM_DEPT_LEADER", label: "表单内部门主管", desc: "动态读取审批表单内“部门选择器”所选部门的负责人" },
];

const CONDITION_OPS: { value: ConditionRule["op"]; label: string }[] = [
  { value: "==", label: "等于 (==)" },
  { value: "!=", label: "不等于 (!=)" },
  { value: ">", label: "大于 (>)" },
  { value: ">=", label: "大于等于 (>=)" },
  { value: "<", label: "小于 (<)" },
  { value: "<=", label: "小于等于 (<=)" },
  { value: "in", label: "属于集合 (in，逗号分隔)" },
  { value: "contains", label: "包含内容 (contains)" },
  { value: "not_empty", label: "不为空 (not_empty)" },
];

const DATA_SCOPE_TEXT: Record<number, string> = {
  1: "DataScope 1 · 全公司全部审批数据",
  2: "DataScope 2 · 指定自定义部门审批数据",
  3: "DataScope 3 · 仅本部门审批数据",
  4: "DataScope 4 · 本部门及所有下级子部门数据",
  5: "DataScope 5 · 仅本人相关审批数据",
};

function genUid(prefix: string): string {
  return `${prefix}_${Math.random().toString(36).slice(2, 8)}`;
}

function flattenDeptsList(tree: DeptNode[], depth = 0): { id: number; name: string; depth: number }[] {
  const out: { id: number; name: string; depth: number }[] = [];
  for (const n of tree) {
    out.push({ id: n.id, name: n.name, depth });
    if (n.children?.length) {
      out.push(...flattenDeptsList(n.children, depth + 1));
    }
  }
  return out;
}

export function renderTemplateIcon(iconCode: string, size = 20): React.ReactNode {
  switch (iconCode) {
    case "calendar-clock":
      return <Calendar size={size} />;
    case "receipt":
      return <DollarSign size={size} />;
    case "plane":
      return <Plane size={size} />;
    case "clock":
      return <Clock size={size} />;
    case "shopping-cart":
      return <ShoppingCart size={size} />;
    case "stamp":
      return <Stamp size={size} />;
    case "file-signature":
      return <PenTool size={size} />;
    case "credit-card":
      return <CreditCard size={size} />;
    case "briefcase":
      return <Briefcase size={size} />;
    case "user-plus":
      return <UserPlus size={size} />;
    case "car":
      return <Car size={size} />;
    case "laptop":
      return <Laptop size={size} />;
    case "gift":
      return <Gift size={size} />;
    case "award":
      return <Award size={size} />;
    case "building":
      return <Building2 size={size} />;
    default:
      return <FileCheck size={size} />;
  }
}

function makeDefaultProcessModel(): SimpleFlowNode {
  return {
    id: "node_root",
    type: "START",
    name: "发起人",
    props: { initiatorScope: { type: "ALL", values: [] } },
    childNode: {
      id: "node_direct_leader",
      type: "APPROVAL",
      name: "直属主管审批",
      props: {
        assigneeType: "DEPT_LEADER",
        leaderLevel: 1,
        multiMode: "AND",
        emptyAction: "TO_ADMIN",
        sameAsInitiator: "NORMAL",
        formPerms: {},
      },
      childNode: null,
    },
  };
}

function makeDefaultFormSchema(): FormWidgetSchema[] {
  return [
    {
      key: "apply_title",
      type: "text",
      label: "申请事项说明",
      required: true,
      props: { placeholder: "请输入本次申请的核心事项" },
    },
    {
      key: "apply_detail",
      type: "textarea",
      label: "详细事由及备注",
      required: true,
      props: { placeholder: "请详细描述背景原因、执行计划或相关说明" },
    },
    {
      key: "attachments",
      type: "file",
      label: "相关附件材料",
      required: false,
      props: { maxCount: 5 },
    },
  ];
}

/** 递归在树中查找指定 ID 的节点 */
function findFlowNode(root: SimpleFlowNode | null | undefined, targetId: string): SimpleFlowNode | null {
  if (!root) return null;
  if (root.id === targetId) return root;
  for (const c of root.conditionNodes || []) {
    const hit = findFlowNode(c, targetId);
    if (hit) return hit;
  }
  for (const p of root.parallelNodes || []) {
    const hit = findFlowNode(p, targetId);
    if (hit) return hit;
  }
  return findFlowNode(root.childNode, targetId);
}

/** 递归不可变更新指定 ID 的节点 */
function updateFlowNode(
  root: SimpleFlowNode,
  targetId: string,
  updater: (n: SimpleFlowNode) => SimpleFlowNode
): SimpleFlowNode {
  if (root.id === targetId) {
    return updater(root);
  }
  return {
    ...root,
    conditionNodes: root.conditionNodes?.map((c) => updateFlowNode(c, targetId, updater)),
    parallelNodes: root.parallelNodes?.map((p) => updateFlowNode(p, targetId, updater)),
    childNode: root.childNode ? updateFlowNode(root.childNode, targetId, updater) : root.childNode,
  };
}

/** 在 anchorId 节点的下方（即其 childNode 位置）插入新节点，原 childNode 挂到新节点的 childNode 上 */
function insertAfterFlowNode(
  root: SimpleFlowNode,
  anchorId: string,
  buildNewNode: (oldChild: SimpleFlowNode | null | undefined) => SimpleFlowNode
): SimpleFlowNode {
  return updateFlowNode(root, anchorId, (anchor) => ({
    ...anchor,
    childNode: buildNewNode(anchor.childNode ?? null),
  }));
}

/** 删除指定普通节点或整个分支节点，将其 childNode 上提接续到父节点 */
function removeFlowNode(root: SimpleFlowNode, targetId: string): SimpleFlowNode {
  if (root.id === targetId) return root; // START 根节点不可删除

  let nextChild = root.childNode;
  if (nextChild && nextChild.id === targetId) {
    nextChild = nextChild.childNode ?? null;
  } else if (nextChild) {
    nextChild = removeFlowNode(nextChild, targetId);
  }

  let nextConds = root.conditionNodes;
  if (nextConds) {
    if (nextConds.some((c) => c.id === targetId)) {
      const remained = nextConds.filter((c) => c.id !== targetId);
      // 若条件分支删到少于2条，自动解除该条件网关并保留网关后续主干节点
      if (remained.length < 2) {
        return nextChild
          ? { ...nextChild }
          : {
              ...root,
              conditionNodes: remained,
            };
      }
      nextConds = remained;
    } else {
      nextConds = nextConds.map((c) => removeFlowNode(c, targetId));
    }
  }

  let nextParas = root.parallelNodes;
  if (nextParas) {
    if (nextParas.some((p) => p.id === targetId)) {
      const remained = nextParas.filter((p) => p.id !== targetId);
      nextParas = remained;
    } else {
      nextParas = nextParas.map((p) => removeFlowNode(p, targetId));
    }
  }

  // 如果子节点的 EXCLUSIVE_BRANCH / PARALLEL_BRANCH 分支数不足2需要坍缩
  if (
    nextChild &&
    nextChild.type === "EXCLUSIVE_BRANCH" &&
    nextChild.conditionNodes?.some((c) => c.id === targetId) &&
    (nextChild.conditionNodes?.length || 0) <= 2
  ) {
    nextChild = nextChild.childNode ?? null;
  }
  if (
    nextChild &&
    nextChild.type === "PARALLEL_BRANCH" &&
    nextChild.parallelNodes?.some((p) => p.id === targetId) &&
    (nextChild.parallelNodes?.length || 0) <= 2
  ) {
    nextChild = nextChild.childNode ?? null;
  }

  return {
    ...root,
    conditionNodes: nextConds,
    parallelNodes: nextParas,
    childNode: nextChild,
  };
}

/** 前端发布前静态预检（与后端 flow_validator.py 100% 同构对齐） */
function validateClientTemplate(name: string, formSchema: FormWidgetSchema[], processModel: SimpleFlowNode): string[] {
  const errs: string[] = [];
  if (!name.trim()) {
    errs.push("请填写审批模板名称（步骤 1）");
  }
  if (!formSchema.length) {
    errs.push("表单设计至少需要包含 1 个控件（步骤 2）");
  } else {
    const keys = new Set<string>();
    formSchema.forEach((w, idx) => {
      const k = (w.key || "").trim();
      if (!k) errs.push(`第 ${idx + 1} 个控件缺少字段唯一标识 key`);
      else if (keys.has(k)) errs.push(`表单字段标识「${k}」重复`);
      else keys.add(k);
      if (!(w.label || "").trim() && w.type !== "notice") {
        errs.push(`表单字段「${k || idx + 1}」缺少控件标题`);
      }
    });
  }

  let approvalCount = 0;
  const walk = (node: SimpleFlowNode | null | undefined) => {
    if (!node) return;
    const p = node.props || {};
    if (node.type === "APPROVAL") {
      approvalCount += 1;
      const at = p.assigneeType || "";
      if (!at) errs.push(`审批节点「${node.name}」未选择审批人策略`);
      else if (at === "USERS" && (!p.userIds || p.userIds.length === 0)) {
        errs.push(`审批节点「${node.name}」选择了“指定成员”，但尚未添加具体成员`);
      } else if (at === "ROLE" && (!p.roleCodes || p.roleCodes.length === 0)) {
        errs.push(`审批节点「${node.name}」选择了“指定角色”，但尚未勾选角色`);
      } else if (at === "POST" && (!p.postCodes || p.postCodes.length === 0)) {
        errs.push(`审批节点「${node.name}」选择了“指定岗位”，但尚未勾选岗位`);
      } else if ((at === "FORM_MEMBER" || at === "FORM_DEPT_LEADER") && !p.formField) {
        errs.push(`审批节点「${node.name}」尚未绑定表单内的成员/部门控件字段`);
      }
    } else if (node.type === "EXCLUSIVE_BRANCH") {
      const conds = node.conditionNodes || [];
      if (conds.length < 2) errs.push(`条件分支「${node.name}」至少需要 2 条路径`);
      if (!conds.some((c) => c.props?.isDefault)) {
        errs.push(`条件分支「${node.name}」必须包含一条“其他情况默认”分支`);
      }
      conds.forEach((c) => {
        if (!c.props?.isDefault) {
          const rules = c.props?.groups?.flatMap((g) => g.rules || []) || [];
          if (rules.length === 0) {
            errs.push(`条件分支节点「${c.name}」尚未配置任何判断条件规则`);
          }
        }
        walk(c);
      });
    } else if (node.type === "PARALLEL_BRANCH") {
      const paras = node.parallelNodes || [];
      if (paras.length < 2) errs.push(`并行会审分支「${node.name}」至少需要 2 条并行分支`);
      paras.forEach((pb) => walk(pb));
    }
    walk(node.childNode);
  };

  walk(processModel);
  if (approvalCount === 0) {
    errs.push("流程设计中至少需要包含 1 个「审批人」节点（步骤 3）");
  }
  return errs;
}

export const FlowDesignerView: React.FC<FlowDesignerViewProps> = ({
  api,
  userCtx,
  members,
  deptTree,
  onRefreshContext,
  onToast,
}) => {
  const hasPerm = useCallback(
    (code: string) => userCtx.security.is_super_admin || userCtx.security.perm_codes.includes(code),
    [userCtx]
  );

  const canViewTemplates = hasPerm("wf:template:view") || hasPerm("wf:template:design");
  const canDesignTemplates = hasPerm("wf:template:design");
  const canViewLedger = hasPerm("wf:instance:ledger");
  const canIntervene = hasPerm("wf:instance:intervene");
  const canExportCsv = hasPerm("wf:instance:export");

  const [topTab, setTopTab] = useState<"templates" | "ledger">(canViewTemplates ? "templates" : "ledger");

  // 字典与模板库状态
  const [categories, setCategories] = useState<WfCategoryItem[]>([]);
  const [templates, setTemplates] = useState<WfTemplateBrief[]>([]);
  const [roles, setRoles] = useState<RbacRoleItem[]>([]);
  const [posts, setPosts] = useState<PostItem[]>([]);
  const [loadingTpl, setLoadingTpl] = useState(false);
  const [filterCatId, setFilterCatId] = useState<number>(0);
  const [tplKeyword, setTplKeyword] = useState("");

  // 自定义审批分类管理弹窗状态
  const [catModalOpen, setCatModalOpen] = useState(false);
  const [newCatName, setNewCatName] = useState("");
  const [newCatSort, setNewCatSort] = useState<number>(5);
  const [catSubmitting, setCatSubmitting] = useState(false);
  const [editingCatId, setEditingCatId] = useState<number>(0);
  const [editingCatName, setEditingCatName] = useState("");
  const [editingCatSort, setEditingCatSort] = useState<number>(1);

  // 四步设计器编辑器状态
  const [designerOpen, setDesignerOpen] = useState(false);
  const [dingtalkImportOpen, setDingtalkImportOpen] = useState(false);
  const [designerStep, setDesignerStep] = useState<1 | 2 | 3 | 4>(1);
  const [editingTplId, setEditingTplId] = useState<number>(0); // 0=新建
  const [editingCode, setEditingCode] = useState<string>("");
  const [editingVersion, setEditingVersion] = useState<number>(1);
  const [versionHistory, setVersionHistory] = useState<WfTemplateDetail["versions"]>([]);
  const [showVersionModal, setShowVersionModal] = useState(false);

  // 步骤1: 基础设置
  const [tplName, setTplName] = useState("");
  const [tplCategoryId, setTplCategoryId] = useState<number>(1);
  const [tplColor, setTplColor] = useState("#4A90E2");
  const [tplIcon, setTplIcon] = useState("file-check");
  const [tplDesc, setTplDesc] = useState("");
  const [tplSortOrder, setTplSortOrder] = useState<number>(20);
  const [visibleScope, setVisibleScope] = useState<{ type: string; values: any[] }>({ type: "ALL", values: [] });
  const [summaryFields, setSummaryFields] = useState<string[]>([]);
  const [scopeMemberPicker, setScopeMemberPicker] = useState(false);
  const [scopeDeptPicker, setScopeDeptPicker] = useState(false);

  // 步骤2: 动态表单设计器
  const [formSchema, setFormSchema] = useState<FormWidgetSchema[]>([]);
  const [selectedWidgetKey, setSelectedWidgetKey] = useState<string>("");
  const [newOptionInput, setNewOptionInput] = useState<string>("");

  // 步骤3: 卡片树形流程设计器
  const [processModel, setProcessModel] = useState<SimpleFlowNode>(makeDefaultProcessModel);
  const [addMenuAnchorId, setAddMenuAnchorId] = useState<string>("");
  const [editingNodeId, setEditingNodeId] = useState<string>("");
  const [nodeMemberPickerMode, setNodeMemberPickerMode] = useState<"" | "assignee" | "fallback">("");

  // 步骤4: 高级策略与发布
  const [tplSettings, setTplSettings] = useState<TemplateSettingsState>({
    allowWithdraw: true,
    autoDeduplicate: true,
    initiatorAutoPass: false,
    requireSignature: false,
    enablePrint: true,
  });
  const [publishNote, setPublishNote] = useState("");
  const [publishing, setPublishing] = useState(false);

  // 视图B: 台账与统计驾驶舱状态
  const [stats, setStats] = useState<StatsOverviewData | null>(null);
  const [ledgerItems, setLedgerItems] = useState<WfInstanceBrief[]>([]);
  const [loadingLedger, setLoadingLedger] = useState(false);
  const [ledgerStatus, setLedgerStatus] = useState("");
  const [ledgerTemplateId, setLedgerTemplateId] = useState<number>(0);
  const [ledgerKeyword, setLedgerKeyword] = useState("");

  // 台账单据详情与管理员强制转交干预状态
  const [viewingInstance, setViewingInstance] = useState<WfInstanceFullDetail | null>(null);
  const [interveneInst, setInterveneInst] = useState<{
    instanceId: number;
    serialNo: string;
    title: string;
    currentAssignee: string;
    pendingTasks: { id: number; node_name: string; assignee_name: string }[];
  } | null>(null);
  const [interveneTaskId, setInterveneTaskId] = useState<number>(0);
  const [interveneTargetUid, setInterveneTargetUid] = useState<string>("");
  const [interveneComment, setInterveneComment] = useState<string>("原审批人异常卡点，管理员强制转交处理");
  const [interveneMemberPicker, setInterveneMemberPicker] = useState(false);
  const [interveneSubmitting, setInterveneSubmitting] = useState(false);

  const memberMap = useMemo(() => new Map(members.map((m) => [m.uid, m])), [members]);
  const flatDepts = useMemo(() => flattenDeptsList(deptTree), [deptTree]);
  const deptNameMap = useMemo(() => new Map(flatDepts.map((d) => [d.id, d.name])), [flatDepts]);

  const loadBaseDictionaries = useCallback(async () => {
    try {
      const [catRes, roleRes, postRes] = await Promise.all([
        api.request<{ items: WfCategoryItem[] }>("/categories"),
        api.request<{ items: RbacRoleItem[] }>("/rbac/roles").catch(() => ({ items: [] })),
        api.request<{ items: PostItem[] }>("/org/posts").catch(() => ({ items: [] })),
      ]);
      setCategories(catRes.items || []);
      setRoles(roleRes.items || []);
      setPosts(postRes.items || []);
      if (catRes.items?.length) {
        setTplCategoryId((prev) => prev || catRes.items[0].id);
      }
    } catch (err: any) {
      onToast(err.message || "加载分类字典失败");
    }
  }, [api, onToast]);

  const loadTemplatesManage = useCallback(async () => {
    if (!canViewTemplates) {
      // 若仅拥有台账权限，也拉取普通模板列表供台账筛选使用
      try {
        const res = await api.request<{ items: WfTemplateBrief[] }>("/templates");
        setTemplates(res.items || []);
      } catch (_e) {}
      return;
    }
    setLoadingTpl(true);
    try {
      const res = await api.request<{ items: WfTemplateBrief[] }>("/templates?manage=true");
      setTemplates(res.items || []);
    } catch (err: any) {
      onToast(err.message || "加载审批模板库失败");
    } finally {
      setLoadingTpl(false);
    }
  }, [api, canViewTemplates, onToast]);

  const loadLedgerAndStats = useCallback(async () => {
    if (!canViewLedger) return;
    setLoadingLedger(true);
    try {
      const qs = new URLSearchParams({ scope: "ledger", limit: "200" });
      if (ledgerStatus) qs.set("status", ledgerStatus);
      if (ledgerTemplateId > 0) qs.set("template_id", String(ledgerTemplateId));
      if (ledgerKeyword.trim()) qs.set("keyword", ledgerKeyword.trim());

      const [stRes, listRes] = await Promise.all([
        api.request<StatsOverviewData>("/stats/overview"),
        api.request<{ items: WfInstanceBrief[]; total: number }>(`/instances?${qs.toString()}`),
      ]);
      setStats(stRes);
      setLedgerItems(listRes.items || []);
    } catch (err: any) {
      onToast(err.message || "加载审批数据台账失败");
    } finally {
      setLoadingLedger(false);
    }
  }, [api, canViewLedger, ledgerStatus, ledgerTemplateId, ledgerKeyword, onToast]);

  useEffect(() => {
    loadBaseDictionaries();
    loadTemplatesManage();
  }, [loadBaseDictionaries, loadTemplatesManage]);

  useEffect(() => {
    if (topTab === "ledger" && canViewLedger) {
      loadLedgerAndStats();
    }
  }, [topTab, canViewLedger, loadLedgerAndStats]);

  const filteredTemplates = useMemo(() => {
    return templates.filter((t) => {
      if (filterCatId > 0 && t.category_id !== filterCatId) return false;
      if (tplKeyword.trim()) {
        const kw = tplKeyword.trim().toLowerCase();
        return (
          t.name.toLowerCase().includes(kw) ||
          t.code.toLowerCase().includes(kw) ||
          t.description.toLowerCase().includes(kw)
        );
      }
      return true;
    });
  }, [templates, filterCatId, tplKeyword]);

  // 启用 / 停用模板
  const handleToggleTemplateStatus = async (tpl: WfTemplateBrief) => {
    if (!canDesignTemplates) {
      onToast("您当前无模板设计管理权限");
      return;
    }
    const nextStatus = tpl.status === 1 ? 0 : 1;
    try {
      await api.request(`/templates/${tpl.id}/status`, {
        method: "PATCH",
        body: JSON.stringify({ status: nextStatus }),
      });
      onToast(`已${nextStatus === 1 ? "启用" : "停用"}审批模板「${tpl.name}」`);
      loadTemplatesManage();
    } catch (err: any) {
      onToast(err.message || "状态切换失败");
    }
  };

  // 打开新建自定义审批设计器
  const handleCreateNewTemplate = () => {
    const initSchema = makeDefaultFormSchema();
    setEditingTplId(0);
    setEditingCode("");
    setEditingVersion(1);
    setVersionHistory([]);
    setTplName("新建自定义审批");
    setTplCategoryId(categories[0]?.id || 1);
    setTplColor("#4A90E2");
    setTplIcon("file-check");
    setTplDesc("适用于部门日常综合业务审批流转");
    setTplSortOrder(25);
    setVisibleScope({ type: "ALL", values: [] });
    setSummaryFields(["apply_title"]);
    setFormSchema(initSchema);
    setSelectedWidgetKey(initSchema[0].key);
    setProcessModel(makeDefaultProcessModel());
    setTplSettings({
      allowWithdraw: true,
      autoDeduplicate: true,
      initiatorAutoPass: false,
      requireSignature: false,
      enablePrint: true,
    });
    setPublishNote("");
    setDesignerStep(1);
    setAddMenuAnchorId("");
    setEditingNodeId("");
    setDesignerOpen(true);
  };

  // 打开已有审批模板进入设计器（支持指定历史版本号回看加载）
  const handleEditTemplate = async (templateId: number, version = 0) => {
    try {
      const qs = version > 0 ? `?version=${version}` : "";
      const detail = await api.request<WfTemplateDetail>(`/templates/${templateId}${qs}`);
      setEditingTplId(detail.id);
      setEditingCode(detail.code);
      setEditingVersion(detail.latest_version);
      setVersionHistory(detail.versions || []);
      setTplName(detail.name);
      setTplCategoryId(detail.category_id);
      setTplColor(detail.color || "#4A90E2");
      setTplIcon(detail.icon || "file-check");
      setTplDesc(detail.description || "");
      setTplSortOrder(detail.sort_order ?? 20);
      setVisibleScope(detail.visible_scope || { type: "ALL", values: [] });
      setSummaryFields(detail.summary_fields || []);
      const loadedSchema = Array.isArray(detail.form_schema) && detail.form_schema.length > 0
        ? detail.form_schema
        : makeDefaultFormSchema();
      setFormSchema(loadedSchema);
      setSelectedWidgetKey(loadedSchema[0]?.key || "");
      setProcessModel(
        detail.process_model && detail.process_model.type === "START"
          ? detail.process_model
          : makeDefaultProcessModel()
      );
      const st = detail.settings || {};
      setTplSettings({
        allowWithdraw: st.allowWithdraw !== false,
        autoDeduplicate: st.autoDeduplicate !== false,
        initiatorAutoPass: Boolean(st.initiatorAutoPass),
        requireSignature: Boolean(st.requireSignature),
        enablePrint: st.enablePrint !== false,
      });
      setPublishNote(version > 0 ? `基于历史版本 v${version} 修订发布` : "");
      if (!designerOpen) {
        setDesignerStep(1);
        setDesignerOpen(true);
      }
      setAddMenuAnchorId("");
      setEditingNodeId("");
      if (version > 0) {
        setShowVersionModal(false);
        onToast(`已加载历史版本 v${version} 快照到画布，点击发布上线即可生成新版本`);
      }
    } catch (err: any) {
      onToast(err.message || "读取审批模板详情失败");
    }
  };

  // ==================== 步骤 2: 表单设计器操作 ====================
  const selectedWidget = useMemo(
    () => formSchema.find((w) => w.key === selectedWidgetKey) || null,
    [formSchema, selectedWidgetKey]
  );

  const handleAddWidget = (item: {
    type: WidgetType;
    label: string;
    defaultProps?: FormWidgetSchema["props"];
  }) => {
    const newKey = genUid(item.type);
    const clonedProps = item.defaultProps ? JSON.parse(JSON.stringify(item.defaultProps)) : {};
    const newWidget: FormWidgetSchema = {
      key: newKey,
      type: item.type,
      label: item.label,
      required: item.type !== "notice" && item.type !== "file" && item.type !== "image" && item.type !== "related_instance",
      props: clonedProps,
    };
    setFormSchema((prev) => [...prev, newWidget]);
    setSelectedWidgetKey(newKey);
  };

  const updateSelectedWidget = (patch: Partial<FormWidgetSchema>) => {
    if (!selectedWidget) return;
    const oldKey = selectedWidget.key;
    const nextKey = patch.key !== undefined ? patch.key : oldKey;
    setFormSchema((prev) =>
      prev.map((w) => (w.key === oldKey ? { ...w, ...patch, props: { ...(w.props || {}), ...(patch.props || {}) } } : w))
    );
    if (nextKey !== oldKey) {
      setSelectedWidgetKey(nextKey);
      setSummaryFields((prev) => prev.map((k) => (k === oldKey ? nextKey : k)));
    }
  };

  const moveWidget = (idx: number, dir: -1 | 1) => {
    const target = idx + dir;
    if (target < 0 || target >= formSchema.length) return;
    const next = [...formSchema];
    const [picked] = next.splice(idx, 1);
    next.splice(target, 0, picked);
    setFormSchema(next);
  };

  const duplicateWidget = (idx: number) => {
    const src = formSchema[idx];
    const copyKey = genUid(src.type);
    const copied: FormWidgetSchema = {
      ...JSON.parse(JSON.stringify(src)),
      key: copyKey,
      label: `${src.label}_副本`,
    };
    const next = [...formSchema];
    next.splice(idx + 1, 0, copied);
    setFormSchema(next);
    setSelectedWidgetKey(copyKey);
  };

  const deleteWidget = (idx: number) => {
    if (formSchema.length <= 1) {
      onToast("表单至少需保留 1 个控件");
      return;
    }
    const targetKey = formSchema[idx].key;
    const next = formSchema.filter((_, i) => i !== idx);
    setFormSchema(next);
    setSummaryFields((prev) => prev.filter((k) => k !== targetKey));
    if (selectedWidgetKey === targetKey) {
      setSelectedWidgetKey(next[0]?.key || "");
    }
  };

  // ==================== 步骤 3: 树形流程设计器操作 ====================
  const editingNode = useMemo(
    () => (editingNodeId ? findFlowNode(processModel, editingNodeId) : null),
    [processModel, editingNodeId]
  );

  const buildInitialConditionRule = useCallback((): ConditionRule => {
    const condCandidate =
      formSchema.find((w) => w.props?.isConditionField) ||
      formSchema.find((w) => ["number", "money", "select", "radio"].includes(w.type)) ||
      formSchema.find((w) => w.type !== "notice");
    if (condCandidate) {
      if (condCandidate.type === "number" || condCandidate.type === "money") {
        return { field: condCandidate.key, op: ">=", value: 3 };
      }
      if (condCandidate.props?.options?.length) {
        return { field: condCandidate.key, op: "==", value: condCandidate.props.options[0] };
      }
      return { field: condCandidate.key, op: "not_empty", value: "" };
    }
    return { field: "$initiator.rank_level", op: ">=", value: 1 };
  }, [formSchema]);

  const handleInsertNodeAt = (
    anchorId: string,
    kind: "APPROVAL" | "CC" | "EXCLUSIVE_BRANCH" | "PARALLEL_BRANCH"
  ) => {
    let createdId = "";
    setProcessModel((prev) =>
      insertAfterFlowNode(prev, anchorId, (oldChild) => {
        if (kind === "APPROVAL") {
          createdId = genUid("node_appr");
          return {
            id: createdId,
            type: "APPROVAL",
            name: "审批人",
            props: {
              assigneeType: "DEPT_LEADER",
              leaderLevel: 1,
              multiMode: "AND",
              emptyAction: "TO_ADMIN",
              sameAsInitiator: "NORMAL",
              formPerms: {},
            },
            childNode: oldChild ?? null,
          };
        }
        if (kind === "CC") {
          createdId = genUid("node_cc");
          return {
            id: createdId,
            type: "CC",
            name: "抄送人",
            props: {
              assigneeType: "ROLE",
              roleCodes: roles[0] ? [roles[0].code] : ["org_admin"],
              allowInitiatorAdd: true,
            },
            childNode: oldChild ?? null,
          };
        }
        if (kind === "EXCLUSIVE_BRANCH") {
          const cond1Id = genUid("cond");
          createdId = cond1Id;
          return {
            id: genUid("branch_excl"),
            type: "EXCLUSIVE_BRANCH",
            name: "条件分支",
            conditionNodes: [
              {
                id: cond1Id,
                type: "CONDITION",
                name: "条件 1",
                priority: 1,
                props: {
                  isDefault: false,
                  groupsLogic: "AND",
                  groups: [{ logic: "AND", rules: [buildInitialConditionRule()] }],
                },
                childNode: null,
              },
              {
                id: genUid("cond_def"),
                type: "CONDITION",
                name: "其他情况（默认）",
                priority: 99,
                props: { isDefault: true },
                childNode: null,
              },
            ],
            childNode: oldChild ?? null,
          };
        }
        // PARALLEL_BRANCH
        return {
          id: genUid("branch_para"),
          type: "PARALLEL_BRANCH",
          name: "并行会审分支",
          parallelNodes: [
            {
              id: genUid("para_path"),
              type: "PARALLEL_PATH",
              name: "并行分支 1",
              childNode: {
                id: genUid("node_appr"),
                type: "APPROVAL",
                name: "并行审批 A",
                props: {
                  assigneeType: "DEPT_LEADER",
                  leaderLevel: 1,
                  multiMode: "AND",
                  emptyAction: "TO_ADMIN",
                  formPerms: {},
                },
                childNode: null,
              },
            },
            {
              id: genUid("para_path"),
              type: "PARALLEL_PATH",
              name: "并行分支 2",
              childNode: {
                id: genUid("node_appr"),
                type: "APPROVAL",
                name: "并行审批 B",
                props: {
                  assigneeType: "ROLE",
                  roleCodes: roles[0] ? [roles[0].code] : ["org_admin"],
                  multiMode: "OR",
                  emptyAction: "TO_ADMIN",
                  formPerms: {},
                },
                childNode: null,
              },
            },
          ],
          childNode: oldChild ?? null,
        };
      })
    );
    setAddMenuAnchorId("");
    if (createdId) {
      setEditingNodeId(createdId);
    }
  };

  const handleAddConditionBranch = (gatewayId: string) => {
    const newCondId = genUid("cond");
    setProcessModel((prev) =>
      updateFlowNode(prev, gatewayId, (gw) => {
        const existing = gw.conditionNodes || [];
        const nonDefaults = existing.filter((c) => !c.props?.isDefault);
        const defaults = existing.filter((c) => c.props?.isDefault);
        const nextIdx = nonDefaults.length + 1;
        const newCond: SimpleFlowNode = {
          id: newCondId,
          type: "CONDITION",
          name: `条件 ${nextIdx}`,
          priority: nextIdx,
          props: {
            isDefault: false,
            groupsLogic: "AND",
            groups: [{ logic: "AND", rules: [buildInitialConditionRule()] }],
          },
          childNode: null,
        };
        return {
          ...gw,
          conditionNodes: [...nonDefaults, newCond, ...defaults],
        };
      })
    );
    setEditingNodeId(newCondId);
  };

  const handleAddParallelPath = (gatewayId: string) => {
    setProcessModel((prev) =>
      updateFlowNode(prev, gatewayId, (gw) => {
        const existing = gw.parallelNodes || [];
        const nextIdx = existing.length + 1;
        const newPath: SimpleFlowNode = {
          id: genUid("para_path"),
          type: "PARALLEL_PATH",
          name: `并行分支 ${nextIdx}`,
          childNode: {
            id: genUid("node_appr"),
            type: "APPROVAL",
            name: `并行审批 ${nextIdx}`,
            props: {
              assigneeType: "DEPT_LEADER",
              leaderLevel: 1,
              multiMode: "AND",
              emptyAction: "TO_ADMIN",
              formPerms: {},
            },
            childNode: null,
          },
        };
        return {
          ...gw,
          parallelNodes: [...existing, newPath],
        };
      })
    );
  };

  const patchEditingNode = (patch: Partial<SimpleFlowNode>) => {
    if (!editingNode) return;
    setProcessModel((prev) =>
      updateFlowNode(prev, editingNode.id, (n) => ({
        ...n,
        ...patch,
        props: patch.props ? { ...(n.props || {}), ...patch.props } : n.props,
      }))
    );
  };

  // 生成节点可读摘要文本
  const summarizeNodeBody = useCallback(
    (node: SimpleFlowNode): string => {
      const p = node.props || {};
      if (node.type === "START") {
        if (visibleScope.type === "DEPTS" && visibleScope.values?.length) {
          return `指定部门 (${visibleScope.values.map((id: any) => deptNameMap.get(Number(id)) || `#${id}`).join("、")})`;
        }
        if (visibleScope.type === "ROLES" && visibleScope.values?.length) {
          return `指定角色 (${visibleScope.values.join("、")})`;
        }
        if (visibleScope.type === "USERS" && visibleScope.values?.length) {
          return `指定成员 (${visibleScope.values.map((u: string) => memberMap.get(u)?.real_name || u).join("、")})`;
        }
        return "全公司所有在职员工均可发起";
      }

      if (node.type === "APPROVAL" || node.type === "CC") {
        const at = p.assigneeType || "DEPT_LEADER";
        let who = "";
        if (at === "DEPT_LEADER") {
          who = `发起人第 ${p.leaderLevel || 1} 级主管`;
        } else if (at === "CONTINUOUS_LEADERS") {
          who = `连续向上最多 ${p.maxLevel || 5} 级主管${p.stopRankLevel ? ` (至职级P${p.stopRankLevel})` : ""}`;
        } else if (at === "USERS") {
          const names = (p.userIds || []).map((u) => memberMap.get(u)?.real_name || u);
          who = names.length ? `指定成员：${names.join("、")}` : "未选择具体成员";
        } else if (at === "ROLE") {
          const rNames = (p.roleCodes || []).map((rc) => roles.find((r) => r.code === rc)?.name || rc);
          who = rNames.length ? `角色：${rNames.join("、")}` : "未选择角色";
        } else if (at === "POST") {
          const pNames = (p.postCodes || []).map((pc) => posts.find((pt) => pt.code === pc)?.name || pc);
          who = pNames.length ? `岗位：${pNames.join("、")}` : "未选择岗位";
        } else if (at === "INITIATOR_SELECT") {
          who = `发起人提交时自选 (${p.selectMultiple !== false ? "可多选" : "单选"})`;
        } else if (at === "INITIATOR_SELF") {
          who = "发起人本人";
        } else if (at === "FORM_MEMBER") {
          const fw = formSchema.find((w) => w.key === p.formField);
          who = `表单成员：${fw ? fw.label : p.formField || "未绑定"}`;
        } else if (at === "FORM_DEPT_LEADER") {
          const fw = formSchema.find((w) => w.key === p.formField);
          who = `表单部门主管：${fw ? fw.label : p.formField || "未绑定"}`;
        }

        if (node.type === "APPROVAL") {
          const modeLabel = p.multiMode === "OR" ? "或签" : p.multiMode === "SEQ" ? "依次审批" : "会签";
          const writeCnt = Object.values(p.formPerms || {}).filter((v) => v === "WRITE").length;
          return `${who} · ${modeLabel}${writeCnt > 0 ? ` (${writeCnt}项可编辑)` : ""}`;
        }
        return `${who}${p.allowInitiatorAdd ? " · 允许自选追加" : ""}`;
      }

      if (node.type === "CONDITION") {
        if (p.isDefault) return "当其他条件分支均不满足时进入此默认路径";
        const groups = p.groups || [];
        const rules = groups.flatMap((g) => g.rules || []);
        if (rules.length === 0) return "点击配置分支条件表达式";
        const logicWord = (groups[0]?.logic || p.groupsLogic || "AND") === "OR" ? " 或 " : " 且 ";
        return rules
          .map((r) => {
            let fLabel = r.field;
            if (r.field === "$initiator.dept_id") fLabel = "发起人主部门";
            else if (r.field === "$initiator.rank_level") fLabel = "发起人职级";
            else if (r.field === "$initiator.role_codes") fLabel = "发起人角色";
            else if (r.field === "$initiator.uid") fLabel = "发起人UID";
            else {
              const fw = formSchema.find((w) => w.key === r.field || `${w.key}_total` === r.field);
              if (fw) fLabel = r.field.endsWith("_total") ? `${fw.label}(合计)` : fw.label;
            }
            if (r.op === "not_empty") return `${fLabel} 不为空`;
            const valText =
              r.field === "$initiator.dept_id" && deptNameMap.has(Number(r.value))
                ? deptNameMap.get(Number(r.value))
                : String(r.value ?? "");
            return `${fLabel} ${r.op} ${valText}`;
          })
          .join(logicWord);
      }

      if (node.type === "PARALLEL_PATH") {
        return "并行子分支（所有并行路径均通过后自动汇聚）";
      }

      return node.name;
    },
    [visibleScope, deptNameMap, memberMap, roles, posts, formSchema]
  );

  // 递归渲染 .wf-canvas 中的连线与 `+` 插入按钮
  const renderFlowEdge = (anchorId: string) => {
    const isMenuOpen = addMenuAnchorId === anchorId;
    return (
      <div className="wf-edge">
        <button
          type="button"
          className="wf-add-btn"
          title="在此处插入流程节点"
          onClick={(e) => {
            e.stopPropagation();
            setAddMenuAnchorId(isMenuOpen ? "" : anchorId);
          }}
        >
          <Plus size={15} />
        </button>

        {isMenuOpen && (
          <div
            onClick={(e) => e.stopPropagation()}
            style={{
              position: "relative",
              zIndex: 20,
              marginTop: 8,
              background: "#FFFFFF",
              border: "1px solid #C5DDF8",
              borderRadius: 12,
              padding: 10,
              boxShadow: "0 10px 28px rgba(23, 42, 62, 0.16)",
              display: "grid",
              gridTemplateColumns: "1fr 1fr",
              gap: 8,
              width: 286,
            }}
          >
            <button
              type="button"
              className="oa-btn oa-btn-sm"
              style={{ justifyContent: "flex-start" }}
              onClick={() => handleInsertNodeAt(anchorId, "APPROVAL")}
            >
              <UserCheck size={14} color="#F59E0B" /> 审批人节点
            </button>
            <button
              type="button"
              className="oa-btn oa-btn-sm"
              style={{ justifyContent: "flex-start" }}
              onClick={() => handleInsertNodeAt(anchorId, "CC")}
            >
              <Send size={14} color="#0EA5E9" /> 抄送人节点
            </button>
            <button
              type="button"
              className="oa-btn oa-btn-sm"
              style={{ justifyContent: "flex-start" }}
              onClick={() => handleInsertNodeAt(anchorId, "EXCLUSIVE_BRANCH")}
            >
              <GitBranch size={14} color="#10B981" /> 条件排他分支
            </button>
            <button
              type="button"
              className="oa-btn oa-btn-sm"
              style={{ justifyContent: "flex-start" }}
              onClick={() => handleInsertNodeAt(anchorId, "PARALLEL_BRANCH")}
            >
              <GitMerge size={14} color="#8B5CF6" /> 并行会审分支
            </button>
          </div>
        )}
      </div>
    );
  };

  // 递归渲染整棵 SimpleFlowNode 流程树
  const renderFlowChain = (node: SimpleFlowNode | null | undefined): React.ReactNode => {
    if (!node) return null;

    if (node.type === "EXCLUSIVE_BRANCH") {
      const conds = node.conditionNodes || [];
      return (
        <React.Fragment key={node.id}>
          <div style={{ display: "flex", flexDirection: "column", alignItems: "center" }}>
            <button
              type="button"
              className="oa-btn oa-btn-sm"
              style={{
                marginBottom: -12,
                zIndex: 4,
                borderRadius: 99,
                borderColor: "#10B981",
                color: "#059669",
                background: "#ECFDF5",
              }}
              onClick={() => handleAddConditionBranch(node.id)}
            >
              <Plus size={13} /> 添加条件分支
            </button>

            <div className="wf-branches-row">
              {conds.map((cnode, idx) => {
                const isDef = Boolean(cnode.props?.isDefault);
                const isSelected = editingNodeId === cnode.id;
                return (
                  <div className="wf-branch-col" key={cnode.id}>
                    <div
                      className={`wf-node-card ${isSelected ? "selected" : ""}`}
                      onClick={() => setEditingNodeId(cnode.id)}
                    >
                      <div
                        className="wf-node-head"
                        style={{ background: isDef ? "#64748B" : "#10B981" }}
                      >
                        <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                          <GitBranch size={13} />
                          {cnode.name || `条件 ${idx + 1}`}
                        </span>
                        <span style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 11 }}>
                          {isDef ? "默认兜底" : `优先级 P${cnode.priority || idx + 1}`}
                          {!isDef && (
                            <span
                              title="删除此条件分支"
                              onClick={(e) => {
                                e.stopPropagation();
                                if (editingNodeId === cnode.id) setEditingNodeId("");
                                setProcessModel((prev) => removeFlowNode(prev, cnode.id));
                              }}
                              style={{ cursor: "pointer", padding: "0 3px", opacity: 0.9 }}
                            >
                              ×
                            </span>
                          )}
                        </span>
                      </div>
                      <div className="wf-node-body">
                        <span style={{ lineHeight: 1.45 }}>{summarizeNodeBody(cnode)}</span>
                        <ChevronRight size={15} color="#8798AD" style={{ flexShrink: 0 }} />
                      </div>
                    </div>

                    {renderFlowEdge(cnode.id)}
                    {renderFlowChain(cnode.childNode)}
                  </div>
                );
              })}
            </div>
          </div>

          {renderFlowEdge(node.id)}
          {renderFlowChain(node.childNode)}
        </React.Fragment>
      );
    }

    if (node.type === "PARALLEL_BRANCH") {
      const paras = node.parallelNodes || [];
      return (
        <React.Fragment key={node.id}>
          <div style={{ display: "flex", flexDirection: "column", alignItems: "center" }}>
            <div style={{ display: "flex", gap: 8, marginBottom: -12, zIndex: 4 }}>
              <button
                type="button"
                className="oa-btn oa-btn-sm"
                style={{
                  borderRadius: 99,
                  borderColor: "#8B5CF6",
                  color: "#6D28D9",
                  background: "#F5F3FF",
                }}
                onClick={() => handleAddParallelPath(node.id)}
              >
                <Plus size={13} /> 添加并行分支
              </button>
              <button
                type="button"
                className="oa-btn oa-btn-sm oa-btn-danger"
                style={{ borderRadius: 99 }}
                title="移除整个并行会审结构"
                onClick={() => setProcessModel((prev) => removeFlowNode(prev, node.id))}
              >
                <Trash2 size={12} /> 移除并行组
              </button>
            </div>

            <div className="wf-branches-row">
              {paras.map((pnode, idx) => {
                const isSelected = editingNodeId === pnode.id;
                return (
                  <div className="wf-branch-col" key={pnode.id}>
                    <div
                      className={`wf-node-card ${isSelected ? "selected" : ""}`}
                      onClick={() => setEditingNodeId(pnode.id)}
                    >
                      <div className="wf-node-head" style={{ background: "#8B5CF6" }}>
                        <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                          <GitMerge size={13} />
                          {pnode.name || `并行分支 ${idx + 1}`}
                        </span>
                        {paras.length > 2 && (
                          <span
                            title="删除此并行路径"
                            onClick={(e) => {
                              e.stopPropagation();
                              if (editingNodeId === pnode.id) setEditingNodeId("");
                              setProcessModel((prev) => removeFlowNode(prev, pnode.id));
                            }}
                            style={{ cursor: "pointer", padding: "0 4px" }}
                          >
                            ×
                          </span>
                        )}
                      </div>
                      <div className="wf-node-body">
                        <span>{summarizeNodeBody(pnode)}</span>
                        <ChevronRight size={15} color="#8798AD" />
                      </div>
                    </div>

                    {renderFlowEdge(pnode.id)}
                    {renderFlowChain(pnode.childNode)}
                  </div>
                );
              })}
            </div>
          </div>

          {renderFlowEdge(node.id)}
          {renderFlowChain(node.childNode)}
        </React.Fragment>
      );
    }

    // START / APPROVAL / CC 常规串行节点卡片
    const headBg =
      node.type === "START" ? "#4A90E2" : node.type === "APPROVAL" ? "#F59E0B" : "#0EA5E9";
    const headIcon =
      node.type === "START" ? (
        <Sparkles size={13} />
      ) : node.type === "APPROVAL" ? (
        <UserCheck size={13} />
      ) : (
        <Send size={13} />
      );
    const isSelected = editingNodeId === node.id;

    return (
      <React.Fragment key={node.id}>
        <div
          className={`wf-node-card ${isSelected ? "selected" : ""}`}
          onClick={() => {
            if (node.type === "START") {
              setDesignerStep(1);
              onToast("可在「步骤 1 · 基础设置」中配置发起人可见范围");
            } else {
              setEditingNodeId(node.id);
            }
          }}
        >
          <div className="wf-node-head" style={{ background: headBg }}>
            <span style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
              {headIcon}
              {node.name}
            </span>
            {node.type !== "START" && (
              <span
                title="删除此节点"
                onClick={(e) => {
                  e.stopPropagation();
                  if (editingNodeId === node.id) setEditingNodeId("");
                  setProcessModel((prev) => removeFlowNode(prev, node.id));
                }}
                style={{ cursor: "pointer", padding: "0 4px", fontSize: 15, lineHeight: 1 }}
              >
                ×
              </span>
            )}
          </div>
          <div className="wf-node-body">
            <span style={{ lineHeight: 1.45 }}>{summarizeNodeBody(node)}</span>
            <ChevronRight size={15} color="#8798AD" style={{ flexShrink: 0 }} />
          </div>
        </div>

        {renderFlowEdge(node.id)}
        {renderFlowChain(node.childNode)}
      </React.Fragment>
    );
  };

  // ==================== 步骤 4: 静态校验与发布提交 ====================
  const validationErrors = useMemo(
    () => validateClientTemplate(tplName, formSchema, processModel),
    [tplName, formSchema, processModel]
  );

  const handlePublishTemplate = async () => {
    if (!canDesignTemplates) {
      onToast("当前账号无审批流程设计发布权限 (wf:template:design)");
      return;
    }
    if (validationErrors.length > 0) {
      onToast(validationErrors[0]);
      setDesignerStep(4);
      return;
    }
    setPublishing(true);
    try {
      const payload = {
        code: editingCode,
        name: tplName.trim(),
        icon: tplIcon,
        color: tplColor,
        category_id: tplCategoryId,
        description: tplDesc.trim(),
        visible_scope: visibleScope,
        settings: tplSettings,
        summary_fields: summaryFields.slice(0, 3),
        form_schema: formSchema,
        process_model: processModel,
        publish_note: publishNote.trim(),
        sort_order: tplSortOrder,
      };
      if (editingTplId > 0) {
        const res = await api.request<{ id: number; code: string; version: number }>(
          `/templates/${editingTplId}`,
          {
            method: "PUT",
            body: JSON.stringify(payload),
          }
        );
        onToast(`审批模板「${tplName}」已成功发布新版本 v${res.version}！`);
      } else {
        const res = await api.request<{ id: number; code: string; version: number }>("/templates", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        onToast(`自定义审批「${tplName}」已成功创建并上线 (v${res.version})！`);
      }
      setDesignerOpen(false);
      await loadTemplatesManage();
      onRefreshContext?.();
    } catch (err: any) {
      onToast(err.message || "发布审批模板失败");
    } finally {
      setPublishing(false);
    }
  };

  // ==================== 视图B: 台账详情与强制转交干预 ====================
  const handleOpenLedgerDetail = async (instanceId: number) => {
    try {
      const detail = await api.request<WfInstanceFullDetail>(`/instances/${instanceId}`);
      setViewingInstance(detail);
    } catch (err: any) {
      onToast(err.message || "加载单据详情失败");
    }
  };

  const handleOpenAdminIntervene = async (inst: WfInstanceBrief) => {
    try {
      const detail = await api.request<WfInstanceFullDetail>(`/instances/${inst.id}`);
      const pending = (detail.tasks || []).filter((t) => t.status === "PENDING");
      setInterveneInst({
        instanceId: inst.id,
        serialNo: inst.serial_no,
        title: inst.title,
        currentAssignee: inst.current_assignee_names || "无",
        pendingTasks: pending.map((t) => ({
          id: t.id,
          node_name: t.node_name,
          assignee_name: t.assignee_name,
        })),
      });
      setInterveneTaskId(pending[0]?.id || 0);
      setInterveneTargetUid("");
      setInterveneComment("原审批人异常卡点，管理员执行强制转交干预");
    } catch (err: any) {
      onToast(err.message || "获取审批单待办节点失败");
    }
  };

  const handleConfirmAdminIntervene = async () => {
    if (!interveneInst) return;
    if (!interveneTargetUid) {
      onToast("请选择接替处理的新审批人");
      return;
    }
    setInterveneSubmitting(true);
    try {
      await api.request(`/instances/${interveneInst.instanceId}/transfer`, {
        method: "POST",
        body: JSON.stringify({
          task_id: interveneTaskId,
          target_uid: interveneTargetUid,
          comment: interveneComment.trim() || "管理员强制转交干预",
          admin_intervene: true,
        }),
      });
      onToast(`单据 ${interveneInst.serialNo} 已成功强制转交！`);
      const intervenedId = interveneInst.instanceId;
      setInterveneInst(null);
      await loadLedgerAndStats();
      if (viewingInstance && viewingInstance.instance.id === intervenedId) {
        await handleOpenLedgerDetail(intervenedId);
      }
      onRefreshContext?.();
    } catch (err: any) {
      onToast(err.message || "管理员强制转交失败");
    } finally {
      setInterveneSubmitting(false);
    }
  };

  // ==================== 自定义审批分类管理（新建 / 重命名 / 排序 / 删除） ====================
  const reloadCategoriesOnly = useCallback(async (): Promise<WfCategoryItem[]> => {
    const res = await api.request<{ items: WfCategoryItem[] }>("/categories");
    const list = res.items || [];
    setCategories(list);
    return list;
  }, [api]);

  const openCategoryModal = () => {
    const nextSort = Math.max(0, ...categories.map((c) => Number(c.sort_order) || 0)) + 1;
    setNewCatName("");
    setNewCatSort(nextSort);
    setEditingCatId(0);
    setEditingCatName("");
    setCatModalOpen(true);
  };

  const handleCreateCategory = async () => {
    const name = newCatName.trim();
    if (!name) {
      onToast("请输入新审批分类名称");
      return;
    }
    setCatSubmitting(true);
    try {
      const created = await api.request<WfCategoryItem>("/categories", {
        method: "POST",
        body: JSON.stringify({
          name,
          sort_order: Number(newCatSort) || 0,
        }),
      });
      const latestList = await reloadCategoriesOnly();
      if (designerOpen && created?.id) {
        setTplCategoryId(created.id);
      }
      setNewCatName("");
      setNewCatSort(Math.max(0, ...latestList.map((c) => Number(c.sort_order) || 0)) + 1);
      onToast(`已创建审批分类「${created.name}」${designerOpen ? "并自动选中" : ""}`);
    } catch (err: any) {
      onToast(err.message || "创建审批分类失败");
    } finally {
      setCatSubmitting(false);
    }
  };

  const handleUpdateCategory = async (catId: number) => {
    const name = editingCatName.trim();
    if (!name) {
      onToast("分类名称不能为空");
      return;
    }
    setCatSubmitting(true);
    try {
      await api.request(`/categories/${catId}`, {
        method: "PUT",
        body: JSON.stringify({
          name,
          sort_order: Number(editingCatSort) || 1,
        }),
      });
      await reloadCategoriesOnly();
      await loadTemplatesManage();
      setEditingCatId(0);
      setEditingCatName("");
      onToast("审批分类已更新");
    } catch (err: any) {
      onToast(err.message || "更新审批分类失败");
    } finally {
      setCatSubmitting(false);
    }
  };

  const handleDeleteCategory = async (cat: WfCategoryItem) => {
    const liveCnt = templates.filter((t) => t.category_id === cat.id).length || Number(cat.template_count || 0);
    if (liveCnt > 0) {
      onToast(`「${cat.name}」下仍有 ${liveCnt} 个审批模板，请先调整模板归属后再删除`);
      return;
    }
    if (!window.confirm(`确认删除空分类「${cat.name}」吗？`)) return;
    setCatSubmitting(true);
    try {
      await api.request(`/categories/${cat.id}`, { method: "DELETE" });
      const latestList = await reloadCategoriesOnly();
      if (filterCatId === cat.id) setFilterCatId(0);
      if (tplCategoryId === cat.id && latestList.length > 0) {
        setTplCategoryId(latestList[0].id);
      }
      onToast(`已删除分类「${cat.name}」`);
    } catch (err: any) {
      onToast(err.message || "删除审批分类失败");
    } finally {
      setCatSubmitting(false);
    }
  };

  const renderCategoryModal = () => {
    if (!catModalOpen) return null;
    return (
      <div className="oa-modal-mask" onClick={() => setCatModalOpen(false)}>
        <div
          className="oa-modal"
          style={{ maxWidth: 600, width: "92%" }}
          onClick={(e) => e.stopPropagation()}
        >
          <div className="oa-modal-header">
            <div style={{ display: "flex", alignItems: "center", gap: 8, fontWeight: 700, fontSize: 16 }}>
              <Layers size={18} color="#4A90E2" />
              审批分类管理
            </div>
            <button
              type="button"
              className="oa-btn oa-btn-sm"
              onClick={() => setCatModalOpen(false)}
              title="关闭"
            >
              <X size={15} />
            </button>
          </div>

          <div className="oa-modal-body" style={{ display: "flex", flexDirection: "column", gap: 16 }}>
            <div
              style={{
                background: "#F4F8FD",
                border: "1px solid #C5DDF8",
                borderRadius: 10,
                padding: 12,
              }}
            >
              <div style={{ fontSize: 13, fontWeight: 700, color: "#1E3A5F", marginBottom: 8 }}>
                新增自定义审批分类
              </div>
              <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
                <input
                  className="oa-input"
                  style={{ flex: 1, minWidth: 200 }}
                  placeholder="例如：法务合同、研发项目、仓储物流"
                  value={newCatName}
                  onChange={(e) => setNewCatName(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") {
                      e.preventDefault();
                      handleCreateCategory();
                    }
                  }}
                  autoFocus
                />
                <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
                  <span style={{ fontSize: 12, color: "#52657A" }}>排序</span>
                  <input
                    type="number"
                    className="oa-input"
                    style={{ width: 72 }}
                    min={1}
                    value={newCatSort}
                    onChange={(e) => setNewCatSort(Number(e.target.value) || 1)}
                  />
                </div>
                <button
                  type="button"
                  className="oa-btn oa-btn-primary"
                  disabled={catSubmitting || !newCatName.trim()}
                  onClick={handleCreateCategory}
                >
                  <Plus size={14} /> 添加分类
                </button>
              </div>
              {designerOpen && (
                <div style={{ fontSize: 12, color: "#52657A", marginTop: 6 }}>
                  添加后将自动设为当前审批模板的「所属审批分类」，员工端审批中心同步按新分类展示。
                </div>
              )}
            </div>

            <div>
              <div style={{ fontSize: 13, fontWeight: 700, color: "#172A3E", marginBottom: 8 }}>
                已有审批分类 ({categories.length})
              </div>
              <div style={{ display: "flex", flexDirection: "column", gap: 8, maxHeight: 340, overflowY: "auto" }}>
                {categories.map((cat) => {
                  const cnt = templates.filter((t) => t.category_id === cat.id).length || Number(cat.template_count || 0);
                  const isEditing = editingCatId === cat.id;
                  return (
                    <div
                      key={cat.id}
                      style={{
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        gap: 10,
                        padding: "9px 12px",
                        borderRadius: 9,
                        border: "1px solid #E2EAF2",
                        background: isEditing ? "#F8FBFF" : "#FFFFFF",
                      }}
                    >
                      {isEditing ? (
                        <div style={{ display: "flex", alignItems: "center", gap: 8, flex: 1 }}>
                          <input
                            className="oa-input"
                            style={{ flex: 1, paddingTop: 5, paddingBottom: 5 }}
                            value={editingCatName}
                            onChange={(e) => setEditingCatName(e.target.value)}
                            onKeyDown={(e) => {
                              if (e.key === "Enter") {
                                e.preventDefault();
                                handleUpdateCategory(cat.id);
                              }
                            }}
                          />
                          <input
                            type="number"
                            className="oa-input"
                            style={{ width: 68, paddingTop: 5, paddingBottom: 5 }}
                            min={1}
                            value={editingCatSort}
                            onChange={(e) => setEditingCatSort(Number(e.target.value) || 1)}
                            title="展示排序（数字越小越靠前）"
                          />
                        </div>
                      ) : (
                        <div style={{ display: "flex", alignItems: "center", gap: 8, minWidth: 0 }}>
                          <span
                            style={{
                              fontSize: 11,
                              color: "#64748B",
                              background: "#F1F5F9",
                              borderRadius: 6,
                              padding: "2px 6px",
                              fontFamily: "monospace",
                            }}
                          >
                            #{cat.sort_order}
                          </span>
                          <span style={{ fontWeight: 600, color: "#172A3E", fontSize: 14 }}>{cat.name}</span>
                          <span style={{ fontSize: 12, color: "#8798AD" }}>({cnt} 个模板)</span>
                        </div>
                      )}

                      <div style={{ display: "flex", alignItems: "center", gap: 6, flexShrink: 0 }}>
                        {isEditing ? (
                          <>
                            <button
                              type="button"
                              className="oa-btn oa-btn-sm oa-btn-primary"
                              disabled={catSubmitting}
                              onClick={() => handleUpdateCategory(cat.id)}
                            >
                              保存
                            </button>
                            <button
                              type="button"
                              className="oa-btn oa-btn-sm"
                              onClick={() => setEditingCatId(0)}
                            >
                              取消
                            </button>
                          </>
                        ) : (
                          <>
                            <button
                              type="button"
                              className="oa-btn oa-btn-sm"
                              onClick={() => {
                                setEditingCatId(cat.id);
                                setEditingCatName(cat.name);
                                setEditingCatSort(cat.sort_order || 1);
                              }}
                            >
                              <Edit3 size={13} /> 编辑
                            </button>
                            <button
                              type="button"
                              className="oa-btn oa-btn-sm oa-btn-danger"
                              disabled={catSubmitting || cnt > 0 || categories.length <= 1}
                              title={
                                cnt > 0
                                  ? `该分类下仍有 ${cnt} 个模板，请先调整模板归属`
                                  : categories.length <= 1
                                  ? "系统至少保留 1 个审批分类"
                                  : "删除该空分类"
                              }
                              onClick={() => handleDeleteCategory(cat)}
                            >
                              <Trash2 size={13} /> 删除
                            </button>
                          </>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          </div>

          <div className="oa-modal-footer">
            <button type="button" className="oa-btn oa-btn-primary" onClick={() => setCatModalOpen(false)}>
              完成
            </button>
          </div>
        </div>
      </div>
    );
  };

  // ==================== 若正在打开四步可视化设计器，渲染沉浸式设计器视图 ====================
  if (designerOpen) {
    const bizFields = formSchema.filter((w) => w.type !== "notice");
    const numberOrMoneyFields = formSchema.filter((w) => w.type === "number" || w.type === "money");
    const memberFields = formSchema.filter((w) => w.type === "member");
    const deptFields = formSchema.filter((w) => w.type === "dept");

    return (
      <div className="oa-container">
        {/* 顶部四步设计器工具栏 */}
        <div
          className="oa-card"
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            flexWrap: "wrap",
            gap: 12,
            marginBottom: 16,
            padding: "12px 18px",
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            <button className="oa-btn oa-btn-sm" onClick={() => setDesignerOpen(false)}>
              <ChevronLeft size={15} /> 返回模板库
            </button>
            <div
              className="oa-tpl-icon"
              style={{ width: 34, height: 34, borderRadius: 9, background: tplColor }}
            >
              {renderTemplateIcon(tplIcon, 18)}
            </div>
            <div>
              <div style={{ fontWeight: 700, fontSize: 15, display: "flex", alignItems: "center", gap: 8 }}>
                {tplName || "未命名审批模板"}
                <span className="oa-tag oa-tag-RUNNING">
                  {editingTplId > 0 ? `当前 v${editingVersion} → 发布生成 v${editingVersion + 1}` : "新建 v1"}
                </span>
              </div>
            </div>
          </div>

          {/* 四步导航胶囊 */}
          <div style={{ display: "flex", alignItems: "center", gap: 6, background: "#F4F7FB", padding: 4, borderRadius: 10 }}>
            {[
              { step: 1 as const, label: "1. 基础设置" },
              { step: 2 as const, label: "2. 动态表单设计" },
              { step: 3 as const, label: "3. 树形流程设计" },
              { step: 4 as const, label: "4. 高级策略与发布" },
            ].map((s) => (
              <button
                key={s.step}
                type="button"
                onClick={() => setDesignerStep(s.step)}
                style={{
                  padding: "7px 14px",
                  borderRadius: 8,
                  border: "none",
                  cursor: "pointer",
                  fontWeight: 700,
                  fontSize: 13,
                  background: designerStep === s.step ? "#4A90E2" : "transparent",
                  color: designerStep === s.step ? "#FFFFFF" : "#52657A",
                  transition: "all 0.15s",
                }}
              >
                {s.label}
              </button>
            ))}
          </div>

          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            {editingTplId > 0 && versionHistory.length > 0 && (
              <button className="oa-btn oa-btn-sm" onClick={() => setShowVersionModal(true)}>
                <History size={14} /> 版本历史 ({versionHistory.length})
              </button>
            )}
            <button
              className="oa-btn oa-btn-primary"
              disabled={publishing || !canDesignTemplates}
              onClick={handlePublishTemplate}
            >
              <Check size={16} />
              {publishing ? "发布中..." : "发布上线"}
            </button>
          </div>
        </div>

        {/* ==================== 步骤 1：基础设置 ==================== */}
        {designerStep === 1 && (
          <div className="oa-card" style={{ maxWidth: 820, margin: "0 auto" }}>
            <h3 style={{ marginTop: 0, marginBottom: 18, display: "flex", alignItems: "center", gap: 8 }}>
              <Settings size={18} color="#4A90E2" /> 基础信息与发起权限设置
            </h3>

            <div style={{ display: "grid", gridTemplateColumns: "1fr 260px 120px", gap: 14 }}>
              <div className="oa-field">
                <label className="oa-label">
                  审批模板名称 <span className="oa-req">*</span>
                </label>
                <input
                  className="oa-input"
                  placeholder="例如：项目立项申请、大额合同会签"
                  value={tplName}
                  onChange={(e) => setTplName(e.target.value)}
                />
              </div>

              <div className="oa-field">
                <label
                  className="oa-label"
                  style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 6 }}
                >
                  <span>
                    所属审批分类 <span className="oa-req">*</span>
                  </span>
                  {canDesignTemplates && (
                    <button
                      type="button"
                      onClick={openCategoryModal}
                      style={{
                        border: "none",
                        background: "transparent",
                        color: "#4A90E2",
                        fontSize: 12,
                        fontWeight: 600,
                        cursor: "pointer",
                        padding: 0,
                        display: "inline-flex",
                        alignItems: "center",
                        gap: 2,
                      }}
                    >
                      <Plus size={12} /> 新建 / 管理分类
                    </button>
                  )}
                </label>
                <select
                  className="oa-select"
                  value={tplCategoryId}
                  onChange={(e) => setTplCategoryId(Number(e.target.value))}
                >
                  {categories.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name}
                    </option>
                  ))}
                </select>
              </div>

              <div className="oa-field">
                <label className="oa-label">显示排序</label>
                <input
                  type="number"
                  className="oa-input"
                  value={tplSortOrder}
                  onChange={(e) => setTplSortOrder(Number(e.target.value) || 10)}
                />
              </div>
            </div>

            <div className="oa-field">
              <label className="oa-label">主题色与图标选择</label>
              <div style={{ display: "flex", alignItems: "center", gap: 10, marginBottom: 12, flexWrap: "wrap" }}>
                {THEME_COLORS.map((c) => (
                  <div
                    key={c}
                    onClick={() => setTplColor(c)}
                    style={{
                      width: 28,
                      height: 28,
                      borderRadius: "50%",
                      background: c,
                      cursor: "pointer",
                      border: tplColor === c ? "3px solid #172A3E" : "2px solid #fff",
                      boxShadow: "0 1px 4px rgba(0,0,0,0.15)",
                    }}
                  />
                ))}
              </div>
              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(96px, 1fr))", gap: 8 }}>
                {ICON_OPTIONS.map((ic) => {
                  const active = tplIcon === ic.code;
                  return (
                    <div
                      key={ic.code}
                      onClick={() => setTplIcon(ic.code)}
                      style={{
                        display: "flex",
                        alignItems: "center",
                        gap: 6,
                        padding: "7px 10px",
                        borderRadius: 8,
                        border: `1.5px solid ${active ? tplColor : "#DCE6F0"}`,
                        background: active ? "#EBF4FD" : "#FFFFFF",
                        cursor: "pointer",
                        fontSize: 12,
                        fontWeight: active ? 700 : 500,
                      }}
                    >
                      <span style={{ color: active ? tplColor : "#52657A", display: "inline-flex" }}>
                        {renderTemplateIcon(ic.code, 16)}
                      </span>
                      {ic.label}
                    </div>
                  );
                })}
              </div>
            </div>

            <div className="oa-field">
              <label className="oa-label">模板描述说明</label>
              <textarea
                className="oa-textarea"
                placeholder="向发起员工简要说明该审批的适用范围、规范要求与注意事项..."
                value={tplDesc}
                onChange={(e) => setTplDesc(e.target.value)}
              />
            </div>

            <div className="oa-field">
              <label className="oa-label">谁可以发起此审批 (visible_scope)</label>
              <div style={{ display: "flex", gap: 10, flexWrap: "wrap", marginBottom: 10 }}>
                {[
                  { type: "ALL", label: "全公司全员可发起" },
                  { type: "DEPTS", label: "仅指定部门可发起" },
                  { type: "ROLES", label: "仅指定角色可发起" },
                  { type: "USERS", label: "仅指定成员可发起" },
                ].map((opt) => (
                  <label
                    key={opt.type}
                    style={{
                      display: "inline-flex",
                      alignItems: "center",
                      gap: 6,
                      padding: "8px 14px",
                      borderRadius: 8,
                      border: `1.5px solid ${visibleScope.type === opt.type ? "#4A90E2" : "#DCE6F0"}`,
                      background: visibleScope.type === opt.type ? "#EBF4FD" : "#fff",
                      cursor: "pointer",
                      fontWeight: 600,
                    }}
                  >
                    <input
                      type="radio"
                      name="visibleScopeType"
                      checked={visibleScope.type === opt.type}
                      onChange={() => setVisibleScope({ type: opt.type, values: [] })}
                    />
                    {opt.label}
                  </label>
                ))}
              </div>

              {visibleScope.type === "DEPTS" && (
                <div style={{ padding: 12, background: "#F6F9FC", borderRadius: 8, border: "1px solid #DCE6F0" }}>
                  <div style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center" }}>
                    {(visibleScope.values || []).map((did: number) => (
                      <span key={did} className="oa-tag oa-tag-RUNNING">
                        {deptNameMap.get(Number(did)) || `部门#${did}`}
                      </span>
                    ))}
                    <button type="button" className="oa-btn oa-btn-sm" onClick={() => setScopeDeptPicker(true)}>
                      <Building2 size={14} /> 选择可发起部门
                    </button>
                  </div>
                </div>
              )}

              {visibleScope.type === "ROLES" && (
                <div style={{ padding: 12, background: "#F6F9FC", borderRadius: 8, border: "1px solid #DCE6F0" }}>
                  <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
                    {roles.map((r) => {
                      const checked = (visibleScope.values || []).includes(r.code);
                      return (
                        <label
                          key={r.code}
                          style={{
                            display: "inline-flex",
                            alignItems: "center",
                            gap: 6,
                            padding: "6px 10px",
                            borderRadius: 6,
                            border: `1px solid ${checked ? "#4A90E2" : "#DCE6F0"}`,
                            background: checked ? "#EBF4FD" : "#fff",
                            cursor: "pointer",
                            fontSize: 13,
                          }}
                        >
                          <input
                            type="checkbox"
                            checked={checked}
                            onChange={() => {
                              const cur: string[] = visibleScope.values || [];
                              setVisibleScope({
                                type: "ROLES",
                                values: checked ? cur.filter((x) => x !== r.code) : [...cur, r.code],
                              });
                            }}
                          />
                          {r.name} ({r.code})
                        </label>
                      );
                    })}
                  </div>
                </div>
              )}

              {visibleScope.type === "USERS" && (
                <div style={{ padding: 12, background: "#F6F9FC", borderRadius: 8, border: "1px solid #DCE6F0" }}>
                  <div style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center" }}>
                    {(visibleScope.values || []).map((uid: string) => (
                      <span key={uid} className="oa-tag oa-tag-RUNNING">
                        {memberMap.get(uid)?.real_name || uid}
                      </span>
                    ))}
                    <button type="button" className="oa-btn oa-btn-sm" onClick={() => setScopeMemberPicker(true)}>
                      <Users size={14} /> 选择可发起成员
                    </button>
                  </div>
                </div>
              )}
            </div>

            <div className="oa-field">
              <label className="oa-label">
                列表与 IM 审批卡片摘要字段勾选（最多选 3 个，已选 {summaryFields.length}/3）
              </label>
              <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
                {bizFields
                  .filter((w) => !["image", "file", "signature", "table"].includes(w.type))
                  .map((w) => {
                    const checked = summaryFields.includes(w.key);
                    return (
                      <label
                        key={w.key}
                        style={{
                          display: "inline-flex",
                          alignItems: "center",
                          gap: 6,
                          padding: "6px 12px",
                          borderRadius: 8,
                          border: `1px solid ${checked ? "#4A90E2" : "#DCE6F0"}`,
                          background: checked ? "#EBF4FD" : "#fff",
                          cursor: "pointer",
                          fontSize: 13,
                        }}
                      >
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() => {
                            if (checked) {
                              setSummaryFields((prev) => prev.filter((k) => k !== w.key));
                            } else {
                              if (summaryFields.length >= 3) {
                                onToast("摘要展示字段最多勾选 3 个");
                                return;
                              }
                              setSummaryFields((prev) => [...prev, w.key]);
                            }
                          }}
                        />
                        {w.label}
                      </label>
                    );
                  })}
              </div>
            </div>

            <div style={{ display: "flex", justifyContent: "flex-end", marginTop: 20 }}>
              <button className="oa-btn oa-btn-primary" onClick={() => setDesignerStep(2)}>
                下一步：设计动态表单 <ChevronRight size={15} />
              </button>
            </div>
          </div>
        )}

        {/* ==================== 步骤 2：动态表单设计器 ==================== */}
        {designerStep === 2 && (
          <div
            style={{
              display: "grid",
              gridTemplateColumns: "270px minmax(0, 1fr) 340px",
              gap: 16,
              alignItems: "start",
            }}
          >
            {/* 左侧控件库 */}
            <div className="oa-card" style={{ padding: 14 }}>
              <div style={{ fontWeight: 700, marginBottom: 10, display: "flex", alignItems: "center", gap: 6 }}>
                <Layers size={16} color="#4A90E2" /> 表单控件库 (点击添加)
              </div>
              {WIDGET_LIBRARY.map((grp) => (
                <div key={grp.group} style={{ marginBottom: 14 }}>
                  <div style={{ fontSize: 12, color: "#8798AD", fontWeight: 600, marginBottom: 6 }}>{grp.group}</div>
                  <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 7 }}>
                    {grp.items.map((item) => (
                      <button
                        key={item.type}
                        type="button"
                        className="oa-btn oa-btn-sm"
                        style={{ justifyContent: "flex-start", padding: "7px 9px", fontWeight: 500 }}
                        onClick={() => handleAddWidget(item)}
                      >
                        <span style={{ color: "#4A90E2", display: "inline-flex" }}>{item.icon}</span>
                        <span style={{ overflow: "hidden", textOverflow: "ellipsis" }}>{item.label}</span>
                      </button>
                    ))}
                  </div>
                </div>
              ))}
            </div>

            {/* 中间手机仿真画布 */}
            <div
              className="oa-card"
              style={{
                background: "#F4F7FB",
                display: "flex",
                flexDirection: "column",
                alignItems: "center",
                padding: "20px 14px",
              }}
            >
              <div
                style={{
                  width: "100%",
                  maxWidth: 420,
                  background: "#FFFFFF",
                  borderRadius: 24,
                  border: "6px solid #1E293B",
                  boxShadow: "0 14px 36px rgba(15, 23, 42, 0.14)",
                  overflow: "hidden",
                }}
              >
                {/* 仿真手机顶部栏 */}
                <div
                  style={{
                    background: tplColor,
                    color: "#fff",
                    padding: "14px 16px",
                    fontWeight: 700,
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                  }}
                >
                  <span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}>
                    {renderTemplateIcon(tplIcon, 17)}
                    {tplName || "审批表单预览"}
                  </span>
                  <span style={{ fontSize: 12, opacity: 0.85 }}>{formSchema.length} 个控件</span>
                </div>

                {/* 手机表单控件列表 */}
                <div style={{ padding: 14, minHeight: 460, maxHeight: 620, overflowY: "auto", background: "#F8FAFC" }}>
                  {formSchema.map((w, idx) => {
                    const isSel = w.key === selectedWidgetKey;
                    const p = w.props || {};
                    return (
                      <div
                        key={w.key}
                        onClick={() => setSelectedWidgetKey(w.key)}
                        style={{
                          position: "relative",
                          background: w.type === "notice" ? "#EBF4FD" : "#FFFFFF",
                          border: `2px solid ${isSel ? "#4A90E2" : "#E2E8F0"}`,
                          borderRadius: 10,
                          padding: "11px 12px",
                          marginBottom: 10,
                          cursor: "pointer",
                          boxShadow: isSel ? "0 0 0 3px rgba(74,144,226,0.16)" : "none",
                          transition: "all 0.14s",
                        }}
                      >
                        {/* 控件操作角标 */}
                        <div
                          style={{
                            display: "flex",
                            alignItems: "center",
                            justifyContent: "space-between",
                            marginBottom: 6,
                          }}
                        >
                          <div style={{ fontWeight: 600, fontSize: 13, color: "#172A3E" }}>
                            {w.type === "notice" ? "说明横幅" : w.label}
                            {w.required && w.type !== "notice" && <span className="oa-req">*</span>}
                            {p.isConditionField && (
                              <span
                                className="oa-tag oa-tag-APPROVED"
                                style={{ marginLeft: 6, fontSize: 10, padding: "1px 6px" }}
                              >
                                分支条件字段
                              </span>
                            )}
                          </div>
                          <div style={{ display: "flex", gap: 3 }} onClick={(e) => e.stopPropagation()}>
                            <button
                              type="button"
                              className="oa-btn oa-btn-sm"
                              style={{ padding: "2px 5px" }}
                              title="上移"
                              disabled={idx === 0}
                              onClick={() => moveWidget(idx, -1)}
                            >
                              <ArrowUp size={12} />
                            </button>
                            <button
                              type="button"
                              className="oa-btn oa-btn-sm"
                              style={{ padding: "2px 5px" }}
                              title="下移"
                              disabled={idx === formSchema.length - 1}
                              onClick={() => moveWidget(idx, 1)}
                            >
                              <ArrowDown size={12} />
                            </button>
                            <button
                              type="button"
                              className="oa-btn oa-btn-sm"
                              style={{ padding: "2px 5px" }}
                              title="复制"
                              onClick={() => duplicateWidget(idx)}
                            >
                              <Copy size={12} />
                            </button>
                            <button
                              type="button"
                              className="oa-btn oa-btn-sm oa-btn-danger"
                              style={{ padding: "2px 5px" }}
                              title="删除"
                              onClick={() => deleteWidget(idx)}
                            >
                              <Trash2 size={12} />
                            </button>
                          </div>
                        </div>

                        {/* 仿真预览内容 */}
                        {w.type === "notice" ? (
                          <div style={{ fontSize: 12, color: "#1E40AF" }}>{p.content || w.label}</div>
                        ) : w.type === "table" ? (
                          <div
                            style={{
                              fontSize: 12,
                              background: "#F8FAFC",
                              border: "1px dashed #CBD5E1",
                              borderRadius: 6,
                              padding: 8,
                            }}
                          >
                            <div style={{ color: "#52657A", marginBottom: 4 }}>
                              子表列：{(p.columns || []).map((c) => `${c.label}${c.summary ? "(求和)" : ""}`).join(" | ") || "未配置列"}
                            </div>
                            {p.summaryField && (
                              <div style={{ color: "#4A90E2" }}>自动汇总至字段：{p.summaryField}</div>
                            )}
                          </div>
                        ) : w.type === "radio" || w.type === "checkbox" || w.type === "select" ? (
                          <div style={{ fontSize: 12, color: "#64748B" }}>
                            选项：{(p.options || []).join(" / ") || "暂无选项"}
                          </div>
                        ) : w.type === "date_range" ? (
                          <div style={{ fontSize: 12, color: "#64748B" }}>
                            开始时间 至 结束时间（按{p.unit === "hour" ? "小时" : "天"}核算
                            {p.durationField ? ` → 写入 ${p.durationField}` : ""}）
                          </div>
                        ) : (
                          <div
                            style={{
                              fontSize: 12,
                              color: "#94A3B8",
                              padding: "6px 8px",
                              background: "#F8FAFC",
                              borderRadius: 6,
                              border: "1px solid #EEF2F6",
                            }}
                          >
                            {p.placeholder || `[${w.type}] key: ${w.key}`}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              </div>

              <div style={{ display: "flex", gap: 10, marginTop: 14 }}>
                <button className="oa-btn" onClick={() => setDesignerStep(1)}>
                  <ChevronLeft size={15} /> 上一步
                </button>
                <button className="oa-btn oa-btn-primary" onClick={() => setDesignerStep(3)}>
                  下一步：配置审批流程树 <ChevronRight size={15} />
                </button>
              </div>
            </div>

            {/* 右侧字段属性配置面板 */}
            <div className="oa-card" style={{ padding: 16 }}>
              <div style={{ fontWeight: 700, marginBottom: 12, display: "flex", alignItems: "center", gap: 6 }}>
                <Sliders size={16} color="#4A90E2" /> 控件属性配置
              </div>
              {!selectedWidget ? (
                <div style={{ color: "#8798AD", padding: "32px 0", textAlign: "center" }}>
                  请点击中间手机画布中的控件进行编辑
                </div>
              ) : (
                <div>
                  <div className="oa-field">
                    <label className="oa-label">控件类型</label>
                    <input className="oa-input" disabled value={selectedWidget.type} />
                  </div>

                  <div className="oa-field">
                    <label className="oa-label">字段唯一标识 (key)</label>
                    <input
                      className="oa-input"
                      value={selectedWidget.key}
                      onChange={(e) => updateSelectedWidget({ key: e.target.value.replace(/\s+/g, "_") })}
                    />
                  </div>

                  <div className="oa-field">
                    <label className="oa-label">控件标题 (label)</label>
                    <input
                      className="oa-input"
                      value={selectedWidget.label}
                      onChange={(e) => updateSelectedWidget({ label: e.target.value })}
                    />
                  </div>

                  {selectedWidget.type === "notice" ? (
                    <div className="oa-field">
                      <label className="oa-label">说明提示正文</label>
                      <textarea
                        className="oa-textarea"
                        value={selectedWidget.props?.content || ""}
                        onChange={(e) => updateSelectedWidget({ props: { content: e.target.value } })}
                      />
                    </div>
                  ) : (
                    <>
                      <div style={{ display: "flex", flexDirection: "column", gap: 8, marginBottom: 14 }}>
                        <label style={{ display: "flex", alignItems: "center", gap: 8, cursor: "pointer" }}>
                          <input
                            type="checkbox"
                            checked={Boolean(selectedWidget.required)}
                            onChange={(e) => updateSelectedWidget({ required: e.target.checked })}
                          />
                          设为必填字段
                        </label>
                        <label style={{ display: "flex", alignItems: "center", gap: 8, cursor: "pointer" }}>
                          <input
                            type="checkbox"
                            checked={Boolean(selectedWidget.props?.isConditionField)}
                            onChange={(e) =>
                              updateSelectedWidget({ props: { isConditionField: e.target.checked } })
                            }
                          />
                          标记为流程分支条件字段
                        </label>
                      </div>

                      {["text", "textarea", "number", "money", "select"].includes(selectedWidget.type) && (
                        <div className="oa-field">
                          <label className="oa-label">占位提示文本 (placeholder)</label>
                          <input
                            className="oa-input"
                            value={selectedWidget.props?.placeholder || ""}
                            onChange={(e) => updateSelectedWidget({ props: { placeholder: e.target.value } })}
                          />
                        </div>
                      )}

                      {/* 单选 / 多选 / 下拉选项增删 */}
                      {["radio", "checkbox", "select"].includes(selectedWidget.type) && (
                        <div className="oa-field">
                          <label className="oa-label">可选项列表配置</label>
                          <div style={{ display: "flex", flexDirection: "column", gap: 6, marginBottom: 8 }}>
                            {(selectedWidget.props?.options || []).map((opt, oIdx) => (
                              <div key={oIdx} style={{ display: "flex", gap: 6 }}>
                                <input
                                  className="oa-input"
                                  value={opt}
                                  onChange={(e) => {
                                    const nextOpts = [...(selectedWidget.props?.options || [])];
                                    nextOpts[oIdx] = e.target.value;
                                    updateSelectedWidget({ props: { options: nextOpts } });
                                  }}
                                />
                                <button
                                  type="button"
                                  className="oa-btn oa-btn-sm oa-btn-danger"
                                  onClick={() => {
                                    const nextOpts = (selectedWidget.props?.options || []).filter(
                                      (_, i) => i !== oIdx
                                    );
                                    updateSelectedWidget({ props: { options: nextOpts } });
                                  }}
                                >
                                  <Trash2 size={13} />
                                </button>
                              </div>
                            ))}
                          </div>
                          <div style={{ display: "flex", gap: 6 }}>
                            <input
                              className="oa-input"
                              placeholder="输入新选项名称"
                              value={newOptionInput}
                              onChange={(e) => setNewOptionInput(e.target.value)}
                            />
                            <button
                              type="button"
                              className="oa-btn oa-btn-sm oa-btn-primary"
                              onClick={() => {
                                const v = newOptionInput.trim();
                                if (!v) return;
                                updateSelectedWidget({
                                  props: { options: [...(selectedWidget.props?.options || []), v] },
                                });
                                setNewOptionInput("");
                              }}
                            >
                              <Plus size={14} /> 添加
                            </button>
                          </div>
                        </div>
                      )}

                      {/* 日期时间区间自动时长配置 */}
                      {selectedWidget.type === "date_range" && (
                        <div
                          style={{
                            padding: 12,
                            background: "#F6F9FC",
                            borderRadius: 8,
                            border: "1px solid #DCE6F0",
                            marginBottom: 14,
                          }}
                        >
                          <div className="oa-field">
                            <label className="oa-label">时长核算单位</label>
                            <select
                              className="oa-select"
                              value={selectedWidget.props?.unit || "day"}
                              onChange={(e) =>
                                updateSelectedWidget({
                                  props: { unit: e.target.value === "hour" ? "hour" : "day" },
                                })
                              }
                            >
                              <option value="day">按天 (day)</option>
                              <option value="hour">按小时 (hour)</option>
                            </select>
                          </div>
                          <label style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 12 }}>
                            <input
                              type="checkbox"
                              checked={selectedWidget.props?.showTime !== false}
                              onChange={(e) => updateSelectedWidget({ props: { showTime: e.target.checked } })}
                            />
                            精确到小时分钟选择
                          </label>
                          <div className="oa-field" style={{ marginBottom: 0 }}>
                            <label className="oa-label">自动写入时长目标字段 (durationField)</label>
                            <select
                              className="oa-select"
                              value={selectedWidget.props?.durationField || ""}
                              onChange={(e) =>
                                updateSelectedWidget({ props: { durationField: e.target.value } })
                              }
                            >
                              <option value="">不绑定外部字段</option>
                              {numberOrMoneyFields.map((nf) => (
                                <option key={nf.key} value={nf.key}>
                                  {nf.label} ({nf.key})
                                </option>
                              ))}
                            </select>
                          </div>
                        </div>
                      )}

                      {/* 成员 / 部门多选配置 */}
                      {(selectedWidget.type === "member" || selectedWidget.type === "dept") && (
                        <label style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 14 }}>
                          <input
                            type="checkbox"
                            checked={Boolean(selectedWidget.props?.multiple)}
                            onChange={(e) => updateSelectedWidget({ props: { multiple: e.target.checked } })}
                          />
                          允许同时选择多项
                        </label>
                      )}

                      {/* 明细子表 table 列定义与自动求和配置 */}
                      {selectedWidget.type === "table" && (
                        <div
                          style={{
                            padding: 12,
                            background: "#F6F9FC",
                            borderRadius: 10,
                            border: "1px solid #DCE6F0",
                          }}
                        >
                          <div style={{ fontWeight: 700, fontSize: 13, marginBottom: 8 }}>明细子表列定义</div>
                          {(selectedWidget.props?.columns || []).map((col, cIdx) => (
                            <div
                              key={cIdx}
                              style={{
                                background: "#fff",
                                border: "1px solid #DCE6F0",
                                borderRadius: 8,
                                padding: 8,
                                marginBottom: 8,
                              }}
                            >
                              <div style={{ display: "grid", gridTemplateColumns: "1fr 90px auto", gap: 6, marginBottom: 6 }}>
                                <input
                                  className="oa-input"
                                  placeholder="列标题"
                                  value={col.label}
                                  onChange={(e) => {
                                    const cols = [...(selectedWidget.props?.columns || [])];
                                    cols[cIdx] = { ...cols[cIdx], label: e.target.value };
                                    updateSelectedWidget({ props: { columns: cols } });
                                  }}
                                />
                                <select
                                  className="oa-select"
                                  value={col.type}
                                  onChange={(e) => {
                                    const cols = [...(selectedWidget.props?.columns || [])];
                                    cols[cIdx] = {
                                      ...cols[cIdx],
                                      type: e.target.value as TableColumnSchema["type"],
                                    };
                                    updateSelectedWidget({ props: { columns: cols } });
                                  }}
                                >
                                  <option value="text">文本</option>
                                  <option value="number">数字</option>
                                  <option value="money">金额</option>
                                  <option value="date">日期</option>
                                  <option value="select">下拉</option>
                                </select>
                                <button
                                  type="button"
                                  className="oa-btn oa-btn-sm oa-btn-danger"
                                  onClick={() => {
                                    const cols = (selectedWidget.props?.columns || []).filter(
                                      (_, i) => i !== cIdx
                                    );
                                    updateSelectedWidget({ props: { columns: cols } });
                                  }}
                                >
                                  <Trash2 size={12} />
                                </button>
                              </div>
                              <div style={{ display: "flex", alignItems: "center", gap: 10, fontSize: 12 }}>
                                <input
                                  className="oa-input"
                                  style={{ padding: "4px 8px", fontSize: 12 }}
                                  placeholder="列key"
                                  value={col.key}
                                  onChange={(e) => {
                                    const cols = [...(selectedWidget.props?.columns || [])];
                                    cols[cIdx] = { ...cols[cIdx], key: e.target.value.replace(/\s+/g, "_") };
                                    updateSelectedWidget({ props: { columns: cols } });
                                  }}
                                />
                                <label style={{ display: "inline-flex", alignItems: "center", gap: 4, whiteSpace: "nowrap" }}>
                                  <input
                                    type="checkbox"
                                    checked={Boolean(col.required)}
                                    onChange={(e) => {
                                      const cols = [...(selectedWidget.props?.columns || [])];
                                      cols[cIdx] = { ...cols[cIdx], required: e.target.checked };
                                      updateSelectedWidget({ props: { columns: cols } });
                                    }}
                                  />
                                  必填
                                </label>
                                {(col.type === "number" || col.type === "money") && (
                                  <label style={{ display: "inline-flex", alignItems: "center", gap: 4, whiteSpace: "nowrap", color: "#2563EB" }}>
                                    <input
                                      type="checkbox"
                                      checked={Boolean(col.summary)}
                                      onChange={(e) => {
                                        const cols = [...(selectedWidget.props?.columns || [])];
                                        cols[cIdx] = { ...cols[cIdx], summary: e.target.checked };
                                        updateSelectedWidget({ props: { columns: cols } });
                                      }}
                                    />
                                    求和
                                  </label>
                                )}
                              </div>
                              {col.type === "select" && (
                                <input
                                  className="oa-input"
                                  style={{ marginTop: 6, padding: "4px 8px", fontSize: 12 }}
                                  placeholder="下拉选项（逗号分隔）"
                                  value={(col.options || []).join(",")}
                                  onChange={(e) => {
                                    const cols = [...(selectedWidget.props?.columns || [])];
                                    cols[cIdx] = {
                                      ...cols[cIdx],
                                      options: e.target.value
                                        .split(/[,，]/)
                                        .map((s) => s.trim())
                                        .filter(Boolean),
                                    };
                                    updateSelectedWidget({ props: { columns: cols } });
                                  }}
                                />
                              )}
                            </div>
                          ))}

                          <button
                            type="button"
                            className="oa-btn oa-btn-sm"
                            style={{ width: "100%", marginBottom: 10 }}
                            onClick={() => {
                              const cols = [...(selectedWidget.props?.columns || [])];
                              cols.push({
                                key: genUid("col"),
                                label: `列${cols.length + 1}`,
                                type: "text",
                                required: false,
                              });
                              updateSelectedWidget({ props: { columns: cols } });
                            }}
                          >
                            <Plus size={13} /> 新增明细列
                          </button>

                          <div className="oa-field" style={{ marginBottom: 0 }}>
                            <label className="oa-label" style={{ fontSize: 12 }}>
                              求和结果自动写入主表字段 (summaryField)
                            </label>
                            <select
                              className="oa-select"
                              value={selectedWidget.props?.summaryField || ""}
                              onChange={(e) =>
                                updateSelectedWidget({ props: { summaryField: e.target.value } })
                              }
                            >
                              <option value="">仅生成内部汇总变量 ({selectedWidget.key}_total)</option>
                              {numberOrMoneyFields.map((nf) => (
                                <option key={nf.key} value={nf.key}>
                                  {nf.label} ({nf.key})
                                </option>
                              ))}
                            </select>
                          </div>
                        </div>
                      )}
                    </>
                  )}
                </div>
              )}
            </div>
          </div>
        )}

        {/* ==================== 步骤 3：卡片式树形流程设计器 ==================== */}
        {designerStep === 3 && (
          <div className="oa-card">
            <div
              style={{
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                marginBottom: 14,
                flexWrap: "wrap",
                gap: 10,
              }}
            >
              <div>
                <div style={{ fontWeight: 700, fontSize: 15 }}>
                  企业微信同款可视化树形流程编排（点击连线「+」插入审批/抄送/条件分支/并行会审，点击卡片配置策略与字段权限）
                </div>
              </div>
              <div style={{ display: "flex", gap: 8 }}>
                <button className="oa-btn oa-btn-sm" onClick={() => setDesignerStep(2)}>
                  <ChevronLeft size={14} /> 上一步：表单设计
                </button>
                <button className="oa-btn oa-btn-sm oa-btn-primary" onClick={() => setDesignerStep(4)}>
                  下一步：高级策略与发布 <ChevronRight size={14} />
                </button>
              </div>
            </div>

            <div className="wf-canvas" onClick={() => setAddMenuAnchorId("")}>
              {renderFlowChain(processModel)}

              {/* 流程终点圆牌 */}
              <div
                style={{
                  padding: "7px 20px",
                  borderRadius: 99,
                  background: "#CBD5E1",
                  color: "#334155",
                  fontWeight: 700,
                  fontSize: 12,
                }}
              >
                流程办结归档
              </div>
            </div>
          </div>
        )}

        {/* ==================== 步骤 4：高级策略与发布 ==================== */}
        {designerStep === 4 && (
          <div className="oa-card" style={{ maxWidth: 820, margin: "0 auto" }}>
            <h3 style={{ marginTop: 0, marginBottom: 16, display: "flex", alignItems: "center", gap: 8 }}>
              <ShieldAlert size={18} color="#4A90E2" /> 高级流转策略与新版本快照发布
            </h3>

            <div style={{ display: "flex", flexDirection: "column", gap: 12, marginBottom: 20 }}>
              {[
                {
                  key: "allowWithdraw" as const,
                  title: "允许发起人撤回审批单",
                  desc: "开启后，在审批最终办结前，发起人可随时主动撤回申请单。",
                },
                {
                  key: "autoDeduplicate" as const,
                  title: "同一审批人自动去重",
                  desc: "开启后，若同一名审批人在相邻或后续节点重复出现，系统自动免审通过避免重复打扰。",
                },
                {
                  key: "initiatorAutoPass" as const,
                  title: "发起人等于审批人时自动通过",
                  desc: "开启后，若当前节点解析出的审批人恰好是申请人自己，自动跳过该节点个人任务。",
                },
                {
                  key: "requireSignature" as const,
                  title: "审批同意需手写电子签名",
                  desc: "开启后，所有审批人在点击“同意”时必须手写绘制电子签名存档，适用于财务付款与用印合同。",
                },
                {
                  key: "enablePrint" as const,
                  title: "允许打印审批凭证单",
                  desc: "开启后，详情页支持一键生成纯净版财务报销/归档打印单据。",
                },
              ].map((item) => (
                <label
                  key={item.key}
                  style={{
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                    padding: "13px 16px",
                    borderRadius: 10,
                    border: "1px solid #DCE6F0",
                    background: tplSettings[item.key] ? "#F8FBFF" : "#FFFFFF",
                    cursor: "pointer",
                  }}
                >
                  <div>
                    <div style={{ fontWeight: 700, marginBottom: 3 }}>{item.title}</div>
                    <div style={{ fontSize: 12, color: "#52657A" }}>{item.desc}</div>
                  </div>
                  <input
                    type="checkbox"
                    style={{ width: 18, height: 18 }}
                    checked={tplSettings[item.key]}
                    onChange={(e) =>
                      setTplSettings((prev) => ({ ...prev, [item.key]: e.target.checked }))
                    }
                  />
                </label>
              ))}
            </div>

            <div className="oa-field">
              <label className="oa-label">版本发布说明 (publish_note)</label>
              <input
                className="oa-input"
                placeholder="例如：新增大额采购二级总监分支，并开放财务复核节点对实报金额的编辑权限"
                value={publishNote}
                onChange={(e) => setPublishNote(e.target.value)}
              />
            </div>

            {/* 发布前静态校验检查报告 */}
            <div
              style={{
                padding: 14,
                borderRadius: 10,
                marginBottom: 20,
                background: validationErrors.length === 0 ? "#ECFDF5" : "#FEF2F2",
                border: `1px solid ${validationErrors.length === 0 ? "#A7F3D0" : "#FECACA"}`,
              }}
            >
              {validationErrors.length === 0 ? (
                <div style={{ display: "flex", alignItems: "center", gap: 8, color: "#059669", fontWeight: 700 }}>
                  <CheckCircle2 size={18} />
                  静态模型预检通过！共 {formSchema.length} 个表单控件，树形流程结构合法。发布后将生成新版本快照，已在途审批单不受影响。
                </div>
              ) : (
                <div>
                  <div
                    style={{
                      display: "flex",
                      alignItems: "center",
                      gap: 8,
                      color: "#DC2626",
                      fontWeight: 700,
                      marginBottom: 6,
                    }}
                  >
                    <AlertTriangle size={18} /> 发布前请先完善以下 {validationErrors.length} 项配置：
                  </div>
                  <ul style={{ margin: 0, paddingLeft: 20, color: "#B91C1C", fontSize: 13 }}>
                    {validationErrors.map((err, i) => (
                      <li key={i}>{err}</li>
                    ))}
                  </ul>
                </div>
              )}
            </div>

            <div style={{ display: "flex", justifyContent: "space-between" }}>
              <button className="oa-btn" onClick={() => setDesignerStep(3)}>
                <ChevronLeft size={15} /> 上一步：流程树设计
              </button>
              <button
                className="oa-btn oa-btn-primary"
                disabled={publishing || !canDesignTemplates}
                onClick={handlePublishTemplate}
              >
                <Check size={16} />
                {publishing
                  ? "正在发布新版本快照..."
                  : editingTplId > 0
                  ? `确认发布新版本 (v${editingVersion + 1})`
                  : "确认创建并发布上线 (v1)"}
              </button>
            </div>
          </div>
        )}

        {/* ==================== 节点配置弹窗 (APPROVAL / CC / CONDITION / PARALLEL_PATH) ==================== */}
        {editingNode && (
          <div className="oa-modal-mask" onClick={() => setEditingNodeId("")}>
            <div
              className="oa-modal"
              style={{ maxWidth: 680 }}
              onClick={(e) => e.stopPropagation()}
            >
              <div className="oa-modal-header">
                <span style={{ display: "flex", alignItems: "center", gap: 8 }}>
                  {editingNode.type === "APPROVAL" && <UserCheck size={18} color="#F59E0B" />}
                  {editingNode.type === "CC" && <Send size={18} color="#0EA5E9" />}
                  {editingNode.type === "CONDITION" && <GitBranch size={18} color="#10B981" />}
                  {editingNode.type === "PARALLEL_PATH" && <GitMerge size={18} color="#8B5CF6" />}
                  配置节点：{editingNode.name}
                </span>
                <button className="oa-btn oa-btn-sm" onClick={() => setEditingNodeId("")}>
                  <X size={15} />
                </button>
              </div>

              <div className="oa-modal-body">
                <div className="oa-field">
                  <label className="oa-label">节点显示名称</label>
                  <input
                    className="oa-input"
                    value={editingNode.name}
                    onChange={(e) => patchEditingNode({ name: e.target.value })}
                  />
                </div>

                {/* ---------- 1. APPROVAL / CC 节点配置 ---------- */}
                {(editingNode.type === "APPROVAL" || editingNode.type === "CC") && (() => {
                  const np = editingNode.props || {};
                  const curStrategy = np.assigneeType || "DEPT_LEADER";
                  const curPerms = np.formPerms || {};

                  return (
                    <>
                      <div className="oa-field">
                        <label className="oa-label">
                          {editingNode.type === "APPROVAL" ? "审批人寻址策略 (8 大类)" : "抄送人寻址策略"}
                        </label>
                        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
                          {ASSIGNEE_STRATEGIES.filter(
                            (st) => editingNode.type === "APPROVAL" || st.value !== "INITIATOR_SELECT"
                          ).map((st) => {
                            const active = curStrategy === st.value;
                            return (
                              <div
                                key={st.value}
                                onClick={() => patchEditingNode({ props: { assigneeType: st.value } })}
                                style={{
                                  padding: "9px 12px",
                                  borderRadius: 9,
                                  border: `1.5px solid ${active ? "#4A90E2" : "#DCE6F0"}`,
                                  background: active ? "#EBF4FD" : "#FFFFFF",
                                  cursor: "pointer",
                                }}
                              >
                                <div style={{ fontWeight: 700, fontSize: 13, color: active ? "#1D4ED8" : "#172A3E" }}>
                                  {st.label}
                                </div>
                                <div style={{ fontSize: 11, color: "#52657A", marginTop: 2 }}>{st.desc}</div>
                              </div>
                            );
                          })}
                        </div>
                      </div>

                      {/* 策略细分参数 */}
                      {curStrategy === "DEPT_LEADER" && (
                        <div className="oa-field">
                          <label className="oa-label">指定主管层级 (leaderLevel)</label>
                          <select
                            className="oa-select"
                            value={np.leaderLevel || 1}
                            onChange={(e) => patchEditingNode({ props: { leaderLevel: Number(e.target.value) } })}
                          >
                            <option value={1}>第 1 级主管（直属上级 / 本部门负责人）</option>
                            <option value={2}>第 2 级主管（上级分管总监）</option>
                            <option value={3}>第 3 级主管（事业部/副总裁）</option>
                            <option value={4}>第 4 级主管（总经理/CEO）</option>
                          </select>
                        </div>
                      )}

                      {curStrategy === "CONTINUOUS_LEADERS" && (
                        <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
                          <div className="oa-field">
                            <label className="oa-label">最多向上审批级数 (maxLevel)</label>
                            <input
                              type="number"
                              min={1}
                              max={10}
                              className="oa-input"
                              value={np.maxLevel ?? 3}
                              onChange={(e) => patchEditingNode({ props: { maxLevel: Number(e.target.value) || 3 } })}
                            />
                          </div>
                          <div className="oa-field">
                            <label className="oa-label">达到指定职级即停止 (0为不限)</label>
                            <input
                              type="number"
                              min={0}
                              max={20}
                              className="oa-input"
                              value={np.stopRankLevel ?? 0}
                              onChange={(e) =>
                                patchEditingNode({ props: { stopRankLevel: Number(e.target.value) || 0 } })
                              }
                            />
                          </div>
                        </div>
                      )}

                      {curStrategy === "USERS" && (
                        <div className="oa-field">
                          <label className="oa-label">指定固定人员名单</label>
                          <div style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center" }}>
                            {(np.userIds || []).map((uid) => (
                              <span key={uid} className="oa-tag oa-tag-RUNNING">
                                {memberMap.get(uid)?.real_name || uid}
                              </span>
                            ))}
                            <button
                              type="button"
                              className="oa-btn oa-btn-sm"
                              onClick={() => setNodeMemberPickerMode("assignee")}
                            >
                              <Users size={14} /> 选择指定成员
                            </button>
                          </div>
                        </div>
                      )}

                      {curStrategy === "ROLE" && (
                        <div className="oa-field">
                          <label className="oa-label">勾选目标角色 (roleCodes)</label>
                          <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
                            {roles.map((r) => {
                              const checked = (np.roleCodes || []).includes(r.code);
                              return (
                                <label
                                  key={r.code}
                                  style={{
                                    display: "inline-flex",
                                    alignItems: "center",
                                    gap: 6,
                                    padding: "6px 11px",
                                    borderRadius: 7,
                                    border: `1px solid ${checked ? "#4A90E2" : "#DCE6F0"}`,
                                    background: checked ? "#EBF4FD" : "#fff",
                                    cursor: "pointer",
                                    fontSize: 13,
                                  }}
                                >
                                  <input
                                    type="checkbox"
                                    checked={checked}
                                    onChange={() => {
                                      const cur = np.roleCodes || [];
                                      patchEditingNode({
                                        props: {
                                          roleCodes: checked
                                            ? cur.filter((x) => x !== r.code)
                                            : [...cur, r.code],
                                        },
                                      });
                                    }}
                                  />
                                  {r.name}
                                </label>
                              );
                            })}
                          </div>
                        </div>
                      )}

                      {curStrategy === "POST" && (
                        <div className="oa-field">
                          <label className="oa-label">勾选目标岗位 (postCodes)</label>
                          <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
                            {posts.map((pt) => {
                              const checked = (np.postCodes || []).includes(pt.code);
                              return (
                                <label
                                  key={pt.code}
                                  style={{
                                    display: "inline-flex",
                                    alignItems: "center",
                                    gap: 6,
                                    padding: "6px 11px",
                                    borderRadius: 7,
                                    border: `1px solid ${checked ? "#4A90E2" : "#DCE6F0"}`,
                                    background: checked ? "#EBF4FD" : "#fff",
                                    cursor: "pointer",
                                    fontSize: 13,
                                  }}
                                >
                                  <input
                                    type="checkbox"
                                    checked={checked}
                                    onChange={() => {
                                      const cur = np.postCodes || [];
                                      patchEditingNode({
                                        props: {
                                          postCodes: checked
                                            ? cur.filter((x) => x !== pt.code)
                                            : [...cur, pt.code],
                                        },
                                      });
                                    }}
                                  />
                                  {pt.name} ({pt.code})
                                </label>
                              );
                            })}
                          </div>
                        </div>
                      )}

                      {curStrategy === "INITIATOR_SELECT" && (
                        <div className="oa-field">
                          <label style={{ display: "inline-flex", alignItems: "center", gap: 8, cursor: "pointer" }}>
                            <input
                              type="checkbox"
                              checked={np.selectMultiple !== false}
                              onChange={(e) => patchEditingNode({ props: { selectMultiple: e.target.checked } })}
                            />
                            允许发起人同时选择多名审批人
                          </label>
                        </div>
                      )}

                      {(curStrategy === "FORM_MEMBER" || curStrategy === "FORM_DEPT_LEADER") && (
                        <div className="oa-field">
                          <label className="oa-label">
                            绑定表单内的{curStrategy === "FORM_MEMBER" ? "成员选择器" : "部门选择器"}字段
                          </label>
                          <select
                            className="oa-select"
                            value={np.formField || ""}
                            onChange={(e) => patchEditingNode({ props: { formField: e.target.value } })}
                          >
                            <option value="">请选择表单控件字段</option>
                            {(curStrategy === "FORM_MEMBER" ? memberFields : deptFields).map((f) => (
                              <option key={f.key} value={f.key}>
                                {f.label} ({f.key})
                              </option>
                            ))}
                            {bizFields
                              .filter((f) => f.type !== (curStrategy === "FORM_MEMBER" ? "member" : "dept"))
                              .map((f) => (
                                <option key={f.key} value={f.key}>
                                  [其他字段] {f.label} ({f.key})
                                </option>
                              ))}
                          </select>
                        </div>
                      )}

                      {editingNode.type === "CC" && (
                        <div className="oa-field">
                          <label style={{ display: "inline-flex", alignItems: "center", gap: 8, cursor: "pointer" }}>
                            <input
                              type="checkbox"
                              checked={np.allowInitiatorAdd !== false}
                              onChange={(e) =>
                                patchEditingNode({ props: { allowInitiatorAdd: e.target.checked } })
                              }
                            />
                            允许发起人在提交申请时额外自选添加抄送人
                          </label>
                        </div>
                      )}

                      {editingNode.type === "APPROVAL" && (
                        <>
                          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
                            <div className="oa-field">
                              <label className="oa-label">多人审批方式 (multiMode)</label>
                              <select
                                className="oa-select"
                                value={np.multiMode || "AND"}
                                onChange={(e) =>
                                  patchEditingNode({
                                    props: { multiMode: e.target.value as "AND" | "OR" | "SEQ" },
                                  })
                                }
                              >
                                <option value="AND">会签（须所有审批人全部同意）</option>
                                <option value="OR">或签（任一名审批人同意即通过）</option>
                                <option value="SEQ">依次审批（按顺序逐个唤醒审批）</option>
                              </select>
                            </div>

                            <div className="oa-field">
                              <label className="oa-label">空审批人兜底策略 (emptyAction)</label>
                              <select
                                className="oa-select"
                                value={np.emptyAction || "TO_ADMIN"}
                                onChange={(e) =>
                                  patchEditingNode({
                                    props: {
                                      emptyAction: e.target.value as "TO_ADMIN" | "AUTO_PASS" | "TO_USERS",
                                    },
                                  })
                                }
                              >
                                <option value="TO_ADMIN">自动转交流程管理员 (TO_ADMIN)</option>
                                <option value="AUTO_PASS">自动免审通过 (AUTO_PASS)</option>
                                <option value="TO_USERS">转交指定兜底人员 (TO_USERS)</option>
                              </select>
                            </div>
                          </div>

                          {np.emptyAction === "TO_USERS" && (
                            <div className="oa-field">
                              <label className="oa-label">选择空审批人时的兜底接管人</label>
                              <div style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center" }}>
                                {(np.fallbackUserIds || []).map((uid) => (
                                  <span key={uid} className="oa-tag oa-tag-RUNNING">
                                    {memberMap.get(uid)?.real_name || uid}
                                  </span>
                                ))}
                                <button
                                  type="button"
                                  className="oa-btn oa-btn-sm"
                                  onClick={() => setNodeMemberPickerMode("fallback")}
                                >
                                  <Users size={14} /> 选择兜底成员
                                </button>
                              </div>
                            </div>
                          )}

                          {/* 节点级表单字段权限矩阵 formPerms */}
                          <div className="oa-field" style={{ marginBottom: 0 }}>
                            <div
                              style={{
                                display: "flex",
                                alignItems: "center",
                                justifyContent: "space-between",
                                marginBottom: 8,
                              }}
                            >
                              <label className="oa-label" style={{ marginBottom: 0 }}>
                                节点级表单字段权限矩阵 (formPerms)
                              </label>
                              <div style={{ display: "flex", gap: 6 }}>
                                {(
                                  [
                                    { code: "READ", label: "全设只读" },
                                    { code: "WRITE", label: "全设可编辑" },
                                    { code: "HIDDEN", label: "全设隐藏" },
                                  ] as const
                                ).map((b) => (
                                  <button
                                    key={b.code}
                                    type="button"
                                    className="oa-btn oa-btn-sm"
                                    onClick={() => {
                                      const batch: Record<string, "READ" | "WRITE" | "HIDDEN"> = {};
                                      bizFields.forEach((f) => {
                                        batch[f.key] = b.code;
                                      });
                                      patchEditingNode({ props: { formPerms: batch } });
                                    }}
                                  >
                                    {b.label}
                                  </button>
                                ))}
                              </div>
                            </div>

                            <div style={{ border: "1px solid #DCE6F0", borderRadius: 8, overflow: "hidden" }}>
                              <table className="oa-table">
                                <thead>
                                  <tr>
                                    <th>表单字段</th>
                                    <th style={{ width: 95 }}>只读 (READ)</th>
                                    <th style={{ width: 110 }}>可编辑 (WRITE)</th>
                                    <th style={{ width: 95 }}>隐藏 (HIDDEN)</th>
                                  </tr>
                                </thead>
                                <tbody>
                                  {bizFields.map((f) => {
                                    const pVal = curPerms[f.key] || "READ";
                                    return (
                                      <tr key={f.key}>
                                        <td>
                                          <b>{f.label}</b>{" "}
                                          <span style={{ fontSize: 12, color: "#8798AD" }}>({f.key})</span>
                                        </td>
                                        {(["READ", "WRITE", "HIDDEN"] as const).map((permOpt) => (
                                          <td key={permOpt}>
                                            <input
                                              type="radio"
                                              name={`perm_${f.key}`}
                                              checked={pVal === permOpt}
                                              onChange={() =>
                                                patchEditingNode({
                                                  props: {
                                                    formPerms: { ...curPerms, [f.key]: permOpt },
                                                  },
                                                })
                                              }
                                            />
                                          </td>
                                        ))}
                                      </tr>
                                    );
                                  })}
                                </tbody>
                              </table>
                            </div>
                          </div>
                        </>
                      )}
                    </>
                  );
                })()}

                {/* ---------- 2. CONDITION 条件分支节点配置 ---------- */}
                {editingNode.type === "CONDITION" && (() => {
                  const cp = editingNode.props || {};
                  if (cp.isDefault) {
                    return (
                      <div
                        style={{
                          padding: 16,
                          background: "#F8FAFC",
                          borderRadius: 10,
                          border: "1px solid #DCE6F0",
                          color: "#52657A",
                        }}
                      >
                        该分支为<b>「其他情况默认兜底分支」</b>，当同级其他条件分支均不满足时，自动流转进入此分支，确保流程不会死路中断。
                      </div>
                    );
                  }

                  const curGroup = cp.groups?.[0] || { logic: "AND" as const, rules: [] };
                  const rules: ConditionRule[] = curGroup.rules || [];
                  const ruleLogic = curGroup.logic || "AND";

                  const updateRules = (nextRules: ConditionRule[], nextLogic = ruleLogic) => {
                    patchEditingNode({
                      props: {
                        groupsLogic: nextLogic,
                        groups: [{ logic: nextLogic, rules: nextRules }],
                      },
                    });
                  };

                  return (
                    <div>
                      <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12, marginBottom: 14 }}>
                        <div>
                          <label className="oa-label">分支匹配优先级（数字越小越优先）</label>
                          <input
                            type="number"
                            min={1}
                            max={98}
                            className="oa-input"
                            value={editingNode.priority ?? 1}
                            onChange={(e) =>
                              patchEditingNode({ priority: Math.max(1, Number(e.target.value) || 1) })
                            }
                          />
                        </div>
                        <div>
                          <label className="oa-label">多条规则组合关系</label>
                          <select
                            className="oa-select"
                            value={ruleLogic}
                            onChange={(e) => updateRules(rules, e.target.value === "OR" ? "OR" : "AND")}
                          >
                            <option value="AND">满足以下全部条件 (AND 且)</option>
                            <option value="OR">满足以下任一条件 (OR 或)</option>
                          </select>
                        </div>
                      </div>

                      <label className="oa-label">条件判断规则列表</label>
                      {rules.map((rule, rIdx) => {
                        const matchedWidget = formSchema.find((w) => w.key === rule.field);
                        return (
                          <div
                            key={rIdx}
                            style={{
                              display: "grid",
                              gridTemplateColumns: "1.2fr 1fr 1.1fr auto",
                              gap: 8,
                              alignItems: "center",
                              padding: 10,
                              background: "#F6F9FC",
                              borderRadius: 8,
                              border: "1px solid #DCE6F0",
                              marginBottom: 8,
                            }}
                          >
                            <select
                              className="oa-select"
                              value={rule.field}
                              onChange={(e) => {
                                const copy = [...rules];
                                copy[rIdx] = { ...copy[rIdx], field: e.target.value };
                                updateRules(copy);
                              }}
                            >
                              <optgroup label="表单字段">
                                {bizFields.map((f) => (
                                  <React.Fragment key={f.key}>
                                    <option value={f.key}>
                                      {f.label} ({f.type})
                                    </option>
                                    {f.type === "table" && (
                                      <option value={`${f.key}_total`}>{f.label} · 自动汇总合计</option>
                                    )}
                                  </React.Fragment>
                                ))}
                              </optgroup>
                              <optgroup label="发起人组织与职级上下文">
                                <option value="$initiator.dept_id">发起人所属主部门</option>
                                <option value="$initiator.rank_level">发起人职级 (rank_level)</option>
                                <option value="$initiator.role_codes">发起人拥有角色标识</option>
                                <option value="$initiator.uid">发起人账号 UID</option>
                              </optgroup>
                            </select>

                            <select
                              className="oa-select"
                              value={rule.op}
                              onChange={(e) => {
                                const copy = [...rules];
                                copy[rIdx] = { ...copy[rIdx], op: e.target.value as ConditionRule["op"] };
                                updateRules(copy);
                              }}
                            >
                              {CONDITION_OPS.map((op) => (
                                <option key={op.value} value={op.value}>
                                  {op.label}
                                </option>
                              ))}
                            </select>

                            {rule.op === "not_empty" ? (
                              <span style={{ fontSize: 12, color: "#8798AD" }}>无需目标值</span>
                            ) : rule.field === "$initiator.dept_id" &&
                              (rule.op === "==" || rule.op === "!=") ? (
                              <select
                                className="oa-select"
                                value={rule.value ?? ""}
                                onChange={(e) => {
                                  const copy = [...rules];
                                  copy[rIdx] = { ...copy[rIdx], value: Number(e.target.value) };
                                  updateRules(copy);
                                }}
                              >
                                <option value="">选择部门</option>
                                {flatDepts.map((d) => (
                                  <option key={d.id} value={d.id}>
                                    {"　".repeat(d.depth)}
                                    {d.name}
                                  </option>
                                ))}
                              </select>
                            ) : matchedWidget?.props?.options?.length &&
                              (rule.op === "==" || rule.op === "!=") ? (
                              <select
                                className="oa-select"
                                value={rule.value ?? ""}
                                onChange={(e) => {
                                  const copy = [...rules];
                                  copy[rIdx] = { ...copy[rIdx], value: e.target.value };
                                  updateRules(copy);
                                }}
                              >
                                <option value="">选择目标选项</option>
                                {(matchedWidget?.props?.options || []).map((opt) => (
                                  <option key={opt} value={opt}>
                                    {opt}
                                  </option>
                                ))}
                              </select>
                            ) : (
                              <input
                                className="oa-input"
                                placeholder={rule.op === "in" ? "多值逗号分隔" : "输入比较目标值"}
                                value={rule.value ?? ""}
                                onChange={(e) => {
                                  const raw = e.target.value;
                                  const isNumericField =
                                    matchedWidget?.type === "number" ||
                                    matchedWidget?.type === "money" ||
                                    rule.field === "$initiator.rank_level" ||
                                    rule.field.endsWith("_total");
                                  const parsed =
                                    isNumericField && raw !== "" && !isNaN(Number(raw))
                                      ? Number(raw)
                                      : raw;
                                  const copy = [...rules];
                                  copy[rIdx] = { ...copy[rIdx], value: parsed };
                                  updateRules(copy);
                                }}
                              />
                            )}

                            <button
                              type="button"
                              className="oa-btn oa-btn-sm oa-btn-danger"
                              onClick={() => updateRules(rules.filter((_, i) => i !== rIdx))}
                            >
                              <Trash2 size={13} />
                            </button>
                          </div>
                        );
                      })}

                      <button
                        type="button"
                        className="oa-btn oa-btn-sm"
                        onClick={() => updateRules([...rules, buildInitialConditionRule()])}
                      >
                        <Plus size={14} /> 添加一条判断条件
                      </button>
                    </div>
                  );
                })()}
              </div>

              <div className="oa-modal-footer">
                <button className="oa-btn oa-btn-primary" onClick={() => setEditingNodeId("")}>
                  完成配置
                </button>
              </div>
            </div>
          </div>
        )}

        {/* 历史版本快照列表弹窗 */}
        {showVersionModal && (
          <div className="oa-modal-mask" onClick={() => setShowVersionModal(false)}>
            <div className="oa-modal" style={{ maxWidth: 560 }} onClick={(e) => e.stopPropagation()}>
              <div className="oa-modal-header">
                <span style={{ display: "flex", alignItems: "center", gap: 8 }}>
                  <History size={18} color="#4A90E2" /> 历史版本快照记录
                </span>
                <button className="oa-btn oa-btn-sm" onClick={() => setShowVersionModal(false)}>
                  <X size={15} />
                </button>
              </div>
              <div className="oa-modal-body">
                {versionHistory.map((v) => (
                  <div
                    key={v.version}
                    style={{
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "space-between",
                      padding: "10px 12px",
                      borderBottom: "1px solid #F1F5F9",
                    }}
                  >
                    <div>
                      <div style={{ fontWeight: 700 }}>
                        版本 v{v.version}{" "}
                        {v.version === editingVersion && (
                          <span className="oa-tag oa-tag-APPROVED" style={{ marginLeft: 6 }}>
                            当前生效
                          </span>
                        )}
                      </div>
                      <div style={{ fontSize: 12, color: "#52657A", marginTop: 3 }}>
                        {v.publish_note || "常规版本发布"} · {v.created_by} ({v.created_at.slice(0, 16).replace("T", " ")})
                      </div>
                    </div>
                    <button
                      className="oa-btn oa-btn-sm"
                      onClick={() => handleEditTemplate(editingTplId, v.version)}
                    >
                      加载此版至画布
                    </button>
                  </div>
                ))}
              </div>
            </div>
          </div>
        )}

        {/* 设计器内部成员与部门选择器弹窗 */}
        {scopeMemberPicker && (
          <MemberPickerModal
            title="选择可发起该审批的指定员工"
            members={members}
            deptTree={deptTree}
            selectedUids={visibleScope.values || []}
            multiple
            onClose={() => setScopeMemberPicker(false)}
            onConfirm={(uids) => {
              setVisibleScope({ type: "USERS", values: uids });
              setScopeMemberPicker(false);
            }}
          />
        )}

        {scopeDeptPicker && (
          <DeptPickerModal
            title="选择可发起该审批的指定部门"
            deptTree={deptTree}
            selectedDeptIds={(visibleScope.values || []).map(Number)}
            multiple
            onClose={() => setScopeDeptPicker(false)}
            onConfirm={(dids) => {
              setVisibleScope({ type: "DEPTS", values: dids });
              setScopeDeptPicker(false);
            }}
          />
        )}

        {nodeMemberPickerMode && editingNode && (
          <MemberPickerModal
            title={nodeMemberPickerMode === "assignee" ? "选择节点固定审批/抄送成员" : "选择空审批人时的兜底成员"}
            members={members}
            deptTree={deptTree}
            selectedUids={
              nodeMemberPickerMode === "assignee"
                ? editingNode.props?.userIds || []
                : editingNode.props?.fallbackUserIds || []
            }
            multiple
            onClose={() => setNodeMemberPickerMode("")}
            onConfirm={(uids) => {
              if (nodeMemberPickerMode === "assignee") {
                patchEditingNode({ props: { userIds: uids } });
              } else {
                patchEditingNode({ props: { fallbackUserIds: uids } });
              }
              setNodeMemberPickerMode("");
            }}
          />
        )}
        {renderCategoryModal()}
      </div>
    );
  }

  // ==================== 顶层双视图主界面：视图A（模板库） & 视图B（数据台账与统计） ====================
  return (
    <div className="oa-container">
      {/* 顶层双视图切换栏 */}
      <div
        className="oa-card"
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          flexWrap: "wrap",
          gap: 12,
          padding: "12px 18px",
          marginBottom: 16,
        }}
      >
        <div style={{ display: "flex", gap: 8 }}>
          {canViewTemplates && (
            <button
              className={`oa-btn ${topTab === "templates" ? "oa-btn-primary" : ""}`}
              onClick={() => setTopTab("templates")}
            >
              <GitBranch size={16} /> 审批模板库与自定义设计器
            </button>
          )}
          {canViewLedger && (
            <button
              className={`oa-btn ${topTab === "ledger" ? "oa-btn-primary" : ""}`}
              onClick={() => setTopTab("ledger")}
            >
              <BarChart3 size={16} /> 审批数据台账与统计分析
            </button>
          )}
        </div>

        {topTab === "templates" && canDesignTemplates && (
          <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
            <button
              type="button"
              className="oa-btn"
              style={{ borderColor: "#2563EB", color: "#2563EB", background: "#EFF6FF" }}
              onClick={() => setDingtalkImportOpen(true)}
            >
              <Download size={16} /> 导入钉钉模板
            </button>
            <button className="oa-btn oa-btn-primary" onClick={handleCreateNewTemplate}>
              <Plus size={16} /> 新建自定义审批
            </button>
          </div>
        )}

        {topTab === "ledger" && canViewLedger && (
          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            <span className="oa-tag oa-tag-RUNNING">
              {DATA_SCOPE_TEXT[userCtx.security.best_data_scope] || "DataScope 数据隔离保护中"}
            </span>
            {canExportCsv && (
              <button
                className="oa-btn oa-btn-success"
                onClick={() => window.open(api.getExportCsvUrl(ledgerStatus, ledgerTemplateId), "_blank")}
              >
                <Download size={15} /> 导出 Excel(CSV) 报表
              </button>
            )}
          </div>
        )}
      </div>

      {/* ==================== 视图 A：审批模板库与自定义设计器 ==================== */}
      {topTab === "templates" && canViewTemplates && (
        <div>
          {/* 分组筛选与搜索条 */}
          <div
            className="oa-card"
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              flexWrap: "wrap",
              gap: 12,
              marginBottom: 16,
              padding: "12px 16px",
            }}
          >
            <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
              <button
                className={`oa-btn oa-btn-sm ${filterCatId === 0 ? "oa-btn-primary" : ""}`}
                onClick={() => setFilterCatId(0)}
              >
                全部分组 ({templates.length})
              </button>
              {categories.map((c) => {
                const cnt = templates.filter((t) => t.category_id === c.id).length;
                return (
                  <button
                    key={c.id}
                    className={`oa-btn oa-btn-sm ${filterCatId === c.id ? "oa-btn-primary" : ""}`}
                    onClick={() => setFilterCatId(c.id)}
                  >
                    {c.name} ({cnt})
                  </button>
                );
              })}
              {canDesignTemplates && (
                <button
                  type="button"
                  className="oa-btn oa-btn-sm"
                  style={{ borderStyle: "dashed", borderColor: "#4A90E2", color: "#4A90E2", background: "#F5F9FF" }}
                  onClick={openCategoryModal}
                >
                  <Plus size={13} /> 管理分类
                </button>
              )}
            </div>

            <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
              <div style={{ position: "relative", width: 230 }}>
                <Search size={14} style={{ position: "absolute", left: 10, top: 11, color: "#8798AD" }} />
                <input
                  className="oa-input"
                  style={{ paddingLeft: 30, paddingTop: 6, paddingBottom: 6 }}
                  placeholder="搜索模板名称或编码..."
                  value={tplKeyword}
                  onChange={(e) => setTplKeyword(e.target.value)}
                />
              </div>
              <button className="oa-btn oa-btn-sm" onClick={loadTemplatesManage} title="刷新列表">
                <RefreshCw size={14} />
              </button>
            </div>
          </div>

          {loadingTpl ? (
            <div className="oa-card" style={{ textAlign: "center", padding: 48, color: "#8798AD" }}>
              正在加载审批模板管理库...
            </div>
          ) : (
            <div
              style={{
                display: "grid",
                gridTemplateColumns: "repeat(auto-fill, minmax(330px, 1fr))",
                gap: 14,
              }}
            >
              {filteredTemplates.map((tpl) => {
                const enabled = tpl.status === 1;
                return (
                  <div
                    key={tpl.id}
                    className="oa-card"
                    style={{
                      display: "flex",
                      flexDirection: "column",
                      justifyContent: "space-between",
                      opacity: enabled ? 1 : 0.68,
                      padding: 16,
                    }}
                  >
                    <div>
                      <div style={{ display: "flex", alignItems: "flex-start", gap: 12, marginBottom: 10 }}>
                        <div className="oa-tpl-icon" style={{ background: tpl.color || "#4A90E2" }}>
                          {renderTemplateIcon(tpl.icon, 21)}
                        </div>
                        <div style={{ flex: 1, minWidth: 0 }}>
                          <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                            <span style={{ fontWeight: 700, fontSize: 15 }}>{tpl.name}</span>
                            <span className="oa-tag oa-tag-RUNNING">v{tpl.latest_version}</span>
                            <span
                              className={`oa-tag ${enabled ? "oa-tag-APPROVED" : "oa-tag-CANCELED"}`}
                            >
                              {enabled ? "已启用" : "已停用"}
                            </span>
                          </div>
                          <div style={{ fontSize: 12, color: "#8798AD", marginTop: 3 }}>
                            {tpl.category_name} · {tpl.is_builtin === 1 ? "内置标准模板" : "自定义模板"} ({tpl.code})
                          </div>
                        </div>
                      </div>

                      <div
                        style={{
                          fontSize: 13,
                          color: "#52657A",
                          lineHeight: 1.5,
                          marginBottom: 14,
                          minHeight: 38,
                        }}
                      >
                        {tpl.description || "支持可视化配置动态表单控件、多级主管条件分支与节点字段权限。"}
                      </div>
                    </div>

                    <div
                      style={{
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        paddingTop: 10,
                        borderTop: "1px solid #F1F5F9",
                      }}
                    >
                      <span style={{ fontSize: 12, color: "#8798AD" }}>
                        范围：
                        {tpl.visible_scope?.type === "DEPTS"
                          ? "指定部门"
                          : tpl.visible_scope?.type === "ROLES"
                          ? "指定角色"
                          : tpl.visible_scope?.type === "USERS"
                          ? "指定成员"
                          : "全员可见"}
                      </span>

                      <div style={{ display: "flex", gap: 6 }}>
                        {canDesignTemplates && (
                          <button
                            className={`oa-btn oa-btn-sm ${enabled ? "oa-btn-danger" : "oa-btn-success"}`}
                            onClick={() => handleToggleTemplateStatus(tpl)}
                          >
                            <Power size={13} /> {enabled ? "停用" : "启用"}
                          </button>
                        )}
                        <button
                          className="oa-btn oa-btn-sm oa-btn-primary"
                          onClick={() => handleEditTemplate(tpl.id)}
                        >
                          <Edit3 size={13} /> {canDesignTemplates ? "编辑设计" : "查看设计"}
                        </button>
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </div>
      )}

      {/* ==================== 视图 B：全公司审批数据台账与统计 ==================== */}
      {topTab === "ledger" && canViewLedger && (
        <div>
          {/* 顶部统计驾驶舱指标卡片 */}
          {stats && (
            <div style={{ marginBottom: 16 }}>
              <div
                style={{
                  display: "grid",
                  gridTemplateColumns: "repeat(auto-fit, minmax(185px, 1fr))",
                  gap: 12,
                  marginBottom: 14,
                }}
              >
                <div className="oa-card" style={{ padding: 16, borderLeft: "4px solid #4A90E2" }}>
                  <div style={{ fontSize: 12, color: "#52657A", fontWeight: 600 }}>范围内审批总单量</div>
                  <div style={{ fontSize: 26, fontWeight: 800, color: "#172A3E", marginTop: 6 }}>
                    {stats.total_count}
                  </div>
                </div>

                <div className="oa-card" style={{ padding: 16, borderLeft: "4px solid #2563EB" }}>
                  <div style={{ fontSize: 12, color: "#52657A", fontWeight: 600 }}>审批流转中 / 待修改</div>
                  <div style={{ fontSize: 26, fontWeight: 800, color: "#2563EB", marginTop: 6 }}>
                    {(stats.by_status?.RUNNING || 0) + (stats.by_status?.RETURNED || 0)}
                    <span style={{ fontSize: 12, color: "#8798AD", fontWeight: 500, marginLeft: 6 }}>
                      (退回 {stats.by_status?.RETURNED || 0})
                    </span>
                  </div>
                </div>

                <div className="oa-card" style={{ padding: 16, borderLeft: "4px solid #10B981" }}>
                  <div style={{ fontSize: 12, color: "#52657A", fontWeight: 600 }}>已审批通过</div>
                  <div style={{ fontSize: 26, fontWeight: 800, color: "#059669", marginTop: 6 }}>
                    {stats.by_status?.APPROVED || 0}
                  </div>
                </div>

                <div className="oa-card" style={{ padding: 16, borderLeft: "4px solid #EF4444" }}>
                  <div style={{ fontSize: 12, color: "#52657A", fontWeight: 600 }}>已驳回 / 已撤回</div>
                  <div style={{ fontSize: 26, fontWeight: 800, color: "#DC2626", marginTop: 6 }}>
                    {stats.by_status?.REJECTED || 0}
                    <span style={{ fontSize: 13, color: "#64748B", fontWeight: 500, marginLeft: 6 }}>
                      / 撤回 {stats.by_status?.CANCELED || 0}
                    </span>
                  </div>
                </div>

                <div className="oa-card" style={{ padding: 16, borderLeft: "4px solid #F59E0B" }}>
                  <div style={{ fontSize: 12, color: "#52657A", fontWeight: 600 }}>平均办结耗时</div>
                  <div style={{ fontSize: 26, fontWeight: 800, color: "#D97706", marginTop: 6 }}>
                    {stats.avg_approve_hours}{" "}
                    <span style={{ fontSize: 13, fontWeight: 600 }}>小时</span>
                  </div>
                </div>
              </div>

              {/* 热门审批排行横条卡片 */}
              {stats.top_templates?.length > 0 && (
                <div className="oa-card" style={{ padding: "14px 18px" }}>
                  <div style={{ fontWeight: 700, fontSize: 13, color: "#52657A", marginBottom: 10 }}>
                    热门审批类型提单排行
                  </div>
                  <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(220px, 1fr))", gap: 12 }}>
                    {stats.top_templates.map((item, idx) => {
                      const maxCnt = stats.top_templates[0]?.count || 1;
                      const pct = Math.max(8, Math.round((item.count / maxCnt) * 100));
                      return (
                        <div key={item.name}>
                          <div style={{ display: "flex", justifyContent: "space-between", fontSize: 13, marginBottom: 4 }}>
                            <span style={{ fontWeight: 600 }}>
                              {idx + 1}. {item.name}
                            </span>
                            <span style={{ color: "#4A90E2", fontWeight: 700 }}>{item.count} 单</span>
                          </div>
                          <div style={{ height: 6, background: "#EEF2F6", borderRadius: 99, overflow: "hidden" }}>
                            <div style={{ width: `${pct}%`, height: "100%", background: "#4A90E2", borderRadius: 99 }} />
                          </div>
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}
            </div>
          )}

          {/* 台账筛选与数据表格 */}
          <div className="oa-card">
            <div
              style={{
                display: "flex",
                alignItems: "center",
                gap: 10,
                flexWrap: "wrap",
                marginBottom: 14,
              }}
            >
              <select
                className="oa-select"
                style={{ width: 160 }}
                value={ledgerStatus}
                onChange={(e) => setLedgerStatus(e.target.value)}
              >
                <option value="">全部审批状态</option>
                <option value="RUNNING">审批中</option>
                <option value="RETURNED">已退回待修改</option>
                <option value="APPROVED">已通过</option>
                <option value="REJECTED">已驳回</option>
                <option value="CANCELED">已撤回</option>
              </select>

              <select
                className="oa-select"
                style={{ width: 190 }}
                value={ledgerTemplateId}
                onChange={(e) => setLedgerTemplateId(Number(e.target.value))}
              >
                <option value={0}>全部审批类型</option>
                {templates.map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.name}
                  </option>
                ))}
              </select>

              <div style={{ position: "relative", flex: 1, minWidth: 220 }}>
                <Search size={15} style={{ position: "absolute", left: 11, top: 12, color: "#8798AD" }} />
                <input
                  className="oa-input"
                  style={{ paddingLeft: 34 }}
                  placeholder="搜索单据号、申请人、部门、标题或表单内容..."
                  value={ledgerKeyword}
                  onChange={(e) => setLedgerKeyword(e.target.value)}
                  onKeyDown={(e) => e.key === "Enter" && loadLedgerAndStats()}
                />
              </div>

              <button className="oa-btn oa-btn-primary" onClick={loadLedgerAndStats}>
                <RefreshCw size={14} /> 查询刷新
              </button>
            </div>

            {loadingLedger ? (
              <div style={{ padding: 40, textAlign: "center", color: "#8798AD" }}>正在加载审批数据台账...</div>
            ) : ledgerItems.length === 0 ? (
              <div style={{ padding: 44, textAlign: "center", color: "#8798AD" }}>
                当前筛选范围下暂无审批单据记录
              </div>
            ) : (
              <div style={{ overflowX: "auto" }}>
                <table className="oa-table">
                  <thead>
                    <tr>
                      <th>单据编号 / 类型</th>
                      <th>单据标题与核心摘要</th>
                      <th>申请人 / 部门</th>
                      <th>当前状态</th>
                      <th>当前停留节点 / 处理人</th>
                      <th>提交 / 办结时间</th>
                      <th style={{ textAlign: "right" }}>台账操作</th>
                    </tr>
                  </thead>
                  <tbody>
                    {ledgerItems.map((inst) => (
                      <tr key={inst.id}>
                        <td>
                          <div style={{ fontWeight: 700, fontFamily: "monospace", fontSize: 13 }}>
                            {inst.serial_no}
                          </div>
                          <div style={{ fontSize: 12, color: "#52657A", marginTop: 2 }}>
                            {inst.template_name} <span style={{ color: "#8798AD" }}>(v{inst.template_version})</span>
                          </div>
                        </td>
                        <td>
                          <div style={{ fontWeight: 600 }}>{inst.title}</div>
                          {inst.summary_items?.length > 0 && (
                            <div style={{ fontSize: 12, color: "#52657A", marginTop: 3 }}>
                              {inst.summary_items.map((s) => `${s.label}: ${s.value}`).join(" | ")}
                            </div>
                          )}
                        </td>
                        <td>
                          <div style={{ fontWeight: 600 }}>{inst.initiator_name}</div>
                          <div style={{ fontSize: 12, color: "#8798AD" }}>{inst.initiator_dept_name}</div>
                        </td>
                        <td>
                          <span className={`oa-tag oa-tag-${inst.status}`}>{inst.status_label}</span>
                        </td>
                        <td style={{ fontSize: 13 }}>
                          {inst.current_node_names ? (
                            <div>
                              <div style={{ fontWeight: 600 }}>{inst.current_node_names}</div>
                              <div style={{ fontSize: 12, color: "#2563EB" }}>{inst.current_assignee_names}</div>
                            </div>
                          ) : (
                            <span style={{ color: "#8798AD" }}>已办结</span>
                          )}
                        </td>
                        <td style={{ fontSize: 12, color: "#52657A" }}>
                          <div>提：{inst.submitted_at ? inst.submitted_at.slice(0, 16).replace("T", " ") : "-"}</div>
                          {inst.finished_at && (
                            <div style={{ color: "#059669" }}>
                              结：{inst.finished_at.slice(0, 16).replace("T", " ")}
                            </div>
                          )}
                        </td>
                        <td style={{ textAlign: "right", whiteSpace: "nowrap" }}>
                          <div style={{ display: "inline-flex", gap: 6 }}>
                            <button
                              className="oa-btn oa-btn-sm"
                              onClick={() => handleOpenLedgerDetail(inst.id)}
                            >
                              <Eye size={13} /> 查看详情
                            </button>
                            {inst.status === "RUNNING" && canIntervene && (
                              <button
                                className="oa-btn oa-btn-sm oa-btn-danger"
                                title="管理员异常卡点强制转交其他审批人"
                                onClick={() => handleOpenAdminIntervene(inst)}
                              >
                                <ShieldAlert size={13} /> 强制转交干预
                              </button>
                            )}
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}

      {/* ==================== 台账单据完整详情查阅弹窗 ==================== */}
      {viewingInstance && (
        <div className="oa-modal-mask" onClick={() => setViewingInstance(null)}>
          <div
            className="oa-modal"
            style={{ maxWidth: 780 }}
            onClick={(e) => e.stopPropagation()}
          >
            <div className="oa-modal-header">
              <span style={{ display: "flex", alignItems: "center", gap: 8 }}>
                <FileText size={18} color="#4A90E2" />
                台账单据详情 · {viewingInstance.instance.serial_no}
              </span>
              <div style={{ display: "flex", gap: 8 }}>
                <button className="oa-btn oa-btn-sm oa-no-print" onClick={() => window.print()}>
                  <Printer size={14} /> 打印凭证
                </button>
                <button className="oa-btn oa-btn-sm oa-no-print" onClick={() => setViewingInstance(null)}>
                  <X size={15} />
                </button>
              </div>
            </div>

            <div className="oa-modal-body" style={{ position: "relative" }}>
              {/* 旋转印章 */}
              <div
                className="oa-watermark-stamp"
                style={{
                  color:
                    viewingInstance.instance.status === "APPROVED"
                      ? "#059669"
                      : viewingInstance.instance.status === "REJECTED"
                      ? "#DC2626"
                      : "#2563EB",
                }}
              >
                {viewingInstance.instance.status_label}
              </div>

              <div
                style={{
                  padding: 14,
                  background: "#F6F9FC",
                  borderRadius: 10,
                  border: "1px solid #DCE6F0",
                  marginBottom: 16,
                }}
              >
                <div style={{ fontSize: 17, fontWeight: 800, marginBottom: 6 }}>
                  {viewingInstance.instance.title}
                </div>
                <div style={{ fontSize: 13, color: "#52657A", display: "flex", flexWrap: "wrap", gap: 16 }}>
                  <span>申请人：{viewingInstance.instance.initiator_name}</span>
                  <span>所属部门：{viewingInstance.instance.initiator_dept_name}</span>
                  <span>模板版本：v{viewingInstance.instance.template_version}</span>
                  <span>
                    提交时间：{viewingInstance.instance.submitted_at.slice(0, 19).replace("T", " ")}
                  </span>
                </div>
              </div>

              <DynamicFormRenderer
                api={api}
                schema={viewingInstance.form_schema}
                value={viewingInstance.instance.form_data}
                readOnly
                members={members}
                deptTree={deptTree}
                onToast={onToast}
              />

              {viewingInstance.ccs.length > 0 && (
                <div style={{ marginTop: 14, marginBottom: 16 }}>
                  <div className="oa-label">抄送知会记录</div>
                  <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
                    {viewingInstance.ccs.map((cc) => (
                      <span
                        key={cc.id}
                        className={`oa-tag ${cc.is_read ? "oa-tag-APPROVED" : "oa-tag-CANCELED"}`}
                      >
                        {cc.cc_name} ({cc.is_read ? "已读" : "未读"})
                      </span>
                    ))}
                  </div>
                </div>
              )}

              <div style={{ marginTop: 18 }}>
                <div className="oa-label" style={{ marginBottom: 12 }}>
                  完整审批流转轨迹
                </div>
                <div className="oa-timeline">
                  {viewingInstance.timelines.map((tl) => (
                    <div className="oa-tl-item" key={tl.id}>
                      <div className="oa-tl-dot" />
                      <div style={{ display: "flex", justifyContent: "space-between", fontSize: 13 }}>
                        <span>
                          <b>{tl.operator_name}</b> · {tl.node_name}
                          {tl.target_names ? ` → ${tl.target_names}` : ""}
                        </span>
                        <span style={{ color: "#8798AD", fontSize: 12 }}>
                          {tl.created_at.slice(0, 19).replace("T", " ")}
                        </span>
                      </div>
                      {tl.comment && (
                        <div
                          style={{
                            marginTop: 5,
                            padding: "7px 10px",
                            background: "#F8FAFC",
                            borderRadius: 7,
                            fontSize: 13,
                            color: "#334155",
                          }}
                        >
                          {tl.comment}
                        </div>
                      )}
                      {tl.signature_data && (
                        <div style={{ marginTop: 6 }}>
                          <img
                            src={tl.signature_data}
                            alt="手写签名"
                            style={{ height: 54, border: "1px solid #DCE6F0", borderRadius: 6, background: "#fff" }}
                          />
                        </div>
                      )}
                      {tl.attachments?.length > 0 && (
                        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginTop: 6 }}>
                          {tl.attachments.map((att, idx) => (
                            <a
                              key={idx}
                              href={api.resolveFileUrl(att.url)}
                              target="_blank"
                              rel="noreferrer"
                              style={{ fontSize: 12, color: "#2563EB" }}
                            >
                              附件：{att.name}
                            </a>
                          ))}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              </div>
            </div>

            <div className="oa-modal-footer oa-no-print">
              {viewingInstance.instance.status === "RUNNING" && canIntervene && (
                <button
                  className="oa-btn oa-btn-danger"
                  style={{ marginRight: "auto" }}
                  onClick={() => handleOpenAdminIntervene(viewingInstance.instance)}
                >
                  <ShieldAlert size={15} /> 管理员强制转交干预
                </button>
              )}
              <button className="oa-btn" onClick={() => setViewingInstance(null)}>
                关闭
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ==================== 管理员异常卡点「强制转交干预」弹窗 ==================== */}
      {interveneInst && (
        <div className="oa-modal-mask" onClick={() => setInterveneInst(null)}>
          <div className="oa-modal" style={{ maxWidth: 520 }} onClick={(e) => e.stopPropagation()}>
            <div className="oa-modal-header">
              <span style={{ display: "flex", alignItems: "center", gap: 8, color: "#DC2626" }}>
                <ShieldAlert size={18} /> 管理员异常卡点 · 强制转交干预
              </span>
              <button className="oa-btn oa-btn-sm" onClick={() => setInterveneInst(null)}>
                <X size={15} />
              </button>
            </div>

            <div className="oa-modal-body">
              <div
                style={{
                  padding: 12,
                  background: "#FEF2F2",
                  border: "1px solid #FECACA",
                  borderRadius: 8,
                  fontSize: 13,
                  marginBottom: 14,
                }}
              >
                <div>
                  <b>目标单据：</b>
                  {interveneInst.serialNo} · {interveneInst.title}
                </div>
                <div style={{ marginTop: 4 }}>
                  <b>当前卡点待办人：</b>
                  {interveneInst.currentAssignee}
                </div>
              </div>

              {interveneInst.pendingTasks.length > 1 && (
                <div className="oa-field">
                  <label className="oa-label">选择需强制干预的具体待办任务</label>
                  <select
                    className="oa-select"
                    value={interveneTaskId}
                    onChange={(e) => setInterveneTaskId(Number(e.target.value))}
                  >
                    {interveneInst.pendingTasks.map((pt) => (
                      <option key={pt.id} value={pt.id}>
                        {pt.node_name} — 当前处理人：{pt.assignee_name}
                      </option>
                    ))}
                  </select>
                </div>
              )}

              <div className="oa-field">
                <label className="oa-label">
                  转交接替新审批人 <span className="oa-req">*</span>
                </label>
                <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                  {interveneTargetUid ? (
                    <span className="oa-tag oa-tag-RUNNING" style={{ fontSize: 13, padding: "5px 12px" }}>
                      {memberMap.get(interveneTargetUid)?.real_name || interveneTargetUid}
                    </span>
                  ) : (
                    <span style={{ color: "#8798AD", fontSize: 13 }}>尚未选择接替人员</span>
                  )}
                  <button
                    type="button"
                    className="oa-btn oa-btn-sm"
                    onClick={() => setInterveneMemberPicker(true)}
                  >
                    <Users size={14} /> 选择接替成员
                  </button>
                </div>
              </div>

              <div className="oa-field" style={{ marginBottom: 0 }}>
                <label className="oa-label">管理员干预原因说明（记入审批时间轴留痕）</label>
                <textarea
                  className="oa-textarea"
                  value={interveneComment}
                  onChange={(e) => setInterveneComment(e.target.value)}
                />
              </div>
            </div>

            <div className="oa-modal-footer">
              <button className="oa-btn" onClick={() => setInterveneInst(null)}>
                取消
              </button>
              <button
                className="oa-btn oa-btn-primary"
                disabled={interveneSubmitting}
                onClick={handleConfirmAdminIntervene}
              >
                {interveneSubmitting ? "正在执行转交..." : "确认强制转交"}
              </button>
            </div>
          </div>
        </div>
      )}

      {interveneMemberPicker && (
        <MemberPickerModal
          title="选择接替处理的新审批人"
          members={members}
          deptTree={deptTree}
          selectedUids={interveneTargetUid ? [interveneTargetUid] : []}
          multiple={false}
          onClose={() => setInterveneMemberPicker(false)}
          onConfirm={(uids) => {
            setInterveneTargetUid(uids[0] || "");
            setInterveneMemberPicker(false);
          }}
        />
      )}
      {renderCategoryModal()}
      <DingTalkImportModal
        api={api}
        open={dingtalkImportOpen}
        onClose={() => setDingtalkImportOpen(false)}
        onImported={async () => {
          await reloadCategoriesOnly();
          await loadTemplatesManage();
          onRefreshContext?.();
        }}
        onToast={onToast}
      />
    </div>
  );
};
