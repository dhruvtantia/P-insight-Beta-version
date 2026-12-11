"""Provider-independent, bounded stage executor; W6 owns live adapters."""
import os
import json
import signal
import sys
import time


def execute_stage(stage, holdings, mode='offline', *, failure_stage=None):
    from app.core.config import settings
    if mode == 'synthetic' and (settings.APP_ENV != 'test' or os.environ.get('PINSIGHT_SYNTHETIC_ONLY') != 'true'):
        raise RuntimeError('Synthetic execution requires opted-in test mode')
    if failure_stage == stage:
        if mode != 'synthetic' or settings.APP_ENV != 'test' or os.environ.get('PINSIGHT_SYNTHETIC_ONLY') != 'true':
            raise RuntimeError('Fault injection requires opted-in synthetic execution')
        time.sleep(3600)  # Only reachable through the guarded synthetic harness.
    result = {'state': 'succeeded', 'source': mode, 'patches': [], 'history': []}
    if stage == 'enrichment':
        for holding in holdings:
            patch = {'ticker': holding['ticker'], 'normalized_ticker': holding['ticker'],
                     'name_status': 'from_file' if holding.get('name') and holding['name'] != holding['ticker'] else 'ticker_fallback',
                     'sector_status': 'from_file' if holding.get('sector') else 'unknown',
                     'fundamentals_status': 'not_applicable' if holding.get('asset_class') == 'ETF' else 'unavailable',
                     'peers_status': 'unavailable', 'enrichment_status': 'partial'}
            if mode == 'synthetic':
                patch.update(sector_status='synthetic', name_status='synthetic', enrichment_status='enriched',
                             sector='Synthetic', name='Synthetic holding')
            result['patches'].append(patch)
        if mode == 'offline':
            result.update(state='partial', reason='provider_disabled')
    elif stage == 'prices':
        if mode == 'synthetic':
            result['patches'] = [{'ticker': h['ticker'], 'current_price': 111.0 + index} for index, h in enumerate(holdings)]
        else:
            result.update(state='partial', reason='provider_disabled')
    elif stage == 'history':
        if mode == 'synthetic':
            value = sum(h['quantity'] * (111.0 + index) for index, h in enumerate(holdings))
            result['history'] = [{'date': day, 'total_value': value, 'benchmark': 100.0 + index}
                                 for index, day in enumerate(('2024-04-15', '2024-04-16'))]
        else:
            result.update(state='partial', reason='provider_disabled')
    elif stage != 'finalize':
        raise ValueError('Unknown stage')
    return result


def provider_child(connection, stage, holdings, mode, limits, failure_stage, parent_pid,
                   compute_stage=None, compute_marker=None):
    from app.ingestion.worker import configure_resource_limits
    try:
        # A killed parent cannot leave a blocked adapter running indefinitely.
        # Linux also terminates immediately on parent death; the independent
        # wall alarm covers macOS and the race during spawn/startup.
        signal.setitimer(signal.ITIMER_REAL, limits['timeout'])
        if sys.platform.startswith('linux'):
            import ctypes
            if ctypes.CDLL(None).prctl(1, signal.SIGTERM, 0, 0, 0) != 0:
                raise RuntimeError('Child lifetime guard unavailable')
        if os.getppid() != parent_pid:
            return
        configure_resource_limits({'UPLOAD_PARSER_MEMORY_MB': limits['memory_mb'],
                                   'UPLOAD_PARSE_TIMEOUT_SECONDS': limits['timeout']})
        if compute_stage == stage:
            from app.core.config import settings
            if mode != 'synthetic' or settings.APP_ENV != 'test' or os.environ.get('PINSIGHT_SYNTHETIC_ONLY') != 'true':
                raise RuntimeError('Fault injection requires opted-in synthetic execution')
            from pathlib import Path
            Path(compute_marker).write_text(str(os.getpid()))
            time.sleep(3600)
        from app.services.job_effects import validate_result
        result = validate_result(stage, execute_stage(stage, holdings, mode, failure_stage=failure_stage))
        connection.send_bytes(json.dumps(['ok', result], allow_nan=False, separators=(',', ':')).encode())
    except BaseException:
        connection.send_bytes(b'["error","provider_failed"]')
    finally:
        connection.close()
