"""Admin routes for courses, examinations, rubrics, examiners, slots, bookings, and search."""

from __future__ import annotations

import sqlite3

from flask import Blueprint, flash, redirect, render_template, request, url_for
from werkzeug.security import generate_password_hash

from emp.security import require_roles
from emp.services import now_str, parse_dt
from emp.storage import get_db

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


@admin_bp.route("/dashboard")
@require_roles("admin")
def dashboard():
    db = get_db()
    stats = {
        "courses": db.execute("SELECT COUNT(*) FROM courses").fetchone()[0],
        "examinations": db.execute("SELECT COUNT(*) FROM examinations").fetchone()[0],
        "examiners": db.execute("SELECT COUNT(*) FROM examiners").fetchone()[0],
        "pending_examiners": db.execute(
            "SELECT COUNT(*) FROM examiners WHERE approval_status = 'Pending'"
        ).fetchone()[0],
        "students": db.execute("SELECT COUNT(*) FROM students").fetchone()[0],
        "slots": db.execute("SELECT COUNT(*) FROM exam_slots").fetchone()[0],
        "bookings": db.execute("SELECT COUNT(*) FROM bookings").fetchone()[0],
    }

    pending_examiners = db.execute(
        """
        SELECT e.*, a.full_name, a.email, a.username
        FROM examiners e
        JOIN accounts a ON a.id = e.account_id
        WHERE e.approval_status = 'Pending'
        ORDER BY e.id DESC
        """
    ).fetchall()

    recent_exams = db.execute(
        """
        SELECT ex.*, c.code AS course_code, c.title AS course_title
        FROM examinations ex
        JOIN courses c ON c.id = ex.course_id
        ORDER BY ex.id DESC
        LIMIT 5
        """
    ).fetchall()

    recent_bookings = db.execute(
        """
        SELECT b.*, a.full_name AS student_name, s.roll_number,
               ex.title AS exam_title, sl.slot_date, sl.start_time
        FROM bookings b
        JOIN students s ON s.id = b.student_id
        JOIN accounts a ON a.id = s.account_id
        JOIN exam_slots sl ON sl.id = b.slot_id
        JOIN examinations ex ON ex.id = sl.examination_id
        ORDER BY b.id DESC
        LIMIT 6
        """
    ).fetchall()

    return render_template(
        "admin/dashboard.html",
        stats=stats,
        pending_examiners=pending_examiners,
        recent_exams=recent_exams,
        recent_bookings=recent_bookings,
    )


# ---------------------------------------------------------------------------
# Courses
# ---------------------------------------------------------------------------
@admin_bp.route("/courses")
@require_roles("admin")
def courses():
    db = get_db()
    rows = db.execute(
        """
        SELECT c.*, COUNT(ex.id) AS exam_count
        FROM courses c
        LEFT JOIN examinations ex ON ex.course_id = c.id
        GROUP BY c.id
        ORDER BY c.id DESC
        """
    ).fetchall()
    return render_template("admin/courses.html", courses=rows)


