import React, { useMemo, useState } from "react";
import { Check, Search, Users, Building2, X } from "lucide-react";
import { DeptNode, MemberProfile } from "../types";

interface MemberPickerProps {
  title?: string;
  members: MemberProfile[];
  deptTree: DeptNode[];
  selectedUids: string[];
  multiple?: boolean;
  onClose: () => void;
  onConfirm: (uids: string[]) => void;
}

function flattenDepts(nodes: DeptNode[], depth = 0): { id: number; name: string; depth: number }[] {
  const res: { id: number; name: string; depth: number }[] = [];
  for (const n of nodes) {
    res.push({ id: n.id, name: n.name, depth });
    if (n.children?.length) {
      res.push(...flattenDepts(n.children, depth + 1));
    }
  }
  return res;
}

export const MemberPickerModal: React.FC<MemberPickerProps> = ({
  title = "选择企业成员",
  members,
  deptTree,
  selectedUids,
  multiple = true,
  onClose,
  onConfirm,
}) => {
  const [keyword, setKeyword] = useState("");
  const [activeDeptId, setActiveDeptId] = useState<number>(0);
  const [picked, setPicked] = useState<string[]>(selectedUids);

  const flatDepts = useMemo(() => flattenDepts(deptTree), [deptTree]);

  const filteredMembers = useMemo(() => {
    return members.filter((m) => {
      if (m.employment_status === 3) return false;
      if (activeDeptId > 0 && !m.depts.some((d) => d.dept_id === activeDeptId)) {
        return false;
      }
      if (keyword.trim()) {
        const kw = keyword.trim().toLowerCase();
        return (
          m.real_name.toLowerCase().includes(kw) ||
          m.emp_no.toLowerCase().includes(kw) ||
          m.job_title.toLowerCase().includes(kw) ||
          m.mobile.includes(kw)
        );
      }
      return true;
    });
  }, [members, activeDeptId, keyword]);

  const toggleUid = (uid: string) => {
    if (!multiple) {
      setPicked([uid]);
      return;
    }
    setPicked((prev) => (prev.includes(uid) ? prev.filter((x) => x !== uid) : [...prev, uid]));
  };

  return (
    <div className="oa-modal-mask" onClick={onClose}>
      <div className="oa-modal" onClick={(e) => e.stopPropagation()}>
        <div className="oa-modal-header">
          <span style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <Users size={18} color="#4A90E2" />
            {title}
          </span>
          <button className="oa-btn oa-btn-sm" onClick={onClose}>
            <X size={15} />
          </button>
        </div>

        <div className="oa-modal-body">
          <div style={{ display: "flex", gap: 8, marginBottom: 12 }}>
            <div style={{ position: "relative", flex: 1 }}>
              <Search size={15} style={{ position: "absolute", left: 10, top: 11, color: "#8798AD" }} />
              <input
                className="oa-input"
                style={{ paddingLeft: 32 }}
                placeholder="搜索姓名、工号、职位、手机号..."
                value={keyword}
                onChange={(e) => setKeyword(e.target.value)}
              />
            </div>
            <select
              className="oa-select"
              style={{ width: 175 }}
              value={activeDeptId}
              onChange={(e) => setActiveDeptId(Number(e.target.value))}
            >
              <option value={0}>全部部门</option>
              {flatDepts.map((d) => (
                <option key={d.id} value={d.id}>
                  {"　".repeat(d.depth)}
                  {d.name}
                </option>
              ))}
            </select>
          </div>

          <div style={{ maxHeight: 340, overflowY: "auto", border: "1px solid #DCE6F0", borderRadius: 8 }}>
            {filteredMembers.length === 0 ? (
              <div style={{ padding: 28, textAlign: "center", color: "#8798AD" }}>未找到匹配的在职成员</div>
            ) : (
              filteredMembers.map((m) => {
                const isSel = picked.includes(m.uid);
                return (
                  <div
                    key={m.uid}
                    onClick={() => toggleUid(m.uid)}
                    style={{
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "space-between",
                      padding: "10px 14px",
                      borderBottom: "1px solid #F1F5F9",
                      cursor: "pointer",
                      background: isSel ? "#EBF4FD" : "#FFFFFF",
                    }}
                  >
                    <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                      <div
                        style={{
                          width: 34,
                          height: 34,
                          borderRadius: 9,
                          background: "#4A90E2",
                          color: "#fff",
                          display: "flex",
                          alignItems: "center",
                          justifyContent: "center",
                          fontWeight: 700,
                        }}
                      >
                        {m.real_name.slice(-2)}
                      </div>
                      <div>
                        <div style={{ fontWeight: 600 }}>
                          {m.real_name}{" "}
                          <span style={{ fontSize: 12, color: "#8798AD", fontWeight: 400 }}>({m.emp_no})</span>
                        </div>
                        <div style={{ fontSize: 12, color: "#52657A" }}>
                          {m.primary_dept_name || "未分配部门"} · {m.job_title}
                        </div>
                      </div>
                    </div>
                    <div
                      style={{
                        width: 20,
                        height: 20,
                        borderRadius: 5,
                        border: `1.5px solid ${isSel ? "#4A90E2" : "#CBD5E1"}`,
                        background: isSel ? "#4A90E2" : "#fff",
                        color: "#fff",
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "center",
                      }}
                    >
                      {isSel && <Check size={14} />}
                    </div>
                  </div>
                );
              })
            )}
          </div>
        </div>

        <div className="oa-modal-footer">
          <span style={{ marginRight: "auto", fontSize: 13, color: "#52657A" }}>
            已选 <b>{picked.length}</b> 人
          </span>
          <button className="oa-btn" onClick={onClose}>
            取消
          </button>
          <button className="oa-btn oa-btn-primary" onClick={() => onConfirm(picked)}>
            确定选择
          </button>
        </div>
      </div>
    </div>
  );
};

