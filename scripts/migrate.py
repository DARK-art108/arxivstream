"""Run Alembic migrations with the configured database URL."""

from __future__ import annotations

import argparse
import os

from alembic import command
from alembic.config import Config


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("revision", nargs="?", default="head")
    parser.add_argument("--downgrade", action="store_true")
    args = parser.parse_args()

    config = Config("alembic.ini")
    database_url = os.environ.get("ARXIVSTREAM_DATABASE__URL") or os.environ.get("DATABASE_URL")
    if database_url:
        config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    if args.downgrade:
        command.downgrade(config, args.revision)
    else:
        command.upgrade(config, args.revision)


if __name__ == "__main__":
    main()
