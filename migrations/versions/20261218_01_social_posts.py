"""Remember completed social-post analysis, including zero-result posts."""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql
from alembic import op
revision = "20261218_01"
down_revision = "20260825_01"
branch_labels = None
depends_on = None

def upgrade():
    op.create_table(
        "social_post_analyses",
        sa.Column("platform", sa.Text(), primary_key=True),
        sa.Column("post_id", sa.Text(), primary_key=True),
        sa.Column("reference", sa.Text(), nullable=False),
        sa.Column("parsed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("result_count", sa.Integer(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("draft", postgresql.JSONB()),
        sa.CheckConstraint("result_count >= 0"),
    )

def downgrade():
    op.drop_table("social_post_analyses")