@admin_bp.route("/courses/new", methods=["GET", "POST"])
@require_roles("admin")
def create_course():
    if request.method == "POST":
        code = request.form.get("code", "").strip().upper()
        title = request.form.get("title", "").strip()
        description = request.form.get("description", "").strip()
        status = request.form.get("status", "Active")

        if not code or not title:
            flash("Course code and name are required.", "danger")
            return render_template("admin/course_form.html", course=None)

        db = get_db()
        try:
            db.execute(
                """
                INSERT INTO courses (code, title, description, status, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (code, title, description, status, now_str()),
            )
            db.commit()
        except sqlite3.IntegrityError:
            db.rollback()
            flash("A course with that code already exists.", "danger")
            return render_template("admin/course_form.html", course=None)

        flash("Course created successfully.", "success")
        return redirect(url_for("admin.courses"))

    return render_template("admin/course_form.html", course=None)


@admin_bp.route("/courses/<int:course_id>/edit", methods=["GET", "POST"])
@require_roles("admin")
def edit_course(course_id: int):
    db = get_db()
    course = db.execute("SELECT * FROM courses WHERE id = ?", (course_id,)).fetchone()
    if course is None:
        flash("Course not found.", "warning")
        return redirect(url_for("admin.courses"))

    if request.method == "POST":
        code = request.form.get("code", "").strip().upper()
        title = request.form.get("title", "").strip()
        description = request.form.get("description", "").strip()
        status = request.form.get("status", "Active")

        if not code or not title:
            flash("Course code and name are required.", "danger")
            return render_template("admin/course_form.html", course=course)

        try:
            db.execute(
                """
                UPDATE courses
                SET code = ?, title = ?, description = ?, status = ?
                WHERE id = ?
                """,
                (code, title, description, status, course_id),
            )
            db.commit()
        except sqlite3.IntegrityError:
            db.rollback()
            flash("Course code already in use.", "danger")
            return render_template("admin/course_form.html", course=course)

        flash("Course updated.", "success")
        return redirect(url_for("admin.courses"))

    return render_template("admin/course_form.html", course=course)


@admin_bp.route("/courses/<int:course_id>/delete", methods=["POST"])
@require_roles("admin")
def delete_course(course_id: int):
    db = get_db()
    db.execute("DELETE FROM courses WHERE id = ?", (course_id,))
    db.commit()
    flash("Course removed.", "info")
    return redirect(url_for("admin.courses"))


# ---------------------------------------------------------------------------
# Examinations & Timelines
# ---------------------------------------------------------------------------
@admin_bp.route("/examinations")
@require_roles("admin")
def examinations():
    db = get_db()
    q = request.args.get("q", "").strip()
    status_filter = request.args.get("status", "").strip()

    sql = """
        SELECT ex.*, c.code AS course_code, c.title AS course_title,
               (SELECT COUNT(*) FROM exam_slots sl WHERE sl.examination_id = ex.id) AS slot_count,
               (SELECT COUNT(*) FROM rubric_criteria r WHERE r.examination_id = ex.id) AS rubric_count
        FROM examinations ex
        JOIN courses c ON c.id = ex.course_id
        WHERE 1=1
    """
    params: list[str] = []
    if q:
        sql += " AND (ex.title LIKE ? OR c.code LIKE ? OR c.title LIKE ? OR CAST(ex.id AS TEXT) = ?)"
        like = f"%{q}%"
        params.extend([like, like, like, q])
    if status_filter:
        sql += " AND ex.status = ?"
        params.append(status_filter)

    sql += " ORDER BY ex.id DESC"
    rows = db.execute(sql, params).fetchall()
    return render_template(
        "admin/examinations.html",
        examinations=rows,
        q=q,
        status_filter=status_filter,
    )


def _validate_exam_form(form: dict) -> tuple[bool, str]:
    required = [
        "course_id",
        "title",
        "exam_type",
        "duration_minutes",
        "max_marks",
        "slot_creation_start",
        "slot_creation_end",
        "booking_start",
        "booking_end",
    ]
    for field in required:
        if not form.get(field, "").strip():
            return False, "Please fill in all required examination fields."

    sc_start = parse_dt(form["slot_creation_start"])
    sc_end = parse_dt(form["slot_creation_end"])
    bk_start = parse_dt(form["booking_start"])
    bk_end = parse_dt(form["booking_end"])
    if not all([sc_start, sc_end, bk_start, bk_end]):
        return False, "Invalid date/time format provided."
    if sc_end <= sc_start:
        return False, "Slot creation end must be after slot creation start."
    if bk_end <= bk_start:
        return False, "Booking end must be after booking start."
    try:
        if int(form["duration_minutes"]) <= 0 or float(form["max_marks"]) <= 0:
            return False, "Duration and maximum marks must be positive."
    except ValueError:
        return False, "Duration and maximum marks must be numeric."
    return True, ""


@admin_bp.route("/examinations/new", methods=["GET", "POST"])
@require_roles("admin")
def create_examination():
    db = get_db()
    courses = db.execute("SELECT * FROM courses WHERE status = 'Active' ORDER BY code").fetchall()

    if request.method == "POST":
        ok, err = _validate_exam_form(request.form)
        if not ok:
            flash(err, "danger")
            return render_template("admin/exam_form.html", exam=None, courses=courses)

        cur = db.execute(
            """
            INSERT INTO examinations (
                course_id, title, exam_type, duration_minutes, max_marks,
                slot_creation_start, slot_creation_end, booking_start, booking_end,
                status, instructions, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                int(request.form["course_id"]),
                request.form["title"].strip(),
                request.form["exam_type"].strip(),
                int(request.form["duration_minutes"]),
                float(request.form["max_marks"]),
                request.form["slot_creation_start"].strip(),
                request.form["slot_creation_end"].strip(),
                request.form["booking_start"].strip(),
                request.form["booking_end"].strip(),
                request.form.get("status", "Draft"),
                request.form.get("instructions", "").strip(),
                now_str(),
            ),
        )
        db.commit()
        flash("Examination created. Assign examiners and add rubrics next.", "success")
        return redirect(url_for("admin.examination_detail", exam_id=cur.lastrowid))

    return render_template("admin/exam_form.html", exam=None, courses=courses)


