"""core/aliases.py

Manages shell alias definitions, storage, lookup, and expansion.

Aliases are short names (shortcuts) mapped to longer command strings.
They are expanded at command position before execution, supporting
recursive expansion with loop detection.

Example usage:
    aliases = AliasManager()
    aliases.define("ll", "ls -la")
    aliases.define("gs", "git status")

    expanded = aliases.expand("ll -h")
    # expanded -> "ls -la -h"

    aliases.undefine("ll")
    aliases.list_all()    # -> {"gs": "git status"}
"""

from __future__ import annotations

import shlex
from pathlib import Path
from typing import TYPE_CHECKING, Literal, NamedTuple, Self

from current_shell.name_validation import is_valid_name
from current_shell.shell_errors import (
    AliasExpansionLoopError,
    AliasImportError,
    AliasInvalidNameError,
    AliasNotFoundError,
)

if TYPE_CHECKING:
    from collections.abc import Iterator


class ExpandToken(NamedTuple):
    expanded_token: str
    chain_aliases: tuple[str, ...]


class AliasManager:  # noqa: PLR0904
    """Central manager for shell aliases.

    Responsibilities:
        - Storing alias name -> value mappings
        - Defining and removing aliases
        - Querying single or all aliases
        - Expanding aliases in command strings at command position
        - Detecting and preventing infinite expansion loops
        - Importing/exporting aliases from/to shell environmentsAlias expansion rules (POSIX-compatible):
        1. Only the first word of a command is subject to expansion.
        2. If the expanded value ends with a trailing space, the next
           word is also checked for alias expansion.
        3. Expansion is recursive up to MAX_EXPANSION_DEPTH levels.
        4. A name that appears in its own expansion chain is not
           expanded again (loop prevention).
        5. Quoted strings are preserved during tokenization.

    Thread safety:
        This class is NOT thread-safe. External locking is required
        if used in a multi-threaded context.
    """

    MAX_EXPANSION_DEPTH: int = 35
    """
    Maximum number of recursive expansion steps allowed before
    raising AliasExpansionLoopError. Matches bash behavior.
    """

    def __init__(self) -> None:
        """Initialize an empty AliasManager with no aliases defined."""
        self._alias_map: dict[str, str] = {}

    # ------------------------------------------------------------------
    # Definition & Removal
    # ------------------------------------------------------------------

    def define(self, name: str, value: str) -> None:
        """Define a new alias or overwrite an existing one.

        If an alias with the same name already exists, its value is
        silently replaced with the new one.

        Args:
            name  (str): The alias name (e.g. "ll").         Must be a valid identifier; see AliasInvalidNameError.
            value (str): The replacement string (e.g. "ls -la").
                         Must be a non-empty string.

        Raises:
            AliasInvalidNameError: If `name` fails validation.
            ValueError:            If `value` is an empty string.

        Example:
            manager.define("ll", "ls -la")
            manager.define("gs", "git status")
            manager.define("sudo", "sudo ")  # trailing space enables chaining
        """
        if not is_valid_name(name):
            raise AliasInvalidNameError(name)
        if not value:
            raise ValueError("value must be a non-empty string")

        self._alias_map[name] = value

    def undefine(self, name: str) -> None:
        """Remove an alias by name.

        Args:
            name (str): The alias name to remove.

        Raises:
            AliasNotFoundError: If no alias with `name` exists.

        Example:
            manager.undefine("ll")
        """
        if not self.exists(name):
            raise AliasNotFoundError(name)
        self._alias_map.pop(name)

    def undefine_all(self) -> None:
        """Remove all defined aliases, resetting to an empty state.

        Does not raise any exception even if the manager is already empty.

        Example:
            manager.undefine_all()
            manager.list_all()  # -> {}
        """
        self._alias_map.clear()

    # ------------------------------------------------------------------
    # Lookup & Query
    # ------------------------------------------------------------------

    def get(self, name: str) -> str:
        """Return the value associated with an alias name.

        Args:
            name (str): The alias name to look up.

        Returns:
            str: The raw (un-expanded) value stored for this alias.

        Raises:
            AliasNotFoundError: If no alias with `name` exists.

        Example:
            manager.define("ll", "ls -la")
            manager.get("ll")  # -> "ls -la"
        """
        if not self.exists(name):
            raise AliasNotFoundError(name)
        return self._alias_map[name]

    def exists(self, name: str) -> bool:
        """Check whether an alias with the given name is defined.

        Args:
            name (str): The alias name to test.

        Returns:
            bool: True if the alias is defined, False otherwise.

        Example:
            manager.exists("ll")   # -> True  (if defined)
            manager.exists("xyz")  # -> False
        """
        return name in self._alias_map

    def all_aliases(self) -> dict[str, str]:
        """Return a shallow copy of all defined aliases.

        Returns:
            dict[str, str]: Mapping of alias name -> raw value.
                            Modifying the returned dict does NOT affect
                            the internal state.

        Example:
            manager.all_aliases()
            # -> {"ll": "ls -la", "gs": "git status"}
        """
        return self._alias_map.copy()

    def count(self) -> int:
        """Return the total number of currently defined aliases.

        Returns:
            int: Number of aliases (>= 0).

        Example:
            manager.count()  # -> 2
        """
        return len(self._alias_map)

    def search(self, pattern: str) -> dict[str, str]:
        """Search for aliases matching a pattern in name or value.

        Performs case-insensitive substring matching on both alias
        names and their values.

        Args:
            pattern (str): The search pattern (substring).

        Returns:
            dict[str, str]: Matching aliases as name -> value mapping.

        Example:
            manager.define("ll", "ls -la")
            manager.define("la", "ls -A")
            manager.define("gs", "git status")

            manager.search("ls")  # -> {"ll": "ls -la", "la": "ls -A"}
            manager.search("git") # -> {"gs": "git status"}
        """
        pattern_lower = pattern.lower()
        return {
            name: value
            for name, value in self._alias_map.items()
            if pattern_lower in name.lower() or pattern_lower in value.lower()
        }

    # ------------------------------------------------------------------
    # Expansion
    # ------------------------------------------------------------------

    def expand_tokens(self, tokens: list[str]) -> list[str]:
        """Expand aliases in a pre-tokenized command.

        Expansion applies only to the word at command position (the first
        token). If the resulting value ends with a trailing space, the next
        token is also subject to expansion (chained expansion).

        Expansion is recursive: if the replaced value itself starts with
        an alias name, that alias is expanded too, up to MAX_EXPANSION_DEPTH.

        A name encountered again in its own expansion chain is left
        unexpanded (POSIX loop-prevention rule).

        Args:
            tokens (list[str]): Pre-tokenized command from bashlex parser.
                                First element is the command, rest are arguments.
                                Empty list returns empty list.

        Returns:
            list[str]: Expanded token list. If no alias matches, returns
                    the original list unchanged.

        Raises:
            AliasExpansionLoopError: If expansion depth exceeds MAX_EXPANSION_DEPTH.

        Example:
            manager.define("ll",   "ls -la")
            manager.define("sudo", "sudo ")   # trailing space -> chain

            manager.expand_tokens(["ll", "-h"])
            # -> ["ls", "-la", "-h"]

            manager.expand_tokens(["sudo", "ll"])
            # -> ["sudo", "ls", "-la"]

            manager.expand_tokens(["echo", "hello"])
            # -> ["echo", "hello"] (unchanged)

            manager.expand_tokens([])
            # -> []
        """
        if not tokens:
            return []

        result: list[str] = list(tokens)
        cmd_index = 0

        while cmd_index < len(result):
            token = result[cmd_index]

            if not self.exists(token):
                break

            expanded, _chain = self.expand_token(token)
            expanded_tokens = self.tokenize(expanded)

            if not expanded_tokens or expanded_tokens[-1] != "":
                result = result[:cmd_index] + expanded_tokens + result[cmd_index + 1 :]
                break

            expanded_tokens = expanded_tokens[:-1]

            result = result[:cmd_index] + expanded_tokens + result[cmd_index + 1 :]

            cmd_index += len(expanded_tokens)

            if cmd_index >= len(result):
                break

        return result

    def expand_token(
        self,
        token: str,
        seen: set[str] | None = None,
        chain_aliases: list[str] | None = None,
        depth: int = 0,
    ) -> ExpandToken:
        """Recursively expand a single token if it matches an alias name.

        This is the low-level building block used by `expand_tokens`. It handles
        recursive expansion and tracks visited names to prevent infinite loops.

        Args:
            token (str):            A single word to potentially expand.
            seen  (set[str] | None): Set of alias names already expanded in this
                                    chain. Pass None to start a fresh chain.
            depth (int):            Current recursion depth. Used to prevent
                                    stack overflow in pathological cases.

        Returns:
            str: The fully expanded value if `token` is a known alias,
                otherwise `token` unchanged.

        Raises:
            AliasExpansionLoopError: If depth exceeds MAX_EXPANSION_DEPTH.

        Example:
            manager.define("a", "b")
            manager.define("b", "c")
            manager.define("c", "ls -la")

            manager.expand_token("a")
            # -> "ls -la"

            manager.expand_token("a", {"a"})
            # -> "a" (loop guard prevents expansion)

            manager.expand_token("echo")
            # -> "echo" (not an alias)
        """
        if seen is None:
            seen = set()
        if chain_aliases is None:
            chain_aliases = []

        if depth > self.__class__.MAX_EXPANSION_DEPTH:
            alias_chain = list(seen)
            raise AliasExpansionLoopError(alias_chain)
        if token in seen:
            chain_aliases.append(token)
            return ExpandToken(token, tuple(chain_aliases))
        if token not in self._alias_map:
            return ExpandToken(token, tuple(chain_aliases))

        # Get the alias value
        value = self._alias_map[token]
        seen.add(token)
        chain_aliases.append(token)

        # Split into first word and rest
        parts = value.split(None, 1)
        first_word = parts[0] if parts else ""
        rest = parts[1] if len(parts) > 1 else ""

        # Recursively expand first word
        expanded_first = self.expand_token(first_word, seen, chain_aliases, depth + 1).expanded_token

        # Combine result
        if rest:
            result = f"{expanded_first} {rest}"
        elif value.endswith(" "):
            result = expanded_first if expanded_first.endswith(" ") else f"{expanded_first} "
        else:
            result = expanded_first

        return ExpandToken(result, tuple(chain_aliases))

    def expand_all_tokens(self, tokens: list[str]) -> list[ExpandToken]:
        """Expand ALL tokens in a command, not just command position.

        This is non-standard behavior (not POSIX) but useful for
        special cases like testing or custom shell modes where you want
        every word to be subject to alias expansion.

        WARNING: This can lead to unexpected behavior. Use with caution.
        Standard shells only expand the command word (and chained words
        after trailing spaces).

        Args:
            tokens (list[str]): Pre-tokenized command from bashlex parser.

        Returns:
            list[str]: Command with all matching tokens expanded.Raises:
            AliasExpansionLoopError: If expansion depth exceeds MAX_EXPANSION_DEPTH
                                    for any token.

        Example:
            manager.define("v", "vim")
            manager.define("rc", ".bashrc")

            manager.expand_all_tokens(["v", "rc"])
            # -> ["vim", ".bashrc"]

            manager.expand_all_tokens(["echo", "v"])
            # -> ["echo", "vim"]
        """
        if not tokens:
            return []

        return [self.expand_token(token) for token in tokens]

    # ------------------------------------------------------------------
    # Validation (static helpers)
    # ------------------------------------------------------------------

    @staticmethod
    def tokenize(command: str) -> list[str]:
        """Tokenize a command string respecting shell quoting rules.

        Uses shlex.split() to handle:
            - Single quotes (literal strings)
            - Double quotes (with escape sequences)
            - Backslash escapes
            - Whitespace as delimiter

        Args:
            command (str): The command string to tokenize.

        Returns:
            list[str]: List of tokens. Empty list if command is empty/whitespace.

        Raises:
            ValueError: If command has unmatched quotes or invalid syntax.

        Example:
            AliasManager.tokenize("ls -la")           # -> ["ls", "-la"]
            AliasManager.tokenize("echo 'hello world'")  # -> ["echo", "hello world"]
            AliasManager.tokenize('rm "my file.txt"') # -> ["rm", "my file.txt"]
        """
        if not command.strip():
            return []

        has_trailing = command.endswith(" ")
        tokens = shlex.split(command)

        if has_trailing:
            tokens.append("")  # Empty token signals trailing space

        return tokens

    @staticmethod
    def has_trailing_space(value: str) -> bool:
        """Check if an alias value ends with a trailing space.

        A trailing space indicates that the next word should also
        be checked for alias expansion (POSIX chaining rule).

        Args:
            value (str): The alias value to check.

        Returns:
            bool: True if value ends with one or more spaces, False otherwise.

        Example:
            AliasManager.has_trailing_space("sudo ")   # -> True
            AliasManager.has_trailing_space("ls -la")  # -> False
            AliasManager.has_trailing_space("cmd  ")   # -> True
        """
        return value.endswith(" ")

    # ------------------------------------------------------------------
    # Serialization & Persistence
    # ------------------------------------------------------------------

    def to_dict(self) -> dict[str, str]:
        """Serialize all aliases to a plain dictionary.

        Intended for persistence (e.g. saving to a config file or
        passing state to a subshell).

        Returns:
            dict[str, str]: A plain copy of the internal alias store.

        Example:
            data = manager.to_dict()
            # -> {"ll": "ls -la", "gs": "git status"}
        """
        return self._alias_map.copy()

    def from_dict(self, aliases_map: dict[str, str], validate_loops: bool = True) -> None:
        """Load aliases from a plain dictionary, merging with existing ones.

        Aliases in `aliases_map` overwrite existing aliases with the same name.
        Aliases not present in `aliases_map` are left untouched.

        Args:
            aliases_map (dict[str, str]): Mapping of alias name -> value to load.
            validate_loops (bool): If True, checks for expansion loops
                                   after loading. Default is True.

        Raises:
            AliasInvalidNameError: If any key in `aliases_map` is not a valid name.
            ValueError:            If any value in `aliases_map` is an empty string.
            AliasExpansionLoopError: If validate_loops=True and a loop is detected.

        Example:
            manager.from_dict({"ll": "ls -la", "gs": "git status"})
        """
        # validation

        for alias_name, alias_value in aliases_map.items():
            if not is_valid_name(alias_name):
                raise AliasInvalidNameError(alias_name)
            if not alias_value:
                raise ValueError

        if validate_loops:
            has_loop, loop_cycle = self.check_loops(aliases_map)

            if has_loop:
                raise AliasExpansionLoopError(loop_cycle)

        for alias_name, alias_value in aliases_map.items():
            self.define(alias_name, alias_value)

    def format_alias(self, name: str, shell_style: Literal["posix", "fish"] = "posix") -> str:
        """Format a single alias as a shell-compatible declaration string.

        Output is suitable for display or for writing to a startup file.
        Properly escapes single quotes in the value.

        Args:
            name (str): The alias name to format.
            shell_style (str): Output format style. Options:
                               - "posix": alias name='value'
                               - "fish": alias name 'value'
                               Default is "posix".

        Returns:
            str: A shell-compatible alias declaration string.

        Raises:
            AliasNotFoundError: If `name` is not defined.
            ValueError: If shell_style is not recognized.

        Example:
            manager.define("ll", "ls -la")
            manager.format_alias("ll")
            # -> "alias ll='ls -la'"
            manager.define("test", "echo 'hello'")
            manager.format_alias("test")
            # -> "alias test='echo '\\''hello'\\'''"
        """
        if name not in self._alias_map:
            raise AliasNotFoundError(name)
        if shell_style not in {"posix", "fish"}:
            raise ValueError(f"shell_style must be 'posix' or 'fish', got: {shell_style!r}")

        alias_command = self._alias_map[name]

        escaped = alias_command.replace("'", "'\\''")
        return f"alias {name}{'=' if shell_style == 'posix' else ' '}'{escaped}'"

    def format_all(self, shell_style: Literal["posix", "fish"] = "posix") -> list[str]:
        """Format all defined aliases as shell-compatible declaration strings.

        Args:
            shell_style (str): Output format style (see format_alias).

        Returns:
            list[str]: Each element is a shell-compatible alias declaration,
                       sorted alphabetically by alias name.

        Example:
            manager.format_all()
            # -> ["alias gs='git status'", "alias ll='ls -la'"]
        """
        return sorted([self.format_alias(alias, shell_style) for alias in self._alias_map])

    # ------------------------------------------------------------------
    # Import & Export
    # ------------------------------------------------------------------

    def import_from_shell(self, shell: str = "bash") -> int:
        """Import aliases from the current shell environment.

        Executes a shell command to list all defined aliases and
        parses the output to populate the manager.

        Args:
            shell (str): Shell to query. Options: "bash", "zsh", "fish".
                         Default is "bash".

        Returns:
            int: Number of aliases successfully imported.

        Raises:
            AliasImportError: If shell execution fails or output cannot be parsed.
            ValueError: If shell type is not supported.

        Example:
            # In bash: alias ll='ls -la'
            count = manager.import_from_shell("bash")
            # count -> 1
            manager.exists("ll")  # -> True
        """
        import re  # noqa: PLC0415
        import subprocess  # noqa: PLC0415

        supported = {"bash", "zsh", "fish"}
        if shell not in supported:
            raise ValueError(f"Unsupported shell: {shell!r}. Supported: {supported}")

        # Build the command to list aliases in a parseable format
        if shell in {"bash", "zsh"}:
            cmd = [shell, "-i", "-c", "alias"]
        else:  # fish
            cmd = [shell, "-c", "alias"]

        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=10,
            )
        except (FileNotFoundError, subprocess.TimeoutExpired) as e:
            raise AliasImportError(f"Failed to run {shell}: {e}") from e

        if result.returncode != 0 and not result.stdout:
            raise AliasImportError(f"{shell} exited with code {result.returncode}: {result.stderr.strip()}")

        # Parse alias output lines
        # bash/zsh format:  alias name='value'
        # fish format:      alias name 'value'  or  alias name value
        if shell == "fish":
            pattern = re.compile(r"^alias\s+(\S+)\s+'(.+)'$|^alias\s+(\S+)\s+(\S.*)$")
        else:
            pattern = re.compile(r"^alias\s+(\S+?)='(.*)'$|^alias\s+(\S+?)=(.+)$")

        count = 0
        for line in result.stdout.splitlines():
            line = line.strip()
            if not line:
                continue
            m = pattern.match(line)
            if m:
                name = m.group(1) or m.group(3)
                value = m.group(2) if m.group(2) is not None else (m.group(4) or "")
                if name and value and is_valid_name(name.replace("-", "_").replace(".", "_")):
                    try:
                        self.define(name, value)
                        count += 1
                    except (AliasInvalidNameError, ValueError):
                        pass  # skip invalid aliases

        return count

    def export_to_file(self, path: str | Path, shell_style: Literal["posix", "fish"] = "posix") -> None:
        """Write all aliases to a shell script file.

        Creates a file containing alias declarations that can be
        sourced by a shell to load the aliases.

        Args:
            path (str | Path): File path to write to. Parent directory must exist.
            shell_style: Output format style (see format_alias).

        Raises:
            IOError: If file cannot be written.
            ValueError: If shell_style is not recognized.

        Example:
            manager.export_to_file("~/.bash_aliases")
            # Creates file with content:
            # alias ll='ls -la'
            # alias gs='git status'
        """
        if shell_style not in {"posix", "fish"}:
            raise ValueError(f"shell_style must be 'posix' or 'fish', got: {shell_style!r}")

        try:
            with Path(path).open("w", encoding="utf-8") as af:
                af.write("\n".join(self.format_all(shell_style)) + "\n")
        except OSError as e:
            raise OSError(f"Failed to write to {path}: {e}") from e

    def import_from_file(self, path: str) -> int:
        """Import aliases from a shell script file.

        Parses a file containing alias declarations (one per line)
        and loads them into the manager.

        Supports formats:
            - alias name='value'
            - alias name="value"
            - alias name=value

        Args:
            path (str): File path to read from.

        Returns:
            int: Number of aliases successfully imported.

        Raises:
            IOError: If file cannot be read.
            AliasImportError: If file contains invalid alias syntax.

        Example:
            # File content:
            # alias ll='ls -la'
            # alias gs='git status'

            count = manager.import_from_file("~/.bash_aliases")
            # count -> 2
        """
        import re  # noqa: PLC0415
        from pathlib import Path as _Path  # noqa: PLC0415

        expanded = str(_Path(path).expanduser())
        try:
            with open(expanded, "r", encoding="utf-8", errors="replace") as fh:
                lines = fh.readlines()
        except OSError as e:
            raise OSError(f"Cannot read alias file {path!r}: {e}") from e

        # Patterns for alias declarations
        # Single-quoted:  alias name='value'
        # Double-quoted:  alias name="value"
        # Unquoted:       alias name=value
        pattern_sq = re.compile(r"^\s*alias\s+([^=\s]+)='((?:[^'\\]|\\.)*)'\s*$")
        pattern_dq = re.compile(r'^\s*alias\s+([^=\s]+)="((?:[^"\\]|\\.)*)"\s*$')
        pattern_uq = re.compile(r'^\s*alias\s+([^=\s]+)=([^\'"#][^\s]*)\s*$')

        count = 0
        errors: list[str] = []

        for lineno, line in enumerate(lines, start=1):
            stripped = line.strip()

            # Skip blank lines and comments
            if not stripped or stripped.startswith("#"):
                continue

            # Only process 'alias' lines
            if not stripped.startswith("alias "):
                continue

            m = pattern_sq.match(stripped) or pattern_dq.match(stripped) or pattern_uq.match(stripped)

            if m:
                name, value = m.group(1), m.group(2)
                # Unescape escaped single quotes within single-quoted values
                value = value.replace("'\\''", "'")
                if is_valid_name(name):
                    try:
                        self.define(name, value)
                        count += 1
                    except (AliasInvalidNameError, ValueError) as e:
                        errors.append(f"line {lineno}: {e}")
                else:
                    errors.append(f"line {lineno}: invalid alias name: {name!r}")
            else:
                # Unrecognised alias syntax – skip rather than abort
                errors.append(f"line {lineno}: unrecognised alias syntax: {stripped!r}")

        if errors and count == 0:
            raise AliasImportError(f"Failed to import any aliases from {path!r}: " + "; ".join(errors[:3]))

        return count

    # ------------------------------------------------------------------
    # Context Manager Support
    # ------------------------------------------------------------------

    def __enter__(self) -> Self:
        """Enter context manager, returning self.

        Useful for temporary alias scopes that auto-cleanup.

        Returns:
            AliasManager: This instance.

        Example:
            with AliasManager() as aliases:
                aliases.define("temp", "echo test")
                # use aliases...
            # aliases cleared on exit
        """
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        """Exit context manager, clearing all aliases.

        Args:
            exc_type: Exception type if an error occurred.
            exc_val: Exception value if an error occurred.
            exc_tb: Exception traceback if an error occurred.

        Example:
            with AliasManager() as aliases:
                aliases.define("temp", "echo test")# All aliases cleared here
        """
        self.undefine_all()

    # ------------------------------------------------------------------
    # Iteration Support
    # ------------------------------------------------------------------

    def __iter__(self) -> Iterator[tuple[str, str]]:
        """Iterate over all aliases as (name, value) tuples.

        Returns:
            Iterator[tuple[str, str]]: Iterator yielding (name, value) pairs.

        Example:
            for name, value in manager:
                print(f"{name} -> {value}")
        """
        yield from self._alias_map.items()

    def __len__(self) -> int:
        """Return the number of defined aliases.

        Returns:
            int: Alias count.

        Example:
            len(manager)  # -> 2
        """
        return self.count()

    def __contains__(self, name: str) -> bool:
        """Check if an alias exists using 'in' operator.

        Args:
            name (str): Alias name to check.

        Returns:
            bool: True if alias exists, False otherwise.

        Example:
            "ll" in manager  # -> True
        """
        return name in self._alias_map

    # ------------------------------------------------------------------
    # Debugging & Introspection
    # ------------------------------------------------------------------

    def get_expansion_chain(self, name: str) -> tuple[str, ...]:
        """Get the full expansion chain for an alias name.

        Shows all intermediate expansions from the original name
        to the final expanded value.

        Args:
            name (str): The alias name to trace.

        Returns:
            list[str]: Chain of expansions, starting with the input name.
                       Returns [name] if not an alias or no expansion occurs.

        Example:
            manager.define("a", "b")
            manager.define("b", "c")
            manager.define("c", "ls -la")

            manager.get_expansion_chain("a")
            # -> ("a", "b", "c", "ls -la")
        """
        expanded_command, chain_aliases = self.expand_token(name)

        return (*chain_aliases, expanded_command)

    @staticmethod
    def _detect_loops(aliases_map: dict[str, str]) -> list[list[str]]:
        """Detect all expansion loops in currently defined aliases.

        Scans all aliases and identifies any that form cycles.
        Useful for validation and debugging.

        Returns:
            list[list[str]]: List of detected loops, where each loop
                             is represented as a list of alias names
                             forming the cycle. Empty list if no loops.

        Example:
            manager.define("a", "b")
            manager.define("b", "a")

            manager.detect_loops()
            # -> [["a", "b", "a"]]
        """
        loops: list[list[str]] = []
        visited: set[str] = set()

        def dfs(name: str, path: list[str]) -> None:
            if name in path:
                loop_start = path.index(name)
                loops.append([*path[loop_start:], name])
                return

            if name not in aliases_map or name in visited:
                return

            visited.add(name)
            value = aliases_map[name]
            first_word = value.split(None, 1)[0] if value else ""

            if first_word in aliases_map:
                dfs(first_word, [*path, name])

        for alias in aliases_map:
            if alias not in visited:
                dfs(alias, [])

        return loops

    def check_loops(self, aliases_map: dict[str, str]) -> tuple[bool, list[list[str]]]:
        """Check if any expansion loop exists and return detected loops.

        Returns:
            tuple[bool, list[list[str]]]: A tuple containing:
                - bool: True if at least one loop exists, False otherwise
                - list[list[str]]: List of detected loops (empty if no loops)

        Example:
            has_loops, loops = manager.check_loops(aliases_map)
            if has_loops:
                print(f"Found {len(loops)} loop(s)")
        """
        loops = self._detect_loops(aliases_map)
        return bool(loops), loops
