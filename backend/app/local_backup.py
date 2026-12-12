"""Private maintenance for the fixed synthetic local stack, never remote databases.

The host launcher owns process quiescence, dump files and database promotion.
This module validates/reconciles a quarantine copy before it can be exposed.
"""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from app.core.config import settings
from app.local_runtime import validate_local
from app.models.account_lifecycle import AccountErasure
from app.models.revision import SourceObject
from app.models.source_blob import SourceBlob
from app.models.user import User
from app.services.account_fulfillment import policy_scopes, reconcile_erasures

QUARANTINE = re.compile(r'pinsight_restore_[a-f0-9]{16}')
SUBJECTS = {f'00000000-0000-4000-8000-{number:012d}' for number in (1, 2)}
MAX_LEDGER_BYTES = 2 * 1024 * 1024


def database_url(name, *, writable=False):
    validate_local()
    if not QUARANTINE.fullmatch(name) and (writable or name != 'p_insight'):
        raise ValueError('Maintenance target must be an owned local quarantine database')
    return make_url(settings.DATABASE_URL).set(database=name)


def migration_config():
    config = Config(str(Path(__file__).resolve().parents[1] / 'alembic.ini'))
    config.set_main_option('script_location', str(Path(__file__).resolve().parents[1] / 'alembic'))
    return config


def validate_ledger(value):
    if not isinstance(value, dict) or len(value) > 10_000:
        raise ValueError('Invalid local erasure journal')
    result = {}
    for digest, timestamp in value.items():
        if not isinstance(digest, str) or not re.fullmatch(r'[a-f0-9]{64}', digest):
            raise ValueError('Invalid local erasure journal')
        if not isinstance(timestamp, str) or len(timestamp) > 64:
            raise ValueError('Invalid local erasure journal')
        at = datetime.fromisoformat(timestamp)
        if at.tzinfo is None:
            raise ValueError('Erasure timestamps must have a timezone')
        result[digest] = at.astimezone(timezone.utc).isoformat()
    return result


def ledger(db):
    if 'account_erasures' not in inspect(db.connection()).get_table_names():
        return {}
    rows = db.scalars(select(AccountErasure)).all()
    return validate_ledger({r.subject_digest: (
        r.erased_at.replace(tzinfo=timezone.utc) if r.erased_at.tzinfo is None else r.erased_at
    ).isoformat() for r in rows})


def information(db):
    heads = list(MigrationContext.configure(db.connection()).get_current_heads())
    expected = list(ScriptDirectory.from_config(migration_config()).get_heads())
    return {'heads': sorted(heads), 'expected_heads': sorted(expected), 'erasures': ledger(db)}


def verify(db):
    info = information(db)
    if not info['expected_heads'] or info['heads'] != info['expected_heads']:
        raise ValueError('Local database migration is required')
    users = db.scalars(select(User)).all()
    if any(u.supabase_user_id not in SUBJECTS for u in users):
        raise ValueError('Only the fixed synthetic identities may enter the local profile')
    # Also verifies the complete table classification and denormalized ownership.
    for user in users:
        policy_scopes(db, user.id)
    if not users:
        policy_scopes(db, -1)
    for source in db.scalars(select(SourceObject).where(SourceObject.storage_key.is_not(None))):
        blob = db.scalar(select(SourceBlob).where(
            SourceBlob.storage_key == source.storage_key, SourceBlob.user_id == source.user_id))
        if blob is None or len(blob.content) != source.byte_size or sha256(blob.content).hexdigest() != source.sha256_digest:
            raise ValueError('Original source integrity check failed')
    return {'verified': True, 'heads': info['heads'], 'users': len(users), 'erasures': len(info['erasures'])}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['info', 'verify', 'upgrade', 'reconcile'])
    parser.add_argument('--database', default='p_insight')
    args = parser.parse_args()
    url = database_url(args.database, writable=args.command in {'upgrade', 'reconcile'})
    if args.command == 'upgrade':
        # Alembic's env reads Settings, not a caller-supplied URL. This process is
        # one-shot and the only permitted alternate target is our quarantine DB.
        settings.DATABASE_URL = url.render_as_string(hide_password=False)
        command.upgrade(migration_config(), 'head')
        print(json.dumps({'upgraded': True}))
        return
    engine = create_engine(url, connect_args={'connect_timeout': 5})
    try:
        with Session(engine) as db, db.begin():
            if args.command == 'reconcile':
                content = sys.stdin.buffer.read(MAX_LEDGER_BYTES + 1)
                if len(content) > MAX_LEDGER_BYTES:
                    raise ValueError('Local erasure journal is too large')
                reconcile_erasures(db, validate_ledger(json.loads(content)))
                result = verify(db)
            else:
                result = information(db) if args.command == 'info' else verify(db)
        print(json.dumps(result, sort_keys=True))
    finally:
        engine.dispose()


if __name__ == '__main__':
    main()
