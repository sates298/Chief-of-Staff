from __future__ import annotations

import os
import posixpath
import re
import stat
import time
import unicodedata
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path, PurePosixPath
from typing import Any, Literal
from urllib.parse import quote, urlencode
from uuid import NAMESPACE_URL, uuid5
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml
from yaml.events import AliasEvent
from yaml.nodes import MappingNode

from app.domain.common import DateValue, InstantValue, SourceRef, TemporalValue, entity_id
from app.domain.projects import Project
from app.domain.tasknotes import TaskNotesConfiguration, TaskNotesMappings
from app.domain.tasks import Task, TaskPriority, TaskProjectMapping, TaskStatus

TASKNOTES_NAMESPACE = "tasknotes"
MAX_MARKDOWN_FILES = 10_000
MAX_DIRECTORY_ENTRIES = 25_000
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_FRONTMATTER_BYTES = 256 * 1024
MAX_TOTAL_BYTES = 128 * 1024 * 1024
MAX_DIRECTORY_DEPTH = 64
MAX_ARCHIVE_LOOKUPS = 256
MAX_ARCHIVE_FRONTMATTER_BYTES = 2 * 1024 * 1024
MAX_SCAN_SECONDS = 20.0
_MAX_DIAGNOSTICS = 8
_TASK_TAG_RE_CACHE: dict[str, re.Pattern[str]] = {}
_DURATION_RE = re.compile(
    r"-?P(?=\d|T)(?:\d+(?:\.\d+)?Y)?(?:\d+(?:\.\d+)?M)?"
    r"(?:\d+(?:\.\d+)?W)?(?:\d+(?:\.\d+)?D)?"
    r"(?:T(?:\d+(?:\.\d+)?H)?(?:\d+(?:\.\d+)?M)?(?:\d+(?:\.\d+)?S)?)?"
)
_DATETIME_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?"
    r"(?:Z|[+-]\d{2}:\d{2})?$"
)


class TaskNotesReadError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class _UniqueKeyLoader(yaml.SafeLoader):
    def compose_node(self, parent: Any, index: Any) -> Any:
        if self.check_event(AliasEvent):
            raise yaml.YAMLError("YAML aliases are unsupported")
        return super().compose_node(parent, index)

    def construct_mapping(self, node: MappingNode, deep: bool = False) -> dict[Any, Any]:
        if not isinstance(node, MappingNode):
            raise yaml.constructor.ConstructorError(
                None, None, "expected a mapping node", node.start_mark
            )
        self.flatten_mapping(node)
        result: dict[Any, Any] = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=deep)
            try:
                duplicate = key in result
            except TypeError as error:
                raise yaml.constructor.ConstructorError(
                    "while constructing a mapping",
                    node.start_mark,
                    "unhashable mapping key",
                    key_node.start_mark,
                ) from error
            if duplicate:
                raise yaml.constructor.ConstructorError(
                    "while constructing a mapping",
                    node.start_mark,
                    f"duplicate key {key!r}",
                    key_node.start_mark,
                )
            result[key] = self.construct_object(value_node, deep=deep)
        return result


@dataclass(frozen=True)
class TaskNotesScan:
    tasks: tuple[Task, ...]
    projects: tuple[Project, ...]
    project_mappings: tuple[TaskProjectMapping, ...]
    complete: bool
    diagnostics: tuple[str, ...]
    files_seen: int
    bytes_read: int
    observed_at: datetime


@dataclass(frozen=True)
class _FileData:
    relative_path: str
    frontmatter: dict[str, Any]
    body: str


@dataclass(frozen=True)
class _ParsedLink:
    target: str
    format: Literal["wikilink", "markdown", "path", "plain"]


@dataclass(frozen=True)
class _Candidate:
    file: _FileData
    task: Task
    source_status: str
    dependencies: tuple[str, ...]
    explicitly_blocked: bool


@dataclass
class _ArchiveFile:
    fd: int
    metadata: os.stat_result
    directory_fds: list[int]
    directory_entries: list[tuple[int, str, os.stat_result, int]]
    parent_fd: int
    filename: str
    relative_path: str


def _same_stat(left: os.stat_result, right: os.stat_result) -> bool:
    return (
        left.st_dev,
        left.st_ino,
        left.st_size,
        left.st_mtime_ns,
        left.st_ctime_ns,
    ) == (
        right.st_dev,
        right.st_ino,
        right.st_size,
        right.st_mtime_ns,
        right.st_ctime_ns,
    )


def _open_source_file(
    root_fd: int,
    relative_path: str,
    directory_stats: dict[tuple[str, ...], os.stat_result],
) -> int:
    parts = PurePosixPath(relative_path).parts
    if not parts:
        raise OSError("source file path is empty")
    directory_fd = os.dup(root_fd)
    try:
        root_stat = directory_stats.get(())
        if root_stat is None or not _same_stat(root_stat, os.fstat(directory_fd)):
            raise OSError("source root changed")
        directory_flags = (
            os.O_RDONLY
            | getattr(os, "O_DIRECTORY", 0)
            | getattr(os, "O_NOFOLLOW", 0)
        )
        for depth, name in enumerate(parts[:-1], start=1):
            child_fd = os.open(name, directory_flags, dir_fd=directory_fd)
            os.close(directory_fd)
            directory_fd = child_fd
            expected = directory_stats.get(parts[:depth])
            if expected is None or not _same_stat(expected, os.fstat(directory_fd)):
                raise OSError("source directory changed")
        return os.open(
            parts[-1],
            os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0),
            dir_fd=directory_fd,
        )
    finally:
        os.close(directory_fd)


def _is_archive_or_excluded(
    relative_path: str,
    archive_path: str | None,
    excluded_paths: tuple[str, ...],
) -> bool:
    parts = PurePosixPath(relative_path).parts
    for excluded in (*excluded_paths, *((archive_path,) if archive_path else ())):
        excluded_parts = PurePosixPath(excluded).parts
        if parts[: len(excluded_parts)] == excluded_parts:
            return True
    return False


def _under_prefix(path: str, prefix: str) -> bool:
    if not prefix:
        return True
    return path == prefix or path.startswith(f"{prefix}/")


