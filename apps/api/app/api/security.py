import asyncio
import ipaddress
import json
from urllib.parse import urlsplit

from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send


class DocumentAPIBoundary:
    """Keep processing local and hold admission through body parsing and service work."""

    def __init__(self, app: ASGIApp, *, capacity):
        self.app = app
        self.capacity = capacity

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        path = scope.get("path", "")
        if scope["type"] != "http" or not (
            path in {"/api/tenders", "/api/tenders/"}
            or path.startswith(
                (
                    "/api/tenders/",
                    "/api/documents/",
                    "/api/parse-runs/",
                    "/api/extraction-runs/",
                    "/api/evaluations/",
                )
            )
        ):
            await self.app(scope, receive, send)
            return
        headers = {key.lower(): value for key, value in scope["headers"]}
        host_header = headers.get(b"host", b"").decode("latin-1")
        host = (urlsplit(f"//{host_header}").hostname or "").lower()
        client = scope.get("client")
        try:
            local = ipaddress.ip_address(client[0]).is_loopback if client else False
        except ValueError:
            local = False
        if host not in {"localhost", "127.0.0.1", "::1"} or not local:
            await _error(403, "local_access_required", "Document API is available only locally")(
                scope, receive, send
            )
            return
        if scope["method"] in {"POST", "PUT", "PATCH", "DELETE"}:
            origin = headers.get(b"origin", b"").decode("latin-1") or None
            if origin and origin not in {"http://localhost:5173", "http://127.0.0.1:5173"}:
                await _error(403, "untrusted_origin", "Browser origin is not allowed")(
                    scope, receive, send
                )
                return
        expensive = (
            (scope["method"] == "POST" and scope["path"].endswith("/documents"))
            or (scope["method"] == "POST" and scope["path"].endswith("/parse-runs"))
            or (scope["method"] == "POST" and scope["path"].endswith("/extraction-runs"))
            or (scope["method"] == "POST" and scope["path"].endswith("/verification-executions"))
            or (scope["method"] == "GET" and scope["path"].endswith("/artifact"))
            # Excerpts load and verify whole parse artifacts, like the artifact download.
            or (scope["method"] == "GET" and scope["path"].endswith("/evidence/excerpts"))
            or (
                scope["method"] == "GET"
                and scope["path"].startswith("/api/documents/")
                and scope["path"].endswith("/content")
            )
        )
        if not expensive:
            await self.app(scope, receive, send)
            return
        if not self.capacity.acquire(blocking=False):
            await _error(503, "processing_capacity_exhausted", "Document processing is busy")(
                scope, receive, send
            )
            return
        pending_413: list[dict] = []

        async def send_with_sanitized_limit(message):
            if not pending_413 and not (
                message["type"] == "http.response.start" and message["status"] == 413
            ):
                await send(message)
                return
            pending_413.append(message)
            if message["type"] != "http.response.body" or message.get("more_body", False):
                return
            body = b"".join(
                item.get("body", b"")
                for item in pending_413
                if item["type"] == "http.response.body"
            )
            try:
                payload = json.loads(body)
                is_sanitized_error = (
                    isinstance(payload.get("error"), dict)
                    and isinstance(payload["error"].get("code"), str)
                    and isinstance(payload["error"].get("message"), str)
                )
            except (json.JSONDecodeError, AttributeError, TypeError):
                is_sanitized_error = False
            if is_sanitized_error:
                for item in pending_413:
                    await send(item)
            else:
                normalized = json.dumps(
                    {
                        "error": {
                            "code": "request_too_large",
                            "message": "Request body exceeds the configured limit",
                        }
                    },
                    separators=(",", ":"),
                ).encode()
                await send(
                    {
                        "type": "http.response.start",
                        "status": 413,
                        "headers": [
                            (b"content-type", b"application/json"),
                            (b"content-length", str(len(normalized)).encode()),
                        ],
                    }
                )
                await send({"type": "http.response.body", "body": normalized, "more_body": False})
            pending_413.clear()

        try:
            # Client cancellation must not release admission while threadpool work continues.
            operation = asyncio.create_task(self.app(scope, receive, send_with_sanitized_limit))
            cancelled = False
            while not operation.done():
                try:
                    await asyncio.shield(operation)
                except asyncio.CancelledError:
                    cancelled = True
            operation.result()
            if cancelled:
                raise asyncio.CancelledError
        finally:
            self.capacity.release()


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)
