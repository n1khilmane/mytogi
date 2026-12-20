"""Rollout 04 phase 1: Socket.IO client manager selection."""
from unittest.mock import patch

import socketio


def test_default_is_in_process_manager():
    from app import realtime

    with patch.object(realtime.settings, "ENABLE_SOCKETIO_REDIS_MANAGER", False):
        assert realtime._build_client_manager() is None


def test_flag_builds_redis_manager_on_shared_channel():
    from app import realtime

    with patch.object(realtime.settings, "ENABLE_SOCKETIO_REDIS_MANAGER", True), \
         patch.object(realtime.settings, "REDIS_URL", "redis://localhost:6379/15"):
        manager = realtime._build_client_manager()

    assert isinstance(manager, socketio.AsyncRedisManager)
    assert manager.channel == realtime.SOCKETIO_REDIS_CHANNEL
    assert manager.redis_url == "redis://localhost:6379/15"
    assert manager.write_only is False


def test_server_uses_selected_manager():
    from app import realtime

    # Default settings in tests: flag off → plain AsyncManager.
    assert isinstance(realtime.sio.manager, socketio.AsyncManager)
    assert not isinstance(realtime.sio.manager, socketio.AsyncRedisManager)


class TestManagerLoopBinding:
    def test_reconnects_when_event_loop_changes(self):
        """Celery: each task runs under a new asyncio.run() loop."""
        import asyncio

        from app import realtime

        manager = socketio.AsyncRedisManager("redis://localhost:6379/15", channel="t")
        with patch.object(realtime.sio, "manager", manager), \
             patch.object(manager, "_redis_connect") as reconnect, \
             patch.object(realtime.sio, "emit") as emit:
            emit.side_effect = lambda *a, **k: _done()
            realtime._manager_loop = None
            asyncio.run(realtime.emit_to_user("u1", "x", {}))
            asyncio.run(realtime.emit_to_user("u1", "x", {}))

        assert reconnect.call_count == 2
        realtime._manager_loop = None

    def test_connects_once_within_one_loop(self):
        import asyncio

        from app import realtime

        manager = socketio.AsyncRedisManager("redis://localhost:6379/15", channel="t")

        async def two_emits():
            await realtime.emit_to_user("u1", "x", {})
            await realtime.emit_to_user("u1", "y", {})

        with patch.object(realtime.sio, "manager", manager), \
             patch.object(manager, "_redis_connect") as reconnect, \
             patch.object(realtime.sio, "emit") as emit:
            emit.side_effect = lambda *a, **k: _done()
            realtime._manager_loop = None
            asyncio.run(two_emits())

        assert reconnect.call_count == 1
        realtime._manager_loop = None

    def test_noop_for_in_process_manager(self):
        import asyncio

        from app import realtime

        assert isinstance(realtime.sio.manager, socketio.AsyncManager)
        with patch.object(realtime.sio, "emit") as emit:
            emit.side_effect = lambda *a, **k: _done()
            realtime._manager_loop = None
            asyncio.run(realtime.emit_to_user("u1", "x", {}))
        assert realtime._manager_loop is None


def _done():
    """A fresh awaitable standing in for sio.emit's coroutine."""
    async def _coro():
        return None
    return _coro()
