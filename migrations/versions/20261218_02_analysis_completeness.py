"""Allow incomplete analyses to be retained without treating them as parsed."""
import sqlalchemy as sa
from alembic import op
revision = "20261218_02"
down_revision = "20261218_01"
branch_labels = None
depends_on = None

def upgrade():
    op.add_column("social_post_analyses", sa.Column("complete", sa.Boolean(), nullable=False, server_default=sa.true()))

def downgrade():
    op.drop_column("social_post_analyses", "complete")
