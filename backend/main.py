from contextlib import asynccontextmanager, contextmanager
from datetime import date, timedelta
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import time
import math
import threading
import sys
from urllib.parse import urlencode
from urllib.request import Request as UrlRequest, urlopen
from typing import Literal, Optional

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field, field_validator
from decimal import Decimal


@contextmanager
def database():
    path = os.getenv("GYM_MATE_DB", "gym-mate.sqlite3")
    if path != ":memory:":
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            pass
        else:
            os.close(fd)
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        with connection:
            yield connection
    finally:
        connection.close()


@asynccontextmanager
async def lifespan(app):
    from .media import backend as media_backend
    media_backend()
    if os.getenv("GYM_MATE_ENV") == "production":
        from .jobs import cipher
        cipher()
        from .payments import enabled, settings
        if enabled():
            from .mfa import cipher as mfa_cipher
            settings()
            mfa_cipher()
        if not os.getenv("GYM_MATE_PUBLIC_URL","").startswith("https://"):
            raise RuntimeError("Production requires an HTTPS GYM_MATE_PUBLIC_URL.")
        endpoint=os.getenv("GYM_MATE_S3_ENDPOINT","")
        if endpoint and not endpoint.startswith("https://"):
            raise RuntimeError("Production S3 endpoints must use HTTPS.")
        if os.getenv("GYM_MATE_MAIL_DIR") or not os.getenv("GYM_MATE_SMTP_HOST"):
            raise RuntimeError("Production requires SMTP and must not use a local mailbox.")
    with database() as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS gyms (
                id INTEGER PRIMARY KEY, name TEXT NOT NULL,
                location_lat REAL, location_lon REAL, address TEXT NOT NULL DEFAULT '',
                city TEXT NOT NULL DEFAULT '', state TEXT NOT NULL DEFAULT '',
                postal_code TEXT NOT NULL DEFAULT '', contact TEXT NOT NULL DEFAULT '',
                facilities TEXT NOT NULL DEFAULT '[]', images TEXT NOT NULL DEFAULT '[]',
                active INTEGER NOT NULL DEFAULT 1, discoverable INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY, gym_id INTEGER REFERENCES gyms,
                role TEXT NOT NULL, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE,
                password TEXT NOT NULL, trainer_id INTEGER REFERENCES users,
                details TEXT NOT NULL DEFAULT '', member_code TEXT, form_id INTEGER,
                form_answers TEXT NOT NULL DEFAULT '{}', membership_id INTEGER,
                membership_start TEXT, membership_end TEXT, form_submitted INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS sessions (
                digest TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users,
                expires INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS security_events (
                id INTEGER PRIMARY KEY, event TEXT NOT NULL, actor_id INTEGER,
                subject_id INTEGER, gym_id INTEGER, created_at INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_security_events_time ON security_events(created_at);
            CREATE TABLE IF NOT EXISTS auth_limits (
                key TEXT PRIMARY KEY, count INTEGER NOT NULL, reset_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS gym_invitations (
                id INTEGER PRIMARY KEY, gym_id INTEGER NOT NULL REFERENCES gyms,
                user_id INTEGER NOT NULL REFERENCES users, payload TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending', expires INTEGER NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_invitations_user ON gym_invitations(user_id,status);
            CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);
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
            CREATE TABLE IF NOT EXISTS forms (
                id INTEGER PRIMARY KEY, gym_id INTEGER NOT NULL REFERENCES gyms,
                role TEXT NOT NULL, name TEXT NOT NULL, fields TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                description TEXT NOT NULL DEFAULT '', version INTEGER NOT NULL DEFAULT 1,
                archived INTEGER NOT NULL DEFAULT 0, previous_id INTEGER REFERENCES forms
            );
            CREATE TABLE IF NOT EXISTS memberships (
                id INTEGER PRIMARY KEY, gym_id INTEGER NOT NULL REFERENCES gyms,
                name TEXT NOT NULL, duration_days INTEGER NOT NULL, price REAL NOT NULL,
                description TEXT NOT NULL DEFAULT '', benefits TEXT NOT NULL DEFAULT '',
                active INTEGER NOT NULL DEFAULT 1
            );
            CREATE TABLE IF NOT EXISTS membership_requests (
                id INTEGER PRIMARY KEY, gym_id INTEGER NOT NULL REFERENCES gyms,
                user_id INTEGER NOT NULL REFERENCES users, status TEXT NOT NULL DEFAULT 'pending',
                membership_id INTEGER REFERENCES memberships,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(gym_id,user_id)
            );
            CREATE TABLE IF NOT EXISTS membership_enrollments (
                id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users,
                gym_id INTEGER NOT NULL REFERENCES gyms, membership_id INTEGER REFERENCES memberships,
                plan_name TEXT NOT NULL, duration_days INTEGER NOT NULL, price REAL NOT NULL,
                benefits TEXT NOT NULL DEFAULT '', start_date TEXT NOT NULL, end_date TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'active',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS gym_notifications (
                id INTEGER PRIMARY KEY, gym_id INTEGER NOT NULL REFERENCES gyms,
                owner_id INTEGER NOT NULL REFERENCES users, kind TEXT NOT NULL,
                message TEXT NOT NULL, details TEXT NOT NULL DEFAULT '{}',
                read INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS workout_sessions (
                id INTEGER PRIMARY KEY, trainee_id INTEGER NOT NULL REFERENCES users,
                workout_date TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'draft',
                notes TEXT NOT NULL DEFAULT '', archived INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS workout_exercises (
                id INTEGER PRIMARY KEY, session_id INTEGER NOT NULL REFERENCES workout_sessions ON DELETE CASCADE,
                name TEXT NOT NULL, exercise_type TEXT NOT NULL DEFAULT 'weighted',
                position INTEGER NOT NULL DEFAULT 0, notes TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS workout_sets (
                id INTEGER PRIMARY KEY, exercise_id INTEGER NOT NULL REFERENCES workout_exercises ON DELETE CASCADE,
                set_number INTEGER NOT NULL, weight_kg REAL, repetitions INTEGER,
                duration_seconds INTEGER, completed INTEGER NOT NULL DEFAULT 0, notes TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS geocode_cache (
                query TEXT PRIMARY KEY, result TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS service_rate_limits (
                service TEXT PRIMARY KEY, next_at REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS user_forms (
                user_id INTEGER NOT NULL REFERENCES users ON DELETE CASCADE,
                form_id INTEGER NOT NULL REFERENCES forms ON DELETE CASCADE,
                position INTEGER NOT NULL, answers TEXT NOT NULL DEFAULT '{}',
                submitted INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (user_id, form_id), UNIQUE(user_id, position)
            );
            CREATE TABLE IF NOT EXISTS plan_templates (
                id INTEGER PRIMARY KEY, trainer_id INTEGER NOT NULL REFERENCES users,
                name TEXT NOT NULL, category TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
                difficulty TEXT NOT NULL DEFAULT 'Beginner', tags TEXT NOT NULL DEFAULT '[]',
                duration_days INTEGER NOT NULL DEFAULT 7, schedule TEXT NOT NULL DEFAULT '{}',
                archived INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS template_categories (
                trainer_id INTEGER NOT NULL REFERENCES users ON DELETE CASCADE,
                name TEXT NOT NULL, PRIMARY KEY(trainer_id,name)
            );
            CREATE TABLE IF NOT EXISTS assigned_plans (
                id INTEGER PRIMARY KEY, trainee_id INTEGER NOT NULL REFERENCES users,
                trainer_id INTEGER NOT NULL REFERENCES users, template_id INTEGER REFERENCES plan_templates ON DELETE SET NULL,
                name TEXT NOT NULL, schedule TEXT NOT NULL, instructions TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, active INTEGER NOT NULL DEFAULT 1
            );
            CREATE TABLE IF NOT EXISTS gym_ads (
                id INTEGER PRIMARY KEY, gym_id INTEGER NOT NULL REFERENCES gyms,
                type TEXT NOT NULL CHECK(type IN ('job','membership')), title TEXT NOT NULL,
                details TEXT NOT NULL, published INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                status TEXT NOT NULL DEFAULT 'open'
            );
            CREATE TABLE IF NOT EXISTS applications (
                id INTEGER PRIMARY KEY, ad_id INTEGER NOT NULL REFERENCES gym_ads ON DELETE CASCADE,
                user_id INTEGER NOT NULL REFERENCES users, kind TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(ad_id,user_id)
            );
        """)
        session_columns = {row["name"] for row in db.execute("PRAGMA table_info(sessions)")}
        if "created_at" not in session_columns:
            db.execute("ALTER TABLE sessions ADD COLUMN created_at INTEGER NOT NULL DEFAULT 0")
            db.execute("UPDATE sessions SET created_at=expires-86400")
        if "last_seen" not in session_columns:
            db.execute("ALTER TABLE sessions ADD COLUMN last_seen INTEGER NOT NULL DEFAULT 0")
            db.execute("UPDATE sessions SET last_seen=created_at")
        gym_columns = {row["name"] for row in db.execute("PRAGMA table_info(gyms)")}
        for name, declaration in (
            ("location_lat", "REAL"), ("location_lon", "REAL"), ("address", "TEXT NOT NULL DEFAULT ''"),
            ("city", "TEXT NOT NULL DEFAULT ''"), ("state", "TEXT NOT NULL DEFAULT ''"),
            ("postal_code", "TEXT NOT NULL DEFAULT ''"), ("contact", "TEXT NOT NULL DEFAULT ''"),
            ("facilities", "TEXT NOT NULL DEFAULT '[]'"), ("images", "TEXT NOT NULL DEFAULT '[]'"),
            ("active", "INTEGER NOT NULL DEFAULT 1"), ("discoverable", "INTEGER NOT NULL DEFAULT 0"),
        ):
            if name not in gym_columns:
                db.execute(f"ALTER TABLE gyms ADD COLUMN {name} {declaration}")
        membership_columns = {row["name"] for row in db.execute("PRAGMA table_info(memberships)")}
        for name, declaration in (("benefits", "TEXT NOT NULL DEFAULT ''"), ("active", "INTEGER NOT NULL DEFAULT 1")):
            if name not in membership_columns:
                db.execute(f"ALTER TABLE memberships ADD COLUMN {name} {declaration}")
        enrollment_columns={row["name"] for row in db.execute("PRAGMA table_info(membership_enrollments)")}
        if "status" not in enrollment_columns: db.execute("ALTER TABLE membership_enrollments ADD COLUMN status TEXT NOT NULL DEFAULT 'active'")
        form_columns={row["name"] for row in db.execute("PRAGMA table_info(forms)")}
        for name,declaration in (("description","TEXT NOT NULL DEFAULT ''"),("version","INTEGER NOT NULL DEFAULT 1"),("archived","INTEGER NOT NULL DEFAULT 0"),("previous_id","INTEGER")):
            if name not in form_columns: db.execute(f"ALTER TABLE forms ADD COLUMN {name} {declaration}")
        assigned_columns={row["name"] for row in db.execute("PRAGMA table_info(assigned_plans)")}
        if "active" not in assigned_columns: db.execute("ALTER TABLE assigned_plans ADD COLUMN active INTEGER NOT NULL DEFAULT 1")
        ad_columns = {row["name"] for row in db.execute("PRAGMA table_info(gym_ads)")}
        if "status" not in ad_columns:
            db.execute("ALTER TABLE gym_ads ADD COLUMN status TEXT NOT NULL DEFAULT 'open'")
        db.execute("CREATE INDEX IF NOT EXISTS idx_gyms_geo ON gyms(discoverable, active, location_lat, location_lon)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_job_ads_status ON gym_ads(type, published, status, gym_id)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_workout_trainee_date ON workout_sessions(trainee_id,workout_date,archived)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_workout_exercise_session ON workout_exercises(session_id,position)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_workout_sets_exercise ON workout_sets(exercise_id,set_number)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_gym_notifications_owner ON gym_notifications(owner_id,read,created_at)")
        columns = {row["name"] for row in db.execute("PRAGMA table_info(users)")}
        template_columns = {row["name"] for row in db.execute("PRAGMA table_info(plan_templates)")}
        if "instructions" not in template_columns:
            db.execute("ALTER TABLE plan_templates ADD COLUMN instructions TEXT NOT NULL DEFAULT ''")
        # Upgrade databases created before independent accounts were supported.
        gym_column = next(row for row in db.execute("PRAGMA table_info(users)") if row["name"] == "gym_id")
        if gym_column["notnull"]:
            db.execute("PRAGMA foreign_keys = OFF")
            db.execute("PRAGMA legacy_alter_table = ON")
            db.execute("ALTER TABLE users RENAME TO users_legacy")
            db.execute("""CREATE TABLE users (
                id INTEGER PRIMARY KEY, gym_id INTEGER REFERENCES gyms, role TEXT NOT NULL,
                name TEXT NOT NULL, email TEXT NOT NULL UNIQUE, password TEXT NOT NULL,
                trainer_id INTEGER REFERENCES users, details TEXT NOT NULL DEFAULT '',
                member_code TEXT, form_id INTEGER, form_answers TEXT NOT NULL DEFAULT '{}',
                membership_id INTEGER, membership_start TEXT, membership_end TEXT,
                form_submitted INTEGER NOT NULL DEFAULT 0)""")
            db.execute("""INSERT INTO users SELECT id,gym_id,role,name,email,password,trainer_id,
                details,member_code,form_id,form_answers,membership_id,membership_start,
                membership_end,form_submitted FROM users_legacy""")
            db.execute("DROP TABLE users_legacy")
            db.execute("PRAGMA legacy_alter_table = OFF")
            db.execute("PRAGMA foreign_keys = ON")
        for name, declaration in (
            ("member_code", "TEXT"), ("form_id", "INTEGER"),
            ("form_answers", "TEXT NOT NULL DEFAULT '{}'"), ("membership_id", "INTEGER"),
            ("membership_start", "TEXT"), ("membership_end", "TEXT"),
            ("form_submitted", "INTEGER NOT NULL DEFAULT 0"),
        ):
            if name not in columns:
                db.execute(f"ALTER TABLE users ADD COLUMN {name} {declaration}")
        for row in db.execute("SELECT id, role FROM users WHERE role IN ('trainer','trainee') AND member_code IS NULL"):
            prefix = "TR" if row["role"] == "trainer" else "CL"
            db.execute("UPDATE users SET member_code = ? WHERE id = ?", (f"{prefix}{row['id']:06d}", row["id"]))
        db.execute("""INSERT OR IGNORE INTO user_forms(user_id,form_id,position,answers,submitted)
            SELECT id,form_id,0,form_answers,form_submitted FROM users WHERE form_id IS NOT NULL""")
        # Capture the currently assigned plan before owners can edit its price or benefits.
        # A stable date tuple keeps this migration idempotent across restarts.
        db.execute("""INSERT INTO membership_enrollments(user_id,gym_id,membership_id,plan_name,duration_days,
            price,benefits,start_date,end_date)
            SELECT u.id,u.gym_id,m.id,m.name,m.duration_days,m.price,m.benefits,
                COALESCE(u.membership_start,date('now')),
                COALESCE(u.membership_end,date('now','+' || m.duration_days || ' days'))
            FROM users u JOIN memberships m ON m.id=u.membership_id
            WHERE u.gym_id IS NOT NULL AND NOT EXISTS (
                SELECT 1 FROM membership_enrollments e WHERE e.user_id=u.id
                  AND e.membership_id=m.id
                  AND e.start_date=COALESCE(u.membership_start,date('now'))
                  AND e.end_date=COALESCE(u.membership_end,date('now','+' || m.duration_days || ' days'))
            )""")
        from .extended import initialize
        initialize(db)
        from .migrations import migrate
        migrate(db)
        from .payments import init as init_payments
        init_payments(db)
        from .mfa import init as init_mfa
        init_mfa(db)
    yield


app = FastAPI(title="Gym Mate", lifespan=lifespan)


@app.middleware("http")
async def security_headers(request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@app.exception_handler(RequestValidationError)
async def safe_validation_error(request, exc):
    # Pydantic errors may otherwise echo passwords and other submitted values.
    return JSONResponse(status_code=422, content={"detail": [
        {"loc": list(error["loc"]), "msg": error["msg"], "type": error["type"]}
        for error in exc.errors()
    ]})
bearer = HTTPBearer(auto_error=False)
_geocode_lock = threading.Lock()


class Credentials(BaseModel):
    email: str = Field(pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$", max_length=254)
    password: str = Field(min_length=8, max_length=128)


class Profile(Credentials):
    name: str = Field(min_length=1, max_length=100)


class IndependentRegistration(Profile):
    role: Literal["trainer", "trainee"]


class ProfileUpdate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    details: str = Field(default="", max_length=4000)


class GymLocation(BaseModel):
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    address: str = Field(min_length=1, max_length=300)
    city: str = Field(min_length=1, max_length=120)
    state: str = Field(default="", max_length=120)
    postal_code: str = Field(default="", max_length=30)


class GymRegistration(Profile):
    gym_name: str = Field(min_length=1, max_length=100)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    address: str = Field(min_length=1, max_length=300)
    city: str = Field(min_length=1, max_length=120)
    state: str = Field(default="", max_length=120)
    postal_code: str = Field(default="", max_length=30)


class GymProfileUpdate(GymLocation):
    gym_name: str = Field(min_length=1, max_length=120)
    contact: str = Field(default="", max_length=200)
    facilities: list[str] = Field(default_factory=list, max_length=100)
    images: list[str] = Field(default_factory=list, max_length=20)
    active: bool = True
    discoverable: bool = True


class Member(Profile):
    password: Optional[str] = Field(default=None, min_length=8, max_length=128)
    role: Literal["trainer", "trainee"]
    trainer_id: Optional[int] = None
    details: str = Field(default="", max_length=4000)
    form_id: Optional[int] = None
    form_ids: list[int] = Field(default_factory=list, max_length=20)
    membership_id: Optional[int] = None
    membership_start: Optional[date] = None
    membership_end: Optional[date] = None


class MemberUpdate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    details: str = Field(default="", max_length=4000)
    trainer_id: Optional[int] = None
    membership_id: Optional[int] = None
    membership_start: Optional[date] = None
    membership_end: Optional[date] = None


class FormField(BaseModel):
    id: str = Field(min_length=1, max_length=80)
    label: str = Field(min_length=1, max_length=100)
    type: Literal["text", "textarea", "number", "date", "choice", "multichoice"]
    required: bool = False
    options: list[str] = Field(default_factory=list, max_length=30)
    placeholder: str = Field(default="", max_length=160)


class FormDefinition(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=1000)
    role: Literal["trainer", "trainee"]
    fields: list[FormField] = Field(min_length=1, max_length=40)


class FormSubmission(BaseModel):
    answers: dict[str, object]
    form_id: Optional[int] = None
    draft: bool = False


class Membership(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    duration_days: int = Field(gt=0, le=3650)
    price: float = Field(ge=0, le=10000000)
    description: str = Field(default="", max_length=1000)
    benefits: str = Field(default="", max_length=2000)
    active: bool = True

    @field_validator("price")
    @classmethod
    def currency_precision(cls, value):
        if Decimal(str(value)) * 100 != (Decimal(str(value)) * 100).to_integral_value():
            raise ValueError("Price must have at most two decimal places")
        return value


class Plan(BaseModel):
    workout: str = Field(max_length=8000)
    diet: str = Field(max_length=8000)


class Completion(BaseModel):
    workout_done: bool
    diet_done: bool


class Progress(BaseModel):
    weight_kg: Optional[float] = Field(default=None, gt=0, le=1000)
    notes: str = Field(default="", max_length=4000)


class TemplateData(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    category: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=2000)
    difficulty: Literal["Beginner", "Intermediate", "Advanced"] = "Beginner"
    tags: list[str] = Field(default_factory=list, max_length=30)
    duration_days: int = Field(gt=0, le=3650)
    schedule: dict[str, object] = Field(default_factory=dict)
    instructions: str = Field(default="", max_length=4000)


class CategoryData(BaseModel):
    name: str = Field(min_length=1, max_length=80)


class AdData(BaseModel):
    type: Literal["job"] = "job"
    title: str = Field(min_length=1, max_length=120)
    details: dict[str, object] = Field(default_factory=dict)
    published: bool = False
    status: Literal["open", "closed", "archived"] = "open"


class ApplicationDecision(BaseModel):
    status: Literal["accepted", "rejected"]
    trainer_id: Optional[int] = None


class InvitationDecision(BaseModel):
    accept: bool


class PasswordChange(BaseModel):
    current_password: str = Field(min_length=8, max_length=128)
    new_password: str = Field(min_length=12, max_length=128)


class MembershipRequestDecision(BaseModel):
    status: Literal["accepted", "rejected"]
    trainer_id: Optional[int] = None


class MembershipRequestData(BaseModel):
    membership_id: Optional[int] = None


class AssignedPlanData(BaseModel):
    start_date: Optional[date] = None
    duration_days: Optional[int] = Field(default=None, gt=0, le=3650)
    name: str = Field(default="", max_length=120)
    schedule: dict[str, object] = Field(default_factory=dict)
    instructions: str = Field(default="", max_length=4000)
    template_id: Optional[int] = None


class WorkoutSetData(BaseModel):
    set_number: int = Field(ge=1, le=100)
    weight_kg: Optional[float] = Field(default=None, ge=0, le=1500)
    repetitions: Optional[int] = Field(default=None, ge=0, le=10000)
    duration_seconds: Optional[int] = Field(default=None, ge=0, le=86400)
    completed: bool = False
    notes: str = Field(default="", max_length=500)


class WorkoutExerciseData(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    exercise_type: Literal["weighted", "bodyweight", "duration"] = "weighted"
    sets: list[WorkoutSetData] = Field(default_factory=list, max_length=50)
    notes: str = Field(default="", max_length=1000)


class WorkoutSessionData(BaseModel):
    client_id: Optional[str] = Field(default=None, min_length=1, max_length=100)
    revision: Optional[int] = Field(default=None, ge=1)
    workout_date: date
    status: Literal["draft", "completed"] = "draft"
    notes: str = Field(default="", max_length=4000)
    exercises: list[WorkoutExerciseData] = Field(default_factory=list, max_length=100)


def password_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=65536,
                            r=8, p=2, maxmem=128 * 1024 * 1024)
    return f"scrypt$65536$8$2${salt}${digest.hex()}"


def verify_password(password, stored):
    try:
        if stored.startswith("scrypt$"):
            _, n, r, parallel, salt, expected = stored.split("$")
            if (n, r, parallel) != ("65536", "8", "2"):
                return False
            candidate = password_hash(password, salt).rsplit("$", 1)[1]
        else:
            salt, expected = stored.split(":")
            candidate = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt),
                n=32768, r=8, p=1, maxmem=64 * 1024 * 1024).hex()
        return hmac.compare_digest(candidate, expected)
    except (ValueError, TypeError):
        return False


def audit(db, event, actor_id=None, subject_id=None, gym_id=None):
    # Keep credentials, tokens and user-submitted health data out of audit records.
    db.execute("INSERT INTO security_events(event,actor_id,subject_id,gym_id,created_at) VALUES (?,?,?,?,?)",
        (event, actor_id, subject_id, gym_id, int(time.time())))


def throttle(request, category, identity=None):
    # Trust request.client only when the deployment trusts its reverse proxy.
    now = int(time.time())
    ip = request.client.host if request.client else "unknown"
    limits = [(f"{category}:ip:{ip}", 60 if category == "login" else 20)]
    if identity:
        limits.append((f"{category}:account:{hashlib.sha256(identity.lower().encode()).hexdigest()}", 10))
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("DELETE FROM auth_limits WHERE reset_at<=?", (now,))
        for key, maximum in limits:
            row = db.execute("SELECT count,reset_at FROM auth_limits WHERE key=?", (key,)).fetchone()
            if row and row["count"] >= maximum:
                raise HTTPException(429, "Too many attempts. Try again later.",
                    headers={"Retry-After": str(max(1, row["reset_at"] - now))})
        for key, _ in limits:
            db.execute("""INSERT INTO auth_limits(key,count,reset_at) VALUES (?,1,?)
                ON CONFLICT(key) DO UPDATE SET count=count+1""", (key, now + 300))


def digest_token(token):
    return hashlib.sha256(token.encode()).hexdigest()


def profile(user, include_answers=False):
    data = {key: user[key] for key in ("id", "gym_id", "role", "name", "email",
                                       "trainer_id", "details")}
    data.update({key: user[key] for key in ("member_code", "form_id", "membership_id",
                                            "membership_start", "membership_end") if key in user.keys()})
    if user["role"] == "trainee":
        from .payments import gym_today
        today = gym_today().isoformat()
        start, end = user["membership_start"], user["membership_end"]
        data["membership_status"] = ("none" if not user["membership_id"] else
            "scheduled" if start and start > today else "expired" if end and end <= today else "active")
    data["form_complete"] = True
    data["forms_pending"] = 0
    if include_answers and user["form_id"]:
        data["form_answers"] = json.loads(user["form_answers"] or "{}")
        data["form_fields"] = []
    return data


def create_user(db, data, gym_id, role, trainer_id=None, details="", form_id=None,
                membership_id=None, membership_start=None, membership_end=None):
    if not data.name.strip():
        raise HTTPException(422, "Enter a name")
    if not data.password:
        raise HTTPException(422, "A password is required for a new account")
    try:
        key = db.execute(
            """INSERT INTO users
               (gym_id, role, name, email, password, trainer_id, details, form_id,
                membership_id, membership_start, membership_end)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (gym_id, role, data.name.strip(), data.email.lower(),
             password_hash(data.password), trainer_id, details.strip(), form_id,
             membership_id, membership_start, membership_end),
        ).lastrowid
    except sqlite3.IntegrityError:
        raise HTTPException(409, "Email already registered")
    prefix = "TR" if role == "trainer" else "CL" if role == "trainee" else None
    if prefix:
        db.execute("UPDATE users SET member_code = ? WHERE id = ?", (f"{prefix}{key:06d}", key))
    return db.execute("SELECT * FROM users WHERE id = ?", (key,)).fetchone()


def current_user(request: Request, credentials: HTTPAuthorizationCredentials = Depends(bearer)):
    if credentials:
        with database() as db:
            user = db.execute(
                """SELECT users.*, sessions.last_seen AS session_last_seen FROM users JOIN sessions ON sessions.user_id = users.id
                   WHERE sessions.digest = ? AND sessions.expires > ? AND sessions.last_seen > ?""",
                (digest_token(credentials.credentials), int(time.time()), int(time.time()) - 43200),
            ).fetchone()
            if user and user["session_last_seen"] < int(time.time()) - 300:
                now = int(time.time())
                db.execute("UPDATE sessions SET last_seen=? WHERE digest=? AND last_seen<?",
                    (now, digest_token(credentials.credentials), now - 300))
        if user and user["email_verified_at"] is not None:
            user = dict(user)
            if user["gym_id"] is not None:
                with database() as db:
                    pending = db.execute("""SELECT COUNT(*) FROM user_forms uf JOIN forms f ON f.id=uf.form_id
                        WHERE uf.user_id=? AND f.gym_id=? AND uf.submitted=0""", (user["id"],user["gym_id"])).fetchone()[0]
                user["forms_pending"] = pending
                user["form_complete"] = pending == 0
                if pending and not (request.url.path.startswith("/me/form") or request.url.path.startswith("/me/forms") or request.url.path in ("/login", "/logout", "/me", "/me/privacy", "/me/association", "/me/leave-gym", "/me/logout-all")):
                    raise HTTPException(403, "Complete your required profile forms first")
            return user
    raise HTTPException(401, "Sign in to continue")


def require_role(user, role):
    if user["role"] != role:
        raise HTTPException(403, "This action is unavailable for your account")


def assign_forms(db,user_id,form_ids):
    position=db.execute("SELECT COALESCE(MAX(position)+1,0) FROM user_forms WHERE user_id=?",(user_id,)).fetchone()[0]
    for form_id in form_ids:
        existing=db.execute("SELECT 1 FROM user_forms WHERE user_id=? AND form_id=?",(user_id,form_id)).fetchone()
        if existing: continue
        db.execute("INSERT INTO user_forms(user_id,form_id,position) VALUES (?,?,?)",(user_id,form_id,position))
        position+=1


def pending_form_count(db,user_id,gym_id):
    if gym_id is None: return 0
    return db.execute("""SELECT COUNT(*) FROM user_forms uf JOIN forms f ON f.id=uf.form_id
        WHERE uf.user_id=? AND f.gym_id=? AND uf.submitted=0""",(user_id,gym_id)).fetchone()[0]


def issue_session(db, user):
    now = int(time.time())
    token = secrets.token_urlsafe(32)
    db.execute("DELETE FROM sessions WHERE expires <= ?", (now,))
    db.execute("INSERT INTO sessions(digest,user_id,expires,created_at,last_seen) VALUES (?, ?, ?, ?, ?)",
               (digest_token(token), user["id"], now + 86400, now, now))
    result = profile(user)
    pending = pending_form_count(db,user["id"],user["gym_id"])
    result["forms_pending"] = pending
    result["form_complete"] = pending == 0
    return {"token": token, "user": result}


@app.post("/gyms", status_code=410)
@app.post("/register", status_code=410)
def retired_registration():
    raise HTTPException(410, "Use email-verified registration.")


@app.get("/me/association")
def my_association(user=Depends(current_user)):
    with database() as db:
        gym=db.execute("SELECT id,name,address,city,state,postal_code,location_lat,location_lon FROM gyms WHERE id=?",(user["gym_id"],)).fetchone() if user["gym_id"] else None
        trainer=db.execute("SELECT id,name,email,member_code FROM users WHERE id=? AND gym_id=? AND role='trainer'",(user["trainer_id"],user["gym_id"])).fetchone() if user["trainer_id"] and user["gym_id"] else None
        return {"gym":dict(gym) if gym else None,"trainer":dict(trainer) if trainer else None}


@app.post("/me/leave-gym")
def leave_gym(user=Depends(current_user)):
    if user["role"] not in ("trainer","trainee","receptionist"):
        raise HTTPException(403,"Only gym members can leave a gym")
    if user["gym_id"] is None:
        raise HTTPException(409,"You are not associated with a gym")
    with database() as db:
        gym_id=user["gym_id"]
        owner=db.execute("SELECT id FROM users WHERE gym_id=? AND role='owner'",(gym_id,)).fetchone()
        gym=db.execute("SELECT name FROM gyms WHERE id=?",(gym_id,)).fetchone()
        if not owner or not gym: raise HTTPException(409,"Gym association is unavailable")
        affected=[]
        if user["role"]=="trainer":
            affected=[dict(row) for row in db.execute("SELECT id,name FROM users WHERE gym_id=? AND role='trainee' AND trainer_id=? ORDER BY name",(gym_id,user["id"]))]
            for person in affected:
                revoke_shares(db, person["id"], gym_id, user["id"])
            db.execute("UPDATE users SET trainer_id=NULL WHERE gym_id=? AND role='trainee' AND trainer_id=?",(gym_id,user["id"]))
        else:
            revoke_shares(db, user["id"], gym_id)
            db.execute("UPDATE membership_offers SET status='revoked' WHERE user_id=? AND gym_id=? AND status='pending'", (user["id"],gym_id))
            db.execute("UPDATE membership_enrollments SET status='ended' WHERE user_id=? AND gym_id=? AND status IN ('active','scheduled')",(user["id"],gym_id))
        archive_forms(db, user["id"], gym_id)
        message=(f"Trainer {user['name']} left {gym['name']}; {len(affected)} trainee(s) need reassignment."
                 if user["role"]=="trainer" else f"Trainee {user['name']} left {gym['name']}.")
        details={"user_id":user["id"],"name":user["name"],"role":user["role"],"affected_trainees":affected}
        db.execute("INSERT INTO gym_notifications(gym_id,owner_id,kind,message,details) VALUES (?,?,?,?,?)",
            (gym_id,owner["id"],"member_left",message,json.dumps(details)))
        db.execute("""UPDATE users SET gym_id=NULL,trainer_id=NULL,membership_id=NULL,
            membership_start=NULL,membership_end=NULL,form_id=NULL,form_answers='{}',form_submitted=1
            WHERE id=? AND gym_id=?""",(user["id"],gym_id))
        return {"left":True,"gym_id":gym_id,"affected_trainees":affected}


@app.get("/owner/notifications")
def owner_notifications(user=Depends(current_user)):
    require_role(user,"owner")
    with database() as db:
        return [dict(row,details=json.loads(row["details"])) for row in db.execute(
            "SELECT * FROM gym_notifications WHERE owner_id=? ORDER BY created_at DESC,id DESC",(user["id"],))]


@app.put("/owner/notifications/{notification_id}/read")
def mark_owner_notification_read(notification_id:int,user=Depends(current_user)):
    require_role(user,"owner")
    with database() as db:
        result=db.execute("UPDATE gym_notifications SET read=1 WHERE id=? AND owner_id=?",(notification_id,user["id"]))
        if not result.rowcount: raise HTTPException(404,"Notification unavailable")
        return {"id":notification_id,"read":True}


def gym_payload(row):
    data=dict(row)
    data["latitude"]=data.pop("location_lat")
    data["longitude"]=data.pop("location_lon")
    data["facilities"]=json.loads(data.get("facilities") or "[]")
    data["images"]=json.loads(data.get("images") or "[]")
    data["active"]=bool(data["active"])
    data["discoverable"]=bool(data["discoverable"])
    return data


@app.get("/my-gym")
def get_my_gym(user=Depends(current_user)):
    require_role(user,"owner")
    with database() as db:
        row=db.execute("SELECT * FROM gyms WHERE id=?",(user["gym_id"],)).fetchone()
        return gym_payload(row)


@app.put("/my-gym")
def update_my_gym(data:GymProfileUpdate,user=Depends(current_user)):
    require_role(user,"owner")
    name=data.gym_name.strip(); address=data.address.strip(); city=data.city.strip()
    if not name or not address or not city: raise HTTPException(422,"Enter a gym name, full address, and city")
    facilities=list(dict.fromkeys(value.strip() for value in data.facilities if value.strip()))
    with database() as db:
        db.execute("""UPDATE gyms SET name=?,location_lat=?,location_lon=?,address=?,city=?,state=?,postal_code=?,
            contact=?,facilities=?,images=?,active=?,discoverable=? WHERE id=?""",
            (name,data.latitude,data.longitude,address,city,data.state.strip(),data.postal_code.strip(),data.contact.strip(),
             json.dumps(facilities),json.dumps(data.images),int(data.active),int(data.discoverable),user["gym_id"]))
        return gym_payload(db.execute("SELECT * FROM gyms WHERE id=?",(user["gym_id"],)).fetchone())


@app.get("/geocode")
def geocode(query: str = Query(min_length=2, max_length=200), user=Depends(current_user)):
    normalized=" ".join(query.split()).casefold()
    with database() as db:
        cached=db.execute("SELECT result FROM geocode_cache WHERE query=?",(normalized,)).fetchone()
        if cached: return json.loads(cached["result"])
    params=urlencode({"q":query.strip(),"format":"jsonv2","addressdetails":1,"limit":5})
    req=UrlRequest("https://nominatim.openstreetmap.org/search?"+params,headers={"User-Agent":"GymMate/1.0 (+https://github.com/iamranjith04/gym-mate-mobile-app)"})
    try:
        with _geocode_lock:
            with database() as db:
                db.execute("BEGIN IMMEDIATE")
                now=time.time()
                row=db.execute("SELECT next_at FROM service_rate_limits WHERE service='nominatim'").fetchone()
                slot=max(now,row["next_at"] if row else now)
                db.execute("INSERT INTO service_rate_limits(service,next_at) VALUES ('nominatim',?) ON CONFLICT(service) DO UPDATE SET next_at=excluded.next_at",(slot+1.05,))
                db.commit()
            if slot>now: time.sleep(slot-now)
            with urlopen(req,timeout=8) as response: raw=json.loads(response.read().decode("utf-8"))
    except Exception:
        raise HTTPException(503,"Location search is temporarily unavailable. Select the location on the map or try again.")
    result=[]
    for item in raw:
        addr=item.get("address",{})
        result.append({"latitude":float(item["lat"]),"longitude":float(item["lon"]),
            "address":item.get("display_name",query.strip()),"city":addr.get("city") or addr.get("town") or addr.get("village") or addr.get("municipality") or "",
            "state":addr.get("state", ""),"postal_code":addr.get("postcode", "")})
    with database() as db:
        db.execute("INSERT OR REPLACE INTO geocode_cache(query,result) VALUES (?,?)",(normalized,json.dumps(result)))
    return result


def distance_meters(lat1,lon1,lat2,lon2):
    radius=6371000
    p1,p2=math.radians(lat1),math.radians(lat2)
    dp=math.radians(lat2-lat1); dl=math.radians(lon2-lon1)
    a=math.sin(dp/2)**2+math.cos(p1)*math.cos(p2)*math.sin(dl/2)**2
    return 2*radius*math.asin(min(1,math.sqrt(a)))


def longitude_bbox(longitude,delta,column="location_lon"):
    if delta>=180: return "1=1",[]
    low,high=longitude-delta,longitude+delta
    if low < -180: return f"({column} >= ? OR {column} <= ?)",[low+360,high]
    if high > 180: return f"({column} >= ? OR {column} <= ?)",[low,high-360]
    return f"{column} BETWEEN ? AND ?",[low,high]


def gym_details(db,row,distance=None):
    gym=gym_payload(row)
    gym["membership_plans"]=[dict(plan,benefits=plan["benefits"]) for plan in db.execute(
        "SELECT id,name,duration_days,price,description,benefits FROM memberships WHERE gym_id=? AND active=1 ORDER BY price,name",(row["id"],))]
    if distance is not None: gym["distance_m"]=round(distance)
    return gym


@app.get("/gyms/discover")
def discover_gyms(latitude:float=Query(ge=-90,le=90),longitude:float=Query(ge=-180,le=180),
    radius_m:float=Query(default=5000,gt=0,le=100000),min_price:Optional[float]=Query(default=None,ge=0),
    max_price:Optional[float]=Query(default=None,ge=0),facilities:list[str]=Query(default=[]),
    user=Depends(current_user)):
    require_role(user,"trainee")
    if min_price is not None and max_price is not None and min_price>max_price: raise HTTPException(422,"Minimum price must not exceed maximum price")
    lat_delta=radius_m/110574
    lon_delta=min(180,radius_m/(111320*max(0.01,math.cos(math.radians(latitude)))))
    lon_sql,lon_args=longitude_bbox(longitude,lon_delta)
    with database() as db:
        rows=db.execute(f"SELECT * FROM gyms WHERE active=1 AND discoverable=1 AND location_lat BETWEEN ? AND ? AND {lon_sql}",
            [max(-90,latitude-lat_delta),min(90,latitude+lat_delta),*lon_args]).fetchall()
        results=[]
        for row in rows:
            distance=distance_meters(latitude,longitude,row["location_lat"],row["location_lon"])
            if distance>radius_m: continue
            item=gym_details(db,row,distance)
            if any(value.casefold() not in [f.casefold() for f in item["facilities"]] for value in facilities): continue
            plans=item["membership_plans"]
            if min_price is not None: plans=[p for p in plans if p["price"]>=min_price]
            if max_price is not None: plans=[p for p in plans if p["price"]<=max_price]
            if (min_price is not None or max_price is not None) and not plans: continue
            item["membership_plans"]=plans
            if plans: item["starting_price"]=min(plan["price"] for plan in plans)
            results.append(item)
        return sorted(results,key=lambda item:item["distance_m"])


@app.get("/gyms/{gym_id}")
def gym_public_details(gym_id:int,user=Depends(current_user)):
    require_role(user,"trainee")
    with database() as db:
        row=db.execute("SELECT * FROM gyms WHERE id=? AND active=1 AND discoverable=1",(gym_id,)).fetchone()
        if not row: raise HTTPException(404,"Gym unavailable")
        return gym_details(db,row)


@app.post("/gyms/{gym_id}/requests",status_code=201)
def request_gym_membership(gym_id:int,data:MembershipRequestData,user=Depends(current_user)):
    require_role(user,"trainee")
    with database() as db:
        gym=db.execute("SELECT id FROM gyms WHERE id=? AND active=1 AND discoverable=1",(gym_id,)).fetchone()
        if not gym: raise HTTPException(404,"Gym unavailable")
        if user["gym_id"] is not None: raise HTTPException(409,"Leave your current gym before requesting another membership")
        if data.membership_id is not None and not db.execute("SELECT 1 FROM memberships WHERE id=? AND gym_id=? AND active=1",(data.membership_id,gym_id)).fetchone():
            raise HTTPException(422,"Select an active membership plan from this gym")
        quote = db.execute("SELECT name,price,duration_days,benefits FROM memberships WHERE id=?",
                           (data.membership_id,)).fetchone() if data.membership_id else None
        quote_json = json.dumps(dict(quote)) if quote else None
        prior=db.execute("SELECT id,status FROM membership_requests WHERE gym_id=? AND user_id=?",(gym_id,user["id"])).fetchone()
        if prior:
            if prior["status"]=="pending": raise HTTPException(409,"You already have a pending request for this gym")
            db.execute("UPDATE membership_requests SET status='pending',membership_id=?,plan_quote=?,created_at=CURRENT_TIMESTAMP WHERE id=?",(data.membership_id,quote_json,prior["id"]))
            key=prior["id"]
        else:
            key=db.execute("INSERT INTO membership_requests(gym_id,user_id,membership_id,plan_quote) VALUES (?,?,?,?)",(gym_id,user["id"],data.membership_id,quote_json)).lastrowid
        return {"id":key,"gym_id":gym_id,"status":"pending"}


@app.get("/membership-requests")
def my_membership_requests(user=Depends(current_user)):
    require_role(user,"trainee")
    with database() as db:
        return [dict(row) for row in db.execute("""SELECT r.*,g.name AS gym_name,m.name AS plan_name,m.price
            FROM membership_requests r JOIN gyms g ON g.id=r.gym_id LEFT JOIN memberships m ON m.id=r.membership_id
            WHERE r.user_id=? ORDER BY r.created_at DESC""",(user["id"],))]


@app.get("/owner/membership-requests")
def owner_membership_requests(user=Depends(current_user)):
    require_role(user,"owner")
    with database() as db:
        return [dict(row) for row in db.execute("""SELECT r.*,u.name AS applicant_name,u.email,m.name AS plan_name,m.price
            FROM membership_requests r JOIN users u ON u.id=r.user_id LEFT JOIN memberships m ON m.id=r.membership_id
            WHERE r.gym_id=? ORDER BY r.created_at DESC""",(user["gym_id"],))]


@app.put("/owner/membership-requests/{request_id}")
def decide_membership_request(request_id:int,data:MembershipRequestDecision,user=Depends(current_user)):
    require_role(user,"owner")
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        row=db.execute("SELECT * FROM membership_requests WHERE id=? AND gym_id=?",(request_id,user["gym_id"])).fetchone()
        if not row: raise HTTPException(404,"Membership request unavailable")
        if row["status"]!="pending": raise HTTPException(409,"This request has already been reviewed")
        if data.status=="accepted":
            member=db.execute("SELECT role,gym_id FROM users WHERE id=?",(row["user_id"],)).fetchone()
            if member["role"]!="trainee" or member["gym_id"] is not None: raise HTTPException(409,"This account cannot join another gym")
            if data.trainer_id is not None and not db.execute("SELECT 1 FROM users WHERE id=? AND gym_id=? AND role='trainer'",(data.trainer_id,user["gym_id"])).fetchone():
                raise HTTPException(422,"Assign a trainer from this gym")
            if row["membership_id"] is not None:
                plan=db.execute("SELECT * FROM memberships WHERE id=? AND gym_id=? AND active=1",(row["membership_id"],user["gym_id"])).fetchone()
                if not plan: raise HTTPException(409,"The requested plan is no longer available")
                quote = json.loads(row["plan_quote"]) if row["plan_quote"] else None
                if not quote or any(plan[k] != v for k,v in quote.items()):
                    raise HTTPException(409,"Membership terms changed. Reject this request and ask the trainee to request again.")
                from .payments import payment_required, queue_offer
                if payment_required(plan, db):
                    queue_offer(db,user["gym_id"],row["user_id"],plan)
                else:
                    start=date.today();end=start+timedelta(days=plan["duration_days"])
                    db.execute("UPDATE users SET membership_id=?,membership_start=?,membership_end=? WHERE id=?",(plan["id"],start.isoformat(),end.isoformat(),row["user_id"]))
                    db.execute("""INSERT INTO membership_enrollments(user_id,gym_id,membership_id,plan_name,duration_days,
                        price,benefits,start_date,end_date) VALUES (?,?,?,?,?,?,?,?,?)""",
                        (row["user_id"],user["gym_id"],plan["id"],plan["name"],plan["duration_days"],plan["price"],
                         plan["benefits"],start.isoformat(),end.isoformat()))
            db.execute("UPDATE users SET gym_id=?,trainer_id=? WHERE id=?",(user["gym_id"],data.trainer_id,row["user_id"]))
            forms=db.execute("SELECT id FROM forms WHERE gym_id=? AND role='trainee' AND archived=0 ORDER BY id DESC",(user["gym_id"],)).fetchall()
            assign_forms(db,row["user_id"],[form["id"] for form in forms])
            db.execute("UPDATE users SET form_id=?,form_submitted=? WHERE id=?",(forms[0]["id"] if forms else None,int(not forms),row["user_id"]))
        db.execute("UPDATE membership_requests SET status=? WHERE id=?",(data.status,request_id))
        notify(db, row["user_id"], "membership", "Your membership request was reviewed.")
        return {"id":request_id,"status":data.status}


@app.put("/me/profile")
def update_my_profile(data:ProfileUpdate,user=Depends(current_user)):
    name=data.name.strip()
    if not name: raise HTTPException(422,"Enter a name")
    with database() as db:
        db.execute("UPDATE users SET name=?,details=? WHERE id=?",(name,data.details.strip(),user["id"]))
        updated=db.execute("SELECT * FROM users WHERE id=?",(user["id"],)).fetchone()
        result = profile(updated)
        result["forms_pending"] = pending_form_count(db, updated["id"], updated["gym_id"])
        result["form_complete"] = result["forms_pending"] == 0
        return result


@app.post("/login")
def login(data: Credentials, request: Request):
    throttle(request, "login", data.email)
    with database() as db:
        user = db.execute("SELECT * FROM users WHERE email = ?", (data.email.lower(),)).fetchone()
        stored = user["password"] if user else "scrypt$65536$8$2$" + "0" * 32 + "$" + "0" * 128
        if not verify_password(data.password, stored) or not user:
            with database() as audit_db:
                audit(audit_db, "login_failed", user["id"] if user else None)
            raise HTTPException(401, "Incorrect email or password")
        if user["email_verified_at"] is None:
            raise HTTPException(403, "Verify your email before signing in.")
        db.execute("BEGIN IMMEDIATE")
        latest = db.execute("SELECT * FROM users WHERE id=?", (user["id"],)).fetchone()
        if not latest or latest["password"] != stored:
            raise HTTPException(401, "Credentials changed. Sign in again.")
        user = latest
        if not stored.startswith("scrypt$"):
            db.execute("UPDATE users SET password=? WHERE id=? AND password=?",
                (password_hash(data.password), user["id"], stored))
        if user["role"] == "owner" and db.execute(
            "SELECT 1 FROM owner_mfa WHERE user_id=? AND enabled=1",(user["id"],)).fetchone():
            from .mfa import challenge
            return challenge(db,user["id"])
        audit(db, "login_succeeded", user["id"], gym_id=user["gym_id"])
        return issue_session(db, user)


@app.post("/me/logout-all", status_code=204)
def logout_all(user=Depends(current_user)):
    with database() as db:
        db.execute("DELETE FROM sessions WHERE user_id=?", (user["id"],))
        audit(db, "sessions_revoked", user["id"])


@app.post("/me/password", status_code=204)
def change_password(data: PasswordChange, request: Request, user=Depends(current_user)):
    throttle(request, "password", str(user["id"]))
    with database() as db:
        row = db.execute("SELECT password FROM users WHERE id=?", (user["id"],)).fetchone()
        if not verify_password(data.current_password, row["password"]):
            raise HTTPException(403, "Current password is incorrect")
        db.execute("UPDATE users SET password=? WHERE id=?", (password_hash(data.new_password), user["id"]))
        db.execute("DELETE FROM sessions WHERE user_id=?", (user["id"],))
        db.execute("UPDATE account_tokens SET used_at=? WHERE email=? AND used_at IS NULL", (int(time.time()), user["email"]))
        audit(db, "password_changed", user["id"])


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
            results = []
            for row in rows:
                item = profile(row)
                assigned = db.execute("""SELECT uf.form_id,uf.position,uf.answers,uf.submitted,f.name,f.fields
                    FROM user_forms uf JOIN forms f ON f.id=uf.form_id WHERE uf.user_id=? AND f.gym_id=? ORDER BY uf.position""",(row["id"],user["gym_id"])).fetchall()
                shared = share_allowed(db, row["id"], user["gym_id"], user["id"], "forms")
                if shared and assigned:
                    require_share(db, user, row["id"], "forms")
                item["forms"] = [{"id":a["form_id"],"position":a["position"],"name":a["name"],"submitted":bool(a["submitted"]),
                    **({"answers":json.loads(a["answers"] or "{}"),"fields":json.loads(a["fields"])} if shared else {})} for a in assigned]
                item["forms_pending"] = sum(not a["submitted"] for a in assigned)
                item["form_complete"] = item["forms_pending"] == 0
                if assigned and shared:
                    item["form_fields"] = json.loads(assigned[0]["fields"])
                    item["form_answers"] = json.loads(assigned[0]["answers"] or "{}")
                results.append(item)
            return results
        else:
            require_role(user, "trainer")
            rows = db.execute(
                "SELECT * FROM users WHERE gym_id = ? AND trainer_id = ? ORDER BY name",
                (user["gym_id"], user["id"]),
            )
        return [profile(row) for row in rows]


@app.post("/members", status_code=410)
def retired_member_creation():
    raise HTTPException(410, "Use the email invitation endpoint.")


def create_invitation(db, gym_id, user_id, payload):
    now = int(time.time())
    db.execute("UPDATE gym_invitations SET status='expired' WHERE user_id=? AND status='pending' AND expires<=?", (user_id, now))
    if db.execute("SELECT 1 FROM gym_invitations WHERE user_id=? AND gym_id=? AND status='pending'", (user_id, gym_id)).fetchone():
        raise HTTPException(409, "An invitation is already pending")
    invitation_id = db.execute("INSERT INTO gym_invitations(gym_id,user_id,payload,expires) VALUES (?,?,?,?)",
        (gym_id, user_id, json.dumps(payload), now + 604800)).lastrowid
    audit(db, "invitation_created", subject_id=user_id, gym_id=gym_id)
    return invitation_id


@app.get("/me/invitations")
def my_invitations(user=Depends(current_user)):
    with database() as db:
        rows = db.execute("""SELECT i.id,i.gym_id,i.payload,g.name AS gym_name,i.expires
            FROM gym_invitations i JOIN gyms g ON g.id=i.gym_id
            WHERE i.user_id=? AND i.status='pending' AND i.expires>? ORDER BY i.id DESC""",
            (user["id"], int(time.time()))).fetchall()
        result = []
        for row in rows:
            payload = json.loads(row["payload"])
            plan = db.execute("SELECT name,price,duration_days FROM memberships WHERE id=? AND gym_id=? AND active=1",
                (payload.get("membership_id"), row["gym_id"])).fetchone()
            trainer = db.execute("SELECT name FROM users WHERE id=? AND gym_id=? AND role='trainer'",
                (payload.get("trainer_id"), row["gym_id"])).fetchone()
            result.append({"id": row["id"], "gym_name": row["gym_name"], "expires": row["expires"],
                "membership": dict(plan) if plan else None, "trainer": trainer["name"] if trainer else None})
        return result


@app.post("/me/invitations/{invitation_id}")
def respond_invitation(invitation_id:int, data:InvitationDecision, user=Depends(current_user)):
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        invite = db.execute("""SELECT * FROM gym_invitations WHERE id=? AND user_id=?
            AND status='pending' AND expires>?""", (invitation_id, user["id"], int(time.time()))).fetchone()
        if not invite:
            raise HTTPException(404, "Invitation unavailable")
        payload = json.loads(invite["payload"])
        if not data.accept:
            db.execute("UPDATE gym_invitations SET status='declined' WHERE id=?", (invitation_id,))
            audit(db, "invitation_declined", user["id"], gym_id=invite["gym_id"])
            if payload.get("application_id"):
                db.execute("UPDATE applications SET status='rejected' WHERE id=? AND user_id=? AND status='accepted'",
                    (payload["application_id"], user["id"]))
            return {"status": "declined"}
        member = db.execute("SELECT * FROM users WHERE id=?", (user["id"],)).fetchone()
        if member["gym_id"] is not None or member["role"] not in ("trainer", "trainee"):
            raise HTTPException(409, "Leave your current gym before accepting")
        gym_id = invite["gym_id"]
        if not db.execute("SELECT 1 FROM gyms WHERE id=? AND active=1", (gym_id,)).fetchone():
            raise HTTPException(409, "Gym unavailable")
        if payload.get("application_id") and not db.execute("""SELECT 1 FROM applications ap
            JOIN gym_ads a ON a.id=ap.ad_id WHERE ap.id=? AND ap.user_id=? AND ap.status='accepted'
            AND a.gym_id=? AND a.status='open'""", (payload["application_id"], user["id"], gym_id)).fetchone():
            raise HTTPException(409, "Job offer is no longer available")
        form_ids = payload.get("form_ids", [])
        for form_id in form_ids:
            if not db.execute("SELECT 1 FROM forms WHERE id=? AND gym_id=? AND role=? AND archived=0",
                (form_id, gym_id, member["role"])).fetchone():
                raise HTTPException(409, "An onboarding form is no longer available")
        trainer_id = payload.get("trainer_id")
        if trainer_id is not None and not db.execute("""SELECT 1 FROM users
            WHERE id=? AND gym_id=? AND role='trainer'""", (trainer_id, gym_id)).fetchone():
            raise HTTPException(409, "Assigned trainer is no longer available")
        membership_id = payload.get("membership_id")
        plan = None
        if membership_id is not None:
            plan = db.execute("SELECT * FROM memberships WHERE id=? AND gym_id=? AND active=1",
                (membership_id, gym_id)).fetchone()
            if not plan:
                raise HTTPException(409, "Membership is no longer available")
        from .payments import payment_required, queue_offer
        paid_plan = payment_required(plan, db)
        db.execute("""UPDATE users SET gym_id=?,trainer_id=?,details=?,form_id=?,form_answers='{}',
            form_submitted=?,membership_id=?,membership_start=?,membership_end=? WHERE id=?""",
            (gym_id, trainer_id, payload.get("details", ""), form_ids[0] if form_ids else None,
             int(not form_ids), None if paid_plan else membership_id, None if paid_plan else payload.get("membership_start"),
             None if paid_plan else payload.get("membership_end"), user["id"]))
        assign_forms(db, user["id"], form_ids)
        if paid_plan:
            queue_offer(db,gym_id,user["id"],plan)
        elif plan:
            db.execute("""INSERT INTO membership_enrollments(user_id,gym_id,membership_id,plan_name,duration_days,
                price,benefits,start_date,end_date) VALUES (?,?,?,?,?,?,?,?,?)""",
                (user["id"], gym_id, plan["id"], plan["name"], plan["duration_days"], plan["price"],
                 plan["benefits"], payload["membership_start"], payload["membership_end"]))
        audit(db, "invitation_accepted", user["id"], gym_id=gym_id)
        db.execute("UPDATE gym_invitations SET status='accepted' WHERE id=?", (invitation_id,))
        db.execute("UPDATE gym_invitations SET status='cancelled' WHERE user_id=? AND status='pending'", (user["id"],))
        result = profile(db.execute("SELECT * FROM users WHERE id=?", (user["id"],)).fetchone())
        result["forms_pending"] = pending_form_count(db, user["id"], gym_id)
        result["form_complete"] = result["forms_pending"] == 0
        return {"status": "accepted", "user": result}


@app.get("/members/{member_id}")
def member_detail(member_id:int,user=Depends(current_user)):
    with database() as db:
        if user["role"]=="owner":
            row=db.execute("SELECT * FROM users WHERE id=? AND gym_id=? AND role!='owner'",(member_id,user["gym_id"])).fetchone()
        elif user["role"]=="trainer":
            row=db.execute("SELECT * FROM users WHERE id=? AND gym_id=? AND trainer_id=? AND role='trainee'",(member_id,user["gym_id"],user["id"])).fetchone()
        else: raise HTTPException(403,"This action is unavailable for your account")
        if not row: raise HTTPException(404,"Member unavailable")
        result=profile(row)
        result["membership_history"]=[dict(item) for item in db.execute("""SELECT e.*,
            EXISTS(SELECT 1 FROM payments p WHERE p.enrollment_id=e.id) AS gateway_payment
            FROM membership_enrollments e WHERE e.user_id=? AND e.gym_id=? ORDER BY e.created_at DESC""",
            (member_id,user["gym_id"]))]
        if user["role"] != "owner":
            result.pop("membership_history", None)
        return result


@app.put("/members/{member_id}")
def update_member(member_id:int,data:MemberUpdate,user=Depends(current_user)):
    require_role(user,"owner")
    name=data.name.strip()
    if not name: raise HTTPException(422,"Enter a name")
    with database() as db:
        member=db.execute("SELECT * FROM users WHERE id=? AND gym_id=? AND role!='owner'",(member_id,user["gym_id"])).fetchone()
        if not member: raise HTTPException(404,"Member unavailable")
        if data.membership_id != member["membership_id"]:
            raise HTTPException(409, "Send a membership offer for the member to accept.")
        if (data.membership_start and data.membership_start.isoformat() != member["membership_start"]) or (
            data.membership_end and data.membership_end.isoformat() != member["membership_end"]
        ):
            from .payments import enabled
            if enabled() or db.execute("SELECT 1 FROM payments WHERE user_id=? AND gym_id=? LIMIT 1",
                                       (member_id,user["gym_id"])).fetchone():
                raise HTTPException(409, "Use the recorded membership and freeze workflows to change dates.")
        trainer_id=None
        if member["role"]=="trainee" and data.trainer_id is not None:
            trainer=db.execute("SELECT id FROM users WHERE id=? AND gym_id=? AND role='trainer'",(data.trainer_id,user["gym_id"])).fetchone()
            if not trainer: raise HTTPException(422,"Select a trainer from this gym")
            trainer_id=trainer["id"]
            limit=db.execute("SELECT max_trainees FROM workload_limits WHERE trainer_id=?",(trainer_id,)).fetchone()
            count=db.execute("SELECT COUNT(*) FROM users WHERE trainer_id=? AND gym_id=? AND id<>?",
                             (trainer_id,user["gym_id"],member_id)).fetchone()[0]
            if limit and count>=limit["max_trainees"]:
                raise HTTPException(409,"This trainer has reached their workload limit.")
        plan=None;start=end=None
        if data.membership_id is not None:
            plan=db.execute("SELECT * FROM memberships WHERE id=? AND gym_id=? AND (active=1 OR id=?)",(data.membership_id,user["gym_id"],member["membership_id"])).fetchone()
            if not plan: raise HTTPException(422,"Select an active membership from your gym")
            if member["membership_id"]==data.membership_id:
                start=data.membership_start.isoformat() if data.membership_start else member["membership_start"]
                end=data.membership_end.isoformat() if data.membership_end else member["membership_end"]
            else:
                start_date=data.membership_start or date.today()
                end_date=data.membership_end or start_date+timedelta(days=plan["duration_days"])
                if end_date<start_date: raise HTTPException(422,"Membership end date must be on or after its start date")
                start,end=start_date.isoformat(),end_date.isoformat()
        if member["role"] == "trainee" and member["trainer_id"] and member["trainer_id"] != trainer_id:
            revoke_shares(db, member_id, user["gym_id"], member["trainer_id"])
        db.execute("UPDATE users SET name=?,details=?,trainer_id=?,membership_id=?,membership_start=?,membership_end=? WHERE id=?",
            (name,data.details.strip(),trainer_id,data.membership_id,start,end,member_id))
        if plan is not None and member["membership_id"]!=data.membership_id:
            db.execute("""INSERT INTO membership_enrollments(user_id,gym_id,membership_id,plan_name,duration_days,
                price,benefits,start_date,end_date) VALUES (?,?,?,?,?,?,?,?,?)""",
                (member_id,user["gym_id"],plan["id"],plan["name"],plan["duration_days"],plan["price"],plan["benefits"],start,end))
        return profile(db.execute("SELECT * FROM users WHERE id=?",(member_id,)).fetchone())


@app.delete("/members/{member_id}",status_code=204)
def remove_member(member_id:int,user=Depends(current_user)):
    require_role(user,"owner")
    with database() as db:
        member=db.execute("SELECT id,role FROM users WHERE id=? AND gym_id=? AND role!='owner'",(member_id,user["gym_id"])).fetchone()
        if not member: raise HTTPException(404,"Member unavailable")
        if member["role"]=="trainer":
            for person in db.execute("SELECT id FROM users WHERE gym_id=? AND trainer_id=?",(user["gym_id"],member_id)).fetchall():
                revoke_shares(db, person["id"], user["gym_id"], member_id)
            db.execute("UPDATE users SET trainer_id=NULL WHERE gym_id=? AND trainer_id=?",(user["gym_id"],member_id))
        if member["role"]=="trainee":
            revoke_shares(db, member_id, user["gym_id"])
            db.execute("UPDATE membership_offers SET status='revoked' WHERE user_id=? AND gym_id=? AND status='pending'", (member_id,user["gym_id"]))
            db.execute("UPDATE membership_enrollments SET status='ended' WHERE user_id=? AND gym_id=? AND status IN ('active','scheduled')",(member_id,user["gym_id"]))
        archive_forms(db, member_id, user["gym_id"])
        db.execute("UPDATE users SET gym_id=NULL,trainer_id=NULL,membership_id=NULL,membership_start=NULL,membership_end=NULL,form_id=NULL,form_answers='{}',form_submitted=1 WHERE id=?",(member_id,))


@app.get("/forms")
def list_forms(user=Depends(current_user)):
    require_role(user, "owner")
    with database() as db:
        return [dict(row, fields=json.loads(row["fields"])) for row in db.execute(
            "SELECT * FROM forms WHERE gym_id = ? ORDER BY archived,id DESC", (user["gym_id"],))]


@app.post("/forms", status_code=201)
def create_form(data: FormDefinition, user=Depends(current_user)):
    require_role(user, "owner")
    ids = [field.id for field in data.fields]
    if len(ids) != len(set(ids)):
        raise HTTPException(422, "Form field identifiers must be unique")
    for field in data.fields:
        if field.type in ("choice", "multichoice") and len(field.options) < 2:
            raise HTTPException(422, f"Add at least two choices for {field.label}")
    with database() as db:
        key = db.execute("INSERT INTO forms (gym_id, role, name, fields, description) VALUES (?, ?, ?, ?, ?)",
                          (user["gym_id"], data.role, data.name.strip(),
                           json.dumps([field.dict() for field in data.fields]),data.description.strip())).lastrowid
        return {"id": key, "gym_id": user["gym_id"], **data.dict()}


def validate_form_definition(data):
    ids=[field.id for field in data.fields]
    if len(ids)!=len(set(ids)): raise HTTPException(422,"Form field identifiers must be unique")
    for field in data.fields:
        if field.type in ("choice","multichoice") and len(field.options)<2:
            raise HTTPException(422,f"Add at least two choices for {field.label}")


@app.put("/forms/{form_id}")
def update_form(form_id:int,data:FormDefinition,user=Depends(current_user)):
    require_role(user,"owner");validate_form_definition(data)
    with database() as db:
        old=db.execute("SELECT * FROM forms WHERE id=? AND gym_id=? AND archived=0",(form_id,user["gym_id"])).fetchone()
        if not old: raise HTTPException(404,"Form unavailable")
        if old["role"]!=data.role: raise HTTPException(422,"Form role cannot change when editing a form")
        fields=json.dumps([field.dict() for field in data.fields])
        key=db.execute("INSERT INTO forms(gym_id,role,name,fields,description,version,previous_id) VALUES (?,?,?,?,?,?,?)",
            (user["gym_id"],data.role,data.name.strip(),fields,data.description.strip(),old["version"]+1,form_id)).lastrowid
        valid_ids={field.id for field in data.fields}
        for assigned in db.execute("SELECT user_id,answers FROM user_forms WHERE form_id=? AND submitted=0",(form_id,)).fetchall():
            answers=json.loads(assigned["answers"] or "{}")
            db.execute("UPDATE user_forms SET form_id=?,answers=? WHERE user_id=? AND form_id=?",
                (key,json.dumps({k:v for k,v in answers.items() if k in valid_ids}),assigned["user_id"],form_id))
        db.execute("UPDATE users SET form_id=? WHERE form_id=?",(key,form_id))
        db.execute("UPDATE forms SET archived=1 WHERE id=?",(form_id,))
        return {"id":key,"gym_id":user["gym_id"],"version":old["version"]+1,**data.dict()}


@app.delete("/forms/{form_id}",status_code=204)
def archive_form(form_id:int,user=Depends(current_user)):
    require_role(user,"owner")
    with database() as db:
        result=db.execute("UPDATE forms SET archived=1 WHERE id=? AND gym_id=? AND archived=0",(form_id,user["gym_id"]))
        if not result.rowcount: raise HTTPException(404,"Form unavailable")


@app.post("/forms/{form_id}/restore")
def restore_form(form_id:int,user=Depends(current_user)):
    require_role(user,"owner")
    with database() as db:
        result=db.execute("UPDATE forms SET archived=0 WHERE id=? AND gym_id=? AND archived=1",(form_id,user["gym_id"]))
        if not result.rowcount: raise HTTPException(404,"Archived form unavailable")
        row=db.execute("SELECT * FROM forms WHERE id=?",(form_id,)).fetchone()
        return dict(row,fields=json.loads(row["fields"]))


@app.get("/memberships")
def list_memberships(user=Depends(current_user)):
    require_role(user, "owner")
    with database() as db:
        return [dict(row) for row in db.execute(
            "SELECT * FROM memberships WHERE gym_id = ? ORDER BY name", (user["gym_id"],))]


@app.post("/memberships", status_code=201)
def create_membership(data: Membership, user=Depends(current_user)):
    require_role(user, "owner")
    name = data.name.strip()
    description = data.description.strip()
    days, price = data.duration_days, data.price
    if not name or not 1 <= days <= 3650 or not 0 <= price <= 10000000:
        raise HTTPException(422, "Enter a name, duration up to 10 years, and valid price")
    with database() as db:
        key = db.execute("INSERT INTO memberships (gym_id, name, duration_days, price, description,benefits,active) VALUES (?, ?, ?, ?, ?,?,?)",
                          (user["gym_id"], name, days, price, description,data.benefits.strip(),int(data.active))).lastrowid
        return dict(db.execute("SELECT * FROM memberships WHERE id = ?", (key,)).fetchone())


@app.put("/memberships/{membership_id}")
def update_membership(membership_id:int,data:Membership,user=Depends(current_user)):
    require_role(user,"owner")
    if not data.name.strip(): raise HTTPException(422,"Enter a plan name")
    with database() as db:
        result=db.execute("""UPDATE memberships SET name=?,duration_days=?,price=?,description=?,benefits=?,active=?
            WHERE id=? AND gym_id=?""",(data.name.strip(),data.duration_days,data.price,data.description.strip(),
            data.benefits.strip(),int(data.active),membership_id,user["gym_id"]))
        if not result.rowcount: raise HTTPException(404,"Membership plan unavailable")
        return dict(db.execute("SELECT * FROM memberships WHERE id=?",(membership_id,)).fetchone())


@app.delete("/memberships/{membership_id}",status_code=204)
def archive_membership(membership_id:int,user=Depends(current_user)):
    require_role(user,"owner")
    with database() as db:
        if not db.execute("UPDATE memberships SET active=0 WHERE id=? AND gym_id=?",(membership_id,user["gym_id"])).rowcount:
            raise HTTPException(404,"Membership plan unavailable")


@app.get("/templates")
def list_templates(user=Depends(current_user)):
    require_role(user, "trainer")
    with database() as db:
        rows = db.execute("SELECT * FROM plan_templates WHERE trainer_id=? AND archived=0 ORDER BY name", (user["id"],))
        return [dict(row, tags=json.loads(row["tags"]), schedule=json.loads(row["schedule"])) for row in rows]


@app.get("/template-categories")
def list_template_categories(user=Depends(current_user)):
    require_role(user,"trainer")
    with database() as db: return [row["name"] for row in db.execute("SELECT name FROM template_categories WHERE trainer_id=? ORDER BY name",(user["id"],))]


@app.post("/template-categories",status_code=201)
def create_template_category(data:CategoryData,user=Depends(current_user)):
    require_role(user,"trainer");name=data.name.strip()
    if not name: raise HTTPException(422,"Enter a category name")
    with database() as db:
        try: db.execute("INSERT INTO template_categories VALUES (?,?)",(user["id"],name))
        except sqlite3.IntegrityError: raise HTTPException(409,"Category already exists")
        return {"name":name}


@app.put("/template-categories/{category_name}")
def rename_template_category(category_name:str,data:CategoryData,user=Depends(current_user)):
    require_role(user,"trainer");name=data.name.strip()
    if not name: raise HTTPException(422,"Enter a category name")
    with database() as db:
        if not db.execute("SELECT 1 FROM template_categories WHERE trainer_id=? AND name=?",(user["id"],category_name)).fetchone(): raise HTTPException(404,"Category unavailable")
        if name!=category_name and db.execute("SELECT 1 FROM template_categories WHERE trainer_id=? AND name=?",(user["id"],name)).fetchone(): raise HTTPException(409,"Category already exists")
        db.execute("UPDATE template_categories SET name=? WHERE trainer_id=? AND name=?",(name,user["id"],category_name))
        db.execute("UPDATE plan_templates SET category=? WHERE trainer_id=? AND category=?",(name,user["id"],category_name))
        return {"name":name}


@app.delete("/template-categories/{category_name}",status_code=204)
def delete_template_category(category_name:str,user=Depends(current_user)):
    require_role(user,"trainer")
    with database() as db:
        if not db.execute("SELECT 1 FROM template_categories WHERE trainer_id=? AND name=?",(user["id"],category_name)).fetchone(): raise HTTPException(404,"Category unavailable")
        if db.execute("SELECT 1 FROM plan_templates WHERE trainer_id=? AND category=? AND archived=0",(user["id"],category_name)).fetchone(): raise HTTPException(409,"Move or archive templates in this category first")
        db.execute("DELETE FROM template_categories WHERE trainer_id=? AND name=?",(user["id"],category_name))


@app.post("/templates", status_code=201)
def create_template(data: TemplateData, user=Depends(current_user)):
    require_role(user, "trainer")
    if not data.name.strip() or not data.category.strip():
        raise HTTPException(422, "Enter a template name and category")
    with database() as db:
        db.execute("INSERT OR IGNORE INTO template_categories VALUES (?,?)", (user["id"], data.category.strip()))
        key = db.execute("""INSERT INTO plan_templates(trainer_id,name,category,description,difficulty,tags,
            duration_days,schedule,instructions) VALUES (?,?,?,?,?,?,?,?,?)""",
            (user["id"], data.name.strip(), data.category.strip(), data.description.strip(), data.difficulty,
             json.dumps(data.tags), data.duration_days, json.dumps(data.schedule), data.instructions.strip())).lastrowid
        row = db.execute("SELECT * FROM plan_templates WHERE id=?", (key,)).fetchone()
        return dict(row, tags=json.loads(row["tags"]), schedule=json.loads(row["schedule"]))


@app.put("/templates/{template_id}")
def update_template(template_id: int, data: TemplateData, user=Depends(current_user)):
    require_role(user, "trainer")
    with database() as db:
        row = db.execute("SELECT id FROM plan_templates WHERE id=? AND trainer_id=?", (template_id,user["id"])).fetchone()
        if not row: raise HTTPException(404, "Template unavailable")
        db.execute("""UPDATE plan_templates SET name=?,category=?,description=?,difficulty=?,tags=?,duration_days=?,
            schedule=?,instructions=? WHERE id=?""", (data.name.strip(),data.category.strip(),data.description.strip(),
            data.difficulty,json.dumps(data.tags),data.duration_days,json.dumps(data.schedule),data.instructions.strip(),template_id))
        return {"id": template_id, **data.dict()}


@app.delete("/templates/{template_id}", status_code=204)
def archive_template(template_id: int, user=Depends(current_user)):
    require_role(user, "trainer")
    with database() as db:
        result = db.execute("UPDATE plan_templates SET archived=1 WHERE id=? AND trainer_id=?", (template_id,user["id"]))
        if not result.rowcount: raise HTTPException(404, "Template unavailable")


@app.post("/trainees/{trainee_id}/assigned-plans", status_code=201)
def assign_template(trainee_id: int, data: AssignedPlanData, user=Depends(current_user)):
    require_role(user, "trainer")
    with database() as db:
        check_trainee(db,user,trainee_id)
        template=None
        if data.template_id is not None:
            template=db.execute("SELECT * FROM plan_templates WHERE id=? AND trainer_id=?",(data.template_id,user["id"])).fetchone()
            if not template: raise HTTPException(404,"Template unavailable")
        name=data.name or (template["name"] if template else "Training plan")
        schedule=data.schedule if data.schedule else (json.loads(template["schedule"]) if template else {})
        instructions=data.instructions or (template["instructions"] if template else "")
        # Store a snapshot so future template edits cannot affect this trainee.
        key = db.execute("INSERT INTO assigned_plans(trainee_id,trainer_id,template_id,name,schedule,instructions,start_date,duration_days) VALUES (?,?,?,?,?,?,?,?)",
            (trainee_id,user["id"],data.template_id,name,json.dumps(schedule),instructions,
             (data.start_date or date.today()).isoformat(),data.duration_days or (template["duration_days"] if template else 7))).lastrowid
        notify(db, trainee_id, "plan", "Your trainer assigned a training plan.")
        return {"id":key,"trainee_id":trainee_id,"name":name,"schedule":schedule,"instructions":instructions}


@app.get("/trainees/{trainee_id}/assigned-plans")
def get_assigned_plans(trainee_id: int, user=Depends(current_user)):
    with database() as db:
        check_trainee(db,user,trainee_id)
        if user["role"] == "trainer":
            rows=db.execute("SELECT * FROM assigned_plans WHERE trainee_id=? AND trainer_id=? AND active=1 ORDER BY created_at DESC",(trainee_id,user["id"]))
        else:
            rows=db.execute("SELECT * FROM assigned_plans WHERE trainee_id=? AND active=1 ORDER BY created_at DESC",(trainee_id,))
        return [dict(row,schedule=json.loads(row["schedule"])) for row in rows]


@app.put("/trainees/{trainee_id}/assigned-plans/{plan_id}")
def edit_assigned_plan(trainee_id:int,plan_id:int,data:AssignedPlanData,user=Depends(current_user)):
    require_role(user,"trainer")
    with database() as db:
        if not data.name.strip(): raise HTTPException(422,"Enter a plan name")
        check_trainee(db,user,trainee_id)
        result=db.execute("UPDATE assigned_plans SET name=?,schedule=?,instructions=?,start_date=COALESCE(?,start_date),duration_days=COALESCE(?,duration_days) WHERE id=? AND trainee_id=? AND trainer_id=?",
            (data.name,json.dumps(data.schedule),data.instructions,data.start_date.isoformat() if data.start_date else None,
             data.duration_days,plan_id,trainee_id,user["id"]))
        if not result.rowcount: raise HTTPException(404,"Assigned plan unavailable")
        notify(db, trainee_id, "plan", "Your trainer updated a training plan.")
        return {"id":plan_id,"name":data.name,"schedule":data.schedule,"instructions":data.instructions}


@app.delete("/trainees/{trainee_id}/assigned-plans/{plan_id}",status_code=204)
def remove_assigned_plan(trainee_id:int,plan_id:int,user=Depends(current_user)):
    require_role(user,"trainer")
    with database() as db:
        check_trainee(db,user,trainee_id)
        result=db.execute("UPDATE assigned_plans SET active=0 WHERE id=? AND trainee_id=? AND trainer_id=? AND active=1",(plan_id,trainee_id,user["id"]))
        if not result.rowcount: raise HTTPException(404,"Assigned plan unavailable")


@app.get("/ads")
def discover_ads(user=Depends(current_user)):
    if user["role"] not in ("trainer","trainee"): raise HTTPException(403,"This action is unavailable for your account")
    if user["role"]!="trainer": return []
    with database() as db:
        query="""SELECT a.*,g.name AS gym_name,g.address,g.city,g.state,g.location_lat,g.location_lon
            FROM gym_ads a JOIN gyms g ON g.id=a.gym_id WHERE a.type='job' AND a.published=1 AND a.status='open'
            AND g.active=1"""
        return [dict(row, details=json.loads(row["details"])) for row in db.execute(query+" ORDER BY a.created_at DESC")]


@app.get("/jobs/discover")
def discover_jobs(latitude:float=Query(ge=-90,le=90),longitude:float=Query(ge=-180,le=180),
    radius_m:float=Query(default=10000,gt=0,le=100000),user=Depends(current_user)):
    require_role(user,"trainer")
    lat_delta=radius_m/110574
    lon_delta=min(180,radius_m/(111320*max(0.01,math.cos(math.radians(latitude)))))
    lon_sql,lon_args=longitude_bbox(longitude,lon_delta,"g.location_lon")
    with database() as db:
        rows=db.execute("""SELECT a.*,g.name AS gym_name,g.location_lat,g.location_lon,g.address,g.city,g.state
            FROM gym_ads a JOIN gyms g ON g.id=a.gym_id WHERE a.type='job' AND a.published=1 AND a.status='open'
            AND g.active=1 AND g.location_lat BETWEEN ? AND ? AND """+lon_sql,
            [max(-90,latitude-lat_delta),min(90,latitude+lat_delta),*lon_args]).fetchall()
        results=[]
        for row in rows:
            distance=distance_meters(latitude,longitude,row["location_lat"],row["location_lon"])
            if distance<=radius_m: results.append(dict(row,details=json.loads(row["details"]),distance_m=round(distance)))
        return sorted(results,key=lambda item:item["distance_m"])


@app.get("/owner/ads")
def owner_ads(user=Depends(current_user)):
    require_role(user,"owner")
    with database() as db:
        return [dict(row,details=json.loads(row["details"])) for row in db.execute("SELECT * FROM gym_ads WHERE gym_id=? AND type='job' ORDER BY created_at DESC",(user["gym_id"],))]


def validate_job_ad(data):
    details=data.details
    gender=details.get("gender","any")
    if gender not in ("male","female","any"): raise HTTPException(422,"Gender requirement must be male, female, or any")
    required=("qualifications","experience","salary","employment_type","description","contact")
    for key in required:
        value=details.get(key)
        if not isinstance(value,str) or not value.strip(): raise HTTPException(422,f"Enter {key.replace('_',' ')}")
        if len(value)>2000: raise HTTPException(422,f"{key.replace('_',' ').title()} is too long")


@app.post("/owner/ads",status_code=201)
def create_ad(data: AdData,user=Depends(current_user)):
    require_role(user,"owner")
    validate_job_ad(data)
    with database() as db:
        gym=db.execute("SELECT location_lat,address,city FROM gyms WHERE id=?",(user["gym_id"],)).fetchone()
        if gym["location_lat"] is None or not gym["address"] or not gym["city"]: raise HTTPException(422,"Set the gym location before publishing a job")
        key=db.execute("INSERT INTO gym_ads(gym_id,type,title,details,published,status) VALUES (?,?,?,?,?,?)",(user["gym_id"],"job",data.title.strip(),json.dumps(data.details),data.published,data.status)).lastrowid
        return {"id":key,"gym_id":user["gym_id"],**data.dict()}


@app.put("/owner/ads/{ad_id}")
def update_ad(ad_id:int,data:AdData,user=Depends(current_user)):
    require_role(user,"owner")
    validate_job_ad(data)
    with database() as db:
        result=db.execute("UPDATE gym_ads SET title=?,details=?,published=?,status=? WHERE id=? AND gym_id=? AND type='job'",(data.title.strip(),json.dumps(data.details),data.published,data.status,ad_id,user["gym_id"]))
        if not result.rowcount: raise HTTPException(404,"Advertisement unavailable")
        return {"id":ad_id,**data.dict()}


@app.delete("/owner/ads/{ad_id}",status_code=204)
def delete_ad(ad_id:int,user=Depends(current_user)):
    require_role(user,"owner")
    with database() as db:
        if not db.execute("UPDATE gym_ads SET status='archived',published=0 WHERE id=? AND gym_id=? AND type='job'",(ad_id,user["gym_id"])).rowcount: raise HTTPException(404,"Advertisement unavailable")


@app.post("/ads/{ad_id}/apply",status_code=201)
def apply_ad(ad_id:int,user=Depends(current_user)):
    if user["role"]!="trainer": raise HTTPException(403,"Only trainers can apply for jobs")
    with database() as db:
        ad=db.execute("SELECT id,type FROM gym_ads WHERE id=? AND published=1 AND status='open'",(ad_id,)).fetchone()
        if not ad or ad["type"]!="job": raise HTTPException(404,"Advertisement unavailable")
        try: key=db.execute("INSERT INTO applications(ad_id,user_id,kind) VALUES (?,?,?)",(ad_id,user["id"],"job")).lastrowid
        except sqlite3.IntegrityError: raise HTTPException(409,"You already submitted a request")
        return {"id":key,"ad_id":ad_id,"status":"pending"}


@app.get("/applications")
def my_applications(user=Depends(current_user)):
    with database() as db:
        return [dict(row) for row in db.execute("SELECT ap.*,a.title,g.name AS gym_name FROM applications ap JOIN gym_ads a ON a.id=ap.ad_id JOIN gyms g ON g.id=a.gym_id WHERE ap.user_id=? ORDER BY ap.created_at DESC",(user["id"],))]


@app.get("/owner/applications")
def gym_applications(user=Depends(current_user)):
    require_role(user,"owner")
    with database() as db:
        return [dict(row) for row in db.execute("SELECT ap.*,a.title,u.name AS applicant_name,u.email FROM applications ap JOIN gym_ads a ON a.id=ap.ad_id JOIN users u ON u.id=ap.user_id WHERE a.gym_id=? ORDER BY ap.created_at DESC",(user["gym_id"],))]


@app.put("/owner/applications/{application_id}")
def decide_application(application_id:int,data:ApplicationDecision,user=Depends(current_user)):
    require_role(user,"owner")
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        row=db.execute("""SELECT ap.*,u.role,u.gym_id AS current_gym FROM applications ap
            JOIN gym_ads a ON a.id=ap.ad_id JOIN users u ON u.id=ap.user_id
            WHERE ap.id=? AND a.gym_id=? AND a.status='open'""",(application_id,user["gym_id"])).fetchone()
        if not row: raise HTTPException(404,"Application unavailable")
        if row["status"] != "pending": raise HTTPException(409,"Application already reviewed")
        if data.status == "accepted":
            if row["role"] != "trainer" or row["current_gym"] is not None:
                raise HTTPException(409,"Applicant is no longer available")
            forms=db.execute("SELECT id FROM forms WHERE gym_id=? AND role='trainer' AND archived=0 ORDER BY id DESC",(user["gym_id"],)).fetchall()
            create_invitation(db, user["gym_id"], row["user_id"], {
                "application_id": application_id, "form_ids": [form["id"] for form in forms]
            })
        db.execute("UPDATE applications SET status=? WHERE id=?",(data.status,application_id))
        return {"id":application_id,"status":data.status}


def validate_answers(form, answers, enforce_required=True):
    fields = json.loads(form["fields"])
    errors = []
    known = {field["id"] for field in fields}
    if set(answers) - known:
        errors.append("Answers contain fields not in this form")
    for field in fields:
        value = answers.get(field["id"])
        empty = value is None or value == "" or value == []
        if enforce_required and field["required"] and empty:
            errors.append(f"{field['label']} is required")
        if empty:
            continue
        if field["type"] == "number":
            try:
                float(value)
            except (ValueError, TypeError):
                errors.append(f"{field['label']} must be a number")
        if field["type"] in ("text", "textarea", "date") and not isinstance(value, str):
            errors.append(f"{field['label']} must be text")
        if field["type"] == "date" and isinstance(value, str):
            try:
                date.fromisoformat(value)
            except ValueError:
                errors.append(f"{field['label']} must use YYYY-MM-DD")
        if field["type"] == "choice" and value not in field["options"]:
            errors.append(f"Choose a valid option for {field['label']}")
        if field["type"] == "multichoice" and (not isinstance(value, list) or any(v not in field["options"] for v in value)):
            errors.append(f"Choose valid options for {field['label']}")
    if errors:
        raise HTTPException(422, "; ".join(errors))


@app.get("/me/form")
def get_my_form(user=Depends(current_user)):
    with database() as db:
        assignment = db.execute("""SELECT uf.*,f.name,f.fields FROM user_forms uf JOIN forms f ON f.id=uf.form_id
            WHERE uf.user_id=? AND f.gym_id=? AND uf.submitted=0 ORDER BY uf.position LIMIT 1""", (user["id"],user["gym_id"])).fetchone()
        if assignment:
            return {"form": {"id": assignment["form_id"], "name": assignment["name"], "fields": json.loads(assignment["fields"])},
                    "answers": json.loads(assignment["answers"] or "{}"),
                    "progress": {"current": db.execute("""SELECT COUNT(*) FROM user_forms uf JOIN forms f ON f.id=uf.form_id
                        WHERE uf.user_id=? AND f.gym_id=? AND (uf.submitted=1 OR uf.position < ?)""", (user["id"],user["gym_id"],assignment["position"])).fetchone()[0] + 1,
                                 "total": db.execute("SELECT COUNT(*) FROM user_forms uf JOIN forms f ON f.id=uf.form_id WHERE uf.user_id=? AND f.gym_id=?", (user["id"],user["gym_id"])).fetchone()[0]}}
        if not user["form_id"]:
            return {"form": None, "answers": {}}
        form = db.execute("SELECT * FROM forms WHERE id = ? AND gym_id = ?",
                          (user["form_id"], user["gym_id"])).fetchone() if user["gym_id"] else None
        if not form: return {"form":None,"answers":{}}
        return {"form": dict(form, fields=json.loads(form["fields"])),
                "answers": json.loads(user["form_answers"] or "{}")}


@app.get("/me/forms")
def list_my_forms(user=Depends(current_user)):
    with database() as db:
        rows=db.execute("""SELECT uf.form_id,uf.position,uf.answers,uf.submitted,f.name,f.fields
            FROM user_forms uf JOIN forms f ON f.id=uf.form_id WHERE uf.user_id=? AND f.gym_id=? ORDER BY uf.position""",(user["id"],user["gym_id"]))
        items=[{"id":r["form_id"],"position":r["position"],"name":r["name"],"fields":json.loads(r["fields"]),"answers":json.loads(r["answers"] or "{}"),"submitted":bool(r["submitted"])} for r in rows]
        return {"forms":items,"completed":sum(item["submitted"] for item in items),"total":len(items)}


@app.put("/me/forms/{form_id}")
def save_assigned_form(form_id:int,data:FormSubmission,user=Depends(current_user)):
    with database() as db:
        row=db.execute("SELECT uf.position,uf.submitted,f.fields FROM user_forms uf JOIN forms f ON f.id=uf.form_id WHERE uf.user_id=? AND uf.form_id=? AND f.gym_id=?",(user["id"],form_id,user["gym_id"])).fetchone()
        if not row: raise HTTPException(404,"Assigned form unavailable")
        validate_answers({"fields":row["fields"]},data.answers,enforce_required=not data.draft)
        if not data.draft and not row["submitted"]:
            previous=db.execute("""SELECT COUNT(*) FROM user_forms uf JOIN forms f ON f.id=uf.form_id
                WHERE uf.user_id=? AND f.gym_id=? AND uf.position<? AND uf.submitted=0""",(user["id"],user["gym_id"],row["position"])).fetchone()[0]
            if previous: raise HTTPException(409,"Complete forms in order")
        db.execute("UPDATE user_forms SET answers=?,submitted=? WHERE user_id=? AND form_id=?",(json.dumps(data.answers),int(row["submitted"] or not data.draft),user["id"],form_id))
        remaining=pending_form_count(db,user["id"],user["gym_id"])
        return {"form_complete":remaining==0,"forms_pending":remaining}


@app.put("/me/form")
def submit_my_form(data: FormSubmission, user=Depends(current_user)):
    with database() as db:
        assignment = db.execute("""SELECT uf.form_id,f.fields FROM user_forms uf JOIN forms f ON f.id=uf.form_id
            WHERE uf.user_id=? AND f.gym_id=? AND uf.submitted=0 ORDER BY uf.position LIMIT 1""", (user["id"],user["gym_id"])).fetchone()
        if assignment:
            if data.form_id is not None and data.form_id != assignment["form_id"]:
                raise HTTPException(409, "Complete forms in the assigned order")
            validate_answers({"fields": assignment["fields"]}, data.answers)
            db.execute("UPDATE user_forms SET answers=?,submitted=1 WHERE user_id=? AND form_id=?",
                       (json.dumps(data.answers), user["id"], assignment["form_id"]))
            remaining = pending_form_count(db,user["id"],user["gym_id"])
            db.execute("UPDATE users SET form_answers=?,form_submitted=? WHERE id=?",
                       (json.dumps(data.answers), int(remaining == 0), user["id"]))
            return {"form_complete": remaining == 0, "forms_pending": remaining}
        if not user["form_id"] or not user["gym_id"]:
            return {"form_complete": True}
        form = db.execute("SELECT * FROM forms WHERE id = ? AND gym_id = ?",
                          (user["form_id"], user["gym_id"])).fetchone()
        validate_answers(form, data.answers)
        db.execute("UPDATE users SET form_answers = ?, form_submitted = 1 WHERE id = ?",
                   (json.dumps(data.answers), user["id"]))
        return {"form_complete": True}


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


def validate_workout_session(data):
    completed_sets=0
    for exercise in data.exercises:
        if not exercise.name.strip(): raise HTTPException(422,"Exercise name is required")
        if len({item.set_number for item in exercise.sets})!=len(exercise.sets):
            raise HTTPException(422,"Set numbers must be unique within an exercise")
        for item in exercise.sets:
            if item.completed:
                completed_sets+=1
                if exercise.exercise_type=="weighted" and (item.weight_kg is None or not item.repetitions):
                    raise HTTPException(422,"Completed weighted sets require weight and repetitions")
                if exercise.exercise_type=="bodyweight" and not item.repetitions:
                    raise HTTPException(422,"Completed bodyweight sets require repetitions")
                if exercise.exercise_type=="duration" and not item.duration_seconds:
                    raise HTTPException(422,"Completed timed sets require a duration")
    if data.status=="completed" and not completed_sets:
        raise HTTPException(422,"Complete at least one set before finishing the session")


def workout_session_payload(db,session):
    exercises=[]
    for exercise in db.execute("SELECT * FROM workout_exercises WHERE session_id=? ORDER BY position,id",(session["id"],)):
        sets=[dict(row,completed=bool(row["completed"])) for row in db.execute(
            "SELECT * FROM workout_sets WHERE exercise_id=? ORDER BY set_number,id",(exercise["id"],))]
        exercises.append(dict(exercise,sets=sets))
    return dict(session,exercises=exercises)


def write_workout_session(db,trainee_id,data,session_id=None):
    validate_workout_session(data)
    db.execute("BEGIN IMMEDIATE")
    if session_id is None:
        if data.client_id:
            prior=db.execute("SELECT session_id FROM workout_idempotency WHERE user_id=? AND client_id=?",
                             (trainee_id,data.client_id)).fetchone()
            if prior:
                row=db.execute("SELECT * FROM workout_sessions WHERE id=? AND trainee_id=? AND archived=0",
                               (prior["session_id"],trainee_id)).fetchone()
                if not row: raise HTTPException(409,"This draft was removed.")
                return workout_session_payload(db,row)
        key=db.execute("INSERT INTO workout_sessions(trainee_id,workout_date,status,notes,record_gym_id) VALUES (?,?,?,?,(SELECT gym_id FROM users WHERE id=?))",
            (trainee_id,data.workout_date.isoformat(),data.status,data.notes.strip(),trainee_id)).lastrowid
        if data.client_id:
            db.execute("INSERT INTO workout_idempotency VALUES (?,?,?)",(trainee_id,data.client_id,key))
    else:
        current=db.execute("SELECT revision FROM workout_sessions WHERE id=? AND trainee_id=? AND archived=0",
                           (session_id,trainee_id)).fetchone()
        if not current: raise HTTPException(404,"Workout session unavailable")
        if data.revision is not None and current["revision"]!=data.revision:
            raise HTTPException(409,"This workout changed on another device. Reload before editing.")
        result=db.execute("UPDATE workout_sessions SET workout_date=?,status=?,notes=?,revision=revision+1,updated_at=CURRENT_TIMESTAMP WHERE id=? AND trainee_id=? AND archived=0",
            (data.workout_date.isoformat(),data.status,data.notes.strip(),session_id,trainee_id))
        if not result.rowcount: raise HTTPException(404,"Workout session unavailable")
        key=session_id
        db.execute("DELETE FROM workout_exercises WHERE session_id=?",(key,))
    for position,exercise in enumerate(data.exercises):
        exercise_id=db.execute("INSERT INTO workout_exercises(session_id,name,exercise_type,position,notes) VALUES (?,?,?,?,?)",
            (key,exercise.name.strip(),exercise.exercise_type,position,exercise.notes.strip())).lastrowid
        for item in exercise.sets:
            db.execute("""INSERT INTO workout_sets(exercise_id,set_number,weight_kg,repetitions,duration_seconds,completed,notes)
                VALUES (?,?,?,?,?,?,?)""",(exercise_id,item.set_number,item.weight_kg,item.repetitions,item.duration_seconds,int(item.completed),item.notes.strip()))
    return workout_session_payload(db,db.execute("SELECT * FROM workout_sessions WHERE id=?",(key,)).fetchone())


@app.get("/workout-sessions")
def list_workout_sessions(trainee_id:Optional[int]=None,date_from:Optional[date]=None,date_to:Optional[date]=None,
    exercise:Optional[str]=None,user=Depends(current_user)):
    if user["role"]=="trainee":
        if trainee_id is not None and trainee_id!=user["id"]: raise HTTPException(404,"Workout history unavailable")
        target=user["id"]
    elif user["role"]=="trainer" and trainee_id is not None:
        with database() as db: check_trainee(db,user,trainee_id)
        target=trainee_id
    else: raise HTTPException(403,"Workout history is unavailable for this account")
    if date_from and date_to and date_from>date_to: raise HTTPException(422,"Start date must be on or before end date")
    clauses=["trainee_id=?","archived=0"];args=[target]
    if date_from: clauses.append("workout_date>=?");args.append(date_from.isoformat())
    if date_to: clauses.append("workout_date<=?");args.append(date_to.isoformat())
    with database() as db:
        if user["role"] == "trainer":
            require_share(db, user, target, "workouts")
            if not share_allowed(db, target, user["gym_id"], user["id"], "past_workouts"):
                clauses.append("record_gym_id=?")
                args.append(user["gym_id"])
        sessions=db.execute("SELECT * FROM workout_sessions WHERE "+" AND ".join(clauses)+" ORDER BY workout_date DESC,id DESC",args).fetchall()
        payload=[workout_session_payload(db,item) for item in sessions]
        if exercise:
            needle=exercise.casefold()
            payload=[dict(item,exercises=[part for part in item["exercises"] if needle in part["name"].casefold()])
                for item in payload if any(needle in part["name"].casefold() for part in item["exercises"])]
        return payload


@app.post("/workout-sessions",status_code=201)
def create_workout_session(data:WorkoutSessionData,user=Depends(current_user)):
    require_role(user,"trainee")
    with database() as db: return write_workout_session(db,user["id"],data)


@app.put("/workout-sessions/{session_id}")
def update_workout_session(session_id:int,data:WorkoutSessionData,user=Depends(current_user)):
    require_role(user,"trainee")
    with database() as db: return write_workout_session(db,user["id"],data,session_id)


@app.delete("/workout-sessions/{session_id}",status_code=204)
def archive_workout_session(session_id:int,user=Depends(current_user)):
    require_role(user,"trainee")
    with database() as db:
        result=db.execute("UPDATE workout_sessions SET archived=1,updated_at=CURRENT_TIMESTAMP WHERE id=? AND trainee_id=? AND archived=0",(session_id,user["id"]))
        if not result.rowcount: raise HTTPException(404,"Workout session unavailable")


@app.get("/workout-progress")
def workout_progress(trainee_id:Optional[int]=None,exercise:Optional[str]=None,date_from:Optional[date]=None,
    date_to:Optional[date]=None,user=Depends(current_user)):
    if user["role"]=="trainee":
        if trainee_id is not None and trainee_id!=user["id"]: raise HTTPException(404,"Workout progress unavailable")
        target=user["id"]
    elif user["role"]=="trainer" and trainee_id is not None:
        with database() as db: check_trainee(db,user,trainee_id)
        target=trainee_id
    else: raise HTTPException(403,"Workout progress is unavailable for this account")
    if date_from and date_to and date_from>date_to: raise HTTPException(422,"Start date must be on or before end date")
    sessions=list_workout_sessions(target,date_from,date_to,exercise,user)
    sessions=[item for item in sessions if item["status"]=="completed" or any(
        entry["completed"] for ex in item["exercises"] for entry in ex["sets"])]
    weekly={};monthly={}
    for item in sessions:
        workout_day=date.fromisoformat(item["workout_date"])
        iso=workout_day.isocalendar();week=f"{iso.year}-W{iso.week:02d}";month=workout_day.strftime("%Y-%m")
        weekly[week]=weekly.get(week,0)+1;monthly[month]=monthly.get(month,0)+1
    histories={}
    for session in sessions:
        for item in session["exercises"]:
            key=item["name"].strip().casefold()
            metric=histories.setdefault(key,{"exercise":item["name"],"history":[]})
            done=[entry for entry in item["sets"] if entry["completed"]]
            daily=next((entry for entry in metric["history"] if entry["date"]==session["workout_date"]),None)
            if daily is None:
                daily={"date":session["workout_date"],"max_weight_kg":0,"total_repetitions":0,
                    "completed_sets":0,"volume":0,"duration_seconds":0}
                metric["history"].append(daily)
            daily["max_weight_kg"]=max(daily["max_weight_kg"],max((entry["weight_kg"] or 0 for entry in done),default=0))
            daily["total_repetitions"]+=sum(entry["repetitions"] or 0 for entry in done)
            daily["completed_sets"]+=len(done)
            daily["volume"]=round(daily["volume"]+sum((entry["weight_kg"] or 0)*(entry["repetitions"] or 0) for entry in done),2)
            daily["duration_seconds"]+=sum(entry["duration_seconds"] or 0 for entry in done)
    results=[]
    for metric in histories.values():
        rows=sorted(metric["history"],key=lambda item:item["date"])
        metric["history"]=rows
        metric["max_weight_kg"]=max((item["max_weight_kg"] for item in rows),default=0)
        metric["total_repetitions"]=sum(item["total_repetitions"] for item in rows)
        metric["completed_sets"]=sum(item["completed_sets"] for item in rows)
        metric["total_volume"]=round(sum(item["volume"] for item in rows),2)
        metric["session_count"]=len(rows)
        metric["weight_change_kg"]=round(rows[-1]["max_weight_kg"]-rows[0]["max_weight_kg"],2) if len(rows)>1 else 0
        results.append(metric)
    return {"exercises":sorted(results,key=lambda item:item["exercise"].casefold()),"session_count":len(sessions),
        "weekly_activity":[{"period":key,"sessions":value} for key,value in sorted(weekly.items())],
        "monthly_activity":[{"period":key,"sessions":value} for key,value in sorted(monthly.items())]}


@app.get("/trainees/{trainee_id}/plans/{day}")
def get_plan(trainee_id: int, day: date, user=Depends(current_user)):
    with database() as db:
        check_trainee(db, user, trainee_id)
        result = read_plan(db, trainee_id, day.isoformat())
        if user["role"] == "trainer" and result and result["record_gym_id"] != user["gym_id"]:
            raise HTTPException(403, "Previous gym plans are private.")
        return result


@app.put("/trainees/{trainee_id}/plans/{day}")
def save_plan(trainee_id: int, day: date, data: Plan, user=Depends(current_user)):
    require_role(user, "trainer")
    workout, diet = data.workout.strip(), data.diet.strip()
    if not workout and not diet:
        raise HTTPException(422, "Enter a workout or diet plan")
    with database() as db:
        check_trainee(db, user, trainee_id)
        db.execute("""
            INSERT INTO plans (trainee_id, day, workout, diet, record_gym_id) VALUES (?, ?, ?, ?, ?)
            ON CONFLICT (trainee_id, day) DO UPDATE SET
                workout_done = CASE WHEN workout = excluded.workout THEN workout_done ELSE 0 END,
                diet_done = CASE WHEN diet = excluded.diet THEN diet_done ELSE 0 END,
                workout = excluded.workout, diet = excluded.diet, record_gym_id=excluded.record_gym_id
        """, (trainee_id, day.isoformat(), workout, diet, user["gym_id"]))
        notify(db, trainee_id, "plan", "Your daily plan was updated.")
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
        if user["role"] == "trainer":
            require_share(db, user, trainee_id, "progress")
        scope = ""
        args = [trainee_id]
        if user["role"] == "trainer" and not share_allowed(db, trainee_id, user["gym_id"], user["id"], "past_progress"):
            scope = " AND record_gym_id=?"
            args.append(user["gym_id"])
        plans = db.execute(
            """SELECT day, workout != '' AS has_workout, diet != '' AS has_diet,
               workout_done, diet_done FROM plans WHERE trainee_id = ?""" + scope + " ORDER BY day DESC",
            args,
        )
        progress = db.execute(
            "SELECT day, weight_kg, notes FROM progress WHERE trainee_id = ?" + scope + " ORDER BY day DESC",
            args,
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
            INSERT INTO progress(trainee_id,day,weight_kg,notes,record_gym_id) VALUES (?, ?, ?, ?, ?)
            ON CONFLICT (trainee_id, day) DO UPDATE SET
                weight_kg = excluded.weight_kg, notes = excluded.notes
        """, (trainee_id, day.isoformat(), data.weight_kg, notes, user["gym_id"]))


from .extended import install
install(app, sys.modules[__name__])
notify = sys.modules[__name__].notify
revoke_shares = sys.modules[__name__].revoke_shares
archive_forms = sys.modules[__name__].archive_forms

from .product import install as install_product
install_product(app, sys.modules[__name__])

from .media import install as install_media
install_media(app, sys.modules[__name__])

from .payments import install as install_payments
install_payments(app, sys.modules[__name__])
from .mfa import install as install_mfa
install_mfa(app, sys.modules[__name__])
