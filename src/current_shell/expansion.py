from __future__ import annotations

import sys
from typing import TYPE_CHECKING

from bashlex import parser

if TYPE_CHECKING:
    from current_shell.aliases import AliasManager
    from current_shell.shell_state import ShellState


def _render_command_node(node, manager: AliasManager, source_str: str) -> str:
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


def _render_ast(node, manager: AliasManager, source_str: str) -> str:
    """Render a bashlex AST node to a string with alias expansion applied.

    Handles: list, pipeline, command, operator, pipe. Other node types
    fall back to their textual representation if possible.
    """
    kind = getattr(node, "kind", None)

    if kind == "command":
        return _render_command_node(node, manager, source_str)

    if kind == "list":
        parts_str: list[str] = []
        for part in node.parts:
            pk = getattr(part, "kind", None)
            if pk in {"command", "list", "pipeline"}:
                parts_str.append(_render_ast(part, manager, source_str))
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
                parts_str.append(_render_ast(part, manager, source_str))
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
        rendered = _render_ast(root, manager, line)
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
