"""app.redis_client: one lazily-created client per process."""
from unittest.mock import patch


def test_get_redis_returns_same_client_and_creates_lazily():
    from app import redis_client

    redis_client.reset_redis_client()
    with patch.object(redis_client.redis, "from_url") as from_url:
        from_url.return_value = object()
        a = redis_client.get_redis()
        b = redis_client.get_redis()

    assert a is b
    from_url.assert_called_once()
    kwargs = from_url.call_args.kwargs
    assert kwargs["decode_responses"] is True
    assert from_url.call_args.args[0] == redis_client.settings.REDIS_URL
    redis_client.reset_redis_client()


def test_reset_drops_cached_client():
    from app import redis_client

    redis_client.reset_redis_client()
    with patch.object(redis_client.redis, "from_url") as from_url:
        from_url.side_effect = [object(), object()]
        first = redis_client.get_redis()
        redis_client.reset_redis_client()
        second = redis_client.get_redis()

    assert first is not second
    assert from_url.call_count == 2
    redis_client.reset_redis_client()


def test_health_and_gmail_use_shared_client():
    import app.routes.gmail as gmail_routes
    import app.routes.health as health
    import app.services.gmail.gmail as gmail_service

    assert gmail_routes.get_redis is gmail_service.get_redis is health.get_redis
    assert not hasattr(gmail_routes, "redis_lib")
    assert not hasattr(gmail_service, "redis_lib")