def _read_bytes(fd: int, count: int, *, total_bytes: int) -> bytes:
    chunks: list[bytes] = []
    remaining = count
    while remaining:
        chunk = os.read(fd, min(65_536, remaining))
        if not chunk:
            break
        chunks.append(chunk)
        remaining -= len(chunk)
        if total_bytes + count - remaining > MAX_TOTAL_BYTES:
            raise TaskNotesReadError("source_resource_limit")
    return b"".join(chunks)


def _read_full(fd: int, size: int, total_bytes: int) -> bytes:
    if size > MAX_FILE_BYTES or total_bytes + size > MAX_TOTAL_BYTES:
        raise TaskNotesReadError("source_resource_limit")
    return _read_bytes(fd, size, total_bytes=total_bytes)


def _frontmatter_end(buffer: bytes) -> tuple[int, int, int] | None:
    offset = 3 if buffer.startswith(b"\xef\xbb\xbf") else 0
    content = buffer[offset:]
    first_line_end = content.find(b"\n")
    if first_line_end < 0 or content[:first_line_end].rstrip(b"\r") != b"---":
        return None
    frontmatter_start = offset + first_line_end + 1
    cursor = first_line_end + 1
    while cursor <= len(content):
        line_end = content.find(b"\n", cursor)
        if line_end < 0:
            line_end = len(content)
            next_cursor = line_end
        else:
            next_cursor = line_end + 1
        line = content[cursor:line_end].rstrip(b"\r")
        if line in (b"---", b"..."):
            return frontmatter_start, offset + cursor, offset + next_cursor
        if line_end == len(content):
            break
        cursor = next_cursor
    return None


def _read_frontmatter_prefix(fd: int) -> tuple[bytes, bool]:
    chunks: list[bytes] = []
    consumed = 0
    with os.fdopen(os.dup(fd), "rb") as stream:
        first_line = stream.readline(MAX_FRONTMATTER_BYTES + 1)
        consumed += len(first_line)
        chunks.append(first_line)
        if first_line.removeprefix(b"\xef\xbb\xbf").rstrip(b"\r\n") != b"---":
            return b"".join(chunks), False
        if consumed > MAX_FRONTMATTER_BYTES:
            raise TaskNotesReadError("source_resource_limit")
        while consumed <= MAX_FRONTMATTER_BYTES:
            line = stream.readline(MAX_FRONTMATTER_BYTES - consumed + 1)
            if not line:
                if consumed >= MAX_FRONTMATTER_BYTES:
                    raise TaskNotesReadError("source_resource_limit")
                raise TaskNotesReadError("invalid_frontmatter")
            consumed += len(line)
            chunks.append(line)
            if line.rstrip(b"\r\n") in (b"---", b"..."):
                return b"".join(chunks), True
        raise TaskNotesReadError("source_resource_limit")


def _decode_frontmatter(raw: bytes) -> dict[str, Any]:
    try:
        value = yaml.load(raw.decode("utf-8"), Loader=_UniqueKeyLoader)
    except (UnicodeDecodeError, yaml.YAMLError, RecursionError):
        raise TaskNotesReadError("invalid_frontmatter") from None
    if value is None:
        return {}
    if not isinstance(value, dict) or any(not isinstance(key, str) for key in value):
        raise TaskNotesReadError("invalid_frontmatter")
    return value


def _read_unbuffered_line(fd: int, maximum: int) -> bytes:
    line = bytearray()
    while len(line) < maximum:
        byte = os.read(fd, 1)
        if not byte:
            break
        line.extend(byte)
        if byte == b"\n":
            break
    return bytes(line)


def _read_archive_frontmatter(
    fd: int,
    maximum: int = MAX_FRONTMATTER_BYTES,
) -> tuple[dict[str, Any], int]:
    if maximum <= 0:
        raise TaskNotesReadError("source_resource_limit")
    first = _read_unbuffered_line(fd, maximum)
    if first.removeprefix(b"\xef\xbb\xbf").rstrip(b"\r\n") != b"---":
        raise TaskNotesReadError("invalid_frontmatter")
    raw = bytearray(first)
    if len(raw) > maximum:
        raise TaskNotesReadError("source_resource_limit")
    while len(raw) <= maximum:
        line = _read_unbuffered_line(fd, maximum - len(raw))
        if not line:
            raise TaskNotesReadError("invalid_frontmatter")
        raw.extend(line)
        if len(raw) > maximum:
            raise TaskNotesReadError("source_resource_limit")
        if line.rstrip(b"\r\n") in (b"---", b"..."):
            boundary = _frontmatter_end(bytes(raw))
            if boundary is None:
                raise TaskNotesReadError("invalid_frontmatter")
            start, end, _ = boundary
            return _decode_frontmatter(bytes(raw[start:end])), len(raw)
    raise TaskNotesReadError("source_resource_limit")


def _open_archive_file(root_fd: int, relative_path: str) -> _ArchiveFile:
    path = PurePosixPath(relative_path)
    if (
        not relative_path
        or "\x00" in relative_path
        or "\\" in relative_path
        or path.is_absolute()
        or len(path.parts) > MAX_DIRECTORY_DEPTH + 1
        or any(part in {"", ".", ".."} for part in path.parts)
    ):
        raise TaskNotesReadError("dependency_path_traversal")
    directory_flags = (
        os.O_RDONLY
        | getattr(os, "O_DIRECTORY", 0)
        | getattr(os, "O_NOFOLLOW", 0)
    )
    directory_fds = [os.dup(root_fd)]
    directory_entries: list[tuple[int, str, os.stat_result, int]] = []
    file_fd: int | None = None
    try:
        for component in path.parts[:-1]:
            parent_fd = directory_fds[-1]
            metadata = os.stat(component, dir_fd=parent_fd, follow_symlinks=False)
            if stat.S_ISLNK(metadata.st_mode):
                raise TaskNotesReadError("dependency_archive_symlink_unsupported")
            if not stat.S_ISDIR(metadata.st_mode):
                raise FileNotFoundError(component)
            try:
                child_fd = os.open(component, directory_flags, dir_fd=parent_fd)
            except FileNotFoundError as error:
                raise TaskNotesReadError("dependency_archive_changed") from error
            if not _same_stat(metadata, os.fstat(child_fd)):
                os.close(child_fd)
                raise TaskNotesReadError("dependency_archive_changed")
            directory_entries.append((parent_fd, component, metadata, child_fd))
            directory_fds.append(child_fd)

        parent_fd = directory_fds[-1]
        filename = path.parts[-1]
        metadata = os.stat(filename, dir_fd=parent_fd, follow_symlinks=False)
        if stat.S_ISLNK(metadata.st_mode):
            raise TaskNotesReadError("dependency_archive_symlink_unsupported")
        if not stat.S_ISREG(metadata.st_mode):
            raise FileNotFoundError(filename)
        try:
            file_fd = os.open(
                filename,
                os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0),
                dir_fd=parent_fd,
            )
        except FileNotFoundError as error:
            raise TaskNotesReadError("dependency_archive_changed") from error
        if not _same_stat(metadata, os.fstat(file_fd)):
            raise TaskNotesReadError("dependency_archive_changed")
        return _ArchiveFile(
            fd=file_fd,
            metadata=metadata,
            directory_fds=directory_fds,
            directory_entries=directory_entries,
            parent_fd=parent_fd,
            filename=filename,
            relative_path=relative_path,
        )
    except BaseException:
        if file_fd is not None:
            os.close(file_fd)
        for descriptor in reversed(directory_fds):
            os.close(descriptor)
        raise


