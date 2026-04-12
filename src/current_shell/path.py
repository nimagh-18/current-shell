"""myshell.path
==============

Core path handling module for myshell.

This module defines PathResolver, which provides a unified, stateful interface
for all path-related operations in the shell. It manages the working directory
state and provides utilities for path expansion and validation.
"""

import os
from collections.abc import Generator
from pathlib import Path


class PathResolver:
    """Abstraction layer for all filesystem path operations in myshell.

    This class maintains the internal state of the current working directory (CWD)
    and the previous working directory (OLDPWD) to support shell features
    like `cd -`.
    """

    def __init__(self, cwd: str = ""):
        """Initialize the path resolver.

        Args:
            cwd: Optional initial working directory. If omitted,
                uses the current process working directory (os.getcwd()).
        """
        # Set initial path; setter handles validation
        initial_path = Path(cwd) if cwd else Path.cwd()
        self._cwd: Path = initial_path
        self._oldpwd: Path = initial_path

    def expand_tilde(self, path: str | Path) -> Path:
        """Expand tilde ~ syntax to a user's home directory.

        Handles:
            * `~` -> current user's home
            * `~/path` -> current user's home + path
            * `~username` -> specified user's home
            * `~username/path` -> specified user's home + path

        Args:
            path: Path string possibly containing tilde (~).

        Returns:
            Path: An absolute Path object with tilde expanded.

        Examples:
            >>> resolver.expand_tilde("~")
            PosixPath('/home/user')
            >>> resolver.expand_tilde("~root/tmp")
            PosixPath('/root/tmp')
        """
        return Path(path).expanduser()

    def glob(self, pattern: str, recursive: bool = False) -> Generator[Path, None, None]:
        """Expand a filesystem glob pattern relative to the current CWD.

        Supports standard shell-style wildcards:
            * `*` – matches any sequence of characters.
            * `?` – matches a single character.
            * `[seq]` – matches any character in seq.
            * `**` – recursive directory match (if recursive=True).

        Args:
            pattern: Glob pattern string.
            recursive: Whether to enable recursive search for `**`.

        Yields:
            Path: Matching path objects found in the filesystem.

        Examples:
            >>> list(resolver.glob("*.py"))
            [PosixPath('main.py'), PosixPath('utils.py')]
            >>> list(resolver.glob("src/**/*.py", recursive=True))
            [PosixPath('src/core.py'), PosixPath('src/path/resolver.py')]
        """
        if recursive or "**" in pattern:
            # Clean pattern to avoid double slashes when using rglob
            clean_pattern = pattern.replace("**/", "")
            return self.cwd.rglob(clean_pattern)
        return self.cwd.glob(pattern)

    def resolve(self, path: str | Path) -> Path:
        """Return a normalized absolute path based on shell state.

        Special Cases:
            * `-` is resolved to the previous working directory (_oldpwd).
            * Relative paths are resolved against the current `cwd`.
            * Tildes (~) are expanded to home directories.

        Args:
            path: Relative or absolute path string, or "-" for OLDPWD.

        Returns:
            Path: Absolute, normalized path object.

        Examples:
            >>> resolver.resolve("../src")
            PosixPath('/home/user/myshell/src')
            >>> resolver.resolve("-")
            PosixPath('/home/user/previous_dir')
        """
        path_str = str(path)
        if path_str == "-":
            return self.oldpwd

        p = self.expand_tilde(path)
        if not p.is_absolute():
            p = self.cwd / p

        return p.resolve()

    def change_dir(self, path: str | Path) -> tuple[bool, str]:
        """Change the current working directory and update shell state.

        This implements the core logic of the `cd` command, updating both
        `cwd` and `_oldpwd`.

        Args:
            path: Target directory path (supports `~`, `-`, and relative paths).

        Returns:
            tuple[bool, str]: A tuple containing:
                * success (bool): True if directory was changed successfully.
                * result (str): The new CWD path on success, or an error message.

        Examples:
            >>> resolver.change_dir("/tmp")
            (True, '/tmp')
            >>> resolver.change_dir("non_existent_dir")
            (False, 'cd: no such file or directory: /tmp/non_existent_dir')
            >>> resolver.change_dir("-")
            (True, '/home/user')
        """
        resolved_path = self.resolve(path)

        try:
            # Attempt to change system process directory
            os.chdir(resolved_path)
        except FileNotFoundError:
            return False, f"cd: no such file or directory: {resolved_path}"
        except PermissionError:
            return False, f"cd: permission denied: {resolved_path}"
        except NotADirectoryError:
            return False, f"cd: not a directory: {resolved_path}"
        except Exception as e:
            return False, f"cd: {e!s}"
        else:
            # Update state only on successful change
            self.oldpwd = self.cwd
            # Use Path.cwd() to get the actual path from the OS (handling symlinks correctly)
            self.cwd = Path.cwd()
            return True, str(self.cwd)

    @property
    def cwd(self) -> Path:
        """Path: The current working directory (logical shell state)."""
        return self._cwd

    @cwd.setter
    def cwd(self, path: str | Path):
        """Set the current working directory with validation.

        Args:
            path: Path to set as working directory.

        Raises:
            FileNotFoundError: If the provided path does not exist.
            NotADirectoryError: If the provided path is not a directory.
        """
        p = Path(path)
        if not p.exists():
            raise FileNotFoundError(f"Path does not exist: {p}")
        if not p.is_dir():
            raise NotADirectoryError(f"Path is not a directory: {p}")
        self._cwd = p

    @property
    def oldpwd(self) -> Path:
        """Get the previous working directory."""
        return self._oldpwd

    @oldpwd.setter
    def oldpwd(self, path: str | Path):
        """Set the previous working directory."""
        p = Path(path)
        if not p.exists():
            raise FileNotFoundError(f"Path does not exist: {p}")
        if not p.is_dir():
            raise NotADirectoryError(f"Path is not a directory: {p}")
        self._oldpwd = p

    def exists(self, path: str | Path) -> bool:
        """Check whether the given path exists relative to CWD.

        Args:
            path: Path to check (absolute or relative).

        Returns:
            bool: True if the path exists, otherwise False.
        """
        return self.resolve(path).exists()

    def is_dir(self, path: str | Path) -> bool:
        """Check if path exists and is a directory.

        Args:
            path: Path to check.

        Returns:
            bool: True if directory, else False.
        """
        return self.resolve(path).is_dir()

    def is_file(self, path: str | Path) -> bool:
        """Check if path exists and is a regular file.

        Args:
            path: Path to check.

        Returns:
            bool: True if regular file, else False.
        """
        return self.resolve(path).is_file()

    def normalize(self, path: str | Path) -> Path:
        """Normalize path by removing redundant separators and level-up references.

        Note:
            Unlike `resolve()`, this does not convert to an absolute path.

        Args:
            path: Path to normalize.

        Returns:
            Path: Normalized path object.

        Examples:
            >>> resolver.normalize("a//b/../c")
            PosixPath('a/c')
        """
        p = Path(path)
        parts: list[str] = []
        for part in p.parts:
            if part == "..":
                if parts:
                    parts.pop()
            elif part != ".":
                parts.append(part)
        return Path(*parts) if parts else Path(".")

    def join(self, *parts: str | Path) -> Path:
        """Join multiple path components intelligently.

        If a component is an absolute path, all previous components are thrown
        away and joining continues from the absolute path component.

        Args:
            *parts: One or more path segments.

        Returns:
            Path: The combined Path object.

        Examples:
            >>> resolver.join("home", "user", "docs")
            PosixPath('home/user/docs')
            >>> resolver.join("/etc", "passwd")
            PosixPath('/etc/passwd')
        """
        return Path(*parts)
