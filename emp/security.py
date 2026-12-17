"""Session authentication and role-based access control helpers."""

from __future__ import annotations

from functools import wraps
from typing import Any, Callable

from flask import g, redirect, render_template, session, url_for

from emp.storage import get_db


def load_logged_in_account() -> None:
    """Populate g.account (and role profile) for the current session."""
    account_id = session.get("account_id")
    if account_id is None:
        g.account = None
        g.examiner_profile = None
        g.student_profile = None
        return

    db = get_db()
    account = db.execute(
        "SELECT * FROM accounts WHERE id = ?", (account_id,)
    ).fetchone()

    if account is None or not account["is_active"]:
        session.clear()
        g.account = None
        g.examiner_profile = None
        g.student_profile = None
        return

    g.account = account
    g.examiner_profile = None
    g.student_profile = None

    if account["role"] == "examiner":
        g.examiner_profile = db.execute(
            "SELECT * FROM examiners WHERE account_id = ?", (account["id"],)
        ).fetchone()
    elif account["role"] == "student":
        g.student_profile = db.execute(
            "SELECT * FROM students WHERE account_id = ?", (account["id"],)
        ).fetchone()


def sign_in_account(account_id: int, role: str) -> None:
    """Persist authenticated account in Flask session."""
    session.clear()
    session["account_id"] = account_id
    session["role"] = role


def sign_out_account() -> None:
    """Clear the active session."""
    session.clear()


def require_roles(*allowed_roles: str) -> Callable[..., Any]:
    """Restrict a view to authenticated accounts holding one of the allowed roles."""

    def decorator(view_fn: Callable[..., Any]) -> Callable[..., Any]:
        @wraps(view_fn)
        def wrapped(*args: Any, **kwargs: Any) -> Any:
            if g.account is None:
                return redirect(url_for("auth.login"))

            if allowed_roles and g.account["role"] not in allowed_roles:
                return render_template("errors/403.html"), 403

            if g.account["role"] == "examiner":
                profile = g.examiner_profile
                if profile is None or profile["approval_status"] != "Approved":
                    return redirect(url_for("auth.examiner_status"))

            return view_fn(*args, **kwargs)

        return wrapped

    return decorator
