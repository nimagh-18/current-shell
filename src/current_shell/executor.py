from __future__ import annotations

import os
import sys
from typing import TYPE_CHECKING, Literal

from current_shell.models import Command, CommandList, CommandListItemNextOp, Pipeline, Redirection
from current_shell.shell_errors import ExecutionFailedError, ExitException
from current_shell.shell_io import IOManager, connect_pipe, create_pipe

if TYPE_CHECKING:
    from current_shell.shell_state import ShellState


def execute_command_list(state: ShellState, clist: CommandList) -> int:
    skip_item = False

    for item in clist.items:
        node = item.node
        op = item.next_op

        if skip_item:
            skip_item = False
            continue

        if isinstance(node, Pipeline):
            status = execute_pipeline(state, node)
            state.last_exit_code = status
        elif isinstance(node, Command):
            status = execute_command(state, node)
            state.last_exit_code = status
        else:
            raise ExecutionFailedError(f"{item} is not pipeline or command")

        if (op == CommandListItemNextOp.AND and status != 0) or (op == CommandListItemNextOp.OR and status == 0):
            skip_item = True

    return state.last_exit_code


def execute_pipeline(state: ShellState, pipeline: Pipeline) -> int:
    # print("Executing pipeline:", pipeline, file=sys.stderr)

    child_pids: list[int] = []

    prev_read_fd: int | None = None  # read end of previous pipe
    n = len(pipeline.commands)

    pgid: int | None = None  # process group id for this pipeline

    for index, cmd in enumerate(pipeline.commands):
        # print(f"Pipeline command {index}:", cmd)

        state.increment_command_number()

        is_last = index == n - 1

        # For all but the last command, create a new pipe
        if not is_last:
            r, w = create_pipe()
        else:
            r, w = None, None

        pid = os.fork()
        if pid == 0:
            # --- child process ---

            # If this command has input from a previous pipe
            if prev_read_fd is not None:
                # Connect stdin to prev_read_fd
                # write_fd is only for closing, we can pass the same fd
                connect_pipe(prev_read_fd, prev_read_fd, mode="read")
                # After this, prev_read_fd is not usable in this child

            # If this command has output to the next pipe
            if not is_last and r is not None and w is not None:
                # Connect stdout to the write end of the new pipe
                connect_pipe(r, w, mode="write")
                # After this, r and w are not usable in this child

            # Now stdin/stdout are set, execute the command
            status = execute_command(state, cmd, True)

            # If execute_command returns instead of exec-ing, exit explicitly
            os._exit(status)

        else:
            # --- parent process ---
            child_pids.append(pid)

            if pgid is None:
                pgid = pid  # first child becomes the group leader
            os.setpgid(pid, pgid)

            # In parent, the write end of the new pipe is not needed
            if not is_last and w is not None:
                os.close(w)

            # The previous read end is no longer needed in parent
            if prev_read_fd is not None:
                os.close(prev_read_fd)

            # Keep the current read end for the next command (if there is one)
            prev_read_fd = r if not is_last and r is not None else None

    if pipeline.commands[0].background:
        state.jobs.add_job(
            pgid if pgid is not None else child_pids[0],
            child_pids,
            pipeline.commands[0].background,
            " | ".join(" ".join(cmd.argvs) for cmd in pipeline.commands),
        )
        return 0

    # Parent waits for all children and returns the status of the last one
    status = 0
    for pid in child_pids:
        _, st = os.waitpid(pid, 0)
        status = os.WEXITSTATUS(st)

    return status


def execute_builtin_command(state: ShellState, cmd: Command) -> int:
    program = cmd.argvs[0]
    args = cmd.argvs

    func = state.builtins.get(program)
    if func is None:
        print(f"{program}: command not found", file=sys.stderr)
        return 127
    try:
        return func(state, args)
    except ExitException:
        raise
    except Exception as e:
        print(f"{program}: {e}", file=sys.stderr)
        return 1


def execute_command(state: ShellState, cmd: Command, is_in_child: bool = False) -> int:
    if not cmd.argvs:
        return 0
    state.increment_command_number()
    if cmd.argvs[0] in state.builtins and not is_in_child:
        return execute_builtin_command(state, cmd)

    return execute_process(state, cmd, is_in_child)


def execute_process(state: ShellState, cmd: Command, is_in_child: bool = False) -> int:
    program = cmd.argvs[0]
    args = cmd.argvs
    io_manager = IOManager()

    if is_in_child:
        try:
            redirect_fds(cmd.redirections, io_manager)
            os.execvpe(program, args, state.environment.get_all())
        except OSError as e:
            print(f"{program}: {e}", file=sys.stderr)
            os._exit(127)
    else:
        pid = os.fork()
        if pid == 0:
            try:
                redirect_fds(cmd.redirections, io_manager)
                os.execvpe(program, args, state.environment.get_all())
            except FileNotFoundError:
                print(f"{program}: command not found")
                os._exit(127)
            except OSError as e:
                print(f"{program}: {e}", file=sys.stderr)
                os._exit(127)
        else:
            if cmd.background:
                os.setpgid(pid, pid)
                state.jobs.add_job(pid, [pid], True, " ".join(cmd.argvs))
                last_job = state.jobs.get_last_job()
                print(f"[{last_job.job_id}] {pid}")
                return 0

            _, status = os.waitpid(pid, 0)
            return os.WEXITSTATUS(status)


def redirect_fds(redirections: list[Redirection], io_manager: IOManager) -> None:
    if not redirections:
        return

    mode_map: dict[str, Literal["r", "w", "a"]] = {
        "<": "r",
        ">": "w",
        ">>": "a",
    }

    for redirect in redirections:
        print("r:", redirect, file=sys.stderr)

        from_fd = redirect.fd

        io_manager.redirect_fd(
            from_fd=from_fd,
            to_target=redirect.target,
            mode=mode_map[redirect.op.value],
        )
