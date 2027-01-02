from pathlib import Path
from alembic import op

revision='006'
down_revision='005'

def upgrade():
    sql=(Path(__file__).resolve().parents[1]/'manual.sql').read_text()
    for statement in sql.split(';'):
        if statement.strip():op.get_bind().exec_driver_sql(statement)

def downgrade():
    raise RuntimeError('Retain manual withdrawal history.')

