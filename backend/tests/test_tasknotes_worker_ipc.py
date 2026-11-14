from __future__ import annotations

import asyncio
import json
import multiprocessing
import os
from datetime import UTC, datetime
from pathlib import Path
import signal
import struct
import tempfile
import unittest
from unittest.mock import patch
from app.config import AppConfig
from app.domain.tasknotes import TaskNotesConfiguration, tasknotes_v1_mappings
from app.persistence.sqlite import SQLiteStore
from app.integrations.tasknotes.service import (
    TaskNotesSync,
    _receive_worker_result,
    _scan_in_child,
)


_REAL_SCAN_IN_CHILD = _scan_in_child
def _scan_with_stalled_source_a(
    connection,
    configuration_json: str,
    runtime: str,
    manifest_path: str | None,
    scope_id: str,
    namespace: str,
    observed_at: str,
) -> None:
    configuration = json.loads(configuration_json)
    if configuration.get("source_key") == "source-a":
        marker = Path(os.environ["TASKNOTES_IPC_STALL_MARKER"])
        marker.write_text("stalled", encoding="utf-8")
        os.write(connection.fileno(), struct.pack("!i", 1_000_000) + b"x")
        os.kill(os.getpid(), signal.SIGSTOP)
        return
    _REAL_SCAN_IN_CHILD(
        connection,
        configuration_json,
        runtime,
        manifest_path,
        scope_id,
        namespace,
        observed_at,
    )


NOW = "2026-11-13T09:00:00+00:00"


def _stall_after_partial_frame(connection) -> None:
    os.write(connection.fileno(), struct.pack("!i", 1_000_000) + b"x")
    os.kill(os.getpid(), signal.SIGSTOP)


class TaskNotesWorkerIPCTests(unittest.TestCase):
    def test_partial_pipe_frame_times_out_without_blocking_the_event_loop(self) -> None:
        context = multiprocessing.get_context("spawn")
        receive, send = context.Pipe(duplex=False)
        process = context.Process(target=_stall_after_partial_frame, args=(send,))
        process.start()
        send.close()
        try:
            with self.assertRaises(TimeoutError):
                asyncio.run(_receive_worker_result(receive, process, 0.25))
        finally:
            receive.close()
            if process.is_alive():
                process.kill()
            process.join(timeout=1)
            if process.is_alive():
                process.kill()
                process.join(timeout=1)
            self.assertFalse(process.is_alive())
            process.close()

    def test_stalled_source_is_reaped_on_lifecycle_stop_while_peer_reaches_ready(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            source_a_root = root / "Source A"
            source_b_root = root / "Source B"
            source_a_root.mkdir()
            source_b_root.mkdir()
            (source_b_root / "ready.md").write_text(
                "---\ntags: [task]\nstatus: to-do\n---\nSynthetic B body",
                encoding="utf-8",
            )
            database = root / "brief.sqlite3"
            store = SQLiteStore(database)
            store.initialize()
            source_a = store.create_tasknotes_configuration(
                "source-a",
                TaskNotesConfiguration(
                    enabled=True,
                    source_key="source-a",
                    task_root=str(source_a_root),
                    mappings=tasknotes_v1_mappings("Europe/Warsaw"),
                ),
                preset_version="tasknotes-v1",
            )
            source_b = store.create_tasknotes_configuration(
                "source-b",
                TaskNotesConfiguration(
                    enabled=True,
                    source_key="source-b",
                    task_root=str(source_b_root),
                    mappings=tasknotes_v1_mappings("Europe/Warsaw"),
                ),
                preset_version="tasknotes-v1",
            )
            sync = TaskNotesSync(
                store,
                AppConfig(sqlite_path=database, tasknotes_runtime="host"),
                scan_timeout_seconds=30.0,
            )
            marker = root / "source-a-stalled"
            terminated: list[tuple[int | None, int | None, bool]] = []
            original_terminate = TaskNotesSync._terminate_process

            def record_termination(process) -> None:
                original_terminate(process)
                terminated.append((process.pid, process.exitcode, process.is_alive()))

            async def run_supervisor() -> None:
                await sync.start()
                try:
                    loop = asyncio.get_running_loop()
                    deadline = loop.time() + 10.0
                    while loop.time() < deadline:
                        a_states = await asyncio.to_thread(
                            store.task_source_states,
                            "source-a",
                            source_a.scope_id,
                            datetime.now(UTC),
                        )
                        b_states = await asyncio.to_thread(
                            store.task_source_states,
                            "source-b",
                            source_b.scope_id,
                            datetime.now(UTC),
                        )
                        if marker.exists() and b_states and b_states[0].phase.value == "ready":
                            break
                        await asyncio.sleep(0.02)
                    self.assertTrue(marker.exists())
                    self.assertTrue(b_states)
                    self.assertEqual(b_states[0].phase.value, "ready")
                    self.assertTrue(a_states)
                    self.assertEqual(a_states[0].phase.value, "pending")
                    await asyncio.wait_for(sync.stop(), timeout=2.0)
                finally:
                    await sync.stop()

            with (
                patch.dict(os.environ, {"TASKNOTES_IPC_STALL_MARKER": str(marker)}),
                patch(
                    "app.integrations.tasknotes.service._scan_in_child",
                    _scan_with_stalled_source_a,
                ),
                patch.object(
                    TaskNotesSync, "_terminate_process", side_effect=record_termination
                ),
            ):
                asyncio.run(run_supervisor())

            self.assertFalse(sync._processes)
            self.assertTrue(terminated)
            self.assertTrue(all(exitcode is not None and not alive for _, exitcode, alive in terminated))

    def test_large_task_body_crosses_supervised_reader_process_intact(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            task_root = root / "Tasks"
            task_root.mkdir()
            body = "synthetic body " + "x" * 900_000
            (task_root / "large.md").write_text(
                f"---\ntags: [task]\nstatus: to-do\n---\n{body}",
                encoding="utf-8",
            )
            database = root / "brief.sqlite3"
            store = SQLiteStore(database)
            store.initialize()
            configuration = TaskNotesConfiguration(
                enabled=True,
                source_key="ipc-source",
                task_root=str(task_root),
                mappings=tasknotes_v1_mappings("Europe/Warsaw"),
            )
            stored = store.create_tasknotes_configuration(
                "ipc-source",
                configuration,
                preset_version="tasknotes-v1",
            )
            sync = TaskNotesSync(
                store,
                AppConfig(sqlite_path=database, tasknotes_runtime="host"),
            )

            result = asyncio.run(sync._scan(stored, datetime.fromisoformat(NOW)))

            self.assertTrue(result["ready"])
            self.assertTrue(result["complete"])
            self.assertEqual(result["tasks"][0]["description"], body)
            self.assertFalse(sync._processes)


if __name__ == "__main__":
    unittest.main()
