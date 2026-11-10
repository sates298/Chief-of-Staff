from __future__ import annotations

import asyncio
import logging
import os
import stat
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from app.config import AppConfig
from app.domain.common import SourcePhase, SourceState
from app.domain.tasknotes import TaskNotesConfiguration
from app.integrations.tasknotes.reader import (
    TASKNOTES_NAMESPACE,
    TaskNotesReadError,
    TaskNotesReader,
)
from app.persistence.sqlite import SQLiteStore, StoredTaskNotesConfiguration

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class TaskNotesSourceAccess:
    readiness: Literal[
        "disabled",
        "configuration_incomplete",
        "mount_required",
        "mount_mismatch",
        "task_root_unavailable",
        "dependency_archive_unavailable",
        "ready",
    ]
    mount_status: Literal["not_applicable", "required", "mismatch", "mounted", "unavailable"]
    root: Path | None
    error_code: str | None = None
    archive_root: Path | None = None

def _docker_mount_readonly(path: Path) -> bool:
    try:
        mountinfo = Path("/proc/self/mountinfo").read_text(encoding="ascii")
    except (OSError, UnicodeError):
        return False
    if len(mountinfo) > 1_048_576:
        return False
    for line in mountinfo.splitlines():
        fields = line.split()
        separator = fields.index("-") if "-" in fields else -1
        if separator < 6 or len(fields) <= separator + 3 or fields[4] != str(path):
            continue
        mount_options = set(fields[5].split(","))
        return "ro" in mount_options
    return False


def inspect_tasknotes_source(
    configuration: TaskNotesConfiguration,
    *,
    runtime: Literal["host", "docker"],
    mounted_host_path: Path | None,
    mounted_archive_host_path: Path | None = None,
) -> TaskNotesSourceAccess:
    if not configuration.enabled:
        return TaskNotesSourceAccess("disabled", "not_applicable", None)
    if (
        configuration.source_key is None
        or configuration.task_root is None
        or configuration.vault_name is None
        or configuration.source_relative_prefix is None
        or configuration.installed_version is None
        or not configuration.has_required_mappings
    ):
        return TaskNotesSourceAccess(
            "configuration_incomplete", "not_applicable", None, "configuration_incomplete"
        )

    if runtime == "docker":
        if mounted_host_path is None:
            return TaskNotesSourceAccess("mount_required", "required", None, "task_root_mount_required")
        if os.path.normpath(str(mounted_host_path)) != os.path.normpath(configuration.task_root):
            return TaskNotesSourceAccess("mount_mismatch", "mismatch", None, "task_root_mount_mismatch")
        root = Path("/source")
        try:
            metadata = os.stat(root, follow_symlinks=False)
            flags = os.statvfs(root).f_flag
        except OSError:
            return TaskNotesSourceAccess(
                "task_root_unavailable", "unavailable", None, "task_root_unavailable"
            )
        if not stat.S_ISDIR(metadata.st_mode) or not _docker_mount_readonly(root):
            return TaskNotesSourceAccess(
                "task_root_unavailable", "unavailable", None, "task_root_mount_unavailable"
            )
        if not (flags & getattr(os, "ST_RDONLY", 1)):
            return TaskNotesSourceAccess(
                "task_root_unavailable", "unavailable", None, "task_root_mount_not_readonly"
            )
        mount_status: Literal["not_applicable", "required", "mismatch", "mounted", "unavailable"] = "mounted"
    else:
        root = Path(configuration.task_root)
        mount_status = "not_applicable"

    try:
        metadata = os.stat(root, follow_symlinks=False)
        if (
            stat.S_ISLNK(metadata.st_mode)
            or not stat.S_ISDIR(metadata.st_mode)
            or not os.access(root, os.R_OK | os.X_OK)
        ):
            raise OSError("source root is not accessible")
        flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(root, flags)
        os.close(descriptor)
    except OSError:
        return TaskNotesSourceAccess(
            "task_root_unavailable", "unavailable" if runtime == "docker" else mount_status,
            None, "task_root_unavailable",
        )

    archive_root = None
    if configuration.dependency_archive_root is not None:
        if runtime == "docker":
            if mounted_archive_host_path is None:
                return TaskNotesSourceAccess(
                    "dependency_archive_unavailable",
                    mount_status,
                    None,
                    "dependency_archive_mount_required",
                )
            if os.path.normpath(str(mounted_archive_host_path)) != os.path.normpath(
                configuration.dependency_archive_root
            ):
                return TaskNotesSourceAccess(
                    "dependency_archive_unavailable",
                    mount_status,
                    None,
                    "dependency_archive_mount_mismatch",
                )
            archive_root = Path("/archive")
            if os.geteuid() == 0:
                return TaskNotesSourceAccess(
                    "dependency_archive_unavailable",
                    mount_status,
                    None,
                    "dependency_archive_non_root_required",
                )
            try:
                archive_metadata = os.stat(archive_root, follow_symlinks=False)
                archive_flags = os.statvfs(archive_root).f_flag
            except OSError:
                return TaskNotesSourceAccess(
                    "dependency_archive_unavailable",
                    mount_status,
                    None,
                    "dependency_archive_mount_unavailable",
                )
            if not stat.S_ISDIR(archive_metadata.st_mode) or not _docker_mount_readonly(
                archive_root
            ):
                return TaskNotesSourceAccess(
                    "dependency_archive_unavailable",
                    mount_status,
                    None,
                    "dependency_archive_mount_unavailable",
                )
            if not (archive_flags & getattr(os, "ST_RDONLY", 1)):
                return TaskNotesSourceAccess(
                    "dependency_archive_unavailable",
                    mount_status,
                    None,
                    "dependency_archive_mount_not_readonly",
                )
        else:
            archive_root = Path(configuration.dependency_archive_root)
        try:
            archive_metadata = os.stat(archive_root, follow_symlinks=False)
            if (
                stat.S_ISLNK(archive_metadata.st_mode)
                or not stat.S_ISDIR(archive_metadata.st_mode)
                or not os.access(archive_root, os.R_OK | os.X_OK)
            ):
                raise OSError("dependency archive root is not accessible")
            archive_descriptor = os.open(
                archive_root,
                os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0),
            )
            os.close(archive_descriptor)
        except OSError:
            return TaskNotesSourceAccess(
                "dependency_archive_unavailable",
                mount_status,
                None,
                "dependency_archive_unavailable",
            )
    return TaskNotesSourceAccess(
        "ready", mount_status, root, archive_root=archive_root
    )


