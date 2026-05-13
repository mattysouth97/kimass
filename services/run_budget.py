import time
from dataclasses import dataclass, field

FALLBACK_MSG_COMPOSE = "⏱ 시간 예산 초과 — 회사 자료 매칭 없이 초안만 생성합니다. 본문 보강은 수동으로 진행해 주세요."
FALLBACK_MSG_RESEARCH = "⏱ 외부 검색 시간 초과 — 내부 자료만으로 초안을 진행합니다."


class BudgetExceededError(RuntimeError):
    def __init__(self, phase: str, elapsed_s: float, cap_s: float):
        super().__init__(f"{phase} budget exceeded: {elapsed_s:.0f}s > {cap_s}s")
        self.phase = phase
        self.elapsed_s = elapsed_s
        self.cap_s = cap_s


@dataclass
class RunBudget:
    research_s: int = 480
    draft_s: int = 900
    compose_s: int = 300
    _started_at: float = field(default_factory=time.perf_counter)
    _phase_started: dict = field(default_factory=dict)

    def start(self, phase: str) -> None:
        self._phase_started[phase] = time.perf_counter()

    def check(self, phase: str) -> None:
        started = self._phase_started.get(phase) or time.perf_counter()
        elapsed = time.perf_counter() - started
        cap = getattr(self, f"{phase}_s")
        if elapsed > cap:
            raise BudgetExceededError(phase, elapsed, cap)

    def elapsed_total_s(self) -> float:
        return time.perf_counter() - self._started_at
