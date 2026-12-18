import React, { useCallback, useEffect, useMemo, useState } from "react";
import {
  Award,
  Ban,
  Briefcase,
  Building2,
  Check,
  CheckCircle2,
  Copy,
  Edit3,
  EyeOff,
  KeyRound,
  Lock,
  PanelLeftClose,
  PanelLeftOpen,
  Plus,
  RefreshCw,
  Search,
  Shield,
  Trash2,
  UserPlus,
  Users,
  X,
} from "lucide-react";
import { OaApiClient } from "../api";
import {
  DeptNode,
  MemberProfile,
  PostItem,
  RbacMenuNode,
  RbacRoleItem,
  UserContextResponse,
} from "../types";
import { DeptPickerModal, MemberPickerModal } from "./OrgPickerModal";

export interface AdminOrgRbacViewProps {
  api: OaApiClient;
  userCtx: UserContextResponse;
  members: MemberProfile[];
  deptTree: DeptNode[];
  onReloadOrgData: () => void;
  onToast: (msg: string) => void;
}

type AdminSubTab = "org" | "posts" | "rbac";

interface FlatDeptOption {
  id: number;
  parent_id: number;
  name: string;
  code: string;
  leader_uid: string;
  leader_name: string;
  im_group_no: string;
  sort_order: number;
  status: number;
  remark: string;
  member_count: number;
  depth: number;
}

interface DeptFormState {
  id: number;
  parent_id: number;
  name: string;
  code: string;
  leader_uid: string;
  im_group_no: string;
  sort_order: number;
  status: number;
  remark: string;
}

interface MemberDeptDraft {
  dept_id: number;
  is_primary: number;
  is_leader: number;
}

interface MemberFormState {
  isEdit: boolean;
  uid: string;
  emp_no: string;
  real_name: string;
  mobile: string;
  email: string;
  job_title: string;
  rank_level: number;
  direct_leader_uid: string;
  employment_status: number;
  joined_date: string;
  hide_mobile: number;
  im_bound: boolean;
  im_short_no: string;
  im_status: number;
  create_im_account: boolean;
  login_password: string;
  sex: number;
  depts: MemberDeptDraft[];
  post_ids: number[];
  role_ids: number[];
}

interface ResetPwdModalState {
  uid: string;
  real_name: string;
  mobile: string;
  new_password: string;
}

interface CredentialCardState {
  title: string;
  real_name: string;
  mobile: string;
  password: string;
  short_no?: string;
}

function generateRandomPassword(len = 10): string {
  const chars = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnpqrstuvwxyz23456789";
  let out = "Ep";
  for (let i = 0; i < len - 2; i += 1) {
    out += chars[Math.floor(Math.random() * chars.length)];
  }
  return out;
}

interface PostFormState {
  id: number;
  code: string;
  name: string;
  sort_order: number;
  status: number;
}

interface NewRoleModalState {
  code: string;
  name: string;
  data_scope: number;
  sort_order: number;
  remark: string;
}

const DATA_SCOPE_OPTIONS: { value: number; title: string; desc: string }[] = [
  { value: 1, title: "1 - 全部数据权限（全公司）", desc: "可查阅与导出全公司所有部门的审批台账数据" },
  { value: 2, title: "2 - 自定义部门数据权限", desc: "仅可查阅下方手动勾选的指定部门审批台账数据" },
  { value: 3, title: "3 - 本部门数据权限", desc: "仅可查阅角色成员所在部门（不含下级子部门）的数据" },
  { value: 4, title: "4 - 本部门及以下子部门数据权限", desc: "可查阅所在部门及其所有子孙下级部门的数据" },
  { value: 5, title: "5 - 仅本人数据权限", desc: "仅限本人发起、审批或被抄送的关联数据" },
];

function flattenDeptTree(nodes: DeptNode[], depth = 0, out: FlatDeptOption[] = []): FlatDeptOption[] {
  for (const n of nodes) {
    out.push({
      id: n.id,
      parent_id: n.parent_id,
      name: n.name,
      code: n.code,
      leader_uid: n.leader_uid,
      leader_name: n.leader_name,
      im_group_no: n.im_group_no,
      sort_order: n.sort_order,
      status: n.status,
      remark: n.remark,
      member_count: n.member_count,
      depth,
    });
    if (n.children?.length) {
      flattenDeptTree(n.children, depth + 1, out);
    }
  }
  return out;
}

function collectSubtreePermCodes(node: RbacMenuNode, out: string[] = []): string[] {
  if (node.perm_code) out.push(node.perm_code);
  if (node.children?.length) {
    for (const c of node.children) {
      collectSubtreePermCodes(c, out);
    }
  }
  return out;
}

function collectAllMenuPermCodes(tree: RbacMenuNode[]): string[] {
  const all: string[] = [];
  for (const r of tree) collectSubtreePermCodes(r, all);
  return Array.from(new Set(all));
}