@admin_bp.route("/examinations/<int:exam_id>")
@require_roles("admin")
def examination_detail(exam_id: int):
    db = get_db()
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
        return redirect(url_for("admin.examinations"))

    assigned_examiners = db.execute(
        """
        SELECT e.*, a.full_name, a.email
        FROM exam_examiners ee
        JOIN examiners e ON e.id = ee.examiner_id
        JOIN accounts a ON a.id = e.account_id
        WHERE ee.examination_id = ?
        ORDER BY a.full_name
        """,
        (exam_id,),
    ).fetchall()

    available_examiners = db.execute(
        """
        SELECT e.*, a.full_name
        FROM examiners e
        JOIN accounts a ON a.id = e.account_id
        WHERE e.approval_status = 'Approved'
          AND e.id NOT IN (
              SELECT examiner_id FROM exam_examiners WHERE examination_id = ?
          )
        ORDER BY a.full_name
        """,
        (exam_id,),
    ).fetchall()

    rubrics = db.execute(
        "SELECT * FROM rubric_criteria WHERE examination_id = ? ORDER BY id",
        (exam_id,),
    ).fetchall()
    rubric_total = sum(r["max_marks"] for r in rubrics)

    slots = db.execute(
        """
        SELECT sl.*, a.full_name AS examiner_name, e.employee_code
        FROM exam_slots sl
        JOIN examiners e ON e.id = sl.examiner_id
        JOIN accounts a ON a.id = e.account_id
        WHERE sl.examination_id = ?
        ORDER BY sl.slot_date, sl.start_time
        """,
        (exam_id,),
    ).fetchall()

    return render_template(
        "admin/exam_detail.html",
        exam=exam,
        assigned_examiners=assigned_examiners,
        available_examiners=available_examiners,
        rubrics=rubrics,
        rubric_total=rubric_total,
        slots=slots,
    )


@admin_bp.route("/examinations/<int:exam_id>/edit", methods=["GET", "POST"])
@require_roles("admin")
def edit_examination(exam_id: int):
    db = get_db()
    exam = db.execute("SELECT * FROM examinations WHERE id = ?", (exam_id,)).fetchone()
    if exam is None:
        flash("Examination not found.", "warning")
        return redirect(url_for("admin.examinations"))

    courses = db.execute("SELECT * FROM courses ORDER BY code").fetchall()

    if request.method == "POST":
        ok, err = _validate_exam_form(request.form)
        if not ok:
            flash(err, "danger")
            return render_template("admin/exam_form.html", exam=exam, courses=courses)

        db.execute(
            """
            UPDATE examinations
            SET course_id = ?, title = ?, exam_type = ?, duration_minutes = ?,
                max_marks = ?, slot_creation_start = ?, slot_creation_end = ?,
                booking_start = ?, booking_end = ?, status = ?, instructions = ?
            WHERE id = ?
            """,
            (
                int(request.form["course_id"]),
                request.form["title"].strip(),
                request.form["exam_type"].strip(),
                int(request.form["duration_minutes"]),
                float(request.form["max_marks"]),
                request.form["slot_creation_start"].strip(),
                request.form["slot_creation_end"].strip(),
                request.form["booking_start"].strip(),
                request.form["booking_end"].strip(),
                request.form.get("status", exam["status"]),
                request.form.get("instructions", "").strip(),
                exam_id,
            ),
        )
        db.commit()
        flash("Examination updated.", "success")
        return redirect(url_for("admin.examination_detail", exam_id=exam_id))

    return render_template("admin/exam_form.html", exam=exam, courses=courses)


@admin_bp.route("/examinations/<int:exam_id>/status", methods=["POST"])
@require_roles("admin")
def update_exam_status(exam_id: int):
    db = get_db()
    new_status = request.form.get("status", "").strip()
    valid = {"Draft", "Slot Creation", "Booking Open", "Closed", "Completed"}
    if new_status not in valid:
        flash("Invalid examination status.", "danger")
        return redirect(url_for("admin.examination_detail", exam_id=exam_id))

    db.execute("UPDATE examinations SET status = ? WHERE id = ?", (new_status, exam_id))
    if new_status == "Completed":
        db.execute(
            "UPDATE exam_slots SET status = 'Completed' WHERE examination_id = ? AND status != 'Cancelled'",
            (exam_id,),
        )
    db.commit()
    flash(f"Examination status changed to '{new_status}'.", "success")
    return redirect(url_for("admin.examination_detail", exam_id=exam_id))


@admin_bp.route("/examinations/<int:exam_id>/toggle-results", methods=["POST"])
@require_roles("admin")
def toggle_results(exam_id: int):
    db = get_db()
    exam = db.execute("SELECT results_published FROM examinations WHERE id = ?", (exam_id,)).fetchone()
    if exam is not None:
        next_val = 0 if exam["results_published"] else 1
        db.execute("UPDATE examinations SET results_published = ? WHERE id = ?", (next_val, exam_id))
        db.commit()
        flash("Results published to students." if next_val else "Results unpublished.", "success")
    return redirect(url_for("admin.examination_detail", exam_id=exam_id))


