"""core/state.py

Central shell state container for myshell.

:class:`ShellState` is the single source of truth for all mutable runtime
state: the current exit code, background process PID, positional parameters,
loop/function nesting depth, and references to all major shell subsystems.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING

from current_shell.job_manage import JobManager
from current_shell.prompt import PromptRenderer
from current_shell.shell_builtins import builtin_registry

if TYPE_CHECKING:
    from prompt_toolkit.history import FileHistory

    from current_shell.aliases import AliasManager
    from current_shell.environment import Environment
    from current_shell.shell_builtin_registry import BuiltinFunc
    from current_shell.shell_options import Options


class ShellState:
    """Central state container for the myshell runtime.

    All shell subsystems are referenced from a single :class:`ShellState`
    instance which is threaded through the executor, builtins, and UI layers.
    Subshells obtain an isolated copy via :meth:`copy`.

    Scope management (for shell functions and subshells):

    - :meth:`push_scope` saves the current local-variable set and starts a
      fresh one (used when entering a function).
    - :meth:`pop_scope` discards the current scope and restores the previous
      one.

    Example::

        state = ShellState(interactive=True, login_shell=False)
        state.last_exit_code = 0
        state.positional_params = ["script.sh", "arg1"]
        sub_state = state.copy()
    """

    def __init__(
        self,
        environment: Environment,
        options: Options,
        aliases: AliasManager,
        history_path: str | Path,
        *,
        interactive: bool = False,
        login_shell: bool = False,
    ) -> None:
        """Initialise the shell state.

        All subsystem arguments are optional – callers that only need
        specific components can pass ``None`` for the rest.

        Args:
            environment: The :class:`~src.core.environment.Environment` instance.
            options: The :class:`~src.core.options.Options` instance.
            aliases: The :class:`~src.core.aliases.AliasManager` instance.
            functions: The :class:`~src.core.functions.Functions` instance.
            signals: The :class:`~src.core.signals.Signals` instance.
            traps: The :class:`~src.core.traps.TrapManager` instance.
            history_path: The :class:`~src.history.manager.HistoryManager` instance.
            interactive: Whether the shell is interactive.
            login_shell: Whether the shell is a login shell.
        """
        # Subsystem references
        self.environment: Environment = environment
        self.options: Options = options
        self.aliases: AliasManager = aliases

        self.history_path = Path(history_path)
        self.history_backend: FileHistory | None = None

        # Shell identity
        self.is_interactive: bool = interactive
        self.is_login_shell: bool = login_shell
        self.shell_pid: int = os.getpid()

        self.jobs = JobManager()

        # Exit code tracking
        self._last_exit_code: int = 0
        self._last_bg_pid: int | None = None

        # Positional parameters
        # Index 0 = $0 (script/shell name), 1+ = $1, $2, ...
        self._positional_params: list[str] = []

        # Command counter (incremented each time a command is executed)
        self._command_number: int = 0

        self.job_control_enabled: bool = True

        self.prompt_renderer = PromptRenderer(
            cwd=self.environment.get("PWD"),
            # history_number=self.history_index,
            command_number=self.command_number,
            # job_count=len(self.jobs),
            shell_name="myshell",
        )
        self.themes_path = Path(__file__).parent / "themes"
        self._current_theme = self.themes_path / "theme_monokai.json"

        self.builtins: dict[str, BuiltinFunc] = {name: spec.func for name, spec in builtin_registry.all_builtins()}

    # ------------------------------------------------------------------
    # Exit code ($?)
    # ------------------------------------------------------------------

    @property
    def last_exit_code(self) -> int:
        """The exit code of the most recently executed command (``$?``).

        Returns:
            Integer exit code (0 = success).
        """
        return self._last_exit_code

    @last_exit_code.setter
    def last_exit_code(self, code: int) -> None:
        """Set the last exit code.

        Args:
            code: The new exit code.  Clamped to the range 0–255.
        """
        self._last_exit_code = max(0, min(255, int(code)))

    # ------------------------------------------------------------------
    # Background PID ($!)
    # ------------------------------------------------------------------

    @property
    def last_bg_pid(self) -> int | None:
        """PID of the most recently started background process (``$!``).

        Returns:
            PID integer, or ``None`` if no background process has been started.
        """
        return self._last_bg_pid

    @last_bg_pid.setter
    def last_bg_pid(self, pid: int | None) -> None:
        """Set the last background PID.

        Args:
            pid: The PID, or ``None`` to clear.
        """
        self._last_bg_pid = pid

    # ------------------------------------------------------------------
    # Positional parameters ($0, $1, ...)
    # ------------------------------------------------------------------

    @property
    def positional_params(self) -> list[str]:
        """The current positional parameters (``$0``, ``$1``, ...).

        Returns:
            List where index 0 is ``$0`` (shell/script name).
        """
        return list(self._positional_params)

    @positional_params.setter
    def positional_params(self, params: list[str]) -> None:
        """Set the positional parameters.

        Args:
            params: New parameter list.  Index 0 is ``$0``.
        """
        self._positional_params = list(params)

    def get_param(self, n: int) -> str:
        """Return positional parameter ``$n``.

        Args:
            n: Parameter number (0 = ``$0``, 1 = ``$1``, etc.).

        Returns:
            Parameter value, or empty string if not set.

        Examples:
            >>> state.positional_params = ["myshell", "arg1"]
            >>> state.get_param(1)
            'arg1'
        """
        if 0 <= n < len(self._positional_params):
            return self._positional_params[n]
        return ""

    @property
    def param_count(self) -> int:
        """Number of positional parameters (``$#``), excluding ``$0``.

        Returns:
            Count of ``$1``, ``$2``, ... parameters.
        """
        return max(0, len(self._positional_params) - 1)

    # ------------------------------------------------------------------
    # Theme
    # ------------------------------------------------------------------
    @property
    def current_theme(self) -> Path:
        """Path to the current theme file."""
        return self._current_theme

    @current_theme.setter
    def current_theme(self, theme_name: str) -> None:
        """Set the current theme.

        Args:
            theme_name: Name of the new theme.
        """
        self._current_theme = self.themes_path / theme_name

    # ------------------------------------------------------------------
    # Command counter
    # ------------------------------------------------------------------

    @property
    def command_number(self) -> int:
        """Number of commands executed in this shell session.

        Returns:
            Non-negative integer count.
        """
        return self._command_number

    def increment_command_number(self) -> None:
        """Increment the command counter by 1."""
        self._command_number += 1

    # ------------------------------------------------------------------
    # Copy for subshells
    # ------------------------------------------------------------------

    def copy_(self) -> ShellState:
        """Create an isolated copy suitable for subshell execution.

        The copy shares *references* to immutable subsystems (options,
        signals) and deep-copies mutable ones (positional params, scope
        stack, counters).  Subsystem objects (environment, aliases,
        functions, traps) are shallow-copied so changes in the subshell
        do not affect the parent.

        Returns:
            A new :class:`ShellState` instance.

        Examples:
            >>> child = state.copy()
            >>> child.last_exit_code = 1  # parent unaffected
        """
        new_state = ShellState(
            environment=self.environment,  # shallow ref; subshell will copy if needed
            options=self.options,
            aliases=self.aliases,
            history_path=self.history_path,
            interactive=False,  # subshells are non-interactive by default
            login_shell=False,
        )
        new_state._last_exit_code = self._last_exit_code
        new_state._last_bg_pid = self._last_bg_pid
        new_state._positional_params = list(self._positional_params)
        new_state._command_number = self._command_number
        return new_state

    # ------------------------------------------------------------------
    # Convenience property forwarding
    # ------------------------------------------------------------------

    def get_env(self, name: str, default: str = "") -> str:
        """Convenience: look up a variable in the environment.

        Args:
            name: Variable name.
            default: Value returned if the variable is not set.

        Returns:
            The variable value or *default*.
        """

        return self.environment.get(name, default)

    def set_env(self, name: str, value: str) -> None:
        """Convenience: set a variable in the environment.

        Args:
            name: Variable name.
            value: New value.
        """
        self.environment.set(name, value)

    # ------------------------------------------------------------------
    # Representation
    # ------------------------------------------------------------------

    def __repr__(self) -> str:
        """Return a terse developer representation.

        Returns:
            String like ``ShellState(exit=0, func_depth=1, interactive=True)``.
        """
        return f"ShellState(exit={self._last_exit_code}, interactive={self.is_interactive})"
