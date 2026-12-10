"use client";

import { useCallback, useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { api, date, type DutyCall } from "@/lib/api";

// Calls addressed to the current employee, on every tab: works without Telegram.
export function CallBanner({
  openTask,
  onChange,
}: {
  openTask: (id: number) => Promise<void>;
  onChange: () => Promise<void>;
}) {
  const [calls, setCalls] = useState<DutyCall[]>([]);
  const [error, setError] = useState("");
  const load = useCallback(async () => {
    try {
      setCalls(await api<DutyCall[]>("/duty/calls/mine"));
    } catch {
      // The banner is auxiliary: the task list reports connection problems itself.
    }
  }, []);
  useEffect(() => {
    void load();
    const timer = setInterval(() => {
      if (document.visibilityState === "visible") void load();
    }, 20000);
    return () => clearInterval(timer);
  }, [load]);
  if (!calls.length) return null;
  return (
    <div className="stack" role="alert" aria-label="Аварийные вызовы">
      {calls.map((call) => (
        <div key={call.id} className="call-banner">
          <div>
            <strong>Аварийный вызов · задача № {call.task_id}</strong>
            <p>
              {call.title} · ответьте до {date(call.deadline)}
            </p>
          </div>
          <div className="row">
            <Button
              onClick={async () => {
                setError("");
                try {
                  await api(`/duty/calls/${call.id}/accept`, {});
                  await load();
                  await onChange();
                  await openTask(call.task_id!);
                } catch (e) {
                  setError(
                    e instanceof Error ? e.message : "Сервер недоступен",
                  );
                  await load();
                }
              }}
            >
              Принять вызов
            </Button>
            <Button variant="outline" onClick={() => openTask(call.task_id!)}>
              Открыть задачу
            </Button>
          </div>
        </div>
      ))}
      {error && <p className="error">{error}</p>}
    </div>
  );
}
