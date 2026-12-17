"""Student routes for browsing exams, booking/cancelling slots, results, and profile."""

from __future__ import annotations

import sqlite3

from flask import Blueprint, Response, flash, g, redirect, render_template, request, url_for

from emp.security import require_roles
from emp.services import can_cancel_booking, is_booking_active, now_str
from emp.storage import get_db

student_bp = Blueprint("student", __name__, url_prefix="/student")


@student_bp.route("/dashboard")
@require_roles("student")
def dashboard():
    db = get_db()
    student_id = g.student_profile["id"]

    available_exams = db.execute(
        """
        SELECT ex.*, c.code AS course_code, c.title AS course_title,
               (SELECT COUNT(*) FROM exam_slots sl
                WHERE sl.examination_id = ex.id AND sl.status = 'Available' AND sl.available_seats > 0) AS open_slot_count
        FROM examinations ex
        JOIN courses c ON c.id = ex.course_id
        WHERE ex.status IN ('Booking Open', 'Slot Creation')
        ORDER BY ex.booking_end
        """
    ).fetchall()

    available_slots_total = db.execute(
        """
        SELECT COUNT(*)
        FROM exam_slots sl
        JOIN examinations ex ON ex.id = sl.examination_id
        WHERE ex.status = 'Booking Open' AND sl.status = 'Available' AND sl.available_seats > 0
        """
    ).fetchone()[0]

    upcoming_bookings = db.execute(
        """
        SELECT b.*, sl.slot_date, sl.start_time, sl.end_time, sl.venue,
               ex.id AS exam_id, ex.title AS exam_title, ex.exam_type,
               c.code AS course_code, ea.full_name AS examiner_name
        FROM bookings b
        JOIN exam_slots sl ON sl.id = b.slot_id
        JOIN examinations ex ON ex.id = sl.examination_id
        JOIN courses c ON c.id = ex.course_id
        JOIN examiners e ON e.id = sl.examiner_id
        JOIN accounts ea ON ea.id = e.account_id
        WHERE b.student_id = ? AND b.status = 'Booked'
        ORDER BY sl.slot_date, sl.start_time
        """,
        (student_id,),
    ).fetchall()

    published_results = db.execute(
        """
        SELECT b.id AS booking_id, ex.title AS exam_title, ex.max_marks,
               c.code AS course_code, ev.total_marks, ev.remarks, ev.evaluated_at
        FROM bookings b
        JOIN exam_slots sl ON sl.id = b.slot_id
        JOIN examinations ex ON ex.id = sl.examination_id
        JOIN courses c ON c.id = ex.course_id
        JOIN evaluations ev ON ev.booking_id = b.id
        WHERE b.student_id = ? AND ex.results_published = 1
        ORDER BY ev.evaluated_at DESC
        """,
        (student_id,),
    ).fetchall()

    return render_template(
        "student/dashboard.html",
        available_exams=available_exams,
        available_slots_total=available_slots_total,
        upcoming_bookings=upcoming_bookings,
        published_results=published_results,
    )


@student_bp.route("/examinations")
@require_roles("student")
def examinations():
    db = get_db()
    student_id = g.student_profile["id"]

    q = request.args.get("q", "").strip()
    exam_type = request.args.get("exam_type", "").strip()
    course_id = request.args.get("course_id", type=int)
    status_filter = request.args.get("status", "").strip()

    sql = """
        SELECT ex.*, c.code AS course_code, c.title AS course_title,
               (SELECT COUNT(*) FROM exam_slots sl
                WHERE sl.examination_id = ex.id AND sl.status = 'Available' AND sl.available_seats > 0) AS open_slot_count,
               (SELECT b.id FROM bookings b
                JOIN exam_slots sl2 ON sl2.id = b.slot_id
                WHERE b.student_id = ? AND sl2.examination_id = ex.id AND b.status IN ('Booked', 'Completed')
                LIMIT 1) AS my_booking_id
        FROM examinations ex
        JOIN courses c ON c.id = ex.course_id
        WHERE ex.status != 'Draft'
    """
    params: list = [student_id]

    if q:
        sql += " AND (ex.title LIKE ? OR c.code LIKE ? OR c.title LIKE ?)"
        like = f"%{q}%"
        params.extend([like, like, like])
    if exam_type:
        sql += " AND ex.exam_type = ?"
        params.append(exam_type)
    if course_id:
        sql += " AND ex.course_id = ?"
        params.append(course_id)
    if status_filter:
        sql += " AND ex.status = ?"
        params.append(status_filter)

    sql += " ORDER BY CASE ex.status WHEN 'Booking Open' THEN 0 WHEN 'Slot Creation' THEN 1 ELSE 2 END, ex.id DESC"
    exam_rows = db.execute(sql, params).fetchall()
    courses = db.execute("SELECT id, code, title FROM courses WHERE status = 'Active' ORDER BY code").fetchall()

    return render_template(
        "student/examinations.html",
        examinations=exam_rows,
        courses=courses,
        q=q,
        exam_type=exam_type,
        course_id=course_id,
        status_filter=status_filter,
    )


