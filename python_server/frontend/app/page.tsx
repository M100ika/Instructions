"use client";

import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
} from "react";
import * as Dialog from "@radix-ui/react-dialog";
import {
  ArrowRightLeft,
  BookOpen,
  Building2,
  CalendarClock,
  CheckCheck,
  ClipboardCheck,
  ChevronLeft,
  ChevronRight,
  ClipboardList,
  LogOut,
  Plus,
  RefreshCw,
  Search,
  Settings,
  ShieldCheck,
  UserCog,
  UserRound,
  Wrench,
  X,
} from "lucide-react";
import { AssetRegistry } from "@/components/asset-registry";
import { CallBanner } from "@/components/call-banner";
import { KnowledgeBase } from "@/components/knowledge-base";
import { MaintenanceBoard } from "@/components/maintenance-board";
import { TaskChecklist } from "@/components/task-checklist";
import { DutyBoard } from "@/components/duty-board";
import { DutyCalls } from "@/components/duty-calls";
import { ExternalClose } from "@/components/external-close";
import { ExternalInbox, ExternalSource } from "@/components/external-inbox";
import { IntegrationJournal } from "@/components/integration-journal";
import { RoutingRules } from "@/components/routing-rules";
import { TaskTelegram } from "@/components/task-telegram";
import { TelegramLink } from "@/components/telegram-link";
import { TelegramStatus } from "@/components/telegram-status";
import { PasswordChange } from "@/components/password-change";
import { UserEditor } from "@/components/user-editor";
import { Button } from "@/components/ui/button";
import {
  api,
  ApiError,
  callLevels,
  closeStatuses,
  date,
  kinds,
  roles,
  setCsrf,
  statuses,
  type Asset,
  type Auth,
  type Direction,
  type Task,
  type TaskEvent,
  type User,
} from "@/lib/api";

type Directory = { users: User[]; directions: Direction[] };
type Refresh = () => Promise<void>;
const message = (error: unknown) =>
  error instanceof Error ? error.message : "Не удалось выполнить запрос";
const person = (users: User[], id: string | null) =>
  users.find((u) => u.id === id)?.full_name ||
  (id ? "Сотрудник" : "Не назначен");
const group = (directions: Direction[], id: string) =>
  directions.find((d) => d.id === id)?.name || "Требует распределения";

function Brand() {
  return (
    <div className="brand">
      <span className="brand-icon">
        <Wrench size={22} />
      </span>
      <div>
        ИТС НУ
        <small style={{ display: "block", fontWeight: 400 }}>
          Рабочий кабинет
        </small>
      </div>
    </div>
  );
}
function Badge({ status }: { status: string }) {
  return <span className={`badge ${status}`}>{statuses[status]}</span>;
}

function Login({ onLogin }: { onLogin: (auth: Auth) => void }) {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setBusy(true);
    const data = new FormData(event.currentTarget);
    try {
      onLogin(
        await api<Auth>("/auth/login", {
          username: data.get("username"),
          password: data.get("password"),
        }),
      );
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <main className="login">
      <div className="login-card stack">
        <Brand />
        <div>
          <h1>Вход в кабинет</h1>
          <p className="muted">Задачи, назначения и контроль работ службы.</p>
        </div>
        <form onSubmit={submit} className="stack">
          <label>
            Логин
            <input
              name="username"
              autoComplete="username"
              required
              autoFocus
              maxLength={100}
            />
          </label>
          <label>
            Пароль
            <input
              name="password"
              type="password"
              autoComplete="current-password"
              required
              maxLength={256}
            />
          </label>
          {error && (
            <p className="error" role="alert">
              {error}
            </p>
          )}
          <Button disabled={busy}>{busy ? "Входим…" : "Войти"}</Button>
        </form>
        <small>
          Учётную запись создаёт администратор ИТС.
          <br />
          Для подачи обращения:{" "}
          <a href="mailto:engineeringdesk@nu.edu.kz">
            engineeringdesk@nu.edu.kz
          </a>
        </small>
      </div>
    </main>
  );
}

