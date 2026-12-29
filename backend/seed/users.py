"""Create one demo account per role.

Public sign-up only creates vehicle owners, so engineers and managers come from here.
All four share the password in SEED_USER_PASSWORD (never hard-coded). Re-running updates
the accounts in place, so changing the variable and re-running resets the password.

    docker compose exec backend python -m seed.users
"""

import os
import sys
from dataclasses import dataclass

from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.database import get_session_factory
from app.core.enums import UserRole
from app.core.security import check_password_policy, hash_password
from app.modules.users.models import User


@dataclass(frozen=True)
class DemoUser:
    email: str
    full_name: str
    role: UserRole


DEMO_USERS: tuple[DemoUser, ...] = (
    DemoUser("owner@example.com", "Demo Vehicle Owner", UserRole.VEHICLE_OWNER),
    DemoUser("nav.engineer@example.com", "Demo Navigation Engineer", UserRole.NAVIGATION_ENGINEER),
    DemoUser("qa.engineer@example.com", "Demo QA Engineer", UserRole.QA_ENGINEER),
    DemoUser("manager@example.com", "Demo Engineering Manager", UserRole.ENGINEERING_MANAGER),
)


def seed_demo_users(db: Session, password: str) -> None:
    check_password_policy(password)
    password_hash = hash_password(password)
    rows = [
        {
            "email": user.email,
            "full_name": user.full_name,
            "role": user.role,
            "password_hash": password_hash,
        }
        for user in DEMO_USERS
    ]
    statement = insert(User).values(rows)
    db.execute(
        statement.on_conflict_do_update(
            index_elements=[User.email],
            set_={
                "full_name": statement.excluded.full_name,
                "role": statement.excluded.role,
                "password_hash": statement.excluded.password_hash,
                "is_active": True,
                "updated_at": func.now(),
            },
        )
    )


def main() -> int:
    password = os.environ.get("SEED_USER_PASSWORD", "")
    try:
        check_password_policy(password)
    except ValueError as exc:
        print(f"SEED_USER_PASSWORD is missing or invalid: {exc}", file=sys.stderr)
        return 1

    with get_session_factory()() as db:
        seed_demo_users(db, password)
        db.commit()

    for user in DEMO_USERS:
        print(f"{user.role.value:<22} {user.email}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