@student_bp.route("/examinations/<int:exam_id>/slots")
@require_roles("student")
def exam_slots(exam_id: int):
    db = get_db()
    student_id = g.student_profile["id"]

    exam = db.execute(
        """
        SELECT ex.*, c.code AS course_code, c.title AS course_title
        FROM examinations ex
        JOIN courses c ON c.id = ex.course_id
        WHERE ex.id = ?
        """,
        (exam_id,),
    ).fetchone()
    if exam is None:
        flash("Examination not found.", "warning")
        return redirect(url_for("student.examinations"))

    booking_open, booking_reason = is_booking_active(exam)

    existing_booking = db.execute(
        """
        SELECT b.*, sl.slot_date, sl.start_time, sl.end_time
        FROM bookings b
        JOIN exam_slots sl ON sl.id = b.slot_id
        WHERE b.student_id = ? AND sl.examination_id = ? AND b.status IN ('Booked', 'Completed')
        LIMIT 1
        """,
        (student_id, exam_id),
    ).fetchone()

    slots = db.execute(
        """
        SELECT sl.*, ea.full_name AS examiner_name, e.department
        FROM exam_slots sl
        JOIN examiners e ON e.id = sl.examiner_id
        JOIN accounts ea ON ea.id = e.account_id
        WHERE sl.examination_id = ? AND sl.status != 'Cancelled'
        ORDER BY sl.slot_date, sl.start_time
        """,
        (exam_id,),
    ).fetchall()

    rubrics = db.execute(
        "SELECT * FROM rubric_criteria WHERE examination_id = ? ORDER BY id",
        (exam_id,),
    ).fetchall()

    return render_template(
        "student/exam_slots.html",
        exam=exam,
        slots=slots,
        rubrics=rubrics,
        booking_open=booking_open,
        booking_reason=booking_reason,
        existing_booking=existing_booking,
    )


@student_bp.route("/slots/<int:slot_id>/book", methods=["POST"])
@require_roles("student")
def book_slot(slot_id: int):
    db = get_db()
    student_id = g.student_profile["id"]

    slot = db.execute(
        """
        SELECT sl.*, ex.status AS exam_status, ex.booking_start, ex.booking_end, ex.id AS exam_id
        FROM exam_slots sl
        JOIN examinations ex ON ex.id = sl.examination_id
        WHERE sl.id = ?
        """,
        (slot_id,),
    ).fetchone()

    if slot is None:
        flash("Slot not found.", "warning")
        return redirect(url_for("student.examinations"))

    allowed, reason = is_booking_active(
        {
            "status": slot["exam_status"],
            "booking_start": slot["booking_start"],
            "booking_end": slot["booking_end"],
        }
    )
    if not allowed:
        flash(reason, "danger")
        return redirect(url_for("student.exam_slots", exam_id=slot["exam_id"]))

    duplicate = db.execute(
        """
        SELECT b.id
        FROM bookings b
        JOIN exam_slots sl ON sl.id = b.slot_id
        WHERE b.student_id = ? AND sl.examination_id = ? AND b.status IN ('Booked', 'Completed')
        LIMIT 1
        """,
        (student_id, slot["exam_id"]),
    ).fetchone()
    if duplicate is not None:
        flash("You already have an active booking for this examination.", "warning")
        return redirect(url_for("student.exam_slots", exam_id=slot["exam_id"]))

    # Atomic seat reservation preventing overbooking and auto-closing full slots
    cur = db.execute(
        """
        UPDATE exam_slots
        SET available_seats = available_seats - 1,
            status = CASE WHEN available_seats - 1 = 0 THEN 'Full' ELSE 'Available' END
        WHERE id = ? AND available_seats > 0 AND status = 'Available'
        """,
        (slot_id,),
    )
    if cur.rowcount == 0:
        db.rollback()
        flash("Sorry, this slot is already full or unavailable.", "danger")
        return redirect(url_for("student.exam_slots", exam_id=slot["exam_id"]))

    db.execute(
        "INSERT INTO bookings (student_id, slot_id, booked_at, status) VALUES (?, ?, ?, 'Booked')",
        (student_id, slot_id, now_str()),
    )
    db.commit()
    flash("Examination slot booked successfully!", "success")
    return redirect(url_for("student.bookings"))


