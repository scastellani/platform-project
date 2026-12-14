"""RED metrics (Rate, Errors, Duration) plus business and DB-pool metrics.

The histogram has a bucket boundary at exactly 0.3s because the latency SLO is
"99.9% of requests complete in under 300ms": the SLI is read straight off le="0.3".
"""

from collections.abc import Iterator

from prometheus_client import Counter, Histogram
from prometheus_client.core import REGISTRY, GaugeMetricFamily
from prometheus_client.registry import Collector

HTTP_REQUESTS = Counter(
    "http_requests_total",
    "HTTP requests by route template (not raw path, to bound cardinality).",
    ["method", "route", "status"],
)
HTTP_LATENCY = Histogram(
    "http_request_duration_seconds",
    "HTTP request latency.",
    ["method", "route"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.2, 0.3, 0.5, 1.0, 2.5, 5.0),
)
TRANSFERS = Counter(
    "ledger_transfers_total",
    "Transfers by mode and outcome.",
    ["mode", "status"],
)
DB_POOL_TIMEOUTS = Counter(
    "ledger_db_pool_timeouts_total",
    "Requests that gave up waiting for a pooled DB connection.",
)


class PoolCollector(Collector):
    """Reads live SQLAlchemy pool state at scrape time."""

    def collect(self) -> Iterator[GaugeMetricFamily]:
        from ledger.db import get_engine  # lazy: don't build an engine at import time

        pool = get_engine().pool
        checked_out = GaugeMetricFamily(
            "ledger_db_pool_checked_out", "Connections currently checked out of the pool."
        )
        checked_out.add_metric([], pool.checkedout())  # type: ignore[attr-defined]
        capacity = GaugeMetricFamily(
            "ledger_db_pool_capacity", "pool_size + max_overflow (max concurrent connections)."
        )
        capacity.add_metric([], pool.size() + pool._max_overflow)  # type: ignore[attr-defined]
        yield checked_out
        yield capacity


_registered = False


def register_pool_collector() -> None:
    global _registered
    if not _registered:
        REGISTRY.register(PoolCollector())
        _registered = True
