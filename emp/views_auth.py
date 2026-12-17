"""Authentication, registration, and landing routes."""

from __future__ import annotations

import sqlite3

from flask import Blueprint, flash, g, redirect, render_template, request, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from emp.security import sign_in_account, sign_out_account
from emp.services import now_str
from emp.storage import get_db

auth_bp = Blueprint("auth", __name__)


def _redirect_for_role(role: str):
    if role == "admin":
        return redirect(url_for("admin.dashboard"))
    if role == "examiner":
        return redirect(url_for("examiner.dashboard"))
    return redirect(url_for("student.dashboard"))


@auth_bp.route("/")
def home():
    if g.account is not None:
        return _redirect_for_role(g.account["role"])
    return render_template("home.html")


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if g.account is not None:
        return _redirect_for_role(g.account["role"])

    if request.method == "POST":
        identifier = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not identifier or not password:
            flash("Please enter both username/email and password.", "danger")
            return render_template("auth/login.html")

        db = get_db()
        account = db.execute(
            "SELECT * FROM accounts WHERE username = ? OR email = ?",
            (identifier, identifier),
        ).fetchone()

        if account is None or not check_password_hash(account["password_hash"], password):
            flash("Invalid credentials. Please try again.", "danger")
            return render_template("auth/login.html")

        if not account["is_active"]:
            flash("This account has been deactivated. Contact Admin.", "warning")
            return render_template("auth/login.html")

        sign_in_account(account["id"], account["role"])

        if account["role"] == "examiner":
            profile = db.execute(
                "SELECT approval_status FROM examiners WHERE account_id = ?",
                (account["id"],),
            ).fetchone()
            if profile is None or profile["approval_status"] != "Approved":
                return redirect(url_for("auth.examiner_status"))

        flash(f"Welcome, {account['full_name']}!", "success")
        return _redirect_for_role(account["role"])

    return render_template("auth/login.html")


@auth_bp.route("/logout", methods=["POST", "GET"])
def logout():
    sign_out_account()
    flash("You have been logged out.", "info")
    return redirect(url_for("auth.login"))


@auth_bp.route("/register/student", methods=["GET", "POST"])
def register_student():
    if g.account is not None:
        return _redirect_for_role(g.account["role"])

    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        roll_number = request.form.get("roll_number", "").strip()
        program = request.form.get("program", "").strip()
        semester_raw = request.form.get("semester", "1").strip()
        phone = request.form.get("phone", "").strip()

        if not all([full_name, username, email, password, roll_number, program]):
            flash("All required fields must be filled.", "danger")
            return render_template("auth/register_student.html")

        try:
            semester = max(1, int(semester_raw))
        except ValueError:
            flash("Semester must be a valid number.", "danger")
            return render_template("auth/register_student.html")

        db = get_db()
        try:
            cur = db.execute(
                """
                INSERT INTO accounts (username, email, password_hash, full_name, role, is_active, created_at)
                VALUES (?, ?, ?, ?, 'student', 1, ?)
                """,
                (username, email, generate_password_hash(password), full_name, now_str()),
            )
            db.execute(
                """
                INSERT INTO students (account_id, roll_number, program, semester, phone)
                VALUES (?, ?, ?, ?, ?)
                """,
                (cur.lastrowid, roll_number, program, semester, phone),
            )
            db.commit()
        except sqlite3.IntegrityError:
            db.rollback()
            flash("Username, email, or roll number already exists.", "danger")
            return render_template("auth/register_student.html")

        flash("Student registration successful. You can now log in.", "success")
        return redirect(url_for("auth.login"))

    return render_template("auth/register_student.html")


@auth_bp.route("/register/examiner", methods=["GET", "POST"])
def register_examiner():
    if g.account is not None:
        return _redirect_for_role(g.account["role"])

    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip()
        password = request.form.get("password", "")
        employee_code = request.form.get("employee_code", "").strip()
        department = request.form.get("department", "").strip()
        designation = request.form.get("designation", "Faculty").strip() or "Faculty"
        phone = request.form.get("phone", "").strip()

        if not all([full_name, username, email, password, employee_code, department]):
            flash("All required fields must be filled.", "danger")
            return render_template("auth/register_examiner.html")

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
                VALUES (?, ?, ?, ?, ?, 'Pending')
                """,
                (cur.lastrowid, employee_code, department, phone, designation),
            )
            db.commit()
        except sqlite3.IntegrityError:
            db.rollback()
            flash("Username, email, or employee code already exists.", "danger")
            return render_template("auth/register_examiner.html")

        flash("Examiner registered! Please wait for Admin approval before accessing your dashboard.", "info")
        return redirect(url_for("auth.login"))

    return render_template("auth/register_examiner.html")


@auth_bp.route("/examiner-status")
def examiner_status():
    if g.account is None:
        return redirect(url_for("auth.login"))
    if g.account["role"] != "examiner":
        return _redirect_for_role(g.account["role"])
    if g.examiner_profile and g.examiner_profile["approval_status"] == "Approved":
        return redirect(url_for("examiner.dashboard"))
    return render_template("auth/examiner_status.html", profile=g.examiner_profile)