@admin_bp.route("/examinations/<int:exam_id>/delete", methods=["POST"])
@require_roles("admin")
def delete_examination(exam_id: int):
    db = get_db()
    db.execute("DELETE FROM examinations WHERE id = ?", (exam_id,))
    db.commit()
    flash("Examination deleted.", "info")
    return redirect(url_for("admin.examinations"))


@admin_bp.route("/examinations/<int:exam_id>/assign-examiner", methods=["POST"])
@require_roles("admin")
def assign_examiner(exam_id: int):
    examiner_id = request.form.get("examiner_id", type=int)
    if not examiner_id:
        flash("Select an examiner to assign.", "warning")
        return redirect(url_for("admin.examination_detail", exam_id=exam_id))

    db = get_db()
    try:
        db.execute(
            "INSERT INTO exam_examiners (examination_id, examiner_id, assigned_at) VALUES (?, ?, ?)",
            (exam_id, examiner_id, now_str()),
        )
        db.commit()
        flash("Examiner assigned to examination.", "success")
    except sqlite3.IntegrityError:
        db.rollback()
        flash("Examiner is already assigned to this examination.", "info")
    return redirect(url_for("admin.examination_detail", exam_id=exam_id))


@admin_bp.route("/examinations/<int:exam_id>/remove-examiner/<int:examiner_id>", methods=["POST"])
@require_roles("admin")
def remove_assigned_examiner(exam_id: int, examiner_id: int):
    db = get_db()
    db.execute(
        "DELETE FROM exam_examiners WHERE examination_id = ? AND examiner_id = ?",
        (exam_id, examiner_id),
    )
    db.commit()
    flash("Examiner unassigned from examination.", "info")
    return redirect(url_for("admin.examination_detail", exam_id=exam_id))


# ---------------------------------------------------------------------------
# Rubrics
# ---------------------------------------------------------------------------
@admin_bp.route("/examinations/<int:exam_id>/rubrics/add", methods=["POST"])
@require_roles("admin")
def add_rubric(exam_id: int):
    criterion_name = request.form.get("criterion_name", "").strip()
    description = request.form.get("description", "").strip()
    try:
        max_marks = float(request.form.get("max_marks", "0"))
        weightage = float(request.form.get("weightage", "0") or 0)
    except ValueError:
        flash("Marks and weightage must be valid numbers.", "danger")
        return redirect(url_for("admin.examination_detail", exam_id=exam_id))

    if not criterion_name or max_marks <= 0:
        flash("Criterion name and positive max marks are required.", "danger")
        return redirect(url_for("admin.examination_detail", exam_id=exam_id))

    db = get_db()
    db.execute(
        """
        INSERT INTO rubric_criteria (examination_id, criterion_name, max_marks, weightage, description)
        VALUES (?, ?, ?, ?, ?)
        """,
        (exam_id, criterion_name, max_marks, weightage, description),
    )
    db.commit()
    flash("Rubric criterion added.", "success")
    return redirect(url_for("admin.examination_detail", exam_id=exam_id))


@admin_bp.route("/rubrics/<int:rubric_id>/edit", methods=["GET", "POST"])
@require_roles("admin")
def edit_rubric(rubric_id: int):
    db = get_db()
    rubric = db.execute("SELECT * FROM rubric_criteria WHERE id = ?", (rubric_id,)).fetchone()
    if rubric is None:
        flash("Rubric criterion not found.", "warning")
        return redirect(url_for("admin.examinations"))

    if request.method == "POST":
        criterion_name = request.form.get("criterion_name", "").strip()
        description = request.form.get("description", "").strip()
        try:
            max_marks = float(request.form.get("max_marks", "0"))
            weightage = float(request.form.get("weightage", "0") or 0)
        except ValueError:
            flash("Numeric values required for marks and weightage.", "danger")
            return render_template("admin/rubric_edit.html", rubric=rubric)

        if not criterion_name or max_marks <= 0:
            flash("Criterion name and positive max marks are required.", "danger")
            return render_template("admin/rubric_edit.html", rubric=rubric)

        db.execute(
            """
            UPDATE rubric_criteria
            SET criterion_name = ?, max_marks = ?, weightage = ?, description = ?
            WHERE id = ?
            """,
            (criterion_name, max_marks, weightage, description, rubric_id),
        )
        db.commit()
        flash("Rubric criterion updated.", "success")
        return redirect(url_for("admin.examination_detail", exam_id=rubric["examination_id"]))

    return render_template("admin/rubric_edit.html", rubric=rubric)


