from alembic import context
from sqlalchemy import create_engine
from quality_platform.db import Base
from quality_platform.settings import settings

with create_engine(settings().database_url).connect() as connection:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()
