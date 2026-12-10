"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { X } from "lucide-react";
import { DocumentsPanel } from "@/components/documents-panel";
import { Button } from "@/components/ui/button";
import {
  api,
  assetKinds,
  date,
  statuses,
  type Asset,
  type Direction,
  type User,
} from "@/lib/api";

type Detail = Asset & {
  children: Asset[];
  tasks: {
    id: number;
    title: string;
    kind: string;
    status: string;
    created_at: string;
  }[];
};
const errorText = (e: unknown) =>
  e instanceof Error ? e.message : "Сервер недоступен";

function AssetFields({
  asset,
  directions,
  users,
  parents,
}: {
  asset?: Asset;
  directions: { id: string; name: string }[];
  users: User[];
  parents: Asset[];
}) {
  const [direction, setDirection] = useState(
    asset?.direction_id ?? directions[0]?.id ?? "",
  );
  return (
    <>
      <div className="grid2">
        <label>
          Название
          <input
            name="name"
            defaultValue={asset?.name}
            required
            minLength={2}
            maxLength={250}
          />
        </label>
        <label>
          Тип
          <select name="kind" defaultValue={asset?.kind ?? "equipment"}>
            {Object.entries(assetKinds).map(([v, l]) => (
              <option key={v} value={v}>
                {l}
              </option>
            ))}
          </select>
        </label>
        <label>
          Направление
          <select
            name="direction_id"
            value={direction}
            onChange={(e) => setDirection(e.target.value)}
          >
            {directions.map((d) => (
              <option key={d.id} value={d.id}>
                {d.name}
              </option>
            ))}
          </select>
        </label>
        <label>
          Входит в
          <select name="parent_id" defaultValue={asset?.parent_id ?? ""}>
            <option value="">Нет</option>
            {parents
              .filter((p) => p.id !== asset?.id)
              .map((p) => (
                <option key={p.id} value={p.id}>
                  {p.name}
                </option>
              ))}
          </select>
        </label>
        <label>
          Инвентарный номер
          <input
            name="inventory_number"
            defaultValue={asset?.inventory_number}
            maxLength={100}
          />
        </label>
        <label>
          Ответственный
          <select
            name="responsible_id"
            defaultValue={asset?.responsible_id ?? ""}
            key={direction}
          >
            <option value="">Не назначен</option>
            {users
              .filter(
                (u) =>
                  u.active &&
                  (!direction || u.direction_ids.includes(direction)),
              )
              .map((u) => (
                <option key={u.id} value={u.id}>
                  {u.full_name}
                </option>
              ))}
          </select>
        </label>
      </div>
      <label>
        Расположение
        <input
          name="location"
          defaultValue={asset?.location}
          maxLength={250}
          placeholder="Корпус, этаж, помещение"
        />
      </label>
      <label>
        Описание
        <textarea
          name="description"
          defaultValue={asset?.description}
          maxLength={10000}
        />
      </label>
    </>
  );
}

function body(form: HTMLFormElement) {
  const v = new FormData(form);
  const text = (key: string) => String(v.get(key) || "");
  return {
    name: text("name"),
    kind: text("kind"),
    direction_id: text("direction_id") || null,
    parent_id: text("parent_id") ? Number(text("parent_id")) : null,
    inventory_number: text("inventory_number"),
    location: text("location"),
    responsible_id: text("responsible_id") || null,
    description: text("description"),
  };
}

