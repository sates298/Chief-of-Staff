from __future__ import annotations

import asyncio
import json
import logging
import multiprocessing
import os
import re
import stat
import struct
import unicodedata
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from app.config import AppConfig
from app.domain.common import SourcePhase, SourceState
from app.domain.projects import Project
from app.domain.tasknotes import TaskNotesConfiguration
from app.domain.tasks import Task, TaskProjectMapping
from app.integrations.tasknotes.reader import TaskNotesReader
from app.persistence.sqlite import SQLiteStore, StoredTaskNotesConfiguration

logger = logging.getLogger(__name__)
_MAX_MANIFEST_BYTES = 65_536
_MAX_MANIFEST_SOURCES = 8
_MAX_WORKER_RESULT_BYTES = 128 * 1024 * 1024 + 2_097_152
_TASK_MOUNT = re.compile(r"^/sources/(?P<token>[0-9a-f]{32})/tasks$")
_ARCHIVE_MOUNT = re.compile(r"^/sources/(?P<token>[0-9a-f]{32})/archive$")


class TaskNotesSourceAccess:
    def __init__(
        self,
        readiness: Literal[
            "disabled",
            "configuration_incomplete",
            "mount_required",
            "mount_mismatch",
            "task_root_unavailable",
            "dependency_archive_unavailable",
            "ready",
        ],
        mount_status: Literal["not_applicable", "required", "mismatch", "mounted", "unavailable"],
        root: Path | None,
        error_code: str | None = None,
        archive_root: Path | None = None,
    ) -> None:
        self.readiness = readiness
        self.mount_status = mount_status
        self.root = root
        self.error_code = error_code
        self.archive_root = archive_root


def _root_key(path: str) -> str:
    normalized = os.path.normcase(os.path.normpath(path))
    return unicodedata.normalize("NFC", normalized).casefold()


def _paths_overlap(first: str, second: str) -> bool:
    a, b = _root_key(first), _root_key(second)
    return (
        a == b
        or a.startswith(b.rstrip(os.sep) + os.sep)
        or b.startswith(a.rstrip(os.sep) + os.sep)
    )


def _read_manifest(path: Path | None) -> list[dict[str, str | None]] | None:
    if path is None:
        return None
    descriptor = -1
    try:
        descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        metadata = os.fstat(descriptor)
        if (
            not stat.S_ISREG(metadata.st_mode)
            or metadata.st_size > _MAX_MANIFEST_BYTES
            or stat.S_IMODE(metadata.st_mode) & 0o022
            or not _docker_mount_readonly(path)
        ):
            return None
        chunks = bytearray()
        while len(chunks) <= _MAX_MANIFEST_BYTES:
            chunk = os.read(descriptor, min(8192, _MAX_MANIFEST_BYTES + 1 - len(chunks)))
            if not chunk:
                break
            chunks.extend(chunk)
        if len(chunks) > _MAX_MANIFEST_BYTES:
            return None
        value = json.loads(chunks)
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError):
        return None
    finally:
        if descriptor >= 0:
            os.close(descriptor)
    if (
        not isinstance(value, dict)
        or type(value.get("version")) is not int
        or value.get("version") != 1
        or not isinstance(value.get("sources"), list)
        or len(value["sources"]) > _MAX_MANIFEST_SOURCES
    ):
        return None
    sources: list[dict[str, str | None]] = []
    roots: list[str] = []
    for row in value["sources"]:
        if not isinstance(row, dict) or set(row) != {
            "task_root", "task_path", "archive_root", "archive_path"
        }:
            return None
        task_root, task_path = row["task_root"], row["task_path"]
        archive_root, archive_path = row["archive_root"], row["archive_path"]
        task_match = _TASK_MOUNT.fullmatch(task_path) if isinstance(task_path, str) else None
        archive_match = _ARCHIVE_MOUNT.fullmatch(archive_path) if isinstance(archive_path, str) else None
        if (
            not isinstance(task_root, str)
            or len(task_root) > 2048
            or not Path(task_root).is_absolute()
            or os.path.normpath(task_root) != task_root
            or task_match is None
            or (archive_root is None) != (archive_path is None)
            or any(_paths_overlap(task_root, previous) for previous in roots)
        ):
            return None
        roots.append(task_root)
        if archive_root is not None and (
            not isinstance(archive_root, str)
            or len(archive_root) > 2048
            or not Path(archive_root).is_absolute()
            or os.path.normpath(archive_root) != archive_root
            or archive_root == task_root
            or archive_match is None
            or archive_match.group("token") != task_match.group("token")
        ):
            return None
        sources.append(
            {
                "task_root": task_root,
                "task_path": task_path,
                "archive_root": archive_root,
                "archive_path": archive_path,
            }
        )
    for row in sources:
        archive_root = row["archive_root"]
        if archive_root is not None and any(
            row["task_root"] != other["task_root"]
            and _paths_overlap(archive_root, other["task_root"])
            for other in sources
        ):
            return None
    return sources