@admin_bp.route("/rubrics/<int:rubric_id>/delete", methods=["POST"])
@require_roles("admin")
def delete_rubric(rubric_id: int):
    db = get_db()
    rubric = db.execute("SELECT examination_id FROM rubric_criteria WHERE id = ?", (rubric_id,)).fetchone()
    if rubric is None:
        return redirect(url_for("admin.examinations"))
    db.execute("DELETE FROM rubric_criteria WHERE id = ?", (rubric_id,))
    db.commit()
    flash("Rubric criterion removed.", "info")
    return redirect(url_for("admin.examination_detail", exam_id=rubric["examination_id"]))


# ---------------------------------------------------------------------------
# Examiners & Students
# ---------------------------------------------------------------------------
@admin_bp.route("/examiners")
@require_roles("admin")
def examiners():
    db = get_db()
    q = request.args.get("q", "").strip()
    status_filter = request.args.get("status", "").strip()

    sql = """
        SELECT e.*, a.full_name, a.email, a.username, a.is_active
        FROM examiners e
        JOIN accounts a ON a.id = e.account_id
        WHERE 1=1
    """
    params: list[str] = []
    if q:
        sql += " AND (a.full_name LIKE ? OR e.employee_code LIKE ? OR e.department LIKE ? OR CAST(e.id AS TEXT) = ?)"
        like = f"%{q}%"
        params.extend([like, like, like, q])
    if status_filter:
        sql += " AND e.approval_status = ?"
        params.append(status_filter)

    sql += " ORDER BY CASE e.approval_status WHEN 'Pending' THEN 0 WHEN 'Approved' THEN 1 ELSE 2 END, a.full_name"
    rows = db.execute(sql, params).fetchall()
    return render_template("admin/examiners.html", examiners=rows, q=q, status_filter=status_filter)


@admin_bp.route("/examiners/new", methods=["GET", "POST"])
@require_roles("admin")
def add_examiner():
    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "").strip()
        employee_code = request.form.get("employee_code", "").strip()
        department = request.form.get("department", "").strip()
        designation = request.form.get("designation", "Faculty").strip() or "Faculty"
        phone = request.form.get("phone", "").strip()

        if not all([full_name, username, email, password, employee_code, department]):
            flash("All required fields must be filled.", "danger")
            return render_template("admin/examiner_form.html")

        db = get_db()
        try:
            cur = db.execute(
                """
                INSERT INTO accounts (username, email, password_hash, full_name, role, is_active, created_at)
                VALUES (?, ?, ?, ?, 'examiner', 1, ?)
                """,
                (username, email, generate_password_hash(password), full_name, now_str()),
            )
            db.execute(
                """
                INSERT INTO examiners (account_id, employee_code, department, phone, designation, approval_status)
                VALUES (?, ?, ?, ?, ?, 'Approved')
                """,
                (cur.lastrowid, employee_code, department, phone, designation),
            )
            db.commit()
        except sqlite3.IntegrityError:
            db.rollback()
            flash("Username, email, or employee code already exists.", "danger")
            return render_template("admin/examiner_form.html")

        flash("Examiner added and approved.", "success")
        return redirect(url_for("admin.examiners"))

    return render_template("admin/examiner_form.html")


@admin_bp.route("/examiners/<int:examiner_id>/status", methods=["POST"])
@require_roles("admin")
def set_examiner_status(examiner_id: int):
    new_status = request.form.get("approval_status", "")
    if new_status not in ("Approved", "Deactivated", "Pending"):
        flash("Invalid examiner status.", "danger")
        return redirect(url_for("admin.examiners"))

    db = get_db()
    ex = db.execute("SELECT account_id FROM examiners WHERE id = ?", (examiner_id,)).fetchone()
    if ex is None:
        flash("Examiner not found.", "warning")
        return redirect(url_for("admin.examiners"))

    db.execute("UPDATE examiners SET approval_status = ? WHERE id = ?", (new_status, examiner_id))
    db.execute(
        "UPDATE accounts SET is_active = ? WHERE id = ?",
        (0 if new_status == "Deactivated" else 1, ex["account_id"]),
    )
    db.commit()
    flash(f"Examiner status updated to '{new_status}'.", "success")
    return redirect(url_for("admin.examiners"))


@admin_bp.route("/students")
@require_roles("admin")
def students():
    db = get_db()
    q = request.args.get("q", "").strip()
    sql = """
        SELECT s.*, a.full_name, a.email, a.username,
               (SELECT COUNT(*) FROM bookings b WHERE b.student_id = s.id) AS booking_count
        FROM students s
        JOIN accounts a ON a.id = s.account_id
        WHERE 1=1
    """
    params: list[str] = []
    if q:
        sql += " AND (a.full_name LIKE ? OR s.roll_number LIKE ? OR s.program LIKE ? OR CAST(s.id AS TEXT) = ?)"
        like = f"%{q}%"
        params.extend([like, like, like, q])
    sql += " ORDER BY s.roll_number"
    rows = db.execute(sql, params).fetchall()
    return render_template("admin/students.html", students=rows, q=q)


