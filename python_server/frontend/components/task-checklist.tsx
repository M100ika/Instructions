"use client";

import { useState } from "react";
import { Button } from "@/components/ui/button";
import { api, type Task } from "@/lib/api";

export function TaskChecklist({
  task,
  onDone,
}: {
  task: Task;
  onDone: () => Promise<void>;
}) {
  const checklist = task.checklist;
  const [results, setResults] = useState(checklist?.results ?? []);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  if (!checklist) return null;
  const missing = checklist.items.filter(
    (item, i) => item.required && !results[i]?.done,
  ).length;
  async function save() {
    setBusy(true);
    setError("");
    try {
      await api(`/tasks/${task.id}/checklist`, {
        version: checklist!.version,
        results,
      });
      await onDone();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Сервер недоступен");
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="section stack" aria-label="Чек-лист">
      <h3>Чек-лист</h3>
      <ol className="checklist">
        {checklist.items.map((item, i) => (
          <li key={i}>
            <label>
              <input
                type="checkbox"
                checked={!!results[i]?.done}
                disabled={!checklist.can_edit || busy}
                onChange={(e) =>
                  setResults((r) =>
                    r.map((x, j) =>
                      j === i ? { ...x, done: e.target.checked } : x,
                    ),
                  )
                }
              />
              {item.text}
              {!item.required && <small> · необязательно</small>}
            </label>
            {checklist.can_edit ? (
              <input
                aria-label={`Примечание: ${item.text}`}
                value={results[i]?.note ?? ""}
                maxLength={1000}
                placeholder="Примечание"
                onChange={(e) =>
                  setResults((r) =>
                    r.map((x, j) =>
                      j === i ? { ...x, note: e.target.value } : x,
                    ),
                  )
                }
              />
            ) : (
              results[i]?.note && <small>{results[i].note}</small>
            )}
          </li>
        ))}
      </ol>
      <small>
        {missing
          ? `Не отмечено обязательных пунктов: ${missing}. Без них работу не сдать.`
          : "Все обязательные пункты отмечены."}
      </small>
      {checklist.can_edit && (
        <Button disabled={busy} onClick={save}>
          {busy ? "Сохраняем…" : "Сохранить чек-лист"}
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
