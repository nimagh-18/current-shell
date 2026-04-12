import functools
import os
import shutil
import sys
from collections.abc import Callable
from dataclasses import dataclass

from current_shell.job_manage import Job, JobStatus
from current_shell.path import PathResolver
from current_shell.shell_errors import ExitException
from current_shell.shell_state import ShellState

resolver = PathResolver()

# All builtins have the same signature: (state, args) -> int
# args[0] is always the command name (like in Bash), args[1:] are arguments.


@dataclass(frozen=True)
class BuiltinSpec:
    name: str
    func: Callable[[ShellState, list[str]], int]
    summary: str
    usage: str | None = None


BUILTINS: dict[str, BuiltinSpec] = {}


def _extract_summary_and_usage(func: Callable[[ShellState, list[str]], int]) -> tuple[str, str | None]:
    doc = (func.__doc__ or "").strip()
    if not doc:
        return "", None

    lines = [line.strip() for line in doc.splitlines() if line.strip()]
    summary = lines[0]

    usage = None
    for i, line in enumerate(lines):
        if line.lower().startswith("usage"):
            if i + 1 < len(lines):
                usage = lines[i + 1]
            break

    return summary, usage


def register_builtin(name: str, func: Callable[[ShellState, list[str]], int]):
    summary, usage = _extract_summary_and_usage(func)
    BUILTINS[name] = BuiltinSpec(
        name=name,
        func=func,
        summary=summary,
        usage=usage,
    )


def builtin_args_check(
    min_count: int | None = None,
    max_count: int | None = None,
    message: str = "",
) -> Callable[..., Callable[[ShellState, list[str]], int]]:
    """Decorator to check argument count for builtins.

    Args:
        min_count: Minimum number of arguments (including command name). None = no minimum.
        max_count: Maximum number of arguments (including command name). None = no maximum.
        message: Custom error message to display on argument count mismatch.
    """

    def decorator(func: Callable[[ShellState, list[str]], int]) -> Callable[[ShellState, list[str]], int]:
        @functools.wraps(func)
        def wrapper(state: ShellState, args: list[str]) -> int:
            arg_count = len(args)
            if (min_count is not None and arg_count < min_count) or (max_count is not None and arg_count > max_count):
                error_msg = message or f"{args[0]}: invalid argument count"
                print(error_msg, file=sys.stderr)
                state.last_exit_code = 1
                return 1
            return func(state, args)

        return wrapper

    return decorator


@builtin_args_check(min_count=1, max_count=2, message="cd: usage: cd [dir]")
def builtin_cd(state: ShellState, args: list[str]) -> int:
    """Change the current working directory.

    Usage:
        cd [dir]

    With no arguments, changes to $HOME.
    With more than one argument, returns an error.
    """
    target = state.get_env("HOME", "") if len(args) == 1 else args[1]

    success, message = resolver.change_dir(target)
    state.environment.set("PWD", str(resolver.cwd))
    state.environment.set("OLDPWD", str(resolver.oldpwd))

    if not success:
        print(message, file=sys.stderr)
        state.last_exit_code = 1
        return 1

    state.last_exit_code = 0
    return 0


def builtin_echo(state: ShellState, args: list[str]) -> int:
    """Print arguments to standard output.

    Usage:
        echo [args...]
    """
    to_print = " ".join(args[1:])
    print(to_print)
    state.last_exit_code = 0
    return 0


@builtin_args_check(min_count=1, message="alias: usage: alias name value")
def builtin_alias(state: ShellState, args: list[str]) -> int:
    """Define a simple alias.

    Usage (simplified):
        alias NAME VALUE
    """
    if len(args) == 1:
        _print_all_aliases(state)
        state.last_exit_code = 0
        return 0

    name = args[1]
    if len(args) == 2:
        value = _get_single_alias_value(state, name)
        if value is None:
            print(f"alias: {name}: not found", file=sys.stderr)
            state.last_exit_code = 1
            return 1
        print(f"{name}='{value}'")
        state.last_exit_code = 0
        return 0

    expansion = " ".join(args[2:])

    try:
        state.aliases.define(name, expansion)
    except Exception as e:
        print(f"alias: {e}", file=sys.stderr)
        state.last_exit_code = 1
        return 1

    state.last_exit_code = 0
    return 0


