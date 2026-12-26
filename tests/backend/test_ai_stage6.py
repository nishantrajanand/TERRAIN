"""Disconnect cancels the pending model work."""
import asyncio

import pytest

from app.intelligence.agent import run_unless_disconnected


def test_disconnect_cancels_work():
    cancelled = []

    async def work():
        try:
            await asyncio.sleep(5)
        except asyncio.CancelledError:
            cancelled.append(True)
            raise

    async def gone():
        return True

    async def main():
        with pytest.raises(asyncio.CancelledError):
            await run_unless_disconnected(work(), gone, poll_s=0.01)
        await asyncio.sleep(0)

    asyncio.run(main())
    assert cancelled == [True]
