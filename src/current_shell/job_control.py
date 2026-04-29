import errno
import os
import sys

from current_shell.shell_state import ShellState


def reap_background_jobs(state: ShellState) -> None:
    while True:
        try:
            pid, status = os.waitpid(-1, os.WNOHANG)
        except OSError as e:
            if e.errno == errno.ECHILD:
                # No child processes
                break
            print(f"waitpid error: {e}", file=sys.stderr)
            break

        if pid == 0:
            # No more finished child processes
            break
        if pid > 0:
            job_id = state.jobs.pid_to_job_id.get(pid)
            if job_id is not None:
                job = state.jobs.get_job(job_id)

                if job is not None:
                    job.remaining_pids.discard(pid)
                    state.jobs.pid_to_job_id.pop(pid, None)

                    if not job.remaining_pids:
                        # All processes in the job have finished
                        print(f"\n[{job.job_id}] Done\t{job.command_line}")
                        state.jobs.remove_job(job.job_id)


def init_job_control(state: ShellState) -> None:
    state.job_control_enabled = False

    # باید روی TTY باشیم
    if not sys.stdin.isatty():
        return

    shell_pgid = os.getpgrp()
    try:
        tty_pgid = os.tcgetpgrp(sys.stdin.fileno())
    except OSError:
        return

    # فقط وقتی خودمون مالک TTY هستیم، job control را روشن کن
    if shell_pgid != tty_pgid:
        return

    state.job_control_enabled = True
