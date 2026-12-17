"""Programmatic SQLite database schema, connection management, and initial seed data."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from flask import Flask, current_app, g
from werkzeug.security import generate_password_hash


SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS accounts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    full_name TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('admin', 'examiner', 'student')),
    is_active INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS examiners (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL UNIQUE,
    employee_code TEXT NOT NULL UNIQUE,
    department TEXT NOT NULL,
    phone TEXT NOT NULL DEFAULT '',
    designation TEXT NOT NULL DEFAULT 'Faculty',
    approval_status TEXT NOT NULL DEFAULT 'Pending'
        CHECK (approval_status IN ('Pending', 'Approved', 'Deactivated')),
    FOREIGN KEY (account_id) REFERENCES accounts(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS students (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id INTEGER NOT NULL UNIQUE,
    roll_number TEXT NOT NULL UNIQUE,
    program TEXT NOT NULL,
    semester INTEGER NOT NULL DEFAULT 1,
    phone TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (account_id) REFERENCES accounts(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS courses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    code TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'Active' CHECK (status IN ('Active', 'Inactive')),
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS examinations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    course_id INTEGER NOT NULL,
    title TEXT NOT NULL,
    exam_type TEXT NOT NULL CHECK (exam_type IN ('Viva', 'Practical', 'Project Demo', 'Assessment')),
    duration_minutes INTEGER NOT NULL CHECK (duration_minutes > 0),
    max_marks REAL NOT NULL CHECK (max_marks > 0),
    slot_creation_start TEXT NOT NULL,
    slot_creation_end TEXT NOT NULL,
    booking_start TEXT NOT NULL,
    booking_end TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'Draft'
        CHECK (status IN ('Draft', 'Slot Creation', 'Booking Open', 'Closed', 'Completed')),
    results_published INTEGER NOT NULL DEFAULT 0,
    instructions TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    FOREIGN KEY (course_id) REFERENCES courses(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS exam_examiners (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    examination_id INTEGER NOT NULL,
    examiner_id INTEGER NOT NULL,
    assigned_at TEXT NOT NULL,
    UNIQUE (examination_id, examiner_id),
    FOREIGN KEY (examination_id) REFERENCES examinations(id) ON DELETE CASCADE,
    FOREIGN KEY (examiner_id) REFERENCES examiners(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS rubric_criteria (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    examination_id INTEGER NOT NULL,
    criterion_name TEXT NOT NULL,
    max_marks REAL NOT NULL CHECK (max_marks > 0),
    weightage REAL NOT NULL DEFAULT 0,
    description TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (examination_id) REFERENCES examinations(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS exam_slots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    examination_id INTEGER NOT NULL,
    examiner_id INTEGER NOT NULL,
    slot_date TEXT NOT NULL,
    start_time TEXT NOT NULL,
    end_time TEXT NOT NULL,
    venue TEXT NOT NULL DEFAULT 'Room 101',
    max_capacity INTEGER NOT NULL CHECK (max_capacity > 0),
    available_seats INTEGER NOT NULL CHECK (available_seats >= 0),
    status TEXT NOT NULL DEFAULT 'Available'
        CHECK (status IN ('Available', 'Full', 'Cancelled', 'Completed')),
    created_at TEXT NOT NULL,
    FOREIGN KEY (examination_id) REFERENCES examinations(id) ON DELETE CASCADE,
    FOREIGN KEY (examiner_id) REFERENCES examiners(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS bookings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id INTEGER NOT NULL,
    slot_id INTEGER NOT NULL,
    booked_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'Booked'
        CHECK (status IN ('Booked', 'Cancelled', 'Completed')),
    reschedule_note TEXT NOT NULL DEFAULT '',
    FOREIGN KEY (student_id) REFERENCES students(id) ON DELETE CASCADE,
    FOREIGN KEY (slot_id) REFERENCES exam_slots(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS evaluations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    booking_id INTEGER NOT NULL UNIQUE,
    examiner_id INTEGER NOT NULL,
    total_marks REAL NOT NULL DEFAULT 0,
    remarks TEXT NOT NULL DEFAULT '',
    evaluated_at TEXT NOT NULL,
    FOREIGN KEY (booking_id) REFERENCES bookings(id) ON DELETE CASCADE,
    FOREIGN KEY (examiner_id) REFERENCES examiners(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS evaluation_scores (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    evaluation_id INTEGER NOT NULL,
    rubric_id INTEGER NOT NULL,
    marks_awarded REAL NOT NULL CHECK (marks_awarded >= 0),
    UNIQUE (evaluation_id, rubric_id),
    FOREIGN KEY (evaluation_id) REFERENCES evaluations(id) ON DELETE CASCADE,
    FOREIGN KEY (rubric_id) REFERENCES rubric_criteria(id) ON DELETE CASCADE
);
"""


