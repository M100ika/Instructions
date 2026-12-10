from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Role = Literal["admin", "senior", "engineer", "technician", "lab"]
Status = Literal["new", "assigned", "in_progress", "awaiting_review", "rework", "completed", "rejected"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Login(Input):
    username: str = Field(min_length=1, max_length=100)
    password: Annotated[str, StringConstraints(strip_whitespace=False)] = Field(min_length=1, max_length=256)


class UserCreate(Input):
    username: str = Field(min_length=3, max_length=100, pattern=r"^[a-zA-Z0-9_.@-]+$")
    full_name: str = Field(min_length=2, max_length=150)
    password: Annotated[str, StringConstraints(strip_whitespace=False)] = Field(min_length=12, max_length=256)
    role: Role
    direction_ids: list[str] = Field(default_factory=list, max_length=30)


class UserActive(Input):
    active: bool


class DirectionCreate(Input):
    name: str = Field(min_length=2, max_length=120)


class TaskCreate(Input):
    title: str = Field(min_length=3, max_length=250)
    description: str = Field(default="", max_length=20000)
    location: str = Field(default="", max_length=200)
    kind: Literal["repair", "emergency", "maintenance", "routine"] = "repair"
    direction_id: str
    responsible_senior_id: str | None = None
    requires_review: bool = False
    asset_id: int | None = None


class Versioned(Input):
    version: int = Field(ge=1)


class Assign(Versioned):
    assignee_id: str
    reviewer_id: str | None = None
    reason: str = Field(default="", max_length=2000)


class Transfer(Versioned):
    direction_id: str
    responsible_senior_id: str
    reason: str = Field(min_length=3, max_length=2000)


class Transition(Versioned):
    status: Status
    note: str = Field(default="", max_length=10000)


class TicketDispatch(Input):
    direction_id: str
    responsible_senior_id: str
    reason: str = Field(min_length=3, max_length=2000)


class RoutingRuleCreate(Input):
    queue: str = Field(default="", max_length=250)
    service: str = Field(default="", max_length=250)
    direction_id: str
    responsible_senior_id: str


class RoutingRuleUpdate(RoutingRuleCreate):
    version: int = Field(ge=1)
    active: bool


class TelegramNotify(Input):
    recipient_id: str


class UserUpdate(Input):
    full_name: str = Field(min_length=2, max_length=150)
    role: Role
    direction_ids: list[str] = Field(default_factory=list, max_length=30)


class PasswordReset(Input):
    password: Annotated[str, StringConstraints(strip_whitespace=False)] = Field(min_length=12, max_length=256)


class PasswordChange(Input):
    current_password: Annotated[str, StringConstraints(strip_whitespace=False)] = Field(
        min_length=1, max_length=256
    )
    new_password: Annotated[str, StringConstraints(strip_whitespace=False)] = Field(
        min_length=12, max_length=256
    )


class ShiftCreate(Input):
    direction_id: str
    user_id: str
    kind: Literal["primary", "backup"] = "primary"
    # Local time of the duty zone, e.g. 2026-10-01T20:00
    starts_local: str = Field(max_length=32)
    ends_local: str = Field(max_length=32)
    note: str = Field(default="", max_length=500)


class ShiftCancel(Versioned):
    reason: str = Field(default="", max_length=2000)


class ShiftHandover(Input):
    to_user_id: str
    reason: str = Field(min_length=3, max_length=2000)
    at_local: str | None = Field(default=None, max_length=32)


class AssetCreate(Input):
    name: str = Field(min_length=2, max_length=250)
    kind: Literal["location", "lab", "system", "equipment"]
    parent_id: int | None = None
    direction_id: str | None = None
    inventory_number: str = Field(default="", max_length=100)
    location: str = Field(default="", max_length=250)
    responsible_id: str | None = None
    description: str = Field(default="", max_length=10000)


class AssetUpdate(AssetCreate):
    version: int = Field(ge=1)
    status: Literal["active", "decommissioned"]


class DocumentArchive(Input):
    archived: bool


class ChecklistItem(Input):
    text: str = Field(min_length=1, max_length=500)
    required: bool = True


class ChecklistTemplateCreate(Input):
    name: str = Field(min_length=2, max_length=250)
    direction_id: str
    items: list[ChecklistItem] = Field(min_length=1, max_length=100)


class ChecklistTemplateVersionCreate(Input):
    items: list[ChecklistItem] = Field(min_length=1, max_length=100)


class PlanSave(Input):
    title: str = Field(min_length=3, max_length=250)
    asset_id: int
    direction_id: str
    frequency: Literal["daily", "weekly", "monthly"]
    weekday: int | None = Field(default=None, ge=0, le=6)
    month_day: int | None = Field(default=None, ge=1, le=31)
    start_time: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    starts_on: date
    due_hours: int = Field(default=24, ge=1, le=744)
    assignee_mode: Literal["fixed", "on_duty", "senior"] = "senior"
    assignee_id: str | None = None
    reviewer_id: str | None = None
    responsible_senior_id: str
    template_id: int | None = None
    missed_policy: Literal["latest", "all"] = "latest"


class PlanUpdate(PlanSave):
    version: int = Field(ge=1)


class PlanPause(Input):
    paused: bool


class ChecklistResult(Input):
    done: bool
    note: str = Field(default="", max_length=1000)


class ChecklistUpdate(Versioned):
    results: list[ChecklistResult] = Field(max_length=100)
