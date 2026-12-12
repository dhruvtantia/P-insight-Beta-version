"""Order account lifecycle transactions before owner locks without row upgrades."""
from hashlib import sha256
from sqlalchemy import text


def subject_digest(subject):
    return sha256(('pinsight-account:' + subject).encode()).hexdigest()


def account_barrier(db, subject, *, exclusive=False):
    if db.bind.dialect.name == 'postgresql':
        from app.services.import_lock import _database_budgets
        _database_budgets(db)
        key = int.from_bytes(bytes.fromhex(subject_digest(subject))[:8], 'big', signed=True)
        function = 'pg_advisory_xact_lock' if exclusive else 'pg_advisory_xact_lock_shared'
        db.execute(text('SELECT ' + function + '(:key)'), {'key': key})
