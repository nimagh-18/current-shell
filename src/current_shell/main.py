import errno
import json
import os
import subprocess
import sys
from collections.abc import Callable, Iterable
from contextlib import suppress
from dataclasses import dataclass
from enum import Enum, auto
from pathlib import Path
from typing import Literal

import ollama
import requests
from bashlex import parser
from prompt_toolkit.history import FileHistory
from prompt_toolkit.styles import Style

from current_shell.aliases import AliasManager
from current_shell.environment import Environment
from current_shell.job_manage import JobStatus
from current_shell.models import (
    Command,
    CommandList,
    CommandListItemNextOp,
    CommandListItemNode,
    Pipeline,
    Redirection,
    RedirectionOp,
)
from current_shell.raw_prompt_to_ptk import read_command
from current_shell.shell_errors import ExecutionFailedError, ExitException
from current_shell.shell_io import IOManager, connect_pipe, create_pipe
from current_shell.shell_options import Options
from current_shell.shell_state import ShellState


def load_theme(path: str | Path) -> Style:
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    return Style.from_dict(data)


def render_command_node(node, manager: AliasManager, source_str: str) -> str:
    """Render a CommandNode with alias expansion on the command words,
    while preserving simple redirections that are not part of the alias.
    """
    # Separate words and non-word parts
    word_nodes = [p for p in node.parts if getattr(p, "kind", None) == "word"]
    other_nodes = [p for p in node.parts if getattr(p, "kind", None) != "word"]

    words = [p.word for p in word_nodes]
    expanded_words = manager.expand_tokens(words)

    # Start with expanded words as the base command tokens
    tokens: list[str] = list(expanded_words)

    # Append textual representation of non-word parts from the original source
    for p in other_nodes:
        start, end = p.pos
        tokens.append(source_str[start:end])

    return " ".join(tokens)


def render_ast(node, manager: AliasManager, source_str: str) -> str:
    """Render a bashlex AST node to a string with alias expansion applied.

    Handles: list, pipeline, command, operator, pipe. Other node types
    fall back to their textual representation if possible.
    """
    kind = getattr(node, "kind", None)

    if kind == "command":
        return render_command_node(node, manager, source_str)

    if kind == "list":
        parts_str: list[str] = []
        for part in node.parts:
            pk = getattr(part, "kind", None)
            if pk in {"command", "list", "pipeline"}:
                parts_str.append(render_ast(part, manager, source_str))
            elif pk == "operator":
                parts_str.append(part.op)
            else:
                text = getattr(part, "word", None) or getattr(part, "op", None)
                if text is not None:
                    parts_str.append(text)
        return " ".join(parts_str)

    if kind == "pipeline":
        parts_str: list[str] = []
        for part in node.parts:
            pk = getattr(part, "kind", None)
            if pk in {"command", "list", "pipeline"}:
                parts_str.append(render_ast(part, manager, source_str))
            elif pk == "pipe":
                parts_str.append(part.pipe)
        return " ".join(parts_str)

    text = getattr(node, "word", None) or getattr(node, "op", None)
    return text or ""


def expand_history(state: ShellState, line: str) -> str:
    line_tokens = line.split()
    if not line_tokens or state.history_backend is None:
        return line

    histories = list(state.history_backend.load_history_strings())
    if not histories:
        return line

    for i, token in enumerate(line_tokens):
        if token == "!!":
            line_tokens[i] = histories[-1]
        elif token.startswith("!") and len(token) > 1 and token[1:].isdigit():
            index = int(token[1:])
            # شماره‌گذاری ۱-based مثل خروجی history:
            if not (1 <= index <= len(histories)):
                print(f"history: {token}: event not found", file=sys.stderr)
                state.last_exit_code = 1
                return line
            line_tokens[i] = histories[index - 1]
        else:
            continue

    return " ".join(line_tokens)


def expand_aliases_in_line(manager: AliasManager, line: str) -> str:
    """Parse a line, expand aliases in all CommandNodes, and rebuild a line."""
    ast_list = parser.parse(line)
    rendered_parts: list[str] = []

    for root in ast_list:
        rendered = render_ast(root, manager, line)
        if rendered:
            rendered_parts.append(rendered)

    return "; ".join(rendered_parts)


