"""Single-worker owner lab admission and bounded JSON reads."""
from collections import deque
from time import monotonic
from starlette.responses import PlainTextResponse


class RequestGuard:
    def __init__(self, app, remote=False):
        self.app = app
        self.remote = remote
        self.requests = deque()

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["path"] == "/healthz":
            return await self.app(scope, receive, send)

        async def reject(status, message):
            await PlainTextResponse(message, status_code=status)(scope, receive, send)

        if self.remote and scope["scheme"] != "https":
            return await reject(403, "HTTPS required")
        if self.remote:
            now = monotonic()
            while self.requests and self.requests[0] <= now - 60:
                self.requests.popleft()
            if len(self.requests) >= 120:
                return await reject(429, "Owner lab rate limit")
            self.requests.append(now)
        if scope["method"] == "POST":
            limit = 12 * 1024 * 1024 if scope["path"] == "/api/import-preview" else 512 * 1024
            parts = bytearray()
            while True:
                event = await receive()
                if event["type"] == "http.disconnect":
                    return
                part = event.get("body", b"")
                if len(parts) + len(part) > limit:
                    return await reject(413, "Request too large")
                parts.extend(part)
                if not event.get("more_body"):
                    break

            async def buffered():
                nonlocal parts
                if parts is None:
                    return await receive()
                body, parts = bytes(parts), None
                return {"type": "http.request", "body": body, "more_body": False}

            return await self.app(scope, buffered, send)
        return await self.app(scope, receive, send)
