import re

# Valid variable name pattern: must start with letter or underscore
_VALID_NAME_PATTERN = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]*$")


def is_valid_name(name: str) -> bool:
    """Check if a variable name is valid.

    Valid names must:
    - Start with letter or underscore
    - Contain only letters, digits, and underscores

    Args:
        name: Variable name to validate

    Returns:
        True if name is valid, False otherwise
    """
    return bool(re.match(_VALID_NAME_PATTERN, name))
