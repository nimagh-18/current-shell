import sys

from bashlex import parser

from current_shell.ai_integration import (
    get_ai_command,
    get_is_ai_prompt,
)
from current_shell.aliases import AliasManager
from current_shell.environment import Environment
from current_shell.executor import execute_command_list
from current_shell.expansion import (
    expand_aliases_in_line,
    expand_dollar,
    expand_history,
)
from current_shell.ir_builder import build_command_list
from current_shell.job_control import init_job_control, reap_background_jobs
from current_shell.raw_prompt_to_ptk import read_command
from current_shell.shell_errors import ExitException
from current_shell.shell_history import FilteredHistory
from current_shell.shell_options import Options
from current_shell.shell_state import ShellState
from current_shell.theme_loader import load_theme

# sys.path.append(str(Path(__file__).parent.parent))
# print(sys.path)


def main():
    is_first_prompt = True
    is_ai_prompt = False
    ai_command: str = ""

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
                ai_command, can_run = get_ai_command(user_cmd, state)

                if not ai_command or not can_run:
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