@student_bp.route("/bookings")
@require_roles("student")
def bookings():
    db = get_db()
    student_id = g.student_profile["id"]

    rows = db.execute(
        """
        SELECT b.*, sl.slot_date, sl.start_time, sl.end_time, sl.venue,
               ex.id AS exam_id, ex.title AS exam_title, ex.exam_type,
               ex.status AS exam_status, ex.booking_end, ex.results_published,
               c.code AS course_code, ea.full_name AS examiner_name
        FROM bookings b
        JOIN exam_slots sl ON sl.id = b.slot_id
        JOIN examinations ex ON ex.id = sl.examination_id
        JOIN courses c ON c.id = ex.course_id
        JOIN examiners e ON e.id = sl.examiner_id
        JOIN accounts ea ON ea.id = e.account_id
        WHERE b.student_id = ?
        ORDER BY b.id DESC
        """,
        (student_id,),
    ).fetchall()

    items = []
    for r in rows:
        cancellable, cancel_reason = can_cancel_booking(
            {"status": r["exam_status"], "booking_end": r["booking_end"]}
        )
        items.append(
            {
                "booking": r,
                "can_cancel": r["status"] == "Booked" and cancellable,
                "cancel_reason": cancel_reason,
            }
        )

    return render_template("student/bookings.html", booking_items=items)


@student_bp.route("/bookings/<int:booking_id>/cancel", methods=["POST"])
@require_roles("student")
def cancel_booking(booking_id: int):
    db = get_db()
    student_id = g.student_profile["id"]

    booking = db.execute(
        """
        SELECT b.*, sl.id AS slot_id, sl.max_capacity, sl.status AS slot_status,
               ex.status AS exam_status, ex.booking_end
        FROM bookings b
        JOIN exam_slots sl ON sl.id = b.slot_id
        JOIN examinations ex ON ex.id = sl.examination_id
        WHERE b.id = ? AND b.student_id = ?
        """,
        (booking_id, student_id),
    ).fetchone()

    if booking is None:
        flash("Booking not found.", "warning")
        return redirect(url_for("student.bookings"))

    if booking["status"] != "Booked":
        flash("Only active bookings can be cancelled.", "warning")
        return redirect(url_for("student.bookings"))

    allowed, reason = can_cancel_booking(
        {"status": booking["exam_status"], "booking_end": booking["booking_end"]}
    )
    if not allowed:
        flash(reason, "danger")
        return redirect(url_for("student.bookings"))

    db.execute("UPDATE bookings SET status = 'Cancelled' WHERE id = ?", (booking_id,))
    db.execute(
        """
        UPDATE exam_slots
        SET available_seats = MIN(max_capacity, available_seats + 1),
            status = CASE WHEN status = 'Full' THEN 'Available' ELSE status END
        WHERE id = ?
        """,
        (booking["slot_id"],),
    )
    db.commit()
    flash("Booking cancelled and seat released.", "info")
    return redirect(url_for("student.bookings"))


@student_bp.route("/results")
@require_roles("student")
def results():
    db = get_db()
    student_id = g.student_profile["id"]

    rows = db.execute(
        """
        SELECT b.id AS booking_id, ex.title AS exam_title, ex.exam_type, ex.max_marks,
               c.code AS course_code, c.title AS course_title,
               sl.slot_date, sl.start_time, ea.full_name AS examiner_name,
               ev.total_marks, ev.remarks, ev.evaluated_at
        FROM bookings b
        JOIN exam_slots sl ON sl.id = b.slot_id
        JOIN examinations ex ON ex.id = sl.examination_id
        JOIN courses c ON c.id = ex.course_id
        JOIN examiners e ON e.id = sl.examiner_id
        JOIN accounts ea ON ea.id = e.account_id
        JOIN evaluations ev ON ev.booking_id = b.id
        WHERE b.student_id = ? AND ex.results_published = 1
        ORDER BY ev.evaluated_at DESC
        """,
        (student_id,),
    ).fetchall()

    return render_template("student/results.html", results=rows)


