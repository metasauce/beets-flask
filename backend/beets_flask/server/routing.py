"""Preserve routing behavior the old Quart app enabled globally.

Quart used ``strict_slashes = False`` and supplied automatic HEAD/OPTIONS
handling. FastAPI's slash redirect and method handling differ, so this ASGI
middleware normalizes only requests that match an existing route and preserves
the previous response behavior without duplicating every route declaration.
"""

from __future__ import annotations

from starlette.responses import Response
from starlette.routing import compile_path


class RouteCompatibilityMiddleware:
    def __init__(self, app, routes):
        self.app = app
        self.routes = routes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope["path"]
        # Request helpers expose the URL the client sent, even when matching the
        # opposite trailing-slash form below.
        scope["original_path"] = path
        method = scope["method"]
        # Pick the slash variant that actually matches a route. Blindly stripping
        # slashes would otherwise send the SPA's catch-all route unrelated paths.
        if path != "/":
            alternate_path = path[:-1] if path.endswith("/") else path + "/"
            if _route_score(self.routes, alternate_path) > _route_score(
                self.routes, path
            ):
                scope["path"] = alternate_path
                raw_path = scope.get("raw_path", path.encode("utf-8"))
                scope["raw_path"] = (
                    raw_path[:-1] if path.endswith("/") else raw_path + b"/"
                )
                path = alternate_path

        # Quart answered OPTIONS with an Allow header. FastAPI does not synthesize
        # this response unless the route explicitly declares OPTIONS.
        if method == "OPTIONS":
            allowed = _route_methods(self.routes, path)
            if allowed:
                if "GET" in allowed:
                    allowed.add("HEAD")
                allowed.add("OPTIONS")
                response = Response(
                    status_code=200,
                    headers={"Allow": ", ".join(sorted(allowed))},
                )
                await response(scope, receive, send)
                return

        # Reuse the GET handler for HEAD, but suppress its body as Quart did.
        is_head = method == "HEAD" and "GET" in _route_methods(self.routes, path)
        if is_head:
            scope["method"] = "GET"
            send_response = send

            async def send_without_body(message):
                if message["type"] == "http.response.body":
                    message = {**message, "body": b""}
                await send_response(message)

            send = send_without_body

        await self.app(scope, receive, send)


def _route_matches(routes, candidate_path: str, prefix: str = ""):
    """Match nested APIRouter routes, including their accumulated prefixes."""
    matches: list[tuple[int, set[str]]] = []
    for route in routes:
        route_path = getattr(route, "path", None)
        if route_path is not None:
            full_path = prefix.rstrip("/") + route_path
            regex, _, _ = compile_path(full_path or "/")
            if regex.fullmatch(candidate_path):
                # Prefer literal paths over parameterized catch-alls such as the
                # frontend route, matching the old router's specific-route order.
                score = sum(
                    1 if not segment.startswith("{") else -1
                    for segment in full_path.split("/")
                )
                matches.append((score, set(route.methods or ())))
            continue

        router = getattr(route, "original_router", None)
        include_context = getattr(route, "include_context", None)
        if router is not None and include_context is not None:
            matches.extend(
                _route_matches(
                    router.routes,
                    candidate_path,
                    prefix.rstrip("/") + include_context.prefix,
                )
            )
    return matches


def _route_methods(routes, candidate_path: str) -> set[str]:
    matches = _route_matches(routes, candidate_path)
    if not matches:
        return set()
    max_score = max(score for score, _ in matches)
    return set().union(*(methods for score, methods in matches if score == max_score))


def _route_score(routes, candidate_path: str) -> int:
    """Score matches so a specific route wins over the frontend catch-all."""
    return max(
        (score for score, _ in _route_matches(routes, candidate_path)), default=-1
    )
