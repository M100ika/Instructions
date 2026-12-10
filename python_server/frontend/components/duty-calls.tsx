"use client";

import { useState } from "react";
import { Button } from "@/components/ui/button";
import {
  api,
  callLevels,
  callStatuses,
  date,
  type DutyCall,
  type Task,
} from "@/lib/api";

export function DutyCalls({
  task,
  name,
  onDone,
}: {
  task: Task;
  name: (id: string | null) => string;
  onDone: () => Promise<void>;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const chain = task.calls || [];
  // The same people who may call may also cancel a running call.
  const manager = task.capabilities.assign;
  if (!chain.length && !task.can_call) return null;
  async function act(path: string) {
    setBusy(true);
    setError("");
    try {
      await api(path, {});
      await onDone();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Сервер недоступен");
    } finally {
      setBusy(false);
    }
  }
  const row = (call: DutyCall) => (
    <li key={call.id}>
      <strong>
        {callLevels[call.level]}: {name(call.user_id)} ·{" "}
        {callStatuses[call.status]}
      </strong>
      <small>
        {call.status === "accepted" && call.accepted_at
          ? `принят ${date(call.accepted_at)}`
          : `ответ до ${date(call.deadline)}`}
      </small>
      <div className="row">
        {call.can_accept && (
          <Button
            disabled={busy}
            onClick={() => act(`/duty/calls/${call.id}/accept`)}
          >
            Принять вызов
          </Button>
        )}
        {manager && call.status === "calling" && (
          <Button
            variant="outline"
            disabled={busy}
            onClick={() => act(`/duty/calls/${call.id}/cancel`)}
          >
            Отменить вызов
          </Button>
        )}
      </div>
    </li>
  );
  return (
    <section className="section stack" aria-label="Вызов дежурного">
      <h3>Вызов дежурного</h3>
      {chain.length > 0 && <ol className="history">{chain.map(row)}</ol>}
      <small>
        Принятие вызова, доставка сообщения и начало работы учитываются
        отдельно. Без ответа вызов переходит резервному дежурному, затем
        старшему.
      </small>
      {task.can_call && (
        <Button
          disabled={busy}
          onClick={() => act(`/tasks/${task.id}/call-duty`)}
        >
          Вызвать дежурного
        </Button>
      )}
      {error && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}
