"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { ChevronLeft, ChevronRight, RefreshCw } from "lucide-react";
import { Button } from "@/components/ui/button";
import { api, ApiError, type User } from "@/lib/api";

type Shift = {
  id: number;
  direction_id: string;
  user_id: string;
  kind: "primary" | "backup";
  starts_at: string;
  ends_at: string;
  status: string;
  checked_in_at: string | null;
  note: string;
  version: number;
  running: boolean;
  capabilities: {
    cancel: boolean;
    force: boolean;
    handover: boolean;
    check_in: boolean;
  };
};
type DirectionDuty = {
  id: string;
  name: string;
  can_manage: boolean;
  members: { id: string; role: string }[];
  now: { primary: Shift | null; backup: Shift | null };
  gaps: { starts_at: string; ends_at: string }[];
  shifts: Shift[];
};
type Handover = {
  id: number;
  shift_id: number;
  direction_id: string;
  from_user_id: string;
  to_user_id: string;
  requested_by: string;
  at: string;
  reason: string;
  can_accept: boolean;
};
type Overview = {
  timezone: string;
  people: Record<string, string>;
  directions: DirectionDuty[];
  handovers: Handover[];
};
type DutyEvent = {
  id: number;
  actor_id: string | null;
  action: string;
  details: Record<string, unknown>;
  created_at: string;
};

const ZONE = "Asia/Qyzylorda";
const KINDS = { primary: "Основная", backup: "Резерв" };
const ACTIONS: Record<string, string> = {
  shift_created: "Смена добавлена",
  shift_cancelled: "Смена отменена",
  shift_ended_early: "Смена завершена досрочно",
  shift_forced: "Дежурный заменён старшим",
  handover_requested: "Запрошена передача смены",
  handover_accepted: "Передача принята",
  handover_declined: "Передача отклонена",
  handover_cancelled: "Передача отменена",
  checked_in: "Отметка «На смене»",
};
const errorText = (e: unknown) =>
  e instanceof Error ? e.message : "Сервер недоступен";

function today(zone: string) {
  // en-CA formats as YYYY-MM-DD.
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: zone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date());
}
function shiftDay(day: string, days: number) {
  const value = new Date(`${day}T00:00:00Z`);
  value.setUTCDate(value.getUTCDate() + days);
  return value.toISOString().slice(0, 10);
}

