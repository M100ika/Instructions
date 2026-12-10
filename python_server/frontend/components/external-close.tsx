"use client";

import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { api, closeStatuses, date, type Command, type Task } from "@/lib/api";

const tone: Record<Command["status"], string> = {
  pending: "notice",
  sending: "notice",
  unknown: "warning",
  succeeded: "success",
  failed: "error",
  cancelled: "notice",
};

export function ExternalClose({
  task,
  onDone,
}: {
  task: Task;
  onDone: () => Promise<void>;
}) {
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const latestDone = useRef(onDone);
  useEffect(() => {
    latestDone.current = onDone;
  }, [onDone]);
  const status = task.external_close?.command?.status;
  const commandId = task.external_close?.command?.id;
  useEffect(() => {
    // While the worker is on it, follow the result for up to two minutes.
    if (status !== "pending" && status !== "sending") return;
    let polls = 0;
    const timer = setInterval(() => {
      polls += 1;
      if (polls > 24) clearInterval(timer);
      else if (document.visibilityState === "visible")
        void latestDone.current().catch(() => undefined);
    }, 5000);
    return () => clearInterval(timer);
  }, [status, commandId]);
  const close = task.external_close;
  if (!close) return null;
  const { command, blocker } = close;
  // blocker is null for non-managers: they see the state but cannot act.
  const manager = blocker !== null;
  const active =
    !!command && ["pending", "sending", "unknown"].includes(command.status);
  async function act(path: string) {
    setBusy(true);
    setError("");
    try {
      await api(path, {});
      setConfirm(false);
      await onDone();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Сервер недоступен");
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="section stack" aria-label="Закрытие обращения в Znuny">
      <h3>Обращение в Znuny</h3>
      {command ? (
        <div className={tone[command.status]} role="status">
          <strong>{closeStatuses[command.status]}</strong>
          <p>
            Попыток: {command.attempts}
            {command.status === "pending" &&
              command.attempts > 0 &&
              ` · следующая ${date(command.next_attempt_at)}`}
          </p>
          {command.last_error && <p>{command.last_error}</p>}
          {command.status === "unknown" && (
            <p>
              Проверьте обращение в Znuny, затем повторите или отмените команду.
            </p>
          )}
        </div>
      ) : (
        <p className="muted">
          Статус рабочей задачи и обращения Znuny учитываются отдельно. Закрытие
          обращения — отдельное действие старшего.
        </p>
      )}
      {manager &&
        command &&
        ["failed", "unknown", "pending"].includes(command.status) && (
          <div className="row">
            {command.status !== "pending" && (
              <Button
                disabled={busy}
                onClick={() => act(`/integration-commands/${command.id}/retry`)}
              >
                Повторить закрытие
              </Button>
            )}
            <Button
              variant="outline"
              disabled={busy}
              onClick={() => act(`/integration-commands/${command.id}/cancel`)}
            >
              Отменить команду
            </Button>
          </div>
        )}
      {manager && blocker === "" && !confirm && (
        <Button disabled={busy} onClick={() => setConfirm(true)}>
          Закрыть обращение в Znuny
        </Button>
      )}
      {confirm && (
        <div className="warning stack">
          <p>
            Обращение будет закрыто в Znuny. Отменить закрытие из кабинета
            нельзя — только вручную в Znuny.
          </p>
          <div className="row">
            <Button
              disabled={busy}
              onClick={() => act(`/tasks/${task.id}/close-external`)}
            >
              {busy ? "Отправляем…" : "Подтвердить закрытие"}
            </Button>
            <Button
              variant="outline"
              disabled={busy}
              onClick={() => setConfirm(false)}
            >
              Отмена
            </Button>
          </div>
        </div>
      )}
      {manager && blocker && !active && (
        <small>Закрытие недоступно: {blocker}</small>
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}
