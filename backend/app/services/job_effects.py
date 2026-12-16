"""Validate bounded worker results and publish effects in the fenced transaction."""
from datetime import date
import json
import math
import os

from sqlalchemy import select

from app.core.config import settings
from app.core.public_errors import FailureReason
from app.models.jobs import JobObservation
from app.models.portfolio import Holding
from app.models.history import PortfolioHistory

_TEXT = {'name': 150, 'sector': 100, 'industry': 150, 'normalized_ticker': 30}
_META = {'enrichment_status': {'enriched', 'partial', 'failed'},
         'sector_status': {'from_file', 'static_map', 'unknown', 'synthetic'},
         'name_status': {'from_file', 'static_map', 'ticker_fallback', 'synthetic'},
         'fundamentals_status': {'unavailable', 'not_applicable', 'fetched'},
         'peers_status': {'unavailable','none'}}


def validate_result(stage, result):
    from app.services.durable_jobs import REASONS
    if not isinstance(result, dict) or set(result) - {'state', 'reason', 'patches', 'history', 'source', 'observations'}:
        raise ValueError('invalid_stage_output')
    if result.get('state') not in ('succeeded', 'partial') or result.get('reason') not in REASONS | {None}:
        raise ValueError('invalid_stage_output')
    encoded = json.dumps(result, allow_nan=False, separators=(',', ':')).encode()
    if len(encoded) > settings.JOB_MAX_RESULT_BYTES:
        raise ValueError('invalid_stage_output')
    source = result.get('source', 'offline')
    if source not in ('offline', 'synthetic', 'personal'):
        raise ValueError('invalid_stage_output')
    if source == 'synthetic' and (settings.JOB_PROVIDER_MODE != 'synthetic'
            or settings.APP_ENV != 'test' or os.environ.get('PINSIGHT_SYNTHETIC_ONLY') != 'true'):
        raise ValueError('invalid_stage_output')
    if source == 'personal':
        from app.core.provider_policy import external_provider_allowed
        if settings.JOB_PROVIDER_MODE != 'personal' or not external_provider_allowed():
            raise ValueError('invalid_stage_output')
    if source == 'offline' and stage != 'finalize' and result.get('state') != 'partial':
        raise ValueError('invalid_stage_output')
    observations=result.get('observations',[])
    from app.market_data.contracts import Observation
    if not isinstance(observations,list) or len(observations)>settings.PROVIDER_MAX_INSTRUMENTS*(400 if source=='personal' and stage=='history' else 4):
        raise ValueError('invalid_stage_output')
    allowed_kinds={'enrichment':{'instrument','profile','fundamentals','peers'},'prices':{'price'},'history':{'history'},'finalize':set()}[stage]
    normalized=[Observation.model_validate(o) for o in observations]
    keys=set()
    for item in normalized:
        key=(item.kind,item.ticker,item.metric,item.as_of)
        if key in keys or item.kind not in allowed_kinds or item.source!={'synthetic':'local_fixture','personal':'personal_feed'}.get(source,'offline'):
            raise ValueError('invalid_stage_output')
        keys.add(key)
    patches, history = result.get('patches', []), result.get('history', [])
    if not isinstance(patches, list) or not isinstance(history, list) or len(patches) > settings.UPLOAD_MAX_ROWS or len(history) > 400:
        raise ValueError('invalid_stage_output')
    seen = set()
    for patch in patches:
        if not isinstance(patch, dict) or not isinstance(patch.get('ticker'), str) or not 1 <= len(patch['ticker']) <= 20:
            raise ValueError('invalid_stage_output')
        if patch['ticker'] in seen:
            raise ValueError('invalid_stage_output')
        seen.add(patch['ticker'])
        allowed = {'ticker'} | (set(_TEXT) | set(_META) if stage == 'enrichment' else {'current_price'} if stage == 'prices' else set())
        if set(patch) - allowed:
            raise ValueError('invalid_stage_output')
        if stage == 'prices' and 'current_price' not in patch:
            raise ValueError('invalid_stage_output')
        for field, value in patch.items():
            if field in _TEXT and (not isinstance(value, str) or len(value) > _TEXT[field] or '\x00' in value):
                raise ValueError('invalid_stage_output')
            if field in _META and value not in _META[field]:
                raise ValueError('invalid_stage_output')
            if source == 'offline' and field in ('name_status', 'sector_status') and value == 'synthetic':
                raise ValueError('invalid_stage_output')
            if field == 'fundamentals_status' and value == 'fetched' and not any(
                    o.kind=='fundamentals' and o.ticker==patch['ticker'] and o.value is not None for o in normalized):
                raise ValueError('invalid_stage_output')
            if field == 'current_price' and (source not in ('synthetic', 'personal') or isinstance(value, bool)
                    or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= 1e9):
                raise ValueError('invalid_stage_output')
    if history and stage != 'history':
        raise ValueError('invalid_stage_output')
    dates = set()
    for point in history:
        if not isinstance(point, dict) or set(point) != {'date', 'total_value', 'benchmark'}:
            raise ValueError('invalid_stage_output')
        if not isinstance(point['date'], str) or len(point['date']) != 10 or date.fromisoformat(point['date']).isoformat() != point['date'] or point['date'] in dates:
            raise ValueError('invalid_stage_output')
        dates.add(point['date'])
        for field in ('total_value', 'benchmark'):
            value = point[field]
            if isinstance(value, bool) or not isinstance(value, (float, int)) or not math.isfinite(value) or not 0 < value <= 1e25:
                raise ValueError('invalid_stage_output')
        if source not in ('synthetic', 'personal'):
            raise ValueError('invalid_stage_output')
    if stage == 'finalize' and (patches or history):
        raise ValueError('invalid_stage_output')
    if stage == 'history' and result['state'] == 'succeeded' and not history:
        raise ValueError('invalid_stage_output')
    return result