def _get_single_alias_value(state: ShellState, name: str) -> str | None:
    """Get the value of an alias for use in expansion.

    Args:
        state: The shell state.
        name: The alias name.

    Returns:
        The alias expansion if defined, or None if not defined.
    """
    return state.aliases.get(name)


def _print_all_aliases(state: ShellState) -> int:
    """Print all aliases.

    Args:
        state: The shell state.

    Returns:
        A dict mapping alias names to their expansions.
    """
    for name, value in state.aliases.to_dict().items():
        print(f"{name}='{value}'")
    return 0


@builtin_args_check(min_count=2, max_count=2, message="unalias: usage: unalias name")
def builtin_unalias(state: ShellState, args: list[str]) -> int:
    """Remove an alias.

    Usage:
        unalias NAME
    """
    name = args[1]
    try:
        state.aliases.undefine(name)
    except Exception as e:
        print(f"unalias: {e}", file=sys.stderr)
        state.last_exit_code = 1
        return 1

    state.last_exit_code = 0
    return 0


@builtin_args_check(min_count=3, max_count=3, message="set: usage: set name value")
def builtin_set(state: ShellState, args: list[str]) -> int:
    """Set a shell variable (simplified).

    Usage:
        set NAME VALUE
    """
    name = args[1]
    value = args[2]
    state.environment.set(name, value)
    state.last_exit_code = 0
    return 0


@builtin_args_check(min_count=2, max_count=2, message="get: usage: get name")
def builtin_get(state: ShellState, args: list[str]) -> int:
    """Get a shell variable (debug helper).

    Usage:
        get NAME
    """
    name = args[1]
    value = state.environment.get(name, "")
    print(value)
    state.last_exit_code = 0
    return 0


@builtin_args_check(min_count=1, max_count=4, message="vars: usage: vars [-e] [-v] [-r]")
def builtin_vars(state: ShellState, args: list[str]) -> int:
    """Show variables in the environment (debug helper).

    Usage:
        vars [-e] [-v] [-r]


    By default, shows all variables.  With flags, can filter by type:
        -e: show only environment variables
        -v: show only shell variables
        -r: show only readonly variables
    """
    show_env = show_vars = show_ro = False

    flags = args[1:]
    if not flags:
        show_env = show_vars = show_ro = True
    else:
        if "-e" in flags:
            show_env = True
        if "-v" in flags:
            show_vars = True
        if "-r" in flags:
            show_ro = True

    for name, value in state.environment.get_all().items():
        kind = "ENV" if state.environment.is_exported(name) else "VAR"
        kind = "RO" if state.environment.is_readonly(name) else kind

        if kind == "ENV" and not show_env:
            continue
        if kind == "VAR" and not show_vars:
            continue
        if kind == "RO" and not show_ro:
            continue
        print(f"{kind}:{name}={value}")

    state.last_exit_code = 0
    return 0


@builtin_args_check(min_count=2, max_count=2, message="export: usage: export name")
def builtin_export(state: ShellState, args: list[str]) -> int:
    """Export a variable to the environment.

    Usage:
        export NAME
    """
    name = args[1]
    try:
        state.environment.export(name)
    except Exception as e:
        print(f"export: {e}", file=sys.stderr)
        state.last_exit_code = 1
        return 1

    state.last_exit_code = 0
    return 0


@builtin_args_check(min_count=1, max_count=2, message="exit: usage: exit [n]")
def builtin_exit(state: ShellState, args: list[str]) -> int:
    """Exit the shell.

    Usage:
        exit [n]

    If n is given, exits with that status.
    If n is not given, exits with state.last_exit_code.
    """
    if len(args) == 2:
        code_str = args[1]
        try:
            code = int(code_str)
        except ValueError:
            print(f"exit: {code_str}: numeric argument required", file=sys.stderr)
            code = 2
        raise ExitException(code)

    raise ExitException(state.last_exit_code)


@builtin_args_check(min_count=1, max_count=1, message="themes: usage: themes")
def get_themes(state: ShellState, args: list[str]) -> int:
    """List available themes.

    Usage:
        themes
    """
    themes_path = state.themes_path

    for theme in themes_path.iterdir():
        print(theme.name)

    return 0


