import React, { useMemo, useState } from "react";
import {
  Award,
  Briefcase,
  Building2,
  ChevronDown,
  ChevronRight,
  LayoutGrid,
  List,
  Mail,
  MessageSquare,
  Phone,
  Search,
  UserCheck,
  Users,
} from "lucide-react";
import { notifyHostOpenChat, OaApiClient } from "../api";
import { DeptNode, MemberProfile, UserContextResponse } from "../types";

export interface OrgDirectoryViewProps {
  api: OaApiClient;
  userCtx: UserContextResponse;
  members: MemberProfile[];
  deptTree: DeptNode[];
  onToast: (msg: string) => void;
}

function collectSubtreeDeptIds(node: DeptNode, acc = new Set<number>()): Set<number> {
  acc.add(node.id);
  if (node.children?.length) {
    for (const child of node.children) {
      collectSubtreeDeptIds(child, acc);
    }
  }
  return acc;
}

function findDeptById(nodes: DeptNode[], targetId: number): DeptNode | null {
  for (const n of nodes) {
    if (n.id === targetId) return n;
    if (n.children?.length) {
      const hit = findDeptById(n.children, targetId);
      if (hit) return hit;
    }
  }
  return null;
}

function collectAllDeptIds(nodes: DeptNode[], acc: number[] = []): number[] {
  for (const n of nodes) {
    acc.push(n.id);
    if (n.children?.length) collectAllDeptIds(n.children, acc);
  }
  return acc;
}

function buildDeptNameMap(nodes: DeptNode[], map = new Map<number, string>()): Map<number, string> {
  for (const n of nodes) {
    map.set(n.id, n.name);
    if (n.children?.length) buildDeptNameMap(n.children, map);
  }
  return map;
}

function buildDeptLeaderUidMap(nodes: DeptNode[], map = new Map<number, string>()): Map<number, string> {
  for (const n of nodes) {
    if (n.leader_uid) map.set(n.id, n.leader_uid);
    if (n.children?.length) buildDeptLeaderUidMap(n.children, map);
  }
  return map;
}

