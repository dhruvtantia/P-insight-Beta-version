"""Async adapter for pure parsing in a disposable, time-bounded process."""
import asyncio
import multiprocessing

from app.core.config import settings
from app.ingestion.errors import UploadServiceError
from app.ingestion.worker import parse_worker


async def load_dataframe_isolated(filename, content):
    if not settings.UPLOAD_ISOLATE_PARSER:
        from app.services.upload_file_utils import load_dataframe_from_upload
        return load_dataframe_from_upload(filename, content)
    limits = {key: getattr(settings, key) for key in type(settings).model_fields if key.startswith('UPLOAD_')}
    context = multiprocessing.get_context('spawn')
    receiver, sender = context.Pipe(duplex=False)
    process = context.Process(target=parse_worker, args=(sender, filename, content, limits), daemon=True)
    try:
        process.start()
        sender.close()
        try:
            message = await asyncio.wait_for(asyncio.to_thread(receiver.recv), settings.UPLOAD_PARSE_TIMEOUT_SECONDS)
        except (TimeoutError, EOFError, OSError):
            raise UploadServiceError(413, 'Upload parser exceeded its resource budget.') from None
        if message[0] == 'error':
            raise UploadServiceError(message[1], message[2])
        if message[0] != 'ok':
            raise UploadServiceError(422, 'Could not read uploaded file. Check its format and contents.')
        return message[1]
    finally:
        sender.close()
        if process.pid is not None:
            if process.is_alive():
                process.terminate()
            await asyncio.to_thread(process.join, 1)
            if process.is_alive():
                process.kill()
                await asyncio.to_thread(process.join, 1)
            process.close()
        receiver.close()
