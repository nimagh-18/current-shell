from collections.abc import Callable, Iterable

from prompt_toolkit.history import FileHistory


class FilteredHistory(FileHistory):
    def __init__(
        self,
        filename: str,
        filter_func: Callable[[str], bool] | None = None,
    ) -> None:
        super().__init__(filename)
        self.filter_func: Callable[[str], bool] | Callable[..., bool] = filter_func or self.default_filter
        self._last_entry: str | None = None

    def default_filter(self, entry: str) -> bool:
        tokens = entry.split()
        if not tokens:
            return False
        if any("!!" in token or (token.startswith("!") and token[1:].isdigit()) for token in tokens):
            return False
        return entry != self._last_entry

    def load_history_strings(self) -> Iterable[str]:
        all_entries = super().load_history_strings()
        return reversed(list(all_entries))

    def store_string(self, string: str) -> None:
        if self.filter_func(string):
            super().store_string(string)
            self._last_entry = string
