from alembic import context

from cwp.db import connect
from cwp.models import Base

engine = connect()
with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()
engine.dispose()
