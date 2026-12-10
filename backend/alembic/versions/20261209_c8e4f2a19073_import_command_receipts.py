"""Atomic retry receipts for canonical and compatibility import commands."""
from alembic import op
import sqlalchemy as sa

revision = 'c8e4f2a19073'
down_revision = 'b7d9e3a1f602'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'import_commands',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('owner_scope', sa.String(32), nullable=False),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id'), nullable=True),
        sa.Column('command_key', sa.String(128), nullable=False),
        sa.Column('fingerprint', sa.String(64), nullable=False),
        sa.Column('portfolio_id', sa.Integer(), sa.ForeignKey('portfolios.id', ondelete='SET NULL'), nullable=True),
        sa.Column('revision_id', sa.Integer(), nullable=True),
        sa.Column('result', sa.JSON(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint('owner_scope', 'command_key', name='uq_import_command_scope_key'),
    )
    op.create_index('ix_import_commands_user_id', 'import_commands', ['user_id'])
    op.create_index('ix_import_commands_portfolio_id', 'import_commands', ['portfolio_id'])


def downgrade():
    op.drop_table('import_commands')
