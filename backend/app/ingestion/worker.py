"""Spawn target: configure resource budgets before importing parser libraries."""
import math
import os
import sys


def configure_resource_limits(limits):
    for option in ('OPENBLAS_NUM_THREADS', 'OMP_NUM_THREADS', 'MKL_NUM_THREADS', 'NUMEXPR_NUM_THREADS'):
        os.environ[option] = '1'
    if sys.platform.startswith('linux'):
        import resource
        memory = limits['UPLOAD_PARSER_MEMORY_MB'] * 1024 * 1024
        seconds = max(1, math.ceil(limits['UPLOAD_PARSE_TIMEOUT_SECONDS']))
        resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
        resource.setrlimit(resource.RLIMIT_CPU, (seconds, seconds + 1))


def parse_worker(connection, filename, content, limits):
    try:
        configure_resource_limits(limits)
        from app.core.config import settings
        from app.ingestion.errors import UploadServiceError
        from app.services.upload_file_utils import load_dataframe_from_upload
        for key, value in limits.items():
            setattr(settings, key, value)
        try:
            frame = load_dataframe_from_upload(filename, content)
        except UploadServiceError as error:
            connection.send(('error', error.status_code, error.detail))
        else:
            connection.send(('ok', frame))
    except MemoryError:
        connection.send(('error', 413, 'Upload parser exceeded its memory budget.'))
    except Exception:
        connection.send(('error', 422, 'Could not read uploaded file. Check its format and contents.'))
    finally:
        connection.close()
