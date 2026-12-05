from contextlib import asynccontextmanager, contextmanager
from datetime import date
import hashlib
import hmac
import os
import secrets
import sqlite3
import time
from typing import Literal, Optional

from fastapi import Depends, FastAPI, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field


@contextmanager
def database():
    connection = sqlite3.connect(os.getenv("GYM_MATE_DB", "gym-mate.sqlite3"))
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        with connection:
            yield connection
    finally:
        connection.close()


@asynccontextmanager
async def lifespan(app):
    with database() as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS gyms (
                id INTEGER PRIMARY KEY, name TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY, gym_id INTEGER NOT NULL REFERENCES gyms,
                role TEXT NOT NULL, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE,
                password TEXT NOT NULL, trainer_id INTEGER REFERENCES users,
                details TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS sessions (
                digest TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users,
                expires INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS plans (
                trainee_id INTEGER NOT NULL REFERENCES users, day TEXT NOT NULL,
                workout TEXT NOT NULL, diet TEXT NOT NULL,
                workout_done INTEGER NOT NULL DEFAULT 0, diet_done INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (trainee_id, day)
            );
            CREATE TABLE IF NOT EXISTS progress (
                trainee_id INTEGER NOT NULL REFERENCES users, day TEXT NOT NULL,
                weight_kg REAL, notes TEXT NOT NULL,
                PRIMARY KEY (trainee_id, day)
            );
        """)
    yield


app = FastAPI(title="Gym Mate", lifespan=lifespan)
bearer = HTTPBearer(auto_error=False)


class Credentials(BaseModel):
    email: str = Field(pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$", max_length=254)
    password: str = Field(min_length=8, max_length=128)


class Profile(Credentials):
    name: str = Field(min_length=1, max_length=100)


class GymRegistration(Profile):
    gym_name: str = Field(min_length=1, max_length=100)


class Member(Profile):
    role: Literal["trainer", "trainee"]
    trainer_id: Optional[int] = None
    details: str = Field(default="", max_length=4000)


class Plan(BaseModel):
    workout: str = Field(max_length=8000)
    diet: str = Field(max_length=8000)


class Completion(BaseModel):
    workout_done: bool
    diet_done: bool


class Progress(BaseModel):
    weight_kg: Optional[float] = Field(default=None, gt=0, le=1000)
    notes: str = Field(default="", max_length=4000)


def password_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=32768,
                            r=8, p=1, maxmem=64 * 1024 * 1024)
    return f"{salt}:{digest.hex()}"


def digest_token(token):
    return hashlib.sha256(token.encode()).hexdigest()


def profile(user):
    return {key: user[key] for key in ("id", "gym_id", "role", "name", "email",
                                       "trainer_id", "details")}


def create_user(db, data, gym_id, role, trainer_id=None, details=""):
    if not data.name.strip():
        raise HTTPException(422, "Enter a name")
    try:
        key = db.execute(
            """INSERT INTO users (gym_id, role, name, email, password, trainer_id, details)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (gym_id, role, data.name.strip(), data.email.lower(),
             password_hash(data.password), trainer_id, details.strip()),
        ).lastrowid
    except sqlite3.IntegrityError:
        raise HTTPException(409, "Email already registered")
    return db.execute("SELECT * FROM users WHERE id = ?", (key,)).fetchone()


def current_user(credentials: HTTPAuthorizationCredentials = Depends(bearer)):
    if credentials:
        with database() as db:
            user = db.execute(
                """SELECT users.* FROM users JOIN sessions ON sessions.user_id = users.id
                   WHERE sessions.digest = ? AND sessions.expires > ?""",
                (digest_token(credentials.credentials), int(time.time())),
            ).fetchone()
        if user:
            return user
    raise HTTPException(401, "Sign in to continue")


def require_role(user, role):
    if user["role"] != role:
        raise HTTPException(403, "This action is unavailable for your account")


def issue_session(db, user):
    now = int(time.time())
    token = secrets.token_urlsafe(32)
    db.execute("DELETE FROM sessions WHERE expires <= ?", (now,))
    db.execute("INSERT INTO sessions VALUES (?, ?, ?)",
               (digest_token(token), user["id"], now + 86400))
    return {"token": token, "user": profile(user)}


@app.post("/gyms", status_code=201)
def register_gym(data: GymRegistration):
    if not data.gym_name.strip():
        raise HTTPException(422, "Enter a gym name")
    with database() as db:
        gym_id = db.execute("INSERT INTO gyms (name) VALUES (?)",
                            (data.gym_name.strip(),)).lastrowid
        return issue_session(db, create_user(db, data, gym_id, "owner"))


@app.post("/login")
def login(data: Credentials):
    with database() as db:
        user = db.execute("SELECT * FROM users WHERE email = ?", (data.email.lower(),)).fetchone()
        stored = user["password"] if user else ""
        salt = stored.split(":")[0] if user else "0" * 32
        if not hmac.compare_digest(stored, password_hash(data.password, salt)):
            raise HTTPException(401, "Incorrect email or password")
        return issue_session(db, user)


@app.post("/logout", status_code=204)
def logout(credentials: HTTPAuthorizationCredentials = Depends(bearer)):
    if credentials:
        with database() as db:
            db.execute("DELETE FROM sessions WHERE digest = ?", (digest_token(credentials.credentials),))


@app.get("/members")
def members(user=Depends(current_user)):
    with database() as db:
        if user["role"] == "owner":
            rows = db.execute(
                "SELECT * FROM users WHERE gym_id = ? AND role != 'owner' ORDER BY name",
                (user["gym_id"],),
            )
        else:
            require_role(user, "trainer")
            rows = db.execute(
                "SELECT * FROM users WHERE gym_id = ? AND trainer_id = ? ORDER BY name",
                (user["gym_id"], user["id"]),
            )
        return [profile(row) for row in rows]


@app.post("/members", status_code=201)
def add_member(data: Member, user=Depends(current_user)):
    require_role(user, "owner")
    with database() as db:
        trainer_id = None
        if data.role == "trainee":
            trainer = db.execute(
                "SELECT id FROM users WHERE id = ? AND gym_id = ? AND role = 'trainer'",
                (data.trainer_id, user["gym_id"]),
            ).fetchone()
            if not trainer:
                raise HTTPException(422, "Select a trainer from your gym")
            trainer_id = trainer["id"]
        return profile(create_user(db, data, user["gym_id"], data.role, trainer_id, data.details))


def check_trainee(db, user, trainee_id):
    if user["role"] == "trainee" and user["id"] == trainee_id:
        return
    if user["role"] == "trainer" and db.execute(
        "SELECT 1 FROM users WHERE id = ? AND gym_id = ? AND trainer_id = ? AND role = 'trainee'",
        (trainee_id, user["gym_id"], user["id"]),
    ).fetchone():
        return
    raise HTTPException(404, "Trainee unavailable")


def read_plan(db, trainee_id, day):
    row = db.execute("SELECT * FROM plans WHERE trainee_id = ? AND day = ?",
                     (trainee_id, day)).fetchone()
    if not row:
        return None
    return dict(row, workout_done=bool(row["workout_done"]), diet_done=bool(row["diet_done"]))


@app.get("/trainees/{trainee_id}/plans/{day}")
def get_plan(trainee_id: int, day: date, user=Depends(current_user)):
    with database() as db:
        check_trainee(db, user, trainee_id)
        return read_plan(db, trainee_id, day.isoformat())


@app.put("/trainees/{trainee_id}/plans/{day}")
def save_plan(trainee_id: int, day: date, data: Plan, user=Depends(current_user)):
    require_role(user, "trainer")
    workout, diet = data.workout.strip(), data.diet.strip()
    if not workout and not diet:
        raise HTTPException(422, "Enter a workout or diet plan")
    with database() as db:
        check_trainee(db, user, trainee_id)
        db.execute("""
            INSERT INTO plans (trainee_id, day, workout, diet) VALUES (?, ?, ?, ?)
            ON CONFLICT (trainee_id, day) DO UPDATE SET
                workout_done = CASE WHEN workout = excluded.workout THEN workout_done ELSE 0 END,
                diet_done = CASE WHEN diet = excluded.diet THEN diet_done ELSE 0 END,
                workout = excluded.workout, diet = excluded.diet
        """, (trainee_id, day.isoformat(), workout, diet))
        return read_plan(db, trainee_id, day.isoformat())


@app.put("/trainees/{trainee_id}/plans/{day}/completion")
def complete_plan(trainee_id: int, day: date, data: Completion, user=Depends(current_user)):
    require_role(user, "trainee")
    with database() as db:
        check_trainee(db, user, trainee_id)
        result = db.execute(
            """UPDATE plans SET workout_done = (? AND workout != ''),
               diet_done = (? AND diet != '') WHERE trainee_id = ? AND day = ?""",
            (data.workout_done, data.diet_done, trainee_id, day.isoformat()),
        )
        if not result.rowcount:
            raise HTTPException(404, "No plan scheduled for this date")
        return read_plan(db, trainee_id, day.isoformat())


@app.get("/trainees/{trainee_id}/history")
def history(trainee_id: int, user=Depends(current_user)):
    with database() as db:
        check_trainee(db, user, trainee_id)
        plans = db.execute(
            """SELECT day, workout != '' AS has_workout, diet != '' AS has_diet,
               workout_done, diet_done FROM plans WHERE trainee_id = ? ORDER BY day DESC""",
            (trainee_id,),
        )
        progress = db.execute(
            "SELECT day, weight_kg, notes FROM progress WHERE trainee_id = ? ORDER BY day DESC",
            (trainee_id,),
        )
        return {"plans": [dict(row) for row in plans], "progress": [dict(row) for row in progress]}


@app.put("/trainees/{trainee_id}/progress/{day}", status_code=204)
def log_progress(trainee_id: int, day: date, data: Progress, user=Depends(current_user)):
    require_role(user, "trainee")
    notes = data.notes.strip()
    if data.weight_kg is None and not notes:
        raise HTTPException(422, "Enter a weight or a note")
    with database() as db:
        check_trainee(db, user, trainee_id)
        db.execute("""
            INSERT INTO progress VALUES (?, ?, ?, ?)
            ON CONFLICT (trainee_id, day) DO UPDATE SET
                weight_kg = excluded.weight_kg, notes = excluded.notes
        """, (trainee_id, day.isoformat(), data.weight_kg, notes))
