"""Publish verified reports exclusively beneath an operator-owned local directory."""

import os
import stat
import sys
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from pathlib import Path
from uuid import uuid4

from .report_document import ReportError


@contextmanager
def _directory(root: Path) -> Iterator[int | None]:
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        open_directory = kernel.CreateFileW
        open_directory.argtypes = (
            wintypes.LPCWSTR,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.LPVOID,
            wintypes.DWORD,
            wintypes.DWORD,
            wintypes.HANDLE,
        )
        open_directory.restype = wintypes.HANDLE
        close = kernel.CloseHandle
        close.argtypes = (wintypes.HANDLE,)
        with ExitStack() as stack:
            for path in reversed((root, *root.parents[:-1])):
                # Hold each directory without FILE_SHARE_DELETE until publication ends.
                handle = open_directory(str(path), 0x80, 3, None, 3, 0x02200000, None)
                if handle == ctypes.c_void_p(-1).value:
                    raise OSError("Cannot pin output directory")
                stack.callback(close, handle)
                info = path.lstat()
                if info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                    raise OSError("Output reparse point denied")
                if not stat.S_ISDIR(info.st_mode):
                    raise OSError("Output must be a directory")
            yield None
        return

    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    with ExitStack() as stack:
        fd = os.open(root.anchor, flags)
        stack.callback(os.close, fd)
        for part in root.parts[1:]:
            fd = os.open(part, flags, dir_fd=fd)
            stack.callback(os.close, fd)
        yield fd


class OutputDirectory:
    def __init__(self, path: Path) -> None:
        root = path.absolute()
        if ".." in root.parts or root == root.parent or root.drive.startswith("\\\\"):
            raise ReportError("invalid_report_output")
        try:
            with _directory(root):
                self.root = root
        except OSError:
            raise ReportError("invalid_report_output") from None

    def publish(self, name: str, payload: bytes) -> None:
        # Names are generated from UUID, language and format by the catalog.
        if Path(name).name != name or ":" in name or not name or name in {".", ".."}:
            raise ReportError("invalid_report_output")
        temporary = f".report-{uuid4().hex}.tmp"
        try:
            with _directory(self.root) as directory:
                staged = str(self.root / temporary) if directory is None else temporary
                destination = str(self.root / name) if directory is None else name
                flags = os.O_CREAT | os.O_EXCL | os.O_RDWR | getattr(os, "O_BINARY", 0)
                fd = os.open(staged, flags, 0o600, dir_fd=directory)
                try:
                    with os.fdopen(fd, "w+b") as stream:
                        stream.write(payload)
                        stream.flush()
                        os.fsync(stream.fileno())
                        stream.seek(0)
                        if stream.read(len(payload) + 1) != payload:
                            raise ReportError("export_verification_failed")
                        info = os.fstat(stream.fileno())
                        staged_info = os.stat(staged, dir_fd=directory, follow_symlinks=False)
                        if not os.path.samestat(info, staged_info) or info.st_nlink != 1:
                            raise ReportError("report_output_failed")
                    if directory is None:
                        os.link(staged, destination)
                    else:
                        os.link(
                            staged,
                            destination,
                            src_dir_fd=directory,
                            dst_dir_fd=directory,
                            follow_symlinks=False,
                        )
                finally:
                    os.unlink(staged, dir_fd=directory)
        except FileExistsError:
            raise ReportError("report_output_exists") from None
        except OSError:
            raise ReportError("report_output_failed") from None
