"""Classify portfolio data origin without inferring real positions.

Revision ID: 9c6e8f4a2b11
Revises: 45d4a61c924e
"""

from alembic import op
import sqlalchemy as sa

revision = "9c6e8f4a2b11"
down_revision = "45d4a61c924e"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("portfolios") as batch_op:
        batch_op.add_column(sa.Column(
            "data_classification", sa.String(24), nullable=False,
            server_default="unknown",
        ))
        batch_op.create_check_constraint(
            "ck_portfolio_data_classification",
            "data_classification IN ('synthetic', 'user_supplied', 'broker_reported', 'unknown')",
        )
    op.execute("UPDATE portfolios SET data_classification = 'synthetic' WHERE source = 'mock'")


def downgrade():
    with op.batch_alter_table("portfolios") as batch_op:
        batch_op.drop_constraint("ck_portfolio_data_classification", type_="check")
        batch_op.drop_column("data_classification")