export const OrgDirectoryView: React.FC<OrgDirectoryViewProps> = ({
  api: _api,
  userCtx,
  members,
  deptTree,
  onToast,
}) => {
  const [selectedDeptId, setSelectedDeptId] = useState<number>(0);
  const [includeSubDepts, setIncludeSubDepts] = useState<boolean>(true);
  const [keyword, setKeyword] = useState<string>("");
  const [viewMode, setViewMode] = useState<"cards" | "table">("cards");
  const [collapsedIds, setCollapsedIds] = useState<Set<number>>(new Set());

  const deptNameMap = useMemo(() => buildDeptNameMap(deptTree), [deptTree]);
  const deptLeaderMap = useMemo(() => buildDeptLeaderUidMap(deptTree), [deptTree]);

  const activeMembers = useMemo(
    () => members.filter((m) => m.employment_status !== 3),
    [members]
  );

  const selectedDeptNode = useMemo(
    () => (selectedDeptId > 0 ? findDeptById(deptTree, selectedDeptId) : null),
    [deptTree, selectedDeptId]
  );

  const filteredMembers = useMemo(() => {
    let targetDeptIds: Set<number> | null = null;
    if (selectedDeptId > 0) {
      if (includeSubDepts && selectedDeptNode) {
        targetDeptIds = collectSubtreeDeptIds(selectedDeptNode);
      } else {
        targetDeptIds = new Set([selectedDeptId]);
      }
    }

    const kw = keyword.trim().toLowerCase();

    return activeMembers
      .filter((m) => {
        if (targetDeptIds) {
          const belongs =
            m.depts.some((d) => targetDeptIds!.has(d.dept_id)) ||
            (m.primary_dept_id > 0 && targetDeptIds.has(m.primary_dept_id));
          if (!belongs) return false;
        }
        if (kw) {
          const deptNames = m.depts
            .map((d) => d.dept_name || deptNameMap.get(d.dept_id) || "")
            .join(" ")
            .toLowerCase();
          return (
            m.real_name.toLowerCase().includes(kw) ||
            m.emp_no.toLowerCase().includes(kw) ||
            m.job_title.toLowerCase().includes(kw) ||
            m.mobile.toLowerCase().includes(kw) ||
            m.email.toLowerCase().includes(kw) ||
            deptNames.includes(kw)
          );
        }
        return true;
      })
      .sort((a, b) => {
        // 当前选中部门的主管优先置顶，其次按职级降序、工号升序
        if (selectedDeptId > 0) {
          const aIsCurLeader =
            deptLeaderMap.get(selectedDeptId) === a.uid ||
            a.depts.some((d) => d.dept_id === selectedDeptId && d.is_leader === 1);
          const bIsCurLeader =
            deptLeaderMap.get(selectedDeptId) === b.uid ||
            b.depts.some((d) => d.dept_id === selectedDeptId && d.is_leader === 1);
          if (aIsCurLeader !== bIsCurLeader) return aIsCurLeader ? -1 : 1;
        }
        if (b.rank_level !== a.rank_level) return b.rank_level - a.rank_level;
        return a.emp_no.localeCompare(b.emp_no);
      });
  }, [activeMembers, selectedDeptId, selectedDeptNode, includeSubDepts, keyword, deptNameMap, deptLeaderMap]);

  const toggleExpand = (deptId: number, e: React.MouseEvent) => {
    e.stopPropagation();
    setCollapsedIds((prev) => {
      const next = new Set(prev);
      if (next.has(deptId)) next.delete(deptId);
      else next.add(deptId);
      return next;
    });
  };

  const handleOpenChat = (m: MemberProfile) => {
    const bridged = notifyHostOpenChat(m.uid, m.real_name);
    if (bridged) {
      onToast(`正在打开与「${m.real_name}」的聊天会话...`);
    } else {
      onToast(`已发送与「${m.real_name} (${m.uid})」发起单聊指令（请在恩普 IM 客户端内体验无缝跳转）`);
    }
  };

  const isMemberAnyDeptLeader = (m: MemberProfile): string[] => {
    const leadNames: string[] = [];
    for (const d of m.depts) {
      if (d.is_leader === 1 || deptLeaderMap.get(d.dept_id) === m.uid) {
        leadNames.push(d.dept_name || deptNameMap.get(d.dept_id) || `部门#${d.dept_id}`);
      }
    }
    return Array.from(new Set(leadNames));
  };

  const renderDeptTreeNode = (node: DeptNode, depth = 0): React.ReactNode => {
    const hasChildren = Boolean(node.children && node.children.length > 0);
    const isCollapsed = collapsedIds.has(node.id);
    const isActive = selectedDeptId === node.id;

    return (
      <div key={node.id}>
        <div
          onClick={() => setSelectedDeptId(node.id)}
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            gap: 6,
            padding: "8px 10px",
            paddingLeft: 10 + depth * 16,
            borderRadius: 9,
            marginBottom: 3,
            cursor: "pointer",
            background: isActive ? "#EBF4FD" : "transparent",
            color: isActive ? "#2563EB" : "#172A3E",
            border: isActive ? "1px solid #C5DDF8" : "1px solid transparent",
            transition: "all 0.14s ease",
          }}
        >
          <div style={{ display: "flex", alignItems: "center", gap: 6, minWidth: 0, flex: 1 }}>
            {hasChildren ? (
              <span
                onClick={(e) => toggleExpand(node.id, e)}
                style={{
                  display: "inline-flex",
                  alignItems: "center",
                  justifyContent: "center",
                  width: 18,
                  height: 18,
                  borderRadius: 4,
                  color: "#52657A",
                  flexShrink: 0,
                }}
              >
                {isCollapsed ? <ChevronRight size={14} /> : <ChevronDown size={14} />}
              </span>
            ) : (
              <span style={{ width: 18, flexShrink: 0 }} />
            )}
            <Building2 size={15} color={isActive ? "#4A90E2" : "#8798AD"} style={{ flexShrink: 0 }} />
            <div style={{ minWidth: 0, flex: 1 }}>
              <div
                style={{
                  fontWeight: isActive ? 700 : 600,
                  fontSize: 13.5,
                  whiteSpace: "nowrap",
                  overflow: "hidden",
                  textOverflow: "ellipsis",
                }}
              >
                {node.name}
              </div>
              {node.leader_name && (
                <div
                  style={{
                    fontSize: 11.5,
                    color: isActive ? "#3B7CC9" : "#8798AD",
                    whiteSpace: "nowrap",
                    overflow: "hidden",
                    textOverflow: "ellipsis",
                  }}
                >
                  主管：{node.leader_name}
                </div>
              )}
            </div>
          </div>

          <span
            style={{
              fontSize: 11.5,
              fontWeight: 600,
              padding: "1px 7px",
              borderRadius: 99,
              background: isActive ? "#4A90E2" : "#F1F5F9",
              color: isActive ? "#FFFFFF" : "#52657A",
              flexShrink: 0,
            }}
          >
            {node.member_count}
          </span>
        </div>

        {hasChildren && !isCollapsed && (
          <div>{node.children.map((c) => renderDeptTreeNode(c, depth + 1))}</div>
        )}
      </div>
    );
  };

  const allDeptIds = useMemo(() => collectAllDeptIds(deptTree), [deptTree]);

  return (
    <div className="oa-container">
      <div className="oa-split-layout">
      {/* 左侧多级企业组织架构树导航 */}
      <div className="oa-card" style={{ alignSelf: "start" }}>
        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            marginBottom: 12,
            paddingBottom: 10,
            borderBottom: "1px solid #DCE6F0",
          }}
        >
          <div style={{ fontWeight: 800, fontSize: 15, display: "flex", alignItems: "center", gap: 7 }}>
            <Building2 size={17} color="#4A90E2" />
            组织架构树
          </div>
          <button
            type="button"
            className="oa-btn oa-btn-sm"
            onClick={() =>
              setCollapsedIds((prev) =>
                prev.size > 0 ? new Set() : new Set(allDeptIds)
              )
            }
          >
            {collapsedIds.size > 0 ? "全部展开" : "折叠"}
          </button>
        </div>

        {/* 全公司总览入口 */}
        <div
          onClick={() => setSelectedDeptId(0)}
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            padding: "9px 12px",
            borderRadius: 9,
            marginBottom: 6,
            cursor: "pointer",
            background: selectedDeptId === 0 ? "#EBF4FD" : "#F8FAFC",
            color: selectedDeptId === 0 ? "#2563EB" : "#172A3E",
            border: selectedDeptId === 0 ? "1px solid #C5DDF8" : "1px solid #E2E8F0",
            fontWeight: 700,
          }}
        >
          <span style={{ display: "flex", alignItems: "center", gap: 7 }}>
            <Users size={15} color="#4A90E2" />
            全公司通讯录
          </span>
          <span
            style={{
              fontSize: 11.5,
              padding: "1px 8px",
              borderRadius: 99,
              background: selectedDeptId === 0 ? "#4A90E2" : "#E2E8F0",
              color: selectedDeptId === 0 ? "#FFFFFF" : "#52657A",
            }}
          >
            {activeMembers.length}
          </span>
        </div>

        <div style={{ maxHeight: "calc(100vh - 260px)", overflowY: "auto" }}>
          {deptTree.map((root) => renderDeptTreeNode(root, 0))}
        </div>

        <div
          style={{
            marginTop: 12,
            paddingTop: 10,
            borderTop: "1px solid #DCE6F0",
            fontSize: 12.5,
            color: "#52657A",
          }}
        >
          <label style={{ display: "flex", alignItems: "center", gap: 6, cursor: "pointer" }}>
            <input
              type="checkbox"
              checked={includeSubDepts}
              onChange={(e) => setIncludeSubDepts(e.target.checked)}
            />
            包含下级子部门成员
          </label>
        </div>
      </div>

      {/* 右侧部门详情横幅 + 全局搜索框 + 成员卡片/表格 */}
      <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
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
            <div>
              <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
                <h3 style={{ margin: 0, fontSize: 18, fontWeight: 800 }}>
                  {selectedDeptNode ? selectedDeptNode.name : "全公司成员名录"}
                </h3>
                {selectedDeptNode?.code && (
                  <span className="oa-tag oa-tag-CANCELED">{selectedDeptNode.code}</span>
                )}
                <span className="oa-tag oa-tag-RUNNING">共 {filteredMembers.length} 人</span>
              </div>
              <div style={{ fontSize: 12.5, color: "#52657A", marginTop: 4, display: "flex", gap: 16, flexWrap: "wrap" }}>
                {selectedDeptNode && (
                  <span>
                    部门负责人：
                    <b style={{ color: "#172A3E" }}>{selectedDeptNode.leader_name || "暂未设置"}</b>
                  </span>
                )}
                {selectedDeptNode?.remark && <span>职能说明：{selectedDeptNode.remark}</span>}
              </div>
            </div>

            <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
              <div style={{ position: "relative", width: 270 }}>
                <Search size={15} style={{ position: "absolute", left: 11, top: 11, color: "#8798AD" }} />
                <input
                  className="oa-input"
                  style={{ paddingLeft: 33 }}
                  placeholder="搜索姓名、工号、职位、手机号、邮箱..."
                  value={keyword}
                  onChange={(e) => setKeyword(e.target.value)}
                />
              </div>

              <div
                style={{
                  display: "inline-flex",
                  border: "1px solid #DCE6F0",
                  borderRadius: 8,
                  overflow: "hidden",
                }}
              >
                <button
                  type="button"
                  onClick={() => setViewMode("cards")}
                  style={{
                    border: "none",
                    padding: "7px 11px",
                    cursor: "pointer",
                    display: "inline-flex",
                    alignItems: "center",
                    gap: 4,
                    background: viewMode === "cards" ? "#EBF4FD" : "#FFFFFF",
                    color: viewMode === "cards" ? "#2563EB" : "#52657A",
                    fontWeight: 600,
                    fontSize: 13,
                  }}
                >
                  <LayoutGrid size={14} /> 卡片
                </button>
                <button
                  type="button"
                  onClick={() => setViewMode("table")}
                  style={{
                    border: "none",
                    borderLeft: "1px solid #DCE6F0",
                    padding: "7px 11px",
                    cursor: "pointer",
                    display: "inline-flex",
                    alignItems: "center",
                    gap: 4,
                    background: viewMode === "table" ? "#EBF4FD" : "#FFFFFF",
                    color: viewMode === "table" ? "#2563EB" : "#52657A",
                    fontWeight: 600,
                    fontSize: 13,
                  }}
                >
                  <List size={14} /> 表格
                </button>
              </div>
            </div>
          </div>

          {filteredMembers.length === 0 ? (
            <div style={{ padding: 48, textAlign: "center", color: "#8798AD" }}>
              未找到匹配的组织成员
            </div>
          ) : viewMode === "cards" ? (
            /* 企业微信风成员名片宫格 */
            <div
              style={{
                display: "grid",
                gridTemplateColumns: "repeat(auto-fill, minmax(300px, 1fr))",
                gap: 12,
              }}
            >
              {filteredMembers.map((m) => {
                const leadDepts = isMemberAnyDeptLeader(m);
                const primaryDept =
                  m.primary_dept_name ||
                  m.depts.find((d) => d.is_primary === 1)?.dept_name ||
                  deptNameMap.get(m.primary_dept_id) ||
                  "未分配主部门";
                const partTimeDepts = m.depts.filter((d) => d.is_primary !== 1);
                const isSelf = m.uid === userCtx.profile.uid;

                return (
                  <div
                    key={m.uid}
                    style={{
                      padding: 15,
                      borderRadius: 12,
                      border: "1px solid #DCE6F0",
                      background: "#FFFFFF",
                      display: "flex",
                      flexDirection: "column",
                      justifyContent: "space-between",
                      gap: 12,
                      transition: "all 0.15s ease",
                    }}
                  >
                    <div>
                      <div
                        style={{
                          display: "flex",
                          alignItems: "flex-start",
                          justifyContent: "space-between",
                          gap: 10,
                        }}
                      >
                        <div style={{ display: "flex", alignItems: "center", gap: 11 }}>
                          <div
                            style={{
                              width: 44,
                              height: 44,
                              borderRadius: 11,
                              background: "linear-gradient(135deg, #5B9FF0 0%, #3B7CC9 100%)",
                              color: "#FFFFFF",
                              display: "flex",
                              alignItems: "center",
                              justifyContent: "center",
                              fontWeight: 800,
                              fontSize: 15,
                              flexShrink: 0,
                              boxShadow: "0 3px 8px rgba(74, 144, 226, 0.22)",
                            }}
                          >
                            {m.real_name.slice(-2)}
                          </div>

                          <div>
                            <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
                              <span style={{ fontWeight: 800, fontSize: 15.5, color: "#172A3E" }}>
                                {m.real_name}
                              </span>
                              <span
                                style={{
                                  fontSize: 11.5,
                                  color: "#52657A",
                                  background: "#F1F5F9",
                                  padding: "1px 7px",
                                  borderRadius: 5,
                                  fontWeight: 600,
                                }}
                              >
                                {m.emp_no}
                              </span>
                              {m.employment_status === 2 && (
                                <span className="oa-tag oa-tag-RETURNED">试用期</span>
                              )}
                            </div>

                            <div
                              style={{
                                display: "flex",
                                alignItems: "center",
                                gap: 6,
                                marginTop: 4,
                                fontSize: 12.5,
                                color: "#52657A",
                                flexWrap: "wrap",
                              }}
                            >
                              <span style={{ display: "inline-flex", alignItems: "center", gap: 4 }}>
                                <Briefcase size={12.5} color="#4A90E2" />
                                {m.job_title || "员工"}
                              </span>
                              <span
                                style={{
                                  padding: "1px 6px",
                                  borderRadius: 4,
                                  background: "#EBF4FD",
                                  color: "#2563EB",
                                  fontWeight: 700,
                                  fontSize: 11.5,
                                }}
                              >
                                L{m.rank_level} 职级
                              </span>
                            </div>
                          </div>
                        </div>

                        <button
                          type="button"
                          className={`oa-btn oa-btn-sm ${isSelf ? "" : "oa-btn-primary"}`}
                          onClick={() => handleOpenChat(m)}
                          title={isSelf ? "向自己打开会话" : `在恩普 IM 中向 ${m.real_name} 发消息`}
                        >
                          <MessageSquare size={13} /> 发消息
                        </button>
                      </div>

                      {/* 主部门、兼职部门与部门负责人标识 */}
                      <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginTop: 12 }}>
                        <span
                          className="oa-tag oa-tag-RUNNING"
                          title="主属部门"
                        >
                          主：{primaryDept}
                        </span>
                        {partTimeDepts.map((pt) => (
                          <span
                            key={pt.dept_id}
                            className="oa-tag"
                            style={{ background: "#F1F5F9", color: "#475569" }}
                            title="兼职归属部门"
                          >
                            兼：{pt.dept_name || deptNameMap.get(pt.dept_id) || `部门#${pt.dept_id}`}
                          </span>
                        ))}
                        {leadDepts.length > 0 && (
                          <span
                            className="oa-tag"
                            style={{ background: "#FEF3C7", color: "#B45309" }}
                            title={`负责部门：${leadDepts.join("、")}`}
                          >
                            <Award size={12} /> 部门负责人
                          </span>
                        )}
                      </div>
                    </div>

                    {/* 联系方式栏 */}
                    <div
                      style={{
                        paddingTop: 10,
                        borderTop: "1px dashed #E2E8F0",
                        display: "flex",
                        flexDirection: "column",
                        gap: 4,
                        fontSize: 12.5,
                        color: "#52657A",
                      }}
                    >
                      <div style={{ display: "flex", alignItems: "center", gap: 7 }}>
                        <Phone size={13} color="#8798AD" />
                        <span>手机：{m.mobile || "未登记"}</span>
                      </div>
                      <div style={{ display: "flex", alignItems: "center", gap: 7 }}>
                        <Mail size={13} color="#8798AD" />
                        <span
                          style={{
                            whiteSpace: "nowrap",
                            overflow: "hidden",
                            textOverflow: "ellipsis",
                          }}
                        >
                          邮箱：{m.email || "未登记"}
                        </span>
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          ) : (
            /* 紧凑企业名录表格视图 */
            <div style={{ overflowX: "auto" }}>
              <table className="oa-table">
                <thead>
                  <tr>
                    <th>姓名 / 工号</th>
                    <th>职位 / 职级</th>
                    <th>主部门与兼职部门</th>
                    <th>手机号 / 邮箱</th>
                    <th style={{ width: 108 }}>IM 沟通</th>
                  </tr>
                </thead>
                <tbody>
                  {filteredMembers.map((m) => {
                    const leadDepts = isMemberAnyDeptLeader(m);
                    const primaryDept =
                      m.primary_dept_name ||
                      m.depts.find((d) => d.is_primary === 1)?.dept_name ||
                      deptNameMap.get(m.primary_dept_id) ||
                      "-";
                    const partTimeDepts = m.depts.filter((d) => d.is_primary !== 1);

                    return (
                      <tr key={m.uid}>
                        <td>
                          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                            <div
                              style={{
                                width: 32,
                                height: 32,
                                borderRadius: 8,
                                background: "#4A90E2",
                                color: "#FFFFFF",
                                display: "flex",
                                alignItems: "center",
                                justifyContent: "center",
                                fontWeight: 700,
                                fontSize: 12.5,
                              }}
                            >
                              {m.real_name.slice(-2)}
                            </div>
                            <div>
                              <div style={{ fontWeight: 700, display: "flex", alignItems: "center", gap: 6 }}>
                                {m.real_name}
                                {leadDepts.length > 0 && (
                                  <span
                                    className="oa-tag"
                                    style={{ background: "#FEF3C7", color: "#B45309", padding: "1px 6px" }}
                                  >
                                    <UserCheck size={11} /> 负责人
                                  </span>
                                )}
                              </div>
                              <div style={{ fontSize: 12, color: "#8798AD" }}>{m.emp_no}</div>
                            </div>
                          </div>
                        </td>
                        <td>
                          <div style={{ fontWeight: 600 }}>{m.job_title || "员工"}</div>
                          <div style={{ fontSize: 12, color: "#2563EB" }}>职级 L{m.rank_level}</div>
                        </td>
                        <td>
                          <div style={{ display: "flex", flexWrap: "wrap", gap: 5 }}>
                            <span className="oa-tag oa-tag-RUNNING">主：{primaryDept}</span>
                            {partTimeDepts.map((pt) => (
                              <span
                                key={pt.dept_id}
                                className="oa-tag"
                                style={{ background: "#F1F5F9", color: "#475569" }}
                              >
                                兼：{pt.dept_name || deptNameMap.get(pt.dept_id) || `部门#${pt.dept_id}`}
                              </span>
                            ))}
                          </div>
                        </td>
                        <td style={{ fontSize: 12.5, color: "#52657A" }}>
                          <div>{m.mobile || "-"}</div>
                          <div style={{ color: "#8798AD" }}>{m.email || "-"}</div>
                        </td>
                        <td>
                          <button
                            type="button"
                            className="oa-btn oa-btn-sm oa-btn-primary"
                            onClick={() => handleOpenChat(m)}
                          >
                            <MessageSquare size={13} /> 发消息
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      </div>
      </div>
    </div>
  );
};