@admin_bp.route("/students/<int:student_id>")
@require_roles("admin")
def student_detail(student_id: int):
    db = get_db()
    student = db.execute(
        """
        SELECT s.*, a.full_name, a.email, a.username, a.created_at
        FROM students s
        JOIN accounts a ON a.id = s.account_id
        WHERE s.id = ?
        """,
        (student_id,),
    ).fetchone()
    if student is None:
        flash("Student not found.", "warning")
        return redirect(url_for("admin.students"))

    bookings = db.execute(
        """
        SELECT b.*, sl.slot_date, sl.start_time, sl.end_time, sl.venue,
               ex.title AS exam_title, ex.max_marks, c.code AS course_code,
               ea.full_name AS examiner_name, ev.total_marks, ev.remarks
        FROM bookings b
        JOIN exam_slots sl ON sl.id = b.slot_id
        JOIN examinations ex ON ex.id = sl.examination_id
        JOIN courses c ON c.id = ex.course_id
        JOIN examiners e ON e.id = sl.examiner_id
        JOIN accounts ea ON ea.id = e.account_id
        LEFT JOIN evaluations ev ON ev.booking_id = b.id
        WHERE b.student_id = ?
        ORDER BY b.id DESC
        """,
        (student_id,),
    ).fetchall()
    return render_template("admin/student_detail.html", student=student, bookings=bookings)


# ---------------------------------------------------------------------------
# Slots, Bookings, Rescheduling, Examiner Reassignment
# ---------------------------------------------------------------------------
@admin_bp.route("/slots")
@require_roles("admin")
def slots():
    db = get_db()
    exam_id = request.args.get("exam_id", type=int)
    sql = """
        SELECT sl.*, ex.title AS exam_title, c.code AS course_code,
               a.full_name AS examiner_name, e.employee_code
        FROM exam_slots sl
        JOIN examinations ex ON ex.id = sl.examination_id
        JOIN courses c ON c.id = ex.course_id
        JOIN examiners e ON e.id = sl.examiner_id
        JOIN accounts a ON a.id = e.account_id
        WHERE 1=1
    """
    params: list[int] = []
    if exam_id:
        sql += " AND sl.examination_id = ?"
        params.append(exam_id)
    sql += " ORDER BY sl.slot_date DESC, sl.start_time"
    slot_rows = db.execute(sql, params).fetchall()
    examinations_list = db.execute("SELECT id, title FROM examinations ORDER BY id DESC").fetchall()
    approved_examiners = db.execute(
        """
        SELECT e.id, a.full_name, e.employee_code
        FROM examiners e
        JOIN accounts a ON a.id = e.account_id
        WHERE e.approval_status = 'Approved'
        ORDER BY a.full_name
        """
    ).fetchall()
    return render_template(
        "admin/slots.html",
        slots=slot_rows,
        examinations=examinations_list,
        selected_exam_id=exam_id,
        approved_examiners=approved_examiners,
    )


@admin_bp.route("/slots/<int:slot_id>/reassign", methods=["POST"])
@require_roles("admin")
def reassign_slot_examiner(slot_id: int):
    new_examiner_id = request.form.get("examiner_id", type=int)
    if not new_examiner_id:
        flash("Please choose a valid examiner.", "danger")
        return redirect(url_for("admin.slots"))

    db = get_db()
    slot = db.execute("SELECT * FROM exam_slots WHERE id = ?", (slot_id,)).fetchone()
    if slot is None:
        flash("Slot not found.", "warning")
        return redirect(url_for("admin.slots"))

    db.execute("UPDATE exam_slots SET examiner_id = ? WHERE id = ?", (new_examiner_id, slot_id))
    # Ensure the new examiner is also linked to the examination
    db.execute(
        "INSERT OR IGNORE INTO exam_examiners (examination_id, examiner_id, assigned_at) VALUES (?, ?, ?)",
        (slot["examination_id"], new_examiner_id, now_str()),
    )
    db.commit()
    flash("Assigned examiner updated for the slot.", "success")
    next_url = request.form.get("next") or url_for("admin.slots")
    return redirect(next_url)