def _docker_mount_readonly(path: Path) -> bool:
    try:
        mountinfo = Path("/proc/self/mountinfo").read_text(
            encoding="utf-8", errors="surrogateescape"
        )
    except (OSError, UnicodeError):
        return False
    if len(mountinfo) > 1_048_576:
        return False
    for line in mountinfo.splitlines():
        fields = line.split()
        separator = fields.index("-") if "-" in fields else -1
        if separator < 6 or len(fields) <= separator + 3 or fields[4] != str(path):
            continue
        return "ro" in fields[5].split(",")
    return False


def _accessible_root(path: Path, *, docker: bool) -> bool:
    try:
        metadata = os.stat(path, follow_symlinks=False)
        flags = os.statvfs(path).f_flag
        if (
            stat.S_ISLNK(metadata.st_mode)
            or not stat.S_ISDIR(metadata.st_mode)
            or not os.access(path, os.R_OK | os.X_OK)
            or os.geteuid() == 0
        ):
            return False
        descriptor = os.open(
            path,
            os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0),
        )
        os.close(descriptor)
        return not docker or (
            bool(flags & getattr(os, "ST_RDONLY", 1)) and _docker_mount_readonly(path)
        )
    except OSError:
        return False


def inspect_tasknotes_source(
    configuration: TaskNotesConfiguration,
    *,
    runtime: Literal["host", "docker"],
    mount_manifest: Path | None = None,
) -> TaskNotesSourceAccess:
    if not configuration.enabled:
        return TaskNotesSourceAccess("disabled", "not_applicable", None)
    if (
        configuration.source_key is None
        or configuration.task_root is None
        or not configuration.has_required_mappings
    ):
        return TaskNotesSourceAccess(
            "configuration_incomplete", "not_applicable", None, "configuration_incomplete"
        )

    archive_root: Path | None = None
    if runtime == "docker":
        manifest = _read_manifest(mount_manifest)
        if manifest is None:
            return TaskNotesSourceAccess(
                "mount_required", "required", None, "task_root_mount_required"
            )
        configured_root = os.path.normpath(configuration.task_root)
        entry = next((row for row in manifest if row["task_root"] == configured_root), None)
        if entry is None:
            return TaskNotesSourceAccess(
                "mount_mismatch", "mismatch", None, "task_root_mount_mismatch"
            )
        root = Path(entry["task_path"] or "")
        if not _accessible_root(root, docker=True):
            return TaskNotesSourceAccess(
                "task_root_unavailable", "unavailable", None, "task_root_mount_unavailable"
            )
        if configuration.dependency_archive_root is not None:
            if os.path.normpath(configuration.dependency_archive_root) != entry["archive_root"]:
                return TaskNotesSourceAccess(
                    "dependency_archive_unavailable",
                    "mounted",
                    None,
                    "dependency_archive_mount_mismatch",
                )
            archive_path = entry["archive_path"]
            if archive_path is None:
                return TaskNotesSourceAccess(
                    "dependency_archive_unavailable",
                    "mounted",
                    None,
                    "dependency_archive_mount_required",
                )
            archive_root = Path(archive_path)
            if not _accessible_root(archive_root, docker=True):
                return TaskNotesSourceAccess(
                    "dependency_archive_unavailable",
                    "mounted",
                    None,
                    "dependency_archive_mount_unavailable",
                )
        return TaskNotesSourceAccess("ready", "mounted", root, archive_root=archive_root)

    root = Path(configuration.task_root)
    if not _accessible_root(root, docker=False):
        return TaskNotesSourceAccess(
            "task_root_unavailable", "not_applicable", None, "task_root_unavailable"
        )
    if configuration.dependency_archive_root is not None:
        archive_root = Path(configuration.dependency_archive_root)
        if not _accessible_root(archive_root, docker=False):
            return TaskNotesSourceAccess(
                "dependency_archive_unavailable",
                "not_applicable",
                None,
                "dependency_archive_unavailable",
            )
    return TaskNotesSourceAccess("ready", "not_applicable", root, archive_root=archive_root)


