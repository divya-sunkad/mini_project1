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
          password=os.getenv("DB_PASSWORD", ""), database=os.getenv("DB_NAME", "attendance_db"))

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
