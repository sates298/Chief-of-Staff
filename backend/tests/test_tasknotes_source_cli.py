from __future__ import annotations

from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "tasknotes-source"
LOADER = SourceFileLoader("tasknotes_source_cli", str(SCRIPT))
SPEC = spec_from_loader(LOADER.name, LOADER)
if SPEC is None:
    raise RuntimeError("Unable to load the TaskNotes source helper")
HELPER = module_from_spec(SPEC)
LOADER.exec_module(HELPER)


class TaskNotesSourceCliTests(unittest.TestCase):
    def test_generated_mounts_are_read_only_and_never_create_missing_host_paths(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            task_root = root / "tasks"
            archive_root = root / "archive"
            task_root.mkdir()
            archive_root.mkdir()
            source = {
                "token": "a" * 32,
                "task_root": str(task_root),
                "archive_root": str(archive_root),
            }

            override = HELPER._compose_override(root / "private" / "manifest.json", [source])
            mounts = override["services"]["backend"]["volumes"]

            self.assertEqual(
                {mount["target"] for mount in mounts},
                {
                    HELPER.MANIFEST_CONTAINER_PATH,
                    f"/sources/{source['token']}/tasks",
                    f"/sources/{source['token']}/archive",
                },
            )
            for mount in mounts:
                self.assertTrue(mount["read_only"])
                self.assertFalse(mount["bind"]["create_host_path"])

    def test_registration_rejects_nested_task_roots_and_archive_task_overlap(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            task_root = root / "tasks"
            nested_task_root = task_root / "nested"
            archive_root = root / "archive"
            task_root.mkdir()
            nested_task_root.mkdir()
            archive_root.mkdir()
            nested = [
                {"token": "a" * 32, "task_root": str(task_root), "archive_root": None},
                {"token": "b" * 32, "task_root": str(nested_task_root), "archive_root": None},
            ]
            with self.assertRaises(HELPER.CommandError):
                HELPER._validate_sources(nested)

            other_task_root = root / "other-task"
            other_task_root.mkdir()
            overlapping_archive = [
                {"token": "c" * 32, "task_root": str(task_root), "archive_root": str(other_task_root)},
                {"token": "d" * 32, "task_root": str(other_task_root), "archive_root": None},
            ]
            with self.assertRaises(HELPER.CommandError):
                HELPER._validate_sources(overlapping_archive)

    def test_compose_validation_accepts_desktop_host_alias_only_on_macos(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            host_directory = root / "google"
            host_directory.mkdir()
            expected_source = str(host_directory)
            context = {
                "project_name": "synthetic",
                "compose_files": [],
                "env_files": [],
                "project_directory": str(root),
            }
            compose_config = {
                "services": {
                    "backend": {
                        "environment": {},
                        "ports": [],
                        "volumes": [
                            {
                                "type": "bind",
                                "source": expected_source,
                                "target": "/run/secrets",
                                "read_only": True,
                            }
                        ],
                        "tmpfs": [],
                    }
                },
                "volumes": {},
            }

            def validate(actual_source: str, *, read_only: bool = True) -> None:
                backend = {
                    "Config": {"Env": []},
                    "HostConfig": {"PortBindings": {}, "Tmpfs": {}},
                    "Mounts": [
                        {
                            "Type": "bind",
                            "Source": actual_source,
                            "Destination": "/run/secrets",
                            "RW": not read_only,
                        }
                    ],
                }
                with patch.object(HELPER, "_run_json", return_value=compose_config):
                    HELPER._validate_running_context(context, backend)

            desktop_alias = f"/host_mnt{expected_source}"
            with patch.object(HELPER.sys, "platform", "darwin"):
                validate(desktop_alias)
                with self.assertRaises(HELPER.CommandError):
                    validate(f"/unrelated{expected_source}")
                with self.assertRaises(HELPER.CommandError):
                    validate(desktop_alias, read_only=False)

            with patch.object(HELPER.sys, "platform", "linux"):
                validate(expected_source)
                with self.assertRaises(HELPER.CommandError):
                    validate(desktop_alias)

    def test_mount_drift_rejects_legacy_and_unregistered_source_paths(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            task_root = root / "tasks"
            task_root.mkdir()
            manifest = root / "manifest.json"
            source = {"token": "e" * 32, "task_root": str(task_root), "archive_root": None}
            registry = {"sources": [source]}
            backend = {
                "Config": {
                    "Env": [
                        f"COS_TASKNOTES_MOUNT_MANIFEST={HELPER.MANIFEST_CONTAINER_PATH}"
                    ]
                },
                "Mounts": [
                    {
                        "Destination": HELPER.MANIFEST_CONTAINER_PATH,
                        "Source": str(manifest),
                        "RW": False,
                    },
                    {
                        "Destination": f"/sources/{source['token']}/tasks",
                        "Source": str(task_root),
                        "RW": False,
                    },
                ],
            }

            self.assertTrue(HELPER._active_mounts_match(backend, registry, manifest))
            desktop_backend = {
                "Config": backend["Config"],
                "Mounts": [
                    dict(mount, Source=f"/host_mnt{mount['Source']}")
                    for mount in backend["Mounts"]
                ],
            }
            with patch.object(HELPER.sys, "platform", "darwin"):
                self.assertTrue(
                    HELPER._active_mounts_match(desktop_backend, registry, manifest)
                )

                wrong_source = {
                    "Config": backend["Config"],
                    "Mounts": [dict(mount) for mount in desktop_backend["Mounts"]],
                }
                wrong_source["Mounts"][1]["Source"] = f"/unrelated{task_root}"
                self.assertFalse(
                    HELPER._active_mounts_match(wrong_source, registry, manifest)
                )

                writable = {
                    "Config": backend["Config"],
                    "Mounts": [dict(mount) for mount in desktop_backend["Mounts"]],
                }
                writable["Mounts"][1]["RW"] = True
                self.assertFalse(HELPER._active_mounts_match(writable, registry, manifest))

                legacy = {
                    "Config": backend["Config"],
                    "Mounts": [dict(mount) for mount in desktop_backend["Mounts"]],
                }
                legacy["Mounts"].append(
                    {"Destination": "/source", "Source": str(task_root), "RW": False}
                )
                self.assertFalse(HELPER._active_mounts_match(legacy, registry, manifest))

                unregistered = {
                    "Config": backend["Config"],
                    "Mounts": [dict(mount) for mount in desktop_backend["Mounts"]],
                }
                unregistered["Mounts"].append(
                    {
                        "Destination": "/sources/unknown/tasks",
                        "Source": f"/host_mnt{task_root}",
                        "RW": False,
                    }
                )
                self.assertFalse(
                    HELPER._active_mounts_match(unregistered, registry, manifest)
                )

            with patch.object(HELPER.sys, "platform", "linux"):
                self.assertFalse(
                    HELPER._active_mounts_match(desktop_backend, registry, manifest)
                )


    def test_identical_manifest_keeps_the_bind_source_inode(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            task_root = root / "Tasks"
            task_root.mkdir()
            registry_dir = root / "private"
            source = {
                "token": "f" * 32,
                "task_root": str(task_root),
                "archive_root": None,
            }
            registry = {
                "version": 1,
                "context": {
                    "project_name": "synthetic",
                    "compose_files": [str(root / "compose.yaml")],
                    "env_files": [],
                    "project_directory": str(root),
                },
                "sources": [source],
            }

            HELPER._install_generated_files(registry_dir, registry, [source])
            manifest = registry_dir / "manifest.json"
            original_inode = manifest.stat().st_ino
            HELPER._install_generated_files(registry_dir, registry, [source])

            self.assertEqual(manifest.stat().st_ino, original_inode)
            self.assertEqual(
                json.loads(manifest.read_text(encoding="utf-8")),
                HELPER._mount_manifest([source]),
            )

    def test_active_manifest_check_requires_expected_content(self) -> None:
        source = {
            "token": "a" * 32,
            "task_root": "/synthetic/tasks",
            "archive_root": None,
        }
        expected = HELPER._mount_manifest([source])
        with patch.object(
            HELPER, "_run", return_value=json.dumps(expected, separators=(",", ":"))
        ):
            self.assertTrue(HELPER._active_manifest_matches({"Id": "container"}, [source]))
        with patch.object(HELPER, "_run", return_value='{"version":1,"sources":[]}'):
            self.assertFalse(HELPER._active_manifest_matches({"Id": "container"}, [source]))

    def test_matching_mounts_require_healthy_backend_before_noop_success(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            task_root = root / "Tasks"
            task_root.mkdir()
            registry_dir = root / "private"
            context = {
                "project_name": "synthetic",
                "compose_files": [str(root / "compose.yaml")],
                "env_files": [],
                "project_directory": str(root),
            }
            source = {
                "token": "a" * 32,
                "task_root": str(task_root),
                "archive_root": None,
            }
            registry = {"version": 1, "context": context, "sources": [source]}
            HELPER._install_generated_files(registry_dir, registry, [source])

            with (
                patch.object(HELPER, "_validate_running_context"),
                patch.object(HELPER, "_active_mounts_match", return_value=True),
                patch.object(HELPER, "_active_manifest_matches", return_value=True),
                patch.object(
                    HELPER,
                    "_wait_healthy",
                    side_effect=HELPER.CommandError("Backend failed its health check."),
                ) as wait_healthy,
                patch.object(HELPER, "_run") as compose,
            ):
                with self.assertRaisesRegex(HELPER.CommandError, "health check"):
                    HELPER._deploy(registry_dir, context, [source], {"Id": "backend"})

            wait_healthy.assert_called_once_with(context)
            self.assertFalse(
                any("up" in call.args[0] for call in compose.call_args_list)
            )
            self.assertFalse((registry_dir / "last-known-good.json").exists())

    def test_restore_recreates_even_when_lkg_mounts_already_match(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            task_root = root / "Tasks"
            task_root.mkdir()
            compose_file = root / "compose.yaml"
            compose_file.write_text("services: {}", encoding="utf-8")
            registry_dir = root / "private"
            context = {
                "project_name": "synthetic",
                "compose_files": [str(compose_file.resolve())],
                "env_files": [],
                "project_directory": str(root.resolve()),
            }
            source = {
                "token": "b" * 32,
                "task_root": str(task_root.resolve()),
                "archive_root": None,
            }
            registry = {"version": 1, "context": context, "sources": [source]}
            HELPER._install_generated_files(registry_dir, registry, [source])
            HELPER._atomic_json(registry_dir / "last-known-good.json", registry)
            args = HELPER.argparse.Namespace(
                project_name="synthetic",
                compose_file=[str(compose_file)],
                env_file=[],
                project_directory=str(root),
            )
            backend = {"Id": "synthetic-backend"}
            compose_calls: list[list[str]] = []

            def run_compose(command: list[str], **_: object) -> str:
                compose_calls.append(command)
                return ""

            with (
                patch.object(HELPER, "_container_for_project", return_value=backend),
                patch.object(HELPER, "_validate_running_context"),
                patch.object(HELPER, "_active_mounts_match", return_value=True),
                patch.object(HELPER, "_active_manifest_matches", return_value=True),
                patch.object(HELPER, "_wait_healthy") as wait_healthy,
                patch.object(HELPER, "_run", side_effect=run_compose),
            ):
                HELPER._restore(registry_dir, args)

            self.assertTrue(
                any("up" in command and "--force-recreate" in command for command in compose_calls)
            )
            wait_healthy.assert_called_once_with(context)

    def test_explicit_and_discovered_context_filter_missing_legacy_overrides(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            base = root / "compose.yaml"
            base.write_text("services: {}", encoding="utf-8")
            missing_legacy = root / "compose.tasknotes-archive.yaml"
            args = HELPER.argparse.Namespace(
                project_name="synthetic",
                compose_file=[str(base), str(missing_legacy)],
                env_file=[],
                project_directory=str(root),
            )
            explicit = HELPER._context_from_args(args)
            self.assertEqual(explicit["compose_files"], [str(base.resolve())])

            backend = {
                "Config": {
                    "Labels": {
                        "com.docker.compose.project": "synthetic",
                        "com.docker.compose.project.config_files": f"{base},{missing_legacy}",
                        "com.docker.compose.project.working_dir": str(root),
                    }
                }
            }
            with patch.object(HELPER, "_running_containers", return_value=[backend]):
                discovered, _ = HELPER._discover_context()
            self.assertEqual(discovered["compose_files"], [str(base.resolve())])

    def test_legacy_import_accepts_only_read_only_bind_mounts(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            tasks = root / "Tasks"
            archive = root / "Archive"
            tasks.mkdir()
            archive.mkdir()
            backend = {
                "Mounts": [
                    {
                        "Type": "bind",
                        "Source": str(tasks),
                        "Destination": "/source",
                        "RW": False,
                    },
                    {
                        "Type": "bind",
                        "Source": str(archive),
                        "Destination": "/archive",
                        "RW": False,
                    },
                ]
            }

            imported = HELPER._legacy_sources(backend)
            self.assertEqual(imported[0]["task_root"], str(tasks.resolve()))
            self.assertEqual(imported[0]["archive_root"], str(archive.resolve()))

            unsafe = {"Mounts": [dict(backend["Mounts"][0], RW=True)]}
            with self.assertRaises(HELPER.CommandError):
                HELPER._legacy_sources(unsafe)

    def test_legacy_archive_without_task_mount_is_rejected(self) -> None:
        with self.assertRaises(HELPER.CommandError):
            HELPER._legacy_sources(
                {
                    "Mounts": [
                        {
                            "Type": "bind",
                            "Source": "/synthetic/archive",
                            "Destination": "/archive",
                            "RW": False,
                        }
                    ]
                }
            )


if __name__ == "__main__":
    unittest.main()
