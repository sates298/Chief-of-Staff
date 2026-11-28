from datetime import date, datetime

from pydantic import AwareDatetime

from app.domain.common import Availability, SourceState, StrictModel, TemporalValue
from app.domain.projects import Project
from app.domain.tasks import TaskStatus


class WorkWindow(StrictModel):
    start_date: date
    end_date: date


class WorkspaceTask(StrictModel):
    id: str
    title: str
    status: TaskStatus
    deadline: TemporalValue | None
    planned_for: date | None
    work_window: WorkWindow | None = None
    project_id: str | None
    source_id: str


class WorkspaceSource(StrictModel):
    id: str
    label: str
    states: list[SourceState]
    availability: Availability
    count_incomplete: bool


class TaskWorkspace(StrictModel):
    snapshot_at: AwareDatetime
    timezone: str | None
    tasks: list[WorkspaceTask]
    projects: list[Project]
    sources: list[WorkspaceSource]
    availability: Availability
