# test/test_prompt_renderer.py

import os

from prompt import PromptRenderer


class TestPromptRendererBasic:
    def test_basic_username_host_cwd_and_dollar(self):
        renderer = PromptRenderer(
            cwd="/home/alice/projects",
            history_number=1,
            command_number=1,
            job_count=0,
            shell_name="myshell",
        )

        rendered = renderer.render(r"\u@\h:\w\$ ")

        assert "@" in rendered
        assert ":" in rendered
        assert rendered.endswith("$ ") or rendered.endswith("# ")

    def test_home_directory_is_tilde(self):
        home = os.path.expanduser("~")
        renderer = PromptRenderer(cwd=home + "/projects")

        rendered_w = renderer.render(r"\w")
        assert rendered_w.startswith("~")
        assert "projects" in rendered_w

        rendered_W = renderer.render(r"\W")
        assert rendered_W == "projects"

    def test_newline_and_carriage_return(self):
        renderer = PromptRenderer()
        rendered = renderer.render(r"line1\nline2\rX")

        assert "line1" in rendered
        assert "line2" in rendered
        assert "\n" in rendered
        assert "\r" in rendered
        assert rendered.endswith("X")

    def test_shell_name_and_version(self):
        renderer = PromptRenderer(shell_name="/usr/bin/myshell")

        s = renderer.render(r"\s \v \V")

        assert "myshell" in s
        assert "1.0" in s
        assert "1.0.0" in s


class TestPromptRendererStateUpdates:
    def test_history_and_command_number_update(self):
        renderer = PromptRenderer(history_number=10, command_number=5)
        assert renderer.render(r"\! \#") == "10 5"

        renderer.update_state(history_number=11, command_number=6)
        assert renderer.render(r"\! \#") == "11 6"

    def test_job_count_update(self):
        renderer = PromptRenderer(job_count=0)
        assert renderer.render(r"\j") == "0"

        renderer.update_state(job_count=3)
        assert renderer.render(r"\j") == "3"

    def test_update_cwd_changes_w_and_W(self):
        renderer = PromptRenderer(cwd="/tmp/foo/bar")

        assert renderer.render(r"\w") == "/tmp/foo/bar"
        assert renderer.render(r"\W") == "bar"

        renderer.update_state(cwd="/var/log")
        assert renderer.render(r"\w") == "/var/log"
        assert renderer.render(r"\W") == "log"

    def test_root_indicator_dollar_vs_hash(self):
        renderer = PromptRenderer()

        renderer._is_root = False
        assert renderer.render(r"\$") == "$"

        renderer._is_root = True
        assert renderer.render(r"\$") == "#"


class TestPromptRendererEscapes:
    def test_literal_backslash_and_unknown_escape(self):
        renderer = PromptRenderer()
        rendered = renderer.render(r"foo\\bar\qbaz")
        assert rendered == r"foo\bar\qbaz"


class TestPromptRendererNonPrinting:
    def test_non_printing_wrappers_removed_in_render(self):
        renderer = PromptRenderer()
        tmpl = r"\[\e[31m\]user\[\e[0m\]$ "

        rendered = renderer.render(tmpl)

        assert "\x01" not in rendered
        assert "\x02" not in rendered
        assert "\033[31m" in rendered
        assert "\033[0m" in rendered
        assert "user" in rendered

    def test_non_printing_wrappers_kept_in_render_for_readline(self):
        renderer = PromptRenderer()
        tmpl = r"\[\e[32m\]\u\[\e[0m\]$ "

        rendered = renderer.render_for_readline(tmpl)

        assert "\x01" in rendered
        assert "\x02" in rendered
        assert "$" in rendered or "#" in rendered
