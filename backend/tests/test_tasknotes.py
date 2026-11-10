from __future__ import annotations

import asyncio
from datetime import UTC, datetime
import os
from pathlib import Path
import tempfile
import unittest
from urllib.parse import urlsplit
from unittest.mock import patch

from pydantic import ValidationError

from app.config import AppConfig
from app.daily_brief.service import compose_daily_brief
from app.domain.common import DateValue, SourcePhase, SourceState, entity_id
from app.domain.tasknotes import TaskNotesConfiguration
from app.domain.tasks import TaskPriority, TaskStatus
from app.integrations.tasknotes.reader import TaskNotesReader
from app.integrations.tasknotes.service import TaskNotesSync
from app.persistence.sqlite import SQLiteStore


NOW = datetime(2026, 11, 7, 9, tzinfo=UTC)


class TaskNotesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name) / "tasks"
        self.root.mkdir()
        self.reader = TaskNotesReader()

    @staticmethod
    def mappings() -> dict[str, object]:
        return {
            "task_detection_method": "property",
            "task_marker_property": "type",
            "task_marker_value": "task",
            "title_mode": "frontmatter",
            "title_property": "title",
            "status_property": "status",
            "status_values": {
                "Todo": "todo",
                "Doing": "in_progress",
                "Done": "done",
                "Canceled": "canceled",
            },
            "completed_status_values": ["Done", "Canceled"],
            "blocked_property": "blocked",
            "priority_property": "priority",
            "priority_values": {"Low": "low", "Normal": "normal", "High": "high"},
            "tags_property": "tags",
            "deadline_property": "due",
            "planned_for_property": "planned",
            "opportunity_for_property": "opportunity",
            "date_mode": "date_only",
            "project_property": "project",
            "dependencies_property": "blockedBy",
            "dependency_mode": "unresolved_only",
            "recurrence_property": "recurrence",
            "recurrence_mode": "reject_nonempty",
        }

    @classmethod
    def configuration(
        cls,
        root: Path,
        *,
        mappings: dict[str, object] | None = None,
        **updates: object,
    ) -> TaskNotesConfiguration:
        values: dict[str, object] = {
            "enabled": True,
            "source_key": "fixture-source",
            "task_root": str(root),
            "archive_relative_path": "Archive",
            "excluded_relative_paths": ["Templates"],
            "vault_name": "Synthetic Vault",
            "source_relative_prefix": "Tasks",
            "installed_version": "fixture",
            "mappings": mappings if mappings is not None else cls.mappings(),
        }
        values.update(updates)
        return TaskNotesConfiguration.model_validate(values)

    @staticmethod
    def document(
        *,
        title: str = "Review proposal",
        status: str = "Doing",
        priority: str = "High",
        blocked: str = "false",
        due: str = "2026-11-07",
        recurrence: str = "null",
        dependencies: str = "[]",
        body: str = "Synthetic task body.",
    ) -> str:
        return (
            "---\n"
            "type: task\n"
            f"title: {title}\n"
            f"status: {status}\n"
            f"priority: {priority}\n"
            f"due: {due}\n"
            "planned: 2026-11-07\n"
            "opportunity: 2026-11-08\n"
            "tags: [focus, planning]\n"
            'project: "[[Project Alpha]]"\n'
            f"blocked: {blocked}\n"
            f"blockedBy: {dependencies}\n"
            f"recurrence: {recurrence}\n"
            "---\n"
            f"{body}"
        )

    def write_task(self, relative_path: str, **values: str) -> Path:
        path = self.root / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.document(**values), encoding="utf-8")
        return path

    def test_explicit_mapping_reads_metadata_body_project_and_safe_source_link(self) -> None:
        self.write_task("Inbox/plan.md")
        (self.root / "Archive").mkdir()
        (self.root / "Archive/ignored.md").write_text("not valid YAML: [", encoding="utf-8")
        (self.root / "Templates").mkdir()
        (self.root / "Templates/ignored.md").write_text("not valid YAML: [", encoding="utf-8")
        configuration = self.configuration(self.root)

        scan = self.reader.read(configuration, scope_id="scope-a", observed_at=NOW)

        self.assertTrue(scan.complete, scan.diagnostics)
        self.assertEqual(scan.files_seen, 1)
        self.assertEqual(len(scan.tasks), 1)
        task = scan.tasks[0]
        self.assertEqual(task.title, "Review proposal")
        self.assertEqual(task.status, TaskStatus.IN_PROGRESS)
        self.assertEqual(task.source_status, "Doing")
        self.assertEqual(task.priority, TaskPriority.HIGH)
        self.assertEqual(task.deadline, DateValue(value=NOW.date()))
        self.assertEqual(task.planned_for, NOW.date())
        self.assertEqual(task.opportunity_for, NOW.date().replace(day=8))
        self.assertEqual(task.tags, ["focus", "planning"])
        self.assertEqual(task.source_location, "Inbox/plan.md")
        self.assertEqual(task.source.external_id, "plan.md")
        self.assertEqual(task.source_collection_ref, "scope-a")
        self.assertEqual(task.description, "Synthetic task body.")
        self.assertEqual(task.id, entity_id(task.source))
        self.assertEqual(len(scan.projects), 1)
        self.assertEqual(scan.projects[0].name, "Project Alpha")
        self.assertEqual(
            urlsplit(task.source.source_url or "").query,
            "vault=Synthetic%20Vault&file=Tasks%2FInbox%2Fplan.md",
        )

    def test_explicit_null_priority_preserves_the_source_value(self) -> None:
        mappings = self.mappings()
        mappings["priority_values"] = {**mappings["priority_values"], "none": None}
        self.write_task("Inbox/unset.md", priority="none")

        scan = self.reader.read(
            self.configuration(self.root, mappings=mappings),
            scope_id="scope-unset-priority",
            observed_at=NOW,
        )

        self.assertTrue(scan.complete, scan.diagnostics)
        self.assertIsNone(scan.tasks[0].priority)
        self.assertEqual(scan.tasks[0].source_priority, "none")

    def test_unknown_priority_is_distinct_from_configured_unset(self) -> None:
        mappings = self.mappings()
        mappings["priority_values"] = {**mappings["priority_values"], "none": None}
        self.write_task("Inbox/unmapped.md", priority="unset")

        scan = self.reader.read(
            self.configuration(self.root, mappings=mappings),
            scope_id="scope-unknown-priority",
            observed_at=NOW,
        )

        self.assertFalse(scan.complete)
        self.assertIn("unknown_priority", scan.diagnostics)
        self.assertEqual(scan.tasks, ())

    def test_blocked_status_maps_to_backlog_without_reclassifying_done(self) -> None:
        mappings = self.mappings()
        mappings["status_values"] = {
            **mappings["status_values"],
            "Blocked": "backlog",
        }
        mappings["blocked_status_values"] = ["Blocked"]
        self.write_task("Inbox/blocked.md", status="Blocked")
        self.write_task("Inbox/done.md", status="Done")

        scan = self.reader.read(
            self.configuration(self.root, mappings=mappings),
            scope_id="scope-blocked-status",
            observed_at=NOW,
        )

        self.assertTrue(scan.complete, scan.diagnostics)
        tasks = {task.source.external_id: task for task in scan.tasks}
        self.assertEqual(tasks["blocked.md"].status, TaskStatus.BACKLOG)
        self.assertTrue(tasks["blocked.md"].blocked)
        self.assertEqual(tasks["done.md"].status, TaskStatus.DONE)
        self.assertFalse(tasks["done.md"].blocked)
        database = Path(self.temporary.name) / "blocked-status.sqlite3"
        store = SQLiteStore(database)
        store.initialize()
        scope = "scope-blocked-status"
        store.reconcile_tasks(
            scan.tasks,
            scan.projects,
            scan.project_mappings,
            [
                SourceState(
                    connection_id="tasknotes:fixture-source",
                    account_id="fixture-source",
                    capability="tasks",
                    scope=scope,
                    phase=SourcePhase.READY,
                    last_attempt_at=NOW,
                    last_success_at=NOW,
                )
            ],
            account_id="fixture-source",
            namespace="tasknotes",
            scope=scope,
            complete=True,
        )
        brief = compose_daily_brief(
            AppConfig(sqlite_path=database, timezone="Europe/Warsaw"),
            store,
        )
        today_ids = {item.id for item in brief.tasks.data.today}
        self.assertIn(tasks["blocked.md"].id, today_ids)
        self.assertNotIn(tasks["done.md"].id, today_ids)

    def test_blocked_status_mapping_must_be_backlog_and_not_completed(self) -> None:
        mappings = self.mappings()
        mappings["status_values"] = {
            **mappings["status_values"],
            "Blocked": "todo",
        }
        mappings["blocked_status_values"] = ["Blocked"]

        with self.assertRaises(ValidationError):
            self.configuration(self.root, mappings=mappings)

        mappings["status_values"]["Blocked"] = "backlog"
        mappings["completed_status_values"] = ["Blocked", "Done", "Canceled"]
        with self.assertRaises(ValidationError):
            self.configuration(self.root, mappings=mappings)


    def test_property_detection_preserves_exact_bodies_across_buffer_boundaries(self) -> None:
        expected: dict[str, str] = {}
        for name, size in (("small", 300), ("medium", 20_000), ("large", 70_000)):
            body = f"{name}:" + ("x" * size)
            path = self.root / f"{name}.md"
            path.write_text(self.document(title=name, body=body), encoding="utf-8")
            expected[path.name] = body

        scan = self.reader.read(self.configuration(self.root), scope_id="scope-body", observed_at=NOW)

        self.assertTrue(scan.complete, scan.diagnostics)
        self.assertEqual(
            {task.source.external_id: task.description for task in scan.tasks},
            expected,
        )

    def test_large_note_set_does_not_require_one_open_descriptor_per_file(self) -> None:
        for index in range(320):
            path = self.root / f"task-{index:04}.md"
            path.write_text(self.document(title=f"Task {index}", body="Body."), encoding="utf-8")

        scan = self.reader.read(self.configuration(self.root), scope_id="scope-large", observed_at=NOW)

        self.assertTrue(scan.complete, scan.diagnostics)
        self.assertEqual(len(scan.tasks), 320)

    def test_repeated_scans_do_not_leak_directory_descriptors(self) -> None:
        self.write_task("Inbox/plan.md")
        configuration = self.configuration(self.root)
        descriptor_directory = Path("/proc/self/fd") if Path("/proc/self/fd").is_dir() else Path("/dev/fd")
        if not descriptor_directory.is_dir():
            self.skipTest("this platform does not expose an open-descriptor directory")
        before = len(os.listdir(descriptor_directory))

        for index in range(40):
            scan = self.reader.read(configuration, scope_id=f"scope-{index}", observed_at=NOW)
            self.assertTrue(scan.complete, scan.diagnostics)

        after = len(os.listdir(descriptor_directory))
        self.assertLessEqual(after, before + 1)

    def test_recurrence_and_out_of_scope_dependency_make_scan_incomplete(self) -> None:
        path = self.write_task("Inbox/plan.md", recurrence='"FREQ=DAILY"')
        configuration = self.configuration(self.root)

        recurrence_scan = self.reader.read(configuration, scope_id="scope-recurrence", observed_at=NOW)
        self.assertFalse(recurrence_scan.complete)
        self.assertIn("recurrence_unsupported", recurrence_scan.diagnostics)

        path.write_text(
            self.document(
                recurrence="null",
                dependencies='[{uid: "[[../../Outside]]", reltype: FINISHTOSTART}]',
            ),
            encoding="utf-8",
        )
        dependency_scan = self.reader.read(configuration, scope_id="scope-dependency", observed_at=NOW)
        self.assertFalse(dependency_scan.complete)
        self.assertIn("dependency_out_of_scope", dependency_scan.diagnostics)

    def test_archive_dependencies_use_frontmatter_only_and_preserve_inbox_identity(self) -> None:
        archive_root = Path(self.temporary.name) / "archive"
        archive_root.mkdir()
        done_frontmatter = b"---\ntype: task\nstatus: Done\n---\n"
        open_frontmatter = b"---\ntype: task\nstatus: Doing\n---\n"
        hostile_body = b"\x00Archive body must never be read or cached." + b"x" * (3 * 1024 * 1024)
        (archive_root / "Archived Done.md").write_bytes(done_frontmatter + hostile_body)
        (archive_root / "Archived Open.md").write_bytes(open_frontmatter + hostile_body)
        self.write_task(
            "Inbox/blocked-by-inbox.md",
            dependencies='[{uid: "[[Inbox Blocker]]", reltype: FINISHTOSTART}]',
        )
        self.write_task("Inbox/Inbox Blocker.md", status="Todo")
        self.write_task(
            "Inbox/ready-after-inbox.md",
            dependencies='[{uid: "[[Inbox Done]]", reltype: FINISHTOSTART}]',
        )
        self.write_task("Inbox/Inbox Done.md", status="Done")
        self.write_task(
            "Inbox/ready-after-archive.md",
            dependencies='[{uid: "[[Archived Done]]", reltype: FINISHTOSTART}]',
        )
        self.write_task(
            "Inbox/blocked-by-archive.md",
            dependencies='[{uid: "[[Archived Open]]", reltype: FINISHTOSTART}]',
        )
        configuration = self.configuration(
            self.root,
            dependency_archive_root=str(archive_root),
            dependency_archive_prefix="Archive",
        )
        archive_files = {
            "Archived Done.md": archive_root / "Archived Done.md",
            "Archived Open.md": archive_root / "Archived Open.md",
        }
        read_archive_data = {
            (path.stat().st_dev, path.stat().st_ino): bytearray()
            for path in archive_files.values()
        }
        original_read = os.read

        def observe_archive_reads(fd: int, count: int) -> bytes:
            chunk = original_read(fd, count)
            try:
                metadata = os.fstat(fd)
            except OSError:
                return chunk
            archive_bytes = read_archive_data.get((metadata.st_dev, metadata.st_ino))
            if archive_bytes is not None:
                archive_bytes.extend(chunk)
            return chunk

        with patch("app.integrations.tasknotes.reader.os.read", side_effect=observe_archive_reads):
            scan = self.reader.read(configuration, scope_id="scope-archive", observed_at=NOW)

        for filename, frontmatter in (
            ("Archived Done.md", done_frontmatter),
            ("Archived Open.md", open_frontmatter),
        ):
            metadata = archive_files[filename].stat()
            self.assertEqual(
                read_archive_data[(metadata.st_dev, metadata.st_ino)],
                frontmatter,
            )

        self.assertTrue(scan.complete, scan.diagnostics)
        self.assertLess(scan.bytes_read, 1024 * 1024)
        tasks = {task.source.external_id: task for task in scan.tasks}
        self.assertTrue(tasks["blocked-by-inbox.md"].blocked)
        self.assertFalse(tasks["ready-after-inbox.md"].blocked)
        self.assertFalse(tasks["ready-after-archive.md"].blocked)
        self.assertTrue(tasks["blocked-by-archive.md"].blocked)
        self.assertEqual(len(tasks), 6)
        self.assertTrue(all(task.description == "Synthetic task body." for task in tasks.values()))

        database = Path(self.temporary.name) / "archive.sqlite3"
        store = SQLiteStore(database)
        store.initialize()
        store.reconcile_tasks(
            scan.tasks,
            scan.projects,
            scan.project_mappings,
            [SourceState(
                connection_id="tasknotes:fixture-source",
                account_id="fixture-source",
                capability="tasks",
                scope="scope-archive",
                phase=SourcePhase.READY,
                last_attempt_at=NOW,
                last_success_at=NOW,
            )],
            account_id="fixture-source",
            namespace="tasknotes",
            scope="scope-archive",
            complete=True,
        )
        cached = store.read_snapshot(NOW).tasks.items
        self.assertEqual(len(cached), 6)
        cached_details = [
            store.read_task_detail(task.id, NOW)
            for task in scan.tasks
        ]
        self.assertTrue(all(detail is not None for detail in cached_details))
        self.assertTrue(
            all(
                detail is not None and detail.description == "Synthetic task body."
                for detail in cached_details
            )
        )

    def test_archive_lookup_resolves_unicode_variants_without_normalizing_task_identity(self) -> None:
        import unicodedata

        archive_root = Path(self.temporary.name) / "archive"
        archive_root.mkdir()
        decomposed = unicodedata.normalize("NFD", "Café")
        archive_decomposed = unicodedata.normalize("NFD", "Résumé")
        (archive_root / f"{archive_decomposed}.md").write_text(
            "---\ntype: task\nstatus: Done\n---\nPrivate archive body.\n",
            encoding="utf-8",
        )
        archive_nfc_path = archive_root / "Résumé.md"
        try:
            os.link(archive_root / f"{archive_decomposed}.md", archive_nfc_path)
        except FileExistsError:
            pass
        archive_nfd_stat = (archive_root / f"{archive_decomposed}.md").stat()
        archive_nfc_stat = archive_nfc_path.stat()
        self.assertEqual(
            (archive_nfd_stat.st_dev, archive_nfd_stat.st_ino),
            (archive_nfc_stat.st_dev, archive_nfc_stat.st_ino),
        )
        self.write_task(
            "Inbox/depends.md",
            dependencies='[{uid: "[[Résumé]]", reltype: FINISHTOSTART}]',
        )
        self.write_task("Inbox/Café.md")
        self.write_task(f"Inbox/{decomposed}.md")
        expected_inbox_names = {
            path.name
            for path in (self.root / "Inbox").iterdir()
            if path.is_file()
        }

        scan = self.reader.read(
            self.configuration(
                self.root,
                dependency_archive_root=str(archive_root),
                dependency_archive_prefix="Archive",
            ),
            scope_id="scope-unicode-archive",
            observed_at=NOW,
        )

        self.assertTrue(scan.complete, scan.diagnostics)
        self.assertFalse(next(task for task in scan.tasks if task.source.external_id == "depends.md").blocked)
        expected_ids = {"depends.md", *expected_inbox_names}
        self.assertEqual(
            {task.source.external_id for task in scan.tasks},
            expected_ids,
        )
        self.assertEqual(len({task.id for task in scan.tasks}), len(expected_ids))

    def test_unavailable_or_unknown_archive_dependency_is_incomplete(self) -> None:
        archive_root = Path(self.temporary.name) / "archive"
        archive_root.mkdir()
        self.write_task(
            "Inbox/plan.md",
            dependencies='[{uid: "[[Missing Note]]", reltype: FINISHTOSTART}]',
        )
        configuration = self.configuration(
            self.root,
            dependency_archive_root=str(archive_root),
            dependency_archive_prefix="Archive",
        )

        missing = self.reader.read(configuration, scope_id="scope-archive-missing", observed_at=NOW)

        self.assertFalse(missing.complete)
        self.assertIn("unresolved_dependency", missing.diagnostics)

        (archive_root / "Missing Note.md").write_text(
            "---\ntype: task\nstatus: not-a-configured-status\n---\nIgnored body.\n",
            encoding="utf-8",
        )
        unknown = self.reader.read(configuration, scope_id="scope-archive-unknown", observed_at=NOW)
        self.assertFalse(unknown.complete)
        self.assertIn("dependency_status_unknown", unknown.diagnostics)

    def test_archive_tag_recognition_does_not_read_body_for_task_marker(self) -> None:
        archive_root = Path(self.temporary.name) / "archive"
        archive_root.mkdir()
        tagged_path = archive_root / "Tagged.md"
        tagged_path.write_text(
            "---\nstatus: Done\n---\n#focus is only in the body.\n",
            encoding="utf-8",
        )
        self.write_task(
            "Inbox/plan.md",
            dependencies='[{uid: "[[Tagged]]", reltype: FINISHTOSTART}]',
        )
        mappings = self.mappings()
        mappings.update(
            {
                "task_detection_method": "tag",
                "task_tag": "focus",
                "task_marker_property": None,
                "task_marker_value": None,
            }
        )

        configuration = self.configuration(
            self.root,
            mappings=mappings,
            dependency_archive_root=str(archive_root),
            dependency_archive_prefix="Archive",
        )
        scan = self.reader.read(
            configuration,
            scope_id="scope-archive-tag-recognition",
            observed_at=NOW,
        )

        self.assertFalse(scan.complete)
        self.assertIn("dependency_task_unrecognized", scan.diagnostics)
        tagged_path.write_text(
            "---\ntags: [focus]\nstatus: Done\n---\n#focus is also in the body.\n",
            encoding="utf-8",
        )
        recognized = self.reader.read(
            configuration,
            scope_id="scope-archive-tag-recognized",
            observed_at=NOW,
        )
        self.assertTrue(recognized.complete, recognized.diagnostics)
        self.assertFalse(recognized.tasks[0].blocked)

    def test_archive_unreadable_target_is_incomplete(self) -> None:
        from app.integrations.tasknotes import reader as tasknotes_reader

        archive_root = Path(self.temporary.name) / "archive"
        archive_root.mkdir()
        (archive_root / "Unreadable.md").write_text(
            "---\ntype: task\nstatus: Done\n---\n",
            encoding="utf-8",
        )
        self.write_task(
            "Inbox/plan.md",
            dependencies='[{uid: "[[Unreadable]]", reltype: FINISHTOSTART}]',
        )
        configuration = self.configuration(
            self.root,
            dependency_archive_root=str(archive_root),
            dependency_archive_prefix="Archive",
        )
        original_open = tasknotes_reader._open_archive_file

        def reject_target(root_fd: int, relative_path: str):
            if relative_path == "Unreadable.md":
                raise PermissionError("synthetic unreadable target")
            return original_open(root_fd, relative_path)

        with patch(
            "app.integrations.tasknotes.reader._open_archive_file",
            side_effect=reject_target,
        ):
            scan = self.reader.read(configuration, scope_id="scope-archive-unreadable", observed_at=NOW)

        self.assertFalse(scan.complete)
        self.assertIn("dependency_archive_unreadable", scan.diagnostics)

    def test_ambiguous_unicode_archive_targets_are_incomplete(self) -> None:
        import unicodedata

        archive_root = Path(self.temporary.name) / "archive"
        archive_root.mkdir()
        composed = "Résumé"
        decomposed = unicodedata.normalize("NFD", composed)
        composed_path = archive_root / f"{composed}.md"
        decomposed_path = archive_root / f"{decomposed}.md"
        composed_path.write_text(
            "---\ntype: task\nstatus: Done\n---\n",
            encoding="utf-8",
        )
        decomposed_path.write_text(
            "---\ntype: task\nstatus: Doing\n---\n",
            encoding="utf-8",
        )
        composed_stat = composed_path.stat()
        decomposed_stat = decomposed_path.stat()
        if (composed_stat.st_dev, composed_stat.st_ino) == (
            decomposed_stat.st_dev,
            decomposed_stat.st_ino,
        ):
            self.skipTest("filesystem aliases NFC/NFD filenames")
        self.write_task(
            "Inbox/plan.md",
            dependencies='[{uid: "[[Résumé]]", reltype: FINISHTOSTART}]',
        )

        scan = self.reader.read(
            self.configuration(
                self.root,
                dependency_archive_root=str(archive_root),
                dependency_archive_prefix="Archive",
            ),
            scope_id="scope-archive-ambiguous",
            observed_at=NOW,
        )

        self.assertFalse(scan.complete)
        self.assertIn("ambiguous_dependency", scan.diagnostics)

    def test_archive_symlink_and_traversal_are_incomplete(self) -> None:
        archive_root = Path(self.temporary.name) / "archive"
        archive_root.mkdir()
        outside = Path(self.temporary.name) / "outside.md"
        outside.write_text("---\nstatus: Done\n---\n", encoding="utf-8")
        (archive_root / "Escape.md").symlink_to(outside)
        configuration = self.configuration(
            self.root,
            dependency_archive_root=str(archive_root),
            dependency_archive_prefix="Archive",
        )

        self.write_task(
            "Inbox/plan.md",
            dependencies='[{uid: "[[Escape]]", reltype: FINISHTOSTART}]',
        )
        symlink_scan = self.reader.read(configuration, scope_id="scope-archive-symlink", observed_at=NOW)
        self.assertFalse(symlink_scan.complete)
        self.assertIn("dependency_archive_symlink_unsupported", symlink_scan.diagnostics)

        self.write_task(
            "Inbox/plan.md",
            dependencies='[{uid: "[[Archive/../../outside]]", reltype: FINISHTOSTART}]',
        )
        traversal_scan = self.reader.read(configuration, scope_id="scope-archive-traversal", observed_at=NOW)
        self.assertFalse(traversal_scan.complete)
        self.assertIn("dependency_path_traversal", traversal_scan.diagnostics)

    def test_explicit_archive_prefix_subpaths_resolve_without_scanning(self) -> None:
        archive_root = Path(self.temporary.name) / "archive"
        (archive_root / "Nested").mkdir(parents=True)
        (archive_root / "Nested/Target.md").write_text(
            "---\ntype: task\nstatus: Done\n---\nArchive body stays unread.\n",
            encoding="utf-8",
        )
        self.write_task(
            "Inbox/plan.md",
            dependencies='[{uid: "[[Archive/Nested/Target]]", reltype: FINISHTOSTART}]',
        )

        scan = self.reader.read(
            self.configuration(
                self.root,
                dependency_archive_root=str(archive_root),
                dependency_archive_prefix="Archive",
            ),
            scope_id="scope-archive-subpath",
            observed_at=NOW,
        )

        self.assertTrue(scan.complete, scan.diagnostics)
        self.assertFalse(scan.tasks[0].blocked)
        self.assertEqual(scan.tasks[0].description, "Synthetic task body.")

    def test_archive_target_changed_during_lookup_is_incomplete(self) -> None:
        archive_root = Path(self.temporary.name) / "archive"
        archive_root.mkdir()
        target_path = archive_root / "Changing.md"
        target_path.write_text("---\ntype: task\nstatus: Done\n---\n", encoding="utf-8")
        target_stat = target_path.stat()
        self.write_task(
            "Inbox/plan.md",
            dependencies='[{uid: "[[Changing]]", reltype: FINISHTOSTART}]',
        )
        original_read = os.read
        read_frontmatter = bytearray()
        changed = False

        def change_after_delimiter(fd: int, count: int) -> bytes:
            nonlocal changed
            chunk = original_read(fd, count)
            try:
                descriptor_stat = os.fstat(fd)
            except OSError:
                return chunk
            if (descriptor_stat.st_dev, descriptor_stat.st_ino) == (
                target_stat.st_dev,
                target_stat.st_ino,
            ):
                read_frontmatter.extend(chunk)
                if not changed and read_frontmatter.endswith(b"---\n"):
                    changed = True
                    with target_path.open("ab") as stream:
                        stream.write(b"changed after frontmatter\n")
            return chunk

        with patch("app.integrations.tasknotes.reader.os.read", side_effect=change_after_delimiter):
            scan = self.reader.read(
                self.configuration(
                    self.root,
                    dependency_archive_root=str(archive_root),
                    dependency_archive_prefix="Archive",
                ),
                scope_id="scope-archive-changed",
                observed_at=NOW,
            )

        self.assertTrue(changed)
        self.assertFalse(scan.complete)
        self.assertIn("dependency_archive_changed", scan.diagnostics)

    def test_archive_configuration_requires_both_safe_paths(self) -> None:
        archive_root = str(Path(self.temporary.name) / "archive")
        with self.assertRaises(ValidationError):
            self.configuration(self.root, dependency_archive_root=archive_root)
        with self.assertRaises(ValidationError):
            self.configuration(
                self.root,
                dependency_archive_root=archive_root,
                dependency_archive_prefix="../outside",
            )

    def test_docker_source_root_is_translated_before_reconciliation(self) -> None:
        self.write_task("Inbox/plan.md", dependencies='[{uid: "[[Archive/done]]"}]')
        archive_root = Path(self.temporary.name) / "archive-lookups"
        archive_root.mkdir()
        (archive_root / "done.md").write_text(
            "---\ntype: task\nstatus: Done\n---\nArchived body must not be cached.",
            encoding="utf-8",
        )
        host_root = Path(self.temporary.name) / "host-only-tasks"
        host_archive = Path(self.temporary.name) / "host-only-archive"
        database = Path(self.temporary.name) / "docker-paths.sqlite3"
        store = SQLiteStore(database)
        store.initialize()
        store.save_tasknotes_configuration(self.configuration(
            host_root,
            dependency_archive_root=str(host_archive),
            dependency_archive_prefix="Archive",
        ))
        sync = TaskNotesSync(store, AppConfig(
            sqlite_path=database,
            tasknotes_runtime="docker",
            tasknotes_mounted_host_path=host_root,
            tasknotes_mounted_archive_host_path=host_archive,
        ))

        with patch("app.integrations.tasknotes.service.inspect_tasknotes_source") as inspect:
            inspect.return_value.readiness = "ready"
            inspect.return_value.root = self.root
            inspect.return_value.archive_root = archive_root
            asyncio.run(sync.sync_once())

        snapshot = store.read_snapshot(datetime.now(UTC))
        self.assertEqual(len(snapshot.tasks.items), 1)
        task = snapshot.tasks.items[0]
        self.assertEqual(task.title, "Review proposal")
        self.assertFalse(task.blocked)
        detail = store.read_task_detail(task.id, datetime.now(UTC))
        self.assertIsNotNone(detail)
        assert detail is not None
        self.assertEqual(detail.description, "Synthetic task body.")

    def test_archive_configuration_changes_keep_selected_inbox_cache_on_failure(self) -> None:
        self.write_task("Inbox/plan.md")
        database = Path(self.temporary.name) / "archive-failure.sqlite3"
        store = SQLiteStore(database)
        store.initialize()
        initial = self.configuration(self.root)
        stored = store.save_tasknotes_configuration(initial, NOW)
        sync = TaskNotesSync(store, AppConfig(sqlite_path=database, tasknotes_runtime="host"))

        asyncio.run(sync.sync_once())
        initial_state = store.task_source_states("fixture-source", stored.scope_id, NOW)[0]
        task_id = store.read_snapshot(NOW).tasks.items[0].id

        changed = self.configuration(
            self.root,
            dependency_archive_root=str(Path(self.temporary.name) / "missing-archive"),
            dependency_archive_prefix="Archive",
        )
        updated = store.save_tasknotes_configuration(changed, datetime.now(UTC))
        self.assertEqual(updated.scope_id, stored.scope_id)
        asyncio.run(sync.sync_once())

        failed = store.task_source_states("fixture-source", stored.scope_id, datetime.now(UTC))[0]
        detail = store.read_task_detail(task_id, datetime.now(UTC))
        self.assertEqual(failed.phase, SourcePhase.ERROR)
        self.assertTrue(failed.stale)
        self.assertEqual(failed.last_success_at, initial_state.last_success_at)
        self.assertIsNotNone(detail)
        assert detail is not None
        self.assertEqual(detail.description, "Synthetic task body.")
        self.assertEqual(len(store.read_snapshot(datetime.now(UTC)).tasks.items), 1)

    def test_duplicate_task_filenames_are_not_reconciled_as_complete(self) -> None:
        self.write_task("Inbox/task.md")
        self.write_task("Other/task.md")

        scan = self.reader.read(self.configuration(self.root), scope_id="scope-duplicate", observed_at=NOW)

        self.assertFalse(scan.complete)
        self.assertIn("duplicate_task_filename", scan.diagnostics)
        self.assertEqual(scan.tasks, ())

    def test_icloud_placeholders_block_absence_reconciliation(self) -> None:
        self.write_task("Inbox/task.md")
        (self.root / "Inbox/evicted.md.icloud").write_text("", encoding="utf-8")

        scan = self.reader.read(self.configuration(self.root), scope_id="scope-cloud", observed_at=NOW)

        self.assertFalse(scan.complete)
        self.assertIn("icloud_item_not_downloaded", scan.diagnostics)
        self.assertEqual(scan.tasks, ())

    def test_blocked_completed_task_keeps_terminal_status(self) -> None:
        self.write_task("Inbox/done.md", status="Done", blocked="true")

        scan = self.reader.read(self.configuration(self.root), scope_id="scope-done", observed_at=NOW)

        self.assertTrue(scan.complete, scan.diagnostics)
        task = scan.tasks[0]
        self.assertTrue(task.blocked)
        self.assertEqual(task.status, TaskStatus.DONE)

    def test_failed_mapping_refresh_keeps_stale_cache_and_selection_scope(self) -> None:
        self.write_task("Inbox/plan.md")
        database = Path(self.temporary.name) / "brief.sqlite3"
        store = SQLiteStore(database)
        store.initialize()
        initial_configuration = self.configuration(self.root)
        stored = store.save_tasknotes_configuration(initial_configuration, NOW)
        sync = TaskNotesSync(
            store,
            AppConfig(sqlite_path=database, tasknotes_runtime="host"),
        )

        asyncio.run(sync.sync_once())
        snapshot = store.read_snapshot(datetime.now(UTC))
        self.assertEqual(len(snapshot.tasks.items), 1)
        task_id = snapshot.tasks.items[0].id
        first_detail = store.read_task_detail(task_id, datetime.now(UTC))
        assert first_detail is not None
        self.assertEqual(first_detail.description, "Synthetic task body.")
        initial_state = store.task_source_states("fixture-source", stored.scope_id, datetime.now(UTC))[0]
        self.assertEqual(initial_state.phase, SourcePhase.READY)

        attempted_at = datetime.now(UTC)
        self.assertTrue(asyncio.run(sync._save_pending(stored, attempted_at)))
        still_ready = store.task_source_states("fixture-source", stored.scope_id, attempted_at)[0]
        self.assertEqual(still_ready.phase, SourcePhase.READY)
        self.assertFalse(still_ready.stale)

        broken_mappings = self.mappings()
        broken_mappings["status_property"] = "unmapped_status"
        edited_configuration = self.configuration(
            self.root,
            mappings=broken_mappings,
            installed_version="updated-fixture",
            source_relative_prefix="Renamed/Tasks",
        )
        edited = store.save_tasknotes_configuration(edited_configuration, datetime.now(UTC))
        self.assertEqual(edited.scope_id, stored.scope_id)
        asyncio.run(sync.sync_once())

        failed_state = store.task_source_states("fixture-source", stored.scope_id, datetime.now(UTC))[0]
        self.assertEqual(failed_state.phase, SourcePhase.ERROR)
        self.assertEqual(failed_state.error_code, "missing_task_status")
        self.assertEqual(failed_state.last_success_at, initial_state.last_success_at)
        self.assertTrue(failed_state.stale)
        stale_detail = store.read_task_detail(task_id, datetime.now(UTC))
        assert stale_detail is not None
        self.assertEqual(stale_detail.description, "Synthetic task body.")
        self.assertEqual(stale_detail.task.source_status, "Doing")

        other_root = Path(self.temporary.name) / "other-tasks"
        other_root.mkdir()
        other_configuration = self.configuration(other_root)
        other_scope = store.save_tasknotes_configuration(other_configuration, datetime.now(UTC))
        self.assertNotEqual(other_scope.scope_id, stored.scope_id)
        hidden_state = store.task_source_states("fixture-source", stored.scope_id, datetime.now(UTC))[0]
        self.assertEqual(hidden_state.phase, SourcePhase.DISABLED)
        self.assertIsNone(store.read_task_detail(task_id, datetime.now(UTC)))

        reselected = store.save_tasknotes_configuration(initial_configuration, datetime.now(UTC))
        self.assertEqual(reselected.scope_id, stored.scope_id)
        asyncio.run(sync.sync_once())
        recovered = store.read_task_detail(task_id, datetime.now(UTC))
        assert recovered is not None
        self.assertEqual(recovered.description, "Synthetic task body.")
        self.assertEqual(recovered.source_state.phase, SourcePhase.READY)

    def test_scan_committed_after_deselection_does_not_reactivate_old_scope(self) -> None:
        self.write_task("Inbox/plan.md")
        store = SQLiteStore(Path(self.temporary.name) / "deselect.sqlite3")
        store.initialize()
        selected = store.save_tasknotes_configuration(self.configuration(self.root), NOW)
        scan = self.reader.read(
            self.configuration(self.root), scope_id=selected.scope_id, observed_at=NOW
        )
        self.assertTrue(scan.complete, scan.diagnostics)

        def commit_scan() -> bool:
            return store.reconcile_tasks(
                scan.tasks,
                scan.projects,
                scan.project_mappings,
                [
                    SourceState(
                        connection_id="tasknotes:fixture-source",
                        account_id="fixture-source",
                        capability="tasks",
                        scope=selected.scope_id,
                        phase=SourcePhase.READY,
                        last_attempt_at=NOW,
                        last_success_at=NOW,
                    )
                ],
                account_id="fixture-source",
                namespace="tasknotes",
                scope=selected.scope_id,
                complete=True,
                require_current_tasknotes_scope=True,
            )

        self.assertTrue(commit_scan())
        self.assertEqual(len(store.read_snapshot(NOW).tasks.items), 1)
        deselected = store.save_tasknotes_configuration(
            self.configuration(self.root, excluded_relative_paths=["Templates", "Inbox"]),
            NOW,
        )
        self.assertNotEqual(deselected.scope_id, selected.scope_id)

        # A scan that started before the deselection commits afterwards.
        self.assertFalse(commit_scan())

        self.assertEqual(store.read_snapshot(NOW).tasks.items, [])
        self.assertEqual(
            [state.phase for state in store.task_source_states("fixture-source", selected.scope_id, NOW)],
            [SourcePhase.DISABLED],
        )


if __name__ == "__main__":
    unittest.main()
