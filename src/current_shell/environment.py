"""Environment variable management module for myshell.

This module handles shell variables and environment variables,
including local variables, exported variables, and readonly variables.
"""

import os

from current_shell.name_validation import is_valid_name
from current_shell.shell_errors import ReadonlyVariableError


class Environment:  # noqa: PLR0904
    """Manages shell variables and environment variables.

    Variables can be:
    - Local: only available in current shell
    - Exported: available to child processes
    - Readonly: cannot be modified or unset
    Attributes:
        _variables: Dictionary storing all variables (name -> value)
        _exported: Set of exported variable names
        _readonly: Set of readonly variable names
    """

    def __init__(self, inherit_env: bool = True) -> None:
        """Initialize the environment.

        Args:
            inherit_env: If True, inherit variables from os.environ
        """
        self._variables: dict[str, str] = {}
        self._system_exported: set[str] = set()
        self._readonly: set[str] = set()

        if inherit_env:
            # Inherit from parent environment
            for name, value in os.environ.items():
                self._variables[name] = value
                self._system_exported.add(name)

        self._exported: set[str] = set() | self._system_exported

    # ========================================================================
    # Basic Operations
    # ========================================================================

    def get(self, name: str, default: str = "") -> str:
        """Get value of a variable.

        Args:
            name: Variable name
            default: Default value if variable doesn't exist

        Returns:
            Variable value or default if not found
        """
        if name in self._variables:
            return self._variables[name]
        # Fall back to os.environ for variables written directly by builtins
        # (e.g. export_builtin sets os.environ without going through Environment).
        env_val = os.environ.get(name)
        if env_val is not None:
            # Absorb into our internal dict so future lookups are fast.
            self._variables[name] = env_val
            self._exported.add(name)
            return env_val
        return default

    def set(self, name: str, value: str) -> None:
        """Set a variable value.

        Args:
            name: Variable name (must be valid identifier)
            value: Variable value (always stored as string)

        Raises:
            ValueError: If name is invalid
            ReadonlyVariableError: If variable is readonly
        """
        if not is_valid_name(name):
            raise ValueError(f"Invalid variable name: {name!r}")

        if self.is_readonly(name):
            raise ReadonlyVariableError(name)

        self._variables[name] = value

    def delete(self, name: str) -> None:
        """Delete a variable.

        Args:
            name: Variable name

        Raises:
            ReadonlyVariableError: If variable is readonly
        """
        if self.is_readonly(name):
            raise ReadonlyVariableError(name)

        # Silently ignore if variable doesn't exist (bash behavior)
        self._variables.pop(name, None)
        self._exported.discard(name)

    def exists(self, name: str) -> bool:
        """Check if a variable exists.

        Args:
            name: Variable name

        Returns:
            True if variable exists, False otherwise
        """
        return name in self._variables or name in os.environ

    # ========================================================================
    # Export Operations
    # ========================================================================

    def export(self, name: str, value: str | None = None) -> None:
        """Export a variable (make it available to child processes).

        If value is provided, sets the variable first.
        If variable doesn't exist and no value provided, does nothing.

        Args:
            name: Variable name
            value: Optional value to set before exporting

        Raises:
            ValueError: If name is invalid
            ReadonlyVariableError: If variable is readonly
        """
        if value is not None:
            self.set(name, value)
        elif not self.exists(name):
            # Variable doesn't exist and no value provided
            return

        self._exported.add(name)

    def unexport(self, name: str) -> None:
        """Unexport a variable (make it local only).

        Variable still exists but won't be passed to child processes.

        Args:
            name: Variable name
        """
        self._exported.discard(name)

    def is_exported(self, name: str) -> bool:
        """Check if a variable is exported.

        Args:
            name: Variable name

        Returns:
            True if variable is exported, False otherwise
        """
        return name in self._exported

    def get_exported(self) -> dict[str, str]:
        """Get all exported variables as a dictionary.

        Used for passing environment to child processes.

        Returns:
            Dictionary of exported variables (copy, not reference)
        """
        return {k: self._variables[k] for k in self._exported if k in self._variables}

    # ========================================================================
    # Readonly Operations
    # ========================================================================

    def mark_readonly(self, name: str) -> None:
        """Mark a variable as readonly.

        Readonly variables cannot be modified or unset.

        Args:
            name: Variable name
        """
        self._readonly.add(name)

    def is_readonly(self, name: str) -> bool:
        """Check if a variable is readonly.

        Args:
            name: Variable name

        Returns:
            True if variable is readonly, False otherwise
        """
        return name in self._readonly

    # ========================================================================
    # Bulk Operations
    # ========================================================================

    def update(self, variables: dict[str, str], export: bool = False) -> None:
        """Update multiple variables at once.

        Args:
            variables: Dictionary of name -> value pairs
            export: If True, export all updated variables

        Raises:
            ValueError: If any name is invalid
            ReadonlyVariableError: If any variable is readonly
        """
        update_method = self.export if export else self.set

        for var_name, var_value in variables.items():
            update_method(var_name, var_value)

    def get_all(self) -> dict[str, str]:
        """Get all variables (both local and exported).

        Returns:
            Dictionary of all variables (copy, not reference)
        """
        return self._variables.copy()

    def get_user_difine_vars(self, is_exports: bool = False) -> dict[str, str]:
        all_vars = self.get_all()
        vars: dict[str, str] = {}
        for key, value in all_vars.items():
            if key in self._system_exported:
                continue
            if not is_exports and key in self._exported:
                continue
            vars[key] = value

        return vars

    def clear(self, keep_exported: bool = True) -> None:
        """Clear all variables.

        Args:
            keep_exported: If True, keep exported variables
        """
        if keep_exported:
            keep_vars = self._exported | self._readonly
            self._variables = {k: self._variables[k] for k in keep_vars if k in self._variables}
        else:
            # Keep readonly variables even when clearing all
            self._variables = {key: self._variables[key] for key in self._readonly}
            self._exported &= self._readonly

    # ========================================================================
    # Validation
    # ========================================================================

    # ========================================================================
    # Special Methods
    # ========================================================================

    def __contains__(self, name: str) -> bool:
        """Check if variable exists (supports 'in' operator)."""
        return self.exists(name)

    def __getitem__(self, name: str) -> str:
        """Get variable value (supports [] operator)."""
        return self.get(name)

    def __setitem__(self, name: str, value: str) -> None:
        """Set variable value (supports [] operator)."""
        self.set(name, value)

    def __delitem__(self, name: str) -> None:
        """Delete variable (supports del operator)."""
        self.delete(name)

    def __len__(self) -> int:
        """Get number of variables."""
        return len(self._variables)

    def __repr__(self) -> str:
        """String representation for debugging."""
        return (
            f"Environment(vars={len(self._variables)}, exported={len(self._exported)}, readonly={len(self._readonly)})"
        )