def expand_dollar(state: ShellState, line: str) -> str:
    result_chars: list[str] = []

    i = 0
    line_len = len(line)
    while i < line_len:
        current_chr = line[i]

        if current_chr != "$":
            result_chars.append(current_chr)
            i += 1
            continue

        # current_chr == '$'
        if i + 1 >= line_len:
            # '$' at end of line keep as-is
            result_chars.append("$")
            i += 1
            continue

        next_chr = line[i + 1]

        if next_chr == "?":
            result_chars.append(str(state.last_exit_code))
            i += 2
            continue

        if next_chr.isalpha() or next_chr == "_":
            j = i + 1

            # read [A-Za-z_][A-Za-z0-9_]*
            while j < line_len and (line[j].isalnum() or line[j] == "_"):
                j += 1

            var_name = line[i + 1 : j]
            value = state.environment.get(var_name, "")
            result_chars.append(value)
            i = j
            continue

        # Other cases : '$' is not starting a known expansion, keep it
        result_chars.append("$")
        i += 1

    return "".join(result_chars)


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


def execute_pipeline(state: ShellState, pipeline: Pipeline) -> int:
    print("Executing pipeline:", pipeline, file=sys.stderr)

    child_pids: list[int] = []

    prev_read_fd: int | None = None  # read end of previous pipe
    n = len(pipeline.commands)

    pgid: int | None = None  # process group id for this pipeline

    for index, cmd in enumerate(pipeline.commands):
        print(f"Pipeline command {index}:", cmd)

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


# def execute(command_list: CommandList):
#     execute_command_list(state, command_list)


def build_command(ast) -> Command:
    command = Command()

    for part in ast.parts:
        if part.kind == "word":
            command.add_argv(part.word)
        elif part.kind == "redirect":
            fd = 0 if part.type == RedirectionOp.INPUT.value else 1

            redir = Redirection(
                fd=fd,
                op=RedirectionOp(part.type),
                target=part.output.word,
            )
            command.add_redirection(redir)
    return command


def build_pipe_line(ast):
    pipe_line = Pipeline()

    for part in ast.parts:
        if part.kind == "pipe":
            continue
        if part.kind == "command":
            pipe_line.add_command(build_command(part))
    return pipe_line


def build_command_list(ast_root) -> CommandList:
    print("raw_ast:", ast_root)
    command_list = CommandList()
    for node in ast_root:
        if node.kind == "list":
            current_node: CommandListItemNode = None

            for part in node.parts:
                if part.kind == "command":
                    current_node = build_command(part)
                    continue
                if part.kind == "pipeline":
                    current_node = build_pipe_line(part)
                    continue
                if part.kind == "operator":
                    if part.op != "&":
                        command_list.add_command(current_node, CommandListItemNextOp(part.op))
                        current_node = None
                        continue
                    set_node_to_background(current_node)
            if current_node is not None:
                command_list.add_command(current_node, None)

        elif node.kind == "command":
            command_list.add_command(build_command(node))

        elif node.kind == "pipeline":
            command_list.add_command(build_pipe_line(node))
    return command_list


def set_node_to_background(node: CommandListItemNode | None) -> None:
    if node is None:
        return
    # For background operator, we can set the background flag on the current node
    if isinstance(node, Command):
        node.background = True
        return
    for cmd in node.commands:
        cmd.background = True


def reap_background_jobs(state: ShellState) -> None:
    while True:
        try:
            pid, status = os.waitpid(-1, os.WNOHANG)
        except OSError as e:
            if e.errno == errno.ECHILD:
                # No child processes
                break
            print(f"waitpid error: {e}", file=sys.stderr)
            break

        if pid == 0:
            # No more finished child processes
            break
        if pid > 0:
            job_id = state.jobs.pid_to_job_id.get(pid)
            if job_id is not None:
                job = state.jobs.get_job(job_id)

                if job is not None:
                    job.remaining_pids.discard(pid)
                    state.jobs.pid_to_job_id.pop(pid, None)

                    if not job.remaining_pids:
                        # All processes in the job have finished
                        print(f"\n[{job.job_id}] Done\t{job.command_line}")
                        state.jobs.remove_job(job.job_id)


def init_job_control(state: ShellState) -> None:
    state.job_control_enabled = False

    # باید روی TTY باشیم
    if not sys.stdin.isatty():
        return

    shell_pgid = os.getpgrp()
    try:
        tty_pgid = os.tcgetpgrp(sys.stdin.fileno())
    except OSError:
        return

    # فقط وقتی خودمون مالک TTY هستیم، job control را روشن کن
    if shell_pgid != tty_pgid:
        return

    state.job_control_enabled = True


@dataclass
class AiCmdFlag:
    verbose: bool = False
    forsed: bool = False


