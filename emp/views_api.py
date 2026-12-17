"""Read-only JSON API endpoints for examinations, examiners, students, and bookings."""

from __future__ import annotations

from flask import Blueprint, g, jsonify

from emp.storage import get_db

api_bp = Blueprint("api", __name__, url_prefix="/api/v1")


def _row_list(rows) -> list[dict]:
    return [dict(r) for r in rows]


@api_bp.route("/examinations")
def list_examinations():
    db = get_db()
    rows = db.execute(
        """
        SELECT ex.id, ex.title, ex.exam_type, ex.duration_minutes, ex.max_marks,
               ex.slot_creation_start, ex.slot_creation_end,
               ex.booking_start, ex.booking_end, ex.status, ex.results_published,
               c.code AS course_code, c.title AS course_title
        FROM examinations ex
        JOIN courses c ON c.id = ex.course_id
        ORDER BY ex.id DESC
        """
    ).fetchall()
    return jsonify({"examinations": _row_list(rows)})


@api_bp.route("/examiners")
def list_examiners():
    if g.account is None or g.account["role"] != "admin":
        return jsonify({"error": "Admin access required"}), 403
    db = get_db()
    rows = db.execute(
        """
        SELECT e.id, e.employee_code, e.department, e.designation, e.approval_status,
               a.full_name, a.email
        FROM examiners e
        JOIN accounts a ON a.id = e.account_id
        ORDER BY e.id DESC
        """
    ).fetchall()
    return jsonify({"examiners": _row_list(rows)})


@api_bp.route("/students")
def list_students():
    if g.account is None or g.account["role"] != "admin":
        return jsonify({"error": "Admin access required"}), 403
    db = get_db()
    rows = db.execute(
        """
        SELECT s.id, s.roll_number, s.program, s.semester, a.full_name, a.email
        FROM students s
        JOIN accounts a ON a.id = s.account_id
        ORDER BY s.id DESC
        """
    ).fetchall()
    return jsonify({"students": _row_list(rows)})


@api_bp.route("/bookings")
def list_bookings():
    if g.account is None:
        return jsonify({"error": "Authentication required"}), 401
    db = get_db()
    base_sql = """
        SELECT b.id, b.status, b.booked_at, b.reschedule_note,
               s.roll_number, sa.full_name AS student_name,
               ex.title AS examination_title, sl.slot_date, sl.start_time, sl.end_time
        FROM bookings b
        JOIN students s ON s.id = b.student_id
        JOIN accounts sa ON sa.id = s.account_id
        JOIN exam_slots sl ON sl.id = b.slot_id
        JOIN examinations ex ON ex.id = sl.examination_id
    """
    if g.account["role"] == "admin":
        rows = db.execute(base_sql + " ORDER BY b.id DESC").fetchall()
    elif g.account["role"] == "examiner" and g.examiner_profile is not None:
        rows = db.execute(
            base_sql + " WHERE sl.examiner_id = ? ORDER BY b.id DESC",
            (g.examiner_profile["id"],),
        ).fetchall()
    elif g.account["role"] == "student" and g.student_profile is not None:
        rows = db.execute(
            base_sql + " WHERE b.student_id = ? ORDER BY b.id DESC",
            (g.student_profile["id"],),
        ).fetchall()
    else:
        rows = []

    return jsonify({"bookings": _row_list(rows)})