class TaskNotesSync:
    """Sequential bounded TaskNotes refresh; only complete snapshots replace source rows."""

    def __init__(
        self,
        store: SQLiteStore,
        config: AppConfig,
        *,
        reader: TaskNotesReader | None = None,
        interval_seconds: float = 30.0,
    ) -> None:
        self._store = store
        self._config = config
        self._reader = reader or TaskNotesReader()
        self._interval_seconds = interval_seconds
        self._stop = asyncio.Event()
        self._task: asyncio.Task[None] | None = None

    async def start(self) -> None:
        if self._task is None:
            self._stop.clear()
            self._task = asyncio.create_task(self._run(), name="tasknotes-sync")

    async def stop(self) -> None:
        if self._task is None:
            return
        self._stop.set()
        await self._task
        self._task = None

    async def _run(self) -> None:
        while not self._stop.is_set():
            try:
                await self.sync_once()
            except Exception as error:
                logger.warning("TaskNotes refresh failed (%s)", type(error).__name__)
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=self._interval_seconds)
            except TimeoutError:
                pass

    async def sync_once(self) -> None:
        stored = await asyncio.to_thread(self._store.tasknotes_configuration)
        if stored is None or not stored.configuration.enabled:
            return
        access = await asyncio.to_thread(
            inspect_tasknotes_source,
            stored.configuration,
            runtime=self._config.tasknotes_runtime,
            mounted_host_path=self._config.tasknotes_mounted_host_path,
            mounted_archive_host_path=self._config.tasknotes_mounted_archive_host_path,
        )
        if access.readiness != "ready" or access.root is None:
            if access.error_code is not None:
                await self._save_failure(stored, access.error_code)
            return

        attempted_at = self._now()
        if not await self._save_pending(stored, attempted_at):
            return
        try:
            reader_configuration = stored.configuration.model_copy(
                update={"task_root": str(access.root)}
            )
            scan = await asyncio.to_thread(
                self._reader.read,
                reader_configuration,
                scope_id=stored.scope_id,
                observed_at=attempted_at,
                dependency_archive_root=access.archive_root,
            )
        except TaskNotesReadError as error:
            await self._save_failure(stored, error.code, attempted_at)
            return
        except Exception as error:
            logger.warning("TaskNotes source read failed (%s)", type(error).__name__)
            await self._save_failure(stored, "tasknotes_read_failed", attempted_at)
            return

        current = await asyncio.to_thread(self._store.tasknotes_configuration)
        if (
            current is None
            or not current.configuration.enabled
            or current.scope_id != stored.scope_id
        ):
            return
        if not scan.complete:
            await self._save_failure(
                stored,
                scan.diagnostics[0] if scan.diagnostics else "tasknotes_read_incomplete",
                attempted_at,
            )
            return

        state = SourceState(
            connection_id=self._connection_id(stored.configuration),
            account_id=stored.configuration.source_key or "tasknotes",
            capability="tasks",
            scope=stored.scope_id,
            phase=SourcePhase.READY,
            last_attempt_at=attempted_at,
            last_success_at=scan.observed_at,
            stale=False,
        )
        await asyncio.to_thread(
            self._store.reconcile_tasks,
            scan.tasks,
            scan.projects,
            scan.project_mappings,
            [state],
            account_id=state.account_id,
            namespace=TASKNOTES_NAMESPACE,
            scope=stored.scope_id,
            complete=True,
        )

    async def _save_pending(
        self, stored: StoredTaskNotesConfiguration, attempted_at: datetime
    ) -> bool:
        current = await asyncio.to_thread(self._store.tasknotes_configuration)
        if current is None or not current.configuration.enabled or current.scope_id != stored.scope_id:
            return False
        previous = await asyncio.to_thread(
            self._store.task_source_states,
            stored.configuration.source_key or "tasknotes",
            stored.scope_id,
            attempted_at,
        )
        previous_state = previous[0] if previous else None
        if previous_state is not None and previous_state.phase == SourcePhase.READY and not previous_state.stale:
            return True
        state = SourceState(
            connection_id=self._connection_id(stored.configuration),
            account_id=stored.configuration.source_key or "tasknotes",
            capability="tasks",
            scope=stored.scope_id,
            phase=SourcePhase.PENDING,
            last_attempt_at=attempted_at,
            last_success_at=previous_state.last_success_at if previous_state else None,
            stale=previous_state.last_success_at is not None if previous_state else False,
        )
        await asyncio.to_thread(
            self._store.reconcile_tasks,
            (),
            (),
            (),
            [state],
            account_id=state.account_id,
            namespace=TASKNOTES_NAMESPACE,
            scope=stored.scope_id,
            complete=False,
        )
        return True

    async def _save_failure(
        self,
        stored: StoredTaskNotesConfiguration,
        error_code: str,
        attempted_at: datetime | None = None,
    ) -> None:
        captured_at = attempted_at or self._now()
        current = await asyncio.to_thread(self._store.tasknotes_configuration)
        if current is None or not current.configuration.enabled or current.scope_id != stored.scope_id:
            return
        previous = await asyncio.to_thread(
            self._store.task_source_states,
            stored.configuration.source_key or "tasknotes",
            stored.scope_id,
            captured_at,
        )
        previous_state = previous[0] if previous else None
        state = SourceState(
            connection_id=self._connection_id(stored.configuration),
            account_id=stored.configuration.source_key or "tasknotes",
            capability="tasks",
            scope=stored.scope_id,
            phase=SourcePhase.ERROR,
            last_attempt_at=captured_at,
            last_success_at=previous_state.last_success_at if previous_state else None,
            stale=previous_state.last_success_at is not None if previous_state else False,
            error_code=error_code,
        )
        await asyncio.to_thread(
            self._store.reconcile_tasks,
            (),
            (),
            (),
            [state],
            account_id=state.account_id,
            namespace=TASKNOTES_NAMESPACE,
            scope=stored.scope_id,
            complete=False,
        )

    @staticmethod
    def _connection_id(configuration: TaskNotesConfiguration) -> str:
        return f"tasknotes:{configuration.source_key or 'source'}"

    @staticmethod
    def _now() -> datetime:
        return datetime.now(UTC)
