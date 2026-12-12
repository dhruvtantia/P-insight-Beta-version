"""Durable local account effects, private artifacts and erasure ledger."""
from alembic import op
import sqlalchemy as sa

revision = 'f23c619d830b'
down_revision = 'e14b508c729a'
branch_labels = None
depends_on = None


def upgrade():
    for column in (
        sa.Column('attempts', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('lease_token', sa.String(32)),
        sa.Column('lease_expires_at', sa.DateTime(timezone=True)),
        sa.Column('available_at', sa.DateTime(timezone=True)),
        sa.Column('finished_at', sa.DateTime(timezone=True)),
        sa.Column('reason', sa.String(64)),
    ):
        op.add_column('account_requests', column)
    # W2 never performed effects. Its legacy processing markers have no lease
    # and must be made claimable; historical terminal metadata gets a TTL anchor.
    op.execute("UPDATE account_requests SET status='pending' WHERE status='processing'")
    op.execute("UPDATE account_requests SET finished_at=created_at WHERE status IN ('complete','failed')")
    def owner():
        return sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id'), nullable=False)
    def request():
        return sa.Column('request_id', sa.Integer(), sa.ForeignKey('account_requests.id', ondelete='CASCADE'), nullable=False)
    op.create_table('account_command_receipts', sa.Column('id', sa.Integer(), primary_key=True),
                    owner(), sa.Column('command_key', sa.String(128), nullable=False),
                    sa.Column('operation', sa.String(64), nullable=False), request())
    op.create_index('uq_account_owner_command', 'account_command_receipts', ['user_id', 'command_key'], unique=True)
    op.create_table('account_exports', sa.Column('id', sa.Integer(), primary_key=True), owner(), request(),
                    sa.Column('content', sa.LargeBinary(), nullable=False),
                    sa.Column('sha256_digest', sa.String(64), nullable=False),
                    sa.Column('byte_size', sa.Integer(), nullable=False),
                    sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
                    sa.UniqueConstraint('request_id'))
    op.create_index('ix_account_exports_expires_at', 'account_exports', ['expires_at'])
    op.create_table('account_erasures', sa.Column('subject_digest', sa.String(64), primary_key=True), owner(),
                    sa.Column('erased_at', sa.DateTime(timezone=True), nullable=False), sa.UniqueConstraint('user_id'))
    op.create_table('account_audit', sa.Column('id', sa.Integer(), primary_key=True), owner(), request(),
                    sa.Column('event', sa.String(32), nullable=False),
                    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False))
    for table in ('account_command_receipts', 'account_exports', 'account_audit'):
        op.create_index('ix_' + table + '_user_id', table, ['user_id'])


def downgrade():
    # Schema-only rollback is safe before erasure. Never discard a restore barrier.
    if op.get_bind().scalar(sa.text('SELECT count(*) FROM account_erasures')):
        raise RuntimeError('Erasure ledger exists; restore in quarantine and reconcile before rollback')
    for table in ('account_audit', 'account_exports', 'account_command_receipts', 'account_erasures'):
        op.drop_table(table)
    for name in ('reason', 'finished_at', 'available_at', 'lease_expires_at', 'lease_token', 'attempts'):
        op.drop_column('account_requests', name)
