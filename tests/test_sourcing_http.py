"""Talking to somebody else's API, including when it misbehaves."""

from __future__ import annotations

import httpx
import pytest

from jobpilot.sourcing.http import HttpError, NotFound, get_json


def client_returning(*responses: httpx.Response) -> tuple[httpx.AsyncClient, list[str]]:
    """A client that replays `responses` in order and records the URLs it was given."""
    seen: list[str] = []
    queue = list(responses)

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return queue.pop(0) if queue else httpx.Response(200, json={})

    return httpx.AsyncClient(transport=httpx.MockTransport(handler)), seen


async def test_a_json_body_comes_back_parsed() -> None:
    client, _ = client_returning(httpx.Response(200, json={"jobs": [{"id": 1}]}))

    assert await get_json("https://x.test/jobs", client=client) == {"jobs": [{"id": 1}]}


async def test_a_server_error_is_retried_then_succeeds() -> None:
    client, seen = client_returning(
        httpx.Response(503),
        httpx.Response(200, json={"ok": True}),
    )

    result = await get_json("https://x.test/jobs", client=client, backoff=0.0)

    assert result == {"ok": True}
    assert len(seen) == 2


async def test_a_404_is_not_retried_because_the_board_does_not_exist() -> None:
    client, seen = client_returning(httpx.Response(404), httpx.Response(200, json={}))

    with pytest.raises(NotFound):
        await get_json("https://x.test/nope", client=client, backoff=0.0)

    assert len(seen) == 1


async def test_persistent_server_errors_give_up_and_raise() -> None:
    client, seen = client_returning(
        httpx.Response(500), httpx.Response(500), httpx.Response(500)
    )

    with pytest.raises(HttpError):
        await get_json("https://x.test/jobs", client=client, retries=2, backoff=0.0)

    assert len(seen) == 3


async def test_a_non_json_body_is_an_http_error_not_a_crash() -> None:
    client, _ = client_returning(httpx.Response(200, text="<html>maintenance</html>"))

    with pytest.raises(HttpError, match="not JSON"):
        await get_json("https://x.test/jobs", client=client, backoff=0.0)


async def test_a_user_agent_is_always_sent() -> None:
    captured: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(request.headers)
        return httpx.Response(200, json={})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        await get_json("https://x.test/jobs", client=client)

    assert "jobpilot" in captured["user-agent"].casefold()