def _verify_archive_file(target: _ArchiveFile) -> None:
    try:
        if not _same_stat(target.metadata, os.fstat(target.fd)) or not _same_stat(
            target.metadata,
            os.stat(target.filename, dir_fd=target.parent_fd, follow_symlinks=False),
        ):
            raise TaskNotesReadError("dependency_archive_changed")
        for parent_fd, name, metadata, directory_fd in target.directory_entries:
            if not _same_stat(metadata, os.fstat(directory_fd)) or not _same_stat(
                metadata,
                os.stat(name, dir_fd=parent_fd, follow_symlinks=False),
            ):
                raise TaskNotesReadError("dependency_archive_changed")
    except OSError as error:
        raise TaskNotesReadError("dependency_archive_changed") from error


def _close_archive_file(target: _ArchiveFile) -> None:
    os.close(target.fd)
    for descriptor in reversed(target.directory_fds):
        os.close(descriptor)


def _archive_path_variants(relative_path: str) -> tuple[str, ...]:
    parent, name = posixpath.split(relative_path)
    variants = dict.fromkeys(
        posixpath.join(parent, unicodedata.normalize(form, name))
        for form in ("NFC", "NFD")
    )
    variants.setdefault(relative_path, None)
    return tuple(variants)


def _remove_inline_code(line: str) -> str:
    output: list[str] = []
    index = 0
    while index < len(line):
        if line[index] != "`":
            output.append(line[index])
            index += 1
            continue
        end_run = index
        while end_run < len(line) and line[end_run] == "`":
            end_run += 1
        delimiter = line[index:end_run]
        close = line.find(delimiter, end_run)
        if close < 0:
            output.extend(delimiter)
            index = end_run
            continue
        output.append(" " * (close + len(delimiter) - index))
        index = close + len(delimiter)
    return "".join(output)


def _tag_in_body(body: str, configured_tag: str) -> bool:
    normalized = configured_tag.strip()
    if normalized.startswith("#"):
        normalized = normalized[1:]
    normalized = normalized.casefold()
    if not normalized:
        return False
    pattern = _TASK_TAG_RE_CACHE.get(normalized)
    if pattern is None:
        pattern = re.compile(rf"(?<![\w/#])#{re.escape(normalized)}(?![\w/-])", re.IGNORECASE)
        _TASK_TAG_RE_CACHE[normalized] = pattern
    fence_char: str | None = None
    fence_size = 0
    for line in body.splitlines():
        fence = re.match(r"^\s*(`{3,}|~{3,})", line)
        if fence:
            marker = fence.group(1)
            if fence_char is None:
                fence_char, fence_size = marker[0], len(marker)
            elif marker[0] == fence_char and len(marker) >= fence_size:
                fence_char, fence_size = None, 0
            continue
        if fence_char is None and pattern.search(_remove_inline_code(line)):
            return True
    return False


def _normalise_tag(value: str) -> str:
    stripped = value.strip()
    return stripped[1:].strip() if stripped.startswith("#") else stripped


def _tags(value: Any) -> list[str]:
    if value is None:
        return []
    values = value if isinstance(value, list) else [value]
    if any(not isinstance(item, str) for item in values):
        raise TaskNotesReadError("unsupported_task_data")
    result = [_normalise_tag(item) for item in values]
    if any(not item for item in result):
        raise TaskNotesReadError("unsupported_task_data")
    return result


