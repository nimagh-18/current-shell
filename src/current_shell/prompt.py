"""ui/prompt.py

PS1/PS2/PS3/PS4 prompt rendering for myshell.

Translates bash-compatible prompt escape sequences into displayable strings,
including ANSI colour support and non-printing character wrappers.
"""

from __future__ import annotations

import datetime
import os
import pathlib
import pwd
import socket
from dataclasses import dataclass
from typing import TYPE_CHECKING, Self

if TYPE_CHECKING:
    from collections.abc import Callable

# ANSI reset escape (not currently used directly, but kept for convenience)
_ANSI_RESET = "\033[0m"


@dataclass
class PromptSegment:
    kind: str
    text: str


class PromptRenderer:
    r"""Renders prompt strings containing bash-compatible escape sequences.

    Supported escape sequences
    --------------------------

    ===========================  ===================================================
    Sequence                     Meaning
    ===========================  ===================================================
    ``\u``                       Username of the current user
    ``\h``                       Hostname (up to the first ``.``)
    ``\H``                       Full hostname
    ``\w``                       Current working directory (``~`` for home)
    ``\W``                       Basename of the current working directory
    ``\$``                       ``#`` for root, ``$`` for other users
    ``\n``                       Newline
    ``\r``                       Carriage return
    ``\t``                       Current time in 24-hour ``HH:MM:SS``
    ``\T``                       Current time in 12-hour ``HH:MM:SS``
    ``\@``                       Current time in 12-hour am/pm format
    ``\d``                       Date in "Weekday Month Date" format
    ``\!``                       History number of this command
    ``\#``                       Command number of this command
    ``\j``                       Number of jobs managed by the shell
    ``\\``                       A literal backslash
    ``\e``, ``\E``               Escape character (``\033``)
    ``\a``                       Bell character (``\007``)
    ``\s``                       Shell name (basename of ``$0``)
    ``\v``                       Short version of shell (e.g. ``1.0``)
    ``\V``                       Full version (e.g. ``1.0.0``)
    ``\[``                       Begin sequence of non-printing characters
    ``\]``                       End sequence of non-printing characters
    ===========================  ===================================================

    ANSI colors
    -----------
    You can embed raw ANSI codes using ``\e[<code>m`` inside ``\[...\]`` pairs::

        PS1 = r"\[\e[32m\]\u@\h\[\e[0m\]:\[\e[34m\]\w\[\e[0m\]\$ "

    Example::

        renderer = PromptRenderer(cwd="/home/alice/projects")
        rendered = renderer.render(r"\u@\h:\w\$ ")
        # -> "alice@myhostname:~/projects$ "
    """

    VERSION = "1.0.0"
    VERSION_SHORT = "1.0"

    # Class-level dispatch table: escape char -> function(self) -> str
    _SIMPLE_DISPATCH: dict[str, Callable[[Self], str]] = {
        # User / host / path
        "u": lambda self: self._get_username(),
        "h": lambda self: self._get_hostname(full=False),
        "H": lambda self: self._get_hostname(full=True),
        "w": lambda self: self._format_cwd(basename_only=False),
        "W": lambda self: self._format_cwd(basename_only=True),
        # Status / counters
        "$": lambda self: "#" if self._is_root_user() else "$",
        "!": lambda self: str(self._history_number),
        "#": lambda self: str(self._command_number),
        "j": lambda self: str(self._job_count),
        # Newlines / control
        "n": lambda self: "\n",
        "r": lambda self: "\r",
        "\\": lambda self: "\\",
        "e": lambda self: "\033",
        "E": lambda self: "\033",
        "a": lambda self: "\007",
        # Shell and version
        "s": lambda self: pathlib.Path(self._shell_name).name,
        "v": lambda self: self.VERSION_SHORT,
        "V": lambda self: self.VERSION,
        # Non-printing wrappers
        "[": lambda self: "\x01",
        "]": lambda self: "\x02",
        # Time / date
        "t": lambda self: datetime.datetime.now().strftime("%H:%M:%S"),
        "T": lambda self: datetime.datetime.now().strftime("%I:%M:%S"),
        "@": lambda self: datetime.datetime.now().strftime("%I:%M %p"),
        "d": lambda self: datetime.datetime.now().strftime("%a %b %d"),
    }

    _ANSI_MODEL: dict[str, str] = {
        "u": "username",
        "h": "hostname",
        "w": "cwd",
        "$": "symbol",
    }

    def __init__(
        self,
        cwd: str = "",
        history_number: int = 1,
        command_number: int = 1,
        job_count: int = 0,
        shell_name: str = "myshell",
    ) -> None:
        """Initialise the renderer with shell state context.

        Args:
            cwd: Current working directory (used for ``\\w`` and ``\\W``).
            history_number: Current history event number (for ``\\!``).
            command_number: Current command number (for ``\\#``).
            job_count: Number of active background jobs (for ``\\j``).
            shell_name: Shell name (for ``\\s``).
        """
        self._cwd = cwd or os.getcwd()
        self._history_number = history_number
        self._command_number = command_number
        self._job_count = job_count
        self._shell_name = shell_name
        self._home = os.path.expanduser("~")

        # Cache expensive lookups
        self._username: str | None = None
        self._hostname: str | None = None
        self._is_root: bool | None = None

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def render(self, template: str) -> str:
        r"""Render a prompt template string.

        Processes all ``\x`` escape sequences in *template* and returns
        the final display string.  Non-printing character wrappers
        (``\[`` and ``\]``) are stripped so the returned string is suitable
        for display but *not* for length calculations in readline.

        Args:
            template: The raw prompt template (e.g. the value of ``$PS1``).

        Returns:
            The rendered prompt string ready for display.
        """
        result = self._expand_sequences(template)
        # Strip non-printing wrappers \[ and \] (represented as \x01 / \x02)
        return result.replace("\x01", "").replace("\x02", "")

    def render_for_readline(self, template: str) -> str:
        r"""Render a prompt template with readline-compatible non-printing markers.

        Unlike :meth:`render`, this method preserves ``\[`` / ``\]`` markers as
        ``\x01`` / ``\x02`` so that readline can correctly compute the visible
        width of the prompt.

        Args:
            template: The raw prompt template.

        Returns:
            The rendered prompt with ``\x01``/``\x02`` wrappers intact.
        """
        return self._expand_sequences(template)

    def update_state(
        self,
        *,
        cwd: str | None = None,
        history_number: int | None = None,
        command_number: int | None = None,
        job_count: int | None = None,
    ) -> None:
        """Update mutable state values used during rendering.

        Args:
            cwd: New current working directory.
            history_number: New history event number.
            command_number: New command number.
            job_count: New job count.
        """
        if cwd is not None:
            self._cwd = cwd
        if history_number is not None:
            self._history_number = history_number
        if command_number is not None:
            self._command_number = command_number
        if job_count is not None:
            self._job_count = job_count

    # ------------------------------------------------------------------
    # Expansion logic
    # ------------------------------------------------------------------

    def _expand_sequences(self, template: str) -> str:
        """Walk *template* character by character, expanding escape sequences.

        Args:
            template: The raw template string.

        Returns:
            The expanded string (with ``\\[``/``\\]`` as ``\\x01``/``\\x02``).
        """
        result: list[str] = []
        i = 0
        length = len(template)

        while i < length:
            ch = template[i]
            if ch != "\\" or i + 1 >= length:
                result.append(ch)
                i += 1
                continue

            next_ch = template[i + 1]
            i += 2  # consume backslash + sequence char

            handler = self._SIMPLE_DISPATCH.get(next_ch)
            if handler is not None:
                result.append(handler(self))
                continue

            # Unknown escape: pass through literally
            result.append("\\" + next_ch)

        return "".join(result)

    def _expand_to_segments(self, template: str) -> list[PromptSegment]:
        """Expand *template* into logical prompt segments.

        Each segment has a ``kind`` (e.g. ``"username"``, ``"hostname"``,
        ``"cwd"``, ``"symbol"``, ``"literal"``) and the corresponding text.
        """
        result: list[PromptSegment] = []
        i = 0
        length = len(template)

        while i < length:
            ch = template[i]

            # Literal text (no backslash)
            if ch != "\\" or i + 1 >= length:
                start = i
                j = i + 1

                # Collect a run of literal characters until the next backslash or end.
                while j < length and template[j] != "\\":
                    j += 1

                text = template[start:j]
                if text:
                    result.append(PromptSegment("literal", text))

                i = j
                continue

            next_ch = template[i + 1]
            i += 2  # consume backslash + sequence char

            handler = self._SIMPLE_DISPATCH.get(next_ch)
            segment_kind = self._ANSI_MODEL.get(next_ch, "literal")

            if handler is not None:
                result.append(PromptSegment(segment_kind, handler(self)))
                continue

            # Unknown escape: pass through literally
            result.append(PromptSegment("literal", "\\" + next_ch))

        return result

    # ------------------------------------------------------------------
    # State helpers
    # ------------------------------------------------------------------

    def _get_username(self) -> str:
        """Return the current user's login name.

        Returns:
            Username string, or ``"unknown"`` on failure.
        """
        if self._username is None:
            try:
                self._username = pwd.getpwuid(os.getuid()).pw_name
            except (KeyError, OSError):
                self._username = os.environ.get("USER", "unknown")
        return self._username

    def _get_hostname(self, *, full: bool = False) -> str:
        """Return the hostname.

        Args:
            full: If ``True`` return the FQDN, otherwise just the first label.

        Returns:
            Hostname string.
        """
        if self._hostname is None:
            try:
                self._hostname = socket.gethostname()
            except OSError:
                self._hostname = "localhost"
        if full:
            return self._hostname
        return self._hostname.split(".")[0]

    def _is_root_user(self) -> bool:
        """Return ``True`` when the effective user id is 0 (root).

        Returns:
            ``True`` if running as root.
        """
        if self._is_root is None:
            self._is_root = os.geteuid() == 0
        return self._is_root

    def _format_cwd(self, *, basename_only: bool) -> str:
        """Format the current working directory for display.

        Args:
            basename_only: If ``True``, return only the last component.

        Returns:
            Formatted directory string with ``~`` for home directory.
        """
        cwd = self._cwd
        if cwd.startswith(self._home):
            cwd = "~" + cwd[len(self._home) :]
        if basename_only:
            return pathlib.Path(cwd).name or cwd
        return cwd