@builtin_args_check(min_count=2, max_count=2, message="set_theme: usage: set_theme theme_name")
def set_theme(state: ShellState, args: list[str]) -> int:
    """Set the current theme.

    Usage:
        set_theme THEME_NAME
    """
    theme_name = args[1]

    state.current_theme = theme_name

    return 0


@builtin_args_check(min_count=1, max_count=1, message="get_crt_theme: usage: get_crt_theme")
def get_current_theme(state: ShellState, args: list[str]) -> int:
    """Get the current theme.

    Usage:
        get_crt_theme
    """
    print(state.current_theme)

    return 0


@builtin_args_check(min_count=1, max_count=3, message="history: usage: history [-n N] [N]")
def get_history(state: ShellState, args: list[str]) -> int:
    """Show command history.

    Usage:
        history
        history N
        history -n N

    With no arguments, shows the full history.
    With N, shows only the last N entries.
    With -n N, shows only entry number N (1-based index).
    """
    backend = state.history_backend
    if backend is None:
        print("history: history backend not initialized", file=sys.stderr)
        state.last_exit_code = 1
        return 1

    history = list(backend.load_history_strings())

    if len(args) == 1:
        _print_history_list(history)
        state.last_exit_code = 0
        return 0

    if len(args) == 2:
        return _history_last_n(state, history, args[1])

    # len(args) == 3
    return _history_entry_n(state, history, args[1], args[2])


def _print_history_list(history: list[str]) -> None:
    for line_num, cmd in enumerate(history, start=1):
        line_num_str = str(line_num)
        print(f"{line_num_str:5}{cmd}")


def _history_last_n(state: ShellState, history: list[str], n_str: str) -> int:
    try:
        n = int(n_str)
    except ValueError:
        print(f"history: {n_str}: numeric argument required", file=sys.stderr)
        state.last_exit_code = 1
        return 1
    if n <= 0:
        print(f"history: {n_str}: positive number required", file=sys.stderr)
        state.last_exit_code = 1
        return 1

    subset = history[-n:]
    _print_history_list(subset)
    state.last_exit_code = 0
    return 0


def _history_entry_n(state: ShellState, history: list[str], flag: str, n_str: str) -> int:
    if flag != "-n":
        print(f"history: invalid option {flag}", file=sys.stderr)
        state.last_exit_code = 1
        return 1

    try:
        n = int(n_str)
    except ValueError:
        print(f"history: {n_str}: numeric argument required", file=sys.stderr)
        state.last_exit_code = 1
        return 1

    if not (1 <= n <= len(history)):
        print(f"history: {n_str}: position out of range", file=sys.stderr)
        state.last_exit_code = 1
        return 1

    print(f"{n_str:5}{history[n - 1]}")
    state.last_exit_code = 0
    return 0


@builtin_args_check(min_count=1, max_count=1, message="jobs: usage: jobs")
def jobs(state: ShellState, args: list[str]) -> int:
    """List background jobs.

    Usage:
        jobs
    """
    for job in state.jobs.all_jobs():
        bg_str = " &" if job.is_background else ""
        marker = ""

        if job.job_id == state.jobs.current_job_id:
            marker = "+"
        elif job.job_id == state.jobs.previous_job_id:
            marker = "-"
        print(f"[{job.job_id}] {marker} {job.state.name.lower()} {job.command_line}{bg_str}")

    state.last_exit_code = 0
    return 0


@builtin_args_check(min_count=1, max_count=2, message="fg: usage: fg [JOB_ID]")
def fg(state: ShellState, args: list[str]) -> int:
    """Bring a background job to the foreground.

    Usage:
        fg
        fg JOB_ID
    """
    if not getattr(state, "job_control_enabled", False):
        print("fg: no job control in this shell", file=sys.stderr)
        state.last_exit_code = 1
        return 1

    try:
        job_index = -1 if len(args) == 1 else int(args[3])
    except ValueError:
        print(f"fg: {args[3]}: invalid job id", file=sys.stderr)
        state.last_exit_code = 1
        return 1
    job: Job | None = state.jobs.get_job_by_index(job_index)

    if job is None:
        print("fg: no such job", file=sys.stderr)
        state.last_exit_code = 1
        return 1
    try:
        job.is_background = False
        job.state = JobStatus.RUNNING
        exit_code = _bring_to_foreground(state, job)
    except Exception as e:
        print(f"fg: {e}", file=sys.stderr)
        state.last_exit_code = 1
        return 1
    else:
        state.last_exit_code = exit_code
        return 0


