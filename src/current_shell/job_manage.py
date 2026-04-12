from dataclasses import dataclass, field
from enum import Enum, auto


class JobStatus(Enum):
    RUNNING = auto()
    STOPPED = auto()
    DONE = auto()


@dataclass
class Job:
    job_id: int
    pgid: int
    pids: list[int]
    state: JobStatus
    is_background: bool
    command_line: str
    remaining_pids: set[int] = field(default_factory=set[int])

    def __post_init__(self) -> None:
        self.remaining_pids = set(self.pids)


class JobManager:
    def __init__(self) -> None:
        self._next_job_id: int = 1
        self._jobs: dict[int, Job] = {}
        self.pid_to_job_id: dict[int, int] = {}

        self.current_job_id: int | None = None
        self.previous_job_id: int | None = None

    def add_job(
        self,
        pgid: int,
        pids: list[int],
        is_background: bool,
        command_line: str,
        state: JobStatus = JobStatus.RUNNING,
    ) -> Job:
        job = Job(
            job_id=self._next_job_id,
            pgid=pgid,
            pids=pids,
            state=state,
            is_background=is_background,
            command_line=command_line,
        )
        self.previous_job_id = self.current_job_id
        self.current_job_id = job.job_id

        self._jobs[job.job_id] = job
        for pid in pids:
            self.pid_to_job_id[pid] = job.job_id
        self._next_job_id += 1
        return job

    def get_job(self, job_id: int) -> Job | None:
        return self._jobs.get(job_id)

    def get_job_by_pid(self, pid: int) -> Job | None:
        job_id = self.pid_to_job_id.get(pid)
        if job_id is None:
            return None
        return self.get_job(job_id)

    def get_last_job(self) -> Job | None:
        if not self._jobs:
            return None
        last_job_id = max(self._jobs.keys())
        return self._jobs[last_job_id]

    def get_job_by_index(self, index: int) -> Job | None:
        jobs = self._jobs.copy()

        if index == -1:
            return jobs.popitem()[1]

        while index > 0 and jobs:
            _, job = jobs.popitem()
            index -= 1
            if index == 0:
                return job
        return None

    def all_jobs(self) -> list[Job]:
        return list(self._jobs.values())

    def remove_job(self, job_id: int) -> None:
        self._jobs.pop(job_id, None)
        self._next_job_id -= 1
