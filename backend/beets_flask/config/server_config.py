"""Server configuration for the app.

We have different configurations classes for
different environments further you may create
a custom configuration class for your own needs.

The configuration classes are parsed by `init_server_config`.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

from ..logger import log

if TYPE_CHECKING:
    from collections.abc import Mapping

cwd = os.getcwd()


class ServerConfig:
    DEBUG = False
    TESTING = False

    # If the database should be reset on start
    # Useful for development
    RESET_DB_ON_START = False

    # If errors should be thrown or
    # caught and logged
    # Enable for production!
    PROPAGATE_EXCEPTIONS = False

    # Database URI
    DATABASE_URI = "sqlite:///beets-flask-sqlite.db"

    # Folder where the frontend build resources are stored
    # FIXME: 2025-06-04 likely we only need this in production.
    FRONTEND_DIST_DIR = "../frontend/dist/"

    # For file uploads
    MAX_CONTENT_LENGTH = 2 * 1024 * 1024 * 1024  # 2 GB

    # Not sure if this is even used!
    SECRET_KEY = "secret"

    def as_dict(self) -> dict:
        return {
            "DEBUG": ServerConfig.DEBUG,
            "TESTING": ServerConfig.TESTING,
            "RESET_DB_ON_START": ServerConfig.RESET_DB_ON_START,
            "PROPAGATE_EXCEPTIONS": ServerConfig.PROPAGATE_EXCEPTIONS,
            "DATABASE_URI": ServerConfig.DATABASE_URI,
            "SECRET_KEY": ServerConfig.SECRET_KEY,
        }

    def __getitem__(self, key):
        return getattr(self, key)


# A file database, because sessions use the regular pool and may be open
# concurrently. The directory is removed when the test session tears down.
testing_db_dir = Path(tempfile.mkdtemp(prefix="beets-flask-test-"))


class Testing(ServerConfig):
    TESTING = True
    # The path matters to the migration helper, which derives a backup file name
    # from it.
    DATABASE_URI = f"sqlite:///{testing_db_dir / 'test.db'}"


class DevelopmentLocal(ServerConfig):
    RESET_DB_ON_START = True
    DEBUG = True
    DATABASE_URI = f"sqlite:///{cwd}/beets-flask-sqlite.db"


class DevelopmentDocker(ServerConfig):
    DATABASE_URI = (
        f"sqlite:////{os.getenv('BEETSFLASKDIR')}/beets-flask-sqlite.db?timeout=5"
    )
    DEBUG = True


# production
class DeploymentDocker(DevelopmentDocker):
    DEBUG = False
    TESTING = False
    PROPAGATE_EXCEPTIONS = True
    FRONTEND_DIST_DIR = "/repo/frontend/dist/"


def init_server_config(input_config: str | ServerConfig | None = None) -> ServerConfig:
    global config

    if isinstance(input_config, ServerConfig):
        config = input_config
    else:
        if input_config is None:
            input_config = os.environ.get("IB_SERVER_CONFIG", "dev_local")
        switch: Mapping[str, type[ServerConfig]] = {
            "dev_local": DevelopmentLocal,
            "dev_docker": DevelopmentDocker,
            "test": Testing,
            "prod": DeploymentDocker,
        }
        if isinstance(input_config, str) and input_config not in switch:
            raise ValueError(f"Invalid config: {config}")
        log.debug(f"Using config: {input_config}")
        # we still have to initalize!
        config = switch[input_config]()

    return config


config: ServerConfig | None = None


def get_server_config() -> ServerConfig:
    global config
    if not config:
        config = init_server_config()
    return config
