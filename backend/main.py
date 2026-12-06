from contextlib import asynccontextmanager, contextmanager
from datetime import date, timedelta
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import time
from typing import Literal, Optional

from fastapi import Depends, FastAPI, HTTPException, Request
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
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS memberships (
                id INTEGER PRIMARY KEY, gym_id INTEGER NOT NULL REFERENCES gyms,
                name TEXT NOT NULL, duration_days INTEGER NOT NULL, price REAL NOT NULL,
                description TEXT NOT NULL DEFAULT ''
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
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS gym_ads (
                id INTEGER PRIMARY KEY, gym_id INTEGER NOT NULL REFERENCES gyms,
                type TEXT NOT NULL CHECK(type IN ('job','membership')), title TEXT NOT NULL,
                details TEXT NOT NULL, published INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE TABLE IF NOT EXISTS applications (
                id INTEGER PRIMARY KEY, ad_id INTEGER NOT NULL REFERENCES gym_ads ON DELETE CASCADE,
                user_id INTEGER NOT NULL REFERENCES users, kind TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(ad_id,user_id)
            );
        """)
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
    yield


app = FastAPI(title="Gym Mate", lifespan=lifespan)
bearer = HTTPBearer(auto_error=False)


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


class GymRegistration(Profile):
    gym_name: str = Field(min_length=1, max_length=100)


class Member(Profile):
    role: Literal["trainer", "trainee"]
    trainer_id: Optional[int] = None
    details: str = Field(default="", max_length=4000)
    form_id: Optional[int] = None
    form_ids: list[int] = Field(default_factory=list, max_length=20)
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


class AdData(BaseModel):
    type: Literal["job", "membership"]
    title: str = Field(min_length=1, max_length=120)
    details: dict[str, object] = Field(default_factory=dict)
    published: bool = False


class ApplicationDecision(BaseModel):
    status: Literal["accepted", "rejected"]
    trainer_id: Optional[int] = None


class AssignedPlanData(BaseModel):
    name: str = Field(default="", max_length=120)
    schedule: dict[str, object] = Field(default_factory=dict)
    instructions: str = Field(default="", max_length=4000)
    template_id: Optional[int] = None


def password_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    digest = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=32768,
                            r=8, p=1, maxmem=64 * 1024 * 1024)
    return f"{salt}:{digest.hex()}"


def digest_token(token):
    return hashlib.sha256(token.encode()).hexdigest()


def profile(user, include_answers=False):
    data = {key: user[key] for key in ("id", "gym_id", "role", "name", "email",
                                       "trainer_id", "details")}
    data.update({key: user[key] for key in ("member_code", "form_id", "membership_id",
                                            "membership_start", "membership_end") if key in user.keys()})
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
                """SELECT users.* FROM users JOIN sessions ON sessions.user_id = users.id
                   WHERE sessions.digest = ? AND sessions.expires > ?""",
                (digest_token(credentials.credentials), int(time.time())),
            ).fetchone()
        if user:
            user = dict(user)
            if user["gym_id"] is not None:
                with database() as db:
                    pending = db.execute("SELECT COUNT(*) FROM user_forms WHERE user_id = ? AND submitted = 0", (user["id"],)).fetchone()[0]
                user["forms_pending"] = pending
                user["form_complete"] = pending == 0
                if pending and not (request.url.path.startswith("/me/form") or request.url.path.startswith("/me/forms") or request.url.path in ("/login", "/logout")):
                    raise HTTPException(403, "Complete your required profile forms first")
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
    result = profile(user)
    pending = db.execute("SELECT COUNT(*) FROM user_forms WHERE user_id = ? AND submitted = 0", (user["id"],)).fetchone()[0]
    result["forms_pending"] = pending
    result["form_complete"] = pending == 0
    return {"token": token, "user": result}


@app.post("/gyms", status_code=201)
def register_gym(data: GymRegistration):
    if not data.gym_name.strip():
        raise HTTPException(422, "Enter a gym name")
    with database() as db:
        gym_id = db.execute("INSERT INTO gyms (name) VALUES (?)",
                            (data.gym_name.strip(),)).lastrowid
        return issue_session(db, create_user(db, data, gym_id, "owner"))


@app.post("/register", status_code=201)
def register_independent(data: IndependentRegistration):
    with database() as db:
        user = create_user(db, data, None, data.role)
        return issue_session(db, user)


@app.get("/me/association")
def my_association(user=Depends(current_user)):
    with database() as db:
        gym=db.execute("SELECT id,name FROM gyms WHERE id=?",(user["gym_id"],)).fetchone() if user["gym_id"] else None
        trainer=db.execute("SELECT id,name,email,member_code FROM users WHERE id=? AND gym_id=? AND role='trainer'",(user["trainer_id"],user["gym_id"])).fetchone() if user["trainer_id"] and user["gym_id"] else None
        return {"gym":dict(gym) if gym else None,"trainer":dict(trainer) if trainer else None}


@app.put("/me/profile")
def update_my_profile(data:ProfileUpdate,user=Depends(current_user)):
    name=data.name.strip()
    if not name: raise HTTPException(422,"Enter a name")
    with database() as db:
        db.execute("UPDATE users SET name=?,details=? WHERE id=?",(name,data.details.strip(),user["id"]))
        updated=db.execute("SELECT * FROM users WHERE id=?",(user["id"],)).fetchone()
        return profile(updated)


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
            results = []
            for row in rows:
                item = profile(row, include_answers=True)
                assigned = db.execute("""SELECT uf.form_id,uf.position,uf.answers,uf.submitted,f.name,f.fields
                    FROM user_forms uf JOIN forms f ON f.id=uf.form_id WHERE uf.user_id=? ORDER BY uf.position""",(row["id"],)).fetchall()
                item["forms"] = [{"id":a["form_id"],"position":a["position"],"name":a["name"],"answers":json.loads(a["answers"] or "{}"),"submitted":bool(a["submitted"]),"fields":json.loads(a["fields"])} for a in assigned]
                item["forms_pending"] = sum(not a["submitted"] for a in assigned)
                item["form_complete"] = item["forms_pending"] == 0
                if assigned:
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


@app.post("/members", status_code=201)
def add_member(data: Member, user=Depends(current_user)):
    require_role(user, "owner")
    with database() as db:
        membership_start = membership_end = None
        form_ids = list(dict.fromkeys(data.form_ids or ([data.form_id] if data.form_id else [])))
        for form_id in form_ids:
            if not db.execute("SELECT 1 FROM forms WHERE id = ? AND gym_id = ? AND role = ?",
                              (form_id, user["gym_id"], data.role)).fetchone():
                raise HTTPException(422, "Select forms for this role from your gym")
        membership = None
        if data.membership_id is not None:
            membership = db.execute(
            "SELECT id, duration_days FROM memberships WHERE id = ? AND gym_id = ?",
            (data.membership_id, user["gym_id"]),
            ).fetchone()
            if not membership:
                raise HTTPException(422, "Select a membership from your gym")
        if data.membership_id is not None:
            start = data.membership_start or date.today()
            end = data.membership_end or (start + timedelta(days=membership["duration_days"]))
            if end < start:
                raise HTTPException(422, "Membership end date must be on or after its start date")
            membership_start, membership_end = start.isoformat(), end.isoformat()
        trainer_id = None
        if data.role == "trainee" and data.trainer_id is not None:
            trainer = db.execute(
                "SELECT id FROM users WHERE id = ? AND gym_id = ? AND role = 'trainer'",
                (data.trainer_id, user["gym_id"]),
            ).fetchone()
            if not trainer:
                raise HTTPException(422, "Select a trainer from your gym")
            trainer_id = trainer["id"]
        member = db.execute("SELECT * FROM users WHERE email=?",(data.email.lower(),)).fetchone()
        if member:
            if member["role"] != data.role or member["gym_id"] is not None:
                raise HTTPException(409,"This email is already associated with an account or gym")
            db.execute("""UPDATE users SET gym_id=?,trainer_id=?,details=?,form_id=?,form_answers='{}',
                form_submitted=?,membership_id=?,membership_start=?,membership_end=? WHERE id=?""",
                (user["gym_id"],trainer_id,data.details.strip(),form_ids[0] if form_ids else None,
                 int(not form_ids),data.membership_id,membership_start,membership_end,member["id"]))
            member=db.execute("SELECT * FROM users WHERE id=?",(member["id"],)).fetchone()
        else:
            member = create_user(db, data, user["gym_id"], data.role, trainer_id, data.details,
                                 form_ids[0] if form_ids else None, data.membership_id,
                                 membership_start, membership_end)
        for position, form_id in enumerate(form_ids):
            db.execute("INSERT INTO user_forms(user_id,form_id,position) VALUES (?,?,?)",
                       (member["id"], form_id, position))
        result = profile(member)
        result["forms_pending"] = len(form_ids)
        result["form_complete"] = not form_ids
        return result


@app.get("/forms")
def list_forms(user=Depends(current_user)):
    require_role(user, "owner")
    with database() as db:
        return [dict(row, fields=json.loads(row["fields"])) for row in db.execute(
            "SELECT * FROM forms WHERE gym_id = ? ORDER BY id DESC", (user["gym_id"],))]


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
        key = db.execute("INSERT INTO forms (gym_id, role, name, fields) VALUES (?, ?, ?, ?)",
                          (user["gym_id"], data.role, data.name.strip(),
                           json.dumps([field.dict() for field in data.fields]))).lastrowid
        return {"id": key, "gym_id": user["gym_id"], **data.dict()}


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
        key = db.execute("INSERT INTO memberships (gym_id, name, duration_days, price, description) VALUES (?, ?, ?, ?, ?)",
                          (user["gym_id"], name, days, price, description)).lastrowid
        return dict(db.execute("SELECT * FROM memberships WHERE id = ?", (key,)).fetchone())


@app.get("/templates")
def list_templates(user=Depends(current_user)):
    require_role(user, "trainer")
    with database() as db:
        rows = db.execute("SELECT * FROM plan_templates WHERE trainer_id=? AND archived=0 ORDER BY name", (user["id"],))
        return [dict(row, tags=json.loads(row["tags"]), schedule=json.loads(row["schedule"])) for row in rows]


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
        key = db.execute("INSERT INTO assigned_plans(trainee_id,trainer_id,template_id,name,schedule,instructions) VALUES (?,?,?,?,?,?)",
            (trainee_id,user["id"],data.template_id,name,json.dumps(schedule),instructions)).lastrowid
        return {"id":key,"trainee_id":trainee_id,"name":name,"schedule":schedule,"instructions":instructions}


@app.get("/trainees/{trainee_id}/assigned-plans")
def get_assigned_plans(trainee_id: int, user=Depends(current_user)):
    with database() as db:
        check_trainee(db,user,trainee_id)
        rows=db.execute("SELECT * FROM assigned_plans WHERE trainee_id=? ORDER BY created_at DESC",(trainee_id,))
        return [dict(row,schedule=json.loads(row["schedule"])) for row in rows]


@app.put("/trainees/{trainee_id}/assigned-plans/{plan_id}")
def edit_assigned_plan(trainee_id:int,plan_id:int,data:AssignedPlanData,user=Depends(current_user)):
    require_role(user,"trainer")
    with database() as db:
        if not data.name.strip(): raise HTTPException(422,"Enter a plan name")
        check_trainee(db,user,trainee_id)
        result=db.execute("UPDATE assigned_plans SET name=?,schedule=?,instructions=? WHERE id=? AND trainee_id=? AND trainer_id=?",
            (data.name,json.dumps(data.schedule),data.instructions,plan_id,trainee_id,user["id"]))
        if not result.rowcount: raise HTTPException(404,"Assigned plan unavailable")
        return {"id":plan_id,"name":data.name,"schedule":data.schedule,"instructions":data.instructions}


@app.get("/ads")
def discover_ads(type: Optional[Literal["job","membership"]] = None, user=Depends(current_user)):
    if user["role"] not in ("trainer","trainee"): raise HTTPException(403,"This action is unavailable for your account")
    with database() as db:
        query="SELECT a.*,g.name AS gym_name FROM gym_ads a JOIN gyms g ON g.id=a.gym_id WHERE a.published=1"
        args=[]
        if type: query += " AND a.type=?"; args.append(type)
        return [dict(row, details=json.loads(row["details"])) for row in db.execute(query+" ORDER BY a.created_at DESC",args)]


@app.get("/owner/ads")
def owner_ads(user=Depends(current_user)):
    require_role(user,"owner")
    with database() as db:
        return [dict(row,details=json.loads(row["details"])) for row in db.execute("SELECT * FROM gym_ads WHERE gym_id=? ORDER BY created_at DESC",(user["gym_id"],))]


@app.post("/owner/ads",status_code=201)
def create_ad(data: AdData,user=Depends(current_user)):
    require_role(user,"owner")
    with database() as db:
        key=db.execute("INSERT INTO gym_ads(gym_id,type,title,details,published) VALUES (?,?,?,?,?)",(user["gym_id"],data.type,data.title.strip(),json.dumps(data.details),data.published)).lastrowid
        return {"id":key,"gym_id":user["gym_id"],**data.dict()}


@app.put("/owner/ads/{ad_id}")
def update_ad(ad_id:int,data:AdData,user=Depends(current_user)):
    require_role(user,"owner")
    with database() as db:
        result=db.execute("UPDATE gym_ads SET type=?,title=?,details=?,published=? WHERE id=? AND gym_id=?",(data.type,data.title.strip(),json.dumps(data.details),data.published,ad_id,user["gym_id"]))
        if not result.rowcount: raise HTTPException(404,"Advertisement unavailable")
        return {"id":ad_id,**data.dict()}


@app.delete("/owner/ads/{ad_id}",status_code=204)
def delete_ad(ad_id:int,user=Depends(current_user)):
    require_role(user,"owner")
    with database() as db:
        if not db.execute("DELETE FROM gym_ads WHERE id=? AND gym_id=?",(ad_id,user["gym_id"])).rowcount: raise HTTPException(404,"Advertisement unavailable")


@app.post("/ads/{ad_id}/apply",status_code=201)
def apply_ad(ad_id:int,user=Depends(current_user)):
    expected="job" if user["role"]=="trainer" else "membership" if user["role"]=="trainee" else None
    if not expected: raise HTTPException(403,"This action is unavailable for your account")
    with database() as db:
        ad=db.execute("SELECT id,type FROM gym_ads WHERE id=? AND published=1",(ad_id,)).fetchone()
        if not ad or ad["type"]!=expected: raise HTTPException(404,"Advertisement unavailable")
        try: key=db.execute("INSERT INTO applications(ad_id,user_id,kind) VALUES (?,?,?)",(ad_id,user["id"],expected)).lastrowid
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
        row=db.execute("SELECT ap.*,u.role FROM applications ap JOIN gym_ads a ON a.id=ap.ad_id JOIN users u ON u.id=ap.user_id WHERE ap.id=? AND a.gym_id=?",(application_id,user["gym_id"])).fetchone()
        if not row: raise HTTPException(404,"Application unavailable")
        if data.status=="accepted":
            assigned_forms=db.execute("SELECT id FROM forms WHERE gym_id=? AND role=? ORDER BY id DESC",(user["gym_id"],row["role"])).fetchall()
            if row["role"]=="trainee":
                trainer=None
                if data.trainer_id is not None:
                    trainer=db.execute("SELECT id FROM users WHERE id=? AND gym_id=? AND role='trainer'",(data.trainer_id,user["gym_id"])).fetchone()
                    if not trainer: raise HTTPException(422,"Assign a trainer from your gym")
            db.execute("UPDATE users SET gym_id=?,trainer_id=? WHERE id=?",(user["gym_id"],data.trainer_id if row["role"]=="trainee" else None,row["user_id"]))
            db.execute("DELETE FROM user_forms WHERE user_id=?",(row["user_id"],))
            for position,form in enumerate(assigned_forms):
                db.execute("INSERT INTO user_forms(user_id,form_id,position) VALUES (?,?,?)",(row["user_id"],form["id"],position))
            db.execute("UPDATE users SET form_id=?,form_submitted=? WHERE id=?",(assigned_forms[0]["id"] if assigned_forms else None,int(not assigned_forms),row["user_id"]))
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
            WHERE uf.user_id=? AND uf.submitted=0 ORDER BY uf.position LIMIT 1""", (user["id"],)).fetchone()
        if assignment:
            return {"form": {"id": assignment["form_id"], "name": assignment["name"], "fields": json.loads(assignment["fields"])},
                    "answers": json.loads(assignment["answers"] or "{}"),
                    "progress": {"current": db.execute("SELECT COUNT(*) FROM user_forms WHERE user_id=? AND (submitted=1 OR position < ?)", (user["id"], assignment["position"])).fetchone()[0] + 1,
                                 "total": db.execute("SELECT COUNT(*) FROM user_forms WHERE user_id=?", (user["id"],)).fetchone()[0]}}
        if not user["form_id"]:
            return {"form": None, "answers": {}}
        form = db.execute("SELECT * FROM forms WHERE id = ? AND gym_id = ?",
                          (user["form_id"], user["gym_id"])).fetchone()
        return {"form": dict(form, fields=json.loads(form["fields"])),
                "answers": json.loads(user["form_answers"] or "{}")}


@app.get("/me/forms")
def list_my_forms(user=Depends(current_user)):
    with database() as db:
        rows=db.execute("""SELECT uf.form_id,uf.position,uf.answers,uf.submitted,f.name,f.fields
            FROM user_forms uf JOIN forms f ON f.id=uf.form_id WHERE uf.user_id=? ORDER BY uf.position""",(user["id"],))
        items=[{"id":r["form_id"],"position":r["position"],"name":r["name"],"fields":json.loads(r["fields"]),"answers":json.loads(r["answers"] or "{}"),"submitted":bool(r["submitted"])} for r in rows]
        return {"forms":items,"completed":sum(item["submitted"] for item in items),"total":len(items)}


@app.put("/me/forms/{form_id}")
def save_assigned_form(form_id:int,data:FormSubmission,user=Depends(current_user)):
    with database() as db:
        row=db.execute("SELECT uf.position,uf.submitted,f.fields FROM user_forms uf JOIN forms f ON f.id=uf.form_id WHERE uf.user_id=? AND uf.form_id=?",(user["id"],form_id)).fetchone()
        if not row: raise HTTPException(404,"Assigned form unavailable")
        validate_answers({"fields":row["fields"]},data.answers,enforce_required=not data.draft)
        if not data.draft and not row["submitted"]:
            previous=db.execute("SELECT COUNT(*) FROM user_forms WHERE user_id=? AND position<? AND submitted=0",(user["id"],row["position"])).fetchone()[0]
            if previous: raise HTTPException(409,"Complete forms in order")
        db.execute("UPDATE user_forms SET answers=?,submitted=? WHERE user_id=? AND form_id=?",(json.dumps(data.answers),int(row["submitted"] or not data.draft),user["id"],form_id))
        remaining=db.execute("SELECT COUNT(*) FROM user_forms WHERE user_id=? AND submitted=0",(user["id"],)).fetchone()[0]
        return {"form_complete":remaining==0,"forms_pending":remaining}


@app.put("/me/form")
def submit_my_form(data: FormSubmission, user=Depends(current_user)):
    with database() as db:
        assignment = db.execute("""SELECT uf.form_id,f.fields FROM user_forms uf JOIN forms f ON f.id=uf.form_id
            WHERE uf.user_id=? AND uf.submitted=0 ORDER BY uf.position LIMIT 1""", (user["id"],)).fetchone()
        if assignment:
            if data.form_id is not None and data.form_id != assignment["form_id"]:
                raise HTTPException(409, "Complete forms in the assigned order")
            validate_answers({"fields": assignment["fields"]}, data.answers)
            db.execute("UPDATE user_forms SET answers=?,submitted=1 WHERE user_id=? AND form_id=?",
                       (json.dumps(data.answers), user["id"], assignment["form_id"]))
            remaining = db.execute("SELECT COUNT(*) FROM user_forms WHERE user_id=? AND submitted=0", (user["id"],)).fetchone()[0]
            db.execute("UPDATE users SET form_answers=?,form_submitted=? WHERE id=?",
                       (json.dumps(data.answers), int(remaining == 0), user["id"]))
            return {"form_complete": remaining == 0, "forms_pending": remaining}
        if not user["form_id"]:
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
