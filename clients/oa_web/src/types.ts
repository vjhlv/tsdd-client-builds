export interface DeptNode {
  id: number;
  parent_id: number;
  ancestors: string;
  name: string;
  code: string;
  leader_uid: string;
  leader_name: string;
  im_group_no: string;
  sort_order: number;
  status: number;
  remark: string;
  member_count: number;
  children: DeptNode[];
}

export interface MemberDeptItem {
  dept_id: number;
  dept_name?: string;
  is_primary: number;
  is_leader: number;
}

export interface MemberProfile {
  uid: string;
  emp_no: string;
  real_name: string;
  mobile: string;
  email: string;
  avatar: string;
  job_title: string;
  rank_level: number;
  direct_leader_uid: string;
  direct_leader_name: string;
  employment_status: number; // 1:正式 2:试用 3:离职
  joined_date: string;
  hide_mobile: number;
  im_bound?: boolean;
  im_short_no?: string;
  im_status?: number; // 1:正常 0:已封禁 -1:未开通IM账号
  sex?: number; // 1:男 0:女
  primary_dept_id: number;
  primary_dept_name: string;
  depts: MemberDeptItem[];
  posts: { id: number; code: string; name: string }[];
  roles: { id: number; code: string; name: string; data_scope: number }[];
}

export interface PostItem {
  id: number;
  code: string;
  name: string;
  sort_order: number;
  status: number;
}

export interface RbacMenuNode {
  id: number;
  parent_id: number;
  name: string;
  perm_code: string;
  menu_type: "DIR" | "MENU" | "BTN";
  children: RbacMenuNode[];
}

export interface RbacRoleItem {
  id: number;
  code: string;
  name: string;
  data_scope: number;
  data_scope_label: string;
  custom_dept_ids: number[];
  perm_codes: string[];
  is_builtin: number;
  sort_order: number;
  status: number;
  remark: string;
  member_count: number;
  members: { uid: string; name: string }[];
}

export interface UserContextResponse {
  profile: MemberProfile;
  security: {
    is_super_admin: boolean;
    role_codes: string[];
    perm_codes: string[];
    best_data_scope: number;
    allow_all_data: boolean;
    accessible_dept_ids: number[];
  };
  badges: {
    pending_todo: number;
    unread_cc: number;
    my_running: number;
    my_returned: number;
    total_attention: number;
  };
}

export type WidgetType =
  | "text"
  | "textarea"
  | "number"
  | "money"
  | "radio"
  | "checkbox"
  | "select"
  | "date"
  | "date_range"
  | "table"
  | "member"
  | "dept"
  | "related_instance"
  | "image"
  | "file"
  | "notice"
  | "signature";

export interface TableColumnSchema {
  key: string;
  label: string;
  type: "text" | "number" | "money" | "date" | "select";
  options?: string[];
  required?: boolean;
  summary?: boolean;
}

export interface FormWidgetSchema {
  key: string;
  type: WidgetType;
  label: string;
  required?: boolean;
  props?: {
    placeholder?: string;
    options?: string[];
    unit?: "day" | "hour";
    showTime?: boolean;
    durationField?: string;
    min?: number;
    step?: number;
    showChineseUpper?: boolean;
    isConditionField?: boolean;
    multiple?: boolean;
    maxCount?: number;
    content?: string;
    filterTemplateCode?: string;
    summaryField?: string;
    rowMultiplyQty?: string;
    rowMultiplyPrice?: string;
    rowMultiplyTarget?: string;
    columns?: TableColumnSchema[];
  };
}

export interface ConditionRule {
  field: string;
  op: "==" | "!=" | ">" | ">=" | "<" | "<=" | "in" | "contains" | "not_empty";
  value: any;
}