interface DeptPickerProps {
  title?: string;
  deptTree: DeptNode[];
  selectedDeptIds: number[];
  multiple?: boolean;
  onClose: () => void;
  onConfirm: (deptIds: number[]) => void;
}

export const DeptPickerModal: React.FC<DeptPickerProps> = ({
  title = "选择部门",
  deptTree,
  selectedDeptIds,
  multiple = true,
  onClose,
  onConfirm,
}) => {
  const flatDepts = useMemo(() => flattenDepts(deptTree), [deptTree]);
  const [picked, setPicked] = useState<number[]>(selectedDeptIds);

  const toggleDept = (id: number) => {
    if (!multiple) {
      setPicked([id]);
      return;
    }
    setPicked((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));
  };

  return (
    <div className="oa-modal-mask" onClick={onClose}>
      <div className="oa-modal" style={{ maxWidth: 480 }} onClick={(e) => e.stopPropagation()}>
        <div className="oa-modal-header">
          <span style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <Building2 size={18} color="#4A90E2" />
            {title}
          </span>
          <button className="oa-btn oa-btn-sm" onClick={onClose}>
            <X size={15} />
          </button>
        </div>
        <div className="oa-modal-body">
          {flatDepts.map((d) => {
            const isSel = picked.includes(d.id);
            return (
              <div
                key={d.id}
                onClick={() => toggleDept(d.id)}
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  padding: "10px 12px",
                  paddingLeft: 12 + d.depth * 20,
                  borderRadius: 8,
                  marginBottom: 4,
                  cursor: "pointer",
                  background: isSel ? "#EBF4FD" : "transparent",
                }}
              >
                <span style={{ fontWeight: isSel ? 700 : 500 }}>{d.name}</span>
                {isSel && <Check size={16} color="#4A90E2" />}
              </div>
            );
          })}
        </div>
        <div className="oa-modal-footer">
          <button className="oa-btn" onClick={onClose}>
            取消
          </button>
          <button className="oa-btn oa-btn-primary" onClick={() => onConfirm(picked)}>
            确定 ({picked.length})
          </button>
        </div>
      </div>
    </div>
  );
};
