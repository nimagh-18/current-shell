# test/test_shell_alias_and_vars.py

import pytest
from bashlex import parser

from aliases import AliasManager
from environment import Environment
from main import (
    expand_aliases_in_line,
    expand_dollar,
    render_ast,
    render_command_node,
)
from shell_builtins import builtin_vars
from shell_options import Options
from shell_state import ShellState


def make_state() -> ShellState:
    """Helper to construct a fresh ShellState with an empty Environment."""
    env = Environment(inherit_env=False)
    opts = Options()
    aliases = AliasManager()
    return ShellState(env, opts, aliases)


class TestAliasExpansionLine:
    """Tests for expand_aliases_in_line and its interaction with alias manager."""

    def test_expand_simple_alias_single_command(self):
        mgr = AliasManager()
        mgr.define("ll", "ls -al")

        line = "ll"
        expanded = expand_aliases_in_line(mgr, line)
        assert expanded == "ls -al"

    def test_expand_alias_with_args(self):
        mgr = AliasManager()
        mgr.define("ll", "ls -al")

        line = "ll /tmp"
        expanded = expand_aliases_in_line(mgr, line)
        # expected argv: ["ls", "-al", "/tmp"]
        assert expanded == "ls -al /tmp"

    def test_expand_alias_in_pipeline(self):
        mgr = AliasManager()
        mgr.define("ll", "ls -al")

        line = "ll | grep foo"
        expanded = expand_aliases_in_line(mgr, line)
        # alias only affects the first command in the pipeline
        assert expanded == "ls -al | grep foo"

    def test_alias_not_applied_to_non_command_position(self):
        mgr = AliasManager()
        mgr.define("ls", "echo SHOULD_NOT_HAPPEN")

        line = "echo ls"
        expanded = expand_aliases_in_line(mgr, line)
        # "ls" here is an argument, not the command word
        assert expanded == "echo ls"

    def test_redirect_preserved_around_alias(self):
        mgr = AliasManager()
        mgr.define("ll", "ls -al")

        line = "ll > out.txt"
        expanded = expand_aliases_in_line(mgr, line)
        # with current render_command_node implementation, redirection is preserved
        assert expanded == "ls -al > out.txt"

    def test_recursive_alias_chain(self):
        mgr = AliasManager()
        mgr.define("a", "b ")
        mgr.define("b", "c ")
        mgr.define("c", "ls -al")

        line = "a /tmp"
        expanded = expand_aliases_in_line(mgr, line)
        # a -> b -> c -> "ls -al", arg should remain
        assert expanded == "ls -al /tmp"


class TestRenderCommandAndAst:
    """Tests for render_command_node and render_ast directly."""

    def test_render_command_node_basic(self):
        mgr = AliasManager()
        mgr.define("ll", "ls -al")

        source = "ll"
        ast_list = parser.parse(source)
        node = ast_list[0]  # CommandNode
        rendered = render_command_node(node, mgr, source)
        assert rendered == "ls -al"

    def test_render_command_node_with_redirect(self):
        mgr = AliasManager()
        mgr.define("ll", "ls -al")

        source = "ll > out.txt"
        ast_list = parser.parse(source)
        node = ast_list[0]  # CommandNode
        rendered = render_command_node(node, mgr, source)
        # expanded words plus original redirection
        assert rendered == "ls -al > out.txt"

    def test_render_ast_for_pipeline(self):
        mgr = AliasManager()
        mgr.define("ll", "ls -al")

        source = "ll | grep foo"
        ast_list = parser.parse(source)
        root = ast_list[0]
        rendered = render_ast(root, mgr, source)
        assert rendered == "ls -al | grep foo"


class TestBuiltinVars:
    """Tests for builtin_vars output and filtering."""

    def test_vars_default_shows_all_kinds(self, capsys):
        state = make_state()

        # Prepare variables
        state.environment.set("VAR_ONLY", "v")
        state.environment.set("ENV_ONLY", "e")
        state.environment.export("ENV_ONLY")
        state.environment.set("RO_VAR", "r")
        state.environment.mark_readonly("RO_VAR")  # نام متد را اگر فرق دارد، مطابق Environment خودت اصلاح کن

        builtin_vars(state, ["vars"])

        captured = capsys.readouterr().out.strip().splitlines()

        # حالا چون env خالی است، فقط همین سه مورد را داریم
        assert sorted(captured) == sorted([
            "VAR:VAR_ONLY=v",
            "ENV:ENV_ONLY=e",
            "RO:RO_VAR=r",
        ])

    def test_vars_e_flag_shows_only_env(self, capsys):
        state = make_state()

        state.environment.set("VAR_ONLY", "v")
        state.environment.set("ENV_ONLY", "e")
        state.environment.export("ENV_ONLY")

        builtin_vars(state, ["vars", "-e"])

        captured_lines = capsys.readouterr().out.strip().splitlines()

        # فقط ENV_ONLY باید به‌عنوان ENV چاپ شود
        assert captured_lines == ["ENV:ENV_ONLY=e"]

    def test_vars_r_flag_shows_only_readonly(self, capsys):
        state = make_state()

        state.environment.set("NORM", "1")
        state.environment.set("RO_VAR", "2")
        state.environment.mark_readonly("RO_VAR")

        builtin_vars(state, ["vars", "-r"])

        captured_lines = capsys.readouterr().out.strip().splitlines()

        # فقط readonly خودمان
        assert captured_lines == ["RO:RO_VAR=2"]


class TestDollarExpansion:
    def test_expand_last_exit_code(self):
        state = make_state()
        state.last_exit_code = 7
        line = "echo $?"
        expanded = expand_dollar(state, line)
        assert expanded == "echo 7"

    def test_expand_simple_var(self):
        state = make_state()
        state.environment.set("FOO", "bar")
        line = "echo $FOO"
        expanded = expand_dollar(state, line)
        assert expanded == "echo bar"

    def test_unmatched_dollar_at_end_left_as_is(self):
        state = make_state()
        line = "echo $"
        expanded = expand_dollar(state, line)
        assert expanded == "echo $"

    def test_unknown_var_expands_to_empty(self):
        state = make_state()
        line = "echo $UNKNOWN"
        expanded = expand_dollar(state, line)
        assert expanded == "echo "
