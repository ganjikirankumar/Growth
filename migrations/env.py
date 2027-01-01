from alembic import context
from sqlalchemy import create_engine
from config import URL

if not URL.startswith(('postgresql://','postgres://')):
    raise RuntimeError('Neon DATABASE_URL required. Use flask init for SQLite.')
engine=create_engine('postgresql+psycopg://'+URL.split('://',1)[1])
with engine.connect() as conn:
    context.configure(connection=conn)
    with context.begin_transaction():
        context.run_migrations()