export interface SimpleFlowNode {
  id: string;
  type: "START" | "APPROVAL" | "CC" | "EXCLUSIVE_BRANCH" | "PARALLEL_BRANCH" | "CONDITION" | "PARALLEL_PATH";
  name: string;
  priority?: number;
  props?: {
    initiatorScope?: { type: string; values?: any[] };
    assigneeType?:
      | "DEPT_LEADER"
      | "CONTINUOUS_LEADERS"
      | "USERS"
      | "ROLE"
      | "POST"
      | "INITIATOR_SELECT"
      | "INITIATOR_SELF"
      | "FORM_MEMBER"
      | "FORM_DEPT_LEADER";
    leaderLevel?: number;
    maxLevel?: number;
    stopRankLevel?: number;
    userIds?: string[];
    roleCodes?: string[];
    postCodes?: string[];
    formField?: string;
    multiMode?: "AND" | "OR" | "SEQ";
    emptyAction?: "TO_ADMIN" | "AUTO_PASS" | "TO_USERS";
    fallbackUserIds?: string[];
    sameAsInitiator?: "NORMAL" | "AUTO_PASS";
    allowInitiatorAdd?: boolean;
    selectMultiple?: boolean;
    formPerms?: Record<string, "READ" | "WRITE" | "HIDDEN">;
    isDefault?: boolean;
    groupsLogic?: "AND" | "OR";
    groups?: { logic: "AND" | "OR"; rules: ConditionRule[] }[];
  };
  conditionNodes?: SimpleFlowNode[];
  parallelNodes?: SimpleFlowNode[];
  childNode?: SimpleFlowNode | null;
}

export interface WfCategoryItem {
  id: number;
  code: string;
  name: string;
  icon: string;
  sort_order: number;
  template_count?: number;
}

export interface WfTemplateBrief {
  id: number;
  code: string;
  name: string;
  icon: string;
  color: string;
  category_id: number;
  category_name: string;
  description: string;
  latest_version: number;
  visible_scope: { type: string; values: any[] };
  settings: Record<string, any>;
  is_builtin: number;
  status: number;
  sort_order: number;
  updated_at: string;
}

export interface WfTemplateDetail extends WfTemplateBrief {
  current_version: number;
  summary_fields: string[];
  form_schema: FormWidgetSchema[];
  process_model: SimpleFlowNode;
  versions: { version: number; publish_note: string; created_by: string; created_at: string }[];
}

export interface PreviewNodeItem {
  node_id: string;
  node_type: "START" | "APPROVAL" | "CC";
  node_name: string;
  multi_mode: string;
  assignee_type: string;
  need_initiator_select: boolean;
  select_multiple?: boolean;
  resolution?: string;
  parallel_group?: string;
  assignees: { uid: string; name: string; job_title: string }[];
}

export interface WfInstanceBrief {
  id: number;
  serial_no: string;
  template_id: number;
  template_code: string;
  template_version: number;
  template_name: string;
  template_icon: string;
  template_color: string;
  title: string;
  initiator_uid: string;
  initiator_name: string;
  initiator_dept_id: number;
  initiator_dept_name: string;
  summary_items: { label: string; value: string }[];
  status: "RUNNING" | "RETURNED" | "APPROVED" | "REJECTED" | "CANCELED";
  status_label: string;
  current_node_names: string;
  current_assignee_names: string;
  cc_is_read?: number;
  submitted_at: string;
  finished_at: string;
}

export interface AttachmentItem {
  name: string;
  stored_name?: string;
  size?: number;
  url: string;
}

export interface WfInstanceFullDetail {
  instance: WfInstanceBrief & {
    form_data: Record<string, any>;
    applicant_selected: Record<string, string[]>;
  };
  template_settings: Record<string, any>;
  form_schema: FormWidgetSchema[];
  field_perms: Record<string, "READ" | "WRITE" | "HIDDEN">;
  my_pending_task_id: number;
  available_actions: string[];
  returnable_nodes: { node_id: string; node_name: string }[];
  tasks: {
    id: number;
    node_id: string;
    node_name: string;
    assignee_uid: string;
    assignee_name: string;
    task_type: string;
    multi_mode: string;
    status: string;
    comment: string;
    signature_data: string;
    attachments: AttachmentItem[];
    created_at: string;
    handled_at: string;
  }[];
  ccs: {
    id: number;
    node_name: string;
    cc_uid: string;
    cc_name: string;
    is_read: number;
    read_at: string;
  }[];
  timelines: {
    id: number;
    node_id: string;
    node_name: string;
    action: string;
    operator_uid: string;
    operator_name: string;
    target_names: string;
    comment: string;
    signature_data: string;
    attachments: AttachmentItem[];
    created_at: string;
  }[];
}