def _source_scalar(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return value
    raise TaskNotesReadError("unsupported_task_data")




class _DependencyArchive:
    def __init__(self, root: Path) -> None:
        self.root = root
        flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
        try:
            self.root_fd = os.open(root, flags)
            self.root_stat = os.fstat(self.root_fd)
            path_stat = os.stat(root, follow_symlinks=False)
            if (
                not stat.S_ISDIR(self.root_stat.st_mode)
                or not _same_stat(self.root_stat, path_stat)
            ):
                raise OSError("dependency archive root changed")
        except OSError as error:
            if hasattr(self, "root_fd"):
                os.close(self.root_fd)
            raise TaskNotesReadError("dependency_archive_unavailable") from error
        self.lookups = 0
        self.bytes_read = 0
        self.observed_targets: dict[str, os.stat_result] = {}

    def completed(self, relative_path: str, mappings: TaskNotesMappings) -> bool:
        self.lookups += 1
        if self.lookups > MAX_ARCHIVE_LOOKUPS:
            raise TaskNotesReadError("source_resource_limit")
        opened: list[_ArchiveFile] = []
        try:
            for candidate_path in _archive_path_variants(relative_path):
                try:
                    opened.append(_open_archive_file(self.root_fd, candidate_path))
                except FileNotFoundError:
                    continue
                except OSError as error:
                    raise TaskNotesReadError("dependency_archive_unreadable") from error
            by_inode: dict[tuple[int, int], _ArchiveFile] = {}
            for target in opened:
                by_inode.setdefault(
                    (target.metadata.st_dev, target.metadata.st_ino),
                    target,
                )
            if not by_inode:
                raise TaskNotesReadError("unresolved_dependency")
            if len(by_inode) > 1:
                raise TaskNotesReadError("ambiguous_dependency")
            target = next(iter(by_inode.values()))
            try:
                frontmatter, consumed = _read_archive_frontmatter(
                    target.fd,
                    min(
                        MAX_FRONTMATTER_BYTES,
                        MAX_ARCHIVE_FRONTMATTER_BYTES - self.bytes_read,
                    ),
                )
                self.bytes_read += consumed
                for opened_target in opened:
                    _verify_archive_file(opened_target)
                    self.observed_targets[opened_target.relative_path] = (
                        opened_target.metadata
                    )
            except OSError as error:
                raise TaskNotesReadError("dependency_archive_unreadable") from error

            if not _task_file(frontmatter, "", mappings):
                raise TaskNotesReadError("dependency_task_unrecognized")

            property_name = mappings.status_property
            source_value = frontmatter.get(property_name) if property_name else None
            try:
                source_status = _source_scalar(source_value)
            except TaskNotesReadError:
                raise TaskNotesReadError("dependency_status_unknown") from None
            if source_status not in mappings.status_values:
                raise TaskNotesReadError("dependency_status_unknown")
            return source_status in mappings.completed_status_values
        finally:
            for target in opened:
                _close_archive_file(target)

    def verify_root(self) -> None:
        try:
            if not _same_stat(self.root_stat, os.fstat(self.root_fd)) or not _same_stat(
                self.root_stat,
                os.stat(self.root, follow_symlinks=False),
            ):
                raise TaskNotesReadError("dependency_archive_changed")
            for relative_path, previous in self.observed_targets.items():
                target = _open_archive_file(self.root_fd, relative_path)
                try:
                    if not _same_stat(previous, target.metadata):
                        raise TaskNotesReadError("dependency_archive_changed")
                    _verify_archive_file(target)
                finally:
                    _close_archive_file(target)
        except (OSError, TaskNotesReadError) as error:
            raise TaskNotesReadError("dependency_archive_changed") from error


    def close(self) -> None:
        os.close(self.root_fd)

def _utc_instant(value: Any, timezone_name: str | None) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str) and _DATETIME_RE.fullmatch(value):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            raise TaskNotesReadError("invalid_datetime_value") from None
    else:
        raise TaskNotesReadError("invalid_datetime_value")
    if parsed.tzinfo is None:
        if timezone_name is None:
            raise TaskNotesReadError("timezone_required")
        try:
            zone = ZoneInfo(timezone_name)
        except (ValueError, ZoneInfoNotFoundError):
            raise TaskNotesReadError("timezone_required") from None
        valid: list[datetime] = []
        for fold in (0, 1):
            candidate = parsed.replace(tzinfo=zone, fold=fold)
            round_trip = candidate.astimezone(UTC).astimezone(zone).replace(tzinfo=None)
            if round_trip == parsed and all(candidate.utcoffset() != item.utcoffset() for item in valid):
                valid.append(candidate)
        if len(valid) != 1:
            raise TaskNotesReadError("ambiguous_local_datetime")
        parsed = valid[0]
    return parsed.astimezone(UTC)


def _date_or_instant(value: Any, mappings: TaskNotesMappings) -> TemporalValue:
    if isinstance(value, datetime):
        raw_datetime = value
    elif isinstance(value, date):
        return DateValue(value=value)
    elif isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        try:
            return DateValue(value=date.fromisoformat(value))
        except ValueError:
            raise TaskNotesReadError("invalid_date_value") from None
    elif isinstance(value, str) and _DATETIME_RE.fullmatch(value):
        if mappings.date_mode == "date_only":
            raise TaskNotesReadError("unsupported_datetime_value")
        try:
            raw_datetime = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            raise TaskNotesReadError("invalid_datetime_value") from None
    else:
        raise TaskNotesReadError("invalid_date_value")
    if mappings.date_mode == "date_only":
        raise TaskNotesReadError("unsupported_datetime_value")
    return InstantValue(value=_utc_instant(raw_datetime, mappings.source_timezone))


def _local_date(value: Any, mappings: TaskNotesMappings) -> date:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, date):
        return value
    elif isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        try:
            return date.fromisoformat(value)
        except ValueError:
            raise TaskNotesReadError("invalid_date_value") from None
    elif isinstance(value, str) and _DATETIME_RE.fullmatch(value):
        if mappings.date_mode == "date_only":
            raise TaskNotesReadError("unsupported_datetime_value")
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            raise TaskNotesReadError("invalid_datetime_value") from None
    else:
        raise TaskNotesReadError("invalid_date_value")
    if mappings.date_mode == "date_only":
        raise TaskNotesReadError("unsupported_datetime_value")
    if mappings.source_timezone is None:
        raise TaskNotesReadError("timezone_required")
    instant = _utc_instant(parsed, mappings.source_timezone)
    return instant.astimezone(ZoneInfo(mappings.source_timezone)).date()


def _property_time(frontmatter: dict[str, Any], name: str | None, timezone_name: str | None) -> datetime | None:
    if name is None or name not in frontmatter or frontmatter[name] is None:
        return None
    return _utc_instant(frontmatter[name], timezone_name)


def _task_status(raw: Any, mappings: TaskNotesMappings) -> tuple[str, TaskStatus]:
    source_status = _source_scalar(raw)
    target = mappings.status_values.get(source_status)
    if target is None:
        raise TaskNotesReadError("unknown_status")
    return source_status, TaskStatus(target)


def _task_priority(
    frontmatter: dict[str, Any], mappings: TaskNotesMappings
) -> tuple[TaskPriority | None, str | None]:
    if mappings.priority_property is None or mappings.priority_property not in frontmatter:
        return None, None
    raw = frontmatter[mappings.priority_property]
    if raw is None:
        return None, None
    if not isinstance(raw, str):
        raise TaskNotesReadError("unsupported_priority")
    if raw not in mappings.priority_values:
        raise TaskNotesReadError("unknown_priority")
    target = mappings.priority_values[raw]
    return (TaskPriority(target) if target is not None else None), raw


def _title(file_data: _FileData, mappings: TaskNotesMappings) -> str:
    filename = PurePosixPath(file_data.relative_path).name
    filename_title = filename[:-3] if filename.lower().endswith(".md") else filename
    if mappings.title_mode == "filename":
        value = filename_title
    elif mappings.title_mode == "frontmatter" and mappings.title_property:
        source_title = file_data.frontmatter.get(mappings.title_property)
        value = source_title if isinstance(source_title, str) and source_title.strip() else filename_title
    else:
        raise TaskNotesReadError("configuration_incomplete")
    if not value.strip():
        raise TaskNotesReadError("missing_task_title")
    return value


