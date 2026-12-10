export const roles: Record<string, string> = {
  admin: "Администратор",
  senior: "Старший инженер",
  engineer: "Инженер",
  technician: "Техник",
  lab: "Лаборант",
};
export const statuses: Record<string, string> = {
  new: "Новая",
  assigned: "Назначена",
  in_progress: "В работе",
  awaiting_review: "Ожидает контроля",
  rework: "На доработке",
  completed: "Выполнена",
  rejected: "Отклонена",
};
export const kinds: Record<string, string> = {
  emergency: "Аварийный ремонт",
  repair: "Ремонт / диагностика",
  maintenance: "Плановое ТО",
  routine: "Рутинная работа",
};
export type User = {
  id: string;
  username?: string;
  full_name: string;
  role: string;
  active: boolean;
  direction_ids: string[];
};
export type Direction = { id: string; name: string };
export type TaskEvent = {
  id: number;
  actor_id: string | null;
  action: string;
  details: Record<string, unknown>;
  created_at: string;
};
export type Task = {
  id: number;
  title: string;
  description: string;
  location: string;
  kind: string;
  status: string;
  direction_id: string;
  responsible_senior_id: string | null;
  assignee_id: string | null;
  reviewer_id: string | null;
  requires_review: boolean;
  report: string;
  updated_at: string;
  created_at: string;
  version: number;
  capabilities: { assign: boolean; transfer: boolean; transitions: string[] };
  events?: TaskEvent[];
  external_ticket?: ExternalTicket | null;
  external_ticket_id?: number | null;
  // Card: last close command and, for managers only, why closing is unavailable ("" = allowed).
  external_close?: { command: Command | null; blocker: string | null } | null;
  // List: status of the last close command of the linked ticket.
  external_close_status?: CommandStatus | null;
  asset_id?: number | null;
  asset?: { id: number; name: string; status: string } | null;
  due_at?: string | null;
  checklist?: {
    items: { text: string; required: boolean }[];
    results: { done: boolean; note: string }[];
    version: number;
    can_edit: boolean;
  } | null;
  // Card: emergency call chain and whether a manager may start a call now.
  calls?: DutyCall[];
  can_call?: boolean;
  // Card: messages of this task; recipients and issue only for managers (null otherwise).
  telegram?: {
    messages: Command[];
    recipients: { id: string; linked: boolean }[] | null;
    issue: string | null;
  };
};
export const messageStatuses: Record<CommandStatus, string> = {
  pending: "Ожидает отправки",
  sending: "Отправляется",
  unknown: "Доставка неизвестна",
  succeeded: "Telegram принял сообщение",
  failed: "Не отправлено",
  cancelled: "Отменено",
};
export type CommandStatus =
  "pending" | "sending" | "unknown" | "succeeded" | "failed" | "cancelled";
