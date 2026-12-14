from sqlalchemy import select
import pytest

from app.core.config import settings
from app.core.security import build_demo_password_hash
from app.models import User
from app.seed import main as seed_main, seed_demo_users


def test_seed_demo_users_is_idempotent(session_factory):
    with session_factory() as session:
        created_users = seed_demo_users(session)
        assert len(created_users) == 3

        created_again = seed_demo_users(session)
        assert len(created_again) == 3

        persisted_users = list(session.scalars(select(User).order_by(User.id)))
        assert len(persisted_users) == 3
        assert [user.email for user in persisted_users] == [
            "vinh@example.com",
            "my@example.com",
            "ly@example.com",
        ]


def test_seed_and_demo_password_refuse_to_run_in_production(session_factory, monkeypatch):
    monkeypatch.setattr(settings, "environment", "production", raising=False)

    with pytest.raises(RuntimeError, match="production"):
        build_demo_password_hash()

    with session_factory() as session:
        with pytest.raises(RuntimeError, match="production"):
            seed_demo_users(session)

    with pytest.raises(RuntimeError, match="production"):
        seed_main()
