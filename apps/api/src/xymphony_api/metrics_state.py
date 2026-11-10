"""Bounded process metrics with fixed label vocabularies."""

from collections import Counter, defaultdict
from threading import Lock

from xymphony_runtime.observability import OperationSummary

_lock = Lock()
_counts: Counter[tuple[str, str]] = Counter()
_sums: dict[tuple[str, str], float] = defaultdict(float)
_bounds = (0.05, 0.1, 0.2, 0.5, 1, 2, 3, 5, 10, 30, 60, 120)
_buckets: Counter[tuple[str, str, float]] = Counter()
_operations = frozenset(
    {
        "agent.turn",
        "llm.call",
        "llm.provider",
        "stt.transcribe",
        "tts.synthesize",
        "rag.retrieve",
        "tool.execute",
        "workflow.node",
    }
)


def http(status: int, seconds: float) -> None:
    label = str(status // 100) + "xx"
    with _lock:
        _counts[("http", label)] += 1
        _sums[("http", label)] += seconds


def operation(summary: OperationSummary) -> None:
    kind = summary.kind if summary.kind in _operations else "other"
    status = summary.status if summary.status in {"ok", "cancelled"} else "error"
    with _lock:
        _counts[(kind, status)] += 1
        _sums[(kind, status)] += summary.duration_ms / 1000
        for bound in _bounds:
            if summary.duration_ms / 1000 <= bound:
                _buckets[(kind, status, bound)] += 1


def exposition() -> list[str]:
    with _lock:
        lines = []
        for (kind, status), count in _counts.items():
            labels = f'kind="{kind}",status="{status}"'
            lines.append(f"xymphony_operation_seconds_count{{{labels}}} {count}")
            lines.append(f"xymphony_operation_seconds_sum{{{labels}}} {_sums[(kind, status)]}")
            if kind != "http":
                for bound in _bounds:
                    lines.append(
                        f'xymphony_operation_seconds_bucket{{{labels},le="{bound}"}} '
                        f"{_buckets[(kind, status, bound)]}"
                    )
                lines.append(f'xymphony_operation_seconds_bucket{{{labels},le="+Inf"}} {count}')
        return lines


_admissions: Counter[str] = Counter()


def rejection(kind: str) -> None:
    if kind not in {"provider_busy", "provider_rate_limit", "auth", "job", "voice", "evaluation"}:
        kind = "other"
    with _lock:
        _admissions[kind] += 1


def admission_exposition() -> list[str]:
    from xymphony_providers.assemblyai_stt import lifecycle_counts, lifecycle_gauges

    with _lock:
        return (
            [
                f'xymphony_admission_rejections_total{{kind="{kind}"}} {count}'
                for kind, count in _admissions.items()
            ]
            + [
                f'xymphony_assemblyai_lifecycle_total{{event="{event}"}} {count}'
                for event, count in lifecycle_counts().items()
            ]
            + [f"xymphony_assemblyai_{name} {value}" for name, value in lifecycle_gauges().items()]
        )
