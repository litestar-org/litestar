import logging
import os
import secrets
from collections.abc import Generator

import pytest

os.environ.setdefault("JWT_SECRET", secrets.token_hex())


@pytest.fixture(autouse=True)
def disable_httpx_logging() -> Generator[None, None, None]:
    # ensure that httpx logging is not interfering with our test client
    httpx_logger = logging.getLogger("httpx")
    initial_level = httpx_logger.level
    httpx_logger.setLevel(logging.WARNING)
    yield
    httpx_logger.setLevel(initial_level)
