"""I/O management utilities for shell operations.

This module provides safe abstractions for file descriptor operations,
stream redirection, and pipe management. It ensures proper resource
cleanup and prevents fd leaks even in error conditions.
"""

from __future__ import annotations

import fcntl
import os
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import TYPE_CHECKING, Literal, Self

if TYPE_CHECKING:
    from collections.abc import Generator


if os.name != "posix":
    raise ImportError("This module only supports POSIX OSes (Linux/macOS).")


def dup_fd(fd: int, target_fd: int | None = None) -> int:
    """Duplicate a file descriptor.

    Creates a copy of fd. If target_fd is specified, the copy
    will use that fd number (closing it first if needed).

    Args:
        fd: The file descriptor to duplicate.
        target_fd: Optional specific fd number for the duplicate.

    Returns:
        The new fd number.

    Raises:
        OSError: If duplication fails.

    Examples:
        >>> new_fd = dup_fd(1)  # Duplicate stdout
        >>> dup_fd(2, 1)  # Make stdout point to stderr
        1
    """
    if target_fd is None:
        # Use F_DUPFD_CLOEXEC for safety
        return fcntl.fcntl(fd, fcntl.F_DUPFD_CLOEXEC, 10)
    return os.dup2(fd, target_fd)


def create_pipe(size: int | None = None) -> tuple[int, int]:
    """Create a unidirectional pipe.

    Returns a pair of file descriptors: (read_end, write_end).
    Data written to write_end can be read from read_end.

    Returns:
        Tuple of (read_fd, write_fd).

    Raises:
        OSError: If pipe creation fails.

    Examples:
        >>> r_fd, w_fd = create_pipe()
        >>> os.write(w_fd, b"hello")
        5
        >>> os.read(r_fd, 5)
        b'hello'
    """
    r, w = os.pipe2(os.O_CLOEXEC)
    if size:
        fcntl.fcntl(w, fcntl.F_SETPIPE_SZ, size)
    return r, w


def open_file(
    path: str | Path,
    mode: Literal["r", "w", "a"] = "r",
    create: bool = True,
) -> int:
    """Open a file and return its file descriptor.

    Args:
        path: Path to the file.
        mode: Open mode - 'r' (read), 'w' (write/truncate), 'a' (append).
        create: If True, create file if it doesn't exist (for write modes).

    Returns:
        The file descriptor of the opened file.

    Raises:
        FileNotFoundError: If file doesn't exist and create is False.
        PermissionError: If lacking permissions.
        OSError: For other I/O errors.

    Examples:
        >>> io = IOManager()
        >>> fd = open_file("output.txt", mode="w")
        >>> os.write(fd, b"content")
        7
        >>> io.close_fd(fd)
    """
    flags_map = {
        "r": os.O_RDONLY,
        "w": os.O_WRONLY | os.O_TRUNC,
        "a": os.O_WRONLY | os.O_APPEND,
    }

    flags = flags_map[mode] | os.O_CLOEXEC

    if create and mode in ("w", "a"):
        flags |= os.O_CREAT

    # 0o644 = rw-r--r--
    return os.open(path, flags, 0o644)


def close_fds(*fds: int):
    """Close multiple file descriptors, ignoring errors.

    Args:
        *fds: File descriptor numbers to close.

    Note:
        Errors (e.g., already closed) are silently ignored.
    """
    for fd in fds:
        with suppress(OSError):
            os.close(fd)


def connect_pipe_reader(read_fd: int, write_fd: int) -> None:
    """Connect stdin to pipe read end and close both pipe fds.

    Args:
        read_fd: The read end of the pipe.
        write_fd: The write end of the pipe (will be closed).

    Note:
        Typically called in child process after fork().
    """

    os.dup2(read_fd, 0)
    close_fds(write_fd, read_fd)


def connect_pipe_writer(read_fd: int, write_fd: int) -> None:
    """Connect stdout to pipe write end and close both pipe fds.

    Args:
        read_fd: The read end of the pipe (will be closed).
        write_fd: The write end of the pipe.

    Note:
        Typically called in child process after fork().
    """
    os.dup2(write_fd, 1)
    close_fds(write_fd, read_fd)


def connect_pipe(
    read_fd: int,
    write_fd: int,
    mode: Literal["read", "write"],
) -> None:
    """Connect a pipe for reading or writing in a child process.

    After fork(), this sets up stdin/stdout and closes both pipe ends.

    Args:
        read_fd: The read end of the pipe.
        write_fd: The write end of the pipe.
        mode: 'read' to connect stdin, 'write' to connect stdout.
    Examples:
        >>> r, w = create_pipe()
        >>> pid = os.fork()
        >>> if pid == 0:  # child (reader)
        ...     connect_pipe(r, w, mode="read")
        ...     # stdin now reads from pipe
        >>> else:  # parent (writer)
        ...     connect_pipe(r, w, mode="write")
        ...     # stdout now writes to pipe
    """
    if mode == "read":
        connect_pipe_reader(read_fd, write_fd)
    else:
        connect_pipe_writer(read_fd, write_fd)


