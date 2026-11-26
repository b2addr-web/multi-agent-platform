"""Load an operator-owned, allowlisted snapshot before opening the MCP transport."""

import os
import re
import stat
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Annotated

from pydantic import StringConstraints

from .business import MAX_INPUT_BYTES, WeeklyRow

SOURCE_PATTERN = r"^[a-z][a-z0-9_-]{0,47}$"
SourceId = Annotated[str, StringConstraints(pattern=SOURCE_PATTERN, max_length=48)]
MAX_SOURCES = 16
_COMPONENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9_. -]{0,99}")
_DEVICE = re.compile(r"(?:con|prn|aux|nul|com[0-9]|lpt[0-9])(?:[. ].*)?", re.IGNORECASE)


def _relative_parts(relative: str, suffixes: tuple[str, ...] = (".json",)) -> list[str]:
    parts = relative.split("/")
    if (
        len(parts) > 12
        or any(
            not _COMPONENT.fullmatch(part) or part.endswith((".", " ")) or _DEVICE.fullmatch(part)
            for part in parts
        )
        or not parts[-1].lower().endswith(suffixes)
    ):
        raise ValueError("Invalid source path")
    return parts


def _check_file(info: os.stat_result) -> None:
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError("Source must be a regular, unlinked file")


def _read_descriptor(fd: int, limit: int) -> bytes:
    _check_file(os.fstat(fd))
    with os.fdopen(os.dup(fd), "rb") as stream:
        payload = stream.read(limit + 1)
    if len(payload) > limit:
        raise ValueError("Source exceeds byte limit")
    return payload


def _posix_read(root: Path, parts: list[str], limit: int) -> bytes:
    # Relative opens through verified directory descriptors prevent link-swap races.
    directory_flag: int = getattr(os, "O_DIRECTORY")
    nofollow: int = getattr(os, "O_NOFOLLOW")
    nonblock: int = getattr(os, "O_NONBLOCK")
    flags = os.O_RDONLY | directory_flag | nofollow
    # Open the canonical root from the filesystem anchor one component at a time.
    directory = os.open(root.anchor, flags)
    try:
        for part in (*root.parts[1:], *parts[:-1]):
            child = os.open(part, flags, dir_fd=directory)
            os.close(directory)
            directory = child
        file = os.open(parts[-1], os.O_RDONLY | nofollow | nonblock, dir_fd=directory)
        try:
            return _read_descriptor(file, limit)
        finally:
            os.close(file)
    finally:
        os.close(directory)


def _windows_read(root: Path, parts: list[str], limit: int) -> bytes:
    if sys.platform != "win32":
        raise OSError("Windows required")
    import ctypes
    import msvcrt
    from ctypes import wintypes

    path = root
    for part in parts:
        path = path / part
        attrs = path.lstat().st_file_attributes
        if attrs & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError("Reparse point denied")
    _check_file(path.lstat())
    with path.open("rb") as stream:
        # Validate the opened handle before reading, even if a parent was swapped.
        resolve = ctypes.WinDLL("kernel32", use_last_error=True).GetFinalPathNameByHandleW
        resolve.argtypes = (wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, wintypes.DWORD)
        resolve.restype = wintypes.DWORD
        buffer = ctypes.create_unicode_buffer(32768)
        size = resolve(msvcrt.get_osfhandle(stream.fileno()), buffer, len(buffer), 0)
        expected = "\\\\?\\" + str(path)
        if not 0 < size < len(buffer) or os.path.normcase(buffer.value) != os.path.normcase(
            expected
        ):
            raise ValueError("Source handle is outside the configured path")
        return _read_descriptor(stream.fileno(), limit)


def read_local_source(
    root: Path,
    relative: str,
    suffixes: tuple[str, ...],
    limit: int,
) -> bytes:
    root = root.resolve(strict=True)
    if not root.is_dir() or (sys.platform == "win32" and root.drive.startswith("\\\\")):
        raise ValueError("A local source directory is required")
    parts = _relative_parts(relative, suffixes)
    read = _windows_read if sys.platform == "win32" else _posix_read
    return read(root, parts, limit)


def load_sources(root: Path | None, entries: Sequence[str]) -> dict[str, WeeklyRow]:
    if not entries:
        return {}
    if root is None or len(entries) > MAX_SOURCES:
        raise ValueError("Configure a source root and at most 16 sources")
    root = root.resolve(strict=True)
    if not root.is_dir() or (sys.platform == "win32" and root.drive.startswith("\\\\")):
        raise ValueError("A local source directory is required")
    sources: dict[str, WeeklyRow] = {}
    for entry in entries:
        source_id, separator, relative = entry.partition("=")
        if not separator or not re.fullmatch(SOURCE_PATTERN, source_id) or source_id in sources:
            raise ValueError("Invalid or duplicate source identifier")
        row = WeeklyRow.model_validate_json(
            read_local_source(root, relative, (".json",), MAX_INPUT_BYTES)
        )
        if (
            "lineage" in row.model_fields_set
            or row.source_id != source_id
            or not re.fullmatch(r"\d{4}-W(0[1-9]|[1-4]\d|5[0-3])", row.week)
        ):
            raise ValueError("Source identifier or week does not match the supported schema")
        sources[source_id] = row
    return sources
