from contextvars import ContextVar
from contextlib import contextmanager
from time import perf_counter


active_trace: ContextVar[dict | None] = ContextVar("rag_trace", default=None)


def add_metric(name, value):
    if (trace := active_trace.get()) is not None:
        trace[name] = trace.get(name, 0) + value


@contextmanager
def measure_ms(name):
    started = perf_counter()
    try:
        yield
    finally:
        add_metric(name, round((perf_counter() - started) * 1000, 2))
