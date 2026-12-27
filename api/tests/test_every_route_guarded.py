"""Every route refuses a stranger, and every change refuses a request without the CSRF header.

Each handler is called directly, and a parameter that a request must give holds nothing. So a new
route is covered without an example of its body, and one that reads its body first fails here.
"""

import inspect
import json
from collections.abc import Iterator

import pytest
from fastapi import FastAPI, Request
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from starlette.responses import Response

from auth_support import sign_in

# The probes and the sign-in are the only routes that a stranger may use.
_OPEN = {
    "GET /api/v1/health",
    "GET /api/v1/ready",
    "POST /api/v1/auth/login",
}
_READS = {"GET", "HEAD"}


class _Nothing:
    """A parameter that a guarded handler never looks into."""


def _routes(client: TestClient) -> Iterator[tuple[str, str, APIRoute]]:
    """Give the name, the method, and the route of each operation that needs a session."""
    app = client.app
    assert isinstance(app, FastAPI)
    for route in app.routes:
        if not isinstance(route, APIRoute):
            continue
        for method in sorted(route.methods or ()):
            name = f"{method} {route.path}"
            if name not in _OPEN:
                yield name, method, route


def _value(param: inspect.Parameter, request: Request) -> object:
    """Give the request, the default of an optional parameter, or nothing at all."""
    if param.annotation is Request:
        return request
    return _Nothing() if param.default is param.empty else param.default


async def _status(client: TestClient, method: str, route: APIRoute) -> tuple[int, str]:
    """Call one handler with the cookies of the client and no header.

    Returns:
        The status, and the code of the problem.
    """
    cookies = "; ".join(f"{cookie.name}={cookie.value}" for cookie in client.cookies.jar)
    headers = [(b"cookie", cookies.encode())] if cookies else []
    scope = {"type": "http", "method": method, "path": route.path, "headers": headers}
    request = Request({**scope, "query_string": b"", "app": client.app})
    params = inspect.signature(route.endpoint).parameters
    given = {name: _value(param, request) for name, param in params.items()}
    answer = route.endpoint(**given)
    if inspect.isawaitable(answer):
        answer = await answer
    assert isinstance(answer, Response)
    return answer.status_code, str(json.loads(bytes(answer.body))["code"])


@pytest.mark.anyio
async def test_every_route_needs_a_session(account: tuple[TestClient, str]) -> None:
    """Nothing but the probes and the sign-in answers a stranger."""
    client, _username = account
    found = {name: await _status(client, method, route) for name, method, route in _routes(client)}
    assert len(found) > 100
    assert {name: got for name, got in found.items() if got != (401, "unauthenticated")} == {}


@pytest.mark.anyio
async def test_every_change_needs_the_csrf_header(account: tuple[TestClient, str]) -> None:
    """A signed-in browser that sends only its cookies changes nothing."""
    client, username = account
    sign_in(client, username)
    changes = [item for item in _routes(client) if item[1] not in _READS]
    found = {name: await _status(client, method, route) for name, method, route in changes}
    assert len(found) > 50
    assert {name: got for name, got in found.items() if got != (403, "csrf_required")} == {}
