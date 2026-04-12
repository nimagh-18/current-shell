"""Error handling module for myshell.

This module defines all exception classes used throughout the shell,
including execution errors, parse errors, control flow exceptions,
and signal-related exceptions.

All shell-specific exceptions inherit from ShellError base class,
which provides exit code management and context information.
"""


class ShellError(Exception):
    """Base exception class for all shell-related errors.

    Attributes:
        exit_code: Shell exit code (default: 1)
        message: Human-readable error message
        file_name: Script file where error occurred
        line_number: Line number where error occurred
        command: Command that caused the error
        token: Specific token that caused the error (for parse errors)
    """

    def __init__(
        self,
        message: str,
        exit_code: int = 1,
        *,
        file_name: str | None = None,
        line_number: int | None = None,
        command: str | None = None,
        token: str | None = None,
    ) -> None:
        self.exit_code = exit_code
        self.message = message
        self.file_name = file_name
        self.line_number = line_number
        self.command = command
        self.token = token
        super().__init__(message)

    def __str__(self) -> str:
        """Format error message similar to bash style."""
        parts = ["myshell"]

        if self.file_name:
            parts.append(f"{self.file_name}")

        if self.line_number:
            parts.append(f"line {self.line_number}")

        parts.append(self.message)

        return ": ".join(parts)


# ============================================================================
# Parse/Syntax Errors
# ============================================================================


class ParseError(ShellError):
    """Base class for parsing and syntax errors."""

    def __init__(
        self,
        message: str,
        *,
        file_name: str | None = None,
        line_number: int | None = None,
        token: str | None = None,
    ) -> None:
        super().__init__(
            message,
            exit_code=2,
            file_name=file_name,
            line_number=line_number,
            token=token,
        )


class ShellSyntaxError(ParseError):
    """Raised when shell syntax is invalid."""


class UnexpectedTokenError(ParseError):
    """Raised when an unexpected token is encountered."""


# ============================================================================
# Execution Errors
# ============================================================================


class ExecutionError(ShellError):
    """Base class for command execution errors."""


class CommandNotFoundError(ExecutionError):
    """Raised when a command cannot be found in PATH."""

    def __init__(
        self,
        command: str,
        *,
        file_name: str | None = None,
        line_number: int | None = None,
    ) -> None:
        super().__init__(
            f"command not found: {command}",
            exit_code=127,
            file_name=file_name,
            line_number=line_number,
            command=command,
        )


class PermissionDeniedError(ExecutionError):
    """Raised when permission is denied to execute a command."""

    def __init__(
        self,
        command: str,
        *,
        file_name: str | None = None,
        line_number: int | None = None,
    ) -> None:
        super().__init__(
            f"permission denied: {command}",
            exit_code=126,
            file_name=file_name,
            line_number=line_number,
            command=command,
        )


class ExecutionFailedError(ExecutionError):
    """Raised when command execution fails."""

    def __init__(
        self,
        message: str,
        exit_code: int = 1,
        *,
        command: str | None = None,
        file_name: str | None = None,
        line_number: int | None = None,
    ) -> None:
        super().__init__(
            message,
            exit_code=exit_code,
            file_name=file_name,
            line_number=line_number,
            command=command,
        )


# ============================================================================
# Expansion Errors
# ============================================================================


class ExpansionError(ShellError):
    """Base class for expansion-related errors."""


class UndefinedVariableError(ExpansionError):
    """Raised when accessing undefined variable in strict mode (set -u)."""

    def __init__(
        self,
        variable: str,
        *,
        file_name: str | None = None,
        line_number: int | None = None,
    ) -> None:
        super().__init__(
            f"{variable}: unbound variable",
            exit_code=1,
            file_name=file_name,
            line_number=line_number,
        )


class ReadonlyVariableError(ExpansionError):
    """Raised when attempting to modify a readonly variable."""

    def __init__(
        self,
        variable: str,
        *,
        file_name: str | None = None,
        line_number: int | None = None,
    ) -> None:
        super().__init__(
            f"{variable}: readonly variable",
            exit_code=1,
            file_name=file_name,
            line_number=line_number,
        )


class ShellArithmeticError(ExpansionError):
    """Raised when arithmetic expansion fails."""

    def __init__(
        self,
        message: str,
        *,
        file_name: str | None = None,
        line_number: int | None = None,
    ) -> None:
        super().__init__(
            f"arithmetic error: {message}",
            exit_code=1,
            file_name=file_name,
            line_number=line_number,
        )


# ============================================================================
# Alias Errors
# ============================================================================


class AliasError(ExpansionError):
    """Base class for alias-related errors.

    Inherits from ExpansionError since alias expansion is part of
    the shell's expansion phase (like variable and command substitution).
    """