def apply_result(db, lease, result, now):
    holdings = {holding.ticker: holding for holding in db.scalars(select(Holding).where(Holding.portfolio_id == lease.portfolio_id))}
    patches, history = result.get('patches', []), result.get('history', [])
    if any(patch['ticker'] not in holdings for patch in patches):
        raise ValueError('invalid_stage_output')
    if lease.stage in ('enrichment', 'prices') and result['state'] == 'succeeded' and len(patches) != len(holdings):
        raise ValueError('invalid_stage_output')
    from app.market_data.contracts import Observation
    from app.market_data.storage import store_observation
    observations=[Observation.model_validate(o) for o in result.get('observations',[])]
    if any(o.ticker not in holdings for o in observations):
        raise ValueError('invalid_stage_output')
    for o in observations:
        store_observation(db,o,user_id=lease.user_id,portfolio_id=lease.portfolio_id,revision_id=lease.revision_id,
            job_id=lease.job_id,stage_id=lease.stage_id,stage_key=f'job:{lease.job_id}:{lease.stage}',now=now)
    effects = []
    for patch in patches:
        holding = holdings[patch['ticker']]
        if lease.stage == 'enrichment':
            for field, value in patch.items():
                if field == 'ticker':
                    continue
                if field in ('name', 'sector', 'industry') and getattr(holding, field) not in (None, '', holding.ticker, 'Unknown'):
                    continue
                setattr(holding, field, value)
            holding.last_enriched_at = now
            holding.failure_reason = FailureReason.MARKET_DISABLED.value if result.get('reason') == 'provider_disabled' else None
        elif lease.stage == 'prices':
            holding.current_price = patch['current_price']
            personal = result.get('source') == 'personal'
            holding.price_status, holding.price_source = ('live', 'personal_feed') if personal else ('synthetic', 'synthetic')
            observation=next((o for o in observations if o.kind=='price' and o.ticker==holding.ticker),None)
            if observation is None:
                raise ValueError('invalid_stage_output')
            if observation:
                if observation.value != patch['current_price']:
                    raise ValueError('invalid_stage_output')
                if not personal:
                    holding.price_status=observation.quality
            holding.price_timestamp, holding.price_failure_reason = observation.as_of if observation else now, None
        effects.append((patch['ticker'], patch))
    if lease.stage == 'prices':
        for holding in holdings.values():
            if holding.current_price is None:
                observation=next((o for o in observations if o.ticker==holding.ticker),None)
                holding.price_status, holding.price_source = (observation.quality if observation else 'missing'), None
                holding.price_failure_reason = (FailureReason.MARKET_DISABLED.value if observation and observation.reason=='provider_disabled'
                                                else FailureReason.PRICE_FAILED.value)
    if lease.stage == 'history':
        db.query(PortfolioHistory).filter(PortfolioHistory.portfolio_id == lease.portfolio_id).delete(synchronize_session=False)
        for point in history:
            db.add(PortfolioHistory(portfolio_id=lease.portfolio_id, date=point['date'], total_value=point['total_value']))
            effects.append((point['date'], point))
    if lease.stage == 'finalize':
        for holding in holdings.values():
            if holding.enrichment_status == 'pending':
                holding.enrichment_status = 'failed'
                holding.failure_reason = FailureReason.ENRICHMENT_FAILED.value
            if holding.fundamentals_status == 'pending':
                holding.fundamentals_status = 'unavailable'
            if holding.peers_status == 'pending':
                holding.peers_status = 'unavailable'
        effects.append(('finalize', {'holdings': len(holdings)}))
    for subject, payload in effects:
        db.add(JobObservation(job_id=lease.job_id, stage_id=lease.stage_id, user_id=lease.user_id,
                              revision_id=lease.revision_id, subject=subject,
                              created_at=now,
                              payload={**payload, 'source': result.get('source', 'offline')}))
    return {'effects': len(effects), 'source': result.get('source', 'offline')}