export function DutyBoard({ user }: { user: User }) {
  const [start, setStart] = useState(() => today(ZONE));
  const [data, setData] = useState<Overview | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [direction, setDirection] = useState("");
  const [handing, setHanding] = useState<Shift | null>(null);
  const [history, setHistory] = useState<Record<string, DutyEvent[]>>({});
  const load = useCallback(async () => {
    try {
      setData(await api<Overview>(`/duty?start=${start}&days=7`));
      setError("");
    } catch (e) {
      setError(errorText(e));
    }
  }, [start]);
  useEffect(() => {
    void load();
    const timer = setInterval(() => {
      if (document.visibilityState === "visible") void load();
    }, 60000);
    return () => clearInterval(timer);
  }, [load]);
  const zone = data?.timezone || ZONE;
  const time = (value: string) =>
    new Intl.DateTimeFormat("ru-RU", {
      timeZone: zone,
      weekday: "short",
      day: "2-digit",
      month: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
    }).format(new Date(value));
  const name = (id: string | null) => (id && data?.people[id]) || "Сотрудник";
  async function act(
    path: string,
    body: unknown,
    message: string,
    saved?: () => void,
  ) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await api(path, body);
      // Clear the form right away, before the reload: nothing typed afterwards is lost.
      saved?.();
      setHanding(null);
      await load();
      setNotice(message);
      return true;
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) await load();
      setError(errorText(e));
      return false;
    } finally {
      setBusy(false);
    }
  }
  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const values = new FormData(form);
    await act(
      "/duty/shifts",
      {
        direction_id: direction,
        user_id: values.get("user"),
        kind: values.get("kind"),
        starts_local: values.get("starts"),
        ends_local: values.get("ends"),
        note: values.get("note"),
      },
      "Смена добавлена",
      () => form.reset(),
    );
  }
  async function handover(form: HTMLFormElement, force: boolean) {
    if (!handing) return;
    const values = new FormData(form);
    const body = {
      to_user_id: values.get("to_user"),
      reason: values.get("reason"),
    };
    await act(
      `/duty/shifts/${handing.id}/${force ? "force" : "handover"}`,
      body,
      force
        ? "Дежурный заменён"
        : "Запрос отправлен. До принятия смену несёт прежний дежурный",
    );
  }
  async function cancel(shift: Shift) {
    const reason = shift.running
      ? window.prompt("Причина досрочного завершения смены")
      : "";
    if (reason === null) return;
    await act(
      `/duty/shifts/${shift.id}/cancel`,
      { version: shift.version, reason },
      shift.running ? "Смена завершена" : "Смена отменена",
    );
  }
  async function loadHistory(id: string) {
    try {
      const rows = await api<DutyEvent[]>(`/duty/events?direction_id=${id}`);
      setHistory((h) => ({ ...h, [id]: rows }));
    } catch (e) {
      setError(errorText(e));
    }
  }
  const manageable = data?.directions.filter((d) => d.can_manage) || [];
  const selected = manageable.find((d) => d.id === direction);
  const shown =
    data?.directions.filter(
      (d) => !direction || d.id === direction || !manageable.length,
    ) || [];
  return (
    <div className="stack">
      {notice && (
        <p className="success" role="status">
          {notice}
        </p>
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
      <section className="panel padded stack" aria-labelledby="duty-now">
        <div className="row spread">
          <h2 id="duty-now">Сейчас на смене</h2>
          <Button variant="outline" onClick={() => void load()}>
            <RefreshCw />
            Обновить
          </Button>
        </div>
        {!data ? (
          <p className="muted">Загружаем график…</p>
        ) : !data.directions.length ? (
          <p className="muted">Нет доступных направлений.</p>
        ) : (
          <div className="duty-now">
            {data.directions.map((d) => (
              <div key={d.id} className="duty-card">
                <strong>{d.name}</strong>
                {(["primary", "backup"] as const).map((kind) => {
                  const current = d.now[kind];
                  return (
                    <p key={kind}>
                      <small>{KINDS[kind]}: </small>
                      {current ? (
                        <>
                          {name(current.user_id)}{" "}
                          <span className="badge">
                            {current.checked_in_at
                              ? "На смене"
                              : "Не отметился"}
                          </span>
                          <br />
                          <small>до {time(current.ends_at)}</small>
                        </>
                      ) : kind === "primary" ? (
                        <span className="warning-text">Нет дежурного</span>
                      ) : (
                        <small>не назначен</small>
                      )}
                    </p>
                  );
                })}
              </div>
            ))}
          </div>
        )}
        {data?.directions
          .flatMap((d) => d.shifts)
          .filter((s) => s.capabilities.check_in)
          .map((s) => (
            <Button
              key={s.id}
              disabled={busy}
              onClick={() =>
                act(
                  `/duty/shifts/${s.id}/check-in`,
                  {},
                  "Отметка «На смене» сохранена",
                )
              }
            >
              Отметиться на смене до {time(s.ends_at)}
            </Button>
          ))}
      </section>
      {!!data?.handovers.length && (
        <section className="panel padded stack" aria-labelledby="handovers">
          <h2 id="handovers">Передачи смен</h2>
          {data.handovers.map((h) => (
            <div key={h.id} className="notice stack">
              <p>
                {name(h.from_user_id)} → {name(h.to_user_id)} · с {time(h.at)}
                <br />
                <small>{h.reason}</small>
              </p>
              <div className="row">
                {h.can_accept && (
                  <>
                    <Button
                      disabled={busy}
                      onClick={() =>
                        act(
                          `/duty/handovers/${h.id}/accept`,
                          {},
                          "Смена принята",
                        )
                      }
                    >
                      Принять смену
                    </Button>
                    <Button
                      variant="outline"
                      disabled={busy}
                      onClick={() =>
                        act(
                          `/duty/handovers/${h.id}/decline`,
                          {},
                          "Передача отклонена",
                        )
                      }
                    >
                      Отклонить
                    </Button>
                  </>
                )}
                {!h.can_accept && (
                  <Button
                    variant="outline"
                    disabled={busy}
                    onClick={() =>
                      act(
                        `/duty/handovers/${h.id}/cancel`,
                        {},
                        "Передача отменена",
                      )
                    }
                  >
                    Отменить передачу
                  </Button>
                )}
              </div>
            </div>
          ))}
        </section>
      )}
      <section className="panel" aria-label="График дежурств">
        <div className="padded stack">
          <div className="row spread">
            <div className="row">
              <Button
                variant="outline"
                aria-label="Предыдущая неделя"
                onClick={() => setStart((s) => shiftDay(s, -7))}
              >
                <ChevronLeft />
              </Button>
              <Button variant="outline" onClick={() => setStart(today(zone))}>
                С сегодня
              </Button>
              <Button
                variant="outline"
                aria-label="Следующая неделя"
                onClick={() => setStart((s) => shiftDay(s, 7))}
              >
                <ChevronRight />
              </Button>
            </div>
            <small>
              7 дней с {start.split("-").reverse().join(".")} · время {zone}
            </small>
          </div>
          {manageable.length > 0 && (
            <label>
              Направление
              <select
                value={direction}
                onChange={(e) => setDirection(e.target.value)}
              >
                <option value="">Все доступные</option>
                {manageable.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.name}
                  </option>
                ))}
              </select>
            </label>
          )}
          {selected && (
            <form onSubmit={create} className="stack duty-form">
              <h3>Новая смена · {selected.name}</h3>
              <div className="grid2">
                <label>
                  Дежурный
                  <select name="user" required defaultValue="">
                    <option value="">Выберите сотрудника</option>
                    {selected.members.map((m) => (
                      <option key={m.id} value={m.id}>
                        {name(m.id)}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  Тип
                  <select name="kind" defaultValue="primary">
                    <option value="primary">Основная</option>
                    <option value="backup">Резерв</option>
                  </select>
                </label>
                <label>
                  Начало
                  <input name="starts" type="datetime-local" required />
                </label>
                <label>
                  Окончание
                  <input name="ends" type="datetime-local" required />
                </label>
              </div>
              <label>
                Комментарий
                <input name="note" maxLength={500} />
              </label>
              <small>
                Время указывается по {zone}. Пересечения в направлении сервер не
                допустит.
              </small>
              <Button disabled={busy}>Добавить смену</Button>
            </form>
          )}
        </div>
        {shown.map((d) => (
          <div key={d.id} className="duty-direction">
            <div className="padded stack">
              <h3>{d.name}</h3>
              {d.gaps.map((g) => (
                <p key={g.starts_at} className="warning">
                  Не заполнено: {time(g.starts_at)} — {time(g.ends_at)}
                </p>
              ))}
              {!d.shifts.length && (
                <p className="muted">Смен на эти дни нет.</p>
              )}
            </div>
            {d.shifts.length > 0 && (
              <div className="table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th>Время</th>
                      <th>Дежурный</th>
                      <th>Действия</th>
                    </tr>
                  </thead>
                  <tbody>
                    {d.shifts.map((s) => (
                      <tr key={s.id}>
                        <td>
                          {time(s.starts_at)} — {time(s.ends_at)}
                          <br />
                          <small>
                            {KINDS[s.kind]}
                            {s.running && " · идёт сейчас"}
                            {s.note && ` · ${s.note}`}
                          </small>
                        </td>
                        <td>
                          {name(s.user_id)}
                          {s.user_id === user.id && (
                            <small style={{ display: "block" }}>
                              ваша смена
                            </small>
                          )}
                        </td>
                        <td>
                          <div className="row">
                            {s.capabilities.handover && (
                              <Button
                                variant="outline"
                                disabled={busy}
                                onClick={() => setHanding(s)}
                              >
                                Передать
                              </Button>
                            )}
                            {s.capabilities.cancel && (
                              <Button
                                variant="outline"
                                disabled={busy}
                                onClick={() => void cancel(s)}
                              >
                                {s.running ? "Завершить" : "Отменить"}
                              </Button>
                            )}
                          </div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
            {handing && handing.direction_id === d.id && (
              <form
                className="padded stack"
                onSubmit={(e) => {
                  e.preventDefault();
                  void handover(e.currentTarget, false);
                }}
              >
                <h3>
                  Передача смены {time(handing.starts_at)} —{" "}
                  {time(handing.ends_at)}
                </h3>
                <label>
                  Кому
                  <select name="to_user" required defaultValue="">
                    <option value="">Выберите сотрудника</option>
                    {d.members
                      .filter((m) => m.id !== handing.user_id)
                      .map((m) => (
                        <option key={m.id} value={m.id}>
                          {name(m.id)}
                        </option>
                      ))}
                  </select>
                </label>
                <label>
                  Причина
                  <input
                    name="reason"
                    required
                    minLength={3}
                    maxLength={2000}
                  />
                </label>
                <small>
                  Смена перейдёт после принятия заменяющим; до этого за неё
                  отвечает прежний дежурный.
                </small>
                <div className="row">
                  <Button disabled={busy}>Запросить передачу</Button>
                  {handing.capabilities.force && (
                    <Button
                      type="button"
                      variant="outline"
                      disabled={busy}
                      onClick={(e) => {
                        const form = e.currentTarget.form;
                        if (form?.reportValidity()) void handover(form, true);
                      }}
                    >
                      Заменить сразу
                    </Button>
                  )}
                  <Button
                    type="button"
                    variant="ghost"
                    onClick={() => setHanding(null)}
                  >
                    Отмена
                  </Button>
                </div>
              </form>
            )}
            <div className="padded">
              {history[d.id] ? (
                <ol className="history">
                  {history[d.id].map((e) => (
                    <li key={e.id}>
                      <strong>{ACTIONS[e.action] || e.action}</strong>
                      <small>
                        {time(e.created_at)} ·{" "}
                        {e.actor_id ? name(e.actor_id) : "Система"}
                      </small>
                      {e.details.reason ? (
                        <p className="prose">{String(e.details.reason)}</p>
                      ) : null}
                    </li>
                  ))}
                </ol>
              ) : (
                <Button variant="ghost" onClick={() => loadHistory(d.id)}>
                  Показать историю направления
                </Button>
              )}
            </div>
          </div>
        ))}
      </section>
    </div>
  );
}
