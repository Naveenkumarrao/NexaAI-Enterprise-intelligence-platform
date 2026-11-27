from datetime import datetime
from types import SimpleNamespace
import unittest

from backend.execution_manager import ExecutionManager


class ExecutionQueueTests(unittest.IsolatedAsyncioTestCase):
    async def test_queue_prioritizes_higher_rank_and_preserves_fifo_for_ties(self):
        manager = ExecutionManager()
        created_at = datetime(2025, 1, 1)
        await manager._put(
            SimpleNamespace(id="normal-old", priority=50, created_at=created_at)
        )
        await manager._put(
            SimpleNamespace(id="normal-new", priority=50, created_at=created_at)
        )
        await manager._put(
            SimpleNamespace(id="urgent", priority=100, created_at=created_at)
        )

        queued_ids = [(await manager._queue.get())[3] for _ in range(3)]

        self.assertEqual(queued_ids, ["urgent", "normal-old", "normal-new"])


if __name__ == "__main__":
    unittest.main()
