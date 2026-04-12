from dataclasses import dataclass
from enum import Enum


class RedirectionOp(Enum):
    WRITE = ">"
    APPEND = ">>"
    INPUT = "<"
    ERROR = "2>"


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
    argvs: list[str] | None = None
    redirections: list[Redirection] | None = None
    assignments: dict[str, str] | None = None
    background: bool = False

    def __post_init__(self):
        if self.argvs is None:
            self.argvs = []
        if self.redirections is None:
            self.redirections = []
        if self.assignments is None:
            self.assignments = {}

    def add_argv(self, argv: str) -> None:
        self.argvs.append(argv)

    def add_redirection(self, redirection: Redirection) -> None:
        self.redirections.append(redirection)


@dataclass
class Pipeline:
    commands: list[Command] | None = None

    def __post_init__(self):
        if self.commands is None:
            self.commands = []

    def add_command(self, cmd: Command) -> None:
        self.commands.append(cmd)


type CommandListItemNode = Pipeline | Command


@dataclass
class CommandListItem:
    node: CommandListItemNode
    next_op: CommandListItemNextOp | None


@dataclass
class CommandList:
    items: list[CommandListItem] | None = None

    def __post_init__(self):
        if self.items is None:
            self.items = []

    def add_command(self, node: CommandListItemNode, next_op: CommandListItemNextOp | None = None):
        self.items.append(CommandListItem(node=node, next_op=next_op))
