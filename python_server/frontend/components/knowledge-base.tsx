"use client";

import { DocumentsPanel } from "@/components/documents-panel";
import type { Direction, User } from "@/lib/api";

export function KnowledgeBase({
  user,
  directions,
}: {
  user: User;
  directions: Direction[];
}) {
  // Where this user may add documents: administrators also for everyone ("").
  const scopes = [
    ...(user.role === "admin"
      ? [{ id: "" as const, name: "Для всех сотрудников" }]
      : []),
    ...directions.filter(
      (d) =>
        user.role === "admin" ||
        (user.role === "senior" && user.direction_ids.includes(d.id)),
    ),
  ];
  return (
    <section className="panel padded stack" aria-label="База знаний">
      <p className="muted">
        Схемы, инструкции, регламенты и коды ошибок. Документы объекта также
        видны в его карточке; старые версии сохраняются.
      </p>
      <DocumentsPanel scopes={scopes} canUpload={scopes.length > 0} />
    </section>
  );
}
