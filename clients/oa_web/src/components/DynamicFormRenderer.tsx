import React, { useState } from "react";
import { Plus, Trash2, Upload, Paperclip, Users, Building2, PenTool, Link2 } from "lucide-react";
import { OaApiClient } from "../api";
import {
  AttachmentItem,
  DeptNode,
  FormWidgetSchema,
  MemberProfile,
  WfInstanceBrief,
} from "../types";
import { DeptPickerModal, MemberPickerModal } from "./OrgPickerModal";
import { SignaturePadModal } from "./SignaturePadModal";

export function amountToChineseUpper(n: number): string {
  if (isNaN(n) || !isFinite(n)) return "";
  if (n === 0) return "零元整";
  const negative = n < 0;
  let num = Math.abs(Math.round(n * 100));
  const digits = "零壹贰叁肆伍陆柒捌玖";
  const units = ["分", "角", "元", "拾", "佰", "仟", "万", "拾", "佰", "仟", "亿", "拾", "佰", "仟"];
  let s = "";
  for (let i = 0; i < units.length && num > 0; i++) {
    s = digits[num % 10] + units[i] + s;
    num = Math.floor(num / 10);
  }
  s = s
    .replace(/(零[拾佰仟])+/g, "零")
    .replace(/零+万/g, "万")
    .replace(/零+亿/g, "亿")
    .replace(/亿万/g, "亿")
    .replace(/零+元/g, "元")
    .replace(/零角零分$/, "整")
    .replace(/零分$/, "整")
    .replace(/零角/g, "零");
  return (negative ? "负" : "") + s;
}

function flattenDeptMap(tree: DeptNode[], map = new Map<number, string>()): Map<number, string> {
  for (const n of tree) {
    map.set(n.id, n.name);
    if (n.children?.length) flattenDeptMap(n.children, map);
  }
  return map;
}

interface Props {
  api: OaApiClient;
  schema: FormWidgetSchema[];
  value: Record<string, any>;
  onChange?: (next: Record<string, any>) => void;
  readOnly?: boolean;
  fieldPerms?: Record<string, "READ" | "WRITE" | "HIDDEN">;
  members: MemberProfile[];
  deptTree: DeptNode[];
  myApprovedInstances?: WfInstanceBrief[];
  onToast?: (msg: string) => void;
}

