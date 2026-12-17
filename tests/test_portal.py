"""End-to-end tests for the Examination Management Portal."""

from __future__ import annotations

import os
import tempfile
import unittest
from datetime import datetime, timedelta

from emp import create_app


class PortalTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.db_fd, self.db_path = tempfile.mkstemp(suffix=".sqlite3")
        self.app = create_app(
            {
                "TESTING": True,
                "DATABASE": self.db_path,
                "SEED_DEMO": False,
            }
        )
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        os.close(self.db_fd)
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    def _login(self, username: str, password: str):
        return self.client.post(
            "/login",
            data={"username": username, "password": password},
            follow_redirects=True,
        )

    def _logout(self):
        return self.client.post("/logout", follow_redirects=True)

    def test_preseeded_admin_login_and_role_protection(self) -> None:
        resp = self.client.get("/admin/dashboard")
        self.assertEqual(resp.status_code, 302)

        resp = self._login("admin", "admin123")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Admin Dashboard", resp.data)

        # Admin cannot access student-only pages
        resp = self.client.get("/student/dashboard")
        self.assertEqual(resp.status_code, 403)

    def test_examiner_approval_gate_and_full_exam_lifecycle(self) -> None:
        now = datetime.now()
        fmt = "%Y-%m-%dT%H:%M"

        # 1. Register examiner -> initially pending
        resp = self.client.post(
            "/register/examiner",
            data={
                "full_name": "Dr. Priya Rao",
                "username": "priya",
                "email": "priya@emp.local",
                "password": "pass123",
                "employee_code": "EMP-901",
                "department": "CS",
                "designation": "Professor",
                "phone": "9999999999",
            },
            follow_redirects=True,
        )
        self.assertIn(b"wait for Admin approval", resp.data)

        resp = self._login("priya", "pass123")
        self.assertIn(b"Pending Approval", resp.data)
        resp = self.client.get("/examiner/dashboard", follow_redirects=True)
        self.assertIn(b"Pending Approval", resp.data)
        self._logout()

        # 2. Register two students
        for idx in (1, 2):
            self.client.post(
                "/register/student",
                data={
                    "full_name": f"Student {idx}",
                    "username": f"stu{idx}",
                    "email": f"stu{idx}@emp.local",
                    "password": "pass123",
                    "roll_number": f"ROLL-{idx}",
                    "program": "B.Tech",
                    "semester": "6",
                    "phone": "8888888888",
                },
                follow_redirects=True,
            )

        # 3. Admin approves examiner, creates course, exam, rubric, assigns examiner
        self._login("admin", "admin123")
        self.client.post("/admin/examiners/1/status", data={"approval_status": "Approved"})

        self.client.post(
            "/admin/courses/new",
            data={"code": "CS401", "title": "Algorithms", "description": "Core algo", "status": "Active"},
        )
        self.client.post(
            "/admin/examinations/new",
            data={
                "course_id": "1",
                "title": "Algo Viva",
                "exam_type": "Viva",
                "duration_minutes": "30",
                "max_marks": "30",
                "slot_creation_start": (now - timedelta(days=1)).strftime(fmt),
                "slot_creation_end": (now + timedelta(days=2)).strftime(fmt),
                "booking_start": (now + timedelta(days=3)).strftime(fmt),
                "booking_end": (now + timedelta(days=5)).strftime(fmt),
                "status": "Slot Creation",
                "instructions": "Be ready",
            },
        )
        self.client.post("/admin/examinations/1/assign-examiner", data={"examiner_id": "1"})
        self.client.post(
            "/admin/examinations/1/rubrics/add",
            data={"criterion_name": "Complexity", "max_marks": "15", "weightage": "50"},
        )
        self.client.post(
            "/admin/examinations/1/rubrics/add",
            data={"criterion_name": "Correctness", "max_marks": "15", "weightage": "50"},
        )
        self._logout()

        # 4. Approved examiner creates a slot with capacity=1 and updates it before booking starts
        self._login("priya", "pass123")
        resp = self.client.get("/examiner/dashboard")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"Algo Viva", resp.data)

        resp = self.client.post(
            "/examiner/slots/new",
            data={
                "examination_id": "1",
                "slot_date": (now + timedelta(days=6)).strftime("%Y-%m-%d"),
                "start_time": "10:00",
                "end_time": "10:30",
                "venue": "Lab 1",
                "max_capacity": "1",
            },
            follow_redirects=True,
        )
        self.assertIn(b"Examination slot created", resp.data)
        self._logout()

        # 5. Admin opens student booking window (adjusting booking_start to past so booking is active)
        self._login("admin", "admin123")
        self.client.post(
            "/admin/examinations/1/edit",
            data={
                "course_id": "1",
                "title": "Algo Viva",
                "exam_type": "Viva",
                "duration_minutes": "30",
                "max_marks": "30",
                "slot_creation_start": (now - timedelta(days=5)).strftime(fmt),
                "slot_creation_end": (now - timedelta(days=2)).strftime(fmt),
                "booking_start": (now - timedelta(days=1)).strftime(fmt),
                "booking_end": (now + timedelta(days=2)).strftime(fmt),
                "status": "Booking Open",
                "instructions": "Be ready",
            },
        )
        self._logout()

        # 6. Examiner cannot edit slot once booking has started
        self._login("priya", "pass123")
        resp = self.client.get("/examiner/slots/1/edit", follow_redirects=True)
        self.assertIn(b"Slots cannot be modified", resp.data)
        self._logout()

        # 7. Student 1 books slot (capacity=1 -> slot becomes Full), duplicate prevented
        self._login("stu1", "pass123")
        resp = self.client.post("/student/slots/1/book", follow_redirects=True)
        self.assertIn(b"booked successfully", resp.data)

        resp = self.client.post("/student/slots/1/book", follow_redirects=True)
        self.assertIn(b"already have an active booking", resp.data)
        self._logout()

        # 8. Student 2 cannot overbook the full slot
        self._login("stu2", "pass123")
        resp = self.client.post("/student/slots/1/book", follow_redirects=True)
        self.assertIn(b"already full", resp.data)
        self._logout()

        # 9. Examiner evaluates Student 1 using rubrics
        self._login("priya", "pass123")
        resp = self.client.post(
            "/examiner/evaluate/1",
            data={"rubric_1": "13", "rubric_2": "14", "remarks": "Very good"},
            follow_redirects=True,
        )
        self.assertIn(b"Evaluation marks and remarks saved", resp.data)
        self._logout()

        # 10. Admin publishes results, Student 1 views & downloads scorecard
        self._login("admin", "admin123")
        self.client.post("/admin/examinations/1/toggle-results", follow_redirects=True)
        self._logout()

        self._login("stu1", "pass123")
        resp = self.client.get("/student/results/1/scorecard")
        self.assertEqual(resp.status_code, 200)
        self.assertIn(b"27.0 / 30.0", resp.data)
        self.assertIn(b"Very good", resp.data)

        dl = self.client.get("/student/results/1/download")
        self.assertEqual(dl.status_code, 200)
        self.assertIn(b"Complexity: 13.0 / 15.0", dl.data)

    def test_booking_cancellation_and_admin_reschedule(self) -> None:
        now = datetime.now()
        fmt = "%Y-%m-%dT%H:%M"

        self._login("admin", "admin123")
        self.client.post("/admin/courses/new", data={"code": "CS101", "title": "Intro", "status": "Active"})
        self.client.post(
            "/admin/examinations/new",
            data={
                "course_id": "1",
                "title": "Lab Exam",
                "exam_type": "Practical",
                "duration_minutes": "45",
                "max_marks": "50",
                "slot_creation_start": (now - timedelta(days=5)).strftime(fmt),
                "slot_creation_end": (now + timedelta(days=2)).strftime(fmt),
                "booking_start": (now - timedelta(days=1)).strftime(fmt),
                "booking_end": (now + timedelta(days=5)).strftime(fmt),
                "status": "Slot Creation",
            },
        )
        self.client.post(
            "/admin/examiners/new",
            data={
                "full_name": "Ex One",
                "username": "ex1",
                "email": "ex1@emp.local",
                "password": "p1",
                "employee_code": "E1",
                "department": "CSE",
            },
        )
        self.client.post(
            "/admin/examiners/new",
            data={
                "full_name": "Ex Two",
                "username": "ex2",
                "email": "ex2@emp.local",
                "password": "p2",
                "employee_code": "E2",
                "department": "CSE",
            },
        )
        self.client.post("/admin/examinations/1/assign-examiner", data={"examiner_id": "1"})
        self.client.post("/admin/examinations/1/assign-examiner", data={"examiner_id": "2"})
        self._logout()

        # Ex1 creates Slot 1, Ex2 creates Slot 2
        self._login("ex1", "p1")
        self.client.post(
            "/examiner/slots/new",
            data={
                "examination_id": "1",
                "slot_date": (now + timedelta(days=6)).strftime("%Y-%m-%d"),
                "start_time": "09:00",
                "end_time": "09:45",
                "venue": "R1",
                "max_capacity": "1",
            },
        )
        self._logout()

        self._login("ex2", "p2")
        self.client.post(
            "/examiner/slots/new",
            data={
                "examination_id": "1",
                "slot_date": (now + timedelta(days=7)).strftime("%Y-%m-%d"),
                "start_time": "11:00",
                "end_time": "11:45",
                "venue": "R2",
                "max_capacity": "2",
            },
        )
        self._logout()

        # Open booking and register student
        self._login("admin", "admin123")
        self.client.post("/admin/examinations/1/status", data={"status": "Booking Open"})
        self._logout()

        self.client.post(
            "/register/student",
            data={
                "full_name": "Sam",
                "username": "sam",
                "email": "sam@emp.local",
                "password": "pass",
                "roll_number": "R10",
                "program": "BSc",
                "semester": "2",
            },
        )
        self._login("sam", "pass")
        self.client.post("/student/slots/1/book")

        # Cancel and verify seat re-opens
        resp = self.client.post("/student/bookings/1/cancel", follow_redirects=True)
        self.assertIn(b"Booking cancelled", resp.data)
        resp = self.client.post("/student/slots/1/book", follow_redirects=True)
        self.assertIn(b"booked successfully", resp.data)
        self._logout()

        # Admin reschedules booking #2 from Slot 1 to Slot 2 and checks API
        self._login("admin", "admin123")
        resp = self.client.post(
            "/admin/bookings/2/reschedule",
            data={"action": "reschedule", "new_slot_id": "2", "reschedule_note": "Moved to R2"},
            follow_redirects=True,
        )
        self.assertIn(b"Booking rescheduled successfully", resp.data)

        api_resp = self.client.get("/api/v1/examinations")
        self.assertEqual(api_resp.status_code, 200)
        self.assertEqual(len(api_resp.get_json()["examinations"]), 1)


if __name__ == "__main__":
    unittest.main()