export function AssetRegistry({
  user,
  users,
  directions,
  openTask,
}: {
  user: User;
  users: User[];
  directions: Direction[];
  openTask: (id: number) => Promise<void>;
}) {
  const [items, setItems] = useState<Asset[] | null>(null);
  const [q, setQ] = useState("");
  const [kind, setKind] = useState("");
  const [decommissioned, setDecommissioned] = useState(false);
  const [detail, setDetail] = useState<Detail | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  // Directions where this user maintains assets; "" is "no direction" (administrator only).
  const manageable = [
    ...(user.role === "admin" ? [{ id: "", name: "Без направления" }] : []),
    ...directions.filter(
      (d) =>
        user.role === "admin" ||
        (user.role === "senior" && user.direction_ids.includes(d.id)),
    ),
  ];
  const load = useCallback(async () => {
    const params = new URLSearchParams({
      q,
      decommissioned: String(decommissioned),
      limit: "200",
    });
    if (kind) params.set("kind", kind);
    try {
      setItems((await api<{ items: Asset[] }>(`/assets?${params}`)).items);
      setError("");
    } catch (e) {
      setError(errorText(e));
    }
  }, [q, kind, decommissioned]);
  useEffect(() => {
    const timer = setTimeout(() => void load(), 250);
    return () => clearTimeout(timer);
  }, [load]);
  const group = (id: string | null) =>
    directions.find((d) => d.id === id)?.name || "Без направления";
  async function open(id: number) {
    try {
      setDetail(await api<Detail>(`/assets/${id}`));
    } catch (e) {
      setError(errorText(e));
    }
  }
  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    setBusy(true);
    setError("");
    try {
      await api("/assets", body(form));
      form.reset();
      await load();
      setNotice("Объект добавлен");
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }
  async function update(form: HTMLFormElement, status?: string) {
    if (!detail) return;
    setBusy(true);
    setError("");
    try {
      await api(`/assets/${detail.id}`, {
        ...body(form),
        version: detail.version,
        status: status ?? detail.status,
      });
      await Promise.all([open(detail.id), load()]);
      setNotice("Объект сохранён");
    } catch (e) {
      setError(errorText(e));
    } finally {
      setBusy(false);
    }
  }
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
      <section className="panel">
        <div className="inbox-filters padded">
          <label style={{ flex: 1 }}>
            Поиск объекта
            <input
              value={q}
              onChange={(e) => setQ(e.target.value)}
              placeholder="Название, инвентарный номер, место"
            />
          </label>
          <label>
            Тип
            <select value={kind} onChange={(e) => setKind(e.target.value)}>
              <option value="">Все</option>
              {Object.entries(assetKinds).map(([v, l]) => (
                <option key={v} value={v}>
                  {l}
                </option>
              ))}
            </select>
          </label>
          <label>
            <input
              type="checkbox"
              checked={decommissioned}
              onChange={(e) => setDecommissioned(e.target.checked)}
            />
            Со списанными
          </label>
        </div>
        {items && !items.length && <p className="empty muted">Объектов нет.</p>}
        {!!items?.length && (
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>Объект</th>
                  <th className="desktop-only">Направление</th>
                  <th className="desktop-only">Расположение</th>
                </tr>
              </thead>
              <tbody>
                {items.map((a) => (
                  <tr key={a.id}>
                    <td>
                      <small>
                        {assetKinds[a.kind]}
                        {a.inventory_number && ` · ${a.inventory_number}`}
                        {a.status === "decommissioned" && " · списан"}
                      </small>
                      <button className="task-link" onClick={() => open(a.id)}>
                        {a.name}
                      </button>
                      {a.parent_name && (
                        <small>в составе: {a.parent_name}</small>
                      )}
                    </td>
                    <td className="desktop-only">{group(a.direction_id)}</td>
                    <td className="desktop-only">{a.location || "—"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
      {manageable.length > 0 && (
        <section className="panel padded stack">
          <h2>Новый объект</h2>
          <form onSubmit={create} className="stack">
            <AssetFields
              directions={manageable}
              users={users}
              parents={items || []}
            />
            <Button disabled={busy}>Добавить объект</Button>
          </form>
        </section>
      )}
      <Dialog.Root
        open={!!detail}
        onOpenChange={(value) => !value && setDetail(null)}
      >
        <Dialog.Portal>
          <Dialog.Overlay className="overlay" />
          <Dialog.Content className="dialog stack">
            <Dialog.Title className="dialog-title">{detail?.name}</Dialog.Title>
            <Dialog.Description className="muted">
              {detail &&
                `${assetKinds[detail.kind]} · ${group(detail.direction_id)}`}
              {detail?.inventory_number &&
                ` · инв. № ${detail.inventory_number}`}
            </Dialog.Description>
            <Dialog.Close asChild>
              <Button
                variant="ghost"
                className="dialog-close"
                aria-label="Закрыть объект"
              >
                <X />
              </Button>
            </Dialog.Close>
            {detail && (
              <>
                <dl className="details">
                  <div>
                    <dt>Расположение</dt>
                    <dd>{detail.location || "Не указано"}</dd>
                  </div>
                  <div>
                    <dt>Входит в</dt>
                    <dd>{detail.parent_name || "—"}</dd>
                  </div>
                  <div>
                    <dt>Ответственный</dt>
                    <dd>
                      {users.find((u) => u.id === detail.responsible_id)
                        ?.full_name || "Не назначен"}
                    </dd>
                  </div>
                  <div>
                    <dt>Состояние</dt>
                    <dd>
                      {detail.status === "active" ? "В работе" : "Списан"}
                    </dd>
                  </div>
                </dl>
                {detail.description && (
                  <p className="prose">{detail.description}</p>
                )}
                {detail.children.length > 0 && (
                  <section className="section stack">
                    <h3>Состав</h3>
                    {detail.children.map((c) => (
                      <button
                        key={c.id}
                        className="task-link"
                        onClick={() => open(c.id)}
                      >
                        {assetKinds[c.kind]}: {c.name}
                      </button>
                    ))}
                  </section>
                )}
                <section className="section stack">
                  <h3>История работ</h3>
                  {detail.tasks.length ? (
                    <ol className="history">
                      {detail.tasks.map((t) => (
                        <li key={t.id}>
                          <button
                            className="task-link"
                            onClick={async () => {
                              setDetail(null);
                              await openTask(t.id);
                            }}
                          >
                            № {t.id} · {t.title}
                          </button>
                          <small>
                            {statuses[t.status]} · {date(t.created_at)}
                          </small>
                        </li>
                      ))}
                    </ol>
                  ) : (
                    <p className="muted">Задач по объекту нет.</p>
                  )}
                </section>
                <section className="section stack">
                  <h3>Документы</h3>
                  <DocumentsPanel
                    assetId={detail.id}
                    scopes={[]}
                    canUpload={detail.can_manage}
                  />
                </section>
                {detail.can_manage && (
                  <section className="section stack">
                    <h3>Изменить объект</h3>
                    <form
                      key={detail.version}
                      onSubmit={(e) => {
                        e.preventDefault();
                        void update(e.currentTarget);
                      }}
                      className="stack"
                    >
                      <AssetFields
                        asset={detail}
                        directions={manageable.length ? manageable : directions}
                        users={users}
                        parents={items || []}
                      />
                      <div className="row">
                        <Button disabled={busy}>Сохранить</Button>
                        <Button
                          type="button"
                          variant="outline"
                          disabled={busy}
                          onClick={(e) => {
                            const form = e.currentTarget.form;
                            if (form)
                              void update(
                                form,
                                detail.status === "active"
                                  ? "decommissioned"
                                  : "active",
                              );
                          }}
                        >
                          {detail.status === "active"
                            ? "Списать"
                            : "Вернуть в работу"}
                        </Button>
                      </div>
                    </form>
                  </section>
                )}
              </>
            )}
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
    </div>
  );
}
