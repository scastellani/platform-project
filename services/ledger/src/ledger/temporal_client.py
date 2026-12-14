"""Lazily connected Temporal client.

The API must still start (and serve sync transfers) if Temporal is down, so we don't
connect at startup -- we connect on first use and retry on the next request if it fails.
"""

import asyncio

from temporalio.client import Client

from ledger.config import get_settings

_client: Client | None = None
_lock = asyncio.Lock()


async def get_temporal_client() -> Client:
    global _client
    if _client is not None:
        return _client
    async with _lock:
        if _client is None:
            s = get_settings()
            _client = await Client.connect(s.temporal_address, namespace=s.temporal_namespace)
    return _client
