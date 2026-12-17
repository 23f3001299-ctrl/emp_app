"""Examiner routes for viewing assigned exams, managing slots, and evaluating students."""

from __future__ import annotations

from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from emp.security import require_roles
from emp.services import (
    can_modify_slot_before_booking,
    is_slot_creation_active,
    now_str,
)
from emp.storage import get_db

examiner_bp = Blueprint("examiner", __name__, url_prefix="/examiner")


@examiner_bp.route("/dashboard")
@require_roles("examiner")
def dashboard():
    db = get_db()
    examiner_id = g.examiner_profile["id"]

    assigned_exams = db.execute(
        """
        SELECT ex.*, c.code AS course_code, c.title AS course_title
        FROM exam_examiners ee
        JOIN examinations ex ON ex.id = ee.examination_id
        JOIN courses c ON c.id = ex.course_id
        WHERE ee.examiner_id = ?
        ORDER BY ex.id DESC
        """,
        (examiner_id,),
    ).fetchall()

    slot_count = db.execute(
        "SELECT COUNT(*) FROM exam_slots WHERE examiner_id = ?", (examiner_id,)
    ).fetchone()[0]

    booked_students_count = db.execute(
        """
        SELECT COUNT(*)
        FROM bookings b
        JOIN exam_slots sl ON sl.id = b.slot_id
        WHERE sl.examiner_id = ? AND b.status IN ('Booked', 'Completed')
        """,
        (examiner_id,),
    ).fetchone()[0]

    pending_evals_count = db.execute(
        """
        SELECT COUNT(*)
        FROM bookings b
        JOIN exam_slots sl ON sl.id = b.slot_id
        LEFT JOIN evaluations ev ON ev.booking_id = b.id
        WHERE sl.examiner_id = ? AND b.status = 'Booked' AND ev.id IS NULL
        """,
        (examiner_id,),
    ).fetchone()[0]

    upcoming_bookings = db.execute(
        """
        SELECT b.*, sa.full_name AS student_name, s.roll_number,
               sl.slot_date, sl.start_time, sl.end_time, sl.venue,
               ex.title AS exam_title, ev.id AS evaluation_id
        FROM bookings b
        JOIN students s ON s.id = b.student_id
        JOIN accounts sa ON sa.id = s.account_id
        JOIN exam_slots sl ON sl.id = b.slot_id
        JOIN examinations ex ON ex.id = sl.examination_id
        LEFT JOIN evaluations ev ON ev.booking_id = b.id
        WHERE sl.examiner_id = ? AND b.status IN ('Booked', 'Completed')
        ORDER BY sl.slot_date, sl.start_time
        LIMIT 8
        """,
        (examiner_id,),
    ).fetchall()

    return render_template(
        "examiner/dashboard.html",
        assigned_exams=assigned_exams,
        slot_count=slot_count,
        booked_students_count=booked_students_count,
        pending_evals_count=pending_evals_count,
        upcoming_bookings=upcoming_bookings,
    )


@examiner_bp.route("/examinations")
@require_roles("examiner")
def assigned_examinations():
    db = get_db()
    examiner_id = g.examiner_profile["id"]
    exams = db.execute(
        """
        SELECT ex.*, c.code AS course_code, c.title AS course_title
        FROM exam_examiners ee
        JOIN examinations ex ON ex.id = ee.examination_id
        JOIN courses c ON c.id = ex.course_id
        WHERE ee.examiner_id = ?
        ORDER BY ex.id DESC
        """,
        (examiner_id,),
    ).fetchall()

    exam_items = []
    for ex in exams:
        can_create, reason = is_slot_creation_active(ex)
        rubrics = db.execute(
            "SELECT * FROM rubric_criteria WHERE examination_id = ? ORDER BY id",
            (ex["id"],),
        ).fetchall()
        exam_items.append(
            {
                "exam": ex,
                "can_create_slot": can_create,
                "slot_reason": reason,
                "rubrics": rubrics,
            }
        )

    return render_template("examiner/examinations.html", exam_items=exam_items)


@examiner_bp.route("/slots")
@require_roles("examiner")
def slots():
    db = get_db()
    examiner_id = g.examiner_profile["id"]
    rows = db.execute(
        """
        SELECT sl.*, ex.title AS exam_title, ex.status AS exam_status,
               ex.booking_start, c.code AS course_code,
               (SELECT COUNT(*) FROM bookings b WHERE b.slot_id = sl.id AND b.status != 'Cancelled') AS active_bookings
        FROM exam_slots sl
        JOIN examinations ex ON ex.id = sl.examination_id
        JOIN courses c ON c.id = ex.course_id
        WHERE sl.examiner_id = ?
        ORDER BY sl.slot_date DESC, sl.start_time
        """,
        (examiner_id,),
    ).fetchall()

    enriched = []
    for r in rows:
        modifiable, reason = can_modify_slot_before_booking(
            {"status": r["exam_status"], "booking_start": r["booking_start"]}
        )
        enriched.append({"slot": r, "modifiable": modifiable, "reason": reason})

    return render_template("examiner/slots.html", slot_items=enriched)


