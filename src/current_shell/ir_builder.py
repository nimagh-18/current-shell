from __future__ import annotations

from current_shell.models import (
    Command,
    CommandList,
    CommandListItemNextOp,
    CommandListItemNode,
    Pipeline,
    Redirection,
    RedirectionOp,
)


def build_command(ast) -> Command:
    command = Command()
    for part in ast.parts:
        if part.kind == "word":
            command.add_argv(part.word)
        elif part.kind == "redirect":
            op = RedirectionOp(part.type)
            fd = 0 if op is RedirectionOp.INPUT else 1
            redir = Redirection(
                fd=fd,
                op=op,
                target=part.output.word,
            )
            command.add_redirection(redir)
    return command


def build_pipe_line(ast) -> Pipeline:
    pipe_line = Pipeline()
    for part in ast.parts:
        if part.kind == "pipe":
            continue
        if part.kind == "command":
            pipe_line.add_command(build_command(part))
    return pipe_line


def build_command_list(ast_root) -> CommandList:
    # print("raw_ast:", ast_root)
    command_list = CommandList()

    for node in ast_root:
        if node.kind == "list":
            current_node: CommandListItemNode | None = None

            for part in node.parts:
                if part.kind == "command":
                    current_node = build_command(part)
                    continue
                if part.kind == "pipeline":
                    current_node = build_pipe_line(part)
                    continue
                if part.kind == "operator":
                    if part.op != "&":
                        command_list.add_command(
                            current_node,
                            CommandListItemNextOp(part.op),
                        )
                        current_node = None
                        continue
                    _set_node_to_background(current_node)

            if current_node is not None:
                command_list.add_command(current_node, None)

        elif node.kind == "command":
            command_list.add_command(build_command(node))

        elif node.kind == "pipeline":
            command_list.add_command(build_pipe_line(node))

    return command_list


def _set_node_to_background(node: CommandListItemNode | None) -> None:
    if node is None:
        return
    if isinstance(node, Command):
        node.background = True
        return
    for cmd in node.commands:
        cmd.background = True
