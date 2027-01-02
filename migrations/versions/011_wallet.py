from pathlib import Path
from alembic import op
revision='011'
down_revision='010'

def upgrade():
    for sql in (Path(__file__).resolve().parents[1]/'wallet.sql').read_text().split(';'):
        if sql.strip():op.get_bind().exec_driver_sql(sql)

def downgrade():
    raise RuntimeError('Keep wallet records.')
