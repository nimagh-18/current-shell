"""Shell options management module for myshell.

This module handles shell behavioral options (flags) that control
how the shell interprets and executes commands. Options can be set
via command-line flags (-e, -u, etc.) or the 'set' builtin command.

Key concepts:

1. Short flags vs long names:
   - Short: -e, -u, -x (single character, used in shebang and CLI)
   - Long: errexit, nounset, xtrace (used in 'set -o' commands)

2. Mutually exclusive options:
   - Some options cannot be enabled simultaneously (e.g. vi/emacs)
   - Enabling one automatically disables conflicting options

3. Mode-specific defaults:
   - Interactive shells have different defaults than non-interactive
   - Login shells may have additional initialization behavior

4. Option categories:
   - Error handling: errexit, nounset, pipefail
   - Debugging: xtrace, verbose, noexec
   - Editing: vi, emacs
   - Job control: monitor, notify
   - File operations: noclobber, noglob
"""

from contextlib import suppress

# ---------------------------------------------------------------------------
# Module-level constants
# ---------------------------------------------------------------------------

_SHORT_FLAG_MAP: dict[str, str] = {
    "e": "errexit",
    "u": "nounset",
    "x": "xtrace",
    "v": "verbose",
    "n": "noexec",
    "C": "noclobber",
    "f": "noglob",
    "m": "monitor",
    "b": "notify",
}

_VALID_OPTIONS: frozenset[str] = frozenset({
    "errexit",
    "nounset",
    "xtrace",
    "verbose",
    "noexec",
    "noclobber",
    "noglob",
    "monitor",
    "notify",
    "pipefail",
    "vi",
    "emacs",
    "ignoreeof",
    "nolog",
})

_LONG_TO_SHORT_MAP: dict[str, str] = {v: k for k, v in _SHORT_FLAG_MAP.items()}


# Mutually exclusive option groups
# Options within the same group cannot be enabled simultaneously
# When enabling an option, any conflicting option in the same group
# will be automatically disabled
_MUTEX_GROUPS: list[set[str]] = [
    {"vi", "emacs"},  # Line editing modes are mutually exclusive
]

# Default active options per shell mode
_INTERACTIVE_DEFAULTS: frozenset[str] = frozenset({"monitor", "emacs"})
_NONINTERACTIVE_DEFAULTS: frozenset[str] = frozenset()


# ---------------------------------------------------------------------------
# Module-level helpers
# ---------------------------------------------------------------------------


def normalize_option(opt: str) -> str | None:
    """Normalize an option name from short flag or full name.

    Args:
        opt: Option name or short flag (e.g. 'e', 'errexit')

    Returns:
        Normalized full option name, or None if invalid

    Examples:
        >>> normalize_option('e')
        'errexit'
        >>> normalize_option('errexit')
        'errexit'
        >>> normalize_option('invalid')
        None
    """
    if len(opt) == 1:
        return _SHORT_FLAG_MAP.get(opt)
    return opt if opt in _VALID_OPTIONS else None


def normalize_options(options: dict[str, bool]) -> dict[str, bool]:
    """Normalize a batch of option names from short flags or full names.

    Converts all short flags to their full option names and validates
    that all options are recognized. If the same option appears multiple
    times (e.g., both 'e' and 'errexit'), the last occurrence wins.

    Args:
        options: Mapping of option names/flags to desired boolean states

    Returns:
        New dict with all keys normalized to full option names

    Raises:
        ValueError: If any option name is invalid

    Examples:
        >>> normalize_options({'e': True, 'nounset': False})
        {'errexit': True, 'nounset': False}
        >>> normalize_options({'e': True, 'errexit': False})
        {'errexit': False}  # Last value wins
        >>> normalize_options({'invalid': True})
        ValueError: Option 'invalid' is invalid!
    """
    normalized_options: dict[str, bool] = {}
    for opt, enable in options.items():
        normalized_opt = normalize_option(opt)
        if normalized_opt is None:
            raise ValueError(f"Invalid option: {opt!r}")

        normalized_options[normalized_opt] = enable
    return normalized_options


def get_mutex_conflict(opt: str, currently_enabled: set[str]) -> str | None:
    """Find a mutex conflict for the given option.

    Checks if enabling `opt` would conflict with any currently
    enabled option in the same mutex group.

    Args:
        opt: The option about to be enabled
        currently_enabled: Set of currently enabled options

    Returns:
        The conflicting option if a conflict exists, None otherwise

    Examples:
        >>> get_mutex_conflict('vi', {'emacs'})
        'emacs'
        >>> get_mutex_conflict('vi', {'errexit'})
        None
    """
    for group in _MUTEX_GROUPS:
        if opt in group:
            conflicts = group & currently_enabled
            conflicts.discard(opt)

            if conflicts:
                return next(iter(conflicts))
    return None


