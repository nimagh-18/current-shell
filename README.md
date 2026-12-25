# Current Shell

A modular, POSIX-style interactive shell built in Python 3.12+. It parses shell syntax into an AST via `bashlex`, lowers it into an internal representation (`IR`), and executes command lists, pipelines, I/O redirections, and background jobs with a themed `prompt-toolkit` interface.

## Features

- **AST → IR pipeline**: Parses commands with `bashlex` and builds typed dataclass IR nodes (`Command`, `Pipeline`, `CommandList`, `Redirection`, and control operators `;`, `&&`, `||`) in `ir_builder.py` and `models.py`.
- **Execution engine & I/O**: Supports pipelines, input/output redirections (`<`, `>`, `>>`), environment variable assignments, and short-circuit command lists (`&&`, `||`, `;`) via `executor.py` and `shell_io.py`.
- **Job control**: Tracks background and stopped process groups (`RUNNING`, `STOPPED`, `DONE`), reaps finished background jobs with `os.waitpid(..., os.WNOHANG)`, and exposes `jobs` / `fg` builtins (`job_control.py`, `job_manage.py`).
- **Expansion & aliases**: Implements `$VAR` expansion, history expansion, and loop-safe alias management with POSIX/fish formatting and shell import/export (`expansion.py`, `aliases.py`).
- **Built-in registry**: Modular registry (`shell_builtin_registry.py`) providing 17 builtins: `cd`, `echo`, `which`, `alias`, `unalias`, `set`, `get`, `vars`, `export`, `exit`, `themes`, `set_theme`, `get_crt_theme`, `history`, `jobs`, `fg`, and `help`.
- **Interactive UX & themes**: `prompt-toolkit`-based input with filtered history, `PATH` executable tab completion, customizable prompt escapes (`\u`, `\h`, `\w`, etc.), `Rich` output formatting, and 7 JSON themes (`default_dark`, `light_minimal`, `monokai`, `neon_hacker`, `pastel_funky`, `solarized`, `solarized_darkish`).
- **Shell options**: Normalized option state with mutual-exclusion checks, snapshots/cloning, and flags such as `errexit`, `nounset`, `xtrace`, `pipefail`, and `noclobber` (`shell_options.py`).
- **Optional local AI helper**: Integrates with local models through `ollama` (`ai_integration.py`).

## Project Structure

```text
current-shell/
├── pyproject.toml
├── uv.lock
├── src/
│   └── current_shell/
│       ├── main.py                    # Interactive REPL entry point
│       ├── models.py                  # Typed IR dataclasses and enums
│       ├── ir_builder.py              # bashlex AST -> IR converter
│       ├── executor.py                # Command list, pipeline, and builtin runner
│       ├── shell_io.py                # Pipe and file descriptor redirection manager
│       ├── job_control.py             # Process group setup and background reaping
│       ├── job_manage.py              # Job state and data structures
│       ├── expansion.py               # Variable, history, and alias expansion
│       ├── aliases.py                 # Loop-safe alias manager and serialization
│       ├── environment.py             # Environment variable management
│       ├── shell_options.py           # POSIX/shell option flags and snapshots
│       ├── shell_builtin_registry.py  # Builtin command registry
│       ├── shell_builtins.py          # Builtin implementations
│       ├── shell_errors.py            # Structured shell error types
│       ├── shell_history.py           # Filtered history backend
│       ├── shell_state.py             # Shared runtime shell state
│       ├── completion.py              # PATH executable completer
│       ├── prompt.py                  # Customizable prompt renderer
│       ├── raw_prompt_to_ptk.py       # prompt-toolkit input bridge
│       ├── theme_loader.py            # Theme loader and validator
│       ├── themes/                    # 7 built-in JSON themes
│       ├── name_validation.py         # Identifier validation helpers
│       ├── path.py                    # Path resolution helpers
│       └── ai_integration.py          # Optional Ollama command assistant
└── test/
    ├── test_1.py
    └── test_prompt_renderer.py
```

## Requirements

- Python `>= 3.12`
- Linux / POSIX-like environment (uses `os.waitpid`, file descriptors, and process groups)
- [`uv`](https://docs.astral.sh/uv/) (recommended)
- Optional: [Ollama](https://ollama.com/) running locally if you use the AI command helper

## Installation & Usage

```bash
git clone https://github.com/nimagh-18/current-shell.git
cd current-shell
uv sync
uv run current-shell
```

## Status & Known Limitations

- Actively refactored from a flat script layout into a `src/` package (`current_shell`).
- Scratch/debug artifacts from development are excluded via `.gitignore`.
- The two test files under `test/` still reference pre-refactor flat imports (e.g., `from prompt import PromptRenderer`) and need their import paths updated to `current_shell.*`.
