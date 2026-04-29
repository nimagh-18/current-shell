import json
from pathlib import Path

from prompt_toolkit.styles import Style


def load_theme(path: str | Path) -> Style:
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    return Style.from_dict(data)