# ---------------------------------------------------------------------------
# Snapshot type alias for clarity
# ---------------------------------------------------------------------------

type OptionsSnapshot = dict[str, bool]


# ---------------------------------------------------------------------------
# Main class
# ---------------------------------------------------------------------------


class Options:  # noqa: PLR0904
    """Manages shell behavioral options and flags.

    Options control shell execution behavior such as error handling,
    debugging output, and feature toggles.

    Shell mode (interactive / login_shell) is immutable after construction
    because it is determined by how the shell process was launched, not by
    user commands.  It is stored here only so that reset_to_defaults() can
    reconstruct the correct set of defaults without needing an external
    reference.

    Attributes:
        _options: Current state of every valid option (name -> bool)
        _interactive: Whether shell is in interactive mode (immutable)
        _login_shell: Whether shell is a login shell (immutable)
    """

    def __init__(self, interactive: bool = False, login_shell: bool = False) -> None:
        """Initialize shell options with mode-appropriate defaults.

        Args:
            interactive: Whether shell is running in interactive mode
            login_shell: Whether shell is a login shell
        """
        self._interactive = interactive
        self._login_shell = login_shell

        # Initialize all options to False
        self._options: dict[str, bool] = dict.fromkeys(_VALID_OPTIONS, False)

        # Apply mode-specific defaults
        self._defaults = _INTERACTIVE_DEFAULTS if interactive else _NONINTERACTIVE_DEFAULTS
        for opt in self._defaults:
            self._options[opt] = True

    # -----------------------------------------------------------------------
    # Basic Operations
    # -----------------------------------------------------------------------

    def is_set(self, opt: str) -> bool:
        """Check if an option is enabled.

        Args:
            opt: Option name or short flag

        Returns:
            True if option is enabled, False otherwise

        Raises:
            ValueError: If option is invalid
        """
        normalized_opt = normalize_option(opt)
        if normalized_opt is None:
            raise ValueError(f"Invalid option: {opt!r}")

        return self._options[normalized_opt]

    def _enable(self, opt: str) -> None:
        """Enable an option.

        If the option belongs to a mutex group, the conflicting option
        is automatically disabled before enabling this one.

        Args:
            opt: Option name or short flag

        Raises:
            ValueError: If option is invalid
        """
        normalized_opt = normalize_option(opt)
        if normalized_opt is None:
            raise ValueError(f"Invalid option: {opt!r}")

        conflict_option = get_mutex_conflict(normalized_opt, self.enabled_options())
        if conflict_option is not None:
            self._options[conflict_option] = False

        self._options[normalized_opt] = True

    def _disable(self, opt: str) -> None:
        """Disable an option.

        Args:
            opt: Option name or short flag

        Raises:
            ValueError: If option is invalid
        """
        normalized_opt = normalize_option(opt)
        if normalized_opt is None:
            raise ValueError(f"Invalid option: {opt!r}")

        self._options[normalized_opt] = False

    def set_option(self, opt: str, is_enable: bool) -> None:
        """Enable or disable an option.

        Provides a unified interface for setting option state. Handles
        mutex conflicts automatically when enabling options.

        Args:
            opt: Option name or short flag
            is_enable: True to enable, False to disable

        Raises:
            ValueError: If option is invalid

        Examples:
            >>> opts.set_option('e', True)   # Enable errexit
            >>> opts.set_option('errexit', False)  # Disable errexit
        """
        if is_enable:
            self._enable(opt)
        else:
            self._disable(opt)

    # -----------------------------------------------------------------------
    # Batch Operations
    # -----------------------------------------------------------------------

    def set_multiple(self, options: dict[str, bool]) -> None:
        """Set multiple options at once.

        All option names are validated before any changes are applied,
        ensuring atomic behavior. Mutex rules are enforced per option.

        Args:
            options: Mapping of option names (or short flags) to desired states

        Raises:
            ValueError: If any option name is invalid (before any changes)

        Examples:
            >>> opts.set_multiple({'e': True, 'nounset': True})
            >>> opts.set_multiple({'invalid': True})  # No changes applied
            ValueError: Invalid option: 'invalid'
        """
        normalized_options: dict[str, bool] = normalize_options(options)

        for opt, enable in normalized_options.items():
            self.set_option(opt, enable)

    def reset_to_defaults(self) -> None:
        """Reset all options to mode-appropriate defaults.

        Uses the shell mode stored at construction time to decide which
        defaults apply (interactive vs non-interactive).
        Does NOT change interactive or login_shell flags.
        """
        for opt in self._options:
            should_be_enabled = opt in self._defaults
            self._options[opt] = should_be_enabled

    # -----------------------------------------------------------------------
    # Introspection
    # -----------------------------------------------------------------------

    def all_options(self) -> dict[str, bool]:
        """Return a copy of all options and their current states.

        Returns:
            Dict mapping every valid option name to its current bool state
        """
        return self._options.copy()

    def enabled_options(self) -> set[str]:
        """Return the set of currently enabled option names.

        Returns:
            Set of enabled option names
        """
        return {opt for opt, enable in self._options.items() if enable}

    def disabled_options(self) -> set[str]:
        """Return the set of currently disabled option names.

        Returns:
            Set of disabled option names
        """
        return {opt for opt, enable in self._options.items() if not enable}

    # -----------------------------------------------------------------------
    # Environment Integration (SHELLOPTS / $-)
    # -----------------------------------------------------------------------

    def to_shellopts(self) -> str:
        """Export enabled options as SHELLOPTS environment variable format.

        Converts the current set of enabled options into a colon-separated
        string suitable for the SHELLOPTS environment variable. Options are
        sorted alphabetically for consistent output.

        Returns:
            Colon-separated string of enabled option names (e.g., 'errexit:nounset:xtrace')

        Examples:
            >>> opts.set_option('e', True)
            >>> opts.set_option('u', True)
            >>> opts.to_shellopts()
            'errexit:nounset'
        """
        return ":".join(sorted(self.enabled_options()))

    def get_short_flags(self) -> str:
        """Get currently enabled short flags for $- variable.

        Returns a string of single-character flags representing enabled
        options that have short flag equivalents. Used to populate the
        special $- parameter in bash-compatible shells.

        Returns:
            String of enabled short flags, sorted alphabetically (e.g., 'eux')

        Examples:
            >>> opts.set_option('e', True)
            >>> opts.set_option('u', True)
            >>> opts.set_option('x', True)
            >>> opts.get_short_flags()
            'eux'
        """
        flags = [_LONG_TO_SHORT_MAP[opt] for opt in self.enabled_options() if opt in _LONG_TO_SHORT_MAP]
        return "".join(sorted(flags))

    def apply_flag_string(self, flags: str) -> None:
        """Parse and apply a flag string like '-eux' or '+e'.

        Processes command-line style flag strings where '-' enables options
        and '+' disables them. Each character after the prefix is treated
        as a short flag.

        Args:
            flags: Flag string starting with '-' (enable) or '+' (disable),
                   followed by short flag characters

        Raises:
            ValueError: If any flag character is invalid

        Examples:
            >>> opts.apply_flag_string('-eux')  # Enable errexit, nounset, xtrace
            >>> opts.apply_flag_string('+e')    # Disable errexit
        """
        min_flag_len = 2
        if not flags or len(flags) < min_flag_len:
            return

        enable = flags[0] == "-"
        for char in flags[1:]:
            self.set_option(char, enable)

    @classmethod
    def from_shellopts(cls, shellopts: str, interactive: bool = False, login_shell: bool = False) -> "Options":
        """Create Options instance from SHELLOPTS environment variable.Parses a colon-separated string of option names
        and creates a new Options instance with those options enabled. Invalid option names are silently ignored.

        Args:
            shellopts: Colon-separated option names (e.g., 'errexit:nounset')
            interactive: Whether shell is in interactive mode
            login_shell: Whether shell is a login shell

        Returns:
            New Options instance with specified options enabled

        Examples:
            >>> opts = Options.from_shellopts('errexit:nounset', interactive=True)
            >>> opts.is_set('errexit')
            True
        """
        opts = cls(interactive=interactive, login_shell=login_shell)
        if shellopts:
            for opt in shellopts.split(":"):
                if opt:
                    # Silently ignore invalid options from environment
                    with suppress(ValueError):
                        opts.set_option(opt, True)

        return opts

    # -----------------------------------------------------------------------
    # Shell Mode Properties  (read-only, set at construction)
    # -----------------------------------------------------------------------

    @property
    def interactive(self) -> bool:
        """Whether shell is in interactive mode (immutable)."""
        return self._interactive

    @property
    def login_shell(self) -> bool:
        """Whether shell is a login shell (immutable)."""
        return self._login_shell

    # -----------------------------------------------------------------------
    # Common Option Shortcuts  (read-only convenience properties)
    # -----------------------------------------------------------------------

    @property
    def errexit(self) -> bool:
        """Whether errexit (-e) is enabled."""
        return self._options["errexit"]

    @property
    def nounset(self) -> bool:
        """Whether nounset (-u) is enabled."""
        return self._options["nounset"]

    @property
    def xtrace(self) -> bool:
        """Whether xtrace (-x) is enabled."""
        return self._options["xtrace"]

    @property
    def pipefail(self) -> bool:
        """Whether pipefail is enabled."""
        return self._options["pipefail"]

    @property
    def noclobber(self) -> bool:
        """Whether noclobber (-C) is enabled."""
        return self._options["noclobber"]

    # -----------------------------------------------------------------------
    # Snapshot & Restore  (for subshells / function scope)
    # -----------------------------------------------------------------------

    def snapshot(self) -> OptionsSnapshot:
        """Create a snapshot of current option states.

        Only option states are captured; shell mode flags are not included
        because they never change after construction.

        Returns:
            Dict of option name -> bool for every valid option
        """
        return self.all_options()

    def restore(self, snapshot: OptionsSnapshot) -> None:
        """Restore option states from a previously taken snapshot.

        Shell mode flags (interactive, login_shell) are NOT affected.
        Validates option names and handles mutex conflicts automatically.

        Args:
            snapshot: Dict mapping option names to boolean values

        Raises:
            ValueError: If snapshot contains unknown option names
            ShellError: If mutex conflicts cannot be resolved
        """
        normalized_options = normalize_options(snapshot)
        self.set_multiple(normalized_options)

    def clone(self) -> "Options":
        """Create an independent copy of this Options instance.

        The clone inherits the same mode flags and option states.
        Modifying the clone does not affect the original, and vice versa.

        Returns:
            New Options instance with identical state
        """
        new_opts = Options(self._interactive, self._login_shell)
        new_opts.restore(self.snapshot())

        return new_opts

    # -----------------------------------------------------------------------
    # Dict-like Interface
    # -----------------------------------------------------------------------

    def __getitem__(self, key: str) -> bool:
        """Get option state using dict-like syntax.

        Args:
            key: Option name or short flag

        Returns:
            True if option is enabled, False otherwise

        Raises:
            KeyError: If option is invalid

        Examples:
            >>> opts['errexit']
            True
            >>> opts['e']
            True
        """
        normalized = normalize_option(key)
        if normalized is None:
            raise KeyError(f"Invalid option: {key!r}")
        return self._options[normalized]

    def __setitem__(self, key: str, value: bool) -> None:
        """Set option state using dict-like syntax.

        Args:
            key: Option name or short flag
            value: True to enable, False to disable

        Raises:
            ValueError: If option is invalid

        Examples:
            >>> opts['errexit'] = True
            >>> opts['e'] = False
        """
        self.set_option(key, value)

    def __contains__(self, item: str) -> bool:
        """Check if an option name is valid.

        Args:
            item: Option name or short flag

        Returns:
            True if option name is valid, False otherwise

        Examples:
            >>> 'errexit' in opts
            True
            >>> 'invalid' in opts
            False
        """
        normalized = normalize_option(item)
        return normalized is not None and normalized in self._options

    # -----------------------------------------------------------------------
    # String Representation
    # -----------------------------------------------------------------------

    def format_for_display(self) -> str:
        """Format options for user display (equivalent to 'set -o' output).

        Each option is shown on its own line with its current state.
        Options are sorted alphabetically for consistent output.

        Returns:
            Multi-line string listing all options and on/off states
        """
        sorted_options = sorted(self._options)
        max_option_len = len(max(sorted_options, key=len)) + 3

        return "\n".join(f"{opt:<{max_option_len}} {'on' if self._options[opt] else 'off'}" for opt in sorted_options)

    def __repr__(self) -> str:
        """Return detailed string representation for debugging."""
        mode = f"interactive={self._interactive}, login={self._login_shell}"
        enabled = [opt for opt, val in self._options.items() if val]

        return f"Options({mode}, enabled={enabled})"

    def __eq__(self, value: object) -> bool:
        """Check equality with another Options instance.

        Two Options instances are equal if they have the same option states
        and shell mode flags.

        Args:
            value: Object to compare with

        Returns:
            True if equal, False otherwise
        """
        if not isinstance(value, Options):
            return False

        return (
            self._options == value._options
            and self._interactive == value.interactive
            and self._login_shell == value.login_shell
        )

    def __hash__(self) -> int:
        """Return hash of this Options instance.Allows Options instances to be used in sets and as dict keys.
        Hash is based on option states and shell mode flags.

        Returns:
            Integer hash value
        """
        return hash((frozenset(self._options.items()), self._interactive, self._login_shell))
