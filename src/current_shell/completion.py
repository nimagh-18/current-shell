import os
from pathlib import Path

from prompt_toolkit.completion import WordCompleter

from current_shell.shell_state import ShellState


def _iter_path_executables(path_value: str) -> set[str]:
    """Return a set of executable names found in PATH."""
    names: set[str] = set()
    for directory in path_value.split(os.pathsep):
        if not directory:
            continue
        p = Path(directory)
        if not p.is_dir():
            continue
        try:
            for entry in p.iterdir():
                if not entry.is_file():
                    continue
                # Very simple "is executable" check; can be improved later.
                if os.access(entry, os.X_OK):
                    names.add(entry.name)
        except OSError:
            continue
    return names


def build_command_completer(state: ShellState) -> WordCompleter:
    """Build a WordCompleter for commands (builtins, aliases, PATH executables)."""
    words: set[str] = set()

    # Builtins (adapt attribute names to your ShellState)
    if hasattr(state, "builtins"):
        words.update(state.builtins.keys())

    # Aliases
    if hasattr(state, "aliases"):
        words.update(state.aliases.to_dict().keys())

    # External commands from PATH
    path_value = state.environment.get("PATH", "")
    if path_value:
        words.update(_iter_path_executables(path_value))

    # WordCompleter is case-sensitive by default; you can toggle ignore_case if you want.
    return WordCompleter(
        sorted(words),
        ignore_case=False,
        sentence=True,  # complete only on first "word" by default
    )
