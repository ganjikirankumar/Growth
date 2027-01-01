from alembic import op

revision='002'
down_revision='001'

def upgrade():
    op.execute("""CREATE TABLE IF NOT EXISTS sandbox_authenticators (
 uid TEXT PRIMARY KEY REFERENCES users(id),secret TEXT NOT NULL,last_step BIGINT NOT NULL);""")

def downgrade():
    raise RuntimeError('Preserve enrolled authenticators. Restore from a backup instead.')