@examiner_bp.route("/slots/new", methods=["GET", "POST"])
@require_roles("examiner")
def create_slot():
    db = get_db()
    examiner_id = g.examiner_profile["id"]
    preselect_exam_id = request.args.get("exam_id", type=int)

    assigned = db.execute(
        """
        SELECT ex.*, c.code AS course_code
        FROM exam_examiners ee
        JOIN examinations ex ON ex.id = ee.examination_id
        JOIN courses c ON c.id = ex.course_id
        WHERE ee.examiner_id = ?
        ORDER BY ex.id DESC
        """,
        (examiner_id,),
    ).fetchall()
    open_exams = [ex for ex in assigned if is_slot_creation_active(ex)[0]]

    if request.method == "POST":
        exam_id = request.form.get("examination_id", type=int)
        slot_date = request.form.get("slot_date", "").strip()
        start_time = request.form.get("start_time", "").strip()
        end_time = request.form.get("end_time", "").strip()
        venue = request.form.get("venue", "Room 101").strip() or "Room 101"
        capacity = request.form.get("max_capacity", type=int)

        if not all([exam_id, slot_date, start_time, end_time]) or not capacity or capacity <= 0:
            flash("Please provide valid date, time range, examination, and positive capacity.", "danger")
            return render_template(
                "examiner/slot_form.html",
                slot=None,
                open_exams=open_exams,
                preselect_exam_id=exam_id,
            )

        if end_time <= start_time:
            flash("End time must be after start time.", "danger")
            return render_template(
                "examiner/slot_form.html",
                slot=None,
                open_exams=open_exams,
                preselect_exam_id=exam_id,
            )

        assignment = db.execute(
            "SELECT id FROM exam_examiners WHERE examination_id = ? AND examiner_id = ?",
            (exam_id, examiner_id),
        ).fetchone()
        exam = db.execute("SELECT * FROM examinations WHERE id = ?", (exam_id,)).fetchone()
        if assignment is None or exam is None:
            flash("You are not assigned to the selected examination.", "danger")
            return redirect(url_for("examiner.slots"))

        allowed, reason = is_slot_creation_active(exam)
        if not allowed:
            flash(reason, "danger")
            return redirect(url_for("examiner.slots"))

        db.execute(
            """
            INSERT INTO exam_slots (
                examination_id, examiner_id, slot_date, start_time, end_time,
                venue, max_capacity, available_seats, status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'Available', ?)
            """,
            (exam_id, examiner_id, slot_date, start_time, end_time, venue, capacity, capacity, now_str()),
        )
        db.commit()
        flash("Examination slot created.", "success")
        return redirect(url_for("examiner.slots"))

    return render_template(
        "examiner/slot_form.html",
        slot=None,
        open_exams=open_exams,
        preselect_exam_id=preselect_exam_id,
    )


@examiner_bp.route("/slots/<int:slot_id>/edit", methods=["GET", "POST"])
@require_roles("examiner")
def edit_slot(slot_id: int):
    db = get_db()
    examiner_id = g.examiner_profile["id"]
    slot = db.execute(
        """
        SELECT sl.*, ex.status AS exam_status, ex.booking_start, ex.title AS exam_title
        FROM exam_slots sl
        JOIN examinations ex ON ex.id = sl.examination_id
        WHERE sl.id = ? AND sl.examiner_id = ?
        """,
        (slot_id, examiner_id),
    ).fetchone()

    if slot is None:
        flash("Slot not found.", "warning")
        return redirect(url_for("examiner.slots"))

    modifiable, reason = can_modify_slot_before_booking(
        {"status": slot["exam_status"], "booking_start": slot["booking_start"]}
    )
    if not modifiable:
        flash(reason, "danger")
        return redirect(url_for("examiner.slots"))

    if request.method == "POST":
        slot_date = request.form.get("slot_date", "").strip()
        start_time = request.form.get("start_time", "").strip()
        end_time = request.form.get("end_time", "").strip()
        venue = request.form.get("venue", "Room 101").strip() or "Room 101"
        capacity = request.form.get("max_capacity", type=int)

        if not all([slot_date, start_time, end_time]) or not capacity or capacity <= 0 or end_time <= start_time:
            flash("Enter valid date, start/end times, and positive capacity.", "danger")
            return render_template("examiner/slot_form.html", slot=slot, open_exams=[], preselect_exam_id=None)

        active_bookings = db.execute(
            "SELECT COUNT(*) FROM bookings WHERE slot_id = ? AND status != 'Cancelled'",
            (slot_id,),
        ).fetchone()[0]
        if capacity < active_bookings:
            flash(f"Capacity cannot be less than {active_bookings} existing bookings.", "danger")
            return render_template("examiner/slot_form.html", slot=slot, open_exams=[], preselect_exam_id=None)

        new_avail = capacity - active_bookings
        new_status = "Full" if new_avail == 0 else "Available"
        db.execute(
            """
            UPDATE exam_slots
            SET slot_date = ?, start_time = ?, end_time = ?, venue = ?,
                max_capacity = ?, available_seats = ?, status = ?
            WHERE id = ?
            """,
            (slot_date, start_time, end_time, venue, capacity, new_avail, new_status, slot_id),
        )
        db.commit()
        flash("Slot updated successfully.", "success")
        return redirect(url_for("examiner.slots"))

    return render_template("examiner/slot_form.html", slot=slot, open_exams=[], preselect_exam_id=None)


