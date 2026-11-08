from __future__ import annotations

import hmac
import os
import secrets
import stat
import sys
import threading
from pathlib import Path

from app.security.credential_store import CredentialStoreUnavailable


KEY_BYTES = 32


class KeyHandoff:
    """Consumes restricted key files and keeps one process key until restart."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self._key: bytes | None = None
        self._error = False
        self._blocked = False
        self._lock = threading.RLock()

    @property
    def state(self) -> str:
        with self._lock:
            self.load()
            if self._key is not None:
                return "unlocked"
            return "unavailable" if self._error else "locked"

    def get_key(self) -> bytes | None:
        with self._lock:
            self.load()
            return self._key

    def _consume_pending(self) -> tuple[bool, bytes | None]:
        try:
            directory = self.path.parent.stat()
            if (
                not stat.S_ISDIR(directory.st_mode)
                or stat.S_IMODE(directory.st_mode) != 0o700
                or directory.st_uid != os.geteuid()
            ):
                self._key = None
                self._error = True
                return True, None
        except FileNotFoundError:
            return False, None
        except OSError:
            self._key = None
            self._error = True
            return True, None

        descriptor = -1
        try:
            # O_NONBLOCK: a planted FIFO must not hang open(); harmless for regular files.
            descriptor = os.open(
                self.path, os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_NOFOLLOW", 0)
            )
        except FileNotFoundError:
            return False, None
        except OSError:
            self._key = None
            self._error = True
            return True, None
        try:
            # Check the opened inode itself, not the path, so a swap after the check is impossible.
            info = os.fstat(descriptor)
            if (
                not stat.S_ISREG(info.st_mode)
                or stat.S_IMODE(info.st_mode) != 0o600
                or info.st_uid != os.geteuid()
            ):
                self._key = None
                self._error = True
                return True, None
            key = bytearray()
            while len(key) <= KEY_BYTES:
                chunk = os.read(descriptor, KEY_BYTES + 1 - len(key))
                if not chunk:
                    break
                key.extend(chunk)
            os.close(descriptor)
            descriptor = -1
            self.path.unlink()
        except OSError:
            self._key = None
            self._error = True
            return True, None
        finally:
            if descriptor >= 0:
                os.close(descriptor)
        if len(key) != KEY_BYTES:
            self._key = None
            self._error = True
            return True, None
        return True, bytes(key)

    def load(self) -> None:
        with self._lock:
            if self._blocked:
                self._consume_pending()
                return
            present, pending_key = self._consume_pending()
            if not present or pending_key is None:
                return
            if self._key is None:
                self._key = pending_key
                self._error = False
            elif hmac.compare_digest(self._key, pending_key):
                self._error = False
            else:
                self._key = None
                self._error = True
                self._blocked = True


def receive_key(path: Path, input_stream=None) -> None:
    """Install exactly one 256-bit key from stdin; never echo key material."""
    stream = sys.stdin.buffer if input_stream is None else input_stream
    key = stream.read(KEY_BYTES + 1)
    if len(key) != KEY_BYTES:
        raise CredentialStoreUnavailable("key handoff input has an invalid length")
    path = Path(path)
    temporary = path.parent / f".{path.name}.{secrets.token_hex(12)}.tmp"
    descriptor = -1
    try:
        info = path.parent.stat()
        if (
            not stat.S_ISDIR(info.st_mode)
            or stat.S_IMODE(info.st_mode) != 0o700
            or info.st_uid != os.geteuid()
        ):
            raise CredentialStoreUnavailable("key handoff directory is unsafe")
        descriptor = os.open(
            temporary,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
            0o600,
        )
        os.fchmod(descriptor, 0o600)
        view = memoryview(key)
        while view:
            written = os.write(descriptor, view)
            view = view[written:]
        os.fsync(descriptor)
        os.close(descriptor)
        descriptor = -1
        # Publish only after fsync; hard-link creation cannot replace a pending key.
        os.link(temporary, path, follow_symlinks=False)
        temporary.unlink()
        directory_fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    except FileExistsError:
        raise CredentialStoreUnavailable("key handoff is already pending") from None
    except CredentialStoreUnavailable:
        raise
    except OSError:
        raise CredentialStoreUnavailable("key handoff could not be stored") from None
    finally:
        if descriptor >= 0:
            os.close(descriptor)
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass


def credential_directory_is_empty(path: Path) -> bool:
    """Return true only when the configured private directory is inspectably empty."""
    descriptor = -1
    try:
        descriptor = os.open(
            path,
            os.O_RDONLY
            | getattr(os, "O_DIRECTORY", 0)
            | getattr(os, "O_NOFOLLOW", 0),
        )
        info = os.fstat(descriptor)
        if (
            not stat.S_ISDIR(info.st_mode)
            or stat.S_IMODE(info.st_mode) != 0o700
            or info.st_uid != os.geteuid()
        ):
            return False
        with os.scandir(descriptor) as entries:
            return next(entries, None) is None
    except OSError:
        return False
    finally:
        if descriptor >= 0:
            os.close(descriptor)


def main() -> int:
    from app.config import load_config

    settings = load_config()
    if sys.argv[1:] == ["assert-empty-vault"]:
        return 0 if credential_directory_is_empty(settings.credential_directory) else 1
    if sys.argv[1:]:
        return 2
    receive_key(settings.key_handoff_path)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except CredentialStoreUnavailable:
        raise SystemExit(1)