def get_flag_obj(flags: list[str]) -> AiCmdFlag:
    ai_cmd_flags = AiCmdFlag()

    flags_map = {
        "v": "verbose",
        "f": "forsed",
    }

    for flag in flags:
        if flag in flags_map:
            setattr(ai_cmd_flags, flags_map[flag], True)
    return ai_cmd_flags


def get_is_ai_prompt(cmd: str) -> bool:
    return cmd.startswith("ai: ")


def parse_prompt(user_cmd: str, valid_flags: set[str]) -> tuple[str, list[str]]:
    prompt_tokens: list[str] = []
    flags: list[str] = []

    tokens = user_cmd.split()

    for token in tokens:
        if not token.startswith("-") or token == "-":
            prompt_tokens.append(token)
            continue

        flag_chars = token[1:]

        if any(ch not in valid_flags for ch in flag_chars):
            prompt_tokens.append(token)
            continue

        flags.extend(flag_chars)

    return " ".join(prompt_tokens), flags


def get_system_prompt(state: ShellState, verbose_flag: bool) -> str:
    # نقش خیلی روشن و محدود
    system_base_prompt = (
        "You are a command translator, not a chat assistant.\n"
        "Your ONLY job is to translate natural language instructions into a single POSIX-compatible shell command.\n"
        "Always respond with EXACTLY ONE shell command line, and NOTHING ELSE.\n"
        "Do NOT write explanations, comments, headings, markdown, or code in any programming language.\n"
        "Do NOT use backticks or code blocks.\n"
    )

    if verbose_flag:
        system_base_prompt += (
            "Examples:\nInstruction: List all files in the current directory\nShell command: ls\n\n"
            "Instruction: Show the current working directory\n"
            "Shell command: pwd\n\n"
            "Instruction: Create a new directory named 'test'\n"
            "Shell command: mkdir test\n\n"
        )
    # else:
    # در حالت non-verbose مثال اضافه نمی‌کنیم تا prompt کوتاه بماند

    # فقط context ضروری
    system_base_prompt += f"Current working directory (PWD): {state.environment.get('PWD', '')}\n"
    system_base_prompt += f"user last exit code: {state.last_exit_code}\n"
    system_base_prompt += f"user alias list: {state.aliases.to_dict().items()}\n"
    system_base_prompt += f"user environment variables: {state.environment.get_user_difine_vars().items()}\n"

    return system_base_prompt


def get_ai_response(system_prompt: str, instruction: str) -> ollama.ChatResponse:
    model_name = "gemma3-4b-local"

    full_user_instruction = (
        f"Instruction: {instruction}\n"
        "Return ONLY ONE valid shell command line that accomplishes this instruction. "
        "Do not add explanations or any extra text."
    )

    return ollama.chat(
        model=model_name,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": full_user_instruction},
        ],
        stream=False,
    )


bash_cmd_start_tokens = {
    "ls",
    "cd",
    "pwd",
    "echo",
    "cat",
    "head",
    "tail",
    "find",
    "grep",
    "rg",
    "tar",
    "zip",
    "unzip",
    "rm",
    "mv",
    "cp",
    "mkdir",
    "rmdir",
    "ps",
    "pgrep",
    "kill",
    "python",
    "pip",
    "git",
    "code",
    "bash",
    "sh",
    "chmod",
    "chown",
    "du",
    "df",
}


def parse_ai_response(response: str) -> str | None:
    response = response.strip()

    other_lang_tokens = {
        "class",
        "def",
        "import",
        "from",
        "#include",
        "int main",
    }

    if response.startswith(("```bash", "```sh")):
        lines_raw = response.splitlines()
        for line in lines_raw:
            line = line.strip()
            if line == "```":
                break
            if (
                line
                and not line.startswith("#")
                and not line.startswith("//")
                and not line.startswith("/*")
                and line.split()[0] in bash_cmd_start_tokens
            ):
                tokens = line.split()
                if not tokens:
                    continue
                if tokens[0] not in bash_cmd_start_tokens:
                    continue
                if any(tok in other_lang_tokens for tok in tokens):
                    continue

                return line

    else:
        for line in response.splitlines():
            line = line.strip()
            if (
                line
                and not line.startswith("#")
                and not line.startswith("//")
                and not line.startswith("/*")
                and line.split()[0] in bash_cmd_start_tokens
            ):
                tokens = line.split()
                if not tokens:
                    continue
                if tokens[0] not in bash_cmd_start_tokens:
                    continue
                if any(tok in other_lang_tokens for tok in tokens):
                    continue

                return line
    return None


class CommandRisk(Enum):
    SAFE = auto()
    DANGEROUS = auto()
    UNKNOWN = auto()