def _parse_link(value: str) -> _ParsedLink:
    raw = value.strip()
    if raw.startswith("[[") and raw.endswith("]]"):
        inner = raw[2:-2]
        target = inner.split("|", 1)[0].split("#", 1)[0].strip()
        if not target:
            raise TaskNotesReadError("invalid_task_link")
        return _ParsedLink(target, "wikilink")
    markdown = re.fullmatch(r"\[[^\]]*\]\(([^)]+)\)", raw)
    if markdown:
        target = markdown.group(1).split("#", 1)[0].strip()
        if not target:
            raise TaskNotesReadError("invalid_task_link")
        return _ParsedLink(target, "markdown")
    if not raw or "\x00" in raw or "\\" in raw or "://" in raw:
        raise TaskNotesReadError("invalid_task_link")
    return _ParsedLink(raw.split("#", 1)[0], "plain")


def _normalise_project_target(
    link: _ParsedLink,
    source_location: str,
    *,
    source_relative_prefix: str | None,
) -> str:
    target = link.target.strip()
    if not target:
        raise TaskNotesReadError("invalid_project")
    unknown_qualified_wikilink = (
        source_relative_prefix is None
        and link.format == "wikilink"
        and "/" in target
        and not target.startswith(("./", "../"))
    )
    if link.format == "wikilink" and not target.startswith(("/", "./", "../")) and "/" not in target:
        normalized = target
    else:
        if target.startswith("/"):
            candidate = target.lstrip("/")
        elif link.format == "wikilink" and "/" in target and not target.startswith(("./", "../")):
            candidate = target
        else:
            candidate = posixpath.join(posixpath.dirname(source_location), target)
        normalized = posixpath.normpath(candidate)
        if normalized == ".." or normalized.startswith("../") or normalized.startswith("/"):
            raise TaskNotesReadError("project_path_out_of_scope")
    if normalized.lower().endswith(".md"):
        normalized = normalized[:-3]
    if unknown_qualified_wikilink:
        return f"vault:{normalized}"
    return f"path:{normalized}" if "/" in normalized else f"name:{normalized}"


def _project_name(project_ref: str, alias: str | None) -> str:
    if alias and alias.strip():
        return alias.strip()
    target = project_ref.split(":", 1)[1]
    name = PurePosixPath(target).name
    return name or target


def _project_from_frontmatter(
    frontmatter: dict[str, Any],
    mappings: TaskNotesMappings,
    *,
    account_id: str,
    namespace: str,
    source_location: str,
    source_relative_prefix: str | None,
) -> tuple[Project | None, TaskProjectMapping | None]:
    property_name = mappings.project_property
    if property_name is None or property_name not in frontmatter or frontmatter[property_name] is None:
        return None, None
    raw = frontmatter[property_name]
    values = raw if isinstance(raw, list) else [raw]
    if not values:
        return None, None
    if len(values) > 1:
        raise TaskNotesReadError("multiple_projects_unsupported")
    if not isinstance(values[0], str):
        raise TaskNotesReadError("unsupported_project")
    raw_link = values[0]
    link = _parse_link(raw_link)
    project_ref = _normalise_project_target(
        link,
        source_location,
        source_relative_prefix=source_relative_prefix,
    )
    project_id = str(uuid5(NAMESPACE_URL, f"tasknotes-project\x00{account_id}\x00{namespace}\x00{project_ref}"))
    alias = raw_link[2:-2].split("|", 1)[1].strip() if raw_link.startswith("[[") and "|" in raw_link else None
    project = Project(id=project_id, name=_project_name(project_ref, alias), display_color=None)
    mapping = TaskProjectMapping(
        account_id=account_id,
        namespace=namespace,
        external_ref=project_ref,
        project_id=project_id,
    )
    return project, mapping


def _explicit_blocked(frontmatter: dict[str, Any], mappings: TaskNotesMappings) -> bool:
    if mappings.blocked_property is None or mappings.blocked_property not in frontmatter:
        return False
    value = frontmatter[mappings.blocked_property]
    if not isinstance(value, bool):
        raise TaskNotesReadError("unsupported_blocked_value")
    return value


def _dependency_values(frontmatter: dict[str, Any], mappings: TaskNotesMappings) -> tuple[str, ...]:
    if mappings.dependencies_property is None:
        raise TaskNotesReadError("configuration_incomplete")
    value = frontmatter.get(mappings.dependencies_property)
    if value in (None, "", []):
        return ()
    if mappings.dependency_mode == "none":
        raise TaskNotesReadError("dependencies_unmapped")
    if not isinstance(value, list):
        raise TaskNotesReadError("unsupported_dependency")
    links: list[str] = []
    seen: set[str] = set()
    for entry in value:
        if not isinstance(entry, dict) or not isinstance(entry.get("uid"), str):
            raise TaskNotesReadError("unsupported_dependency")
        reltype = entry.get("reltype", "FINISHTOSTART")
        if reltype not in {"FINISHTOSTART", "STARTTOSTART", "FINISHTOFINISH", "STARTTOFINISH"}:
            raise TaskNotesReadError("unsupported_dependency")
        gap = entry.get("gap")
        if gap is not None and (not isinstance(gap, str) or not _DURATION_RE.fullmatch(gap)):
            raise TaskNotesReadError("unsupported_dependency")
        parsed = _parse_link(entry["uid"])
        normalized = f"{parsed.format}:{parsed.target}"
        if normalized in seen:
            raise TaskNotesReadError("duplicate_dependency")
        seen.add(normalized)
        links.append(entry["uid"])
    return tuple(links)


def _vault_relative_target(
    link: _ParsedLink,
    source_location: str,
    source_prefix: str | None,
) -> tuple[str, bool] | None:
    target = link.target.strip()
    if not target or "://" in target or "\\" in target:
        return None
    vault_qualified = target.startswith("/") or (
        link.format == "wikilink"
        and "/" in target
        and not target.startswith(("./", "../"))
    )
    if vault_qualified:
        candidate = target.lstrip("/")
    else:
        full_source_path = posixpath.join(source_prefix or "", source_location)
        candidate = posixpath.join(posixpath.dirname(full_source_path), target)
    normalized = posixpath.normpath(candidate)
    if normalized in {".", ".."} or normalized.startswith("../") or normalized.startswith("/"):
        raise TaskNotesReadError("dependency_path_traversal")
    if not normalized.lower().endswith(".md"):
        normalized += ".md"
    return normalized, vault_qualified