def _scan_in_child(
    connection: object,
    configuration_json: str,
    runtime: Literal["host", "docker"],
    manifest_path: str | None,
    scope_id: str,
    namespace: str,
    observed_at: str,
) -> None:
    try:
        configuration = TaskNotesConfiguration.model_validate_json(configuration_json)
        access = inspect_tasknotes_source(
            configuration,
            runtime=runtime,
            mount_manifest=Path(manifest_path) if manifest_path is not None else None,
        )
        if access.readiness != "ready" or access.root is None:
            result = {
                "ready": False,
                "readiness": access.readiness,
                "mount_status": access.mount_status,
                "error_code": access.error_code,
            }
        else:
            reader_configuration = configuration.model_copy(
                update={"task_root": str(access.root)}
            )
            scan = TaskNotesReader().read(
                reader_configuration,
                scope_id=scope_id,
                namespace=namespace,
                observed_at=datetime.fromisoformat(observed_at),
                dependency_archive_root=access.archive_root,
            )
            result = {
                "ready": True,
                "complete": scan.complete,
                "diagnostics": scan.diagnostics,
                "files_seen": scan.files_seen,
                "bytes_read": scan.bytes_read,
                "observed_at": scan.observed_at.isoformat(),
                "tasks": [task.model_dump(mode="json") for task in scan.tasks],
                "projects": [project.model_dump(mode="json") for project in scan.projects],
                "project_mappings": [mapping.model_dump(mode="json") for mapping in scan.project_mappings],
            }
        connection.send_bytes(json.dumps(result, separators=(",", ":")).encode("utf-8"))
    except BaseException:
        try:
            connection.send_bytes(
                b'{"ready":false,"readiness":"unavailable","mount_status":"unavailable","error_code":"tasknotes_worker_failed"}'
            )
        except (BrokenPipeError, OSError):
            pass
    finally:
        connection.close()


async def _receive_worker_result(connection: object, process: multiprocessing.Process, timeout: float) -> bytes:
    loop = asyncio.get_running_loop()
    result: asyncio.Future[bytes] = loop.create_future()
    descriptor = connection.fileno()
    frame = bytearray()
    payload_size: int | None = None
    header_size = 4

    def readable() -> None:
        nonlocal payload_size, header_size
        if result.done():
            return
        try:
            while True:
                remaining = 12 + _MAX_WORKER_RESULT_BYTES - len(frame)
                chunk = os.read(descriptor, min(65_536, remaining + 1))
                if not chunk:
                    raise EOFError("TaskNotes worker closed its result pipe")
                frame.extend(chunk)
                if payload_size is None and len(frame) >= 4:
                    length = struct.unpack("!i", frame[:4])[0]
                    if length == -1:
                        header_size = 12
                        if len(frame) < header_size:
                            continue
                        payload_size = struct.unpack("!Q", frame[4:12])[0]
                    elif length < 0:
                        raise ValueError("TaskNotes worker returned an invalid frame")
                    else:
                        header_size = 4
                        payload_size = length
                    if payload_size > _MAX_WORKER_RESULT_BYTES:
                        raise ValueError("TaskNotes worker result exceeds its limit")
                if payload_size is not None:
                    expected_size = header_size + payload_size
                    if len(frame) == expected_size:
                        result.set_result(bytes(frame[header_size:]))
                        return
                    if len(frame) > expected_size:
                        raise ValueError("TaskNotes worker returned trailing frame data")
                if len(frame) > 12 + _MAX_WORKER_RESULT_BYTES:
                    raise ValueError("TaskNotes worker result exceeds its limit")
        except BlockingIOError:
            return
        except BaseException as error:
            if not result.done():
                result.set_exception(error)

    os.set_blocking(descriptor, False)
    loop.add_reader(descriptor, readable)
    try:
        return await asyncio.wait_for(result, timeout=timeout)
    finally:
        loop.remove_reader(descriptor)