export type Command = {
  id: number;
  kind: "znuny_close" | "telegram_message";
  status: CommandStatus;
  task_id: number | null;
  external_ticket_id: number | null;
  recipient_id: string | null;
  attempts: number;
  next_attempt_at: string;
  last_error: string;
  created_by: string | null;
  created_at: string;
  updated_at: string;
  journal?: {
    id: number;
    started_at: string;
    finished_at: string | null;
    outcome: string;
    error: string;
  }[];
};
// Wording keeps the work status and the Znuny delivery state visibly separate.
export const closeStatuses: Record<CommandStatus, string> = {
  pending: "Закрытие в Znuny ожидается",
  sending: "Закрытие в Znuny выполняется",
  unknown: "Результат закрытия в Znuny неизвестен",
  succeeded: "Закрытие в Znuny подтверждено",
  failed: "Ошибка закрытия в Znuny",
  cancelled: "Закрытие в Znuny отменено",
};
export type Auth = { user: User; csrf: string };
export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
  ) {
    super(message);
  }
}
let csrf = "";
export function setCsrf(value: string) {
  csrf = value;
}
export async function api<T>(path: string, body?: unknown): Promise<T> {
  const response = await fetch(`/api${path}`, {
    method: body === undefined ? "GET" : "POST",
    credentials: "same-origin",
    cache: "no-store",
    headers:
      body === undefined
        ? {}
        : { "Content-Type": "application/json", "X-CSRF-Token": csrf },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (response.status === 204) return undefined as T;
  const data = await response
    .json()
    .catch(() => ({ detail: "Сервер недоступен. Повторите позже" }));
  if (!response.ok)
    throw new ApiError(
      typeof data.detail === "string"
        ? data.detail
        : "Проверьте заполнение полей",
      response.status,
    );
  return data;
}
export function date(value: string) {
  return new Intl.DateTimeFormat("ru-RU", {
    dateStyle: "short",
    timeStyle: "short",
    timeZone: "Asia/Qyzylorda",
  }).format(new Date(value));
}

export type ExternalTicket = {
  id: number;
  instance: string;
  external_id: string;
  number: string;
  title: string;
  description: string;
  description_truncated: boolean;
  queue: string;
  service: string;
  customer: string;
  state: string;
  state_type: string;
  source_created: string;
  source_changed: string;
  location: string;
  asset: string;
  synced_at: string;
  unavailable_since: string | null;
  unavailable_reason: string;
  agent_url?: string | null;
  reopened_at: string | null;
  task_id?: number | null;
  // Detail only: linked tasks and whether a (further) task can be created now.
  tasks?: { id: number; status: string; primary: boolean }[];
  can_dispatch?: boolean;
  route?: Route | null;
};
export type Route = {
  status: "ready" | "no_rule" | "ambiguous" | "senior_unavailable" | "not_open";
  reason: string;
  rule_id: number | null;
  direction_id: string | null;
  responsible_senior_id: string | null;
};
export type RoutingRule = {
  id: number;
  queue: string;
  service: string;
  direction_id: string;
  responsible_senior_id: string;
  active: boolean;
  version: number;
  updated_at: string;
};

export type DutyCall = {
  id: number;
  level: 0 | 1 | 2;
  user_id: string;
  status: "calling" | "accepted" | "expired" | "cancelled";
  deadline: string;
  accepted_at: string | null;
  created_at: string;
  can_accept: boolean;
  task_id?: number;
  title?: string;
};
export const callLevels = [
  "Основной дежурный",
  "Резервный дежурный",
  "Старший направления",
];
export const callStatuses: Record<DutyCall["status"], string> = {
  calling: "Ожидает принятия",
  accepted: "Вызов принят",
  expired: "Не принят вовремя",
  cancelled: "Отменён",
};

// Raw file upload (no multipart): metadata in the query, name in a header, CSRF like api().
export async function upload<T>(
  path: string,
  params: Record<string, string>,
  file: File,
): Promise<T> {
  const response = await fetch(`/api${path}?${new URLSearchParams(params)}`, {
    method: "POST",
    credentials: "same-origin",
    cache: "no-store",
    headers: {
      "X-CSRF-Token": csrf,
      "X-File-Name": encodeURIComponent(file.name),
      "Content-Type": "application/octet-stream",
    },
    body: file,
  });
  const data = await response
    .json()
    .catch(() => ({ detail: "Сервер недоступен. Повторите позже" }));
  if (!response.ok)
    throw new ApiError(
      typeof data.detail === "string" ? data.detail : "Проверьте файл",
      response.status,
    );
  return data;
}

export const assetKinds: Record<string, string> = {
  location: "Помещение",
  lab: "Лаборатория",
  system: "Система",
  equipment: "Оборудование",
};
export const documentCategories: Record<string, string> = {
  schematic: "Схема",
  instruction: "Инструкция",
  regulation: "Регламент",
  error_codes: "Коды ошибок",
  photo: "Фото",
  other: "Другое",
};
export type Asset = {
  id: number;
  name: string;
  kind: string;
  parent_id: number | null;
  parent_name: string | null;
  direction_id: string | null;
  inventory_number: string;
  location: string;
  responsible_id: string | null;
  description: string;
  status: "active" | "decommissioned";
  version: number;
  can_manage: boolean;
};
export type DocumentVersion = {
  id: number;
  number: number;
  filename: string;
  content_type: string;
  size: number;
  note: string;
  uploaded_by: string;
  uploaded_at: string;
};
export type DocumentItem = {
  id: number;
  title: string;
  category: string;
  asset_id: number | null;
  direction_id: string | null;
  scope_direction_id: string | null;
  archived: boolean;
  created_at: string;
  can_manage: boolean;
  latest: DocumentVersion | null;
  versions?: DocumentVersion[];
};

export type Plan = {
  id: number;
  title: string;
  asset_id: number;
  asset_name: string | null;
  direction_id: string;
  frequency: "daily" | "weekly" | "monthly";
  weekday: number | null;
  month_day: number | null;
  start_time: string;
  starts_on: string;
  due_hours: number;
  assignee_mode: "fixed" | "on_duty" | "senior";
  assignee_id: string | null;
  reviewer_id: string | null;
  responsible_senior_id: string;
  template_id: number | null;
  missed_policy: "latest" | "all";
  paused: boolean;
  last_period: string | null;
  next_at: string | null;
  schedule: string;
  version: number;
  can_manage: boolean;
  runs?: {
    id: number;
    period: string;
    status: "created" | "skipped";
    task_id: number | null;
    reason: string;
  }[];
};
export type ChecklistTemplate = {
  id: number;
  name: string;
  direction_id: string;
  version: number | null;
  items: { text: string; required: boolean }[];
  can_manage: boolean;
};
