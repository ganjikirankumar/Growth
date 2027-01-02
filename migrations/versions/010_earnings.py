from pathlib import Path
from alembic import op
revision='010'
down_revision='009'

def upgrade():
    for sql in (Path(__file__).resolve().parents[1]/'earnings.sql').read_text().split(';'):
        if sql.strip():op.get_bind().exec_driver_sql(sql)

def downgrade():
    raise RuntimeError('Preserve real withdrawal history.')
