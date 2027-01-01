from pathlib import Path
from alembic import op
revision='003'
down_revision='002'

def upgrade():
    sql=(Path(__file__).resolve().parents[1]/'upgrade.sql').read_text()
    for statement in sql.split(';'):
        if statement.strip():op.get_bind().exec_driver_sql(statement)

def downgrade():
    raise RuntimeError('Restore a verified backup to a separate branch to preserve history.')