class AliasNotFoundError(AliasError):
    """Raised when an operation targets an alias that does not exist.

    Attributes:
        alias_name: The alias name that was not found.

    Example:
        raise AliasNotFoundError("ll")
        # -> myshell: alias 'll' not found
    """

    def __init__(
        self,
        alias_name: str,
        *,
        file_name: str | None = None,
        line_number: int | None = None,
    ) -> None:
        self.alias_name = alias_name
        super().__init__(
            f"alias '{alias_name}' not found",
            file_name=file_name,
            line_number=line_number,
        )


class AliasExpansionLoopError(AliasError):
    """Raised when recursive alias expansion detects an infinite loop.

    This happens when an alias directly or indirectly refers back
    to itself, forming a cycle.

    Attributes:
        cycle: The chain of alias names forming the cycle.

    Example:
        alias ls='ls --color'  # ls -> ls -> ls -> ...
        raise AliasExpansionLoopError(["ls", "ls"])
        # -> myshell: alias expansion loop detected: ls -> ls
    """

    def __init__(
        self,
        cycle: list[str],
        *,
        file_name: str | None = None,
        line_number: int | None = None,
    ) -> None:
        self.cycle = cycle
        cycle_str = " -> ".join(cycle)
        super().__init__(
            f"alias expansion loop detected: {cycle_str}",
            file_name=file_name,
            line_number=line_number,
        )


class AliasInvalidNameError(AliasError):
    """Raised when the given alias name contains invalid characters.

    A valid alias name must:
        - Start with a letter or underscore
        - Contain only letters, digits, underscores, or hyphens
        - Not be empty

    Attributes:
        alias_name: The invalid name that was rejected.

    Example:
        raise AliasInvalidNameError("123abc")
        # -> myshell: '123abc': invalid alias name
    """

    def __init__(
        self,
        alias_name: str,
        *,
        file_name: str | None = None,
        line_number: int | None = None,
    ) -> None:
        self.alias_name = alias_name
        super().__init__(
            f"'{alias_name}': invalid alias name",
            file_name=file_name,
            line_number=line_number,
        )


class AliasImportError(AliasError):
    """Raised when importing aliases from external source fails.

    This can happen when:
        - Shell command execution fails
        - Parsing shell output fails
        - Invalid alias format detected in file

    Example:
        raise AliasImportError("failed to parse alias file: invalid syntax")
        # -> myshell: failed to parse alias file: invalid syntax
    """

    def __init__(
        self,
        message: str,
        *,
        file_name: str | None = None,
        line_number: int | None = None,
    ) -> None:
        super().__init__(
            message,
            file_name=file_name,
            line_number=line_number,
        )


# ============================================================================
# Function Errors
# ============================================================================


class FunctionError(ShellError):
    """Base class for shell function-related errors.

    Inherits from ShellError since function errors are runtime/execution
    level errors that can affect shell exit code and error reporting.
    """


class FunctionInvalidNameError(FunctionError):
    """Raised when a function name contains invalid characters or format.

    A valid function name must:
        - Start with a letter or underscore
        - Contain only letters, digits, or underscores
        - Not be empty
        - Not be a reserved keyword

    Attributes:
        function_name: The invalid name that was rejected.

    Example:
        raise FunctionInvalidNameError("123bad")
        # -> myshell: '123bad': invalid function name
    """

    def __init__(
        self,
        function_name: str,
        *,
        file_name: str | None = None,
        line_number: int | None = None,
    ) -> None:
        self.function_name = function_name
        super().__init__(
            f"'{function_name}': invalid function name",
            exit_code=1,
            file_name=file_name,
            line_number=line_number,
        )


class FunctionNotFoundError(FunctionError):
    """Raised when an operation targets a function that does not exist.

    This is raised in contexts where the function *must* exist,
    such as make_readonly() or prepare_execution_context().
    Note: For simple lookup, get() returns None instead of raising.

    Attributes:
        function_name: The function name that was not found.

    Example:
        raise FunctionNotFoundError("my_func")
        # -> myshell: 'my_func': function not found
    """

    def __init__(
        self,
        function_name: str,
        *,
        file_name: str | None = None,
        line_number: int | None = None,
    ) -> None:
        self.function_name = function_name
        super().__init__(
            f"'{function_name}': function not found",
            exit_code=1,
            file_name=file_name,
            line_number=line_number,
        )