def _fetch_scorecard_data(booking_id: int, student_id: int):
    db = get_db()
    record = db.execute(
        """
        SELECT b.id AS booking_id, b.booked_at,
               sa.full_name AS student_name, s.roll_number, s.program, s.semester,
               ex.title AS exam_title, ex.exam_type, ex.max_marks,
               c.code AS course_code, c.title AS course_title,
               sl.slot_date, sl.start_time, sl.end_time, sl.venue,
               ea.full_name AS examiner_name,
               ev.id AS evaluation_id, ev.total_marks, ev.remarks, ev.evaluated_at
        FROM bookings b
        JOIN students s ON s.id = b.student_id
        JOIN accounts sa ON sa.id = s.account_id
        JOIN exam_slots sl ON sl.id = b.slot_id
        JOIN examinations ex ON ex.id = sl.examination_id
        JOIN courses c ON c.id = ex.course_id
        JOIN examiners e ON e.id = sl.examiner_id
        JOIN accounts ea ON ea.id = e.account_id
        JOIN evaluations ev ON ev.booking_id = b.id
        WHERE b.id = ? AND b.student_id = ? AND ex.results_published = 1
        """,
        (booking_id, student_id),
    ).fetchone()
    if record is None:
        return None, []

    scores = db.execute(
        """
        SELECT rc.criterion_name, rc.max_marks, rc.weightage, es.marks_awarded
        FROM evaluation_scores es
        JOIN rubric_criteria rc ON rc.id = es.rubric_id
        WHERE es.evaluation_id = ?
        ORDER BY rc.id
        """,
        (record["evaluation_id"],),
    ).fetchall()
    return record, scores


@student_bp.route("/results/<int:booking_id>/scorecard")
@require_roles("student")
def scorecard(booking_id: int):
    record, scores = _fetch_scorecard_data(booking_id, g.student_profile["id"])
    if record is None:
        flash("Published scorecard not found.", "warning")
        return redirect(url_for("student.results"))
    return render_template("student/scorecard.html", record=record, scores=scores)


@student_bp.route("/results/<int:booking_id>/download")
@require_roles("student")
def download_scorecard(booking_id: int):
    record, scores = _fetch_scorecard_data(booking_id, g.student_profile["id"])
    if record is None:
        flash("Published scorecard not found.", "warning")
        return redirect(url_for("student.results"))

    lines = [
        "==========================================",
        "  EXAMINATION MANAGEMENT PORTAL SCORECARD ",
        "==========================================",
        f"Student Name : {record['student_name']}",
        f"Roll Number  : {record['roll_number']}",
        f"Program      : {record['program']} (Sem {record['semester']})",
        f"Course       : {record['course_code']} - {record['course_title']}",
        f"Examination  : {record['exam_title']} ({record['exam_type']})",
        f"Slot         : {record['slot_date']} {record['start_time']}-{record['end_time']} ({record['venue']})",
        f"Examiner     : {record['examiner_name']}",
        f"Evaluated At : {record['evaluated_at']}",
        "------------------------------------------",
        "Rubric Breakdown:",
    ]
    if scores:
        for s in scores:
            lines.append(f"  - {s['criterion_name']}: {s['marks_awarded']} / {s['max_marks']}")
    else:
        lines.append("  - Overall Evaluation")
    lines.extend(
        [
            "------------------------------------------",
            f"Total Marks  : {record['total_marks']} / {record['max_marks']}",
            f"Remarks      : {record['remarks'] or 'None'}",
            "==========================================",
        ]
    )
    body = "\n".join(lines)
    filename = f"scorecard_{record['roll_number']}_booking_{booking_id}.txt"
    return Response(
        body,
        mimetype="text/plain",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@student_bp.route("/profile", methods=["GET", "POST"])
@require_roles("student")
def profile():
    db = get_db()
    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip()
        program = request.form.get("program", "").strip()
        phone = request.form.get("phone", "").strip()
        try:
            semester = max(1, int(request.form.get("semester", "1")))
        except ValueError:
            flash("Semester must be a valid number.", "danger")
            return render_template("student/profile.html")

        if not all([full_name, email, program]):
            flash("Name, email, and program cannot be empty.", "danger")
            return render_template("student/profile.html")

        try:
            db.execute(
                "UPDATE accounts SET full_name = ?, email = ? WHERE id = ?",
                (full_name, email, g.account["id"]),
            )
            db.execute(
                "UPDATE students SET program = ?, semester = ?, phone = ? WHERE id = ?",
                (program, semester, phone, g.student_profile["id"]),
            )
            db.commit()
        except sqlite3.IntegrityError:
            db.rollback()
            flash("Email is already used by another account.", "danger")
            return render_template("student/profile.html")

        flash("Profile updated successfully.", "success")
        return redirect(url_for("student.profile"))

    return render_template("student/profile.html")
