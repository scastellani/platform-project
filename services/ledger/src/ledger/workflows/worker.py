"""Temporal worker process: `python -m ledger.workflows.worker`."""

import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor

from temporalio.client import Client
from temporalio.runtime import PrometheusConfig, Runtime, TelemetryConfig
from temporalio.worker import Worker

from ledger.config import get_settings
from ledger.logging_setup import configure_logging
from ledger.workflows.activities import ALL_ACTIVITIES
from ledger.workflows.transfer import TransferWorkflow


async def main() -> None:
    s = get_settings()
    configure_logging(s.log_level)
    # SDK metrics (task latency, activity failures, schedule-to-start) for Prometheus.
    runtime = Runtime(
        telemetry=TelemetryConfig(
            metrics=PrometheusConfig(bind_address=f"0.0.0.0:{s.worker_metrics_port}")  # noqa: S104
        )
    )
    client = await Client.connect(
        s.temporal_address, namespace=s.temporal_namespace, runtime=runtime
    )
    with ThreadPoolExecutor(max_workers=s.db_pool_size) as executor:
        worker = Worker(
            client,
            task_queue=s.temporal_task_queue,
            workflows=[TransferWorkflow],
            activities=ALL_ACTIVITIES,
            activity_executor=executor,
            max_concurrent_activities=s.db_pool_size,  # never ask for more conns than the pool has
        )
        logging.getLogger(__name__).info(
            "worker started", extra={"task_queue": s.temporal_task_queue}
        )
        await worker.run()


if __name__ == "__main__":
    asyncio.run(main())