class TaskNotesSync:
    """Supervise independent, process-isolated read-only source scans."""

    def __init__(
        self,
        store: SQLiteStore,
        config: AppConfig,
        *,
        interval_seconds: float = 30.0,
        scan_timeout_seconds: float = 25.0,
    ) -> None:
        self._store = store
        self._config = config
        self._interval_seconds = interval_seconds
        self._scan_timeout_seconds = scan_timeout_seconds
        self._stop = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._source_tasks: dict[str, asyncio.Task[None]] = {}
        self._source_locks: dict[str, asyncio.Lock] = {}
        self._source_revisions: dict[str, int] = {}
        self._processes: set[multiprocessing.Process] = set()

    async def start(self) -> None:
        if self._task is None:
            self._stop.clear()
            self._task = asyncio.create_task(self._run(), name="tasknotes-sources")

    async def stop(self) -> None:
        if self._task is None:
            return
        self._stop.set()
        self._task.cancel()
        await asyncio.gather(self._task, return_exceptions=True)
        tasks = tuple(self._source_tasks.values())
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        for process in tuple(self._processes):
            self._terminate_process(process)
        self._source_tasks.clear()
        self._source_revisions.clear()
        self._task = None

    async def _run(self) -> None:
        while not self._stop.is_set():
            try:
                configurations = await asyncio.to_thread(
                    self._store.tasknotes_configurations
                )
                by_id = {
                    stored.integration_id: stored for stored in configurations
                }
                cancelled: list[tuple[str, asyncio.Task[None]]] = []
                for integration_id, existing in tuple(self._source_tasks.items()):
                    stored = by_id.get(integration_id)
                    if existing.done():
                        self._source_tasks.pop(integration_id, None)
                        self._source_revisions.pop(integration_id, None)
                    elif (
                        stored is None
                        or not stored.configuration.enabled
                        or self._source_revisions.get(integration_id)
                        != stored.revision
                    ):
                        existing.cancel()
                        cancelled.append((integration_id, existing))
                for integration_id, existing in cancelled:
                    await asyncio.gather(existing, return_exceptions=True)
                    if self._source_tasks.get(integration_id) is existing:
                        self._source_tasks.pop(integration_id, None)
                        self._source_revisions.pop(integration_id, None)

                for stored in configurations:
                    if not stored.configuration.enabled:
                        continue
                    existing = self._source_tasks.get(stored.integration_id)
                    if existing is None:
                        self._source_revisions[stored.integration_id] = stored.revision
                        self._source_tasks[stored.integration_id] = asyncio.create_task(
                            self._run_source(stored.integration_id),
                            name=f"tasknotes-{stored.integration_id}",
                        )
            except Exception as error:
                logger.warning("TaskNotes source discovery failed (%s)", type(error).__name__)
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=1.0)
            except TimeoutError:
                pass

    async def _run_source(self, integration_id: str) -> None:
        loop = asyncio.get_running_loop()
        while not self._stop.is_set():
            cycle_started = loop.time()
            stored = await asyncio.to_thread(
                self._store.tasknotes_configuration, integration_id
            )
            if stored is None or not stored.configuration.enabled:
                return
            try:
                await self._sync_source_once(stored)
            except asyncio.CancelledError:
                raise
            except Exception as error:
                logger.warning("TaskNotes source refresh failed (%s)", type(error).__name__)
            delay = max(
                0.0, cycle_started + self._interval_seconds - loop.time()
            )
            if delay:
                try:
                    await asyncio.wait_for(self._stop.wait(), timeout=delay)
                except TimeoutError:
                    pass
            else:
                await asyncio.sleep(0)

    async def sync_once(self, integration_id: str | None = None) -> None:
        """Run one source or all currently enabled sources without serializing them."""
        if integration_id is not None:
            stored = await asyncio.to_thread(
                self._store.tasknotes_configuration, integration_id
            )
            if stored is not None:
                await self._sync_source_once(stored)
            return
        configurations = await asyncio.to_thread(self._store.tasknotes_configurations)
        await asyncio.gather(
            *(
                self._sync_source_once(stored)
                for stored in configurations
                if stored.configuration.enabled
            )
        )

    async def _sync_source_once(self, stored: StoredTaskNotesConfiguration) -> None:
        lock = self._source_locks.setdefault(stored.integration_id, asyncio.Lock())
        async with lock:
            attempted_at = self._now()
            previous = await asyncio.to_thread(
                self._store.task_source_states,
                stored.configuration.source_key or "tasknotes",
                stored.scope_id,
                attempted_at,
            )
            previous_state = next(
                (state for state in previous if state.connection_id == self._connection_id(stored.configuration)),
                None,
            )
            pending = SourceState(
                connection_id=self._connection_id(stored.configuration),
                account_id=stored.configuration.source_key or "tasknotes",
                capability="tasks",
                scope=stored.scope_id,
                phase=SourcePhase.PENDING,
                last_attempt_at=attempted_at,
                last_success_at=previous_state.last_success_at if previous_state else None,
                stale=previous_state.last_success_at is not None if previous_state else False,
            )
            current = await asyncio.to_thread(
                self._store.reconcile_tasks,
                (),
                (),
                (),
                [pending],
                account_id=pending.account_id,
                namespace=stored.namespace,
                scope=stored.scope_id,
                complete=False,
                tasknotes_integration_id=stored.integration_id,
                tasknotes_revision=stored.revision,
                require_current_tasknotes_scope=True,
            )
            if not current:
                return
            try:
                result = await self._scan(stored, attempted_at)
            except TimeoutError:
                await self._save_failure(stored, "tasknotes_scan_timeout", attempted_at)
                return
            except asyncio.CancelledError:
                raise
            except Exception as error:
                logger.warning("TaskNotes source worker failed (%s)", type(error).__name__)
                await self._save_failure(stored, "tasknotes_worker_failed", attempted_at)
                return

            if not result.get("ready"):
                await self._save_failure(
                    stored,
                    str(result.get("error_code") or "tasknotes_source_unavailable"),
                    attempted_at,
                )
                return
            if not result.get("complete"):
                diagnostics = result.get("diagnostics")
                code = diagnostics[0] if isinstance(diagnostics, list) and diagnostics else "tasknotes_read_incomplete"
                await self._save_failure(stored, str(code), attempted_at)
                return

            tasks = [Task.model_validate(value) for value in result["tasks"]]
            projects = [Project.model_validate(value) for value in result["projects"]]
            project_mappings = [
                TaskProjectMapping.model_validate(value)
                for value in result["project_mappings"]
            ]
            state = SourceState(
                connection_id=self._connection_id(stored.configuration),
                account_id=stored.configuration.source_key or "tasknotes",
                capability="tasks",
                scope=stored.scope_id,
                phase=SourcePhase.READY,
                last_attempt_at=attempted_at,
                last_success_at=datetime.fromisoformat(result["observed_at"]),
                stale=False,
            )
            await asyncio.to_thread(
                self._store.reconcile_tasks,
                tasks,
                projects,
                project_mappings,
                [state],
                account_id=state.account_id,
                namespace=stored.namespace,
                scope=stored.scope_id,
                complete=True,
                tasknotes_integration_id=stored.integration_id,
                tasknotes_revision=stored.revision,
                require_current_tasknotes_scope=True,
            )

    async def _scan(
        self, stored: StoredTaskNotesConfiguration, attempted_at: datetime
    ) -> dict[str, object]:
        context = multiprocessing.get_context("spawn")
        receive, send = context.Pipe(duplex=False)
        process = context.Process(
            target=_scan_in_child,
            args=(
                send,
                stored.configuration.model_dump_json(),
                self._config.tasknotes_runtime,
                str(self._config.tasknotes_mount_manifest)
                if self._config.tasknotes_mount_manifest is not None
                else None,
                stored.scope_id,
                stored.namespace,
                attempted_at.isoformat(),
            ),
            name=f"tasknotes-reader-{stored.integration_id}",
            daemon=False,
        )
        try:
            process.start()
        except BaseException:
            receive.close()
            send.close()
            raise
        send.close()
        self._processes.add(process)
        try:
            raw = await _receive_worker_result(
                receive, process, self._scan_timeout_seconds
            )
            process.join(timeout=1.0)
            if process.is_alive():
                self._terminate_process(process)
                raise RuntimeError("TaskNotes worker did not exit after returning")
            result = json.loads(raw)
            if not isinstance(result, dict):
                raise ValueError("TaskNotes worker returned invalid data")
            return result
        finally:
            receive.close()
            if process.is_alive():
                self._terminate_process(process)
            if not process.is_alive():
                process.close()
            self._processes.discard(process)

    @staticmethod
    def _terminate_process(process: multiprocessing.Process) -> None:
        if process.is_alive():
            process.terminate()
            process.join(timeout=1.0)
        if process.is_alive():
            process.kill()
            process.join(timeout=1.0)
        if process.is_alive():
            logger.error("TaskNotes reader process could not be reaped")

    async def _save_failure(
        self,
        stored: StoredTaskNotesConfiguration,
        error_code: str,
        attempted_at: datetime,
    ) -> None:
        previous = await asyncio.to_thread(
            self._store.task_source_states,
            stored.configuration.source_key or "tasknotes",
            stored.scope_id,
            attempted_at,
        )
        previous_state = next(
            (state for state in previous if state.connection_id == self._connection_id(stored.configuration)),
            None,
        )
        state = SourceState(
            connection_id=self._connection_id(stored.configuration),
            account_id=stored.configuration.source_key or "tasknotes",
            capability="tasks",
            scope=stored.scope_id,
            phase=SourcePhase.ERROR,
            last_attempt_at=attempted_at,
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
            namespace=stored.namespace,
            scope=stored.scope_id,
            complete=False,
            tasknotes_integration_id=stored.integration_id,
            tasknotes_revision=stored.revision,
            require_current_tasknotes_scope=True,
        )

    @staticmethod
    def _connection_id(configuration: TaskNotesConfiguration) -> str:
        return f"tasknotes:{configuration.source_key or 'source'}"

    @staticmethod
    def _now() -> datetime:
        return datetime.now(UTC)
