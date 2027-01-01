from alembic import op
from pathlib import Path
revision='001'
down_revision=None

def upgrade():
    folder=Path(__file__).resolve().parent.parent
    for f in ('schema.sql','postgres.sql'):
        sql=(folder/f).read_text().replace('VIEW IF NOT EXISTS','OR REPLACE VIEW')
        for statement in sql.strip().split(';\n'):
            op.get_bind().exec_driver_sql(statement)

def downgrade():
    raise RuntimeError('Preserve financial history. Restore a verified backup on a separate branch.')
