import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from app.core.rate_limit import reset_rate_limits
from app.core.security import hash_password
from app.db.session import engine, get_db
from app.main import app
from app.models.staff import StaffMember
from app.models.user import User, UserRole


@pytest.fixture(autouse=True)
def _fresh_rate_limits():
    # Every test logs in from the same fake IP; without this the login limiter would trip.
    reset_rate_limits()
    yield
    reset_rate_limits()


@pytest.fixture()
def db_session():
    connection = engine.connect()
    transaction = connection.begin()
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=connection)
    session = TestingSessionLocal()

    def override_get_db():
        yield session

    app.dependency_overrides[get_db] = override_get_db
    try:
        yield session
    finally:
        app.dependency_overrides.pop(get_db, None)
        session.close()
        transaction.rollback()
        connection.close()


@pytest.fixture()
def client(db_session):
    return TestClient(app)


def _make_user(db_session, email, role, name):
    obj = User(email=email, hashed_password=hash_password("hunter2"), full_name=name, role=role)
    db_session.add(obj)
    db_session.flush()
    return obj


def login_headers(client, user):
    login = client.post("/api/auth/login", json={"email": user.email, "password": "hunter2"})
    return {"Authorization": f"Bearer {login.json()['access_token']}"}


@pytest.fixture()
def user(db_session):
    """The device login used by tests (every login has full vet access)."""
    return _make_user(db_session, "vet@example.com", UserRole.VET, "Front Desk")


def make_staff(db_session, name):
    obj = StaffMember(name=name)
    db_session.add(obj)
    db_session.flush()
    return obj


def working_as_headers(client, base_headers, staff):
    r = client.post("/api/auth/working-as", json={"staff_id": str(staff.id)}, headers=base_headers)
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture(autouse=True)
def _reset_clinic_timezone():
    # The settings page can change the process-wide clinic timezone; never let it leak between tests.
    from app.core.clock import set_clinic_timezone

    set_clinic_timezone(None)
    yield
    set_clinic_timezone(None)


@pytest.fixture()
def auth_headers(client, user):
    return login_headers(client, user)


@pytest.fixture()
def owner(db_session):
    from app.models.owner import Owner

    obj = Owner(first_name="Jane", last_name="Doe", email="jane@example.com", phone="+60123456789")
    db_session.add(obj)
    db_session.flush()
    return obj


@pytest.fixture()
def pet(db_session, owner):
    from app.models.pet import Pet

    obj = Pet(owner_id=owner.id, name="Rex", species="dog")
    db_session.add(obj)
    db_session.flush()
    return obj


@pytest.fixture()
def appointment(db_session, pet):
    from datetime import datetime, timedelta

    from app.core.clock import utc_now
    from app.models.appointment import Appointment

    obj = Appointment(pet_id=pet.id, scheduled_at=utc_now().replace(microsecond=0) + timedelta(days=3))
    db_session.add(obj)
    db_session.flush()
    return obj