def is_valid_fd(fd: int) -> bool:
    """Check if a file descriptor is valid and open.

    Args:
        fd: The file descriptor to check.

    Returns:
        True if fd is valid and open, False otherwise.

    Examples:
        >>> is_valid_fd(1)  # stdout
        True
        >>> is_valid_fd(999)
        False
    """
    try:
        fcntl.fcntl(fd, fcntl.F_GETFD)
    except OSError:
        return False
    else:
        return True


def get_fd_flags(fd: int) -> int:
    """Get the flags of a file descriptor.

    Args:
        fd: The file descriptor.

    Returns:
        The descriptor flags (e.g., FD_CLOEXEC).
        Note: For status flags like O_NONBLOCK, use get_fd_status_flags().

    Raises:
        OSError: If fd is invalid.

    Examples:
        >>> flags = get_fd_flags(1)
        >>> bool(flags & fcntl.FD_CLOEXEC)
        False
    """
    return fcntl.fcntl(fd, fcntl.F_GETFD)


def set_fd_flags(fd: int, flags: int) -> None:
    """Set the flags of a file descriptor.

    Args:
        fd: The file descriptor.
        flags: The flags to set (e.g., fcntl.FD_CLOEXEC).

    Raises:
        OSError: If operation fails.

    Examples:
        >>> set_fd_flags(some_fd, fcntl.FD_CLOEXEC)
    """
    fcntl.fcntl(fd, fcntl.F_SETFD, flags)


