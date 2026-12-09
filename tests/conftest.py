import os
from pathlib import Path

import pytest

from daol_mes.config import load_settings

DAOL_MES_TEST_DB_URL = os.environ.get(
    "DAOL_MES_TEST_DB_URL", "postgresql+psycopg://daol:daol@localhost:5432/daol_mes_test"
)

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def settings():
    return load_settings(ROOT / "config.example.toml")