def get_db() -> sqlite3.Connection:
    """Return a request-scoped SQLite connection with row factory and foreign keys enabled."""
    if "db" not in g:
        db_path = current_app.config["DATABASE"]
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(db_path, detect_types=sqlite3.PARSE_DECLTYPES)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        g.db = conn
    return g.db


def close_db(_exc: Any = None) -> None:
    """Close the SQLite connection at the end of a request."""
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


def init_database(app: Flask, seed_demo: bool = True) -> None:
    """Create tables programmatically and ensure the default Admin and optional demo records exist."""
    db_path = Path(app.config["DATABASE"])
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    try:
        conn.executescript(SCHEMA_SQL)
        _ensure_admin(conn)
        if seed_demo:
            _seed_sample_data(conn)
        conn.commit()
    finally:
        conn.close()


def _now_str() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _ensure_admin(conn: sqlite3.Connection) -> None:
    existing = conn.execute(
        "SELECT id FROM accounts WHERE role = 'admin' LIMIT 1"
    ).fetchone()
    if existing is None:
        conn.execute(
            """
            INSERT INTO accounts (username, email, password_hash, full_name, role, is_active, created_at)
            VALUES (?, ?, ?, ?, 'admin', 1, ?)
            """,
            (
                "admin",
                "admin@emp.local",
                generate_password_hash("admin123"),
                "System Administrator",
                _now_str(),
            ),
        )


