# Examination Management Portal (EMP)

A role-based web application built with **Flask**, **Jinja2**, **HTML/CSS**, **Bootstrap 5**, and **SQLite** (with zero JavaScript required for core functionality).

## Key Features

- **Role-Based Access Control**: Pre-seeded Administrator, self-registered Examiners (requiring Admin approval), and self-registered Students.
- **Admin**: Course CRUD, Examination CRUD & timelines, Rubric criteria management, Examiner approval/deactivation, Examiner assignment/reassignment, Slot & Booking oversight, Booking rescheduling, Global search, and Summary reports.
- **Examiner**: View assigned examinations, create/update/remove slots within valid windows before booking begins, view booked students, and evaluate students using examination rubrics.
- **Student**: Search/filter examinations, book open slots (with atomic seat tracking, auto-full closure, and duplicate prevention), cancel before deadline, view booking history, edit profile, and view/download published scorecards.
- **JSON API**: Read endpoints under `/api/v1/examinations`, `/api/v1/examiners`, `/api/v1/students`, and `/api/v1/bookings`.

## Setup & Run Locally

```powershell
# Activate virtual environment
.venv\Scripts\Activate.ps1

# Install dependency (if not already installed)
pip install Flask

# Start the server
python run.py
```

Open `http://127.0.0.1:5000` in your browser. The SQLite database (`instance/emp.sqlite3`) is created and seeded programmatically on startup.

## Default Demo Accounts

| Role | Username | Password |
| :--- | :--- | :--- |
| Admin | `admin` | `admin123` |
| Examiner (Approved) | `examiner1` | `examiner123` |
| Student | `student1` | `student123` |

## Run Tests

```powershell
.venv\Scripts\python.exe -m unittest discover -s tests -v
```