def _bring_to_foreground(state: ShellState, job: Job) -> int:
    _give_terminal_to_job(state, job.pgid)

    exit_code = _wait_for_job_foreground(state, job)

    _take_terminal_back(state)

    return exit_code


def _give_terminal_to_job(state: ShellState, pgid: int) -> None:
    # if not getattr(state, "job_control_enabled", False):
    #     return
    # try:
    #     os.tcsetpgrp(sys.stdin.fileno(), pgid)
    # except OSError:
    #     state.job_control_enabled = False
    return


def _wait_for_job_foreground(state: ShellState, job: Job) -> int:
    while True:
        try:
            pid, status = os.waitpid(-job.pgid, 0)
        except ChildProcessError:
            # No child processes
            break

        if pid > 0:
            job.remaining_pids.discard(pid)
            state.jobs.pid_to_job_id.pop(pid, None)

            if not job.remaining_pids:
                # All processes in the job have finished
                state.jobs.remove_job(job.job_id)
                return os.WEXITSTATUS(status) if os.WIFEXITED(status) else 1

    return 1


def _take_terminal_back(state: ShellState) -> None:
    # if not getattr(state, "job_control_enabled", False):
    #     return
    # try:
    #     shell_pgid = os.getpgrp()
    #     os.tcsetpgrp(sys.stdin.fileno(), shell_pgid)
    # except OSError:
    #     state.job_control_enabled = False
    return


@builtin_args_check(min_count=1, max_count=2, message="help: usage: help [command]")
def builtin_help(state: ShellState, args: list[str]) -> int:
    """Show help for builtins.

    Usage:
        help [command]
        With no arguments, lists all builtins with summaries.
    """
    # no arguments: list all builtins with summaries
    if len(args) == 1:
        print("Builtins:")
        for name in sorted(BUILTINS):
            spec = BUILTINS[name]
            # cd        Change the current working directory.
            print(f"  {name:{_max_builtin_name_length + 5}} {spec.summary}")
        state.last_exit_code = 0
        return 0

    # help <command>
    name = args[1]
    spec = BUILTINS.get(name)
    if spec is None:
        print(f"help: no help topic for {name}", file=sys.stderr)
        state.last_exit_code = 1
        return 1

    print(f"{name}:")
    if spec.usage:
        print(f"  {spec.usage}")
    print()
    print(f"  {spec.summary}")
    state.last_exit_code = 0
    return 0


@builtin_args_check(min_count=2, max_count=2, message="which: usage: which NAME")
def which(state: ShellState, args: list[str]) -> int:
    """Show the path to an executable.

    Usage:
        which NAME
    """
    name = args[1]

    if name in BUILTIN_COMMANDS:
        print(f"{name}: shell built-in command")
        state.last_exit_code = 0
        return 0

    path = shutil.which(name)
    if path is None:
        print(f"which: {name}: not found", file=sys.stderr)
        state.last_exit_code = 1
        return 1

    print(path)
    state.last_exit_code = 0
    return 0


for name, func in {
    "cd": builtin_cd,
    "echo": builtin_echo,
    "which": which,
    "alias": builtin_alias,
    "unalias": builtin_unalias,
    "set": builtin_set,
    "get": builtin_get,
    "vars": builtin_vars,
    "export": builtin_export,
    "exit": builtin_exit,
    "themes": get_themes,
    "set_theme": set_theme,
    "get_crt_theme": get_current_theme,
    "history": get_history,
    "jobs": jobs,
    "fg": fg,
    "help": builtin_help,
}.items():
    register_builtin(name, func)

_max_builtin_name_length = max((len(name) for name in BUILTINS), default=0)

BUILTINS_TO_FUNCS: dict[str, Callable[[ShellState, list[str]], int]] = {
    name: spec.func for name, spec in BUILTINS.items()
}
BUILTIN_COMMANDS: frozenset[str] = frozenset(BUILTINS.keys())