def _seed_sample_data(conn: sqlite3.Connection) -> None:
    """Populate realistic sample records only when no courses exist yet."""
    course_count = conn.execute("SELECT COUNT(*) FROM courses").fetchone()[0]
    if course_count > 0:
        return

    now = datetime.now()
    fmt_dt = "%Y-%m-%dT%H:%M"
    fmt_d = "%Y-%m-%d"
    ts = _now_str()

    # Sample Examiners (1 approved, 1 approved, 1 pending)
    examiner_defs = [
        ("examiner1", "sharma@emp.local", "examiner123", "Dr. Anita Sharma", "FAC-101", "Computer Science", "9876543210", "Associate Professor", "Approved"),
        ("examiner2", "verma@emp.local", "examiner123", "Prof. Rajesh Verma", "FAC-102", "Data Science", "9876543211", "Assistant Professor", "Approved"),
        ("examiner3", "meera@emp.local", "examiner123", "Dr. Meera Nair", "FAC-103", "Electronics", "9876543212", "Lecturer", "Pending"),
    ]
    examiner_ids: list[int] = []
    for uname, email, pwd, name, emp_code, dept, phone, desig, status in examiner_defs:
        cur = conn.execute(
            """
            INSERT INTO accounts (username, email, password_hash, full_name, role, is_active, created_at)
            VALUES (?, ?, ?, ?, 'examiner', 1, ?)
            """,
            (uname, email, generate_password_hash(pwd), name, ts),
        )
        acc_id = cur.lastrowid
        ex_cur = conn.execute(
            """
            INSERT INTO examiners (account_id, employee_code, department, phone, designation, approval_status)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (acc_id, emp_code, dept, phone, desig, status),
        )
        examiner_ids.append(ex_cur.lastrowid)

    # Sample Students
    student_defs = [
        ("student1", "aarav@emp.local", "student123", "Aarav Patel", "STU-2026-01", "B.Tech CSE", 5, "9123456701"),
        ("student2", "diya@emp.local", "student123", "Diya Menon", "STU-2026-02", "B.Tech CSE", 5, "9123456702"),
        ("student3", "kabir@emp.local", "student123", "Kabir Singh", "STU-2026-03", "B.Sc Data Science", 4, "9123456703"),
    ]
    student_ids: list[int] = []
    for uname, email, pwd, name, roll, prog, sem, phone in student_defs:
        cur = conn.execute(
            """
            INSERT INTO accounts (username, email, password_hash, full_name, role, is_active, created_at)
            VALUES (?, ?, ?, ?, 'student', 1, ?)
            """,
            (uname, email, generate_password_hash(pwd), name, ts),
        )
        acc_id = cur.lastrowid
        st_cur = conn.execute(
            """
            INSERT INTO students (account_id, roll_number, program, semester, phone)
            VALUES (?, ?, ?, ?, ?)
            """,
            (acc_id, roll, prog, sem, phone),
        )
        student_ids.append(st_cur.lastrowid)

    # Sample Courses
    c1 = conn.execute(
        "INSERT INTO courses (code, title, description, status, created_at) VALUES (?, ?, ?, 'Active', ?)",
        ("CS301", "Web Application Development", "Full-stack web systems with Flask, SQL, and server-side templates.", ts),
    ).lastrowid
    c2 = conn.execute(
        "INSERT INTO courses (code, title, description, status, created_at) VALUES (?, ?, ?, 'Active', ?)",
        ("CS305", "Database Management Systems", "Relational modeling, SQL querying, indexing, and transactions.", ts),
    ).lastrowid

    # Sample Examinations covering Slot Creation, Booking Open, and Completed
    exam_slot_creation = conn.execute(
        """
        INSERT INTO examinations (
            course_id, title, exam_type, duration_minutes, max_marks,
            slot_creation_start, slot_creation_end, booking_start, booking_end,
            status, results_published, instructions, created_at
        ) VALUES (?, ?, 'Project Demo', 30, 50, ?, ?, ?, ?, 'Slot Creation', 0, ?, ?)
        """,
        (
            c1,
            "Mid-Term Project Viva",
            (now - timedelta(days=2)).strftime(fmt_dt),
            (now + timedelta(days=5)).strftime(fmt_dt),
            (now + timedelta(days=6)).strftime(fmt_dt),
            (now + timedelta(days=12)).strftime(fmt_dt),
            "Keep your Flask prototype ready for live walkthrough.",
            ts,
        ),
    ).lastrowid

    exam_booking_open = conn.execute(
        """
        INSERT INTO examinations (
            course_id, title, exam_type, duration_minutes, max_marks,
            slot_creation_start, slot_creation_end, booking_start, booking_end,
            status, results_published, instructions, created_at
        ) VALUES (?, ?, 'Practical', 45, 50, ?, ?, ?, ?, 'Booking Open', 0, ?, ?)
        """,
        (
            c2,
            "SQL Lab Practical Exam",
            (now - timedelta(days=7)).strftime(fmt_dt),
            (now - timedelta(days=2)).strftime(fmt_dt),
            (now - timedelta(days=1)).strftime(fmt_dt),
            (now + timedelta(days=6)).strftime(fmt_dt),
            "Bring your lab record and student ID card.",
            ts,
        ),
    ).lastrowid

    exam_completed = conn.execute(
        """
        INSERT INTO examinations (
            course_id, title, exam_type, duration_minutes, max_marks,
            slot_creation_start, slot_creation_end, booking_start, booking_end,
            status, results_published, instructions, created_at
        ) VALUES (?, ?, 'Viva', 20, 40, ?, ?, ?, ?, 'Completed', 1, ?, ?)
        """,
        (
            c1,
            "Module 1 Oral Assessment",
            (now - timedelta(days=20)).strftime(fmt_dt),
            (now - timedelta(days=15)).strftime(fmt_dt),
            (now - timedelta(days=14)).strftime(fmt_dt),
            (now - timedelta(days=9)).strftime(fmt_dt),
            "Oral review of HTTP, Flask routing, and Jinja2 basics.",
            ts,
        ),
    ).lastrowid

    # Assign examiners to exams
    for eid in (exam_slot_creation, exam_booking_open, exam_completed):
        conn.execute(
            "INSERT INTO exam_examiners (examination_id, examiner_id, assigned_at) VALUES (?, ?, ?)",
            (eid, examiner_ids[0], ts),
        )
    conn.execute(
        "INSERT INTO exam_examiners (examination_id, examiner_id, assigned_at) VALUES (?, ?, ?)",
        (exam_booking_open, examiner_ids[1], ts),
    )

    # Rubrics
    r_open_1 = conn.execute(
        "INSERT INTO rubric_criteria (examination_id, criterion_name, max_marks, weightage, description) VALUES (?, ?, ?, ?, ?)",
        (exam_booking_open, "Schema & Normalization", 20, 40, "Correctness of SQLite tables, keys, and constraints."),
    ).lastrowid
    r_open_2 = conn.execute(
        "INSERT INTO rubric_criteria (examination_id, criterion_name, max_marks, weightage, description) VALUES (?, ?, ?, ?, ?)",
        (exam_booking_open, "Query Accuracy", 20, 40, "Joins, aggregations, and edge-case handling."),
    ).lastrowid
    r_open_3 = conn.execute(
        "INSERT INTO rubric_criteria (examination_id, criterion_name, max_marks, weightage, description) VALUES (?, ?, ?, ?, ?)",
        (exam_booking_open, "Viva Explanation", 10, 20, "Clarity when explaining design choices."),
    ).lastrowid

    r_comp_1 = conn.execute(
        "INSERT INTO rubric_criteria (examination_id, criterion_name, max_marks, weightage, description) VALUES (?, ?, ?, ?, ?)",
        (exam_completed, "Concept Clarity", 20, 50, "Understanding of core web principles."),
    ).lastrowid
    r_comp_2 = conn.execute(
        "INSERT INTO rubric_criteria (examination_id, criterion_name, max_marks, weightage, description) VALUES (?, ?, ?, ?, ?)",
        (exam_completed, "Code Walkthrough", 20, 50, "Ability to explain routes and templates."),
    ).lastrowid

    # Sample Slots
    slot_open_1 = conn.execute(
        """
        INSERT INTO exam_slots (
            examination_id, examiner_id, slot_date, start_time, end_time,
            venue, max_capacity, available_seats, status, created_at
        ) VALUES (?, ?, ?, '10:00', '10:45', 'Lab A-201', 4, 3, 'Available', ?)
        """,
        (exam_booking_open, examiner_ids[0], (now + timedelta(days=7)).strftime(fmt_d), ts),
    ).lastrowid

    conn.execute(
        """
        INSERT INTO exam_slots (
            examination_id, examiner_id, slot_date, start_time, end_time,
            venue, max_capacity, available_seats, status, created_at
        ) VALUES (?, ?, ?, '11:30', '12:15', 'Lab B-104', 3, 3, 'Available', ?)
        """,
        (exam_booking_open, examiner_ids[1], (now + timedelta(days=8)).strftime(fmt_d), ts),
    )

    slot_comp = conn.execute(
        """
        INSERT INTO exam_slots (
            examination_id, examiner_id, slot_date, start_time, end_time,
            venue, max_capacity, available_seats, status, created_at
        ) VALUES (?, ?, ?, '14:00', '14:20', 'Room C-12', 5, 4, 'Completed', ?)
        """,
        (exam_completed, examiner_ids[0], (now - timedelta(days=7)).strftime(fmt_d), ts),
    ).lastrowid

    # Sample Bookings (1 active booking on open exam, 1 completed + evaluated booking)
    conn.execute(
        "INSERT INTO bookings (student_id, slot_id, booked_at, status) VALUES (?, ?, ?, 'Booked')",
        (student_ids[0], slot_open_1, ts),
    )

    completed_booking_id = conn.execute(
        "INSERT INTO bookings (student_id, slot_id, booked_at, status) VALUES (?, ?, ?, 'Completed')",
        (student_ids[0], slot_comp, ts),
    ).lastrowid

    eval_id = conn.execute(
        "INSERT INTO evaluations (booking_id, examiner_id, total_marks, remarks, evaluated_at) VALUES (?, ?, 35.0, ?, ?)",
        (completed_booking_id, examiner_ids[0], "Good grasp of Flask routing and clean template layout.", ts),
    ).lastrowid

    conn.execute(
        "INSERT INTO evaluation_scores (evaluation_id, rubric_id, marks_awarded) VALUES (?, ?, 18.0)",
        (eval_id, r_comp_1),
    )
    conn.execute(
        "INSERT INTO evaluation_scores (evaluation_id, rubric_id, marks_awarded) VALUES (?, ?, 17.0)",
        (eval_id, r_comp_2),
    )
    # Keep unused rubric IDs referenced cleanly (no-op)
    _ = (r_open_1, r_open_2, r_open_3)
