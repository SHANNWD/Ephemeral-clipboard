"""Locked, zeroed storage for sensitive key material."""

from __future__ import annotations

import ctypes
import mmap
import sys
import threading
import warnings
from types import TracebackType
from typing import cast

_lock_warning_emitted = False
_locked_page_references: dict[int, int] = {}
_locked_page_lock = threading.Lock()


def _pages(address: int, size: int) -> tuple[int, ...]:
    page_size = mmap.PAGESIZE
    first_page = address - address % page_size
    last_page = address + size - 1
    return tuple(range(first_page, last_page - last_page % page_size + page_size, page_size))


def _lock_memory(address: int, size: int) -> bool:
    try:
        if sys.platform == "win32":
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            virtual_lock = kernel32.VirtualLock
            virtual_lock.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
            virtual_lock.restype = ctypes.c_int
            with _locked_page_lock:
                if cast(int, virtual_lock(address, size)) == 0:
                    return False
                for page in _pages(address, size):
                    _locked_page_references[page] = _locked_page_references.get(page, 0) + 1
                return True
        if sys.platform.startswith("linux"):
            libc = ctypes.CDLL(None, use_errno=True)
            mlock = libc.mlock
            mlock.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
            mlock.restype = ctypes.c_int
            with _locked_page_lock:
                if cast(int, mlock(address, size)) != 0:
                    return False
                for page in _pages(address, size):
                    _locked_page_references[page] = _locked_page_references.get(page, 0) + 1
                return True
    except (AttributeError, OSError):
        return False
    return False


def _unlock_memory(address: int, size: int) -> bool:
    try:
        if sys.platform == "win32":
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            virtual_unlock = kernel32.VirtualUnlock
            virtual_unlock.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
            virtual_unlock.restype = ctypes.c_int
            with _locked_page_lock:
                for page in _pages(address, size):
                    references = _locked_page_references.get(page, 0)
                    if references == 0:
                        return False
                    if references > 1:
                        _locked_page_references[page] = references - 1
                    elif cast(int, virtual_unlock(page, mmap.PAGESIZE)) != 0:
                        del _locked_page_references[page]
                    else:
                        return False
                return True
        if sys.platform.startswith("linux"):
            libc = ctypes.CDLL(None, use_errno=True)
            munlock = libc.munlock
            munlock.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
            munlock.restype = ctypes.c_int
            with _locked_page_lock:
                for page in _pages(address, size):
                    references = _locked_page_references.get(page, 0)
                    if references == 0:
                        return False
                    if references > 1:
                        _locked_page_references[page] = references - 1
                    elif cast(int, munlock(page, mmap.PAGESIZE)) == 0:
                        del _locked_page_references[page]
                    else:
                        return False
                return True
    except (AttributeError, OSError):
        return False
    return False


def _warn_lock_failure() -> None:
    global _lock_warning_emitted
    if not _lock_warning_emitted:
        _lock_warning_emitted = True
        warnings.warn(
            "Could not lock secure memory; key material may be paged to disk.",
            RuntimeWarning,
            stacklevel=3,
        )


class SecureBuffer:
    """A fixed-size ctypes buffer that is locked when possible and zeroed on close."""

    def __init__(self, value: bytes) -> None:
        if not value:
            raise ValueError("secure buffer must not be empty")

        self._size = len(value)
        self._buffer = ctypes.create_string_buffer(self._size)
        self._address = ctypes.addressof(self._buffer)
        ctypes.memmove(self._address, value, self._size)
        self._closed = False
        self._locked = _lock_memory(self._address, self._size)
        if not self._locked:
            _warn_lock_failure()

    @property
    def is_locked(self) -> bool:
        """Whether the operating system locked this buffer in memory."""
        return self._locked

    def copy_bytes(self) -> bytes:
        """Return a temporary immutable copy for APIs that require bytes."""
        self._ensure_open()
        return ctypes.string_at(self._address, self._size)

    def close(self) -> None:
        """Zero the buffer and unlock it if it was successfully locked."""
        if not self._closed:
            ctypes.memset(self._address, 0, self._size)
            self._closed = True
        if self._locked and not _unlock_memory(self._address, self._size):
            raise OSError("could not unlock secure memory")
        self._locked = False

    def __enter__(self) -> SecureBuffer:
        self._ensure_open()
        return self

    def __exit__(
        self,
        _exc_type: type[BaseException] | None,
        _exc_value: BaseException | None,
        _traceback: TracebackType | None,
    ) -> None:
        self.close()

    def _ensure_open(self) -> None:
        if self._closed:
            raise ValueError("secure buffer is closed")
