"use client";

import { useState, type FormEvent } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { api, roles, type Direction, type User } from "@/lib/api";

const errorText = (e: unknown) =>
  e instanceof Error ? e.message : "Сервер недоступен";

export function UserEditor({
  user,
  directions,
  self,
  onClose,
  onSaved,
}: {
  user: User;
  directions: Direction[];
  self: boolean;
  onClose: () => void;
  onSaved: (message: string) => Promise<void>;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function run(action: () => Promise<string>) {
    setBusy(true);
    setError("");
    try {
      await onSaved(await action());
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }
  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    void run(async () => {
      await api(`/users/${user.id}`, {
        full_name: data.get("full_name"),
        role: data.get("role"),
        direction_ids: data.getAll("directions"),
      });
      return "Данные сотрудника сохранены";
    });
  }
  function reset(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    void run(async () => {
      await api(`/users/${user.id}/password`, {
        password: data.get("password"),
      });
      form.reset();
      return "Пароль сброшен; все сессии сотрудника завершены";
    });
  }
  return (
    <Dialog.Root open onOpenChange={(open) => !open && onClose()}>
      <Dialog.Portal>
        <Dialog.Overlay className="overlay" />
        <Dialog.Content className="dialog stack">
          <div>
            <Dialog.Title className="dialog-title">
              {user.full_name}
            </Dialog.Title>
            <Dialog.Description className="muted" style={{ marginTop: 8 }}>
              {user.username} · роль и направления проверяются по открытым
              задачам и правилам маршрутизации
            </Dialog.Description>
          </div>
          <Dialog.Close asChild>
            <Button
              variant="ghost"
              className="dialog-close"
              aria-label="Закрыть сотрудника"
            >
              <X />
            </Button>
          </Dialog.Close>
          <form onSubmit={save} className="stack">
            <fieldset
              disabled={busy}
              className="stack"
              style={{ border: 0, padding: 0, margin: 0 }}
            >
              <label>
                ФИО
                <input
                  name="full_name"
                  defaultValue={user.full_name}
                  required
                  minLength={2}
                  maxLength={150}
                />
              </label>
              <label>
                Роль
                <select name="role" defaultValue={user.role} disabled={self}>
                  {Object.entries(roles).map(([value, label]) => (
                    <option key={value} value={value}>
                      {label}
                    </option>
                  ))}
                </select>
              </label>
              {/* A disabled select is not submitted: keep the own role in the form. */}
              {self && <input type="hidden" name="role" value={user.role} />}
              <div className="stack">
                <strong>Направления</strong>
                <div className="checks">
                  {directions.map((d) => (
                    <label key={d.id}>
                      <input
                        type="checkbox"
                        name="directions"
                        value={d.id}
                        defaultChecked={user.direction_ids.includes(d.id)}
                      />
                      {d.name}
                    </label>
                  ))}
                </div>
              </div>
              <Button disabled={busy}>
                {busy ? "Сохраняем…" : "Сохранить изменения"}
              </Button>
            </fieldset>
          </form>
          {!self && (
            <section className="section stack">
              <h3>Сброс пароля</h3>
              <form onSubmit={reset} className="stack">
                <fieldset
                  disabled={busy}
                  className="stack"
                  style={{ border: 0, padding: 0, margin: 0 }}
                >
                  <label>
                    Новый временный пароль
                    <input
                      name="password"
                      type="password"
                      required
                      minLength={12}
                      maxLength={256}
                      autoComplete="new-password"
                    />
                  </label>
                  <Button variant="outline" disabled={busy}>
                    Сбросить пароль
                  </Button>
                  <small>
                    Все сессии сотрудника завершатся. Передайте пароль лично и
                    попросите сменить его в профиле.
                  </small>
                </fieldset>
              </form>
            </section>
          )}
          {error && (
            <p className="error" role="alert">
              {error}
            </p>
          )}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
