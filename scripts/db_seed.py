from __future__ import annotations

from kairosweave.config import Settings
from kairosweave.infra.db import EventRepository, build_engine, build_session_factory
from kairosweave.services.seeding import seed_events


def main() -> None:
    settings = Settings.from_env()
    engine = build_engine(settings.database_url)
    session_factory = build_session_factory(engine)

    with session_factory() as session:
        repository = EventRepository(session)
        inserted = seed_events(repository)
        session.commit()

    print(f"seeded_events={inserted}")


if __name__ == "__main__":
    main()
