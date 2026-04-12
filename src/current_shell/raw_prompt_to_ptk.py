from prompt_toolkit import prompt
from prompt_toolkit.auto_suggest import AutoSuggestFromHistory
from prompt_toolkit.formatted_text import FormattedText
from prompt_toolkit.history import FileHistory
from prompt_toolkit.styles import Style

from current_shell.completion import build_command_completer
from current_shell.shell_state import ShellState

_SEGMENT_STYLE_MAP = {
    "username": "class:prompt.username",
    "hostname": "class:prompt.hostname",
    "cwd": "class:prompt.path",
    "symbol": "class:prompt.symbol.ok",
    "literal": "class:prompt",
}


def make_ptk_prompt(state: ShellState) -> FormattedText:
    state.prompt_renderer.update_state(
        cwd=state.environment.get("PWD"),
        command_number=state.command_number,
    )
    ps1 = state.environment.get("PS1", r"\u@\h:\w\$ ")

    segments = state.prompt_renderer._expand_to_segments(ps1)

    fragments: list[tuple[str, str]] = []
    for seg in segments:
        if not seg.text:
            continue
        style = _SEGMENT_STYLE_MAP.get(seg.kind, "class:prompt")
        fragments.append((style, seg.text))

    return FormattedText(fragments)


def read_command(state: ShellState, style: Style) -> str:
    completer = build_command_completer(state)

    return prompt(
        make_ptk_prompt(state),
        style=style,
        history=state.history_backend,
        auto_suggest=AutoSuggestFromHistory(),
        completer=completer,
    )
