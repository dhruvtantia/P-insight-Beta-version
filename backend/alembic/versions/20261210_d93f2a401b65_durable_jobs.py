"""Revision-owned jobs, transactional outbox and idempotent stage effects."""
from alembic import op
from datetime import datetime, timezone
import sqlalchemy as sa

revision = 'd93f2a401b65'
down_revision = 'c8e4f2a19073'
branch_labels = None
depends_on = None

_STATE = "state IN ('queued','running','retrying','succeeded','partial','failed','cancelled','superseded')"


def owner():
    return sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id'), nullable=False)


def revision_id():
    return sa.Column('revision_id', sa.Integer(), sa.ForeignKey('portfolio_revisions.id', ondelete='CASCADE'), nullable=False)


def job_id():
    return sa.Column('job_id', sa.Integer(), sa.ForeignKey('durable_jobs.id', ondelete='CASCADE'), nullable=False)


def stamp(name, nullable=True):
    return sa.Column(name, sa.DateTime(timezone=True), nullable=nullable)


def upgrade():
    op.create_table('durable_jobs', sa.Column('id', sa.Integer(), primary_key=True), owner(), revision_id(),
        sa.Column('portfolio_id', sa.Integer(), sa.ForeignKey('portfolios.id', ondelete='CASCADE'), nullable=False),
        sa.Column('run_number', sa.Integer(), nullable=False), sa.Column('retry_parent_id', sa.Integer()),
        sa.Column('command_key', sa.String(128), nullable=False), sa.Column('state', sa.String(16), nullable=False),
        sa.Column('attempts', sa.Integer(), nullable=False), stamp('available_at', False),
        sa.Column('lease_token', sa.String(32)), stamp('lease_expires_at'), stamp('heartbeat_at'),
        stamp('dispatched_at'), stamp('created_at', False), stamp('started_at'), stamp('finished_at'),
        sa.Column('reason', sa.String(64)),
        sa.UniqueConstraint('revision_id', 'run_number', name='uq_job_revision_run'),
        sa.UniqueConstraint('user_id', 'command_key', name='uq_job_owner_command'),
        sa.CheckConstraint(_STATE, name='ck_job_state'))
    op.create_table('job_stages', sa.Column('id', sa.Integer(), primary_key=True), job_id(), owner(), revision_id(),
        sa.Column('name', sa.String(24), nullable=False), sa.Column('ordinal', sa.Integer(), nullable=False),
        sa.Column('state', sa.String(16), nullable=False), sa.Column('attempts', sa.Integer(), nullable=False),
        stamp('started_at'), stamp('finished_at'), sa.Column('reason', sa.String(64)), sa.Column('result', sa.JSON()),
        sa.UniqueConstraint('job_id', 'name', name='uq_stage_job_name'), sa.CheckConstraint(_STATE, name='ck_stage_state'))
    op.create_table('job_outbox', sa.Column('id', sa.Integer(), primary_key=True), job_id(), owner(), revision_id(),
        stamp('created_at', False), stamp('dispatched_at'), sa.Column('attempts', sa.Integer(), nullable=False),
        sa.UniqueConstraint('job_id', name='uq_outbox_job'))
    op.create_table('job_observations', sa.Column('id', sa.Integer(), primary_key=True), job_id(), owner(), revision_id(),
        sa.Column('stage_id', sa.Integer(), sa.ForeignKey('job_stages.id', ondelete='CASCADE'), nullable=False),
        sa.Column('subject', sa.String(64), nullable=False), sa.Column('payload', sa.JSON(), nullable=False),
        stamp('created_at', False), sa.UniqueConstraint('stage_id', 'subject', name='uq_observation_stage_subject'))
    for table, columns in {
        'durable_jobs': ('user_id', 'portfolio_id', 'revision_id', 'state', 'available_at', 'lease_expires_at'),
        'job_stages': ('job_id', 'user_id'), 'job_outbox': ('job_id', 'user_id'),
        'job_observations': ('job_id', 'user_id', 'revision_id'),
    }.items():
        for column in columns:
            op.create_index(f'ix_{table}_{column}', table, [column])
    _recover_pending_w4_imports()


def _recover_pending_w4_imports():
    # Recover only work that W4 explicitly promised to start. Missing jobs on
    # disabled imports or legacy snapshots must not opt owners into new work.
    connection = op.get_bind()
    metadata = sa.MetaData()
    tables = {name: sa.Table(name, metadata, autoload_with=connection) for name in (
        'portfolios', 'holdings', 'import_commands', 'durable_jobs', 'job_stages', 'job_outbox',
    )}
    portfolios, holdings, receipts = (tables[name] for name in ('portfolios', 'holdings', 'import_commands'))
    jobs, stages, outbox = (tables[name] for name in ('durable_jobs', 'job_stages', 'job_outbox'))
    candidates = connection.execute(sa.select(receipts).join(portfolios, sa.and_(
        portfolios.c.id == receipts.c.portfolio_id, portfolios.c.user_id == receipts.c.user_id,
        portfolios.c.active_revision_id == receipts.c.revision_id,
    )).where(receipts.c.user_id.is_not(None), sa.exists(sa.select(holdings.c.id).where(
        holdings.c.portfolio_id == portfolios.c.id, holdings.c.enrichment_status == 'pending',
    )))).mappings().all()
    for receipt in candidates:
        result = receipt['result'] or {}
        response = result.get('response', {})
        if response.get('enrichment_started') is not True:
            continue
        exists = connection.scalar(sa.select(jobs.c.id).where(jobs.c.revision_id == receipt['revision_id']))
        if exists:
            continue
        now = datetime.now(timezone.utc)
        owned = dict(user_id=receipt['user_id'], revision_id=receipt['revision_id'])
        job = connection.execute(jobs.insert().values(**owned, portfolio_id=receipt['portfolio_id'],
            command_key=f"revision:{receipt['revision_id']}:initial", state='queued', run_number=1,
            attempts=0, available_at=now, created_at=now)).inserted_primary_key[0]
        connection.execute(stages.insert(), [dict(**owned, job_id=job, name=name, ordinal=index,
            state='queued', attempts=0) for index, name in enumerate(('enrichment', 'prices', 'history', 'finalize'))])
        connection.execute(outbox.insert().values(**owned, job_id=job, created_at=now, attempts=0))
        response = {**response, 'enrichment_started': False, 'job_queued': True,
                    'job_id': job, 'revision_id': receipt['revision_id']}
        connection.execute(receipts.update().where(receipts.c.id == receipt['id']).values(
            result={**result, 'response': response}))


def downgrade():
    for table in ('job_observations', 'job_outbox', 'job_stages', 'durable_jobs'):
        op.drop_table(table)
