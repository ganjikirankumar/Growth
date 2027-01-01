from pathlib import Path
from alembic import op

revision='004'
down_revision='003'

def upgrade():
    sql=(Path(__file__).resolve().parents[1]/'mobile.sql').read_text()
    for statement in sql.split(';'):
        if statement.strip():op.get_bind().exec_driver_sql(statement)

def downgrade():
    raise RuntimeError('Mobile identities must be retained. Restore a verified backup separately.')