export const AdminOrgRbacView: React.FC<AdminOrgRbacViewProps> = ({
  api,
  userCtx,
  members,
  deptTree,
  onReloadOrgData,
  onToast,
}) => {
  const [subTab, setSubTab] = useState<AdminSubTab>("org");

  // 后台全量数据（含停用部门、含离职冻结员工、岗位、菜单权限树、角色）
  const [adminDeptTree, setAdminDeptTree] = useState<DeptNode[]>(deptTree);
  const [adminMembers, setAdminMembers] = useState<MemberProfile[]>(members);
  const [posts, setPosts] = useState<PostItem[]>([]);
  const [menuTree, setMenuTree] = useState<RbacMenuNode[]>([]);
  const [roles, setRoles] = useState<RbacRoleItem[]>([]);
  const [loadingAdmin, setLoadingAdmin] = useState(false);
  const [syncingIm, setSyncingIm] = useState(false);

  // 子页签1：部门与员工筛选及弹窗状态
  const [deptSidebarCollapsed, setDeptSidebarCollapsed] = useState(false);
  const [filterDeptId, setFilterDeptId] = useState<number>(0);
  const [memberKeyword, setMemberKeyword] = useState<string>("");
  const [memberStatusFilter, setMemberStatusFilter] = useState<number>(-1);

  const [deptModal, setDeptModal] = useState<DeptFormState | null>(null);
  const [savingDept, setSavingDept] = useState(false);
  const [showDeptLeaderPicker, setShowDeptLeaderPicker] = useState(false);

  const [memberModal, setMemberModal] = useState<MemberFormState | null>(null);
  const [savingMember, setSavingMember] = useState(false);
  const [showDirectLeaderPicker, setShowDirectLeaderPicker] = useState(false);
  const [addingDeptIdForMember, setAddingDeptIdForMember] = useState<number>(0);
  const [resetPwdModal, setResetPwdModal] = useState<ResetPwdModalState | null>(null);
  const [resettingPwd, setResettingPwd] = useState(false);
  const [credentialCard, setCredentialCard] = useState<CredentialCardState | null>(null);
  const [togglingImUid, setTogglingImUid] = useState<string>("");

  // 子页签2：岗位弹窗
  const [postModal, setPostModal] = useState<PostFormState | null>(null);
  const [savingPost, setSavingPost] = useState(false);

  // 子页签3：角色与权限矩阵状态
  const [selectedRoleId, setSelectedRoleId] = useState<number>(0);
  const [roleEditName, setRoleEditName] = useState("");
  const [roleEditSort, setRoleEditSort] = useState(10);
  const [roleEditStatus, setRoleEditStatus] = useState(1);
  const [roleEditRemark, setRoleEditRemark] = useState("");
  const [roleDataScope, setRoleDataScope] = useState<number>(5);
  const [roleCustomDeptIds, setRoleCustomDeptIds] = useState<number[]>([]);
  const [rolePermCodes, setRolePermCodes] = useState<string[]>([]);
  const [savingRoleMatrix, setSavingRoleMatrix] = useState(false);
  const [showRoleCustomDeptModal, setShowRoleCustomDeptModal] = useState(false);
  const [showRoleMemberPicker, setShowRoleMemberPicker] = useState(false);
  const [newRoleModal, setNewRoleModal] = useState<NewRoleModalState | null>(null);
  const [creatingRole, setCreatingRole] = useState(false);

  const loadAllAdminData = useCallback(async () => {
    setLoadingAdmin(true);
    try {
      const [deptRes, memRes, postRes, menuRes, roleRes] = await Promise.all([
        api
          .request<{ tree: DeptNode[] }>("/org/depts/tree?include_disabled=true")
          .catch(() => ({ tree: deptTree })),
        api
          .request<{ items: MemberProfile[] }>("/org/members?status=-1")
          .catch(() => ({ items: members })),
        api.request<{ items: PostItem[] }>("/org/posts").catch(() => ({ items: [] })),
        api.request<{ tree: RbacMenuNode[] }>("/rbac/menus").catch(() => ({ tree: [] })),
        api.request<{ items: RbacRoleItem[] }>("/rbac/roles").catch(() => ({ items: [] })),
      ]);

      setAdminDeptTree(deptRes.tree || deptTree);
      setAdminMembers(memRes.items || members);
      setPosts(postRes.items || []);
      setMenuTree(menuRes.tree || []);
      const roleList = roleRes.items || [];
      setRoles(roleList);

      if (roleList.length > 0) {
        setSelectedRoleId((prev) => {
          if (prev && roleList.some((r) => r.id === prev)) return prev;
          const nonSuper = roleList.find((r) => r.code !== "super_admin");
          return nonSuper ? nonSuper.id : roleList[0].id;
        });
      }
    } finally {
      setLoadingAdmin(false);
    }
  }, [api, deptTree, members]);

  useEffect(() => {
    loadAllAdminData();
  }, [loadAllAdminData]);

  const flatDepts = useMemo(() => flattenDeptTree(adminDeptTree), [adminDeptTree]);
  const deptNameMap = useMemo(
    () => new Map(flatDepts.map((d) => [d.id, d.name])),
    [flatDepts]
  );
  const memberNameMap = useMemo(
    () => new Map(adminMembers.map((m) => [m.uid, m.real_name])),
    [adminMembers]
  );

  // 当前选中的角色同步到右侧编辑表单
  const selectedRole = useMemo(
    () => roles.find((r) => r.id === selectedRoleId) || null,
    [roles, selectedRoleId]
  );

  useEffect(() => {
    if (!selectedRole) return;
    setRoleEditName(selectedRole.name);
    setRoleEditSort(selectedRole.sort_order);
    setRoleEditStatus(selectedRole.status);
    setRoleEditRemark(selectedRole.remark || "");
    setRoleDataScope(selectedRole.data_scope);
    setRoleCustomDeptIds(selectedRole.custom_dept_ids || []);
    setRolePermCodes(selectedRole.perm_codes || []);
  }, [selectedRole]);

  // 员工筛选
  const filteredAdminMembers = useMemo(() => {
    const kw = memberKeyword.trim().toLowerCase();
    return adminMembers.filter((m) => {
      if (memberStatusFilter === 0 && m.employment_status === 3) return false;
      if (memberStatusFilter === 1 || memberStatusFilter === 2 || memberStatusFilter === 3) {
        if (m.employment_status !== memberStatusFilter) return false;
      }
      if (memberStatusFilter === 4 && m.im_status !== 0) return false;
      if (memberStatusFilter === 5 && m.im_bound) return false;
      if (
        filterDeptId > 0 &&
        !m.depts.some((d) => d.dept_id === filterDeptId) &&
        m.primary_dept_id !== filterDeptId
      ) {
        return false;
      }
      if (kw) {
        return (
          m.real_name.toLowerCase().includes(kw) ||
          m.emp_no.toLowerCase().includes(kw) ||
          m.uid.toLowerCase().includes(kw) ||
          (m.im_short_no || "").toLowerCase().includes(kw) ||
          m.mobile.toLowerCase().includes(kw) ||
          m.job_title.toLowerCase().includes(kw)
        );
      }
      return true;
    });
  }, [adminMembers, filterDeptId, memberKeyword, memberStatusFilter]);

  // ==================== 子页签1：部门与员工操作 ====================
  const handleSyncImUsers = async () => {
    setSyncingIm(true);
    try {
      const res = await api.request<{ synced_count: number }>("/org/sync-im-users", {
        method: "POST",
      });
      onToast(`同步完成：从恩普 IM 同步了 ${res.synced_count} 名存量用户`);
      onReloadOrgData();
      await loadAllAdminData();
    } catch (err: any) {
      onToast(err.message || "同步 IM 用户失败");
    } finally {
      setSyncingIm(false);
    }
  };

  const openCreateDeptModal = (parentId = 0) => {
    const defaultParent = parentId || flatDepts[0]?.id || 0;
    setDeptModal({
      id: 0,
      parent_id: defaultParent,
      name: "",
      code: "",
      leader_uid: "",
      im_group_no: "",
      sort_order: 10,
      status: 1,
      remark: "",
    });
  };

  const openEditDeptModal = (d: FlatDeptOption) => {
    setDeptModal({
      id: d.id,
      parent_id: d.parent_id,
      name: d.name,
      code: d.code || "",
      leader_uid: d.leader_uid || "",
      im_group_no: d.im_group_no || "",
      sort_order: d.sort_order ?? 10,
      status: d.status ?? 1,
      remark: d.remark || "",
    });
  };

  const handleSaveDept = async () => {
    if (!deptModal) return;
    if (!deptModal.name.trim()) {
      onToast("请输入部门名称");
      return;
    }
    setSavingDept(true);
    try {
      const payload = {
        parent_id: deptModal.parent_id,
        name: deptModal.name.trim(),
        code: deptModal.code.trim(),
        leader_uid: deptModal.leader_uid,
        im_group_no: deptModal.im_group_no.trim(),
        sort_order: Number(deptModal.sort_order) || 10,
        status: deptModal.status,
        remark: deptModal.remark.trim(),
      };
      if (deptModal.id > 0) {
        await api.request(`/org/depts/${deptModal.id}`, {
          method: "PUT",
          body: JSON.stringify(payload),
        });
        onToast("部门信息已更新");
      } else {
        await api.request("/org/depts", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        onToast("新部门已创建");
      }
      setDeptModal(null);
      onReloadOrgData();
      await loadAllAdminData();
    } catch (err: any) {
      onToast(err.message || "保存部门失败");
    } finally {
      setSavingDept(false);
    }
  };

  const handleDeleteDept = async (d: FlatDeptOption) => {
    if (d.parent_id === 0) {
      onToast("企业根部门不可删除");
      return;
    }
    if (!window.confirm(`确定删除部门「${d.name}」吗？（需先移除子部门及在职成员）`)) {
      return;
    }
    try {
      await api.request(`/org/depts/${d.id}`, { method: "DELETE" });
      onToast(`已删除部门「${d.name}」`);
      if (filterDeptId === d.id) setFilterDeptId(0);
      onReloadOrgData();
      await loadAllAdminData();
    } catch (err: any) {
      onToast(err.message || "删除部门失败");
    }
  };

  const openCreateMemberModal = () => {
    const defaultDeptId = filterDeptId || flatDepts[0]?.id || 0;
    const empRole = roles.find((r) => r.code === "employee");
    setAddingDeptIdForMember(0);
    setMemberModal({
      isEdit: false,
      uid: "",
      emp_no: "",
      real_name: "",
      mobile: "",
      email: "",
      job_title: "员工",
      rank_level: 5,
      direct_leader_uid: "",
      employment_status: 1,
      joined_date: new Date().toISOString().slice(0, 10),
      hide_mobile: 0,
      im_bound: false,
      im_short_no: "",
      im_status: -1,
      create_im_account: true,
      login_password: "",
      sex: 1,
      depts: defaultDeptId ? [{ dept_id: defaultDeptId, is_primary: 1, is_leader: 0 }] : [],
      post_ids: [],
      role_ids: empRole ? [empRole.id] : [],
    });
  };

  const openEditMemberModal = (m: MemberProfile) => {
    setAddingDeptIdForMember(0);
    const initDepts: MemberDeptDraft[] =
      m.depts && m.depts.length > 0
        ? m.depts.map((d) => ({
            dept_id: d.dept_id,
            is_primary: d.is_primary ? 1 : 0,
            is_leader: d.is_leader ? 1 : 0,
          }))
        : m.primary_dept_id
        ? [{ dept_id: m.primary_dept_id, is_primary: 1, is_leader: 0 }]
        : [];

    setMemberModal({
      isEdit: true,
      uid: m.uid,
      emp_no: m.emp_no || "",
      real_name: m.real_name || "",
      mobile: m.mobile.includes("*") ? "" : m.mobile || "",
      email: m.email || "",
      job_title: m.job_title || "员工",
      rank_level: m.rank_level ?? 5,
      direct_leader_uid: m.direct_leader_uid || "",
      employment_status: m.employment_status ?? 1,
      joined_date: m.joined_date || "",
      hide_mobile: m.hide_mobile ? 1 : 0,
      im_bound: Boolean(m.im_bound),
      im_short_no: m.im_short_no || "",
      im_status: m.im_status ?? -1,
      create_im_account: false,
      login_password: "",
      sex: m.sex ?? 1,
      depts: initDepts,
      post_ids: (m.posts || []).map((p) => p.id),
      role_ids: (m.roles || []).map((r) => r.id),
    });
  };

  const handleSaveMember = async () => {
    if (!memberModal) return;
    if (!memberModal.real_name.trim()) {
      onToast("员工姓名不能为空");
      return;
    }
    const wantProvisionIm = !memberModal.im_bound && (memberModal.create_im_account || Boolean(memberModal.login_password.trim()));
    if (wantProvisionIm) {
      if (!memberModal.mobile.trim()) {
        onToast("同时开通 IM 聊天登录账号必须填写手机号码");
        return;
      }
      if (memberModal.login_password.trim().length < 6) {
        onToast("初始登录密码长度不能少于 6 位");
        return;
      }
    } else if (memberModal.im_bound && memberModal.login_password.trim() && memberModal.login_password.trim().length < 6) {
      onToast("重置的新密码长度不能少于 6 位");
      return;
    }
    if (memberModal.depts.length === 0) {
      onToast("请至少为员工分配 1 个所属部门");
      return;
    }

    // 确保有且仅有 1 个主部门
    const normalizedDepts = memberModal.depts.map((d, idx) => ({
      ...d,
      is_primary:
        memberModal.depts.some((x) => x.is_primary === 1)
          ? d.is_primary
          : idx === 0
          ? 1
          : 0,
    }));

    setSavingMember(true);
    try {
      const payload = {
        uid: memberModal.uid.trim(),
        emp_no: memberModal.emp_no.trim(),
        real_name: memberModal.real_name.trim(),
        mobile: memberModal.mobile.trim(),
        email: memberModal.email.trim(),
        job_title: memberModal.job_title.trim() || "员工",
        rank_level: Number(memberModal.rank_level) || 5,
        direct_leader_uid: memberModal.direct_leader_uid,
        employment_status: memberModal.employment_status,
        joined_date: memberModal.joined_date,
        hide_mobile: memberModal.hide_mobile ? 1 : 0,
        create_im_account: wantProvisionIm,
        login_password: memberModal.login_password.trim(),
        sex: memberModal.sex,
        depts: normalizedDepts,
        post_ids: memberModal.post_ids,
        role_ids: memberModal.role_ids,
      };

      const saved = memberModal.isEdit
        ? await api.request<MemberProfile>(`/org/members/${encodeURIComponent(memberModal.uid)}`, {
            method: "PUT",
            body: JSON.stringify(payload),
          })
        : await api.request<MemberProfile>("/org/members", {
            method: "POST",
            body: JSON.stringify(payload),
          });

      if (wantProvisionIm || (memberModal.im_bound && memberModal.login_password.trim())) {
        setCredentialCard({
          title: wantProvisionIm ? "IM 聊天账号已开通并归入组织架构" : "员工聊天登录密码已重置",
          real_name: saved.real_name || memberModal.real_name.trim(),
          mobile: saved.mobile || memberModal.mobile.trim(),
          password: memberModal.login_password.trim(),
          short_no: saved.im_short_no || "",
        });
      } else {
        onToast(
          memberModal.isEdit
            ? memberModal.employment_status === 3 && memberModal.im_bound
              ? `已将「${memberModal.real_name}」设为离职，并自动封禁其 IM 聊天登录`
              : `员工「${memberModal.real_name}」档案已更新`
            : `新员工「${memberModal.real_name}」已创建`
        );
      }

      setMemberModal(null);
      onReloadOrgData();
      await loadAllAdminData();
    } catch (err: any) {
      onToast(err.message || "保存员工档案失败");
    } finally {
      setSavingMember(false);
    }
  };

  const handleSubmitResetPassword = async () => {
    if (!resetPwdModal) return;
    const pwd = resetPwdModal.new_password.trim();
    if (pwd.length < 6) {
      onToast("新密码长度不能少于 6 位");
      return;
    }
    setResettingPwd(true);
    try {
      await api.request(`/org/members/${encodeURIComponent(resetPwdModal.uid)}/reset-password`, {
        method: "POST",
        body: JSON.stringify({ new_password: pwd }),
      });
      setCredentialCard({
        title: "员工聊天登录密码重置成功",
        real_name: resetPwdModal.real_name,
        mobile: resetPwdModal.mobile,
        password: pwd,
      });
      setResetPwdModal(null);
    } catch (err: any) {
      onToast(err.message || "重置密码失败");
    } finally {
      setResettingPwd(false);
    }
  };

  const handleToggleImStatus = async (m: MemberProfile) => {
    const nextStatus = m.im_status === 0 ? 1 : 0;
    const actionLabel = nextStatus === 0 ? "封禁聊天登录并强制踢下线" : "解除封禁恢复聊天登录";
    if (!window.confirm(`确定要对「${m.real_name}」执行【${actionLabel}】吗？`)) {
      return;
    }
    setTogglingImUid(m.uid);
    try {
      await api.request(`/org/members/${encodeURIComponent(m.uid)}/im-status`, {
        method: "POST",
        body: JSON.stringify({ status: nextStatus }),
      });
      onToast(nextStatus === 0 ? `已封禁「${m.real_name}」的聊天登录权限` : `已为「${m.real_name}」解除聊天封禁`);
      onReloadOrgData();
      await loadAllAdminData();
    } catch (err: any) {
      onToast(err.message || "更新聊天账号状态失败");
    } finally {
      setTogglingImUid("");
    }
  };

  const handleCopyCredentials = async (card: CredentialCardState) => {
    const text = [
      `【恩普内部通信账号通知】`,
      `姓名：${card.real_name}`,
      `登录手机号：${card.mobile}`,
      `登录密码：${card.password}`,
      card.short_no ? `恩普号：${card.short_no}` : "",
      `请使用手机号与密码登录「恩普内部通信」手机或电脑客户端。`,
    ]
      .filter(Boolean)
      .join("\n");
    try {
      await navigator.clipboard.writeText(text);
      onToast("账号与密码已复制，可直接发给员工");
    } catch (_e) {
      onToast("复制失败，请手动选中复制");
    }
  };

  // ==================== 子页签2：岗位管理操作 ====================
  const handleSavePost = async () => {
    if (!postModal) return;
    if (!postModal.code.trim() || !postModal.name.trim()) {
      onToast("岗位编码和岗位名称均不能为空");
      return;
    }
    setSavingPost(true);
    try {
      const payload = {
        code: postModal.code.trim(),
        name: postModal.name.trim(),
        sort_order: Number(postModal.sort_order) || 10,
        status: postModal.status,
      };
      if (postModal.id > 0) {
        await api.request(`/org/posts/${postModal.id}`, {
          method: "PUT",
          body: JSON.stringify(payload),
        });
        onToast("岗位已更新");
      } else {
        await api.request("/org/posts", {
          method: "POST",
          body: JSON.stringify(payload),
        });
        onToast("新岗位已创建");
      }
      setPostModal(null);
      onReloadOrgData();
      await loadAllAdminData();
    } catch (err: any) {
      onToast(err.message || "保存岗位失败");
    } finally {
      setSavingPost(false);
    }
  };

  // ==================== 子页签3：角色与权限矩阵操作 ====================
  const toggleMenuNodePerm = (node: RbacMenuNode) => {
    if (selectedRole?.code === "super_admin") return;
    const subtreeCodes = collectSubtreePermCodes(node);
    const allChecked = subtreeCodes.every((c) => rolePermCodes.includes(c));
    if (allChecked) {
      setRolePermCodes((prev) => prev.filter((c) => !subtreeCodes.includes(c)));
    } else {
      setRolePermCodes((prev) => Array.from(new Set([...prev, ...subtreeCodes])));
    }
  };

  const handleSaveRoleMatrix = async () => {
    if (!selectedRole) return;
    if (selectedRole.code === "super_admin") {
      onToast("超级管理员角色固定拥有全量权限与全公司数据范围，无需降权修改");
      return;
    }
    if (roleDataScope === 2 && roleCustomDeptIds.length === 0) {
      onToast("选择「自定义部门数据权限」时，请至少勾选 1 个授权部门");
      return;
    }
    setSavingRoleMatrix(true);
    try {
      await api.request(`/rbac/roles/${selectedRole.id}`, {
        method: "PUT",
        body: JSON.stringify({
          code: selectedRole.code,
          name: roleEditName.trim() || selectedRole.name,
          data_scope: roleDataScope,
          custom_dept_ids: roleDataScope === 2 ? roleCustomDeptIds : [],
          perm_codes: rolePermCodes,
          sort_order: Number(roleEditSort) || 10,
          status: roleEditStatus,
          remark: roleEditRemark.trim(),
        }),
      });
      onToast(`角色「${roleEditName || selectedRole.name}」权限矩阵与数据范围已保存`);
      onReloadOrgData();
      await loadAllAdminData();
    } catch (err: any) {
      onToast(err.message || "保存角色权限配置失败");
    } finally {
      setSavingRoleMatrix(false);
    }
  };

  const handleCreateCustomRole = async () => {
    if (!newRoleModal) return;
    if (!newRoleModal.code.trim() || !newRoleModal.name.trim()) {
      onToast("请填写角色标识与角色名称");
      return;
    }
    setCreatingRole(true);
    try {
      const created = await api.request<{ id: number; code: string; name: string }>("/rbac/roles", {
        method: "POST",
        body: JSON.stringify({
          code: newRoleModal.code.trim(),
          name: newRoleModal.name.trim(),
          data_scope: newRoleModal.data_scope,
          custom_dept_ids: [],
          perm_codes: [],
          sort_order: Number(newRoleModal.sort_order) || 20,
          status: 1,
          remark: newRoleModal.remark.trim(),
        }),
      });
      onToast(`自定义角色「${created.name}」已创建，请在右侧勾选权限矩阵`);
      setNewRoleModal(null);
      await loadAllAdminData();
      setSelectedRoleId(created.id);
    } catch (err: any) {
      onToast(err.message || "创建自定义角色失败");
    } finally {
      setCreatingRole(false);
    }
  };

  const handleDeleteCustomRole = async (role: RbacRoleItem, e: React.MouseEvent) => {
    e.stopPropagation();
    if (role.is_builtin === 1) {
      onToast("系统预置角色不可删除");
      return;
    }
    if (!window.confirm(`确认删除自定义角色「${role.name} (${role.code})」吗？`)) return;
    try {
      await api.request(`/rbac/roles/${role.id}`, { method: "DELETE" });
      onToast(`角色「${role.name}」已删除`);
      onReloadOrgData();
      await loadAllAdminData();
    } catch (err: any) {
      onToast(err.message || "删除角色失败");
    }
  };

  const handleAssignRoleMembers = async (uids: string[]) => {
    if (!selectedRole) return;
    try {
      const res = await api.request<{ role_id: number; member_count: number }>(
        `/rbac/roles/${selectedRole.id}/members`,
        {
          method: "PUT",
          body: JSON.stringify({ uids }),
        }
      );
      setShowRoleMemberPicker(false);
      onToast(`角色「${selectedRole.name}」成员名单已更新（共 ${res.member_count} 人）`);
      onReloadOrgData();
      await loadAllAdminData();
    } catch (err: any) {
      onToast(err.message || "批量分配角色成员失败");
    }
  };

  const allPermCodes = useMemo(() => collectAllMenuPermCodes(menuTree), [menuTree]);

  return (
    <div className="oa-container" style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      {/* 顶部后台子页签切换栏 */}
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
            className={`oa-btn ${subTab === "org" ? "oa-btn-primary" : ""}`}
            onClick={() => setSubTab("org")}
          >
            <Building2 size={16} /> 用户账号与部门架构
          </button>
          <button
            type="button"
            className={`oa-btn ${subTab === "posts" ? "oa-btn-primary" : ""}`}
            onClick={() => setSubTab("posts")}
          >
            <Briefcase size={16} /> 岗位管理 ({posts.length})
          </button>
          <button
            type="button"
            className={`oa-btn ${subTab === "rbac" ? "oa-btn-primary" : ""}`}
            onClick={() => setSubTab("rbac")}
          >
            <Shield size={16} /> 角色与权限矩阵（RBAC + DataScope）
          </button>
        </div>

        <button
          type="button"
          className="oa-btn oa-btn-sm"
          disabled={loadingAdmin}
          onClick={() => {
            onReloadOrgData();
            loadAllAdminData();
          }}
        >
          <RefreshCw size={14} /> {loadingAdmin ? "刷新中..." : "刷新数据"}
        </button>
      </div>

      {/* ==================== 子页签1：部门与员工管理 ==================== */}
      {subTab === "org" && (
        <div className={`oa-split-layout ${deptSidebarCollapsed ? "is-collapsed" : ""}`}>
          {/* 左列：多级部门树增删改（支持一键折叠） */}
          {!deptSidebarCollapsed && (
            <div className="oa-card" style={{ alignSelf: "start" }}>
              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  gap: 8,
                  paddingBottom: 10,
                  marginBottom: 12,
                  borderBottom: "1px solid #DCE6F0",
                }}
              >
                <span style={{ fontWeight: 800, fontSize: 15, whiteSpace: "nowrap" }}>企业部门架构</span>
                <div style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                  <button
                    type="button"
                    className="oa-btn oa-btn-sm oa-btn-primary"
                    onClick={() => openCreateDeptModal(filterDeptId || flatDepts[0]?.id || 0)}
                  >
                    <Plus size={14} /> 新增部门
                  </button>
                  <button
                    type="button"
                    className="oa-btn oa-btn-sm"
                    style={{ padding: "5px 7px" }}
                    title="收起部门树，展开全宽表格"
                    onClick={() => setDeptSidebarCollapsed(true)}
                  >
                    <PanelLeftClose size={14} />
                  </button>
                </div>
              </div>

              <div
                onClick={() => setFilterDeptId(0)}
                style={{
                  padding: "8px 10px",
                  borderRadius: 8,
                  marginBottom: 6,
                  cursor: "pointer",
                  fontWeight: 700,
                  background: filterDeptId === 0 ? "#EBF4FD" : "#F8FAFC",
                  color: filterDeptId === 0 ? "#2563EB" : "#172A3E",
                  display: "flex",
                  justifyContent: "space-between",
                }}
              >
                <span>全部部门员工</span>
                <span style={{ fontSize: 12 }}>{adminMembers.length} 人</span>
              </div>

              <div style={{ maxHeight: "calc(100vh - 280px)", overflowY: "auto" }}>
                {flatDepts.map((d) => {
                  const isSel = filterDeptId === d.id;
                  return (
                    <div
                      key={d.id}
                      onClick={() => setFilterDeptId(d.id)}
                      style={{
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        gap: 6,
                        padding: "8px 8px",
                        paddingLeft: 8 + d.depth * 14,
                        borderRadius: 8,
                        marginBottom: 3,
                        cursor: "pointer",
                        background: isSel ? "#EBF4FD" : "transparent",
                        border: isSel ? "1px solid #C5DDF8" : "1px solid transparent",
                      }}
                    >
                      <div style={{ minWidth: 0, flex: 1 }}>
                        <div
                          style={{
                            fontWeight: isSel ? 700 : 600,
                            fontSize: 13.5,
                            display: "flex",
                            alignItems: "center",
                            gap: 5,
                          }}
                        >
                          <span
                            style={{
                              whiteSpace: "nowrap",
                              overflow: "hidden",
                              textOverflow: "ellipsis",
                            }}
                          >
                            {d.name}
                          </span>
                          {d.status === 0 && (
                            <span className="oa-tag oa-tag-CANCELED">已停用</span>
                          )}
                        </div>
                        <div style={{ fontSize: 11.5, color: "#8798AD", whiteSpace: "nowrap", overflow: "hidden", textOverflow: "ellipsis" }}>
                          主管：{d.leader_name || "未指定"} · 排序 {d.sort_order}
                        </div>
                      </div>

                      <div
                        style={{ display: "inline-flex", gap: 4, flexShrink: 0 }}
                        onClick={(e) => e.stopPropagation()}
                      >
                        <button
                          type="button"
                          className="oa-btn oa-btn-sm"
                          style={{ padding: "3px 6px" }}
                          title="新增下级子部门"
                          onClick={() => openCreateDeptModal(d.id)}
                        >
                          <Plus size={12} />
                        </button>
                        <button
                          type="button"
                          className="oa-btn oa-btn-sm"
                          style={{ padding: "3px 6px" }}
                          title="编辑部门"
                          onClick={() => openEditDeptModal(d)}
                        >
                          <Edit3 size={12} />
                        </button>
                        {d.parent_id > 0 && (
                          <button
                            type="button"
                            className="oa-btn oa-btn-sm oa-btn-danger"
                            style={{ padding: "3px 6px" }}
                            title="删除部门"
                            onClick={() => handleDeleteDept(d)}
                          >
                            <Trash2 size={12} />
                          </button>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          {/* 右列：员工档案与 IM 账号同屏管理（桌面流式表格 + 移动端卡片自适应） */}
          <div className="oa-card" style={{ minWidth: 0 }}>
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
              <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap", flex: "1 1 320px" }}>
                {deptSidebarCollapsed && (
                  <button
                    type="button"
                    className="oa-btn"
                    title="展开左侧企业部门架构"
                    onClick={() => setDeptSidebarCollapsed(false)}
                  >
                    <PanelLeftOpen size={15} /> 部门树
                  </button>
                )}
                <div style={{ position: "relative", flex: "1 1 220px", maxWidth: 300 }}>
                  <Search size={14} style={{ position: "absolute", left: 10, top: 11, color: "#8798AD" }} />
                  <input
                    className="oa-input"
                    style={{ paddingLeft: 31 }}
                    placeholder="搜索姓名、工号、恩普号、手机号..."
                    value={memberKeyword}
                    onChange={(e) => setMemberKeyword(e.target.value)}
                  />
                </div>

                <select
                  className="oa-select"
                  style={{ width: 175 }}
                  value={memberStatusFilter}
                  onChange={(e) => setMemberStatusFilter(Number(e.target.value))}
                >
                  <option value={-1}>全部员工（含离职）</option>
                  <option value={0}>全部在职员工</option>
                  <option value={1}>正式在职</option>
                  <option value={2}>试用期</option>
                  <option value={3}>已离职冻结</option>
                  <option value={4}>IM 聊天已封禁</option>
                  <option value={5}>未开通 IM 账号</option>
                </select>
              </div>

              <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                <button
                  type="button"
                  className="oa-btn"
                  disabled={syncingIm}
                  onClick={handleSyncImUsers}
                >
                  <RefreshCw size={15} />
                  {syncingIm ? "正在同步..." : "同步存量 IM 用户"}
                </button>
                <button
                  type="button"
                  className="oa-btn oa-btn-primary"
                  onClick={openCreateMemberModal}
                >
                  <UserPlus size={15} /> 新增员工 / 开通账号
                </button>
              </div>
            </div>

            {/* 桌面与平板横屏：流式舒展表格 */}
            <div className="oa-desktop-table-wrap">
              <table className="oa-table" style={{ minWidth: 1040 }}>
                <thead>
                  <tr>
                    <th style={{ minWidth: 195 }}>员工信息</th>
                    <th style={{ minWidth: 168 }}>在职与聊天状态</th>
                    <th style={{ minWidth: 165 }}>所属部门</th>
                    <th style={{ minWidth: 160 }}>职位与上级</th>
                    <th style={{ minWidth: 165 }}>岗位与角色</th>
                    <th style={{ minWidth: 132 }}>登录手机号</th>
                    <th className="oa-col-sticky-right" style={{ width: 224 }}>操作</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredAdminMembers.length === 0 ? (
                    <tr>
                      <td colSpan={7} style={{ textAlign: "center", padding: 36, color: "#8798AD" }}>
                        暂无匹配的员工与账号记录
                      </td>
                    </tr>
                  ) : (
                    filteredAdminMembers.map((m) => (
                      <tr
                        key={m.uid}
                        style={{ opacity: m.employment_status === 3 || m.im_status === 0 ? 0.72 : 1 }}
                      >
                        <td>
                          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                            <span className="oa-avatar-badge">
                              {(m.real_name || "?").slice(0, 1)}
                            </span>
                            <div style={{ minWidth: 0 }}>
                              <div style={{ fontWeight: 700, fontSize: 14, color: "#172A3E", whiteSpace: "nowrap" }}>
                                {m.real_name}
                              </div>
                              <div
                                style={{
                                  fontSize: 12,
                                  color: "#64748B",
                                  whiteSpace: "nowrap",
                                  fontVariantNumeric: "tabular-nums",
                                }}
                              >
                                {m.emp_no} · {m.im_short_no ? `恩普号 ${m.im_short_no}` : `UID ${m.uid.slice(0, 10)}`}
                              </div>
                            </div>
                          </div>
                        </td>
                        <td>
                          <div style={{ display: "inline-flex", alignItems: "center", gap: 6, flexWrap: "nowrap" }}>
                            {m.employment_status === 1 && (
                              <span className="oa-tag oa-tag-APPROVED">正式</span>
                            )}
                            {m.employment_status === 2 && (
                              <span className="oa-tag oa-tag-RETURNED">试用</span>
                            )}
                            {m.employment_status === 3 && (
                              <span className="oa-tag oa-tag-REJECTED">离职</span>
                            )}
                            {m.im_bound ? (
                              m.im_status === 0 ? (
                                <span className="oa-tag oa-tag-REJECTED">● 聊天已封禁</span>
                              ) : (
                                <span
                                  className="oa-tag"
                                  style={{ background: "#ECFDF5", color: "#059669" }}
                                >
                                  ● IM 可登录
                                </span>
                              )
                            ) : (
                              <span
                                className="oa-tag"
                                style={{ background: "#F1F5F9", color: "#64748B" }}
                              >
                                ○ 未开 IM 号
                              </span>
                            )}
                          </div>
                        </td>
                        <td>
                          <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
                            {m.depts.map((d) => (
                              <span
                                key={d.dept_id}
                                className="oa-tag"
                                style={{
                                  background: d.is_primary ? "#EBF4FD" : "#F1F5F9",
                                  color: d.is_primary ? "#2563EB" : "#475569",
                                }}
                              >
                                {d.is_primary ? "主:" : "兼:"}
                                {d.dept_name || deptNameMap.get(d.dept_id) || d.dept_id}
                                {d.is_leader ? " ★主管" : ""}
                              </span>
                            ))}
                          </div>
                        </td>
                        <td style={{ fontSize: 13 }}>
                          <div style={{ display: "inline-flex", alignItems: "center", gap: 6, whiteSpace: "nowrap" }}>
                            <span style={{ fontWeight: 600, color: "#172A3E" }}>{m.job_title}</span>
                            <span
                              style={{
                                fontSize: 11,
                                fontWeight: 600,
                                color: "#52657A",
                                background: "#F1F5F9",
                                padding: "1px 6px",
                                borderRadius: 5,
                              }}
                            >
                              L{m.rank_level}
                            </span>
                          </div>
                          <div style={{ fontSize: 12, color: "#8798AD", whiteSpace: "nowrap", marginTop: 2 }}>
                            上级：{m.direct_leader_name || "无"}
                          </div>
                        </td>
                        <td>
                          <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
                            {m.posts.map((p) => (
                              <span
                                key={`p_${p.id}`}
                                className="oa-tag"
                                style={{ background: "#F0FDF4", color: "#15803D" }}
                              >
                                {p.name}
                              </span>
                            ))}
                            {m.roles.map((r) => (
                              <span
                                key={`r_${r.id}`}
                                className="oa-tag"
                                style={{ background: "#EFF6FF", color: "#1D4ED8" }}
                              >
                                {r.name}
                              </span>
                            ))}
                          </div>
                        </td>
                        <td
                          style={{
                            fontSize: 13,
                            fontFamily: "ui-monospace, SFMono-Regular, Menlo, monospace",
                            fontVariantNumeric: "tabular-nums",
                            whiteSpace: "nowrap",
                          }}
                        >
                          <div>{m.mobile || "-"}</div>
                          {m.hide_mobile === 1 && (
                            <span
                              style={{
                                display: "inline-flex",
                                alignItems: "center",
                                gap: 3,
                                fontSize: 11,
                                fontFamily: "inherit",
                                color: "#D97706",
                              }}
                            >
                              <EyeOff size={11} /> 高管号码隐藏
                            </span>
                          )}
                        </td>
                        <td className="oa-col-sticky-right">
                          <div style={{ display: "inline-flex", alignItems: "center", gap: 6, flexWrap: "nowrap" }}>
                            <button
                              type="button"
                              className="oa-btn oa-btn-sm"
                              onClick={() => openEditMemberModal(m)}
                            >
                              <Edit3 size={12} /> 编辑
                            </button>
                            {m.im_bound && (
                              <>
                                <button
                                  type="button"
                                  className="oa-btn oa-btn-sm"
                                  title="重置员工 IM 登录密码"
                                  onClick={() =>
                                    setResetPwdModal({
                                      uid: m.uid,
                                      real_name: m.real_name,
                                      mobile: m.mobile,
                                      new_password: "",
                                    })
                                  }
                                >
                                  <KeyRound size={12} /> 改密
                                </button>
                                <button
                                  type="button"
                                  className={`oa-btn oa-btn-sm ${m.im_status === 0 ? "oa-btn-primary" : "oa-btn-danger"}`}
                                  disabled={togglingImUid === m.uid}
                                  title={m.im_status === 0 ? "解除聊天封禁" : "封禁聊天登录并踢下线"}
                                  onClick={() => handleToggleImStatus(m)}
                                >
                                  <Ban size={12} /> {m.im_status === 0 ? "解封" : "封禁"}
                                </button>
                              </>
                            )}
                          </div>
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>

            {/* 手机与极窄视口（<= 768px）：自适应员工卡片流 */}
            <div className="oa-mobile-cards-wrap">
              {filteredAdminMembers.length === 0 ? (
                <div style={{ textAlign: "center", padding: 32, color: "#8798AD" }}>
                  暂无匹配的员工与账号记录
                </div>
              ) : (
                filteredAdminMembers.map((m) => (
                  <div
                    key={`mcard_${m.uid}`}
                    className="oa-mobile-card"
                    style={{ opacity: m.employment_status === 3 || m.im_status === 0 ? 0.76 : 1 }}
                  >
                    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8 }}>
                      <div style={{ display: "flex", alignItems: "center", gap: 10, minWidth: 0 }}>
                        <span className="oa-avatar-badge">{(m.real_name || "?").slice(0, 1)}</span>
                        <div style={{ minWidth: 0 }}>
                          <div style={{ fontWeight: 700, fontSize: 15, color: "#172A3E" }}>{m.real_name}</div>
                          <div style={{ fontSize: 12, color: "#64748B" }}>
                            {m.emp_no} · {m.im_short_no ? `恩普号 ${m.im_short_no}` : "未绑定恩普号"}
                          </div>
                        </div>
                      </div>
                      <div style={{ display: "inline-flex", gap: 4, flexWrap: "wrap", justifyContent: "flex-end" }}>
                        {m.employment_status === 1 && <span className="oa-tag oa-tag-APPROVED">正式</span>}
                        {m.employment_status === 2 && <span className="oa-tag oa-tag-RETURNED">试用</span>}
                        {m.employment_status === 3 && <span className="oa-tag oa-tag-REJECTED">离职</span>}
                        {m.im_bound ? (
                          m.im_status === 0 ? (
                            <span className="oa-tag oa-tag-REJECTED">● 已封禁</span>
                          ) : (
                            <span className="oa-tag" style={{ background: "#ECFDF5", color: "#059669" }}>
                              ● IM 可登录
                            </span>
                          )
                        ) : (
                          <span className="oa-tag" style={{ background: "#F1F5F9", color: "#64748B" }}>
                            ○ 未开号
                          </span>
                        )}
                      </div>
                    </div>

                    <div className="oa-mobile-card-grid">
                      <div>
                        <div style={{ fontSize: 11, color: "#8798AD", marginBottom: 3 }}>登录手机号</div>
                        <div style={{ fontWeight: 600, fontVariantNumeric: "tabular-nums" }}>{m.mobile || "-"}</div>
                      </div>
                      <div>
                        <div style={{ fontSize: 11, color: "#8798AD", marginBottom: 3 }}>职位 / 职级</div>
                        <div style={{ fontWeight: 600 }}>
                          {m.job_title} (L{m.rank_level})
                        </div>
                      </div>
                      <div style={{ gridColumn: "1 / -1" }}>
                        <div style={{ fontSize: 11, color: "#8798AD", marginBottom: 4 }}>部门与权限角色</div>
                        <div style={{ display: "flex", flexWrap: "wrap", gap: 5 }}>
                          {m.depts.map((d) => (
                            <span
                              key={`md_${d.dept_id}`}
                              className="oa-tag"
                              style={{
                                background: d.is_primary ? "#EBF4FD" : "#F1F5F9",
                                color: d.is_primary ? "#2563EB" : "#475569",
                              }}
                            >
                              {d.is_primary ? "主:" : "兼:"}
                              {d.dept_name || deptNameMap.get(d.dept_id) || d.dept_id}
                              {d.is_leader ? " ★主管" : ""}
                            </span>
                          ))}
                          {m.roles.map((r) => (
                            <span
                              key={`mr_${r.id}`}
                              className="oa-tag"
                              style={{ background: "#EFF6FF", color: "#1D4ED8" }}
                            >
                              {r.name}
                            </span>
                          ))}
                        </div>
                      </div>
                    </div>

                    <div
                      style={{
                        display: "flex",
                        justifyContent: "flex-end",
                        gap: 8,
                        paddingTop: 8,
                        borderTop: "1px solid #EEF2F6",
                      }}
                    >
                      <button
                        type="button"
                        className="oa-btn oa-btn-sm"
                        onClick={() => openEditMemberModal(m)}
                      >
                        <Edit3 size={12} /> 编辑
                      </button>
                      {m.im_bound && (
                        <>
                          <button
                            type="button"
                            className="oa-btn oa-btn-sm"
                            onClick={() =>
                              setResetPwdModal({
                                uid: m.uid,
                                real_name: m.real_name,
                                mobile: m.mobile,
                                new_password: "",
                              })
                            }
                          >
                            <KeyRound size={12} /> 改密
                          </button>
                          <button
                            type="button"
                            className={`oa-btn oa-btn-sm ${m.im_status === 0 ? "oa-btn-primary" : "oa-btn-danger"}`}
                            disabled={togglingImUid === m.uid}
                            onClick={() => handleToggleImStatus(m)}
                          >
                            <Ban size={12} /> {m.im_status === 0 ? "解封" : "封禁"}
                          </button>
                        </>
                      )}
                    </div>
                  </div>
                ))
              )}
            </div>
          </div>
        </div>
      )}

      {/* ==================== 子页签2：岗位管理 ==================== */}
      {subTab === "posts" && (
        <div className="oa-card">
          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              marginBottom: 16,
            }}
          >
            <div>
              <div style={{ fontWeight: 800, fontSize: 17 }}>企业标准岗位体系管理</div>
              <div style={{ fontSize: 12.5, color: "#8798AD", marginTop: 2 }}>
                岗位可用于员工档案归类，并支持在审批流程设计器中直接「按岗位（POST）」路由审批人
              </div>
            </div>
            <button
              type="button"
              className="oa-btn oa-btn-primary"
              onClick={() =>
                setPostModal({ id: 0, code: "", name: "", sort_order: 10, status: 1 })
              }
            >
              <Plus size={15} /> 新增企业岗位
            </button>
          </div>

          <table className="oa-table">
            <thead>
              <tr>
                <th style={{ width: 70 }}>ID</th>
                <th>岗位编码</th>
                <th>岗位名称</th>
                <th>显示排序</th>
                <th>状态</th>
                <th style={{ width: 100 }}>操作</th>
              </tr>
            </thead>
            <tbody>
              {posts.map((p) => (
                <tr key={p.id}>
                  <td>#{p.id}</td>
                  <td>
                    <code
                      style={{
                        background: "#F1F5F9",
                        padding: "2px 8px",
                        borderRadius: 5,
                        fontSize: 12.5,
                      }}
                    >
                      {p.code}
                    </code>
                  </td>
                  <td style={{ fontWeight: 700 }}>{p.name}</td>
                  <td>{p.sort_order}</td>
                  <td>
                    {p.status === 1 ? (
                      <span className="oa-tag oa-tag-APPROVED">启用中</span>
                    ) : (
                      <span className="oa-tag oa-tag-CANCELED">已停用</span>
                    )}
                  </td>
                  <td>
                    <button
                      type="button"
                      className="oa-btn oa-btn-sm"
                      onClick={() =>
                        setPostModal({
                          id: p.id,
                          code: p.code,
                          name: p.name,
                          sort_order: p.sort_order,
                          status: p.status,
                        })
                      }
                    >
                      <Edit3 size={13} /> 编辑
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* ==================== 子页签3：角色与权限矩阵（RBAC + DataScope） ==================== */}
      {subTab === "rbac" && (
        <div className="oa-split-layout">
          {/* 左侧：角色列表 */}
          <div className="oa-card" style={{ alignSelf: "start" }}>
            <div
              style={{
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                paddingBottom: 10,
                marginBottom: 12,
                borderBottom: "1px solid #DCE6F0",
              }}
            >
              <span style={{ fontWeight: 800, fontSize: 15 }}>RBAC 角色列表</span>
              <button
                type="button"
                className="oa-btn oa-btn-sm oa-btn-primary"
                onClick={() =>
                  setNewRoleModal({
                    code: "",
                    name: "",
                    data_scope: 4,
                    sort_order: 20,
                    remark: "",
                  })
                }
              >
                <Plus size={14} /> 新增角色
              </button>
            </div>

            <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
              {roles.map((r) => {
                const isSel = r.id === selectedRoleId;
                return (
                  <div
                    key={r.id}
                    onClick={() => setSelectedRoleId(r.id)}
                    style={{
                      padding: "11px 12px",
                      borderRadius: 10,
                      border: `1.5px solid ${isSel ? "#4A90E2" : "#DCE6F0"}`,
                      background: isSel ? "#EBF4FD" : "#FFFFFF",
                      cursor: "pointer",
                      transition: "all 0.14s ease",
                    }}
                  >
                    <div
                      style={{
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        gap: 6,
                      }}
                    >
                      <div style={{ fontWeight: 700, fontSize: 14, color: "#172A3E" }}>
                        {r.name}
                      </div>
                      <div style={{ display: "flex", alignItems: "center", gap: 4 }}>
                        <span
                          className="oa-tag"
                          style={{
                            background: r.is_builtin ? "#F1F5F9" : "#ECFDF5",
                            color: r.is_builtin ? "#64748B" : "#059669",
                          }}
                        >
                          {r.is_builtin ? "预置" : "自定义"}
                        </span>
                        {r.is_builtin === 0 && (
                          <button
                            type="button"
                            className="oa-btn oa-btn-sm oa-btn-danger"
                            style={{ padding: "2px 6px" }}
                            title="删除自定义角色"
                            onClick={(e) => handleDeleteCustomRole(r, e)}
                          >
                            <Trash2 size={12} />
                          </button>
                        )}
                      </div>
                    </div>
                    <div style={{ fontSize: 12, color: "#52657A", marginTop: 4 }}>
                      标识：<code>{r.code}</code> · 成员 {r.member_count} 人
                    </div>
                    <div style={{ fontSize: 11.5, color: "#2563EB", marginTop: 4 }}>
                      DataScope={r.data_scope}：{r.data_scope_label}
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          {/* 右侧：三级功能权限树 + 5级 DataScope + 批量成员分配 */}
          {selectedRole ? (
            <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
              {/* 角色基础属性与成员批量授权 */}
              <div className="oa-card">
                <div
                  style={{
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                    flexWrap: "wrap",
                    gap: 10,
                    paddingBottom: 12,
                    marginBottom: 14,
                    borderBottom: "1px solid #DCE6F0",
                  }}
                >
                  <div>
                    <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                      <h3 style={{ margin: 0, fontSize: 17, fontWeight: 800 }}>
                        {selectedRole.name}
                      </h3>
                      <span className="oa-tag oa-tag-RUNNING">{selectedRole.code}</span>
                    </div>
                    {selectedRole.code === "super_admin" && (
                      <div
                        style={{
                          fontSize: 12.5,
                          color: "#D97706",
                          marginTop: 4,
                          display: "flex",
                          alignItems: "center",
                          gap: 5,
                        }}
                      >
                        <Lock size={13} />
                        系统最高权限角色：天然拥有全部菜单按钮权限及全公司 DataScope=1 数据范围（不可降权）
                      </div>
                    )}
                  </div>

                  {selectedRole.code !== "super_admin" && (
                    <button
                      type="button"
                      className="oa-btn oa-btn-primary"
                      disabled={savingRoleMatrix}
                      onClick={handleSaveRoleMatrix}
                    >
                      <Check size={15} />
                      {savingRoleMatrix ? "保存中..." : "保存角色权限与数据范围"}
                    </button>
                  )}
                </div>

                {/* 角色名称/备注/状态编辑 */}
                {selectedRole.code !== "super_admin" && (
                  <div
                    style={{
                      display: "grid",
                      gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))",
                      gap: 12,
                      marginBottom: 16,
                    }}
                  >
                    <div>
                      <label className="oa-label">角色名称</label>
                      <input
                        className="oa-input"
                        value={roleEditName}
                        onChange={(e) => setRoleEditName(e.target.value)}
                      />
                    </div>
                    <div>
                      <label className="oa-label">排序号</label>
                      <input
                        type="number"
                        className="oa-input"
                        value={roleEditSort}
                        onChange={(e) => setRoleEditSort(Number(e.target.value))}
                      />
                    </div>
                    <div>
                      <label className="oa-label">状态</label>
                      <select
                        className="oa-select"
                        value={roleEditStatus}
                        onChange={(e) => setRoleEditStatus(Number(e.target.value))}
                      >
                        <option value={1}>正常启用</option>
                        <option value={0}>停用</option>
                      </select>
                    </div>
                    <div>
                      <label className="oa-label">职责备注</label>
                      <input
                        className="oa-input"
                        placeholder="角色用途说明..."
                        value={roleEditRemark}
                        onChange={(e) => setRoleEditRemark(e.target.value)}
                      />
                    </div>
                  </div>
                )}

                {/* 批量分配该角色成员 */}
                <div
                  style={{
                    padding: 12,
                    borderRadius: 10,
                    background: "#F8FAFC",
                    border: "1px solid #E2E8F0",
                  }}
                >
                  <div
                    style={{
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "space-between",
                      marginBottom: 8,
                    }}
                  >
                    <span style={{ fontWeight: 700, fontSize: 13.5 }}>
                      已授权该角色的成员（{selectedRole.members.length} 人）
                    </span>
                    <button
                      type="button"
                      className="oa-btn oa-btn-sm"
                      disabled={
                        selectedRole.code === "super_admin" && !userCtx.security.is_super_admin
                      }
                      onClick={() => setShowRoleMemberPicker(true)}
                    >
                      <Users size={14} /> 批量分配角色成员
                    </button>
                  </div>
                  <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
                    {selectedRole.members.length === 0 ? (
                      <span style={{ fontSize: 12.5, color: "#8798AD" }}>
                        当前暂未分配成员，点击右上角可批量勾选员工
                      </span>
                    ) : (
                      selectedRole.members.map((rm) => (
                        <span key={rm.uid} className="oa-tag oa-tag-RUNNING">
                          {rm.name} ({rm.uid})
                        </span>
                      ))
                    )}
                  </div>
                </div>
              </div>

              {/* 5 级 DataScope 台账数据范围配置 */}
              <div className="oa-card">
                <div style={{ fontWeight: 800, fontSize: 15, marginBottom: 10 }}>
                  5 级 DataScope 数据隔离范围配置
                </div>
                <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(240px, 1fr))", gap: 10 }}>
                  {DATA_SCOPE_OPTIONS.map((opt) => {
                    const checked = roleDataScope === opt.value;
                    const disabled = selectedRole.code === "super_admin";
                    return (
                      <label
                        key={opt.value}
                        style={{
                          display: "flex",
                          alignItems: "flex-start",
                          gap: 8,
                          padding: "10px 12px",
                          borderRadius: 10,
                          border: `1.5px solid ${checked ? "#4A90E2" : "#DCE6F0"}`,
                          background: checked ? "#EBF4FD" : "#FFFFFF",
                          cursor: disabled ? "not-allowed" : "pointer",
                        }}
                      >
                        <input
                          type="radio"
                          name="role_data_scope"
                          disabled={disabled}
                          checked={checked}
                          onChange={() => !disabled && setRoleDataScope(opt.value)}
                          style={{ marginTop: 3 }}
                        />
                        <div>
                          <div style={{ fontWeight: 700, fontSize: 13.5 }}>{opt.title}</div>
                          <div style={{ fontSize: 12, color: "#52657A", marginTop: 2 }}>
                            {opt.desc}
                          </div>
                        </div>
                      </label>
                    );
                  })}
                </div>

                {/* DataScope = 2 时展示自定义部门勾选面板 */}
                {roleDataScope === 2 && (
                  <div
                    style={{
                      marginTop: 12,
                      padding: 14,
                      borderRadius: 10,
                      border: "1px dashed #4A90E2",
                      background: "#FAFCFF",
                    }}
                  >
                    <div
                      style={{
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        marginBottom: 10,
                      }}
                    >
                      <span style={{ fontWeight: 700, fontSize: 13.5, color: "#1E40AF" }}>
                        自定义授权部门勾选（已选 {roleCustomDeptIds.length} 个部门）
                      </span>
                      <div style={{ display: "flex", gap: 6 }}>
                        <button
                          type="button"
                          className="oa-btn oa-btn-sm"
                          onClick={() => setShowRoleCustomDeptModal(true)}
                        >
                          <Building2 size={13} /> 弹窗选择部门
                        </button>
                        <button
                          type="button"
                          className="oa-btn oa-btn-sm"
                          onClick={() => setRoleCustomDeptIds(flatDepts.map((d) => d.id))}
                        >
                          全选
                        </button>
                        <button
                          type="button"
                          className="oa-btn oa-btn-sm"
                          onClick={() => setRoleCustomDeptIds([])}
                        >
                          清空
                        </button>
                      </div>
                    </div>

                    <div
                      style={{
                        display: "grid",
                        gridTemplateColumns: "repeat(auto-fill, minmax(200px, 1fr))",
                        gap: 6,
                      }}
                    >
                      {flatDepts.map((d) => {
                        const isChecked = roleCustomDeptIds.includes(d.id);
                        return (
                          <label
                            key={d.id}
                            style={{
                              display: "flex",
                              alignItems: "center",
                              gap: 6,
                              padding: "6px 10px",
                              paddingLeft: 10 + d.depth * 12,
                              borderRadius: 7,
                              background: isChecked ? "#EBF4FD" : "#FFFFFF",
                              border: `1px solid ${isChecked ? "#93C5FD" : "#E2E8F0"}`,
                              cursor: "pointer",
                              fontSize: 13,
                            }}
                          >
                            <input
                              type="checkbox"
                              checked={isChecked}
                              onChange={() =>
                                setRoleCustomDeptIds((prev) =>
                                  isChecked ? prev.filter((x) => x !== d.id) : [...prev, d.id]
                                )
                              }
                            />
                            <span>{d.name}</span>
                          </label>
                        );
                      })}
                    </div>
                  </div>
                )}
              </div>

              {/* 三级功能权限矩阵树（DIR -> MENU -> BTN） */}
              <div className="oa-card">
                <div
                  style={{
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                    marginBottom: 14,
                  }}
                >
                  <div>
                    <div style={{ fontWeight: 800, fontSize: 15 }}>
                      三级功能菜单与操作按钮权限树（已勾选 {rolePermCodes.length} / {allPermCodes.length} 项）
                    </div>
                    <div style={{ fontSize: 12, color: "#8798AD", marginTop: 2 }}>
                      一级目录（DIR）→ 二级页面菜单（MENU）→ 三级细粒度接口按钮权限码（BTN）
                    </div>
                  </div>

                  {selectedRole.code !== "super_admin" && (
                    <div style={{ display: "flex", gap: 8 }}>
                      <button
                        type="button"
                        className="oa-btn oa-btn-sm"
                        onClick={() => setRolePermCodes(allPermCodes)}
                      >
                        全选全部权限
                      </button>
                      <button
                        type="button"
                        className="oa-btn oa-btn-sm"
                        onClick={() => setRolePermCodes([])}
                      >
                        清空勾选
                      </button>
                    </div>
                  )}
                </div>

                <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                  {menuTree.map((dirNode) => {
                    const dirCodes = collectSubtreePermCodes(dirNode);
                    const dirAllChecked =
                      dirCodes.length > 0 && dirCodes.every((c) => rolePermCodes.includes(c));
                    const isSuper = selectedRole.code === "super_admin";

                    return (
                      <div
                        key={dirNode.id}
                        style={{
                          border: "1px solid #DCE6F0",
                          borderRadius: 10,
                          overflow: "hidden",
                        }}
                      >
                        {/* 一级目录头 */}
                        <div
                          style={{
                            padding: "10px 14px",
                            background: "#F6F9FC",
                            borderBottom: "1px solid #DCE6F0",
                            display: "flex",
                            alignItems: "center",
                            justifyContent: "space-between",
                          }}
                        >
                          <label
                            style={{
                              display: "inline-flex",
                              alignItems: "center",
                              gap: 8,
                              fontWeight: 800,
                              cursor: isSuper ? "default" : "pointer",
                            }}
                          >
                            <input
                              type="checkbox"
                              disabled={isSuper}
                              checked={isSuper || dirAllChecked}
                              onChange={() => toggleMenuNodePerm(dirNode)}
                            />
                            <span>{dirNode.name}</span>
                            <span className="oa-tag oa-tag-RUNNING">{dirNode.menu_type}</span>
                          </label>
                          <code style={{ fontSize: 12, color: "#8798AD" }}>{dirNode.perm_code}</code>
                        </div>

                        {/* 二级菜单与三级按钮矩阵 */}
                        <div style={{ padding: "10px 14px", display: "flex", flexDirection: "column", gap: 10 }}>
                          {(dirNode.children || []).map((menuNode) => {
                            const menuChecked =
                              isSuper || rolePermCodes.includes(menuNode.perm_code);
                            return (
                              <div
                                key={menuNode.id}
                                style={{
                                  display: "grid",
                                  gridTemplateColumns: "220px minmax(0, 1fr)",
                                  gap: 12,
                                  alignItems: "start",
                                  paddingBottom: 8,
                                  borderBottom: "1px dashed #F1F5F9",
                                }}
                              >
                                <label
                                  style={{
                                    display: "inline-flex",
                                    alignItems: "center",
                                    gap: 7,
                                    fontWeight: 700,
                                    fontSize: 13.5,
                                    cursor: isSuper ? "default" : "pointer",
                                  }}
                                >
                                  <input
                                    type="checkbox"
                                    disabled={isSuper}
                                    checked={menuChecked}
                                    onChange={() => toggleMenuNodePerm(menuNode)}
                                  />
                                  <span>{menuNode.name}</span>
                                </label>

                                <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
                                  {(menuNode.children || []).map((btnNode) => {
                                    const btnChecked =
                                      isSuper || rolePermCodes.includes(btnNode.perm_code);
                                    return (
                                      <label
                                        key={btnNode.id}
                                        style={{
                                          display: "inline-flex",
                                          alignItems: "center",
                                          gap: 6,
                                          padding: "5px 10px",
                                          borderRadius: 7,
                                          border: `1px solid ${
                                            btnChecked ? "#93C5FD" : "#E2E8F0"
                                          }`,
                                          background: btnChecked ? "#EBF4FD" : "#FFFFFF",
                                          fontSize: 12.5,
                                          cursor: isSuper ? "default" : "pointer",
                                        }}
                                        title={btnNode.perm_code}
                                      >
                                        <input
                                          type="checkbox"
                                          disabled={isSuper}
                                          checked={btnChecked}
                                          onChange={() => {
                                            if (isSuper) return;
                                            setRolePermCodes((prev) =>
                                              btnChecked
                                                ? prev.filter((x) => x !== btnNode.perm_code)
                                                : Array.from(
                                                    new Set([
                                                      ...prev,
                                                      dirNode.perm_code,
                                                      menuNode.perm_code,
                                                      btnNode.perm_code,
                                                    ])
                                                  )
                                            );
                                          }}
                                        />
                                        <span>{btnNode.name}</span>
                                      </label>
                                    );
                                  })}
                                </div>
                              </div>
                            );
                          })}
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            </div>
          ) : (
            <div className="oa-card" style={{ padding: 40, textAlign: "center", color: "#8798AD" }}>
              请从左侧选择一个角色查看并配置权限矩阵
            </div>
          )}
        </div>
      )}

      {/* ==================== 弹窗1：新增/编辑部门 ==================== */}
      {deptModal && (
        <div className="oa-modal-mask" onClick={() => setDeptModal(null)}>
          <div className="oa-modal" style={{ maxWidth: 520 }} onClick={(e) => e.stopPropagation()}>
            <div className="oa-modal-header">
              <span>{deptModal.id > 0 ? `编辑部门「${deptModal.name}」` : "新增企业部门"}</span>
              <button className="oa-btn oa-btn-sm" onClick={() => setDeptModal(null)}>
                <X size={15} />
              </button>
            </div>
            <div className="oa-modal-body">
              <div className="oa-field">
                <label className="oa-label">
                  部门名称<span className="oa-req">*</span>
                </label>
                <input
                  className="oa-input"
                  placeholder="例如：研发一部 / 财务核算组"
                  value={deptModal.name}
                  onChange={(e) => setDeptModal({ ...deptModal, name: e.target.value })}
                />
              </div>

              <div className="oa-form-grid-2">
                <div className="oa-field">
                  <label className="oa-label">上级部门</label>
                  <select
                    className="oa-select"
                    disabled={deptModal.id > 0 && deptModal.parent_id === 0}
                    value={deptModal.parent_id}
                    onChange={(e) =>
                      setDeptModal({ ...deptModal, parent_id: Number(e.target.value) })
                    }
                  >
                    {deptModal.id > 0 && deptModal.parent_id === 0 && (
                      <option value={0}>顶级根部门</option>
                    )}
                    {flatDepts
                      .filter((fd) => fd.id !== deptModal.id)
                      .map((fd) => (
                        <option key={fd.id} value={fd.id}>
                          {"　".repeat(fd.depth)}
                          {fd.name}
                        </option>
                      ))}
                  </select>
                </div>

                <div className="oa-field">
                  <label className="oa-label">部门编码</label>
                  <input
                    className="oa-input"
                    placeholder="例如：RD_01"
                    value={deptModal.code}
                    onChange={(e) => setDeptModal({ ...deptModal, code: e.target.value })}
                  />
                </div>
              </div>

              <div className="oa-field">
                <label className="oa-label">部门主负责人</label>
                <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                  {deptModal.leader_uid ? (
                    <span className="oa-tag oa-tag-RUNNING">
                      {memberNameMap.get(deptModal.leader_uid) || deptModal.leader_uid}
                    </span>
                  ) : (
                    <span style={{ fontSize: 13, color: "#8798AD" }}>暂未指定负责人</span>
                  )}
                  <button
                    type="button"
                    className="oa-btn oa-btn-sm"
                    onClick={() => setShowDeptLeaderPicker(true)}
                  >
                    <Users size={14} /> 选择主管
                  </button>
                  {deptModal.leader_uid && (
                    <button
                      type="button"
                      className="oa-btn oa-btn-sm"
                      onClick={() => setDeptModal({ ...deptModal, leader_uid: "" })}
                    >
                      清空
                    </button>
                  )}
                </div>
              </div>

              <div className="oa-form-grid-3">
                <div className="oa-field">
                  <label className="oa-label">显示排序</label>
                  <input
                    type="number"
                    className="oa-input"
                    value={deptModal.sort_order}
                    onChange={(e) =>
                      setDeptModal({ ...deptModal, sort_order: Number(e.target.value) })
                    }
                  />
                </div>
                <div className="oa-field">
                  <label className="oa-label">状态</label>
                  <select
                    className="oa-select"
                    value={deptModal.status}
                    onChange={(e) =>
                      setDeptModal({ ...deptModal, status: Number(e.target.value) })
                    }
                  >
                    <option value={1}>正常启用</option>
                    <option value={0}>停用</option>
                  </select>
                </div>
                <div className="oa-field">
                  <label className="oa-label">关联 IM 群号</label>
                  <input
                    className="oa-input"
                    placeholder="选填"
                    value={deptModal.im_group_no}
                    onChange={(e) => setDeptModal({ ...deptModal, im_group_no: e.target.value })}
                  />
                </div>
              </div>

              <div className="oa-field" style={{ marginBottom: 0 }}>
                <label className="oa-label">部门职责说明</label>
                <input
                  className="oa-input"
                  placeholder="选填备注"
                  value={deptModal.remark}
                  onChange={(e) => setDeptModal({ ...deptModal, remark: e.target.value })}
                />
              </div>
            </div>
            <div className="oa-modal-footer">
              <button className="oa-btn" onClick={() => setDeptModal(null)}>
                取消
              </button>
              <button
                className="oa-btn oa-btn-primary"
                disabled={savingDept}
                onClick={handleSaveDept}
              >
                {savingDept ? "保存中..." : "保存部门"}
              </button>
            </div>
          </div>
        </div>
      )}

      {showDeptLeaderPicker && deptModal && (
        <MemberPickerModal
          title="选择部门主负责人"
          members={adminMembers}
          deptTree={adminDeptTree}
          multiple={false}
          selectedUids={deptModal.leader_uid ? [deptModal.leader_uid] : []}
          onClose={() => setShowDeptLeaderPicker(false)}
          onConfirm={(uids) => {
            setDeptModal({ ...deptModal, leader_uid: uids[0] || "" });
            setShowDeptLeaderPicker(false);
          }}
        />
      )}

      {/* ==================== 弹窗2：新增/编辑员工档案 ==================== */}
      {memberModal && (
        <div className="oa-modal-mask" onClick={() => setMemberModal(null)}>
          <div className="oa-modal" style={{ maxWidth: 680 }} onClick={(e) => e.stopPropagation()}>
            <div className="oa-modal-header">
              <span>
                {memberModal.isEdit
                  ? `编辑员工与聊天账号 · ${memberModal.real_name}`
                  : "新增员工并开通聊天账号"}
              </span>
              <button className="oa-btn oa-btn-sm" onClick={() => setMemberModal(null)}>
                <X size={15} />
              </button>
            </div>

            <div className="oa-modal-body">
              {/* 顶部：恩普 IM 聊天登录账号一站式配置卡片 */}
              <div
                style={{
                  padding: "12px 14px",
                  borderRadius: 12,
                  background: "#EBF4FD",
                  border: "1px solid #B7D5F8",
                  marginBottom: 16,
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
                  <div style={{ fontWeight: 700, fontSize: 13.5, color: "#1D4ED8" }}>
                    恩普 IM 聊天登录账号配置
                  </div>
                  {memberModal.im_bound ? (
                    <span className="oa-tag oa-tag-APPROVED">
                      已开通聊天账号{memberModal.im_short_no ? ` · 恩普号 ${memberModal.im_short_no}` : ""}
                      {memberModal.im_status === 0 ? "（当前已封禁）" : "（正常）"}
                    </span>
                  ) : (
                    <label
                      style={{
                        display: "inline-flex",
                        alignItems: "center",
                        gap: 6,
                        fontSize: 13,
                        fontWeight: 600,
                        color: "#172A3E",
                        cursor: "pointer",
                      }}
                    >
                      <input
                        type="checkbox"
                        checked={memberModal.create_im_account}
                        onChange={(e) =>
                          setMemberModal({ ...memberModal, create_im_account: e.target.checked })
                        }
                      />
                      <span>
                        {memberModal.isEdit
                          ? "立即为该员工补开 IM 聊天登录账号"
                          : "同时开通 IM 聊天登录账号（手机号+密码直接登录）"}
                      </span>
                    </label>
                  )}
                </div>

                {(memberModal.im_bound || memberModal.create_im_account) && (
                  <div
                    style={{
                      display: "grid",
                      gridTemplateColumns: "1.2fr 1.4fr 0.7fr",
                      gap: 10,
                      marginTop: 10,
                    }}
                  >
                    <div>
                      <label className="oa-label">
                        登录手机号<span className="oa-req">*</span>
                      </label>
                      <input
                        className="oa-input"
                        placeholder="11位手机号（用于客户端登录）"
                        value={memberModal.mobile}
                        onChange={(e) => setMemberModal({ ...memberModal, mobile: e.target.value })}
                      />
                    </div>
                    <div>
                      <label className="oa-label">
                        {memberModal.im_bound ? "重置登录密码（留空不修改）" : "初始登录密码"}
                        {!memberModal.im_bound && <span className="oa-req">*</span>}
                      </label>
                      <div style={{ display: "flex", gap: 6 }}>
                        <input
                          className="oa-input"
                          placeholder={memberModal.im_bound ? "留空保持原密码" : "至少 6 位字符"}
                          value={memberModal.login_password}
                          onChange={(e) =>
                            setMemberModal({ ...memberModal, login_password: e.target.value })
                          }
                        />
                        <button
                          type="button"
                          className="oa-btn oa-btn-sm"
                          style={{ whiteSpace: "nowrap" }}
                          onClick={() =>
                            setMemberModal({
                              ...memberModal,
                              login_password: generateRandomPassword(10),
                            })
                          }
                        >
                          随机
                        </button>
                      </div>
                    </div>
                    <div>
                      <label className="oa-label">性别</label>
                      <select
                        className="oa-select"
                        value={memberModal.sex}
                        onChange={(e) =>
                          setMemberModal({ ...memberModal, sex: Number(e.target.value) })
                        }
                      >
                        <option value={1}>男</option>
                        <option value={0}>女</option>
                      </select>
                    </div>
                  </div>
                )}

                {memberModal.employment_status === 3 && memberModal.im_bound && (
                  <div style={{ fontSize: 12, color: "#B91C1C", marginTop: 8, fontWeight: 600 }}>
                    提示：当前已选择「离职停用」，保存后将自动解除其部门主管职务，并同步封禁其 IM 聊天登录权限、踢出在线设备。
                  </div>
                )}
              </div>

              <div className="oa-form-grid-3">
                <div className="oa-field">
                  <label className="oa-label">
                    员工姓名<span className="oa-req">*</span>
                  </label>
                  <input
                    className="oa-input"
                    placeholder="真实姓名（同步为聊天昵称）"
                    value={memberModal.real_name}
                    onChange={(e) => setMemberModal({ ...memberModal, real_name: e.target.value })}
                  />
                </div>
                <div className="oa-field">
                  <label className="oa-label">员工工号</label>
                  <input
                    className="oa-input"
                    placeholder="留空自动生成 EP100xx"
                    value={memberModal.emp_no}
                    onChange={(e) => setMemberModal({ ...memberModal, emp_no: e.target.value })}
                  />
                </div>
                <div className="oa-field">
                  <label className="oa-label">企业邮箱</label>
                  <input
                    className="oa-input"
                    placeholder="name@enpu.com"
                    value={memberModal.email}
                    onChange={(e) => setMemberModal({ ...memberModal, email: e.target.value })}
                  />
                </div>
              </div>

              <div className="oa-form-grid-3">
                <div className="oa-field">
                  <label className="oa-label">入职日期</label>
                  <input
                    type="date"
                    className="oa-input"
                    value={memberModal.joined_date}
                    onChange={(e) => setMemberModal({ ...memberModal, joined_date: e.target.value })}
                  />
                </div>
                <div className="oa-field">
                  <label className="oa-label">职位名称</label>
                  <input
                    className="oa-input"
                    placeholder="例如：高级工程师 / 财务总监"
                    value={memberModal.job_title}
                    onChange={(e) => setMemberModal({ ...memberModal, job_title: e.target.value })}
                  />
                </div>
                <div className="oa-field">
                  <label className="oa-label">职级（rank_level）</label>
                  <input
                    type="number"
                    min={1}
                    max={20}
                    className="oa-input"
                    value={memberModal.rank_level}
                    onChange={(e) =>
                      setMemberModal({ ...memberModal, rank_level: Number(e.target.value) })
                    }
                  />
                </div>
              </div>

              <div className="oa-field">
                <label className="oa-label">在职 / 离职冻结状态（离职将联动封禁 IM 登录）</label>
                <select
                  className="oa-select"
                  value={memberModal.employment_status}
                  onChange={(e) =>
                    setMemberModal({
                      ...memberModal,
                      employment_status: Number(e.target.value),
                    })
                  }
                >
                  <option value={1}>1 - 正式在职</option>
                  <option value={2}>2 - 试用期</option>
                  <option value={3}>3 - 离职停用（冻结权限、卸任主管并自动封禁 IM 登录）</option>
                </select>
              </div>

              {/* 直属上级与高管号码隐藏开关 */}
              <div
                style={{
                  display: "grid",
                  gridTemplateColumns: "1fr 1fr",
                  gap: 12,
                  marginBottom: 16,
                  padding: "10px 12px",
                  borderRadius: 10,
                  background: "#F8FAFC",
                  border: "1px solid #E2E8F0",
                }}
              >
                <div>
                  <label className="oa-label" style={{ marginBottom: 4 }}>
                    直属汇报上级
                  </label>
                  <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                    {memberModal.direct_leader_uid ? (
                      <span className="oa-tag oa-tag-RUNNING">
                        {memberNameMap.get(memberModal.direct_leader_uid) ||
                          memberModal.direct_leader_uid}
                      </span>
                    ) : (
                      <span style={{ fontSize: 12.5, color: "#8798AD" }}>按所属部门主管汇报</span>
                    )}
                    <button
                      type="button"
                      className="oa-btn oa-btn-sm"
                      onClick={() => setShowDirectLeaderPicker(true)}
                    >
                      选择上级
                    </button>
                    {memberModal.direct_leader_uid && (
                      <button
                        type="button"
                        className="oa-btn oa-btn-sm"
                        onClick={() =>
                          setMemberModal({ ...memberModal, direct_leader_uid: "" })
                        }
                      >
                        清除
                      </button>
                    )}
                  </div>
                </div>

                <div>
                  <label className="oa-label" style={{ marginBottom: 4 }}>
                    高管号码隐藏保护
                  </label>
                  <label
                    style={{
                      display: "inline-flex",
                      alignItems: "center",
                      gap: 7,
                      fontSize: 13,
                      cursor: "pointer",
                      marginTop: 4,
                    }}
                  >
                    <input
                      type="checkbox"
                      checked={memberModal.hide_mobile === 1}
                      onChange={(e) =>
                        setMemberModal({
                          ...memberModal,
                          hide_mobile: e.target.checked ? 1 : 0,
                        })
                      }
                    />
                    <span>开启手机号脱敏（对普通员工隐藏中间 4 位）</span>
                  </label>
                </div>
              </div>

              {/* 主部门 + 多个兼职部门与部门主管标记 */}
              <div className="oa-field">
                <label className="oa-label">
                  所属部门配置（1 个主部门 + 可添加多个兼职部门 + 主管标记）
                  <span className="oa-req">*</span>
                </label>

                <div
                  style={{
                    border: "1px solid #DCE6F0",
                    borderRadius: 10,
                    padding: 10,
                    display: "flex",
                    flexDirection: "column",
                    gap: 8,
                  }}
                >
                  {memberModal.depts.map((md) => (
                    <div
                      key={md.dept_id}
                      style={{
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        flexWrap: "wrap",
                        gap: 8,
                        padding: "7px 10px",
                        borderRadius: 8,
                        background: md.is_primary ? "#EBF4FD" : "#F8FAFC",
                      }}
                    >
                      <span style={{ fontWeight: 700 }}>
                        {deptNameMap.get(md.dept_id) || `部门#${md.dept_id}`}
                      </span>

                      <div style={{ display: "flex", alignItems: "center", gap: 14 }}>
                        <label
                          style={{
                            display: "inline-flex",
                            alignItems: "center",
                            gap: 5,
                            fontSize: 12.5,
                            cursor: "pointer",
                          }}
                        >
                          <input
                            type="radio"
                            name="member_primary_dept"
                            checked={md.is_primary === 1}
                            onChange={() =>
                              setMemberModal({
                                ...memberModal,
                                depts: memberModal.depts.map((x) => ({
                                  ...x,
                                  is_primary: x.dept_id === md.dept_id ? 1 : 0,
                                })),
                              })
                            }
                          />
                          设为主部门
                        </label>

                        <label
                          style={{
                            display: "inline-flex",
                            alignItems: "center",
                            gap: 5,
                            fontSize: 12.5,
                            cursor: "pointer",
                            color: "#B45309",
                            fontWeight: 600,
                          }}
                        >
                          <input
                            type="checkbox"
                            checked={md.is_leader === 1}
                            onChange={(e) =>
                              setMemberModal({
                                ...memberModal,
                                depts: memberModal.depts.map((x) =>
                                  x.dept_id === md.dept_id
                                    ? { ...x, is_leader: e.target.checked ? 1 : 0 }
                                    : x
                                ),
                              })
                            }
                          />
                          <Award size={13} /> 该部门主管
                        </label>

                        {memberModal.depts.length > 1 && (
                          <button
                            type="button"
                            className="oa-btn oa-btn-sm oa-btn-danger"
                            onClick={() => {
                              const remain = memberModal.depts.filter(
                                (x) => x.dept_id !== md.dept_id
                              );
                              if (remain.length > 0 && !remain.some((x) => x.is_primary === 1)) {
                                remain[0].is_primary = 1;
                              }
                              setMemberModal({ ...memberModal, depts: remain });
                            }}
                          >
                            移除
                          </button>
                        )}
                      </div>
                    </div>
                  ))}

                  <div style={{ display: "flex", gap: 8, marginTop: 4 }}>
                    <select
                      className="oa-select"
                      value={addingDeptIdForMember}
                      onChange={(e) => setAddingDeptIdForMember(Number(e.target.value))}
                    >
                      <option value={0}>选择要添加的兼职/归属部门...</option>
                      {flatDepts
                        .filter((fd) => !memberModal.depts.some((x) => x.dept_id === fd.id))
                        .map((fd) => (
                          <option key={fd.id} value={fd.id}>
                            {"　".repeat(fd.depth)}
                            {fd.name}
                          </option>
                        ))}
                    </select>
                    <button
                      type="button"
                      className="oa-btn"
                      disabled={!addingDeptIdForMember}
                      onClick={() => {
                        if (!addingDeptIdForMember) return;
                        setMemberModal({
                          ...memberModal,
                          depts: [
                            ...memberModal.depts,
                            {
                              dept_id: addingDeptIdForMember,
                              is_primary: memberModal.depts.length === 0 ? 1 : 0,
                              is_leader: 0,
                            },
                          ],
                        });
                        setAddingDeptIdForMember(0);
                      }}
                    >
                      <Plus size={14} /> 添加部门
                    </button>
                  </div>
                </div>
              </div>

              {/* 岗位多选 */}
              <div className="oa-field">
                <label className="oa-label">企业岗位（可多选）</label>
                <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
                  {posts.map((p) => {
                    const checked = memberModal.post_ids.includes(p.id);
                    return (
                      <label
                        key={p.id}
                        style={{
                          display: "inline-flex",
                          alignItems: "center",
                          gap: 6,
                          padding: "6px 11px",
                          borderRadius: 8,
                          border: `1px solid ${checked ? "#4A90E2" : "#DCE6F0"}`,
                          background: checked ? "#EBF4FD" : "#FFFFFF",
                          cursor: "pointer",
                          fontSize: 13,
                        }}
                      >
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() =>
                            setMemberModal({
                              ...memberModal,
                              post_ids: checked
                                ? memberModal.post_ids.filter((x) => x !== p.id)
                                : [...memberModal.post_ids, p.id],
                            })
                          }
                        />
                        {p.name}
                      </label>
                    );
                  })}
                </div>
              </div>

              {/* RBAC 角色多选 */}
              <div className="oa-field" style={{ marginBottom: 0 }}>
                <label className="oa-label">RBAC 权限角色（可多选）</label>
                <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
                  {roles.map((r) => {
                    const checked = memberModal.role_ids.includes(r.id);
                    return (
                      <label
                        key={r.id}
                        style={{
                          display: "inline-flex",
                          alignItems: "center",
                          gap: 6,
                          padding: "6px 11px",
                          borderRadius: 8,
                          border: `1px solid ${checked ? "#4A90E2" : "#DCE6F0"}`,
                          background: checked ? "#EBF4FD" : "#FFFFFF",
                          cursor: "pointer",
                          fontSize: 13,
                        }}
                      >
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() =>
                            setMemberModal({
                              ...memberModal,
                              role_ids: checked
                                ? memberModal.role_ids.filter((x) => x !== r.id)
                                : [...memberModal.role_ids, r.id],
                            })
                          }
                        />
                        {r.name}
                      </label>
                    );
                  })}
                </div>
              </div>
            </div>

            <div className="oa-modal-footer">
              <button className="oa-btn" onClick={() => setMemberModal(null)}>
                取消
              </button>
              <button
                className="oa-btn oa-btn-primary"
                disabled={savingMember}
                onClick={handleSaveMember}
              >
                {savingMember ? "保存中..." : "保存员工档案"}
              </button>
            </div>
          </div>
        </div>
      )}

      {showDirectLeaderPicker && memberModal && (
        <MemberPickerModal
          title="选择员工直属汇报上级"
          members={adminMembers.filter((m) => m.uid !== memberModal.uid)}
          deptTree={adminDeptTree}
          multiple={false}
          selectedUids={
            memberModal.direct_leader_uid ? [memberModal.direct_leader_uid] : []
          }
          onClose={() => setShowDirectLeaderPicker(false)}
          onConfirm={(uids) => {
            setMemberModal({ ...memberModal, direct_leader_uid: uids[0] || "" });
            setShowDirectLeaderPicker(false);
          }}
        />
      )}

      {/* ==================== 弹窗3：新增/编辑企业岗位 ==================== */}
      {postModal && (
        <div className="oa-modal-mask" onClick={() => setPostModal(null)}>
          <div className="oa-modal" style={{ maxWidth: 460 }} onClick={(e) => e.stopPropagation()}>
            <div className="oa-modal-header">
              <span>{postModal.id > 0 ? "编辑企业岗位" : "新增企业岗位"}</span>
              <button className="oa-btn oa-btn-sm" onClick={() => setPostModal(null)}>
                <X size={15} />
              </button>
            </div>
            <div className="oa-modal-body">
              <div className="oa-field">
                <label className="oa-label">
                  岗位编码<span className="oa-req">*</span>
                </label>
                <input
                  className="oa-input"
                  disabled={postModal.id > 0}
                  placeholder="例如：cashier / legal_specialist"
                  value={postModal.code}
                  onChange={(e) => setPostModal({ ...postModal, code: e.target.value })}
                />
              </div>
              <div className="oa-field">
                <label className="oa-label">
                  岗位名称<span className="oa-req">*</span>
                </label>
                <input
                  className="oa-input"
                  placeholder="例如：出纳专员 / 法务专员"
                  value={postModal.name}
                  onChange={(e) => setPostModal({ ...postModal, name: e.target.value })}
                />
              </div>
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12 }}>
                <div className="oa-field" style={{ marginBottom: 0 }}>
                  <label className="oa-label">排序号</label>
                  <input
                    type="number"
                    className="oa-input"
                    value={postModal.sort_order}
                    onChange={(e) =>
                      setPostModal({ ...postModal, sort_order: Number(e.target.value) })
                    }
                  />
                </div>
                <div className="oa-field" style={{ marginBottom: 0 }}>
                  <label className="oa-label">状态</label>
                  <select
                    className="oa-select"
                    value={postModal.status}
                    onChange={(e) =>
                      setPostModal({ ...postModal, status: Number(e.target.value) })
                    }
                  >
                    <option value={1}>正常启用</option>
                    <option value={0}>停用</option>
                  </select>
                </div>
              </div>
            </div>
            <div className="oa-modal-footer">
              <button className="oa-btn" onClick={() => setPostModal(null)}>
                取消
              </button>
              <button
                className="oa-btn oa-btn-primary"
                disabled={savingPost}
                onClick={handleSavePost}
              >
                {savingPost ? "保存中..." : "保存岗位"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ==================== 弹窗4：新增自定义 RBAC 角色 ==================== */}
      {newRoleModal && (
        <div className="oa-modal-mask" onClick={() => setNewRoleModal(null)}>
          <div className="oa-modal" style={{ maxWidth: 480 }} onClick={(e) => e.stopPropagation()}>
            <div className="oa-modal-header">
              <span>新增自定义 RBAC 角色</span>
              <button className="oa-btn oa-btn-sm" onClick={() => setNewRoleModal(null)}>
                <X size={15} />
              </button>
            </div>
            <div className="oa-modal-body">
              <div className="oa-field">
                <label className="oa-label">
                  角色标识（英文编码）<span className="oa-req">*</span>
                </label>
                <input
                  className="oa-input"
                  placeholder="例如：regional_director / procurement_auditor"
                  value={newRoleModal.code}
                  onChange={(e) => setNewRoleModal({ ...newRoleModal, code: e.target.value })}
                />
              </div>
              <div className="oa-field">
                <label className="oa-label">
                  角色中文名称<span className="oa-req">*</span>
                </label>
                <input
                  className="oa-input"
                  placeholder="例如：区域业务总监 / 采购复核专员"
                  value={newRoleModal.name}
                  onChange={(e) => setNewRoleModal({ ...newRoleModal, name: e.target.value })}
                />
              </div>
              <div className="oa-field">
                <label className="oa-label">初始 DataScope 数据范围</label>
                <select
                  className="oa-select"
                  value={newRoleModal.data_scope}
                  onChange={(e) =>
                    setNewRoleModal({ ...newRoleModal, data_scope: Number(e.target.value) })
                  }
                >
                  {DATA_SCOPE_OPTIONS.map((o) => (
                    <option key={o.value} value={o.value}>
                      {o.title}
                    </option>
                  ))}
                </select>
              </div>
              <div className="oa-field" style={{ marginBottom: 0 }}>
                <label className="oa-label">角色说明</label>
                <input
                  className="oa-input"
                  placeholder="选填职责描述"
                  value={newRoleModal.remark}
                  onChange={(e) => setNewRoleModal({ ...newRoleModal, remark: e.target.value })}
                />
              </div>
            </div>
            <div className="oa-modal-footer">
              <button className="oa-btn" onClick={() => setNewRoleModal(null)}>
                取消
              </button>
              <button
                className="oa-btn oa-btn-primary"
                disabled={creatingRole}
                onClick={handleCreateCustomRole}
              >
                {creatingRole ? "创建中..." : "创建并去配置权限"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* DataScope=2 自定义部门弹窗选择器 */}
      {showRoleCustomDeptModal && (
        <DeptPickerModal
          title="选择自定义数据范围授权部门"
          deptTree={adminDeptTree}
          multiple={true}
          selectedDeptIds={roleCustomDeptIds}
          onClose={() => setShowRoleCustomDeptModal(false)}
          onConfirm={(dids) => {
            setRoleCustomDeptIds(dids);
            setShowRoleCustomDeptModal(false);
          }}
        />
      )}

      {/* 批量分配角色成员弹窗 */}
      {showRoleMemberPicker && selectedRole && (
        <MemberPickerModal
          title={`批量分配「${selectedRole.name}」角色成员`}
          members={adminMembers}
          deptTree={adminDeptTree}
          multiple={true}
          selectedUids={selectedRole.members.map((m) => m.uid)}
          onClose={() => setShowRoleMemberPicker(false)}
          onConfirm={(uids) => handleAssignRoleMembers(uids)}
        />
      )}

      {/* 快捷重置员工 IM 登录密码弹窗 */}
      {resetPwdModal && (
        <div className="oa-modal-mask" onClick={() => setResetPwdModal(null)}>
          <div className="oa-modal" style={{ maxWidth: 440 }} onClick={(e) => e.stopPropagation()}>
            <div className="oa-modal-header">
              <span>重置聊天登录密码 · {resetPwdModal.real_name}</span>
              <button className="oa-btn oa-btn-sm" onClick={() => setResetPwdModal(null)}>
                <X size={15} />
              </button>
            </div>
            <div className="oa-modal-body">
              <div style={{ fontSize: 13, color: "#52657A", marginBottom: 12 }}>
                登录手机号：<strong>{resetPwdModal.mobile || "未绑定手机号"}</strong>
              </div>
              <div className="oa-field" style={{ marginBottom: 8 }}>
                <label className="oa-label">
                  设置新登录密码<span className="oa-req">*</span>
                </label>
                <input
                  className="oa-input"
                  placeholder="请输入至少 6 位新密码"
                  value={resetPwdModal.new_password}
                  onChange={(e) =>
                    setResetPwdModal({ ...resetPwdModal, new_password: e.target.value })
                  }
                />
              </div>
              <div style={{ display: "flex", gap: 8 }}>
                <button
                  type="button"
                  className="oa-btn oa-btn-sm"
                  onClick={() =>
                    setResetPwdModal({ ...resetPwdModal, new_password: "Enpu123456" })
                  }
                >
                  填入默认 Enpu123456
                </button>
                <button
                  type="button"
                  className="oa-btn oa-btn-sm"
                  onClick={() =>
                    setResetPwdModal({
                      ...resetPwdModal,
                      new_password: generateRandomPassword(10),
                    })
                  }
                >
                  生成随机强密码
                </button>
              </div>
            </div>
            <div className="oa-modal-footer">
              <button className="oa-btn" onClick={() => setResetPwdModal(null)}>
                取消
              </button>
              <button
                className="oa-btn oa-btn-primary"
                disabled={resettingPwd}
                onClick={handleSubmitResetPassword}
              >
                {resettingPwd ? "提交中..." : "确认重置密码"}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* 账号开通 / 重置密码成功凭据一键复制弹窗 */}
      {credentialCard && (
        <div className="oa-modal-mask" onClick={() => setCredentialCard(null)}>
          <div className="oa-modal" style={{ maxWidth: 440 }} onClick={(e) => e.stopPropagation()}>
            <div className="oa-modal-header">
              <span style={{ display: "inline-flex", alignItems: "center", gap: 6, color: "#059669" }}>
                <CheckCircle2 size={18} />
                {credentialCard.title}
              </span>
              <button className="oa-btn oa-btn-sm" onClick={() => setCredentialCard(null)}>
                <X size={15} />
              </button>
            </div>
            <div className="oa-modal-body">
              <div
                style={{
                  padding: "14px 16px",
                  borderRadius: 12,
                  background: "#F6F9FC",
                  border: "1px solid #DCE6F0",
                  display: "flex",
                  flexDirection: "column",
                  gap: 8,
                  fontSize: 13.5,
                }}
              >
                <div>
                  员工姓名：<strong>{credentialCard.real_name}</strong>
                </div>
                <div>
                  登录手机号：<strong>{credentialCard.mobile}</strong>
                </div>
                <div>
                  初始/新密码：<strong style={{ color: "#2563EB" }}>{credentialCard.password}</strong>
                </div>
                {credentialCard.short_no && (
                  <div>
                    恩普账号：<code>{credentialCard.short_no}</code>
                  </div>
                )}
              </div>
              <div style={{ fontSize: 12, color: "#64748B", marginTop: 10 }}>
                提示：员工使用上述手机号与密码即可直接登录手机端、电脑端与网页版恩普内部通信，审批与部门权限已自动生效。
              </div>
            </div>
            <div className="oa-modal-footer">
              <button className="oa-btn" onClick={() => setCredentialCard(null)}>
                关闭
              </button>
              <button
                className="oa-btn oa-btn-primary"
                onClick={() => handleCopyCredentials(credentialCard)}
              >
                <Copy size={14} /> 一键复制账号密码发给员工
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
