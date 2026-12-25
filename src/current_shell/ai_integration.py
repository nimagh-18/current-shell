import sys
from dataclasses import dataclass
from enum import Enum, auto

import ollama

from current_shell.shell_state import ShellState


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
        for line in lines_raw[1:]:
            line = line.strip()
            if line == "```":
                break
            if (
                line
                and not line.startswith("#")
                and not line.startswith("//")
                and not line.startswith("/*")
                and not line.startswith("```")
                # and line.split()[0] in bash_cmd_start_tokens
            ):
                tokens = line.split()
                if not tokens:
                    continue
                # if tokens[0] not in bash_cmd_start_tokens:
                #     continue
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
                and not line.startswith("```")
                # and line.split()[0] in bash_cmd_start_tokens
            ):
                tokens = line.split()
                if not tokens:
                    continue
                # if tokens[0] not in bash_cmd_start_tokens:
                #     continue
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
    tokens = cmd.split()

    if not cmd or not tokens:
        return CommandRisk.UNKNOWN

    must_be_check: list[str] = []

    first = tokens[0].split(".")[0]

    must_be_check.append(first)
    if first == "sudo":
        must_be_check.append(tokens[1].split(".")[0])

    if ":(){ :|:& };:" in cmd or "rm -rf" in cmd:
        return CommandRisk.DANGEROUS

    for token in must_be_check:
        if token in {"mkfs", "fdisk", "parted", "cryptsetup", "lvremove", "vgremove"}:
            return CommandRisk.DANGEROUS
        if token == "dd" and "of=/dev/" in cmd:
            return CommandRisk.DANGEROUS
        if token in bash_cmd_start_tokens:
            return CommandRisk.SAFE
    return CommandRisk.UNKNOWN


def get_ai_command(user_cmd: str, state: ShellState) -> tuple[str, bool]:
    user_cmd_no_prefix = user_cmd[len("ai: ") :]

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
        return "", False

    command_risk = check_command_safety(ai_command)

    if command_risk == CommandRisk.DANGEROUS:
        print("Dangerous command -f is disabled!")
        ai_flages.forsed = False

    if not ai_flages.forsed:
        user_input = input(f"Run this command {ai_command!r}? [y/N] ").lower()

        if user_input not in {"y", "yes", "no", "n", ""}:
            print("Invalid input!")
            return ai_command, False

        if not user_input or user_input[0].lower() == "n":
            print("Canceled!")
            return ai_command, False

    return ai_command, True
