"""Route generic executive decisions to Governor and regulatory decisions to Council."""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        DELETE FROM role_permissions rp
        USING roles r
        WHERE rp.role_id = r.id
          AND r.key = 'minister'
          AND rp.permission_key = 'decision.approve'
        """
    )


def downgrade() -> None:
    op.execute(
        """
        INSERT INTO role_permissions (role_id, permission_key)
        SELECT r.id, 'decision.approve'
        FROM roles r
        JOIN permissions p ON p.key = 'decision.approve'
        WHERE r.key = 'minister'
        ON CONFLICT DO NOTHING
        """
    )
