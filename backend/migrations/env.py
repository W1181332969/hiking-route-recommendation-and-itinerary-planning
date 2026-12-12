from alembic import context

from app.config import Settings
from app.persistence.database import database_engine
from app.persistence.models import Base


def run_migrations(engine):
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata)
        with context.begin_transaction():
            context.run_migrations()


engine = context.config.attributes.get("engine")
if engine is None:
    engine = database_engine(Settings.from_environment().database)
    try:
        run_migrations(engine)
    finally:
        engine.dispose()
else:
    run_migrations(engine)