@admin_bp.route("/bookings")
@require_roles("admin")
def bookings():
    db = get_db()
    q = request.args.get("q", "").strip()
    status_filter = request.args.get("status", "").strip()

    sql = """
        SELECT b.*, sa.full_name AS student_name, s.roll_number,
               sl.id AS slot_id, sl.slot_date, sl.start_time, sl.end_time, sl.venue,
               ex.id AS exam_id, ex.title AS exam_title, c.code AS course_code,
               ea.full_name AS examiner_name, e.id AS examiner_id
        FROM bookings b
        JOIN students s ON s.id = b.student_id
        JOIN accounts sa ON sa.id = s.account_id
        JOIN exam_slots sl ON sl.id = b.slot_id
        JOIN examinations ex ON ex.id = sl.examination_id
        JOIN courses c ON c.id = ex.course_id
        JOIN examiners e ON e.id = sl.examiner_id
        JOIN accounts ea ON ea.id = e.account_id
        WHERE 1=1
    """
    params: list[str] = []
    if q:
        sql += " AND (sa.full_name LIKE ? OR s.roll_number LIKE ? OR ex.title LIKE ? OR CAST(b.id AS TEXT) = ?)"
        like = f"%{q}%"
        params.extend([like, like, like, q])
    if status_filter:
        sql += " AND b.status = ?"
        params.append(status_filter)

    sql += " ORDER BY b.id DESC"
    rows = db.execute(sql, params).fetchall()
    return render_template("admin/bookings.html", bookings=rows, q=q, status_filter=status_filter)


@admin_bp.route("/bookings/<int:booking_id>/reschedule", methods=["GET", "POST"])
@require_roles("admin")
def reschedule_booking(booking_id: int):
    db = get_db()
    booking = db.execute(
        """
        SELECT b.*, sa.full_name AS student_name, s.roll_number,
               sl.examination_id, sl.slot_date, sl.start_time, sl.end_time, sl.examiner_id,
               ex.title AS exam_title, c.code AS course_code, ea.full_name AS examiner_name
        FROM bookings b
        JOIN students s ON s.id = b.student_id
        JOIN accounts sa ON sa.id = s.account_id
        JOIN exam_slots sl ON sl.id = b.slot_id
        JOIN examinations ex ON ex.id = sl.examination_id
        JOIN courses c ON c.id = ex.course_id
        JOIN examiners e ON e.id = sl.examiner_id
        JOIN accounts ea ON ea.id = e.account_id
        WHERE b.id = ?
        """,
        (booking_id,),
    ).fetchone()

    if booking is None:
        flash("Booking not found.", "warning")
        return redirect(url_for("admin.bookings"))

    candidate_slots = db.execute(
        """
        SELECT sl.*, a.full_name AS examiner_name, e.employee_code
        FROM exam_slots sl
        JOIN examiners e ON e.id = sl.examiner_id
        JOIN accounts a ON a.id = e.account_id
        WHERE sl.examination_id = ?
          AND sl.status IN ('Available', 'Full')
          AND sl.id != ?
          AND sl.available_seats > 0
        ORDER BY sl.slot_date, sl.start_time
        """,
        (booking["examination_id"], booking["slot_id"]),
    ).fetchall()

    approved_examiners = db.execute(
        """
        SELECT e.id, a.full_name, e.employee_code
        FROM examiners e
        JOIN accounts a ON a.id = e.account_id
        WHERE e.approval_status = 'Approved'
        ORDER BY a.full_name
        """
    ).fetchall()

    if request.method == "POST":
        action = request.form.get("action", "reschedule")
        if action == "change_examiner":
            new_examiner_id = request.form.get("examiner_id", type=int)
            if not new_examiner_id:
                flash("Select an examiner.", "danger")
                return redirect(url_for("admin.reschedule_booking", booking_id=booking_id))
            db.execute(
                "UPDATE exam_slots SET examiner_id = ? WHERE id = ?",
                (new_examiner_id, booking["slot_id"]),
            )
            db.execute(
                "INSERT OR IGNORE INTO exam_examiners (examination_id, examiner_id, assigned_at) VALUES (?, ?, ?)",
                (booking["examination_id"], new_examiner_id, now_str()),
            )
            db.commit()
            flash("Assigned examiner changed for this slot.", "success")
            return redirect(url_for("admin.bookings"))

        new_slot_id = request.form.get("new_slot_id", type=int)
        note = request.form.get("reschedule_note", "").strip()
        if not new_slot_id:
            flash("Select a target slot for rescheduling.", "danger")
            return redirect(url_for("admin.reschedule_booking", booking_id=booking_id))

        new_slot = db.execute("SELECT * FROM exam_slots WHERE id = ?", (new_slot_id,)).fetchone()
        if new_slot is None or new_slot["available_seats"] <= 0:
            flash("Selected target slot has no available seats.", "danger")
            return redirect(url_for("admin.reschedule_booking", booking_id=booking_id))

        old_slot = db.execute("SELECT * FROM exam_slots WHERE id = ?", (booking["slot_id"],)).fetchone()

        # Restore 1 seat to old slot if booking was active
        if booking["status"] == "Booked" and old_slot is not None:
            restored = min(old_slot["max_capacity"], old_slot["available_seats"] + 1)
            new_old_status = "Available" if restored > 0 and old_slot["status"] == "Full" else old_slot["status"]
            db.execute(
                "UPDATE exam_slots SET available_seats = ?, status = ? WHERE id = ?",
                (restored, new_old_status, old_slot["id"]),
            )

        # Deduct 1 seat from new slot
        remaining = new_slot["available_seats"] - 1
        next_slot_status = "Full" if remaining == 0 else "Available"
        db.execute(
            "UPDATE exam_slots SET available_seats = ?, status = ? WHERE id = ?",
            (remaining, next_slot_status, new_slot_id),
        )
        db.execute(
            "UPDATE bookings SET slot_id = ?, status = 'Booked', reschedule_note = ? WHERE id = ?",
            (new_slot_id, note or "Rescheduled by Admin", booking_id),
        )
        db.commit()
        flash("Booking rescheduled successfully.", "success")
        return redirect(url_for("admin.bookings"))

    return render_template(
        "admin/reschedule_booking.html",
        booking=booking,
        candidate_slots=candidate_slots,
        approved_examiners=approved_examiners,
    )


