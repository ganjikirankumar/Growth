from pathlib import Path
from alembic import op

revision='008'
down_revision='007'

def upgrade():
    sql=(Path(__file__).resolve().parents[1]/'fulfilment.sql').read_text(encoding='utf-8-sig')
    for statement in sql.split(';'):
        if statement.strip():op.get_bind().exec_driver_sql(statement)

    # Prior references retain the original Payment Page. New orders use the Orders API.
    op.get_bind().exec_driver_sql("UPDATE hosted_catalog SET page='api:GDG01' WHERE product='GDG01' AND page IS NULL AND price=19900")

def downgrade():
    raise RuntimeError('Preserve provider references and shipping records.')