export const DynamicFormRenderer: React.FC<Props> = ({
  api,
  schema,
  value,
  onChange,
  readOnly = false,
  fieldPerms,
  members,
  deptTree,
  myApprovedInstances = [],
  onToast,
}) => {
  const [memberPickerField, setMemberPickerField] = useState<FormWidgetSchema | null>(null);
  const [deptPickerField, setDeptPickerField] = useState<FormWidgetSchema | null>(null);
  const [sigField, setSigField] = useState<FormWidgetSchema | null>(null);
  const [uploadingKey, setUploadingKey] = useState<string>("");

  const memberMap = new Map(members.map((m) => [m.uid, m]));
  const deptMap = flattenDeptMap(deptTree);

  const isFieldEditable = (key: string): boolean => {
    if (fieldPerms && fieldPerms[key]) {
      return fieldPerms[key] === "WRITE";
    }
    return !readOnly;
  };

  const setField = (key: string, fieldVal: any, extraPatch?: Record<string, any>) => {
    if (!onChange) return;
    onChange({ ...value, [key]: fieldVal, ...(extraPatch || {}) });
  };

  const handleUploadFiles = async (w: FormWidgetSchema, files: FileList | null) => {
    if (!files || files.length === 0) return;
    setUploadingKey(w.key);
    try {
      const existing: AttachmentItem[] = Array.isArray(value[w.key]) ? value[w.key] : [];
      const uploaded: AttachmentItem[] = [];
      for (const f of Array.from(files)) {
        const res = await api.uploadFile(f);
        uploaded.push(res);
      }
      setField(w.key, [...existing, ...uploaded]);
    } catch (err: any) {
      onToast?.(err.message || "附件上传失败");
    } finally {
      setUploadingKey("");
    }
  };

  return (
    <div>
      {schema.map((w) => {
        if (fieldPerms?.[w.key] === "HIDDEN") return null;
        const editable = isFieldEditable(w.key);
        const val = value[w.key];
        const props = w.props || {};

        if (w.type === "notice") {
          return (
            <div
              key={w.key}
              style={{
                padding: "10px 14px",
                borderRadius: 8,
                background: "#EBF4FD",
                color: "#1E40AF",
                fontSize: 13,
                marginBottom: 14,
              }}
            >
              {props.content || w.label}
            </div>
          );
        }

        return (
          <div className="oa-field" key={w.key}>
            <label className="oa-label">
              {w.label}
              {w.required && editable && <span className="oa-req">*</span>}
              {fieldPerms?.[w.key] === "WRITE" && readOnly && (
                <span className="oa-tag oa-tag-RUNNING" style={{ marginLeft: 8 }}>
                  当前节点可修订
                </span>
              )}
            </label>

            {/* 1. 单行文本 */}
            {w.type === "text" &&
              (editable ? (
                <input
                  className="oa-input"
                  placeholder={props.placeholder || `请输入${w.label}`}
                  value={val ?? ""}
                  onChange={(e) => setField(w.key, e.target.value)}
                />
              ) : (
                <div style={{ padding: "8px 10px", background: "#F8FAFC", borderRadius: 7 }}>{val || "-"}</div>
              ))}

            {/* 2. 多行文本 */}
            {w.type === "textarea" &&
              (editable ? (
                <textarea
                  className="oa-textarea"
                  placeholder={props.placeholder || `请输入${w.label}`}
                  value={val ?? ""}
                  onChange={(e) => setField(w.key, e.target.value)}
                />
              ) : (
                <div style={{ padding: "8px 10px", background: "#F8FAFC", borderRadius: 7, whiteSpace: "pre-wrap" }}>
                  {val || "-"}
                </div>
              ))}

            {/* 3. 数字与金额 */}
            {(w.type === "number" || w.type === "money") && (
              <div>
                {editable ? (
                  <input
                    type="number"
                    step={w.type === "money" ? "0.01" : props.step || "0.5"}
                    min={props.min}
                    className="oa-input"
                    placeholder={props.placeholder || `请输入${w.label}`}
                    value={val ?? ""}
                    onChange={(e) =>
                      setField(w.key, e.target.value === "" ? "" : Number(e.target.value))
                    }
                  />
                ) : (
                  <div style={{ padding: "8px 10px", background: "#F8FAFC", borderRadius: 7, fontWeight: 600 }}>
                    {val !== undefined && val !== ""
                      ? w.type === "money"
                        ? `¥ ${Number(val).toLocaleString("zh-CN", { minimumFractionDigits: 2 })}`
                        : val
                      : "-"}
                  </div>
                )}
                {w.type === "money" && val !== undefined && val !== "" && !isNaN(Number(val)) && (
                  <div style={{ fontSize: 12, color: "#4A90E2", marginTop: 4 }}>
                    大写金额：{amountToChineseUpper(Number(val))}
                  </div>
                )}
              </div>
            )}

            {/* 4. 下拉选择 */}
            {w.type === "select" &&
              (editable ? (
                <select
                  className="oa-select"
                  value={val ?? ""}
                  onChange={(e) => setField(w.key, e.target.value)}
                >
                  <option value="">{props.placeholder || `请选择${w.label}`}</option>
                  {(props.options || []).map((opt) => (
                    <option key={opt} value={opt}>
                      {opt}
                    </option>
                  ))}
                </select>
              ) : (
                <div style={{ padding: "8px 10px", background: "#F8FAFC", borderRadius: 7 }}>{val || "-"}</div>
              ))}

            {/* 5. 单选框 */}
            {w.type === "radio" && (
              <div style={{ display: "flex", flexWrap: "wrap", gap: 10 }}>
                {(props.options || []).map((opt) => {
                  const checked = val === opt;
                  return (
                    <label
                      key={opt}
                      style={{
                        display: "inline-flex",
                        alignItems: "center",
                        gap: 6,
                        padding: "7px 12px",
                        borderRadius: 8,
                        border: `1px solid ${checked ? "#4A90E2" : "#DCE6F0"}`,
                        background: checked ? "#EBF4FD" : "#fff",
                        cursor: editable ? "pointer" : "default",
                      }}
                    >
                      <input
                        type="radio"
                        name={w.key}
                        disabled={!editable}
                        checked={checked}
                        onChange={() => editable && setField(w.key, opt)}
                      />
                      {opt}
                    </label>
                  );
                })}
              </div>
            )}

            {/* 6. 多选框 */}
            {w.type === "checkbox" && (
              <div style={{ display: "flex", flexWrap: "wrap", gap: 10 }}>
                {(props.options || []).map((opt) => {
                  const arr: string[] = Array.isArray(val) ? val : [];
                  const checked = arr.includes(opt);
                  return (
                    <label
                      key={opt}
                      style={{
                        display: "inline-flex",
                        alignItems: "center",
                        gap: 6,
                        padding: "7px 12px",
                        borderRadius: 8,
                        border: `1px solid ${checked ? "#4A90E2" : "#DCE6F0"}`,
                        background: checked ? "#EBF4FD" : "#fff",
                        cursor: editable ? "pointer" : "default",
                      }}
                    >
                      <input
                        type="checkbox"
                        disabled={!editable}
                        checked={checked}
                        onChange={() => {
                          if (!editable) return;
                          setField(
                            w.key,
                            checked ? arr.filter((x) => x !== opt) : [...arr, opt]
                          );
                        }}
                      />
                      {opt}
                    </label>
                  );
                })}
              </div>
            )}

            {/* 7. 日期 */}
            {w.type === "date" &&
              (editable ? (
                <input
                  type="date"
                  className="oa-input"
                  value={val ?? ""}
                  onChange={(e) => setField(w.key, e.target.value)}
                />
              ) : (
                <div style={{ padding: "8px 10px", background: "#F8FAFC", borderRadius: 7 }}>{val || "-"}</div>
              ))}

            {/* 8. 日期时间区间 + 自动时长联动 */}
            {w.type === "date_range" && (() => {
              const pair: [string, string] = Array.isArray(val) ? [val[0] || "", val[1] || ""] : ["", ""];
              const inputType = props.showTime ? "datetime-local" : "date";
              const updateRange = (idx: 0 | 1, rawStr: string) => {
                const nextPair: [string, string] = [pair[0], pair[1]];
                nextPair[idx] = rawStr.replace("T", " ");
                const extra: Record<string, any> = {};
                if (nextPair[0] && nextPair[1] && props.durationField) {
                  const t1 = new Date(nextPair[0].replace(" ", "T")).getTime();
                  const t2 = new Date(nextPair[1].replace(" ", "T")).getTime();
                  if (!isNaN(t1) && !isNaN(t2) && t2 >= t1) {
                    const diffH = (t2 - t1) / 3600000;
                    extra[props.durationField] =
                      props.unit === "hour"
                        ? Math.max(0.5, Math.round(diffH * 2) / 2)
                        : Math.max(0.5, Math.round((diffH / 24) * 2) / 2);
                  }
                }
                setField(w.key, nextPair, extra);
              };

              return editable ? (
                <div style={{ display: "grid", gridTemplateColumns: "1fr auto 1fr", gap: 8, alignItems: "center" }}>
                  <input
                    type={inputType}
                    className="oa-input"
                    value={pair[0].replace(" ", "T")}
                    onChange={(e) => updateRange(0, e.target.value)}
                  />
                  <span style={{ color: "#8798AD" }}>至</span>
                  <input
                    type={inputType}
                    className="oa-input"
                    value={pair[1].replace(" ", "T")}
                    onChange={(e) => updateRange(1, e.target.value)}
                  />
                </div>
              ) : (
                <div style={{ padding: "8px 10px", background: "#F8FAFC", borderRadius: 7 }}>
                  {pair[0] && pair[1] ? `${pair[0]} 至 ${pair[1]}` : "-"}
                </div>
              );
            })()}

            {/* 9. 明细子表（支持自动计算行小计与底部合计） */}
            {w.type === "table" && (() => {
              const cols = props.columns || [];
              const rows: Record<string, any>[] = Array.isArray(val) && val.length > 0 ? val : editable ? [{}] : [];

              const syncTableRows = (nextRows: Record<string, any>[]) => {
                const extra: Record<string, any> = {};
                let sum = 0;
                let hasSummaryCol = false;
                for (const r of nextRows) {
                  if (props.rowMultiplyQty && props.rowMultiplyPrice && props.rowMultiplyTarget) {
                    const q = Number(r[props.rowMultiplyQty] || 0);
                    const p = Number(r[props.rowMultiplyPrice] || 0);
                    r[props.rowMultiplyTarget] = Math.round(q * p * 100) / 100;
                  }
                  for (const c of cols) {
                    if (c.summary && (c.type === "number" || c.type === "money")) {
                      hasSummaryCol = true;
                      sum += Number(r[c.key] || 0);
                    }
                  }
                }
                if (hasSummaryCol && props.summaryField) {
                  extra[props.summaryField] = Math.round(sum * 100) / 100;
                }
                setField(w.key, nextRows, extra);
              };

              return (
                <div style={{ border: "1px solid #DCE6F0", borderRadius: 10, overflow: "hidden" }}>
                  <div style={{ overflowX: "auto" }}>
                    <table className="oa-table">
                      <thead>
                        <tr>
                          <th style={{ width: 44 }}>#</th>
                          {cols.map((c) => (
                            <th key={c.key}>
                              {c.label}
                              {c.required && editable && <span className="oa-req">*</span>}
                            </th>
                          ))}
                          {editable && <th style={{ width: 52 }}>操作</th>}
                        </tr>
                      </thead>
                      <tbody>
                        {rows.map((row, rIdx) => (
                          <tr key={rIdx}>
                            <td>{rIdx + 1}</td>
                            {cols.map((c) => (
                              <td key={c.key}>
                                {!editable ? (
                                  <span>{row[c.key] ?? "-"}</span>
                                ) : c.type === "select" ? (
                                  <select
                                    className="oa-select"
                                    value={row[c.key] ?? ""}
                                    onChange={(e) => {
                                      const copy = rows.map((r, i) =>
                                        i === rIdx ? { ...r, [c.key]: e.target.value } : { ...r }
                                      );
                                      syncTableRows(copy);
                                    }}
                                  >
                                    <option value="">请选择</option>
                                    {(c.options || []).map((o) => (
                                      <option key={o} value={o}>
                                        {o}
                                      </option>
                                    ))}
                                  </select>
                                ) : (
                                  <input
                                    type={c.type === "number" || c.type === "money" ? "number" : c.type === "date" ? "date" : "text"}
                                    step={c.type === "money" ? "0.01" : "1"}
                                    className="oa-input"
                                    value={row[c.key] ?? ""}
                                    onChange={(e) => {
                                      const v =
                                        c.type === "number" || c.type === "money"
                                          ? e.target.value === ""
                                            ? ""
                                            : Number(e.target.value)
                                          : e.target.value;
                                      const copy = rows.map((r, i) => (i === rIdx ? { ...r, [c.key]: v } : { ...r }));
                                      syncTableRows(copy);
                                    }}
                                  />
                                )}
                              </td>
                            ))}
                            {editable && (
                              <td>
                                {rows.length > 1 && (
                                  <button
                                    type="button"
                                    className="oa-btn oa-btn-sm oa-btn-danger"
                                    onClick={() => syncTableRows(rows.filter((_, i) => i !== rIdx))}
                                  >
                                    <Trash2 size={13} />
                                  </button>
                                )}
                              </td>
                            )}
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                  {editable && (
                    <div style={{ padding: "8px 12px", background: "#F8FAFC" }}>
                      <button
                        type="button"
                        className="oa-btn oa-btn-sm"
                        onClick={() => syncTableRows([...rows, {}])}
                      >
                        <Plus size={14} /> 添加一行明细
                      </button>
                    </div>
                  )}
                </div>
              );
            })()}

            {/* 10. 成员选择器 */}
            {w.type === "member" && (() => {
              const uids: string[] = Array.isArray(val) ? val : val ? [String(val)] : [];
              return (
                <div style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center" }}>
                  {uids.map((u) => (
                    <span key={u} className="oa-tag oa-tag-RUNNING">
                      {memberMap.get(u)?.real_name || u}
                    </span>
                  ))}
                  {uids.length === 0 && !editable && <span style={{ color: "#8798AD" }}>-</span>}
                  {editable && (
                    <button
                      type="button"
                      className="oa-btn oa-btn-sm"
                      onClick={() => setMemberPickerField(w)}
                    >
                      <Users size={14} /> 选择成员
                    </button>
                  )}
                </div>
              );
            })()}

            {/* 11. 部门选择器 */}
            {w.type === "dept" && (() => {
              const dids: number[] = Array.isArray(val) ? val.map(Number) : val ? [Number(val)] : [];
              return (
                <div style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center" }}>
                  {dids.map((d) => (
                    <span key={d} className="oa-tag oa-tag-RUNNING">
                      {deptMap.get(d) || `部门#${d}`}
                    </span>
                  ))}
                  {dids.length === 0 && !editable && <span style={{ color: "#8798AD" }}>-</span>}
                  {editable && (
                    <button type="button" className="oa-btn oa-btn-sm" onClick={() => setDeptPickerField(w)}>
                      <Building2 size={14} /> 选择部门
                    </button>
                  )}
                </div>
              );
            })()}

            {/* 12. 关联前置审批单 */}
            {w.type === "related_instance" &&
              (editable ? (
                <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                  <Link2 size={16} color="#4A90E2" />
                  <select
                    className="oa-select"
                    value={val ?? ""}
                    onChange={(e) => setField(w.key, e.target.value)}
                  >
                    <option value="">不关联历史审批单</option>
                    {myApprovedInstances.map((inst) => (
                      <option key={inst.serial_no} value={`${inst.serial_no} | ${inst.title}`}>
                        [{inst.serial_no}] {inst.title} ({inst.submitted_at.slice(0, 10)})
                      </option>
                    ))}
                  </select>
                </div>
              ) : (
                <div style={{ padding: "8px 10px", background: "#F8FAFC", borderRadius: 7 }}>{val || "未关联"}</div>
              ))}

            {/* 13. 图片与文件上传 */}
            {(w.type === "image" || w.type === "file") && (() => {
              const items: AttachmentItem[] = Array.isArray(val) ? val : [];
              return (
                <div>
                  {editable && (
                    <label className="oa-btn oa-btn-sm" style={{ display: "inline-flex", marginBottom: 8 }}>
                      <Upload size={14} />
                      {uploadingKey === w.key
                        ? "上传中..."
                        : w.type === "image"
                        ? "上传图片"
                        : "上传文件附件"}
                      <input
                        type="file"
                        multiple
                        accept={w.type === "image" ? "image/*" : undefined}
                        style={{ display: "none" }}
                        onChange={(e) => handleUploadFiles(w, e.target.files)}
                      />
                    </label>
                  )}
                  <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
                    {items.map((att, idx) => (
                      <div
                        key={idx}
                        style={{
                          display: "inline-flex",
                          alignItems: "center",
                          gap: 8,
                          padding: "6px 10px",
                          borderRadius: 8,
                          border: "1px solid #DCE6F0",
                          background: "#F8FAFC",
                        }}
                      >
                        <Paperclip size={13} color="#4A90E2" />
                        <a
                          href={api.resolveFileUrl(att.url)}
                          target="_blank"
                          rel="noreferrer"
                          style={{ color: "#2563EB", textDecoration: "none", fontSize: 13 }}
                        >
                          {att.name}
                        </a>
                        {editable && (
                          <button
                            type="button"
                            onClick={() => setField(w.key, items.filter((_, i) => i !== idx))}
                            style={{ border: "none", background: "none", cursor: "pointer", color: "#EF4444" }}
                          >
                            ×
                          </button>
                        )}
                      </div>
                    ))}
                    {items.length === 0 && !editable && <span style={{ color: "#8798AD" }}>无附件</span>}
                  </div>
                </div>
              );
            })()}

            {/* 14. 手写电子签名 */}
            {w.type === "signature" && (
              <div>
                {val ? (
                  <div style={{ marginBottom: 8 }}>
                    <img
                      src={val}
                      alt="电子签名"
                      style={{ height: 72, border: "1px solid #DCE6F0", borderRadius: 8, background: "#fff" }}
                    />
                  </div>
                ) : (
                  !editable && <div style={{ color: "#8798AD" }}>未签署</div>
                )}
                {editable && (
                  <button type="button" className="oa-btn oa-btn-sm" onClick={() => setSigField(w)}>
                    <PenTool size={14} /> {val ? "重新签名" : "点击手写签名"}
                  </button>
                )}
              </div>
            )}
          </div>
        );
      })}

      {memberPickerField && (
        <MemberPickerModal
          title={`选择${memberPickerField.label}`}
          members={members}
          deptTree={deptTree}
          multiple={Boolean(memberPickerField.props?.multiple)}
          selectedUids={
            Array.isArray(value[memberPickerField.key])
              ? value[memberPickerField.key]
              : value[memberPickerField.key]
              ? [String(value[memberPickerField.key])]
              : []
          }
          onClose={() => setMemberPickerField(null)}
          onConfirm={(uids) => {
            setField(
              memberPickerField.key,
              memberPickerField.props?.multiple ? uids : uids[0] || ""
            );
            setMemberPickerField(null);
          }}
        />
      )}

      {deptPickerField && (
        <DeptPickerModal
          title={`选择${deptPickerField.label}`}
          deptTree={deptTree}
          multiple={Boolean(deptPickerField.props?.multiple)}
          selectedDeptIds={
            Array.isArray(value[deptPickerField.key])
              ? value[deptPickerField.key].map(Number)
              : value[deptPickerField.key]
              ? [Number(value[deptPickerField.key])]
              : []
          }
          onClose={() => setDeptPickerField(null)}
          onConfirm={(dids) => {
            setField(deptPickerField.key, deptPickerField.props?.multiple ? dids : dids[0] || 0);
            setDeptPickerField(null);
          }}
        />
      )}

      {sigField && (
        <SignaturePadModal
          title={`签署「${sigField.label}」`}
          onClose={() => setSigField(null)}
          onConfirm={(dataUrl) => {
            setField(sigField.key, dataUrl);
            setSigField(null);
          }}
        />
      )}
    </div>
  );
};
