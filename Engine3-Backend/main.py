"""ENGINE 3: Logic & Rule - FastAPI backend.  Run: uvicorn main:app --reload"""
import os
from datetime import date
from typing import Literal

import mysql.connector
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, EmailStr, Field

import logic

DB = dict(host=os.getenv("DB_HOST", "localhost"), user=os.getenv("DB_USER", "root"),
          password=os.getenv("DB_PASSWORD", "root123"), database=os.getenv("DB_NAME", "attendance_db"))

app = FastAPI(title="Student Attendance Shortage Report System")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


def run(sql, params=(), fetch=False):
    conn = mysql.connector.connect(**DB)
    try:
        cur = conn.cursor(dictionary=True)
        cur.execute(sql, params)
        rows = cur.fetchall() if fetch else None
        conn.commit()
        return rows
    finally:
        conn.close()


def audit(action, key, details=""):
    run("INSERT INTO audit_log(action, record_key, details) VALUES (%s,%s,%s)", (action, key, details))


class Student(BaseModel):
    usn: str
    name: str = Field(min_length=2, max_length=100)
    email: EmailStr
    division: str = Field(pattern="^[A-Z]$")
    semester: int = Field(ge=1, le=8)


class Subject(BaseModel):
    code: str = Field(min_length=2, max_length=10)
    name: str = Field(min_length=2, max_length=100)
    semester: int = Field(ge=1, le=8)


class Attendance(BaseModel):
    usn: str
    subject_code: str
    class_date: date
    status: Literal["P", "A"]


@app.post("/students", status_code=201)
def add_student(s: Student):
    if not logic.validate_usn(s.usn):
        raise HTTPException(422, "Invalid USN format (example: 01FE24BCA276)")
    try:
        run("INSERT INTO students VALUES (%s,%s,%s,%s,%s)",
            (s.usn, s.name, s.email, s.division, s.semester))
    except mysql.connector.IntegrityError:
        raise HTTPException(409, "Student with this USN or email already exists")
    audit("ADD_STUDENT", s.usn, s.name)
    return {"message": "Student added"}


@app.get("/students")
def list_students():
    return run("SELECT * FROM students ORDER BY usn", fetch=True)


@app.post("/subjects", status_code=201)
def add_subject(s: Subject):
    try:
        run("INSERT INTO subjects VALUES (%s,%s,%s)", (s.code, s.name, s.semester))
    except mysql.connector.IntegrityError:
        raise HTTPException(409, "Subject code already exists")
    audit("ADD_SUBJECT", s.code, s.name)
    return {"message": "Subject added"}


@app.get("/subjects")
def list_subjects():
    return run("SELECT * FROM subjects ORDER BY code", fetch=True)


@app.post("/attendance", status_code=201)
def mark_attendance(a: Attendance):
    try:
        logic.validate_class_date(a.class_date)
    except ValueError as e:
        raise HTTPException(422, str(e))
    if not run("SELECT 1 FROM students WHERE usn=%s", (a.usn,), fetch=True):
        raise HTTPException(404, "Student not found")
    if not run("SELECT 1 FROM subjects WHERE code=%s", (a.subject_code,), fetch=True):
        raise HTTPException(404, "Subject not found")
    try:
        run("INSERT INTO attendance(usn, subject_code, class_date, status) VALUES (%s,%s,%s,%s)",
            (a.usn, a.subject_code, a.class_date, a.status))
    except mysql.connector.IntegrityError:
        raise HTTPException(409, "Attendance already marked for this student, subject and date")
    audit("MARK_ATTENDANCE", f"{a.usn}|{a.subject_code}|{a.class_date}", a.status)
    return {"message": "Attendance marked"}


@app.get("/report/shortage")
def shortage_report(threshold: float = 75):
    if not 0 < threshold < 100:
        raise HTTPException(422, "threshold must be between 0 and 100 (exclusive)")
    rows = run("SELECT * FROM v_attendance_summary", fetch=True)
    out = []
    for r in rows:
        present, total = int(r["present"]), int(r["total"])
        if logic.is_shortage(present, total, threshold):
            out.append({**r, "present": present, "total": total, "percentage": float(r["percentage"]),
                        "message": logic.shortage_message(r["name"], r["subject_name"], present, total, threshold)})
    return {"threshold": threshold, "count": len(out), "students": out}


