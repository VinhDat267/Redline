import shutil

from sqlalchemy import select
import pytest

from app.core.config import BACKEND_ROOT, settings
from app.core.security import build_demo_password_hash
from app.models import ProjectMember, User
from app.seed import main as seed_main, seed_demo_users
from app.services.demo import seed_demo_workspace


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
            "reviewer@example.com",
            "viewer@example.com",
        ]


def test_seed_demo_workspace_gives_demo_users_owner_reviewer_and_viewer_roles(
    session_factory, monkeypatch, tmp_path
):
    uploads_dir = BACKEND_ROOT / "uploads" / "pytest-demo-workspace" / tmp_path.name
    shutil.rmtree(uploads_dir, ignore_errors=True)
    monkeypatch.setattr("app.services.demo.settings.uploads_dir", str(uploads_dir))

    try:
        with session_factory() as session:
            users = seed_demo_users(session)
            result = seed_demo_workspace(session, users[0], demo_users=users)
            roles = {
                member.user_id: member.role
                for member in session.scalars(
                    select(ProjectMember).where(ProjectMember.project_id == result["project"].id)
                )
            }

            assert roles == {
                users[0].id: "owner",
                users[1].id: "reviewer",
                users[2].id: "viewer",
            }
    finally:
        shutil.rmtree(uploads_dir, ignore_errors=True)


def test_seed_and_demo_password_refuse_to_run_in_production(session_factory, monkeypatch):
    monkeypatch.setattr(settings, "environment", "production", raising=False)

    with pytest.raises(RuntimeError, match="production"):
        build_demo_password_hash()

    with session_factory() as session:
        with pytest.raises(RuntimeError, match="production"):
            seed_demo_users(session)

    with pytest.raises(RuntimeError, match="production"):
        seed_main()