def _resolve_dependency(
    raw_link: str,
    source_location: str,
    source_prefix: str | None,
    archive_prefix: str | None,
    task_by_path: dict[str, _Candidate],
    tasks_by_basename: dict[str, list[_Candidate]],
    mappings: TaskNotesMappings,
    archive: _DependencyArchive | None,
) -> tuple[str | None, bool]:
    link = _parse_link(raw_link)
    if (
        link.format == "wikilink"
        and not link.target.startswith(("/", "./", "../"))
        and "/" not in link.target
    ):
        name = link.target
        if name.lower().endswith(".md"):
            name = name[:-3]
        matches = tasks_by_basename.get(name, [])
        if len(matches) > 1:
            raise TaskNotesReadError("ambiguous_dependency")
        if matches:
            blocker = matches[0]
            return (
                blocker.task.id,
                blocker.source_status in mappings.completed_status_values,
            )
        if archive is None:
            raise TaskNotesReadError("unresolved_dependency")
        archive_name = link.target
        if not archive_name.lower().endswith(".md"):
            archive_name += ".md"
        return None, archive.completed(archive_name, mappings)

    resolved = _vault_relative_target(link, source_location, source_prefix)
    if resolved is None:
        raise TaskNotesReadError("invalid_task_link")
    target, vault_qualified = resolved
    if not vault_qualified:
        relative = target
        if source_prefix is not None:
            if not _under_prefix(target, source_prefix):
                raise TaskNotesReadError("dependency_out_of_scope")
            relative = target[len(source_prefix) + 1 :] if source_prefix else target
        blocker = task_by_path.get(relative)
        if blocker is not None:
            return (
                blocker.task.id,
                blocker.source_status in mappings.completed_status_values,
            )
        raise TaskNotesReadError("unresolved_dependency")

    if archive_prefix is not None and _under_prefix(target, archive_prefix):
        if archive is None:
            raise TaskNotesReadError("dependency_out_of_scope")
        relative = target[len(archive_prefix) + 1 :] if archive_prefix else target
        return None, archive.completed(relative, mappings)
    if source_prefix is None:
        raise TaskNotesReadError("dependency_out_of_scope")
    if _under_prefix(target, source_prefix):
        relative = target[len(source_prefix) + 1 :] if source_prefix else target
        blocker = task_by_path.get(relative)
        if blocker is not None:
            return (
                blocker.task.id,
                blocker.source_status in mappings.completed_status_values,
            )
        raise TaskNotesReadError("unresolved_dependency")
    raise TaskNotesReadError("dependency_out_of_scope")

def _task_file(frontmatter: dict[str, Any], body: str, mappings: TaskNotesMappings) -> bool:
    if mappings.task_detection_method == "property":
        name = mappings.task_marker_property
        if name is None or name not in frontmatter:
            return False
        expected = mappings.task_marker_value
        if expected is None or expected == "":
            return True
        value = frontmatter[name]
        if isinstance(value, (list, dict)):
            raise TaskNotesReadError("invalid_task_marker")
        return _source_scalar(value) == expected
    if mappings.task_detection_method == "tag":
        if mappings.task_tag is None:
            raise TaskNotesReadError("configuration_incomplete")
        tag_name = mappings.tags_property
        if tag_name is None:
            raise TaskNotesReadError("configuration_incomplete")
        tags = _tags(frontmatter.get(tag_name))
        normalized = mappings.task_tag.lstrip("#").casefold()
        return any(tag.casefold() == normalized for tag in tags) or _tag_in_body(body, mappings.task_tag)
    raise TaskNotesReadError("configuration_incomplete")