# ---------------------------------------------------------------------------
# Search & Summary Reports
# ---------------------------------------------------------------------------
@admin_bp.route("/search")
@require_roles("admin")
def search():
    db = get_db()
    q = request.args.get("q", "").strip()
    results = {"students": [], "examiners": [], "examinations": [], "bookings": []}

    if q:
        like = f"%{q}%"
        results["students"] = db.execute(
            """
            SELECT s.*, a.full_name, a.email
            FROM students s
            JOIN accounts a ON a.id = s.account_id
            WHERE a.full_name LIKE ? OR s.roll_number LIKE ? OR CAST(s.id AS TEXT) = ?
            """,
            (like, like, q),
        ).fetchall()

        results["examiners"] = db.execute(
            """
            SELECT e.*, a.full_name, a.email
            FROM examiners e
            JOIN accounts a ON a.id = e.account_id
            WHERE a.full_name LIKE ? OR e.employee_code LIKE ? OR CAST(e.id AS TEXT) = ?
            """,
            (like, like, q),
        ).fetchall()

        results["examinations"] = db.execute(
            """
            SELECT ex.*, c.code AS course_code
            FROM examinations ex
            JOIN courses c ON c.id = ex.course_id
            WHERE ex.title LIKE ? OR c.code LIKE ? OR CAST(ex.id AS TEXT) = ?
            """,
            (like, like, q),
        ).fetchall()

        results["bookings"] = db.execute(
            """
            SELECT b.*, sa.full_name AS student_name, s.roll_number, ex.title AS exam_title
            FROM bookings b
            JOIN students s ON s.id = b.student_id
            JOIN accounts sa ON sa.id = s.account_id
            JOIN exam_slots sl ON sl.id = b.slot_id
            JOIN examinations ex ON ex.id = sl.examination_id
            WHERE sa.full_name LIKE ? OR s.roll_number LIKE ? OR ex.title LIKE ? OR CAST(b.id AS TEXT) = ?
            """,
            (like, like, like, q),
        ).fetchall()

    return render_template("admin/search.html", q=q, results=results)


@admin_bp.route("/reports")
@require_roles("admin")
def reports():
    db = get_db()
    exam_stats = db.execute(
        """
        SELECT ex.id, ex.title, ex.status, c.code AS course_code,
               COUNT(DISTINCT sl.id) AS total_slots,
               COALESCE(SUM(sl.max_capacity), 0) AS total_capacity,
               COUNT(DISTINCT CASE WHEN b.status IN ('Booked', 'Completed') THEN b.id END) AS active_bookings,
               COUNT(DISTINCT ev.id) AS completed_evals
        FROM examinations ex
        JOIN courses c ON c.id = ex.course_id
        LEFT JOIN exam_slots sl ON sl.examination_id = ex.id
        LEFT JOIN bookings b ON b.slot_id = sl.id
        LEFT JOIN evaluations ev ON ev.booking_id = b.id
        GROUP BY ex.id
        ORDER BY ex.id DESC
        """
    ).fetchall()

    examiner_workload = db.execute(
        """
        SELECT a.full_name, e.employee_code, e.department,
               COUNT(DISTINCT sl.id) AS slot_count,
               COUNT(DISTINCT CASE WHEN b.status IN ('Booked', 'Completed') THEN b.id END) AS student_count,
               COUNT(DISTINCT ev.id) AS evaluated_count
        FROM examiners e
        JOIN accounts a ON a.id = e.account_id
        LEFT JOIN exam_slots sl ON sl.examiner_id = e.id
        LEFT JOIN bookings b ON b.slot_id = sl.id
        LEFT JOIN evaluations ev ON ev.booking_id = b.id
        WHERE e.approval_status = 'Approved'
        GROUP BY e.id
        ORDER BY student_count DESC, a.full_name
        """
    ).fetchall()

    return render_template(
        "admin/reports.html",
        exam_stats=exam_stats,
        examiner_workload=examiner_workload,
    )