class IOManager:
    """Manages file descriptors and I/O streams for shell operations.

    This class provides a safe interface for:
    - Saving and restoring file descriptors
    - Redirecting stdin/stdout/stderr
    - Creating and managing pipes
    - Duplicating file descriptors

    All operations are designed to prevent fd leaks and ensure proper
    cleanup even when exceptions occur.

    Examples:
        Basic redirection:

        >>> io = IOManager()
        >>> with io.redirect(stdout="output.txt"):
        ...     print("This goes to file")
        >>> # stdout is automatically restored here

        Pipeline setup:

        >>> io = IOManager()
        >>> r_fd, w_fd = io.create_pipe()
        >>> # Connect command1 stdout to w_fd
        >>> # Connect command2 stdin to r_fd
    """

    def __init__(self, fd_pool_start: int = 10) -> None:
        """Initialize the I/O manager.

        Sets up internal tracking structures for saved file descriptors
        and ensures proper cleanup on destruction.
        """
        self._saved_map: dict[int, int] = {}  # original_fd -> saved_fd
        self._fd_pool_start = fd_pool_start

    def get_fd_in_saved_map(self, fd: int) -> bool:
        return fd in self._saved_map

    def save_fd(self, fd: int) -> int:
        """Save a file descriptor for later restoration.

        Creates a duplicate of the given fd with a high number (>=10)
        to avoid conflicts with standard fds. The duplicate has the
        CLOEXEC flag set to prevent inheritance by child processes.

        Args:
            fd: The file descriptor to save (typically 0, 1, or 2).

        Returns:
            The new fd number where the original was saved.

        Raises:
            OSError: If the fd is invalid or duplication fails.

        Examples:
            >>> io = IOManager()
            >>> saved = io.save_fd(1)  # Save stdout
            >>> saved >= 10
            True
        """
        if not is_valid_fd(fd):
            raise ValueError(f"Invalid fd: {fd}")

        new_fd = fcntl.fcntl(fd, fcntl.F_DUPFD_CLOEXEC, self._fd_pool_start)
        self._saved_map[fd] = new_fd

        return new_fd

    def restore_fd(self, fd: int, saved_fd: int) -> None:
        """Restore a file descriptor from a saved copy.

        Duplicates saved_fd back to fd, then closes saved_fd.
        This effectively restores fd to its previous state.

        Args:
            fd: The file descriptor to restore.
            saved_fd: The saved copy to restore from.

        Raises:
            ValueError: If saved_fd is invalid.
            OSError: If restoration fails.

        Examples:
            >>> io = IOManager()
            >>> saved = io.save_fd(1)
            >>> # ... do redirections ...
            >>> io.restore_fd(1, saved)  # stdout is back to normal
        """
        if not is_valid_fd(saved_fd):
            raise ValueError(f"Invalid fd: {saved_fd}")

        try:
            os.dup2(saved_fd, fd)

        finally:
            with suppress(OSError):
                os.close(saved_fd)
            if fd in self._saved_map and self._saved_map[fd] == saved_fd:
                del self._saved_map[fd]

    def close_fd(self, fd: int, ignore_errors: bool = False) -> None:
        """Close a file descriptor.

        Args:
            fd: The file descriptor to close.
            ignore_errors: If True, suppress OSError exceptions.

        Raises:
            OSError: If closing fails and ignore_errors is False.

        Examples:
            >>> io = IOManager()
            >>> r, w = io.create_pipe()
            >>> io.close_fd(w)
            >>> io.close_fd(999, ignore_errors=True)  # Won't raise
        """
        if fd in {0, 1, 2}:
            if not ignore_errors:
                raise ValueError(f"Cannot close standard fd {fd}")
            return
        try:
            os.close(fd)
        except OSError:
            if not ignore_errors:
                raise
        finally:
            for orig, saved in list(self._saved_map.items()):
                if saved == fd:
                    del self._saved_map[orig]
                    break

    def redirect_fd(
        self,
        from_fd: int,
        to_target: int | str | Path,
        mode: Literal["r", "w", "a"] = "w",
    ) -> int:
        """Redirect a file descriptor to a file or another fd.

        Args:
            from_fd: The fd to redirect (e.g., 1 for stdout).
            to_target: Either an fd number or a file path.
            mode: If to_target is a path, use 'w' (truncate) or 'a' (append).

        Returns:
            The saved original fd for later restoration.

        Raises:
            OSError: If redirection fails.

        Examples:
            >>> io = IOManager()
            >>> saved = io.redirect_fd(1, "output.txt")
            >>> print("goes to file")
            >>> io.restore_fd(1, saved)
            >>> print("goes to terminal")
            goes to terminal
        """
        saved_fd = self.save_fd(from_fd) if from_fd not in self._saved_map else self._saved_map[from_fd]

        try:
            if isinstance(to_target, str | Path):
                target_fd = open_file(to_target, mode)
                try:
                    os.dup2(target_fd, from_fd)
                finally:
                    os.close(target_fd)
            else:
                os.dup2(to_target, from_fd)
        except OSError:
            self.close_fd(saved_fd, ignore_errors=True)
            raise

        return saved_fd

    def _single_redirect(
        self,
        std_fd: int,
        target,
        mode: str,
        saved_fds: dict[int, int],
        opened_fds: list[int],
    ) -> None:
        """Helper to redirect a single standard file descriptor.Saves the original fd, opens the target if needed, and performs
        the redirection using dup2. Updates tracking dictionaries for cleanup.

        Args:
            std_fd: Standard fd to redirect (0=stdin, 1=stdout, 2=stderr).
            target: Target file path, fd, or None to skip redirection.
            mode: File open mode ('r', 'w', 'a').
            saved_fds: Dict mapping std_fd to saved fd for restoration.
            opened_fds: List of fds opened by this function for cleanup.

        Raises:
            OSError: If save_fd, open_file, or dup2 fails.
        """
        if target is None:
            return

        saved_fd = self.save_fd(std_fd)
        saved_fds[std_fd] = saved_fd

        if isinstance(target, str | Path):
            target_fd = open_file(target, mode)
            opened_fds.append(target_fd)

            os.dup2(target_fd, std_fd)
        else:
            os.dup2(target, std_fd)

    @contextmanager
    def redirect(
        self,
        stdin: int | str | Path | None = None,
        stdout: int | str | Path | None = None,
        stderr: int | str | Path | None = None,
        append_stdout: bool = False,
        append_stderr: bool = False,
    ) -> Generator[None, None, None]:
        """Context manager for temporary I/O redirection.

        Redirects specified streams and automatically restores them
        when the context exits, even if an exception occurs.

        Args:
            stdin: Redirect stdin from this file/fd.
            stdout: Redirect stdout to this file/fd.
            stderr: Redirect stderr to this file/fd.
            append_stdout: If True, append to stdout file instead of truncating.
            append_stderr: If True, append to stderr file instead of truncating.

        Yields:
            None

        Examples:
            >>> io = IOManager()
            >>> with io.redirect(stdout="out.txt", stderr="err.txt"):
            ...     print("to stdout")
            ...     print("to stderr", file=sys.stderr)
            >>> # Both streams restored here

            >>> with io.redirect(stdout="log.txt", append_stdout=True):
            ...     print("appended to log")
        """
        saved_fds: dict[int, int] = {}
        opened_fds: list[int] = []

        streams = [
            (0, stdin, "r"),
            (1, stdout, "a" if append_stdout else "w"),
            (2, stderr, "a" if append_stderr else "w"),
        ]

        try:
            for std_fd, target, mode in streams:
                self._single_redirect(std_fd, target, mode, saved_fds, opened_fds)
            yield

        finally:
            for std_fd, saved_fd in saved_fds.items():
                with suppress(OSError):
                    self.restore_fd(std_fd, saved_fd)

            for fd in opened_fds:
                with suppress(OSError):
                    os.close(fd)

    def cleanup(self) -> None:
        """Clean up all saved file descriptors.

        Closes any fds that were saved but not yet restored.
        Called automatically on destruction, but can be called
        manually for explicit cleanup.

        Examples:
            >>> io = IOManager()
            >>> saved = io.save_fd(1)
            >>> io.cleanup()  # Closes saved fd
        """
        for original_fd, saved_fd in list(self._saved_map.items()):
            with suppress(Exception):
                self.restore_fd(original_fd, saved_fd)
        self._saved_map.clear()

    def __enter__(self) -> Self:
        """Support using IOManager as a context manager.

        Returns:
            self

        Examples:
            >>> with IOManager() as io:
            ...     io.redirect_fd(1, "output.txt")
            >>> # Automatic cleanup here
        """
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        """Clean up on context exit."""
        self.cleanup()

    def __del__(self) -> None:
        """Ensure cleanup on destruction."""
        self.cleanup()