@examiner_bp.route("/slots/<int:slot_id>/delete", methods=["POST"])
@require_roles("examiner")
def delete_slot(slot_id: int):
    db = get_db()
    examiner_id = g.examiner_profile["id"]
    slot = db.execute(
        """
        SELECT sl.*, ex.status AS exam_status, ex.booking_start
        FROM exam_slots sl
        JOIN examinations ex ON ex.id = sl.examination_id
        WHERE sl.id = ? AND sl.examiner_id = ?
        """,
        (slot_id, examiner_id),
    ).fetchone()

    if slot is None:
        flash("Slot not found.", "warning")
        return redirect(url_for("examiner.slots"))

    modifiable, reason = can_modify_slot_before_booking(
        {"status": slot["exam_status"], "booking_start": slot["booking_start"]}
    )
    if not modifiable:
        flash(reason, "danger")
        return redirect(url_for("examiner.slots"))

    active_bookings = db.execute(
        "SELECT COUNT(*) FROM bookings WHERE slot_id = ? AND status != 'Cancelled'",
        (slot_id,),
    ).fetchone()[0]
    if active_bookings > 0:
        flash("Cannot delete a slot that already has bookings.", "danger")
        return redirect(url_for("examiner.slots"))

    db.execute("DELETE FROM exam_slots WHERE id = ?", (slot_id,))
    db.commit()
    flash("Slot removed.", "info")
    return redirect(url_for("examiner.slots"))


@examiner_bp.route("/students")
@require_roles("examiner")
def booked_students():
    db = get_db()
    examiner_id = g.examiner_profile["id"]
    slot_filter = request.args.get("slot_id", type=int)

    sql = """
        SELECT b.*, sa.full_name AS student_name, sa.email, s.roll_number, s.program,
               sl.slot_date, sl.start_time, sl.end_time, sl.venue,
               ex.id AS exam_id, ex.title AS exam_title, ex.max_marks, c.code AS course_code,
               ev.id AS evaluation_id, ev.total_marks, ev.remarks
        FROM bookings b
        JOIN students s ON s.id = b.student_id
        JOIN accounts sa ON sa.id = s.account_id
        JOIN exam_slots sl ON sl.id = b.slot_id
        JOIN examinations ex ON ex.id = sl.examination_id
        JOIN courses c ON c.id = ex.course_id
        LEFT JOIN evaluations ev ON ev.booking_id = b.id
        WHERE sl.examiner_id = ? AND b.status IN ('Booked', 'Completed')
    """
    params: list[int] = [examiner_id]
    if slot_filter:
        sql += " AND sl.id = ?"
        params.append(slot_filter)
    sql += " ORDER BY sl.slot_date DESC, sl.start_time, sa.full_name"

    bookings = db.execute(sql, params).fetchall()
    return render_template("examiner/students.html", bookings=bookings, slot_filter=slot_filter)


