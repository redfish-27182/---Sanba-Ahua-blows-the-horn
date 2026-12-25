"""Add local Email/password credentials to the existing authentication tables."""

from alembic import op
import sqlalchemy as sa


revision = "0007_email_password_auth"
down_revision = "0006_create_authentication"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 既有帳號一律先設為一般使用者，保留原有帳號資料。
    op.add_column(
        "users",
        sa.Column("role", sa.String(length=16), nullable=False, server_default="user"),
    )
    op.create_table(
        "user_password_credentials",
        sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("password_hash", sa.String(length=512), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table("user_password_credentials")
    op.drop_column("users", "role")