class TaskNotesReader:
    """Read a bounded, read-only TaskNotes directory using explicit source mappings."""

    def read(
        self,
        configuration: TaskNotesConfiguration,
        *,
        scope_id: str,
        observed_at: datetime | None = None,
        dependency_archive_root: Path | None = None,
        namespace: str = TASKNOTES_NAMESPACE,
    ) -> TaskNotesScan:
        captured_at = (observed_at or datetime.now(UTC)).astimezone(UTC)
        if (
            not configuration.enabled
            or configuration.source_key is None
            or configuration.task_root is None
            or not configuration.has_required_mappings
            or (
                dependency_archive_root is not None
                and configuration.dependency_archive_root is None
            )
        ):
            return TaskNotesScan((), (), (), False, ("configuration_incomplete",), 0, 0, captured_at)

        root = configuration.task_root
        flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
        try:
            root_fd = os.open(root, flags)
        except OSError:
            return TaskNotesScan((), (), (), False, ("task_root_unavailable",), 0, 0, captured_at)

        diagnostics: list[str] = []
        markdown_files: list[tuple[str, os.stat_result]] = []
        directory_stats: dict[tuple[str, ...], os.stat_result] = {}
        entry_count = 0
        started = time.monotonic()
        root_before = os.fstat(root_fd)
        if not stat.S_ISDIR(root_before.st_mode):
            os.close(root_fd)
            return TaskNotesScan((), (), (), False, ("task_root_unavailable",), 0, 0, captured_at)

        archive_path = configuration.archive_relative_path
        excluded_paths = tuple(configuration.excluded_relative_paths)

        def issue(code: str) -> None:
            if code not in diagnostics and len(diagnostics) < _MAX_DIAGNOSTICS:
                diagnostics.append(code)

        def walk(directory_fd: int, parent: tuple[str, ...], depth: int) -> None:
            nonlocal entry_count
            if depth > MAX_DIRECTORY_DEPTH:
                issue("source_resource_limit")
                return
            before = os.fstat(directory_fd)
            directory_stats[parent] = before
            try:
                with os.scandir(directory_fd) as entries:
                    names: list[str] = []
                    for entry in entries:
                        entry_count += 1
                        if entry_count > MAX_DIRECTORY_ENTRIES:
                            issue("source_resource_limit")
                            break
                        names.append(entry.name)
                names.sort()
            except OSError:
                issue("source_read_failed")
                return

            for name in names:
                if time.monotonic() - started > MAX_SCAN_SECONDS:
                    issue("source_resource_limit")
                    break
                relative_parts = (*parent, name)
                relative = PurePosixPath(*relative_parts).as_posix()
                try:
                    metadata = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
                except OSError:
                    issue("source_changed")
                    continue
                if stat.S_ISLNK(metadata.st_mode):
                    issue("source_symlink_unsupported")
                    continue
                excluded = _is_archive_or_excluded(relative, archive_path, excluded_paths)
                if excluded:
                    if not stat.S_ISDIR(metadata.st_mode):
                        issue("invalid_excluded_folder")
                    continue
                if (
                    name.casefold().endswith(".icloud")
                    or bool(
                        getattr(metadata, "st_flags", 0)
                        & getattr(stat, "SF_DATALESS", 0x40000000)
                    )
                ):
                    issue("icloud_item_not_downloaded")
                    continue
                if stat.S_ISDIR(metadata.st_mode):
                    child_flags = (
                        os.O_RDONLY
                        | getattr(os, "O_DIRECTORY", 0)
                        | getattr(os, "O_NOFOLLOW", 0)
                    )
                    try:
                        child_fd = os.open(name, child_flags, dir_fd=directory_fd)
                    except OSError:
                        issue("source_changed")
                        continue
                    try:
                        walk(child_fd, relative_parts, depth + 1)
                    finally:
                        os.close(child_fd)
                elif stat.S_ISREG(metadata.st_mode) and name.lower().endswith(".md"):
                    if len(markdown_files) >= MAX_MARKDOWN_FILES:
                        issue("source_resource_limit")
                        break
                    markdown_files.append((relative, metadata))
            after = os.fstat(directory_fd)
            if not _same_stat(before, after):
                issue("source_changed")

        try:
            walk(root_fd, (), 0)
            if not _same_stat(root_before, os.fstat(root_fd)):
                issue("source_changed")
        except OSError:
            issue("source_read_failed")

        if diagnostics:
            os.close(root_fd)
            return TaskNotesScan((), (), (), False, tuple(diagnostics), len(markdown_files), 0, captured_at)

        candidates: list[_Candidate] = []
        seen_external_ids: set[str] = set()
        project_records: dict[str, tuple[Project, TaskProjectMapping]] = {}
        total_bytes = 0
        for relative_path, original_stat in markdown_files:
            if time.monotonic() - started > MAX_SCAN_SECONDS:
                issue("source_resource_limit")
                break
            if (
                original_stat.st_size > MAX_FILE_BYTES
                and configuration.mappings.task_detection_method == "tag"
            ):
                issue("source_resource_limit")
                break
            try:
                file_fd = _open_source_file(root_fd, relative_path, directory_stats)
            except OSError:
                issue("source_changed")
                break

            try:
                opened_stat = os.fstat(file_fd)
                if not stat.S_ISREG(opened_stat.st_mode) or not _same_stat(original_stat, opened_stat):
                    issue("source_changed")
                    continue
                if configuration.mappings.task_detection_method == "property":
                    initial_bytes, has_frontmatter = _read_frontmatter_prefix(file_fd)
                    total_bytes += len(initial_bytes)
                    if total_bytes > MAX_TOTAL_BYTES:
                        issue("source_resource_limit")
                        break
                    if not has_frontmatter:
                        after = os.fstat(file_fd)
                        if not _same_stat(opened_stat, after):
                            issue("source_changed")
                        continue
                    boundary = _frontmatter_end(initial_bytes)
                    if boundary is None:
                        issue("invalid_frontmatter")
                        break
                    frontmatter_start, frontmatter_end, _ = boundary
                    if frontmatter_end > MAX_FRONTMATTER_BYTES:
                        issue("source_resource_limit")
                        break
                    frontmatter = _decode_frontmatter(
                        initial_bytes[frontmatter_start:frontmatter_end]
                    )
                    try:
                        is_task = _task_file(frontmatter, "", configuration.mappings)
                    except TaskNotesReadError as error:
                        issue(error.code)
                        continue
                    if not is_task:
                        after = os.fstat(file_fd)
                        if not _same_stat(opened_stat, after):
                            issue("source_changed")
                        continue
                    if opened_stat.st_size > MAX_FILE_BYTES:
                        issue("source_resource_limit")
                        break
                    os.lseek(file_fd, len(initial_bytes), os.SEEK_SET)
                    body_bytes = _read_full(
                        file_fd,
                        opened_stat.st_size - len(initial_bytes),
                        total_bytes,
                    )
                    total_bytes += len(body_bytes)
                    raw_content = initial_bytes + body_bytes
                else:
                    raw_content = _read_full(file_fd, opened_stat.st_size, total_bytes)
                    total_bytes += len(raw_content)
                after = os.fstat(file_fd)
                if not _same_stat(opened_stat, after):
                    issue("source_changed")
                    continue
            except (OSError, TaskNotesReadError) as error:
                issue(error.code if isinstance(error, TaskNotesReadError) else "source_read_failed")
                break
            finally:
                os.close(file_fd)
            try:
                boundary = _frontmatter_end(raw_content)
                if boundary is None:
                    frontmatter = {}
                    body = raw_content.decode("utf-8-sig")
                else:
                    frontmatter_start, frontmatter_end, body_start = boundary
                    frontmatter = _decode_frontmatter(
                        raw_content[frontmatter_start:frontmatter_end]
                    )
                    body = raw_content[body_start:].decode("utf-8")
            except (UnicodeDecodeError, TaskNotesReadError):
                issue("invalid_task_encoding")
                continue
            try:
                if not _task_file(frontmatter, body, configuration.mappings):
                    continue
                filename = PurePosixPath(relative_path).name
                external_id = filename
                if external_id in seen_external_ids:
                    issue("duplicate_task_filename")
                    continue
                seen_external_ids.add(external_id)
                mappings = configuration.mappings
                recurrence = frontmatter.get(mappings.recurrence_property or "")
                if recurrence not in (None, "", False):
                    issue("recurrence_unsupported")
                    continue
                if mappings.status_property is None or mappings.status_property not in frontmatter:
                    raise TaskNotesReadError("missing_task_status")
                source_status, status_value = _task_status(frontmatter[mappings.status_property], mappings)
                priority, source_priority = _task_priority(frontmatter, mappings)
                explicitly_blocked = _explicit_blocked(frontmatter, mappings) or (
                    source_status in mappings.blocked_status_values
                )
                project, project_mapping = _project_from_frontmatter(
                    frontmatter,
                    mappings,
                    account_id=configuration.source_key,
                    namespace=namespace,
                    source_location=relative_path,
                    source_relative_prefix=configuration.source_relative_prefix,
                )
                title = _title(_FileData(relative_path, frontmatter, body), mappings)
                deadline = None
                if mappings.deadline_property and mappings.deadline_property in frontmatter:
                    deadline = _date_or_instant(frontmatter[mappings.deadline_property], mappings)
                planned_for = None
                if mappings.planned_for_property and mappings.planned_for_property in frontmatter:
                    planned_for = _local_date(frontmatter[mappings.planned_for_property], mappings)
                opportunity_for = None
                if mappings.opportunity_for_property and mappings.opportunity_for_property in frontmatter:
                    opportunity_for = _local_date(frontmatter[mappings.opportunity_for_property], mappings)
                tags = _tags(frontmatter.get(mappings.tags_property)) if mappings.tags_property else []
                source_created_at = _property_time(frontmatter, mappings.source_created_property, mappings.source_timezone)
                source_updated_at = _property_time(frontmatter, mappings.source_updated_property, mappings.source_timezone)
                dependencies = _dependency_values(frontmatter, mappings)
                source_location = relative_path
                source_url = None
                if (
                    configuration.vault_name is not None
                    and configuration.source_relative_prefix is not None
                ):
                    file_in_vault = posixpath.join(
                        configuration.source_relative_prefix, source_location
                    )
                    source_url = "obsidian://open?" + urlencode(
                        {"vault": configuration.vault_name, "file": file_in_vault},
                        quote_via=quote,
                    )
                source = SourceRef(
                    account_id=configuration.source_key,
                    resource_kind="task",
                    namespace=namespace,
                    external_id=external_id,
                    source_url=source_url,
                )
                canonical_status = (
                    TaskStatus.BACKLOG
                    if explicitly_blocked and status_value not in (TaskStatus.DONE, TaskStatus.CANCELED)
                    else status_value
                )
                task = Task(
                    id=entity_id(source),
                    source=source,
                    title=title,
                    description=body if body.strip() else None,
                    status=canonical_status,
                    source_status=source_status,
                    blocked=explicitly_blocked,
                    priority=priority,
                    source_priority=source_priority,
                    deadline=deadline,
                    planned_for=planned_for,
                    opportunity_for=opportunity_for,
                    project_id=project.id if project else None,
                    source_collection_ref=scope_id,
                    source_location=source_location,
                    tags=tags,
                    source_created_at=source_created_at,
                    source_updated_at=source_updated_at,
                )
                candidates.append(
                    _Candidate(
                        file=_FileData(relative_path, frontmatter, body),
                        task=task,
                        source_status=source_status,
                        dependencies=dependencies,
                        explicitly_blocked=explicitly_blocked,
                    )
                )
                if project is not None and project_mapping is not None:
                    project_records[project_mapping.external_ref] = (project, project_mapping)
            except TaskNotesReadError as error:
                issue(error.code)
            except (ValueError, TypeError, KeyError):
                issue("unsupported_task_data")
        os.close(root_fd)
        archive = None
        if not diagnostics and configuration.dependency_archive_root is not None:
            archive_root = dependency_archive_root or Path(
                configuration.dependency_archive_root
            )
            try:
                archive = _DependencyArchive(archive_root)
            except TaskNotesReadError as error:
                return TaskNotesScan(
                    (), (), (), False, (error.code,), len(markdown_files), total_bytes, captured_at
                )

        try:
            if not diagnostics:
                task_by_path = {
                    candidate.file.relative_path: candidate for candidate in candidates
                }
                tasks_by_basename: dict[str, list[_Candidate]] = {}
                for candidate in candidates:
                    basename = PurePosixPath(candidate.file.relative_path).name
                    stem = basename[:-3] if basename.lower().endswith(".md") else basename
                    tasks_by_basename.setdefault(stem, []).append(candidate)
                updated_candidates: list[_Candidate] = []
                for candidate in candidates:
                    blocked = candidate.explicitly_blocked
                    if candidate.dependencies:
                        if configuration.mappings.dependency_mode != "unresolved_only":
                            issue("dependencies_unmapped")
                            break
                        for dependency in candidate.dependencies:
                            if time.monotonic() - started > MAX_SCAN_SECONDS:
                                issue("source_resource_limit")
                                break
                            try:
                                blocker_id, completed = _resolve_dependency(
                                    dependency,
                                    candidate.file.relative_path,
                                    configuration.source_relative_prefix,
                                    configuration.dependency_archive_prefix,
                                    task_by_path,
                                    tasks_by_basename,
                                    configuration.mappings,
                                    archive,
                                )
                            except TaskNotesReadError as error:
                                issue(error.code)
                                break
                            if blocker_id == candidate.task.id:
                                issue("self_dependency")
                                break
                            if not completed:
                                blocked = True
                        if diagnostics:
                            break
                    canonical_status = (
                        TaskStatus.BACKLOG
                        if candidate.explicitly_blocked
                        and candidate.task.status not in (TaskStatus.DONE, TaskStatus.CANCELED)
                        else candidate.task.status
                    )
                    updated_candidates.append(
                        _Candidate(
                            file=candidate.file,
                            task=candidate.task.model_copy(
                                update={"blocked": blocked, "status": canonical_status}
                            ),
                            source_status=candidate.source_status,
                            dependencies=(),
                            explicitly_blocked=candidate.explicitly_blocked,
                        )
                    )
                candidates = updated_candidates
        finally:
            if archive is not None:
                total_bytes += archive.bytes_read
                try:
                    archive.verify_root()
                except TaskNotesReadError as error:
                    issue(error.code)
                archive.close()

        if diagnostics:
            return TaskNotesScan(
                (), (), (), False, tuple(diagnostics), len(markdown_files), total_bytes, captured_at
            )

        projects = tuple(
            project_records[key][0]
            for key in sorted(project_records)
        )
        project_mappings = tuple(
            project_records[key][1]
            for key in sorted(project_records)
        )
        tasks = tuple(sorted((candidate.task for candidate in candidates), key=lambda item: item.source.external_id))
        return TaskNotesScan(
            tasks=tasks,
            projects=projects,
            project_mappings=project_mappings,
            complete=True,
            diagnostics=(),
            files_seen=len(markdown_files),
            bytes_read=total_bytes,
            observed_at=captured_at,
        )