def check_command_safety(cmd: str) -> CommandRisk:
    cmd = cmd.strip()

    if not cmd:
        return CommandRisk.UNKNOWN

    tokens = cmd.split()

    if not tokens:
        return CommandRisk.UNKNOWN

    must_be_check: list[str] = []

    first = tokens[0].split(".")[0]

    must_be_check.append(first)
    if first == "sudo":
        must_be_check.append(tokens[1].split(".")[0])

    if ":(){ :|:& };:" in cmd:
        return CommandRisk.DANGEROUS
    if "rm -rf" in cmd:
        return CommandRisk.DANGEROUS

    for token in must_be_check:
        if token in {"mkfs", "fdisk", "parted", "cryptsetup", "lvremove", "vgremove"}:
            return CommandRisk.DANGEROUS
        if token == "dd" and "of=/dev/" in cmd:
            return CommandRisk.DANGEROUS
        if token in bash_cmd_start_tokens:
            return CommandRisk.SAFE
    return CommandRisk.UNKNOWN


class FilteredHistory(FileHistory):
    def __init__(
        self,
        filename: str,
        filter_func: Callable[[str], bool] | None = None,
    ) -> None:
        super().__init__(filename)
        self.filter_func: Callable[[str], bool] | Callable[..., bool] = filter_func or self.default_filter
        self._last_entry: str | None = None

    def default_filter(self, entry: str) -> bool:
        tokens = entry.split()
        if not tokens:
            return False
        if any("!!" in token or (token.startswith("!") and token[1:].isdigit()) for token in tokens):
            return False
        return entry != self._last_entry

    def load_history_strings(self) -> Iterable[str]:
        all_entries = super().load_history_strings()
        return reversed(list(all_entries))

    def store_string(self, string: str) -> None:
        if self.filter_func(string):
            super().store_string(string)
            self._last_entry = string


def main():
    is_first_prompt = True
    is_ai_prompt = False
    verbose_ai = False

    state = ShellState(Environment(), Options(), AliasManager(), ".history")
    state.history_backend = FilteredHistory(str(state.history_path))
    init_job_control(state)
    print(f"job_control_enabled = {state.job_control_enabled}", file=sys.stderr)

    while True:
        try:
            reap_background_jobs(state)

            if is_first_prompt:
                is_first_prompt = False
            else:
                print()

            style = load_theme(state.current_theme)
            user_cmd = read_command(state, style).strip()

            is_ai_prompt = get_is_ai_prompt(user_cmd)

            if is_ai_prompt:
                user_cmd_no_prefix = user_cmd[len("ai: "):]
                user_prompt, flags = parse_prompt(user_cmd_no_prefix, {"v", "f"})
                ai_flages = get_flag_obj(flags)
                system_prompt = get_system_prompt(state, ai_flages.verbose)
                print(f"System prompt: {system_prompt}")
                print(f"Instruction: {user_prompt}")

                print("DEBUG: calling run_local_ai...", file=sys.stderr)
                ai_response = get_ai_response(system_prompt, user_prompt)
                ai_response = ai_response["message"]["content"]
                ai_command = parse_ai_response(ai_response)

                if ai_command is None:
                    print("Ai can't generate output!")
                    continue

                command_risk = check_command_safety(ai_command)

                if command_risk == CommandRisk.DANGEROUS:
                    print("Dangerous command -f is disabled!")
                    ai_flages.forsed = False

                if not ai_flages.forsed:
                    user_input = input(f"Run this command {ai_command!r}? [y/N]").lower()

                    if user_input not in {"y", "yes", "no", "n", ""}:
                        print("Invalid input!")
                        continue

                    if not user_input or user_input[0].lower() == "n":
                        print("Canceled!")
                        continue

        except KeyboardInterrupt:
            print()
            continue
        except EOFError:
            print("\nexit")
            break

        if not user_cmd:
            continue

        user_cmd = user_cmd if not is_ai_prompt else ai_command

        try:
            expanded_line = expand_history(state, user_cmd)
            expanded_line = expand_aliases_in_line(state.aliases, expanded_line)
            expanded_line = expand_dollar(state, expanded_line)

            # فاز ۲: parse دوباره و تحویل به executor
            new_ast = parser.parse(expanded_line)
        except Exception as e:
            print(e, file=sys.stderr)
        else:
            try:
                execute_command_list(state, build_command_list(new_ast))
            except KeyboardInterrupt:
                continue
            except ExitException as e:
                state.last_exit_code = e.exit_code
                print("exit")
                break


if __name__ == "__main__":
    main()
