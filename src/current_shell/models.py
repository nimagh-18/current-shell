from dataclasses import dataclass, field
from enum import Enum


class RedirectionOp(Enum):
    WRITE = ">"
    APPEND = ">>"
    INPUT = "<"
    # ERROR = "2>"


class CommandListItemNextOp(Enum):
    SEMI = ";"
    AND = "&&"
    OR = "||"


@dataclass
class Redirection:
    fd: int
    op: RedirectionOp
    target: str


@dataclass
class Command:
    argvs: list[str] = field(default_factory=list[str])
    redirections: list[Redirection] = field(default_factory=list[Redirection])
    assignments: dict[str, str] = field(default_factory=dict[str, str])
    background: bool = False

    def add_argv(self, argv: str) -> None:
        self.argvs.append(argv)

    def add_redirection(self, redirection: Redirection) -> None:
        self.redirections.append(redirection)


@dataclass
class Pipeline:
    commands: list[Command] = field(default_factory=list[Command])

    def add_command(self, cmd: Command) -> None:
        self.commands.append(cmd)


type CommandListItemNode = Pipeline | Command


@dataclass
class CommandListItem:
    node: CommandListItemNode
    next_op: CommandListItemNextOp | None


@dataclass
class CommandList:
    items: list[CommandListItem] = field(default_factory=list[CommandListItem])

    def add_command(self, node: CommandListItemNode, next_op: CommandListItemNextOp | None = None):
        self.items.append(CommandListItem(node=node, next_op=next_op))