@app.get("/report/student/{usn}")
def student_report(usn: str):
    rows = run("SELECT * FROM v_attendance_summary WHERE usn=%s", (usn,), fetch=True)
    if not rows:
        raise HTTPException(404, "No attendance found for this student")
    return [{**r, "present": int(r["present"]), "total": int(r["total"]), "percentage": float(r["percentage"])}
            for r in rows]


@app.get("/audit")
def audit_trail():
    return run("SELECT * FROM audit_log ORDER BY id DESC LIMIT 100", fetch=True)


# ============================================================
# ADDITIONAL FEATURES: FACULTY, ATTENDANCE CORRECTION, REPORTS
# Add this block at the END of main.py
# ============================================================

class FacultyInput(BaseModel):
    faculty_name: str = Field(min_length=2, max_length=100)
    email: EmailStr
    department: str = Field(min_length=2, max_length=100)


class FacultySubjectInput(BaseModel):
    faculty_id: int = Field(gt=0)
    subject_code: str = Field(min_length=2, max_length=20)


class FacultyAttendance(Attendance):
    faculty_id: int = Field(gt=0)


class AttendanceCorrection(BaseModel):
    faculty_id: int = Field(gt=0)
    status: Literal["P", "A"]


def check_faculty_assignment(faculty_id, subject_code):
    assigned = run(
        """
        SELECT 1 FROM faculty_subject
        WHERE faculty_id=%s AND subject_code=%s
        """,
        (faculty_id, subject_code),
        fetch=True
    )
    if not assigned:
        raise HTTPException(
            403,
            "This faculty member is not assigned to this subject"
        )


@app.get("/health")
def health_check():
    try:
        run("SELECT 1")
        return {"status": "ok", "database": "connected"}
    except mysql.connector.Error:
        raise HTTPException(503, "Database connection failed")


# ---------------- FACULTY MANAGEMENT ----------------

@app.post("/faculty", status_code=201)
def add_faculty(f: FacultyInput):
    try:
        run(
            """
            INSERT INTO faculty
            (faculty_name, email, department)
            VALUES (%s, %s, %s)
            """,
            (f.faculty_name, f.email, f.department)
        )
    except mysql.connector.IntegrityError:
        raise HTTPException(409, "Faculty email already exists")

    audit("ADD_FACULTY", f.email, f.faculty_name)
    return {"message": "Faculty added successfully"}


@app.get("/faculty")
def list_faculty():
    return run(
        """
        SELECT faculty_id, faculty_name, email, department
        FROM faculty
        ORDER BY faculty_name
        """,
        fetch=True
    )


# ---------------- FACULTY-SUBJECT ALLOCATION ----------------

@app.post("/faculty-subjects", status_code=201)
def allocate_faculty_subject(a: FacultySubjectInput):
    faculty = run(
        "SELECT faculty_id FROM faculty WHERE faculty_id=%s",
        (a.faculty_id,),
        fetch=True
    )

    if not faculty:
        raise HTTPException(404, "Faculty not found")

    subject = run(
        "SELECT code FROM subjects WHERE code=%s",
        (a.subject_code,),
        fetch=True
    )

    if not subject:
        raise HTTPException(404, "Subject not found")

    try:
        run(
            """
            INSERT INTO faculty_subject (faculty_id, subject_code)
            VALUES (%s, %s)
            """,
            (a.faculty_id, a.subject_code)
        )
    except mysql.connector.IntegrityError:
        raise HTTPException(409, "This faculty-subject allocation already exists")

    audit(
        "ALLOCATE_SUBJECT",
        str(a.faculty_id),
        a.subject_code
    )
    return {"message": "Subject allocated to faculty successfully"}


@app.get("/faculty-subjects")
def list_faculty_subjects():
    return run(
        """
        SELECT fs.allocation_id, f.faculty_id, f.faculty_name,
               s.code AS subject_code, s.name AS subject_name
        FROM faculty_subject fs
        JOIN faculty f ON f.faculty_id = fs.faculty_id
        JOIN subjects s ON s.code = fs.subject_code
        ORDER BY f.faculty_name, s.code
        """,
        fetch=True
    )


