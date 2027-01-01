from pathlib import Path
from alembic import op

revision='005'
down_revision='004'

def upgrade():
    sql=(Path(__file__).resolve().parents[1]/'guide.sql').read_text()
    for statement in sql.split(';'):
        if statement.strip():op.get_bind().exec_driver_sql(statement)

def downgrade():
    raise RuntimeError('Retain guide payment history.')