function ActionForm({
  children,
  label,
  submit,
  onDone,
  variant,
}: {
  children: ReactNode;
  label: string;
  submit: (data: FormData) => Promise<unknown>;
  onDone: Refresh;
  variant?: "default" | "outline" | "destructive";
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function run(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    setBusy(true);
    setError("");
    try {
      await submit(new FormData(form));
      form.reset();
      await onDone();
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <form onSubmit={run} className="stack">
      <fieldset
        disabled={busy}
        className="stack"
        style={{ border: 0, padding: 0, margin: 0 }}
      >
        {children}
        {error && (
          <p role="alert" className="error">
            {error}
          </p>
        )}
        <Button variant={variant} disabled={busy}>
          {busy ? "Сохраняем…" : label}
        </Button>
      </fieldset>
    </form>
  );
}

function PeopleOptions({ users }: { users: User[] }) {
  return (
    <>
      {users.map((u) => (
        <option key={u.id} value={u.id}>
          {u.full_name} · {roles[u.role]}
        </option>
      ))}
    </>
  );
}
function TransferForm({
  task,
  directory,
  onDone,
}: {
  task: Task;
  directory: Directory;
  onDone: Refresh;
}) {
  const [direction, setDirection] = useState("");
  const seniors = directory.users.filter(
    (u) =>
      u.active && u.role === "senior" && u.direction_ids.includes(direction),
  );
  return (
    <section className="section">
      <h3 className="row">
        <ArrowRightLeft size={18} />
        Передать старшему инженеру
      </h3>
      <ActionForm
        label="Передать заявку"
        variant="outline"
        onDone={onDone}
        submit={(data) =>
          api(`/tasks/${task.id}/transfer`, {
            version: task.version,
            direction_id: direction,
            responsible_senior_id: data.get("senior"),
            reason: data.get("reason"),
          })
        }
      >
        <div className="grid2">
          <label>
            Новое направление
            <select
              value={direction}
              onChange={(e) => setDirection(e.target.value)}
              required
            >
              <option value="">Выберите направление</option>
              {directory.directions.map((d) => (
                <option value={d.id} key={d.id}>
                  {d.name}
                </option>
              ))}
            </select>
          </label>
          <label>
            Принимающий старший
            <select key={direction} name="senior" required defaultValue="">
              <option value="">Выберите старшего</option>
              <PeopleOptions users={seniors} />
            </select>
          </label>
        </div>
        {direction && !seniors.length && (
          <p className="warning">
            В направлении нет активного старшего. Администратор должен добавить
            сотрудника.
          </p>
        )}
        <label>
          Причина передачи
          <textarea
            name="reason"
            required
            minLength={3}
            maxLength={2000}
            placeholder="Почему заявка относится к другому направлению?"
          />
        </label>
        <p className="warning">
          Заявка вернётся в статус «Новая». Текущие исполнитель и проверяющий
          будут сняты. Отчёт и история сохранятся.
        </p>
      </ActionForm>
    </section>
  );
}

function TaskActions({
  task,
  directory,
  onDone,
}: {
  task: Task;
  directory: Directory;
  onDone: Refresh;
}) {
  const members = directory.users.filter(
    (u) => u.active && u.direction_ids.includes(task.direction_id),
  );
  const [assignee, setAssignee] = useState(task.assignee_id || "");
  const [action, setAction] = useState(task.capabilities.transitions[0] || "");
  const needsReview =
    task.requires_review ||
    members.find((u) => u.id === assignee)?.role === "lab";
  return (
    <>
      {task.capabilities.transitions.length > 0 && (
        <section className="section">
          <h3>Действие по задаче</h3>
          <ActionForm
            label="Сохранить статус"
            onDone={onDone}
            submit={(data) =>
              api(`/tasks/${task.id}/status`, {
                version: task.version,
                status: action,
                note: data.get("note"),
              })
            }
          >
            <label>
              Перевести в статус
              <select
                value={action}
                onChange={(e) => setAction(e.target.value)}
                required
              >
                {task.capabilities.transitions.map((s) => (
                  <option key={s} value={s}>
                    {statuses[s]}
                  </option>
                ))}
              </select>
            </label>
            <label>
              {action === "awaiting_review" || action === "completed"
                ? "Отчёт / результат проверки"
                : "Комментарий / причина"}
              <textarea
                name="note"
                required={action !== "in_progress"}
                maxLength={10000}
              />
            </label>
          </ActionForm>
        </section>
      )}
      {task.capabilities.assign && (
        <section className="section">
          <h3>Назначение исполнителя</h3>
          <ActionForm
            label={
              task.assignee_id
                ? "Сохранить назначение"
                : "Назначить исполнителя"
            }
            onDone={onDone}
            submit={(data) =>
              api(`/tasks/${task.id}/assign`, {
                version: task.version,
                assignee_id: assignee,
                reviewer_id: data.get("reviewer") || null,
                reason: data.get("reason"),
              })
            }
          >
            <div className="grid2">
              <label>
                Исполнитель
                <select
                  value={assignee}
                  onChange={(e) => setAssignee(e.target.value)}
                  required
                >
                  <option value="">Выберите сотрудника</option>
                  <PeopleOptions
                    users={members.filter((u) => u.role !== "admin")}
                  />
                </select>
              </label>
              <label>
                Контролирующий инженер{needsReview ? " *" : ""}
                <select
                  name="reviewer"
                  key={assignee}
                  defaultValue={
                    task.reviewer_id === assignee ? "" : task.reviewer_id || ""
                  }
                  required={needsReview}
                >
                  <option value="">Без проверки</option>
                  <PeopleOptions
                    users={members.filter(
                      (u) =>
                        ["engineer", "senior"].includes(u.role) &&
                        u.id !== assignee,
                    )}
                  />
                </select>
              </label>
            </div>
            {needsReview && (
              <p className="notice">
                Работа требует контроля. Исполнитель не может проверить
                собственную работу.
              </p>
            )}
            <label>
              Причина переназначения
              <textarea
                name="reason"
                maxLength={2000}
                required={!["new", "assigned"].includes(task.status)}
              />
            </label>
            {!["new", "assigned"].includes(task.status) && (
              <p className="warning">
                Начатая работа вернётся в статус «Назначена». Предыдущий отчёт
                останется в истории.
              </p>
            )}
          </ActionForm>
        </section>
      )}
      {task.capabilities.transfer && (
        <TransferForm task={task} directory={directory} onDone={onDone} />
      )}
    </>
  );
}

// Events without a person: name the part of the system that produced them.
function systemActor(action: string) {
  if (action === "created") return "Автоматически по правилу маршрутизации";
  if (action.startsWith("maintenance_")) return "Планировщик ТО";
  if (action.startsWith("duty_call")) return "Система вызовов дежурных";
  return "Система интеграции";
}

function HistoryEntry({
  event,
  directory,
}: {
  event: TaskEvent;
  directory: Directory;
}) {
  const d = event.details;
  const before = (d.before || {}) as Record<string, string>;
  const titles: Record<string, string> = {
    created: "Задача создана",
    assigned: "Исполнитель назначен",
    transferred: "Передано старшему инженеру",
    status_changed: "Статус изменён",
    external_close_requested: "Запрошено закрытие обращения в Znuny",
    external_closed: "Znuny подтвердил закрытие обращения",
    external_command_failed: "Ошибка внешней команды",
    external_command_retry: "Внешняя команда поставлена повторно",
    external_command_cancelled: "Внешняя команда отменена",
    external_command_unknown: "Результат внешней команды неизвестен",
    telegram_requested: "Запрошена отправка в Telegram",
    external_reopened: "Обращение переоткрыто в Znuny",
    maintenance_created: "Создана по плану ТО",
    duty_call: "Вызван дежурный",
    duty_call_accepted: "Вызов принят",
    duty_call_expired: "Вызов не принят вовремя",
    duty_call_skipped: "Уровень вызова пропущен: некого вызвать",
    duty_call_nobody: "Вызывать больше некого",
    duty_call_cancelled: "Вызов отменён",
    external_closed_outside: "Обращение закрыто в Znuny",
    telegram_delivered: "Telegram принял сообщение",
  };
  return (
    <li>
      <strong>{titles[event.action] || event.action}</strong>
      <small>
        {date(event.created_at)} ·{" "}
        {event.actor_id
          ? person(directory.users, event.actor_id)
          : systemActor(event.action)}
      </small>
      {event.action === "created" && d.rule_id ? (
        <p>
          Правило: {String(d.rule_queue || "любая очередь")} /{" "}
          {String(d.rule_service || "любая услуга")} →{" "}
          {group(directory.directions, String(d.direction_id))}
        </p>
      ) : null}
      {event.action === "transferred" && (
        <p>
          {group(directory.directions, before.direction_id)} →{" "}
          {group(directory.directions, String(d.direction_id))}
          <br />
          Принимает: {person(directory.users, String(d.responsible_senior_id))}
        </p>
      )}
      {event.action === "assigned" && (
        <p>
          Исполнитель: {person(directory.users, String(d.assignee_id))}
          {d.reviewer_id ? (
            <>
              <br />
              Контроль: {person(directory.users, String(d.reviewer_id))}
            </>
          ) : null}
        </p>
      )}
      {d.work_finished === false ? (
        <p>Работа по обращению ещё не завершена.</p>
      ) : null}
      {d.reopened ? <p>Дополнительная задача после переоткрытия.</p> : null}
      {event.action === "maintenance_created" && d.note ? (
        <p>{String(d.note)}</p>
      ) : null}
      {event.action === "duty_call" ? (
        <p>
          {callLevels[Number(d.level)]}:{" "}
          {person(directory.users, String(d.user_id))}
        </p>
      ) : null}
      {event.action === "duty_call_accepted" && d.via === "telegram" ? (
        <p>Принят кнопкой в Telegram.</p>
      ) : null}
      {d.recipient_id ? (
        <p>Получатель: {person(directory.users, String(d.recipient_id))}</p>
      ) : null}
      {event.action === "status_changed" && (
        <p>
          {statuses[String(d.from)]} → {statuses[String(d.to)]}
        </p>
      )}
      {d.reason || d.note || d.error ? (
        <p className="prose">{String(d.reason || d.note || d.error)}</p>
      ) : null}
    </li>
  );
}

function Drawer({
  open,
  onClose,
  title,
  description,
  children,
}: {
  open: boolean;
  onClose: () => void;
  title: string;
  description: string;
  children: ReactNode;
}) {
  return (
    <Dialog.Root
      open={open}
      onOpenChange={(value) => {
        if (!value) onClose();
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay className="overlay" />
        <Dialog.Content className="dialog stack">
          <div>
            <Dialog.Title className="dialog-title">{title}</Dialog.Title>
            <Dialog.Description className="muted" style={{ marginTop: 8 }}>
              {description}
            </Dialog.Description>
          </div>
          <Dialog.Close asChild>
            <Button
              variant="ghost"
              className="dialog-close"
              aria-label="Закрыть карточку"
            >
              <X />
            </Button>
          </Dialog.Close>
          {children}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

function CreateTask({
  auth,
  directory,
  onDone,
}: {
  auth: Auth;
  directory: Directory;
  onDone: Refresh;
}) {
  const available = directory.directions.filter(
    (d) => auth.user.role === "admin" || auth.user.direction_ids.includes(d.id),
  );
  const [direction, setDirection] = useState(available[0]?.id || "");
  const [assets, setAssets] = useState<Asset[]>([]);
  useEffect(() => {
    // Active assets of the chosen direction and shared ones (no direction), as the API allows.
    if (!direction) return;
    api<{ items: Asset[] }>("/assets?limit=200")
      .then((data) =>
        setAssets(
          data.items.filter(
            (a) => a.direction_id === direction || a.direction_id === null,
          ),
        ),
      )
      .catch(() => setAssets([]));
  }, [direction]);
  return (
    <ActionForm
      label="Создать задачу"
      onDone={onDone}
      submit={(data) =>
        api("/tasks", {
          title: data.get("title"),
          description: data.get("description"),
          location: data.get("location"),
          kind: data.get("kind"),
          direction_id: direction,
          responsible_senior_id: data.get("senior") || null,
          requires_review: data.get("review") === "on",
          asset_id: data.get("asset") ? Number(data.get("asset")) : null,
        })
      }
    >
      <label>
        Тема
        <input name="title" required minLength={3} maxLength={250} />
      </label>
      <label>
        Описание
        <textarea name="description" maxLength={20000} />
      </label>
      <label>
        Объект из реестра
        <select name="asset" defaultValue="" key={direction}>
          <option value="">Не выбран</option>
          {assets.map((a) => (
            <option key={a.id} value={a.id}>
              {a.name}
              {a.inventory_number ? ` · ${a.inventory_number}` : ""}
            </option>
          ))}
        </select>
      </label>
      <div className="grid2">
        <label>
          Помещение / объект
          <input name="location" maxLength={200} />
        </label>
        <label>
          Тип работы
          <select name="kind" defaultValue="repair">
            {Object.entries(kinds).map(([v, l]) => (
              <option key={v} value={v}>
                {l}
              </option>
            ))}
          </select>
        </label>
      </div>
      <small>
        Аварийный ремонт сразу вызывает дежурного направления; без ответа вызов
        переходит резерву и старшему.
      </small>
      <label>
        Направление
        <select
          value={direction}
          onChange={(e) => setDirection(e.target.value)}
          required
        >
          <option value="">Выберите направление</option>
          {available.map((d) => (
            <option key={d.id} value={d.id}>
              {d.name}
            </option>
          ))}
        </select>
      </label>
      <label>
        Ответственный старший
        <select name="senior" key={direction} defaultValue="">
          <option value="">Назначить позже</option>
          <PeopleOptions
            users={directory.users.filter(
              (u) =>
                u.active &&
                u.role === "senior" &&
                u.direction_ids.includes(direction),
            )}
          />
        </select>
      </label>
      <label>
        <input name="review" type="checkbox" />
        Обязательная проверка результата
      </label>
      <p className="notice">
        Создаётся внутренняя задача. Для обращения Znuny создайте задачу из
        вкладки «Входящие Znuny».
      </p>
    </ActionForm>
  );
}

function Administration({
  directory,
  auth,
  refresh,
}: {
  directory: Directory;
  auth: Auth;
  refresh: Refresh;
}) {
  const [success, setSuccess] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [editing, setEditing] = useState<User | null>(null);
  const done = async () => {
    await refresh();
    setSuccess("Изменения сохранены");
  };
  async function toggle(user: User) {
    setError("");
    setSuccess("");
    setBusy(true);
    try {
      await api(`/users/${user.id}/active`, { active: !user.active });
      await done();
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <div className="stack">
      {success && (
        <p className="success" role="status">
          {success}
        </p>
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <div className="admin-grid">
        <section className="panel padded stack">
          <h2>Новый сотрудник</h2>
          <ActionForm
            label="Создать учётную запись"
            onDone={done}
            submit={(data) =>
              api("/users", {
                full_name: data.get("full_name"),
                username: data.get("username"),
                password: data.get("password"),
                role: data.get("role"),
                direction_ids: data.getAll("directions"),
              })
            }
          >
            <label>
              ФИО
              <input
                name="full_name"
                required
                minLength={2}
                maxLength={150}
                autoComplete="off"
              />
            </label>
            <div className="grid2">
              <label>
                Логин
                <input
                  name="username"
                  required
                  minLength={3}
                  maxLength={100}
                  pattern="[a-zA-Z0-9_.@\-]+"
                  autoComplete="off"
                />
              </label>
              <label>
                Роль
                <select name="role" defaultValue="engineer">
                  {Object.entries(roles).map(([v, l]) => (
                    <option key={v} value={v}>
                      {l}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            <label>
              Начальный пароль
              <input
                name="password"
                type="password"
                required
                minLength={12}
                maxLength={256}
                autoComplete="new-password"
              />
            </label>
            <div className="stack">
              <strong>Направления</strong>
              <div className="checks">
                {directory.directions.map((d) => (
                  <label key={d.id}>
                    <input type="checkbox" name="directions" value={d.id} />
                    {d.name}
                  </label>
                ))}
              </div>
              <small>
                Для всех ролей, кроме администратора, выберите минимум одно.
              </small>
            </div>
          </ActionForm>
        </section>
        <section className="panel padded stack" style={{ alignSelf: "start" }}>
          <h2>Направления</h2>
          <div className="checks">
            {directory.directions.map((d) => (
              <span className="badge" key={d.id}>
                {d.name}
              </span>
            ))}
          </div>
          <ActionForm
            label="Добавить направление"
            onDone={done}
            submit={(data) => api("/directions", { name: data.get("name") })}
          >
            <label>
              Название направления
              <input
                name="name"
                required
                minLength={2}
                maxLength={120}
                placeholder="Например, АСУ"
              />
            </label>
          </ActionForm>
        </section>
      </div>
      <section className="panel">
        <div className="padded">
          <h2>Сотрудники</h2>
          <p className="muted">
            Отключение учётной записи сразу отзывает её сессии.
          </p>
        </div>
        <div className="table-scroll">
          <table>
            <thead>
              <tr>
                <th>Сотрудник</th>
                <th>Роль / направления</th>
                <th>Доступ</th>
              </tr>
            </thead>
            <tbody>
              {directory.users.map((u) => (
                <tr key={u.id}>
                  <td>
                    <strong>{u.full_name}</strong>
                    <br />
                    <small>{u.username}</small>
                  </td>
                  <td>
                    {roles[u.role]}
                    <br />
                    <small>
                      {u.direction_ids
                        .map((id) => group(directory.directions, id))
                        .join(", ") || "Вся система"}
                    </small>
                  </td>
                  <td>
                    <div className="row">
                      <Button
                        variant="outline"
                        disabled={busy}
                        onClick={() => setEditing(u)}
                        aria-label={`Изменить: ${u.full_name}`}
                      >
                        Изменить
                      </Button>
                      <Button
                        disabled={busy || u.id === auth.user.id}
                        variant={u.active ? "outline" : "default"}
                        onClick={() => toggle(u)}
                      >
                        {u.active ? "Отключить" : "Включить"}
                      </Button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
      <RoutingRules users={directory.users} directions={directory.directions} />
      {editing && (
        <UserEditor
          user={editing}
          directions={directory.directions}
          self={editing.id === auth.user.id}
          onClose={() => setEditing(null)}
          onSaved={async (text) => {
            setEditing(null);
            setError("");
            await refresh();
            setSuccess(text);
          }}
        />
      )}
      <TelegramStatus />
      <IntegrationJournal />
    </div>
  );
}

export default function Page() {
  const [auth, setAuth] = useState<Auth | null>(null);
  const [starting, setStarting] = useState(true);
  const [directory, setDirectory] = useState<Directory>({
    users: [],
    directions: [],
  });
  const [view, setView] = useState("tasks");
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState("");
  const [direction, setDirection] = useState("");
  const [page, setPage] = useState(1);
  const [list, setList] = useState<{ items: Task[]; total: number } | null>(
    null,
  );
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [selected, setSelected] = useState<Task | null>(null);
  const [create, setCreate] = useState(false);
  const [updated, setUpdated] = useState("");
  const serial = useRef(0);
  const authRef = useRef<Auth | null>(null);
  const acceptAuth = useCallback((value: Auth | null) => {
    authRef.current = value;
    setCsrf(value?.csrf || "");
    setAuth(value);
    if (!value) {
      serial.current++;
      setList(null);
      setSelected(null);
      setCreate(false);
      setDirectory({ users: [], directions: [] });
      setView("tasks");
    }
  }, []);
  const fail = useCallback(
    (e: unknown) => {
      if (e instanceof ApiError && e.status === 401) acceptAuth(null);
      else setError(message(e));
    },
    [acceptAuth],
  );
  useEffect(() => {
    api<Auth>("/auth/me")
      .then(acceptAuth)
      .catch(fail)
      .finally(() => setStarting(false));
  }, [acceptAuth, fail]);
  useEffect(() => {
    const timer = setTimeout(() => {
      setQuery(q);
      setPage(1);
    }, 250);
    return () => clearTimeout(timer);
  }, [q]);
  const loadDirectory = useCallback(async () => {
    const identity = authRef.current;
    const [users, directions] = await Promise.all([
      api<User[]>("/users"),
      api<Direction[]>("/directions"),
    ]);
    if (authRef.current === identity) setDirectory({ users, directions });
  }, []);
  const refresh = useCallback(async () => {
    if (!authRef.current) return;
    const request = ++serial.current;
    setLoading(true);
    const params = new URLSearchParams({
      q: query,
      page: String(page),
      limit: "25",
    });
    if (status) params.set("status", status);
    if (direction) params.set("direction_id", direction);
    if (view === "mine") params.set("mine", "true");
    if (view === "review") params.set("review", "true");
    try {
      const [data] = await Promise.all([
        api<{ items: Task[]; total: number }>(`/tasks?${params}`),
        loadDirectory(),
      ]);
      if (request === serial.current) {
        setList(data);
        setError("");
        setUpdated(new Date().toISOString());
      }
    } catch (e) {
      if (request === serial.current) {
        setList(null);
        fail(e);
      }
    } finally {
      if (request === serial.current) setLoading(false);
    }
  }, [query, page, status, direction, view, loadDirectory, fail]);
  const latestRefresh = useRef(refresh);
  useEffect(() => {
    latestRefresh.current = refresh;
  }, [refresh]);
  useEffect(() => {
    if (!auth) return;
    setList(null);
    void refresh();
    const timer = setInterval(() => {
      if (document.visibilityState === "visible") void refresh();
    }, 30000);
    return () => {
      clearInterval(timer);
      serial.current++;
    };
  }, [auth, refresh]);
  useEffect(() => {
    // Links from Telegram messages: /?task=<id>, opened once after sign-in. The API checks access.
    if (!auth) return;
    const params = new URLSearchParams(window.location.search);
    const id = Number(params.get("task"));
    if (!Number.isInteger(id) || id <= 0) return;
    params.delete("task");
    const rest = params.toString();
    window.history.replaceState(
      null,
      "",
      window.location.pathname + (rest ? `?${rest}` : ""),
    );
    api<Task>(`/tasks/${id}`).then(setSelected).catch(fail);
  }, [auth, fail]);
  async function openTask(id: number) {
    try {
      setSelected(await api<Task>(`/tasks/${id}`));
      setError("");
    } catch (e) {
      fail(e);
    }
  }
  async function afterAction() {
    if (selected) {
      try {
        setSelected(await api<Task>(`/tasks/${selected.id}`));
      } catch (e) {
        if (e instanceof ApiError && e.status === 404) setSelected(null);
        else throw e;
      }
    }
    // The action may outlive a filter change made meanwhile: reload with the current filters.
    await latestRefresh.current();
  }
  async function logout() {
    try {
      await api("/auth/logout", {});
      acceptAuth(null);
    } catch (e) {
      fail(e);
    }
  }
  function navigate(next: string) {
    setView(next);
    setPage(1);
    setStatus("");
    setDirection("");
    setQ("");
  }
  if (starting) return <main className="busy">Проверяем вход…</main>;
  if (!auth)
    return (
      <Login
        onLogin={(value) => {
          setError("");
          acceptAuth(value);
        }}
      />
    );
  const management = ["admin", "senior"].includes(auth.user.role);
  const nav = [
    {
      id: "tasks",
      label: management ? "Все заявки" : "Доступные задачи",
      icon: ClipboardList,
    },
    ...(management
      ? [{ id: "incoming", label: "Входящие Znuny", icon: ClipboardList }]
      : []),
    { id: "mine", label: "Мои задачи", icon: UserRound },
    { id: "review", label: "Контроль работ", icon: CheckCheck },
    { id: "duty", label: "Дежурства", icon: CalendarClock },
    { id: "maintenance", label: "Плановое ТО", icon: ClipboardCheck },
    { id: "assets", label: "Объекты", icon: Building2 },
    { id: "knowledge", label: "База знаний", icon: BookOpen },
    { id: "profile", label: "Профиль", icon: UserCog },
    ...(auth.user.role === "admin"
      ? [{ id: "admin", label: "Администрирование", icon: Settings }]
      : []),
  ];
  const pages = Math.max(1, Math.ceil((list?.total || 0) / 25));
  return (
    <div className="shell">
      <aside className="sidebar">
        <Brand />
        <nav aria-label="Основная навигация">
          {nav.map((n) => (
            <button
              key={n.id}
              className={`nav-button ${view === n.id ? "active" : ""}`}
              onClick={() => navigate(n.id)}
              aria-current={view === n.id ? "page" : undefined}
            >
              <n.icon />
              {n.label}
            </button>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <div className="notice">
            <ShieldCheck size={18} />
            <p>Внутренний ресурс ИТС</p>
            <small>Доступ определяется вашей ролью и назначениями.</small>
          </div>
          <small>
            Назарбаев Университет
            <br />
            Инженерно-техническая служба
          </small>
        </div>
      </aside>
      <div className="workspace">
        <header className="topbar">
          <span className="eyebrow desktop-only">
            Инженерно-техническая служба
          </span>
          <div className="row">
            <span className="avatar" aria-hidden="true">
              {auth.user.full_name.slice(0, 1)}
            </span>
            <div>
              <strong>{auth.user.full_name}</strong>
              <small style={{ display: "block" }}>
                {roles[auth.user.role]}
              </small>
            </div>
            <Button variant="ghost" onClick={logout} aria-label="Выйти">
              <LogOut />
            </Button>
          </div>
        </header>
        <main className="content">
          <CallBanner openTask={openTask} onChange={refresh} />
          <div className="title-block">
            <div>
              <h1>{nav.find((n) => n.id === view)?.label}</h1>
              <p>
                {view === "admin"
                  ? "Сотрудники, направления, доступ и маршрутизация Znuny"
                  : view === "incoming"
                    ? "Обращения из Znuny · выберите ответственное направление"
                    : view === "profile"
                      ? "Пароль и личные уведомления"
                      : view === "duty"
                        ? "График смен, текущий дежурный и передача смен"
                        : view === "maintenance"
                          ? "Планы, чек-листы и история плановых работ"
                          : view === "assets"
                            ? "Помещения, лаборатории, системы и оборудование"
                            : view === "knowledge"
                              ? "Документы службы с версиями"
                              : management && view === "tasks"
                                ? "Общая очередь службы · назначайте и передавайте задачи"
                                : "Работы, требующие вашего участия"}
              </p>
            </div>
            {management &&
              ![
                "admin",
                "incoming",
                "profile",
                "duty",
                "assets",
                "knowledge",
                "maintenance",
              ].includes(view) && (
                <Button onClick={() => setCreate(true)}>
                  <Plus />
                  Новая задача
                </Button>
              )}
          </div>
          {error && (
            <p role="alert" className="error">
              {error} <button onClick={refresh}>Повторить</button>
            </p>
          )}
          {view === "incoming" ? (
            <ExternalInbox
              user={auth.user}
              users={directory.users}
              directions={directory.directions}
              openTask={openTask}
              onAuthError={fail}
            />
          ) : view === "maintenance" ? (
            <MaintenanceBoard
              user={auth.user}
              users={directory.users}
              directions={directory.directions}
              openTask={openTask}
            />
          ) : view === "assets" ? (
            <AssetRegistry
              user={auth.user}
              users={directory.users}
              directions={directory.directions}
              openTask={openTask}
            />
          ) : view === "knowledge" ? (
            <KnowledgeBase user={auth.user} directions={directory.directions} />
          ) : view === "duty" ? (
            <DutyBoard user={auth.user} />
          ) : view === "profile" ? (
            <div className="stack">
              <PasswordChange />
              <TelegramLink />
            </div>
          ) : view === "admin" ? (
            <Administration
              directory={directory}
              auth={auth}
              refresh={loadDirectory}
            />
          ) : (
            <>
              <div className="notice">
                Здесь отображаются внутренние рабочие задачи. Состояние
                обращения Znuny и доставка Telegram учитываются отдельно от
                статуса задачи.
              </div>
              <section className="panel" aria-label="Список задач">
                <div className="filters">
                  <label className="search">
                    <span className="sr-only">Поиск задач</span>
                    <Search />
                    <input
                      value={q}
                      onChange={(e) => setQ(e.target.value)}
                      placeholder="Поиск по теме или помещению"
                    />
                  </label>
                  <label>
                    <span className="sr-only">Статус</span>
                    <select
                      value={status}
                      onChange={(e) => {
                        setStatus(e.target.value);
                        setPage(1);
                      }}
                    >
                      <option value="">Все статусы</option>
                      {Object.entries(statuses).map(([v, l]) => (
                        <option value={v} key={v}>
                          {l}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label>
                    <span className="sr-only">Направление</span>
                    <select
                      value={direction}
                      onChange={(e) => {
                        setDirection(e.target.value);
                        setPage(1);
                      }}
                    >
                      <option value="">Все направления</option>
                      {directory.directions.map((d) => (
                        <option key={d.id} value={d.id}>
                          {d.name}
                        </option>
                      ))}
                    </select>
                  </label>
                </div>
                <div className="list-meta">
                  <span aria-live="polite">
                    {loading
                      ? "Обновляем…"
                      : list
                        ? `Найдено: ${list.total}`
                        : "Данные недоступны"}
                  </span>
                  <div className="row">
                    <span className="desktop-only">
                      {updated && `Обновлено ${date(updated)} · UTC+5`}
                    </span>
                    <Button
                      variant="ghost"
                      onClick={refresh}
                      disabled={loading}
                      aria-label="Обновить список"
                    >
                      <RefreshCw size={16} />
                    </Button>
                  </div>
                </div>
                {list && list.items.length > 0 ? (
                  <div className="table-scroll">
                    <table>
                      <thead>
                        <tr>
                          <th>Задача</th>
                          <th>Статус</th>
                          <th className="desktop-only">Направление</th>
                          <th className="desktop-only">Исполнитель</th>
                        </tr>
                      </thead>
                      <tbody>
                        {list.items.map((t) => (
                          <tr key={t.id}>
                            <td>
                              <div className="task-id">
                                № {t.id} ·{" "}
                                <span
                                  className={
                                    t.kind === "emergency" ? "emergency" : ""
                                  }
                                >
                                  {kinds[t.kind]}
                                </span>
                              </div>
                              <button
                                className="task-link"
                                onClick={() => openTask(t.id)}
                              >
                                {t.title}
                              </button>
                              <small>
                                {t.location || "Помещение не указано"}
                              </small>
                            </td>
                            <td>
                              <Badge status={t.status} />
                              {t.due_at &&
                                !["completed", "rejected"].includes(
                                  t.status,
                                ) && (
                                  <small
                                    style={{ display: "block" }}
                                    className={
                                      new Date(t.due_at) < new Date()
                                        ? "overdue"
                                        : undefined
                                    }
                                  >
                                    срок {date(t.due_at)}
                                  </small>
                                )}
                              {t.external_close_status && (
                                <small style={{ display: "block" }}>
                                  {closeStatuses[t.external_close_status]}
                                </small>
                              )}
                            </td>
                            <td className="desktop-only">
                              {group(directory.directions, t.direction_id)}
                              <br />
                              <small>
                                {person(
                                  directory.users,
                                  t.responsible_senior_id,
                                )}
                              </small>
                            </td>
                            <td className="desktop-only">
                              {person(directory.users, t.assignee_id)}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : (
                  <div className="empty">
                    <ClipboardList />
                    <h3>
                      {loading
                        ? "Загружаем задачи"
                        : list
                          ? "Задач пока нет"
                          : "Не удалось загрузить задачи"}
                    </h3>
                    <p className="muted">
                      {list
                        ? "Измените фильтры или дождитесь нового назначения."
                        : "Проверьте соединение и обновите список."}
                    </p>
                  </div>
                )}
                <div className="pagination">
                  <small>
                    Страница {page} из {pages}
                  </small>
                  <div className="row">
                    <Button
                      variant="outline"
                      disabled={page === 1 || loading}
                      onClick={() => setPage((p) => p - 1)}
                      aria-label="Предыдущая страница"
                    >
                      <ChevronLeft />
                    </Button>
                    <Button
                      variant="outline"
                      disabled={page >= pages || loading}
                      onClick={() => setPage((p) => p + 1)}
                      aria-label="Следующая страница"
                    >
                      <ChevronRight />
                    </Button>
                  </div>
                </div>
              </section>
            </>
          )}
          <Drawer
            open={create}
            onClose={() => setCreate(false)}
            title="Новая внутренняя задача"
            description="Опишите работу и выберите ответственное направление."
          >
            <CreateTask
              auth={auth}
              directory={directory}
              onDone={async () => {
                setCreate(false);
                await refresh();
              }}
            />
          </Drawer>
          <Drawer
            open={!!selected}
            onClose={() => setSelected(null)}
            title={selected ? selected.title : "Задача"}
            description={
              selected
                ? `Задача № ${selected.id} · версия ${selected.version}`
                : ""
            }
          >
            {selected && (
              <>
                <div className="row spread">
                  <Badge status={selected.status} />
                  <Button variant="ghost" onClick={() => openTask(selected.id)}>
                    <RefreshCw />
                    Обновить карточку
                  </Button>
                </div>
                <dl className="details">
                  <div>
                    <dt>Направление</dt>
                    <dd>
                      {group(directory.directions, selected.direction_id)}
                    </dd>
                  </div>
                  <div>
                    <dt>Ответственный старший</dt>
                    <dd>
                      {person(directory.users, selected.responsible_senior_id)}
                    </dd>
                  </div>
                  <div>
                    <dt>Исполнитель</dt>
                    <dd>{person(directory.users, selected.assignee_id)}</dd>
                  </div>
                  <div>
                    <dt>Контроль</dt>
                    <dd>{person(directory.users, selected.reviewer_id)}</dd>
                  </div>
                  <div>
                    <dt>Помещение / объект</dt>
                    <dd>{selected.location || "Не указано"}</dd>
                  </div>
                  <div>
                    <dt>Тип работы</dt>
                    <dd>{kinds[selected.kind]}</dd>
                  </div>
                  {selected.due_at && (
                    <div>
                      <dt>Срок</dt>
                      <dd
                        className={
                          new Date(selected.due_at) < new Date() &&
                          !["completed", "rejected"].includes(selected.status)
                            ? "overdue"
                            : undefined
                        }
                      >
                        {date(selected.due_at)}
                      </dd>
                    </div>
                  )}
                  {selected.asset && (
                    <div>
                      <dt>Объект из реестра</dt>
                      <dd>
                        {selected.asset.name}
                        {selected.asset.status === "decommissioned" &&
                          " (списан)"}
                      </dd>
                    </div>
                  )}
                </dl>
                <section className="stack">
                  <h3>Описание</h3>
                  <p className="prose">
                    {selected.description || "Описание не добавлено"}
                  </p>
                </section>
                {selected.external_ticket && (
                  <ExternalSource ticket={selected.external_ticket} />
                )}
                <TaskChecklist
                  key={`checklist-${selected.id}-${selected.checklist?.version}`}
                  task={selected}
                  onDone={afterAction}
                />
                <DutyCalls
                  task={selected}
                  name={(id) => person(directory.users, id)}
                  onDone={afterAction}
                />
                <ExternalClose task={selected} onDone={afterAction} />
                <TaskTelegram
                  task={selected}
                  name={(id) => person(directory.users, id)}
                  onDone={afterAction}
                />
                {selected.report && (
                  <section className="section">
                    <h3>Последний отчёт исполнителя</h3>
                    <p className="prose">{selected.report}</p>
                  </section>
                )}
                <TaskActions
                  key={`${selected.id}-${selected.version}`}
                  task={selected}
                  directory={directory}
                  onDone={afterAction}
                />
                <section className="section">
                  <h3>История изменений</h3>
                  <ol className="history">
                    {selected.events?.map((e) => (
                      <HistoryEntry
                        key={e.id}
                        event={e}
                        directory={directory}
                      />
                    ))}
                  </ol>
                </section>
              </>
            )}
          </Drawer>
        </main>
      </div>
    </div>
  );
}
