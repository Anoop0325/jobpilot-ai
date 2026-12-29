import os
import secrets
import shutil
import tempfile
from pathlib import Path

# TEST_DATABASE_URL must point at a disposable database: every table is emptied between tests.
_tmp = tempfile.TemporaryDirectory()
os.environ["JOBPILOT_DATABASE_URL"] = os.environ.get("TEST_DATABASE_URL", f"sqlite:///{_tmp.name}/test.db")
os.environ["JOBPILOT_STORAGE_DIR"] = f"{_tmp.name}/files"
os.environ["JOBPILOT_ENV"] = "development"
os.environ["JOBPILOT_ALLOWED_ORIGINS"] = '["http://localhost:3000"]'

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient

from app.config import settings
from app.db import SessionLocal
from app.main import app
from app.models import Base, Role, User
from app.security import hash_password, login_throttle

PASSWORD = secrets.token_urlsafe(16)
PASSWORD_HASH = hash_password(PASSWORD)


@pytest.fixture(scope="session")
def alembic_config():
    return Config(str(Path(__file__).parent.parent / "alembic.ini"))


@pytest.fixture(scope="session", autouse=True)
def migrated(alembic_config):
    command.upgrade(alembic_config, "head")


@pytest.fixture
def db():
    with SessionLocal() as session:
        yield session


@pytest.fixture(autouse=True)
def clean(migrated):
    yield
    login_throttle._failures.clear()
    shutil.rmtree(settings.storage_dir, ignore_errors=True)
    with SessionLocal() as session:
        for table in reversed(Base.metadata.sorted_tables):
            session.execute(table.delete())
        session.commit()


@pytest.fixture
def login(db):
    def _login(role: Role) -> TestClient:
        email = f"{role.value.lower()}@example.com"
        db.add(User(email=email, password_hash=PASSWORD_HASH, role=role))
        db.commit()
        client = TestClient(app)
        assert client.post("/api/auth/login", json={"email": email, "password": PASSWORD}).status_code == 200
        return client
    return _login


@pytest.fixture
def admin(login):
    return login(Role.ADMIN)
