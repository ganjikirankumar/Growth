from pathlib import Path
from alembic import op

revision='007'
down_revision='006'

def upgrade():
    sql=(Path(__file__).resolve().parents[1]/'sales.sql').read_text(encoding='utf8')
    for statement in sql.split(';'):
        if statement.strip():op.get_bind().exec_driver_sql(statement)

def downgrade():
    raise RuntimeError('Preserve order and settlement records.')