class ReadonlyFunctionError(FunctionError):
    """Raised when attempting to redefine or unset a readonly function.

    Unlike ReadonlyVariableError (which targets variables),
    this specifically targets function-level readonly restrictions.
    Readonly functions cannot be redefined via define() or
    removed via unset().

    Attributes:
        function_name: The readonly function name that was targeted.

    Example:
        raise ReadonlyFunctionError("my_func")
        # -> myshell: 'my_func': readonly function
    """

    def __init__(
        self,
        function_name: str,
        *,
        file_name: str | None = None,
        line_number: int | None = None,
    ) -> None:
        self.function_name = function_name
        super().__init__(
            f"'{function_name}': readonly function",
            exit_code=1,
            file_name=file_name,
            line_number=line_number,
        )


# ============================================================================
# Redirection Errors
# ============================================================================


class RedirectionError(ShellError):
    """Base class for I/O redirection errors."""


class ShellFileNotFoundError(RedirectionError):
    """Raised when a file for redirection is not found."""

    def __init__(
        self,
        filename: str,
        *,
        file_name: str | None = None,
        line_number: int | None = None,
    ) -> None:
        super().__init__(
            f"{filename}: No such file or directory",
            exit_code=1,
            file_name=file_name,
            line_number=line_number,
        )


class InvalidFileDescriptorError(RedirectionError):
    """Raised when file descriptor is invalid."""

    def __init__(
        self,
        fd: int,
        *,
        file_name: str | None = None,
        line_number: int | None = None,
    ) -> None:
        super().__init__(
            f"{fd}: Bad file descriptor",
            exit_code=1,
            file_name=file_name,
            line_number=line_number,
        )


# ============================================================================
# Control Flow Exceptions (not errors!)
# ============================================================================


class ControlFlowException(Exception):
    """Base class for control flow mechanisms.

    These are not errors but normal control flow operations.
    They should NOT inherit from ShellError.
    """

    def __init__(self, exit_code: int = 0) -> None:
        self.exit_code = exit_code
        super().__init__()


class ExitException(ControlFlowException):
    """Raised by 'exit' builtin to terminate the shell."""


class ReturnException(ControlFlowException):
    """Raised by 'return' builtin to exit from a function."""


class BreakException(ControlFlowException):
    """Raised by 'break' builtin to exit from a loop."""

    def __init__(self, levels: int = 1) -> None:
        self.levels = levels
        super().__init__(exit_code=0)


class ContinueException(ControlFlowException):
    """Raised by 'continue' builtin to skip to next loop iteration."""

    def __init__(self, levels: int = 1) -> None:
        self.levels = levels
        super().__init__(exit_code=0)


# ============================================================================
# Signal-Related Exceptions
# ============================================================================


class SignalError(ShellError):
    """Raised when a signal operation fails.

    This covers:
        - Attempting to register a handler for an uncatchable signal.
        - Calling signal-related functions from a non-main thread.
        - Invalid signal numbers or names.

    Example:
        raise SignalError("Cannot register SIGKILL handler")
        # -> myshell: Cannot register SIGKILL handler
    """

    def __init__(
        self,
        message: str,
        *,
        file_name: str | None = None,
        line_number: int | None = None,
    ) -> None:
        super().__init__(
            message,
            exit_code=1,
            file_name=file_name,
            line_number=line_number,
        )


class SignalException(Exception):
    """Base class for signal-related exceptions."""

    def __init__(self, signal_number: int) -> None:
        self.signal_number = signal_number
        self.exit_code = 128 + signal_number
        super().__init__(f"Received signal {signal_number}")


class InterruptException(SignalException):
    """Raised when SIGINT (Ctrl+C) is received."""

    def __init__(self) -> None:
        super().__init__(signal_number=2)  # SIGINT = 2


# ============================================================================
# Builtin Command Errors
# ============================================================================


class BuiltinError(ShellError):
    """Base class for builtin command errors."""

    def __init__(
        self,
        message: str,
        *,
        command: str | None = None,
        file_name: str | None = None,
        line_number: int | None = None,
    ) -> None:
        super().__init__(
            message,
            exit_code=2,
            file_name=file_name,
            line_number=line_number,
            command=command,
        )


class InvalidArgumentError(BuiltinError):
    """Raised when builtin receives invalid arguments."""


class InvalidOptionError(BuiltinError):
    """Raised when builtin receives invalid option."""

    def __init__(
        self,
        option: str,
        command: str,
        *,
        file_name: str | None = None,
        line_number: int | None = None,
    ) -> None:
        super().__init__(
            f"{command}: {option}: invalid option",
            command=command,
            file_name=file_name,
            line_number=line_number,
        )


# ============================================================================
# Helper Functions
# ============================================================================


def is_fatal(error: ShellError) -> bool:
    """Determine if an error should terminate the shell.

    Args:
        error: The error to check

    Returns:
        True if error is fatal, False otherwise
    """
    # Parse errors are usually fatal in non-interactive mode
    return isinstance(error, ParseError)