# ---------------- FACULTY MARKS NEW ATTENDANCE ----------------

@app.post("/attendance/faculty", status_code=201)
def faculty_mark_attendance(a: FacultyAttendance):
    try:
        logic.validate_class_date(a.class_date)
    except ValueError as e:
        raise HTTPException(422, str(e))

    check_faculty_assignment(a.faculty_id, a.subject_code)

    if not run(
        "SELECT usn FROM students WHERE usn=%s",
        (a.usn,),
        fetch=True
    ):
        raise HTTPException(404, "Student not found")

    try:
        run(
            """
            INSERT INTO attendance
            (usn, subject_code, class_date, status)
            VALUES (%s, %s, %s, %s)
            """,
            (a.usn, a.subject_code, a.class_date, a.status)
        )
    except mysql.connector.IntegrityError:
        raise HTTPException(
            409,
            "Attendance already exists for this student, subject and date"
        )

    audit(
        "FACULTY_MARK_ATTENDANCE",
        f"{a.usn}|{a.subject_code}|{a.class_date}",
        f"Faculty ID: {a.faculty_id}; Status: {a.status}"
    )

    return {"message": "Attendance marked successfully"}


# ---------------- VIEW INDIVIDUAL ATTENDANCE RECORDS ----------------

@app.get("/attendance/records")
def attendance_records():
    return run(
        """
        SELECT a.id, a.usn, s.name,
               a.subject_code, sub.name AS subject_name,
               a.class_date, a.status
        FROM attendance a
        JOIN students s ON s.usn = a.usn
        JOIN subjects sub ON sub.code = a.subject_code
        ORDER BY a.class_date DESC, a.id DESC
        """,
        fetch=True
    )


# ---------------- CORRECT PREVIOUS ATTENDANCE ----------------

@app.put("/attendance/{attendance_id}")
def correct_attendance(
    attendance_id: int,
    correction: AttendanceCorrection
):
    records = run(
        """
        SELECT id, usn, subject_code, status
        FROM attendance
        WHERE id=%s
        """,
        (attendance_id,),
        fetch=True
    )

    if not records:
        raise HTTPException(404, "Attendance record not found")

    record = records[0]

    check_faculty_assignment(
        correction.faculty_id,
        record["subject_code"]
    )

    old_status = record["status"]

    if old_status == correction.status:
        return {"message": "Attendance already has this status"}

    run(
        "UPDATE attendance SET status=%s WHERE id=%s",
        (correction.status, attendance_id)
    )

    audit(
        "CORRECT_ATTENDANCE",
        str(attendance_id),
        f"Faculty ID: {correction.faculty_id}; "
        f"{old_status} to {correction.status}"
    )

    return {"message": "Attendance corrected successfully"}


# ---------------- ALL STUDENTS ATTENDANCE REPORT ----------------



@app.get("/report/all")
def all_students_report():
    rows = run(
        """
        SELECT
            s.usn,
            s.name,
            s.division,
            s.semester,
            sub.code AS subject_code,
            sub.name AS subject_name,

            COALESCE(
                SUM(CASE WHEN a.status = 'P' THEN 1 ELSE 0 END),
                0
            ) AS present,

            COUNT(a.id) AS total,

            CASE
                WHEN COUNT(a.id) = 0 THEN 0
                ELSE ROUND(
                    SUM(CASE WHEN a.status = 'P' THEN 1 ELSE 0 END)
                    * 100.0 / COUNT(a.id),
                    2
                )
            END AS percentage

        FROM students s

        CROSS JOIN subjects sub

        LEFT JOIN attendance a
            ON a.usn = s.usn
            AND a.subject_code = sub.code

        GROUP BY
            s.usn,
            s.name,
            s.division,
            s.semester,
            sub.code,
            sub.name

        ORDER BY s.usn
        """,
        fetch=True
    )

    return {
        "count": len(rows),
        "students": rows
    }
