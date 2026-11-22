from __future__ import annotations

from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
import copy
import io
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
    @staticmethod
    def _compose_config_with_secrets(
        service_secrets: list[dict[str, str]],
        secret_definitions: dict[str, dict[str, object]],
        *,
        volumes: list[dict[str, object]] | None = None,
    ) -> dict[str, object]:
        return {
            "services": {
                "backend": {
                    "environment": {},
                    "ports": [],
                    "volumes": volumes or [],
                    "tmpfs": [],
                    "secrets": service_secrets,
                }
            },
            "secrets": secret_definitions,
            "volumes": {},
        }

    def _validate_running_compose(
        self,
        compose_config: dict[str, object],
        mounts: list[dict[str, object]],
        *,
        platform: str = "linux",
    ) -> None:
        context = {
            "project_name": "synthetic",
            "compose_files": [],
            "env_files": [],
            "project_directory": str(Path.cwd()),
        }
        backend = {
            "Config": {"Env": []},
            "HostConfig": {"PortBindings": {}, "Tmpfs": {}},
            "Mounts": mounts,
        }
        with (
            patch.object(HELPER, "_run", return_value=json.dumps(compose_config)),
            patch.object(HELPER.sys, "platform", platform),
        ):
            HELPER._validate_running_context(context, backend)

    def test_compose_validation_rejects_host_mnt_file_secret_alias_on_linux(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            secret_file = (root / "oauth-client.json").resolve()
            secret_file.write_text("synthetic client configuration", encoding="utf-8")
            compose_config = self._compose_config_with_secrets(
                [{"source": "oauth", "target": "client.json"}],
                {"oauth": {"file": str(secret_file)}},
            )
            mount = {
                "Type": "bind",
                "Source": f"/host_mnt{secret_file}",
                "Destination": "/run/secrets/client.json",
                "RW": False,
            }

            with self.assertRaises(HELPER.CommandError):
                self._validate_running_compose(compose_config, [mount], platform="linux")

    def test_compose_validation_rejects_unsafe_or_undeclared_file_secret_mounts(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            secret_file = root / "oauth-client.json"
            other_file = root / "other-client.json"
            secret_file.write_text("synthetic client configuration", encoding="utf-8")
            other_file.write_text("synthetic other configuration", encoding="utf-8")
            target = "/run/secrets/oauth"
            valid_config = self._compose_config_with_secrets(
                [{"source": "oauth"}],
                {"oauth": {"file": str(secret_file)}},
            )
            valid_mount = {
                "Type": "bind",
                "Source": str(secret_file),
                "Destination": target,
                "RW": False,
            }
            volume_collision = self._compose_config_with_secrets(
                [{"source": "oauth"}],
                {"oauth": {"file": str(secret_file)}},
                volumes=[
                    {
                        "type": "bind",
                        "source": str(secret_file),
                        "target": target,
                        "read_only": True,
                    }
                ],
            )
            duplicate_target = self._compose_config_with_secrets(
                [
                    {"source": "oauth", "target": "shared.json"},
                    {"source": "other", "target": "shared.json"},
                ],
                {
                    "oauth": {"file": str(secret_file)},
                    "other": {"file": str(other_file)},
                },
            )
            cases = [
                ("writable mount", valid_config, [dict(valid_mount, RW=True)]),
                (
                    "wrong source",
                    valid_config,
                    [dict(valid_mount, Source=str(other_file))],
                ),
                (
                    "wrong mount type",
                    valid_config,
                    [dict(valid_mount, Type="volume")],
                ),
                ("missing mount", valid_config, []),
                ("duplicate mount", valid_config, [valid_mount, dict(valid_mount)]),
                (
                    "undeclared mount",
                    self._compose_config_with_secrets([], {}),
                    [valid_mount],
                ),
                (
                    "unknown secret",
                    self._compose_config_with_secrets(
                        [{"source": "unknown"}],
                        {},
                    ),
                    [],
                ),
                (
                    "non-file secret",
                    self._compose_config_with_secrets(
                        [{"source": "oauth"}],
                        {"oauth": {"environment": "OAUTH_CLIENT"}},
                    ),
                    [],
                ),
                (
                    "external secret",
                    self._compose_config_with_secrets(
                        [{"source": "oauth"}],
                        {"oauth": {"external": True, "name": "oauth"}},
                    ),
                    [],
                ),
                (
                    "traversal target",
                    self._compose_config_with_secrets(
                        [{"source": "oauth", "target": "../outside.json"}],
                        {"oauth": {"file": str(secret_file)}},
                    ),
                    [dict(valid_mount, Destination="/run/outside.json")],
                ),
                (
                    "duplicate secret targets",
                    duplicate_target,
                    [
                        dict(
                            valid_mount,
                            Destination="/run/secrets/shared.json",
                        )
                    ],
                ),
                (
                    "secret target collides with a Compose volume",
                    volume_collision,
                    [valid_mount],
                ),
            ]

            for name, compose_config, mounts in cases:
                with self.subTest(case=name), self.assertRaises(HELPER.CommandError):
                    self._validate_running_compose(compose_config, mounts)

    def test_deploy_persists_registry_after_healthy_declared_file_secret_mount(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            compose_file = (root / "compose.yaml").resolve()
            compose_file.write_text("services: {}", encoding="utf-8")
            task_root = (root / "Tasks").resolve()
            task_root.mkdir()
            secret_file = (root / "oauth-client.json").resolve()
            secret_file.write_text("synthetic client configuration", encoding="utf-8")
            token = "c" * 32
            source = {
                "token": token,
                "task_root": str(task_root),
                "archive_root": None,
            }
            sources = [source]
            targets = [
                ("default", {"source": "oauth"}, "/run/secrets/oauth"),
                (
                    "relative",
                    {"source": "oauth", "target": "renamed/client.json"},
                    "/run/secrets/renamed/client.json",
                ),
                (
                    "absolute",
                    {"source": "oauth", "target": "/etc/cos/oauth-client.json"},
                    "/etc/cos/oauth-client.json",
                ),
            ]
            platforms = [
                ("linux", str(secret_file)),
                ("darwin", f"/host_mnt{secret_file}"),
            ]

            for platform, mounted_secret_source in platforms:
                for target_name, declaration, target in targets:
                    with self.subTest(platform=platform, target=target_name):
                        registry_dir = (root / f"private-{platform}-{target_name}").resolve()
                        context = {
                            "project_name": "synthetic",
                            "compose_files": [str(compose_file)],
                            "env_files": [],
                            "project_directory": str(root),
                        }
                        compose_config = self._compose_config_with_secrets(
                            [declaration],
                            {"oauth": {"file": str(secret_file)}},
                        )
                        manifest_path = registry_dir / "manifest.json"
                        backend = {
                            "Id": "synthetic-backend",
                            "Config": {
                                "Env": [
                                    f"COS_TASKNOTES_MOUNT_MANIFEST={HELPER.MANIFEST_CONTAINER_PATH}"
                                ]
                            },
                            "HostConfig": {"PortBindings": {}, "Tmpfs": {}},
                            "Mounts": [
                                {
                                    "Type": "bind",
                                    "Source": str(manifest_path),
                                    "Destination": HELPER.MANIFEST_CONTAINER_PATH,
                                    "RW": False,
                                },
                                {
                                    "Type": "bind",
                                    "Source": str(task_root),
                                    "Destination": f"/sources/{token}/tasks",
                                    "RW": False,
                                },
                                {
                                    "Type": "bind",
                                    "Source": mounted_secret_source,
                                    "Destination": target,
                                    "RW": False,
                                },
                            ],
                        }
                        runtime_manifest = {
                            "version": 1,
                            "sources": [
                                {
                                    "task_root": str(task_root),
                                    "task_path": f"/sources/{token}/tasks",
                                    "archive_root": None,
                                    "archive_path": None,
                                }
                            ],
                        }
                        healthy_inspection = {
                            "State": {
                                "Status": "running",
                                "Health": {"Status": "healthy"},
                            }
                        }

                        def docker_boundary(
                            arguments: list[str], **_: object
                        ) -> str:
                            if arguments[:2] == ["docker", "compose"]:
                                if "config" in arguments:
                                    return json.dumps(compose_config)
                                if "ps" in arguments:
                                    return backend["Id"]
                            if arguments[:2] == ["docker", "exec"]:
                                return json.dumps(runtime_manifest)
                            if arguments[:2] == ["docker", "inspect"]:
                                return json.dumps([healthy_inspection])
                            raise AssertionError(
                                f"Unexpected Docker boundary call: {arguments}"
                            )

                        with (
                            patch.object(HELPER, "_run", side_effect=docker_boundary),
                            patch.object(HELPER.sys, "platform", platform),
                        ):
                            HELPER._deploy(registry_dir, context, sources, backend)

                        registry = json.loads(
                            (registry_dir / "registry.json").read_text(encoding="utf-8")
                        )
                        last_known_good = json.loads(
                            (registry_dir / "last-known-good.json").read_text(
                                encoding="utf-8"
                            )
                        )
                        self.assertEqual(registry["sources"][0]["token"], token)
                        self.assertEqual(
                            registry["sources"][0]["task_root"], str(task_root)
                        )
                        self.assertEqual(
                            last_known_good["context"]["project_name"], "synthetic"
                        )
                        self.assertEqual(
                            last_known_good["context"]["compose_files"],
                            [str(compose_file)],
                        )
                        self.assertEqual(
                            last_known_good["sources"][0]["task_root"], str(task_root)
                        )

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

    def _prepare_context_adoption(self, root: Path) -> dict[str, object]:
        base = root / "compose.yaml"
        google = root / "compose.google.yaml"
        env_file = root / "deployment.env"
        for path in (base, google, env_file):
            path.write_text("synthetic", encoding="utf-8")
        task_root = root / "Tasks"
        task_root.mkdir()
        secret_file = root / "google-client.json"
        secret_file.write_text("synthetic secret", encoding="utf-8")
        registry_dir = root / "private"
        source = {
            "token": "a" * 32,
            "task_root": str(task_root.resolve()),
            "archive_root": None,
        }
        context = {
            "project_name": "synthetic",
            "compose_files": [str(base.resolve())],
            "env_files": [str(env_file.resolve())],
            "project_directory": str(root.resolve()),
        }
        registry = {"version": 1, "context": context, "sources": [source]}
        HELPER._install_generated_files(registry_dir, registry, [source])
        HELPER._atomic_json(registry_dir / "last-known-good.json", registry)
        return {
            "root": root.resolve(),
            "base": base.resolve(),
            "google": google.resolve(),
            "env_file": env_file.resolve(),
            "task_root": task_root.resolve(),
            "secret_file": secret_file.resolve(),
            "registry_dir": registry_dir.resolve(),
            "source": source,
            "context": context,
        }

    def _context_adoption_args(
        self,
        case: dict[str, object],
        command: str,
        *,
        project_name: str = "synthetic",
        files: list[Path] | None = None,
        env_files: list[Path] | None = None,
        project_directory: Path | None = None,
        explicit: bool = True,
    ) -> list[str]:
        arguments = ["--registry-dir", str(case["registry_dir"])]
        if explicit:
            arguments.extend(["--project-name", project_name])
            for path in files or [case["base"], case["google"]]:
                arguments.extend(["--compose-file", str(path)])
            for path in env_files or [case["env_file"]]:
                arguments.extend(["--env-file", str(path)])
            arguments.extend(
                [
                    "--project-directory",
                    str(project_directory or case["root"]),
                ]
            )
        arguments.append(command)
        return arguments

    def _context_adoption_boundary(
        self,
        case: dict[str, object],
        *,
        candidate_config: dict[str, object] | None = None,
        available: bool = True,
        backend_project: str = "synthetic",
        include_google_secret: bool = True,
        task_mount_source: str | None = None,
        runtime_manifest: dict[str, object] | None = None,
        health: str = "healthy",
    ) -> tuple[object, list[list[str]]]:
        saved_config: dict[str, object] = {
            "name": "synthetic",
            "services": {
                "backend": {
                    "image": "cos-backend",
                    "environment": {"APP_MODE": "production"},
                    "ports": [],
                    "volumes": [],
                    "tmpfs": [],
                    "secrets": [],
                }
            },
            "secrets": {},
            "volumes": {},
        }
        if candidate_config is None:
            candidate_config = copy.deepcopy(saved_config)
            candidate_config["secrets"] = {
                "google_client": {"file": str(case["secret_file"])}
            }
            candidate_config["services"]["backend"]["secrets"] = [
                {"source": "google_client", "target": "google/client.json"}
            ]
        source = case["source"]
        manifest_path = case["registry_dir"] / "manifest.json"
        secret_target = "/run/secrets/google/client.json"
        mounts = [
            {
                "Type": "bind",
                "Source": str(manifest_path),
                "Destination": HELPER.MANIFEST_CONTAINER_PATH,
                "RW": False,
            },
            {
                "Type": "bind",
                "Source": task_mount_source or str(case["task_root"]),
                "Destination": f"/sources/{source['token']}/tasks",
                "RW": False,
            },
        ]
        if include_google_secret:
            mounts.append(
                {
                    "Type": "bind",
                    "Source": str(case["secret_file"]),
                    "Destination": secret_target,
                    "RW": False,
                }
            )
        backend = {
            "Id": "synthetic-backend",
            "Config": {
                "Env": [
                    "APP_MODE=production",
                    f"COS_TASKNOTES_MOUNT_MANIFEST={HELPER.MANIFEST_CONTAINER_PATH}",
                ],
                "Labels": {
                    "com.docker.compose.project": backend_project,
                    "com.docker.compose.service": "backend",
                },
            },
            "HostConfig": {"PortBindings": {}, "Tmpfs": {}},
            "Mounts": mounts,
            "State": {"Status": "running", "Health": {"Status": health}},
        }
        expected_manifest = HELPER._mount_manifest([source])
        commands: list[list[str]] = []

        def docker_boundary(arguments: list[str], **_: object) -> str:
            commands.append(arguments)
            if arguments[:2] == ["docker", "ps"]:
                return backend["Id"] if available else ""
            if arguments[:2] == ["docker", "inspect"]:
                return json.dumps([backend])
            if arguments[:2] == ["docker", "exec"]:
                return json.dumps(runtime_manifest or expected_manifest)
            if arguments[:2] == ["docker", "compose"]:
                if "config" in arguments:
                    files = [
                        Path(arguments[index + 1])
                        for index, value in enumerate(arguments[:-1])
                        if value == "--file"
                    ]
                    config = (
                        candidate_config
                        if case["google"] in files
                        else saved_config
                    )
                    return json.dumps(config)
                if "ps" in arguments or "up" in arguments:
                    return backend["Id"] if "ps" in arguments else ""
            raise AssertionError(f"Unexpected Docker boundary call: {arguments}")

        return docker_boundary, commands

    def _invoke_context_adoption(
        self, arguments: list[str], docker_boundary: object
    ) -> int:
        with (
            patch.object(
                HELPER.sys, "argv", ["tasknotes-source", *arguments]
            ),
            patch.object(HELPER, "_run", side_effect=docker_boundary),
            patch.object(HELPER.sys, "stderr", io.StringIO()),
        ):
            return HELPER.main()

    def _registry_bytes(self, registry_dir: Path) -> tuple[bytes, bytes]:
        return (
            (registry_dir / "registry.json").read_bytes(),
            (registry_dir / "last-known-good.json").read_bytes(),
        )

    def test_adopt_context_persists_verified_context_and_apply_restore_use_it(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            case = self._prepare_context_adoption(root)
            registry_dir = case["registry_dir"]
            generated_before = {
                name: (registry_dir / name).read_bytes()
                for name in ("manifest.json", HELPER.GENERATED_OVERRIDE_NAME)
            }
            docker_boundary, commands = self._context_adoption_boundary(case)
            arguments = self._context_adoption_args(case, "adopt-context")

            self.assertEqual(
                self._invoke_context_adoption(arguments, docker_boundary), 0
            )
            expected_context = {
                "project_name": "synthetic",
                "compose_files": [str(case["base"]), str(case["google"])],
                "env_files": [str(case["env_file"])],
                "project_directory": str(case["root"]),
            }
            for name in ("registry.json", "last-known-good.json"):
                saved = json.loads((registry_dir / name).read_text(encoding="utf-8"))
                self.assertEqual(saved["context"], expected_context)
                self.assertEqual(saved["sources"], [case["source"]])
            self.assertEqual(
                {
                    name: (registry_dir / name).read_bytes()
                    for name in generated_before
                },
                generated_before,
            )
            self.assertFalse(
                any(
                    "up" in command or "down" in command
                    for command in commands
                    if command[:2] == ["docker", "compose"]
                )
            )

            def assert_candidate_context(calls: list[list[str]]) -> None:
                self.assertTrue(
                    any(
                        command[:2] == ["docker", "compose"]
                        and str(case["google"]) in command
                        and str(case["base"]) in command
                        and str(case["env_file"]) in command
                        for command in calls
                    )
                )

            start = len(commands)
            self.assertEqual(
                self._invoke_context_adoption(
                    self._context_adoption_args(case, "apply"), docker_boundary
                ),
                0,
            )
            assert_candidate_context(commands[start:])

            start = len(commands)
            self.assertEqual(
                self._invoke_context_adoption(
                    self._context_adoption_args(case, "restore"), docker_boundary
                ),
                0,
            )
            restore_calls = commands[start:]
            assert_candidate_context(restore_calls)
            self.assertTrue(
                any(
                    command[:2] == ["docker", "compose"]
                    and "up" in command
                    and "--force-recreate" in command
                    and str(case["google"]) in command
                    for command in restore_calls
                )
            )

    def test_adopt_context_noop_still_requires_healthy_backend(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            case = self._prepare_context_adoption(Path(temporary).resolve())
            docker_boundary, commands = self._context_adoption_boundary(
                case, include_google_secret=False, health="unhealthy"
            )
            before = self._registry_bytes(case["registry_dir"])

            self.assertEqual(
                self._invoke_context_adoption(
                    self._context_adoption_args(
                        case, "adopt-context", files=[case["base"]]
                    ),
                    docker_boundary,
                ),
                1,
            )
            self.assertTrue(
                any(
                    command[:2] == ["docker", "compose"]
                    and "ps" in command
                    for command in commands
                )
            )
            self.assertFalse(
                any("up" in command or "down" in command for command in commands)
            )
            self.assertEqual(self._registry_bytes(case["registry_dir"]), before)


    def test_adopt_context_rejects_context_and_rendered_config_differences(self) -> None:
        for changed_field in ("project_name", "project_directory", "env_files"):
            with self.subTest(changed_field=changed_field), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary).resolve()
                case = self._prepare_context_adoption(root)
                changed_directory = root / "other-project"
                changed_directory.mkdir()
                changed_env = root / "other.env"
                changed_env.write_text("synthetic", encoding="utf-8")
                options: dict[str, object] = {}
                if changed_field == "project_name":
                    options["project_name"] = "other-project"
                elif changed_field == "project_directory":
                    options["project_directory"] = changed_directory
                else:
                    options["env_files"] = [changed_env]
                before = self._registry_bytes(case["registry_dir"])
                docker_boundary, commands = self._context_adoption_boundary(case)

                self.assertEqual(
                    self._invoke_context_adoption(
                        self._context_adoption_args(
                            case, "adopt-context", **options
                        ),
                        docker_boundary,
                    ),
                    1,
                )
                self.assertEqual(commands, [])
                self.assertEqual(
                    self._registry_bytes(case["registry_dir"]), before
                )

        for difference in ("environment", "volume", "security", "non-file secret"):
            with self.subTest(difference=difference), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary).resolve()
                case = self._prepare_context_adoption(root)
                candidate_config: dict[str, object] = {
                    "name": "synthetic",
                    "services": {
                        "backend": {
                            "image": "cos-backend",
                            "environment": {"APP_MODE": "production"},
                            "ports": [],
                            "volumes": [],
                            "tmpfs": [],
                            "secrets": [
                                {
                                    "source": "google_client",
                                    "target": "google/client.json",
                                }
                            ],
                        }
                    },
                    "secrets": {
                        "google_client": {"file": str(case["secret_file"])}
                    },
                    "volumes": {},
                }
                backend_config = candidate_config["services"]["backend"]
                if difference == "environment":
                    backend_config["environment"]["APP_MODE"] = "changed"
                elif difference == "volume":
                    backend_config["volumes"].append(
                        {
                            "type": "bind",
                            "source": str(case["task_root"]),
                            "target": "/unexpected",
                            "read_only": True,
                        }
                    )
                elif difference == "security":
                    backend_config["cap_add"] = ["SYS_ADMIN"]
                else:
                    candidate_config["secrets"]["google_client"] = {
                        "environment": "GOOGLE_CLIENT"
                    }
                docker_boundary, commands = self._context_adoption_boundary(
                    case, candidate_config=candidate_config
                )
                before = self._registry_bytes(case["registry_dir"])

                self.assertEqual(
                    self._invoke_context_adoption(
                        self._context_adoption_args(case, "adopt-context"),
                        docker_boundary,
                    ),
                    1,
                )
                self.assertFalse(
                    any("up" in command or "down" in command for command in commands)
                )
                self.assertEqual(
                    self._registry_bytes(case["registry_dir"]), before
                )

    def test_adopt_context_requires_explicit_valid_registry_and_live_verified_backend(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            case = self._prepare_context_adoption(root)
            missing_context_args = self._context_adoption_args(
                case, "adopt-context", explicit=False
            )
            docker_boundary, commands = self._context_adoption_boundary(case)
            before = self._registry_bytes(case["registry_dir"])
            self.assertEqual(
                self._invoke_context_adoption(missing_context_args, docker_boundary), 1
            )
            self.assertEqual(commands, [])
            self.assertEqual(self._registry_bytes(case["registry_dir"]), before)
            partial_context_args = [
                "--registry-dir",
                str(case["registry_dir"]),
                "--project-name",
                "synthetic",
                "adopt-context",
            ]
            self.assertEqual(
                self._invoke_context_adoption(
                    partial_context_args, docker_boundary
                ),
                1,
            )
            self.assertEqual(commands, [])
            self.assertEqual(
                self._registry_bytes(case["registry_dir"]), before
            )

            no_registry = root / "missing-private"
            no_registry_args = [
                "--registry-dir",
                str(no_registry),
                "--project-name",
                "synthetic",
                "--compose-file",
                str(case["base"]),
                "adopt-context",
            ]
            self.assertEqual(
                self._invoke_context_adoption(no_registry_args, docker_boundary), 1
            )
            self.assertEqual(commands, [])
            self.assertFalse(no_registry.exists())

            invalid_registry_dir = root / "invalid-private"
            invalid_registry_dir.mkdir()
            invalid_registry = {
                "version": 2,
                "context": case["context"],
                "sources": [case["source"]],
            }
            HELPER._atomic_json(
                invalid_registry_dir / "registry.json", invalid_registry
            )
            invalid_registry_bytes = (
                invalid_registry_dir / "registry.json"
            ).read_bytes()
            invalid_case = dict(case, registry_dir=invalid_registry_dir)
            self.assertEqual(
                self._invoke_context_adoption(
                    self._context_adoption_args(
                        invalid_case, "adopt-context"
                    ),
                    docker_boundary,
                ),
                1,
            )
            self.assertEqual(commands, [])
            self.assertEqual(
                (invalid_registry_dir / "registry.json").read_bytes(),
                invalid_registry_bytes,
            )

        for failure in (
            "backend absent",
            "wrong project",
            "mount drift",
            "manifest drift",
            "unhealthy",
        ):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary).resolve()
                case = self._prepare_context_adoption(root)
                options: dict[str, object] = {}
                available = True
                if failure == "backend absent":
                    available = False
                elif failure == "wrong project":
                    options["backend_project"] = "another-project"
                elif failure == "mount drift":
                    other_root = root / "Other"
                    other_root.mkdir()
                    options["task_mount_source"] = str(other_root)
                elif failure == "manifest drift":
                    options["runtime_manifest"] = {"version": 1, "sources": []}
                else:
                    options["health"] = "unhealthy"
                docker_boundary, commands = self._context_adoption_boundary(
                    case, available=available, **options
                )
                before = self._registry_bytes(case["registry_dir"])

                self.assertEqual(
                    self._invoke_context_adoption(
                        self._context_adoption_args(case, "adopt-context"),
                        docker_boundary,
                    ),
                    1,
                )
                self.assertFalse(
                    any("up" in command or "down" in command for command in commands)
                )
                self.assertEqual(
                    self._registry_bytes(case["registry_dir"]), before
                )


if __name__ == "__main__":
    unittest.main()