@examiner_bp.route("/evaluate/<int:booking_id>", methods=["GET", "POST"])
@require_roles("examiner")
def evaluate_booking(booking_id: int):
    db = get_db()
    examiner_id = g.examiner_profile["id"]

    booking = db.execute(
        """
        SELECT b.*, sa.full_name AS student_name, s.roll_number, s.program,
               sl.examiner_id AS slot_examiner_id, sl.examination_id,
               sl.slot_date, sl.start_time, sl.end_time,
               ex.title AS exam_title, ex.max_marks, c.code AS course_code
        FROM bookings b
        JOIN students s ON s.id = b.student_id
        JOIN accounts sa ON sa.id = s.account_id
        JOIN exam_slots sl ON sl.id = b.slot_id
        JOIN examinations ex ON ex.id = sl.examination_id
        JOIN courses c ON c.id = ex.course_id
        WHERE b.id = ?
        """,
        (booking_id,),
    ).fetchone()

    if booking is None or booking["slot_examiner_id"] != examiner_id:
        flash("You can only evaluate students booked into your own examination slots.", "danger")
        return redirect(url_for("examiner.booked_students"))

    if booking["status"] == "Cancelled":
        flash("Cannot evaluate a cancelled booking.", "warning")
        return redirect(url_for("examiner.booked_students"))

    rubrics = db.execute(
        "SELECT * FROM rubric_criteria WHERE examination_id = ? ORDER BY id",
        (booking["examination_id"],),
    ).fetchall()

    existing_eval = db.execute(
        "SELECT * FROM evaluations WHERE booking_id = ?", (booking_id,)
    ).fetchone()

    existing_scores: dict[int, float] = {}
    if existing_eval is not None:
        for row in db.execute(
            "SELECT rubric_id, marks_awarded FROM evaluation_scores WHERE evaluation_id = ?",
            (existing_eval["id"],),
        ).fetchall():
            existing_scores[row["rubric_id"]] = row["marks_awarded"]

    if request.method == "POST":
        remarks = request.form.get("remarks", "").strip()
        total_marks = 0.0
        parsed_scores: list[tuple[int, float]] = []

        if rubrics:
            for r in rubrics:
                raw_val = request.form.get(f"rubric_{r['id']}", "").strip()
                try:
                    score = float(raw_val)
                except ValueError:
                    flash(f"Enter a valid numeric score for '{r['criterion_name']}'.", "danger")
                    return render_template(
                        "examiner/evaluate.html",
                        booking=booking,
                        rubrics=rubrics,
                        existing_eval=existing_eval,
                        existing_scores=existing_scores,
                    )
                if score < 0 or score > r["max_marks"]:
                    flash(
                        f"Score for '{r['criterion_name']}' must be between 0 and {r['max_marks']}.",
                        "danger",
                    )
                    return render_template(
                        "examiner/evaluate.html",
                        booking=booking,
                        rubrics=rubrics,
                        existing_eval=existing_eval,
                        existing_scores=existing_scores,
                    )
                total_marks += score
                parsed_scores.append((r["id"], score))
        else:
            raw_total = request.form.get("total_marks", "").strip()
            try:
                total_marks = float(raw_total)
            except ValueError:
                flash("Enter valid numeric total marks.", "danger")
                return render_template(
                    "examiner/evaluate.html",
                    booking=booking,
                    rubrics=rubrics,
                    existing_eval=existing_eval,
                    existing_scores=existing_scores,
                )
            if total_marks < 0 or total_marks > booking["max_marks"]:
                flash(f"Total marks must be between 0 and {booking['max_marks']}.", "danger")
                return render_template(
                    "examiner/evaluate.html",
                    booking=booking,
                    rubrics=rubrics,
                    existing_eval=existing_eval,
                    existing_scores=existing_scores,
                )

        if existing_eval is None:
            cur = db.execute(
                """
                INSERT INTO evaluations (booking_id, examiner_id, total_marks, remarks, evaluated_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (booking_id, examiner_id, total_marks, remarks, now_str()),
            )
            eval_id = cur.lastrowid
        else:
            eval_id = existing_eval["id"]
            db.execute(
                """
                UPDATE evaluations
                SET total_marks = ?, remarks = ?, evaluated_at = ?, examiner_id = ?
                WHERE id = ?
                """,
                (total_marks, remarks, now_str(), examiner_id, eval_id),
            )
            db.execute("DELETE FROM evaluation_scores WHERE evaluation_id = ?", (eval_id,))

        for rubric_id, score in parsed_scores:
            db.execute(
                "INSERT INTO evaluation_scores (evaluation_id, rubric_id, marks_awarded) VALUES (?, ?, ?)",
                (eval_id, rubric_id, score),
            )

        db.execute("UPDATE bookings SET status = 'Completed' WHERE id = ?", (booking_id,))
        db.commit()
        flash("Evaluation marks and remarks saved.", "success")
        return redirect(url_for("examiner.booked_students"))

    return render_template(
        "examiner/evaluate.html",
        booking=booking,
        rubrics=rubrics,
        existing_eval=existing_eval,
        existing_scores=existing_scores,
    )
