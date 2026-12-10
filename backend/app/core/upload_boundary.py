"""Bound upload bodies before Starlette's multipart parser spools them."""
import asyncio
import re
from time import monotonic
from weakref import WeakKeyDictionary

from starlette.responses import JSONResponse

from app.core.config import settings

_UPLOAD_PATH = re.compile(r'/api/v1/(?:upload/(?:parse|confirm|v2/confirm)|portfolio/upload|portfolios/[^/]+/refresh)/?\Z')


def is_upload_request(scope):
    return scope.get('method') == 'POST' and bool(_UPLOAD_PATH.fullmatch(scope.get('path', '')))


class UploadBoundaryMiddleware:
    def __init__(self, app):
        self.app = app
        self.slots = WeakKeyDictionary()

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http' or not is_upload_request(scope):
            return await self.app(scope, receive, send)

        async def reject(status, detail):
            await JSONResponse(status_code=status, content={'detail': detail},
                               headers={'Retry-After': '1'} if status == 429 else None)(scope, receive, send)

        limit = settings.UPLOAD_MAX_FILE_BYTES + settings.UPLOAD_MAX_MULTIPART_OVERHEAD_BYTES
        lengths = [value for name, value in scope.get('headers', []) if name.lower() == b'content-length']
        if lengths:
            if len(lengths) != 1 or not re.fullmatch(rb'[0-9]{1,16}', lengths[0]):
                return await reject(400, 'Invalid upload Content-Length.')
            if int(lengths[0]) > limit:
                return await reject(413, 'Upload request exceeds the body limit.')
        loop = asyncio.get_running_loop()
        slots = self.slots.setdefault(loop, asyncio.Semaphore(settings.UPLOAD_MAX_CONCURRENT_REQUESTS))
        try:
            await asyncio.wait_for(slots.acquire(), settings.UPLOAD_QUEUE_TIMEOUT_SECONDS)
        except TimeoutError:
            return await reject(429, 'Upload capacity is busy. Please retry shortly.')
        try:
            chunks = []
            size = 0
            deadline = monotonic() + settings.UPLOAD_BODY_TIMEOUT_SECONDS
            while True:
                remaining = deadline - monotonic()
                if remaining <= 0:
                    return await reject(408, 'Upload body timed out.')
                try:
                    event = await asyncio.wait_for(receive(), remaining)
                except TimeoutError:
                    return await reject(408, 'Upload body timed out.')
                if event['type'] == 'http.disconnect':
                    return
                if event['type'] != 'http.request':
                    return await reject(400, 'Invalid upload body.')
                chunk = event.get('body', b'')
                size += len(chunk)
                if size > limit:
                    return await reject(413, 'Upload request exceeds the body limit.')
                chunks.append(chunk)
                if not event.get('more_body', False):
                    break
            if lengths and size != int(lengths[0]):
                return await reject(400, 'Upload body length does not match Content-Length.')
            body = b''.join(chunks)
            chunks.clear()
            sent = False
            async def bounded_receive():
                nonlocal sent, body
                if not sent:
                    sent = True
                    value, body = body, b''
                    return {'type': 'http.request', 'body': value, 'more_body': False}
                return await receive()
            return await self.app(scope, bounded_receive, send)
        finally:
            slots.release()
