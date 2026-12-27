"""Account, privacy and customer tools for the Gym Mate API."""
import hashlib
import json
import os
import secrets
import smtplib
import ssl
import time
from datetime import date, timedelta
from email.message import EmailMessage
from pathlib import Path
from typing import Literal

from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel, Field


def initialize(db):
    columns = {r["name"] for r in db.execute("PRAGMA table_info(users)")}
    if "email_verified_at" not in columns:
        db.execute("ALTER TABLE users ADD COLUMN email_verified_at INTEGER")
    for table in ("workout_sessions", "progress", "plans", "assigned_plans"):
        cols = {r["name"] for r in db.execute(f"PRAGMA table_info({table})")}
        if "record_gym_id" not in cols:
            db.execute(f"ALTER TABLE {table} ADD COLUMN record_gym_id INTEGER")
    cols = {r["name"] for r in db.execute("PRAGMA table_info(assigned_plans)")}
    if "start_date" not in cols:
        db.execute("ALTER TABLE assigned_plans ADD COLUMN start_date TEXT")
    if "duration_days" not in cols:
        db.execute("ALTER TABLE assigned_plans ADD COLUMN duration_days INTEGER")
    cols = {r["name"] for r in db.execute("PRAGMA table_info(membership_requests)")}
    if "plan_quote" not in cols:
        db.execute("ALTER TABLE membership_requests ADD COLUMN plan_quote TEXT")
    cols = {r["name"] for r in db.execute("PRAGMA table_info(membership_enrollments)")}
    if "payment_status" not in cols:
        db.execute("ALTER TABLE membership_enrollments ADD COLUMN payment_status TEXT NOT NULL DEFAULT 'unrecorded'")
    db.executescript("""
        CREATE TABLE IF NOT EXISTS account_tokens (
            id INTEGER PRIMARY KEY, email TEXT NOT NULL, purpose TEXT NOT NULL,
            digest TEXT NOT NULL UNIQUE, payload TEXT NOT NULL, expires INTEGER NOT NULL,
            used_at INTEGER, created_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS email_invites (
            id INTEGER PRIMARY KEY, email TEXT NOT NULL, gym_id INTEGER NOT NULL REFERENCES gyms,
            role TEXT NOT NULL, payload TEXT NOT NULL, digest TEXT NOT NULL UNIQUE,
            expires INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
            created_by INTEGER NOT NULL, created_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS privacy_choices (
            user_id INTEGER NOT NULL REFERENCES users, gym_id INTEGER NOT NULL REFERENCES gyms,
            trainer_id INTEGER NOT NULL REFERENCES users, category TEXT NOT NULL,
            allowed INTEGER NOT NULL, notice_version TEXT NOT NULL, updated_at INTEGER NOT NULL,
            PRIMARY KEY(user_id,gym_id,trainer_id,category)
        );
        CREATE TABLE IF NOT EXISTS privacy_audit (
            id INTEGER PRIMARY KEY, actor_id INTEGER NOT NULL, subject_id INTEGER NOT NULL,
            gym_id INTEGER, category TEXT NOT NULL, action TEXT NOT NULL, created_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS coaching_messages (
            id INTEGER PRIMARY KEY, gym_id INTEGER NOT NULL, trainer_id INTEGER NOT NULL,
            trainee_id INTEGER NOT NULL, body TEXT NOT NULL, created_at INTEGER NOT NULL,
            read_at INTEGER
        );
        CREATE TABLE IF NOT EXISTS user_form_archive (
            id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users,
            gym_id INTEGER NOT NULL, form_id INTEGER NOT NULL, answers TEXT NOT NULL,
            submitted INTEGER NOT NULL, archived_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS gym_checkins (
            user_id INTEGER NOT NULL REFERENCES users, gym_id INTEGER NOT NULL REFERENCES gyms,
            day TEXT NOT NULL, created_at INTEGER NOT NULL, PRIMARY KEY(user_id,gym_id,day)
        );
        CREATE TABLE IF NOT EXISTS membership_offers (
            id INTEGER PRIMARY KEY, gym_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
            membership_id INTEGER NOT NULL, quote TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
            created_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS customer_alerts (
            id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users,
            kind TEXT NOT NULL, message TEXT NOT NULL, created_at INTEGER NOT NULL, read_at INTEGER
        );
        CREATE TABLE IF NOT EXISTS account_requests (
            id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users,
            kind TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending', created_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS customer_preferences (
            user_id INTEGER PRIMARY KEY REFERENCES users, units TEXT NOT NULL DEFAULT 'kg',
            reminders INTEGER NOT NULL DEFAULT 0
        );
        CREATE INDEX IF NOT EXISTS idx_tokens_email ON account_tokens(email,purpose);
        CREATE INDEX IF NOT EXISTS idx_invites_email ON email_invites(email,status);
        CREATE INDEX IF NOT EXISTS idx_coaching_pair ON coaching_messages(trainee_id,trainer_id,gym_id);
    """)
    cols = {r["name"] for r in db.execute("PRAGMA table_info(privacy_audit)")}
    if "recipient_id" not in cols:
        db.execute("ALTER TABLE privacy_audit ADD COLUMN recipient_id INTEGER")
    if "notice_version" not in cols:
        db.execute("ALTER TABLE privacy_audit ADD COLUMN notice_version TEXT")
    # Older releases retained assignments after departure. Keep them for the
    # account holder's export and remove them from future gym onboarding.
    db.execute("""INSERT INTO user_form_archive(user_id,gym_id,form_id,answers,submitted,archived_at)
        SELECT uf.user_id,f.gym_id,uf.form_id,uf.answers,uf.submitted,?
        FROM user_forms uf JOIN forms f ON f.id=uf.form_id JOIN users u ON u.id=uf.user_id
        WHERE u.gym_id IS NULL OR u.gym_id<>f.gym_id""", (int(time.time()),))
    db.execute("""DELETE FROM user_forms WHERE EXISTS (
        SELECT 1 FROM forms f JOIN users u ON u.id=user_forms.user_id
        WHERE f.id=user_forms.form_id AND (u.gym_id IS NULL OR u.gym_id<>f.gym_id))""")
    db.execute("""UPDATE users SET form_id=NULL,form_answers='{}',form_submitted=1
        WHERE form_id IS NOT NULL AND (gym_id IS NULL OR EXISTS (
            SELECT 1 FROM forms f WHERE f.id=users.form_id AND f.gym_id<>users.gym_id))""")



def deliver_direct(email, subject, body):
    """Explicit local mailbox or SMTP. Never print credentials or message tokens."""
    message = EmailMessage()
    message["From"] = os.getenv("GYM_MATE_MAIL_FROM", "Gym Mate <noreply@gymmate.local>")
    message["To"] = email
    message["Subject"] = subject
    message.set_content(body)
    directory = os.getenv("GYM_MATE_MAIL_DIR")
    try:
        if directory:
            path = Path(directory)
            path.mkdir(mode=0o700, parents=True, exist_ok=True)
            fd = os.open(path / (secrets.token_hex(16) + ".eml"), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as file:
                file.write(message.as_string())
            return
        host = os.getenv("GYM_MATE_SMTP_HOST")
        if not host:
            raise RuntimeError("Mail delivery is not configured")
        with smtplib.SMTP(host, int(os.getenv("GYM_MATE_SMTP_PORT", "587")), timeout=10) as smtp:
            smtp.starttls(context=ssl.create_default_context())
            if os.getenv("GYM_MATE_SMTP_USER"):
                smtp.login(os.environ["GYM_MATE_SMTP_USER"], os.environ["GYM_MATE_SMTP_PASSWORD"])
            smtp.send_message(message)
    except Exception:
        raise HTTPException(503, "Email delivery is temporarily unavailable. Try again later.")


def deliver(email, subject, body):
    if os.getenv("GYM_MATE_JOB_KEY"):
        from .main import database
        from .jobs import enqueue
        with database() as db:
            enqueue(db, "email", {"email":email,"subject":subject,"body":body})
    elif os.getenv("GYM_MATE_ENV") == "production":
        raise HTTPException(503, "Email delivery is temporarily unavailable.")
    else:
        deliver_direct(email, subject, body)


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def install(app, api):
    class Registration(BaseModel):
        email: str = Field(pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$", max_length=254)
        name: str = Field(min_length=1, max_length=100)
        role: Literal["owner", "trainer", "trainee"]
        gym: dict = Field(default_factory=dict)

    class Email(BaseModel):
        email: str = Field(pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$", max_length=254)

    class Complete(BaseModel):
        token: str = Field(min_length=32, max_length=200)
        password: str = Field(min_length=12, max_length=128)

    def token_for(db, email, purpose, payload, ttl):
        raw = secrets.token_urlsafe(32)
        now = int(time.time())
        db.execute("UPDATE account_tokens SET used_at=? WHERE email=? AND purpose=? AND used_at IS NULL",
                   (now, email, purpose))
        db.execute("INSERT INTO account_tokens(email,purpose,digest,payload,expires,created_at) VALUES (?,?,?,?,?,?)",
                   (email, purpose, digest(raw), json.dumps(payload), now + ttl, now))
        return raw

    def consume(db, raw, purpose):
        row = db.execute("SELECT * FROM account_tokens WHERE digest=? AND purpose=? AND used_at IS NULL AND expires>?",
                         (digest(raw), purpose, int(time.time()))).fetchone()
        if not row:
            raise HTTPException(400, "This code has expired or has already been used.")
        db.execute("UPDATE account_tokens SET used_at=? WHERE id=?", (int(time.time()), row["id"]))
        return row

    @app.post("/auth/register/start")
    def register_start(data: Registration, request: Request):
        email = data.email.lower()
        api.throttle(request, "verification", email)
        if not data.name.strip():
            raise HTTPException(422, "Enter your name.")
        if data.role == "owner":
            try:
                gym = api.GymRegistration.model_validate({**data.gym, "name": data.name, "email": email, "password": "validation-only"})
            except Exception:
                raise HTTPException(422, "Enter a gym name and valid address and coordinates.")
            if not gym.gym_name.strip() or not gym.city.strip() or not gym.address.strip():
                raise HTTPException(422, "Enter a gym name, address and city.")
        with api.database() as db:
            existing = db.execute("SELECT id,email_verified_at FROM users WHERE email=?", (email,)).fetchone()
            if existing and existing["email_verified_at"]:
                return {"message": "If eligible, check your email for the next step."}
            payload = data.model_dump()
            if data.role == "owner":
                payload["gym"] = gym.model_dump(exclude={"password", "email", "name"})
            if existing:
                payload = {"legacy_user_id": existing["id"]}
            raw = token_for(db, email, "registration", payload, 1800)
        deliver(email, "Verify your Gym Mate email",
                "Enter this verification code in Gym Mate to set your password. It expires in 30 minutes.\n\n" + raw)
        return {"message": "If eligible, check your email for the next step."}

    @app.post("/auth/verify-existing")
    def verify_existing(data: Email, request: Request):
        email = data.email.lower()
        api.throttle(request, "verification", email)
        with api.database() as db:
            user = db.execute("SELECT id FROM users WHERE email=? AND email_verified_at IS NULL", (email,)).fetchone()
            raw = token_for(db, email, "registration", {"legacy_user_id": user["id"]}, 1800) if user else None
        if raw:
            try:
                deliver(email, "Verify your Gym Mate email",
                        "Enter this code in Gym Mate to set a new password.\n\n" + raw)
            except HTTPException:
                pass
        return {"message": "If eligible, check your email for the next step."}

    @app.post("/auth/register/complete")
    def register_complete(data: Complete, request: Request):
        api.throttle(request, "verify-code")
        with api.database() as db:
            db.execute("BEGIN IMMEDIATE")
            row = consume(db, data.token, "registration")
            payload = json.loads(row["payload"])
            existing = db.execute("SELECT * FROM users WHERE email=?", (row["email"],)).fetchone()
            if payload.get("legacy_user_id"):
                if not existing or existing["id"] != payload["legacy_user_id"] or existing["email_verified_at"]:
                    raise HTTPException(409, "Account already verified.")
                key = existing["id"]
                db.execute("UPDATE users SET password=?,email_verified_at=? WHERE id=?",
                           (api.password_hash(data.password), int(time.time()), key))
                db.execute("DELETE FROM sessions WHERE user_id=?", (key,))
                user = db.execute("SELECT * FROM users WHERE id=?", (key,)).fetchone()
            else:
                if existing:
                    raise HTTPException(409, "Account already exists. Sign in.")
                gym_id = None
                if payload["role"] == "owner":
                    gym = payload["gym"]
                    gym_id = db.execute("""INSERT INTO gyms(name,location_lat,location_lon,address,city,state,postal_code,discoverable)
                        VALUES (?,?,?,?,?,?,?,1)""", (gym["gym_name"].strip(), gym["latitude"], gym["longitude"],
                        gym["address"].strip(), gym["city"].strip(), gym.get("state", ""), gym.get("postal_code", ""))).lastrowid
                user = api.create_user(db, api.Profile(name=payload["name"], email=row["email"], password=data.password),
                                       gym_id, payload["role"])
                db.execute("UPDATE users SET email_verified_at=? WHERE id=?", (int(time.time()), user["id"]))
                user = db.execute("SELECT * FROM users WHERE id=?", (user["id"],)).fetchone()
            api.audit(db, "email_verified", user["id"])
            return api.issue_session(db, user)

    @app.post("/auth/forgot-password")
    def forgot(data: Email, request: Request):
        email = data.email.lower()
        api.throttle(request, "recovery", email)
        with api.database() as db:
            user = db.execute("SELECT id FROM users WHERE email=? AND email_verified_at IS NOT NULL", (email,)).fetchone()
            raw = token_for(db, email, "reset", {"user_id": user["id"]}, 1800) if user else None
        if raw:
            try:
                deliver(email, "Reset your Gym Mate password",
                        "Enter this reset code in Gym Mate. It expires in 30 minutes.\n\n" + raw)
            except HTTPException:
                # Keep the response identical for unknown and known addresses.
                pass
        return {"message": "If an account exists, reset instructions will be sent."}

    @app.post("/auth/reset-password")
    def reset(data: Complete, request: Request):
        api.throttle(request, "reset-code")
        with api.database() as db:
            db.execute("BEGIN IMMEDIATE")
            row = consume(db, data.token, "reset")
            key = json.loads(row["payload"])["user_id"]
            user = db.execute("SELECT id FROM users WHERE id=? AND email=? AND email_verified_at IS NOT NULL",
                              (key, row["email"])).fetchone()
            if not user:
                raise HTTPException(400, "Account unavailable.")
            db.execute("UPDATE users SET password=? WHERE id=?", (api.password_hash(data.password), key))
            db.execute("DELETE FROM sessions WHERE user_id=?", (key,))
            db.execute("UPDATE account_tokens SET used_at=? WHERE email=? AND used_at IS NULL",
                       (int(time.time()), row["email"]))
            api.audit(db, "password_reset", key)
        try:
            deliver(row["email"], "Gym Mate password changed",
                    "Your password was changed and existing sessions were signed out. Contact support if this was not you.")
        except HTTPException:
            pass
        return {"message": "Password changed. Sign in again."}

    class Invite(BaseModel):
        email: str = Field(pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$", max_length=254)
        role: Literal["trainer", "trainee", "receptionist"]
        trainer_id: int | None = None
        membership_id: int | None = None
        form_ids: list[int] = Field(default_factory=list, max_length=20)

    def validate_invite(db, gym_id, role, payload):
        if not db.execute("SELECT 1 FROM gyms WHERE id=? AND active=1", (gym_id,)).fetchone():
            raise HTTPException(409, "Gym unavailable.")
        for form_id in payload.get("form_ids", []):
            if not db.execute("SELECT 1 FROM forms WHERE id=? AND gym_id=? AND role=? AND archived=0",
                              (form_id, gym_id, role)).fetchone():
                raise HTTPException(422, "An onboarding form is unavailable.")
        trainer = payload.get("trainer_id")
        if trainer and (role != "trainee" or not db.execute(
                "SELECT 1 FROM users WHERE id=? AND gym_id=? AND role='trainer'", (trainer, gym_id)).fetchone()):
            raise HTTPException(422, "Select a trainer from this gym.")
        plan = payload.get("membership_id")
        if plan and (role != "trainee" or not db.execute(
                "SELECT 1 FROM memberships WHERE id=? AND gym_id=? AND active=1", (plan, gym_id)).fetchone()):
            raise HTTPException(422, "Select an active membership from this gym.")

    @app.post("/members/invite", status_code=201)
    def invite(data: Invite, request: Request, user=Depends(api.current_user)):
        api.require_role(user, "owner")
        api.throttle(request, "invite", str(user["id"]))
        email = data.email.lower()
        raw = secrets.token_urlsafe(32)
        payload = data.model_dump(exclude={"email", "role"})
        payload["form_ids"] = list(dict.fromkeys(data.form_ids))
        now = int(time.time())
        with api.database() as db:
            db.execute("BEGIN IMMEDIATE")
            validate_invite(db, user["gym_id"], data.role, payload)
            if payload.get("membership_id"):
                plan = db.execute("SELECT name,price,duration_days,benefits FROM memberships WHERE id=?",
                                  (payload["membership_id"],)).fetchone()
                payload["plan_quote"] = dict(plan)
            account = db.execute("SELECT role,gym_id FROM users WHERE email=?", (email,)).fetchone()
            if account and (account["role"] != data.role or account["gym_id"] is not None):
                raise HTTPException(409, "Account cannot join with this role.")
            db.execute("UPDATE email_invites SET status='revoked' WHERE email=? AND gym_id=? AND status='pending'",
                       (email, user["gym_id"]))
            key = db.execute("""INSERT INTO email_invites(email,gym_id,role,payload,digest,expires,created_by,created_at)
                VALUES (?,?,?,?,?,?,?,?)""", (email, user["gym_id"], data.role, json.dumps(payload), digest(raw),
                now + 604800, user["id"], now)).lastrowid
            gym = db.execute("SELECT name FROM gyms WHERE id=?", (user["gym_id"],)).fetchone()["name"]
            api.audit(db, "email_invitation_created", user["id"], gym_id=user["gym_id"])
        try:
            deliver(email, "Gym Mate invitation", f"{gym} invited you as a {data.role}. Open Gym Mate and choose Accept invitation.\n"
                    "If new, enter this invitation code to set up your account. If existing, sign in to review the invitation.\n\n" + raw)
        except HTTPException:
            with api.database() as db:
                db.execute("UPDATE email_invites SET status='revoked' WHERE id=?", (key,))
            raise
        return {"invitation_id": key, "status": "pending"}

    @app.get("/owner/invites")
    def owner_invites(user=Depends(api.current_user)):
        api.require_role(user, "owner")
        with api.database() as db:
            return [dict(r) for r in db.execute("""SELECT id,email,role,status,expires FROM email_invites
                WHERE gym_id=? ORDER BY id DESC LIMIT 100""", (user["gym_id"],))]

    @app.delete("/owner/invites/{invite_id}", status_code=204)
    def revoke_invite(invite_id: int, user=Depends(api.current_user)):
        api.require_role(user, "owner")
        with api.database() as db:
            result = db.execute("UPDATE email_invites SET status='revoked' WHERE id=? AND gym_id=? AND status='pending'",
                                (invite_id,user["gym_id"]))
            if not result.rowcount:
                raise HTTPException(404, "Invitation unavailable.")

    @app.post("/owner/invites/{invite_id}/resend")
    def resend_invite(invite_id: int, request: Request, user=Depends(api.current_user)):
        api.require_role(user, "owner")
        api.throttle(request, "invite-resend", str(user["id"]))
        raw = secrets.token_urlsafe(32)
        with api.database() as db:
            db.execute("BEGIN IMMEDIATE")
            inv = db.execute("SELECT * FROM email_invites WHERE id=? AND gym_id=? AND status='pending'",
                             (invite_id,user["gym_id"])).fetchone()
            if not inv:
                raise HTTPException(404, "Invitation unavailable.")
            validate_invite(db, user["gym_id"], inv["role"], json.loads(inv["payload"]))
            gym = db.execute("SELECT name FROM gyms WHERE id=?", (user["gym_id"],)).fetchone()["name"]
            db.execute("UPDATE email_invites SET digest=?,expires=? WHERE id=?",
                       (digest(raw),int(time.time())+604800,invite_id))
        deliver(inv["email"], "Gym Mate invitation",
                f"{gym} invited you as a {inv['role']}. Sign in to review or use this code to create an account.\\n\\n" + raw)
        return {"status":"pending"}

    def attach(db, user_id, inv):
        from .payments import payment_required, queue_offer
        payload = json.loads(inv["payload"])
        validate_invite(db, inv["gym_id"], inv["role"], payload)
        db.execute("UPDATE users SET gym_id=?,trainer_id=? WHERE id=?",
                   (inv["gym_id"], payload.get("trainer_id"), user_id))
        api.assign_forms(db, user_id, payload.get("form_ids", []))
        plan_id = payload.get("membership_id")
        if plan_id:
            plan = db.execute("SELECT * FROM memberships WHERE id=?", (plan_id,)).fetchone()
            quote = payload.get("plan_quote")
            if quote and any(plan[k] != v for k,v in quote.items()):
                raise HTTPException(409, "Membership terms changed. Ask the gym for a new invitation.")
            if payment_required(plan, db):
                queue_offer(db, inv["gym_id"], user_id, plan)
            else:
                start = date.today()
                end = start + timedelta(days=plan["duration_days"])
                db.execute("UPDATE users SET membership_id=?,membership_start=?,membership_end=? WHERE id=?",
                           (plan_id, start.isoformat(), end.isoformat(), user_id))
                db.execute("""INSERT INTO membership_enrollments(user_id,gym_id,membership_id,plan_name,duration_days,price,
                    benefits,start_date,end_date) VALUES (?,?,?,?,?,?,?,?,?)""", (user_id, inv["gym_id"], plan_id, plan["name"],
                    plan["duration_days"], plan["price"], plan["benefits"], start.isoformat(), end.isoformat()))
        db.execute("UPDATE email_invites SET status='accepted' WHERE id=?", (inv["id"],))
        api.audit(db, "email_invitation_accepted", user_id, gym_id=inv["gym_id"])

    class AcceptNew(Complete):
        name: str = Field(min_length=1, max_length=100)

    class Code(BaseModel):
        token: str = Field(min_length=32, max_length=200)

    @app.post("/auth/invitation/inspect")
    def inspect_invite(data: Code, request: Request):
        api.throttle(request, "invite-inspect")
        with api.database() as db:
            inv = db.execute("""SELECT i.*,g.name AS gym_name FROM email_invites i JOIN gyms g ON g.id=i.gym_id
                WHERE i.digest=? AND i.status='pending' AND i.expires>?""", (digest(data.token), int(time.time()))).fetchone()
            if not inv:
                raise HTTPException(400, "Invitation expired or unavailable.")
            payload = json.loads(inv["payload"])
            validate_invite(db, inv["gym_id"], inv["role"], payload)
            plan = db.execute("SELECT name,price,duration_days FROM memberships WHERE id=?",
                              (payload.get("membership_id"),)).fetchone()
            return {"gym_name": inv["gym_name"], "role": inv["role"], "membership": dict(plan) if plan else None}

    @app.post("/auth/invitation/complete")
    def new_invitee(data: AcceptNew, request: Request):
        api.throttle(request, "invite-code")
        with api.database() as db:
            db.execute("BEGIN IMMEDIATE")
            inv = db.execute("SELECT * FROM email_invites WHERE digest=? AND status='pending' AND expires>?",
                             (digest(data.token), int(time.time()))).fetchone()
            if not inv:
                raise HTTPException(400, "Invitation expired or unavailable.")
            if db.execute("SELECT 1 FROM users WHERE email=?", (inv["email"],)).fetchone():
                raise HTTPException(409, "Sign in to your existing account to accept.")
            user = api.create_user(db, api.Profile(name=data.name, email=inv["email"], password=data.password), None, inv["role"])
            db.execute("UPDATE users SET email_verified_at=? WHERE id=?", (int(time.time()), user["id"]))
            attach(db, user["id"], inv)
            user = db.execute("SELECT * FROM users WHERE id=?", (user["id"],)).fetchone()
            return api.issue_session(db, user)

    @app.get("/me/email-invites")
    def my_invites(user=Depends(api.current_user)):
        with api.database() as db:
            rows = db.execute("""SELECT i.id,i.role,i.payload,g.name AS gym_name FROM email_invites i
                JOIN gyms g ON g.id=i.gym_id WHERE i.email=? AND i.status='pending' AND i.expires>?""",
                (user["email"], int(time.time())))
            result = []
            for row in rows:
                payload = json.loads(row["payload"])
                plan = db.execute("SELECT name,price,duration_days FROM memberships WHERE id=? AND gym_id=(SELECT gym_id FROM email_invites WHERE id=?)",
                                  (payload.get("membership_id"), row["id"])).fetchone()
                result.append(dict(row, payload=payload, membership=dict(plan) if plan else None))
            return result

    class Decision(BaseModel):
        accept: bool

    @app.post("/me/email-invites/{invite_id}")
    def accept_invite(invite_id: int, data: Decision, user=Depends(api.current_user)):
        with api.database() as db:
            db.execute("BEGIN IMMEDIATE")
            inv = db.execute("""SELECT * FROM email_invites WHERE id=? AND email=? AND status='pending' AND expires>?""",
                             (invite_id, user["email"], int(time.time()))).fetchone()
            if not inv:
                raise HTTPException(404, "Invitation unavailable.")
            if not data.accept:
                db.execute("UPDATE email_invites SET status='declined' WHERE id=?", (invite_id,))
                return {"status": "declined"}
            latest = db.execute("SELECT * FROM users WHERE id=?", (user["id"],)).fetchone()
            if not latest["email_verified_at"] or latest["gym_id"] is not None or latest["role"] != inv["role"]:
                raise HTTPException(409, "Account cannot accept this invitation.")
            attach(db, user["id"], inv)
            latest = db.execute("SELECT * FROM users WHERE id=?", (user["id"],)).fetchone()
            result = api.profile(latest)
            result["forms_pending"] = api.pending_form_count(db, latest["id"], latest["gym_id"])
            result["form_complete"] = result["forms_pending"] == 0
            return {"status": "accepted", "user": result}

    install_privacy(app, api)


def install_privacy(app, api):
    categories = {"workouts", "progress", "forms", "past_workouts", "past_progress", "activity_summary", "goals", "nutrition", "assessments"}
    version = "2026-12"

    class Choice(BaseModel):
        recipient_id: int
        category: Literal["workouts", "progress", "forms", "past_workouts", "past_progress", "activity_summary", "goals", "nutrition", "assessments"]
        allowed: bool

    def allowed(db, subject, gym, recipient, category):
        return bool(db.execute("""SELECT 1 FROM privacy_choices WHERE user_id=? AND gym_id=?
            AND trainer_id=? AND category=? AND allowed=1""", (subject, gym, recipient, category)).fetchone())

    def require_share(db, actor, subject, category):
        if actor["role"] == "trainee" and actor["id"] == subject:
            return
        if not allowed(db, subject, actor["gym_id"], actor["id"], category):
            raise HTTPException(403, "The trainee has not shared this information with you.")
        db.execute("""INSERT INTO privacy_audit(actor_id,subject_id,gym_id,category,action,created_at)
            VALUES (?,?,?,?,?,?)""", (actor["id"], subject, actor["gym_id"], category, "read", int(time.time())))

    def archive_forms(db, subject_id, gym_id):
        db.execute("""INSERT INTO user_form_archive(user_id,gym_id,form_id,answers,submitted,archived_at)
            SELECT uf.user_id,f.gym_id,uf.form_id,uf.answers,uf.submitted,?
            FROM user_forms uf JOIN forms f ON f.id=uf.form_id WHERE uf.user_id=? AND f.gym_id=?""",
            (int(time.time()),subject_id,gym_id))
        db.execute("""DELETE FROM user_forms WHERE user_id=? AND form_id IN
            (SELECT id FROM forms WHERE gym_id=?)""", (subject_id,gym_id))

    api.archive_forms = archive_forms

    def revoke_shares(db, subject_id, gym_id, recipient_id=None):
        where = "user_id=? AND gym_id=? AND allowed=1"
        args = [subject_id, gym_id]
        if recipient_id is not None:
            where += " AND trainer_id=?"
            args.append(recipient_id)
        rows = db.execute("SELECT trainer_id,category FROM privacy_choices WHERE " + where, args).fetchall()
        for row in rows:
            db.execute("""INSERT INTO privacy_audit(actor_id,subject_id,gym_id,category,action,created_at,recipient_id,notice_version)
                VALUES (?,?,?,?,?,?,?,?)""", (subject_id, subject_id, gym_id, row["category"], "relationship_revoked",
                int(time.time()), row["trainer_id"], version))
        db.execute("UPDATE privacy_choices SET allowed=0,updated_at=? WHERE " + where, [int(time.time()), *args])

    api.revoke_shares = revoke_shares
    api.share_allowed = allowed
    api.require_share = require_share

    @app.get("/health/live")
    def live():
        return {"status":"ok"}

    @app.get("/health/ready")
    def ready():
        with api.database() as db:
            db.execute("SELECT version FROM schema_migrations LIMIT 1").fetchone()
        return {"status":"ready"}

    @app.get("/health")
    def health():
        with api.database() as db:
            db.execute("SELECT 1").fetchone()
        return {"status": "ok"}

    @app.get("/trainees/{trainee_id}/shared-forms")
    def shared_forms(trainee_id: int, user=Depends(api.current_user)):
        api.require_role(user, "trainer")
        with api.database() as db:
            api.check_trainee(db, user, trainee_id)
            require_share(db, user, trainee_id, "forms")
            return [dict(r, answers=json.loads(r["answers"]), fields=json.loads(r["fields"]))
                    for r in db.execute("""SELECT f.name,f.fields,uf.answers FROM user_forms uf
                        JOIN forms f ON f.id=uf.form_id WHERE uf.user_id=? AND f.gym_id=? AND uf.submitted=1""",
                        (trainee_id,user["gym_id"]))]

    @app.get("/me/privacy")
    def get_privacy(user=Depends(api.current_user)):
        if user["role"] not in ("trainee", "trainer"):
            raise HTTPException(403, "Privacy settings unavailable.")
        with api.database() as db:
            recipients = []
            if user["gym_id"]:
                recipients = [dict(r) for r in db.execute("""SELECT id,name,role FROM users
                    WHERE gym_id=? AND (role='owner' OR (id=? AND role='trainer'))""",
                    (user["gym_id"], user["trainer_id"]))]
            choices = [dict(r) for r in db.execute("SELECT * FROM privacy_choices WHERE user_id=? AND gym_id=?",
                                                   (user["id"], user["gym_id"]))]
            return {"notice_version": version, "recipients": recipients, "choices": choices,
                    "categories": sorted(categories), "can_share_forms_only": user["role"] == "trainer"}

    @app.put("/me/privacy")
    def put_privacy(data: Choice, user=Depends(api.current_user)):
        if user["role"] not in ("trainee", "trainer") or (user["role"] == "trainer" and data.category != "forms"):
            raise HTTPException(403, "Privacy setting unavailable.")
        with api.database() as db:
            recipient = db.execute("SELECT role FROM users WHERE id=? AND gym_id=?", (data.recipient_id,user["gym_id"])).fetchone()
            if recipient and recipient["role"] == "owner" and data.category not in ("forms", "activity_summary"):
                raise HTTPException(422, "This category is available only to the assigned trainer.")
            if recipient and recipient["role"] == "trainer" and data.category == "activity_summary":
                raise HTTPException(422, "Activity summaries are for the gym owner.")
            if data.category == "activity_summary" and (not recipient or recipient["role"] != "owner"):
                raise HTTPException(422, "Activity summaries can only be shared with the gym owner.")
            if not user["gym_id"] or not db.execute("""SELECT 1 FROM users WHERE id=? AND gym_id=?
                AND (role='owner' OR (role='trainer' AND id=?))""",
                (data.recipient_id, user["gym_id"], user["trainer_id"])).fetchone():
                raise HTTPException(404, "Recipient unavailable.")
            db.execute("""INSERT INTO privacy_choices(user_id,gym_id,trainer_id,category,allowed,notice_version,updated_at)
                VALUES (?,?,?,?,?,?,?) ON CONFLICT(user_id,gym_id,trainer_id,category) DO UPDATE SET
                allowed=excluded.allowed,notice_version=excluded.notice_version,updated_at=excluded.updated_at""",
                (user["id"], user["gym_id"], data.recipient_id, data.category, int(data.allowed), version, int(time.time())))
            db.execute("""INSERT INTO privacy_audit(actor_id,subject_id,gym_id,category,action,created_at,recipient_id,notice_version)
                VALUES (?,?,?,?,?,?,?,?)""", (user["id"], user["id"], user["gym_id"], data.category,
                "grant" if data.allowed else "revoke", int(time.time()), data.recipient_id, version))
        return {"saved": True}

    class Preferences(BaseModel):
        units: Literal["kg", "lb"] = "kg"
        reminders: bool = False

    @app.get("/me/preferences")
    def preferences(user=Depends(api.current_user)):
        with api.database() as db:
            row = db.execute("SELECT units,reminders FROM customer_preferences WHERE user_id=?", (user["id"],)).fetchone()
            return dict(row) if row else {"units": "kg", "reminders": False}

    @app.put("/me/preferences")
    def save_preferences(data: Preferences, user=Depends(api.current_user)):
        with api.database() as db:
            db.execute("""INSERT INTO customer_preferences(user_id,units,reminders) VALUES (?,?,?)
                ON CONFLICT(user_id) DO UPDATE SET units=excluded.units,reminders=excluded.reminders""",
                (user["id"], data.units, int(data.reminders)))
        return data

    def notify(db, user_id, kind, message):
        alert_id = db.execute("INSERT INTO customer_alerts(user_id,kind,message,created_at) VALUES (?,?,?,?)",
                   (user_id, kind, message, int(time.time()))).lastrowid
        if os.getenv("GYM_MATE_JOB_KEY"):
            from .jobs import enqueue
            for device in db.execute("SELECT token FROM push_devices WHERE user_id=? AND enabled=1", (user_id,)):
                enqueue(db, "push", {"user_id":user_id,"token":device["token"],"kind":kind},
                        f"push:{alert_id}:"+digest(device["token"]))

    api.notify = notify

    @app.get("/me/alerts")
    def alerts(user=Depends(api.current_user)):
        with api.database() as db:
            return [dict(r) for r in db.execute("SELECT * FROM customer_alerts WHERE user_id=? ORDER BY id DESC LIMIT 100",
                                                (user["id"],))]

    @app.put("/me/alerts/{alert_id}/read")
    def read_alert(alert_id: int, user=Depends(api.current_user)):
        with api.database() as db:
            result = db.execute("UPDATE customer_alerts SET read_at=? WHERE id=? AND user_id=?",
                                (int(time.time()), alert_id, user["id"]))
            if not result.rowcount:
                raise HTTPException(404, "Alert unavailable.")
        return {"read": True}

    class Checkin(BaseModel):
        day: date

    @app.post("/me/check-in")
    def checkin(data: Checkin, user=Depends(api.current_user)):
        api.require_role(user, "trainee")
        if not user["gym_id"]:
            raise HTTPException(409, "Join a gym first.")
        if abs((data.day-date.today()).days) > 1:
            raise HTTPException(422, "Check-in must be for the current day.")
        with api.database() as db:
            db.execute("INSERT OR IGNORE INTO gym_checkins(user_id,gym_id,day,created_at) VALUES (?,?,?,?)",
                       (user["id"],user["gym_id"],data.day.isoformat(),int(time.time())))
        return {"status":"checked_in", "day":data.day.isoformat()}

    @app.get("/owner/reports")
    def reports(user=Depends(api.current_user)):
        api.require_role(user, "owner")
        with api.database() as db:
            rows = db.execute("""SELECT substr(start_date,1,7) AS month,COUNT(*) AS enrollments,
                COUNT(DISTINCT user_id) AS members FROM membership_enrollments
                WHERE gym_id=? GROUP BY month ORDER BY month DESC""", (user["gym_id"],))
            months = [dict(r) for r in rows]
            repeat = db.execute("""SELECT COUNT(*) FROM (SELECT user_id FROM membership_enrollments
                WHERE gym_id=? GROUP BY user_id HAVING COUNT(*)>1)""", (user["gym_id"],)).fetchone()[0]
            checkins = [dict(r) for r in db.execute("""SELECT day,COUNT(*) AS checkins FROM gym_checkins
                WHERE gym_id=? GROUP BY day ORDER BY day DESC LIMIT 90""", (user["gym_id"],))]
            owner_id = user["id"]
            consenting = db.execute("""SELECT COUNT(DISTINCT w.trainee_id) FROM workout_sessions w
                JOIN privacy_choices c ON c.user_id=w.trainee_id AND c.gym_id=w.record_gym_id
                WHERE w.record_gym_id=? AND w.status='completed' AND w.archived=0 AND c.trainer_id=?
                AND c.category='activity_summary' AND c.allowed=1""", (user["gym_id"],owner_id)).fetchone()[0]
            return {"months": months, "members_with_repeat_enrollments": repeat, "checkins":checkins,
                    "shared_workout_participants":consenting if consenting >= 5 else None}

    class PaymentStatus(BaseModel):
        status: Literal["unrecorded", "unpaid", "paid"]

    @app.put("/owner/enrollments/{enrollment_id}/payment-status")
    def payment_status(enrollment_id: int, data: PaymentStatus, user=Depends(api.current_user)):
        api.require_role(user, "owner")
        with api.database() as db:
            if db.execute("SELECT 1 FROM payments WHERE enrollment_id=?", (enrollment_id,)).fetchone():
                raise HTTPException(409, "Gateway payment status is managed by the provider.")
            result = db.execute("UPDATE membership_enrollments SET payment_status=? WHERE id=? AND gym_id=?",
                                (data.status,enrollment_id,user["gym_id"]))
            if not result.rowcount:
                raise HTTPException(404, "Enrollment unavailable.")
            api.audit(db, "payment_status_recorded", user["id"], gym_id=user["gym_id"])
        return {"status":data.status}

    @app.post("/me/membership/cancel")
    def cancel_membership(user=Depends(api.current_user)):
        api.require_role(user, "trainee")
        with api.database() as db:
            db.execute("BEGIN IMMEDIATE")
            if not user["gym_id"] or not user["membership_id"]:
                raise HTTPException(409, "No active membership to cancel.")
            db.execute("UPDATE membership_enrollments SET status='ended' WHERE user_id=? AND gym_id=? AND status IN ('active','scheduled')",
                       (user["id"],user["gym_id"]))
            db.execute("UPDATE users SET membership_id=NULL,membership_start=NULL,membership_end=NULL WHERE id=?", (user["id"],))
            db.execute("UPDATE membership_offers SET status='revoked' WHERE user_id=? AND gym_id=? AND status='pending'",
                       (user["id"],user["gym_id"]))
            owner = db.execute("SELECT id FROM users WHERE gym_id=? AND role='owner'", (user["gym_id"],)).fetchone()
            if owner:
                notify(db, owner["id"], "membership", "A member cancelled their membership.")
        return {"status":"cancelled"}

    @app.get("/me/membership")
    def my_membership(user=Depends(api.current_user)):
        api.require_role(user, "trainee")
        from .payments import gym_today
        with api.database() as db:
            return [dict(r) for r in db.execute("""SELECT gym_id,plan_name,duration_days,price,benefits,
                start_date,end_date,payment_status,CASE WHEN status='active' AND end_date<=? THEN 'expired' ELSE status END AS status
                FROM membership_enrollments WHERE user_id=? ORDER BY id DESC""", (gym_today().isoformat(),user["id"]))]

    class PushDevice(BaseModel):
        token: str = Field(min_length=20, max_length=200)

    @app.put("/me/push-device")
    def register_push(data: PushDevice, user=Depends(api.current_user)):
        if not (data.token.startswith("ExpoPushToken[") or data.token.startswith("ExponentPushToken[")) or not data.token.endswith("]"):
            raise HTTPException(422, "Invalid Expo push token.")
        with api.database() as db:
            db.execute("""INSERT INTO push_devices(user_id,token,enabled,updated_at) VALUES (?,?,1,?)
                ON CONFLICT(token) DO UPDATE SET user_id=excluded.user_id,enabled=1,updated_at=excluded.updated_at""",
                (user["id"],data.token,int(time.time())))
        return {"enabled":True}

    @app.delete("/me/push-device", status_code=204)
    def unregister_push(data: PushDevice, user=Depends(api.current_user)):
        with api.database() as db:
            db.execute("DELETE FROM push_devices WHERE user_id=? AND token=?", (user["id"],data.token))

    @app.delete("/me/deletion-request", status_code=204)
    def cancel_deletion(user=Depends(api.current_user)):
        with api.database() as db:
            db.execute("UPDATE account_requests SET status='cancelled' WHERE user_id=? AND kind='deletion' AND status IN ('pending','owner_review')", (user["id"],))

    @app.get("/me/data-export")
    def export_data(user=Depends(api.current_user)):
        with api.database() as db:
            result = {"profile": api.profile(user)}
            result["forms"] = [dict(r, answers=json.loads(r["answers"])) for r in db.execute(
                """SELECT uf.form_id,f.name,uf.answers,uf.submitted FROM user_forms uf
                JOIN forms f ON f.id=uf.form_id WHERE uf.user_id=?""", (user["id"],))]
            result["archived_forms"] = [dict(r, answers=json.loads(r["answers"])) for r in db.execute(
                "SELECT gym_id,form_id,answers,submitted,archived_at FROM user_form_archive WHERE user_id=?", (user["id"],))]
            result["workouts"] = [api.workout_session_payload(db, r) for r in db.execute(
                "SELECT * FROM workout_sessions WHERE trainee_id=? AND archived=0", (user["id"],))]
            result["coaching_entries"] = [dict(r, data=json.loads(r["data"])) for r in db.execute(
                "SELECT id,kind,data,created_at FROM product_entries WHERE user_id=?", (user["id"],))]
            result["privacy_choices"] = [dict(r) for r in db.execute(
                "SELECT gym_id,trainer_id,category,allowed,notice_version,updated_at FROM privacy_choices WHERE user_id=?", (user["id"],))]
            for key, table, column in [("appointments","appointments","trainee_id"),
                                       ("membership_freezes","membership_freezes","user_id"),
                                       ("progress","progress","trainee_id"),("plans","plans","trainee_id"),
                                       ("memberships","membership_enrollments","user_id")]:
                result[key] = [dict(r) for r in db.execute(f"SELECT * FROM {table} WHERE {column}=?", (user["id"],))]
            return result

    class DeleteRequest(BaseModel):
        password: str = Field(min_length=8, max_length=128)

    @app.post("/me/deletion-request", status_code=202)
    def deletion_request(data: DeleteRequest, request: Request, user=Depends(api.current_user)):
        api.throttle(request, "delete-account", str(user["id"]))
        with api.database() as db:
            row = db.execute("SELECT password FROM users WHERE id=?", (user["id"],)).fetchone()
            if not api.verify_password(data.password, row["password"]):
                raise HTTPException(403, "Incorrect password.")
            if not db.execute("SELECT 1 FROM account_requests WHERE user_id=? AND kind='deletion' AND status='pending'",
                              (user["id"],)).fetchone():
                db.execute("INSERT INTO account_requests(user_id,kind,created_at) VALUES (?,'deletion',?)",
                           (user["id"], int(time.time())))
            api.audit(db, "account_deletion_requested", user["id"])
        return {"status": "pending", "message": "Your deletion request has been submitted for review."}

    @app.get("/me")
    def me(user=Depends(api.current_user)):
        result = api.profile(user)
        result["form_complete"] = user.get("form_complete", True)
        result["forms_pending"] = user.get("forms_pending", 0)
        return result

    @app.get("/coaching/messages")
    def messages(trainee_id: int | None = None, user=Depends(api.current_user)):
        with api.database() as db:
            if user["role"] == "trainee":
                target, trainer = user["id"], user["trainer_id"]
            elif user["role"] == "trainer" and trainee_id:
                api.check_trainee(db, user, trainee_id)
                target, trainer = trainee_id, user["id"]
            else:
                raise HTTPException(403, "Coaching messages unavailable.")
            if not trainer or not user["gym_id"]:
                return []
            return [dict(r) for r in db.execute("""SELECT id,body,trainer_id,trainee_id,created_at,read_at
                FROM coaching_messages WHERE gym_id=? AND trainer_id=? AND trainee_id=? ORDER BY id""",
                (user["gym_id"], trainer, target))]

    class Message(BaseModel):
        body: str = Field(min_length=1, max_length=2000)
        trainee_id: int | None = None

    @app.post("/coaching/messages", status_code=201)
    def send_message(data: Message, user=Depends(api.current_user)):
        with api.database() as db:
            if user["role"] == "trainee":
                target, trainer = user["id"], user["trainer_id"]
            elif user["role"] == "trainer" and data.trainee_id:
                api.check_trainee(db, user, data.trainee_id)
                target, trainer = data.trainee_id, user["id"]
            else:
                raise HTTPException(403, "Coaching messages unavailable.")
            if not trainer or not user["gym_id"] or not data.body.strip():
                raise HTTPException(409, "An assigned trainer and a message are required.")
            key = db.execute("""INSERT INTO coaching_messages(gym_id,trainer_id,trainee_id,body,created_at)
                VALUES (?,?,?,?,?)""", (user["gym_id"], trainer, target, data.body.strip(), int(time.time()))).lastrowid
            notify(db, trainer if user["role"] == "trainee" else target, "message", "You have a new coaching message.")
            return {"id": key}

    @app.get("/owner/overview")
    def overview(day: date | None = None, user=Depends(api.current_user)):
        api.require_role(user, "owner")
        day = day or date.today()
        with api.database() as db:
            gym = user["gym_id"]
            counts = dict(db.execute("""SELECT COUNT(*) AS members,
                SUM(CASE WHEN role='trainee' THEN 1 ELSE 0 END) AS trainees,
                SUM(CASE WHEN role='trainer' THEN 1 ELSE 0 END) AS trainers,
                SUM(CASE WHEN role='trainee' AND trainer_id IS NULL THEN 1 ELSE 0 END) AS unassigned
                FROM users WHERE gym_id=? AND role!='owner'""", (gym,)).fetchone())
            counts["expiring"] = db.execute("""SELECT COUNT(*) FROM users WHERE gym_id=? AND role='trainee'
                AND membership_end BETWEEN date('now') AND date('now','+7 days')""", (gym,)).fetchone()[0]
            counts["checkins_today"] = db.execute("SELECT COUNT(*) FROM gym_checkins WHERE gym_id=? AND day=?", (gym,day.isoformat())).fetchone()[0]
            counts["workload"] = [dict(r) for r in db.execute("""SELECT t.id,t.name,COUNT(c.id) AS trainees
                FROM users t LEFT JOIN users c ON c.trainer_id=t.id AND c.gym_id=t.gym_id AND c.role='trainee'
                WHERE t.gym_id=? AND t.role='trainer' GROUP BY t.id ORDER BY t.name""", (gym,))]
            return counts

    def scheduled_on(row, day):
        if row["start_date"]:
            elapsed = (day - date.fromisoformat(row["start_date"])).days
            if elapsed < 0 or (row["duration_days"] and elapsed >= row["duration_days"]):
                return False
        else:
            elapsed = day.weekday()
        schedule = json.loads(row["schedule"])
        numbered = sorted((k for k in schedule if k.lower().startswith("day ") and k[4:].isdigit()),
                          key=lambda k: int(k[4:]))
        entry = schedule.get(day.strftime("%A")) or schedule.get(day.isoformat())
        if entry is None and numbered:
            entry = schedule[numbered[elapsed % len(numbered)]]
        return isinstance(entry, dict) and not entry.get("rest_day") and bool(entry.get("workout"))

    @app.get("/trainer/overview")
    def trainer_overview(day: date | None = None, user=Depends(api.current_user)):
        api.require_role(user, "trainer")
        day = day or date.today()
        with api.database() as db:
            members = db.execute("""SELECT id,name FROM users WHERE gym_id=? AND trainer_id=?
                AND role='trainee' ORDER BY name""", (user["gym_id"], user["id"])).fetchall()
            result = []
            for member in members:
                plans = db.execute("""SELECT * FROM assigned_plans WHERE trainee_id=? AND trainer_id=? AND active=1""",
                                   (member["id"], user["id"])).fetchall()
                today = any(scheduled_on(p, day) for p in plans)
                yesterday = any(scheduled_on(p, day - timedelta(days=1)) for p in plans)
                shared = api.share_allowed(db, member["id"], user["gym_id"], user["id"], "workouts")
                missed = None
                if shared:
                    api.require_share(db, user, member["id"], "workouts")
                    completed = db.execute("""SELECT 1 FROM workout_sessions WHERE trainee_id=? AND record_gym_id=?
                        AND workout_date=? AND status='completed' AND archived=0""",
                        (member["id"], user["gym_id"], (day - timedelta(days=1)).isoformat())).fetchone()
                    missed = yesterday and not bool(completed)
                result.append(dict(member, plans=len(plans), today=today, missed_yesterday=missed))
            return result

    @app.get("/exercise-library")
    def exercise_library(user=Depends(api.current_user)):
        api.require_role(user, "trainer")
        return [
            {"name": n, "type": t, "equipment": e, "instruction": i}
            for n,t,e,i in [
                ("Bodyweight squat","bodyweight","None","Sit back and stand with controlled movement."),
                ("Dumbbell row","weighted","Dumbbell","Pull the weight toward the hip with a stable torso."),
                ("Dumbbell press","weighted","Dumbbell","Press upward with controlled movement."),
                ("Push-up","bodyweight","None","Lower and press up while keeping the torso aligned."),
                ("Plank","duration","Mat","Hold a comfortable aligned position and breathe."),
                ("Stationary cycling","duration","Bike","Pedal at a comfortable, steady pace."),
                ("Barbell squat","weighted","Barbell","Squat with controlled movement and appropriate support."),
                ("Glute bridge","bodyweight","Mat","Lift the hips while lying on your back.")
            ]]

    class Offer(BaseModel):
        membership_id: int

    @app.post("/owner/members/{member_id}/membership-offer", status_code=201)
    def offer_membership(member_id: int, data: Offer, user=Depends(api.current_user)):
        api.require_role(user, "owner")
        with api.database() as db:
            db.execute("BEGIN IMMEDIATE")
            member = db.execute("SELECT 1 FROM users WHERE id=? AND gym_id=? AND role='trainee'",
                                (member_id,user["gym_id"])).fetchone()
            plan = db.execute("SELECT name,price,duration_days,benefits FROM memberships WHERE id=? AND gym_id=? AND active=1",
                              (data.membership_id,user["gym_id"])).fetchone()
            if not member or not plan:
                raise HTTPException(404, "Member or plan unavailable.")
            db.execute("UPDATE membership_offers SET status='revoked' WHERE user_id=? AND gym_id=? AND status='pending'",
                       (member_id,user["gym_id"]))
            key = db.execute("INSERT INTO membership_offers(gym_id,user_id,membership_id,quote,created_at) VALUES (?,?,?,?,?)",
                             (user["gym_id"],member_id,data.membership_id,json.dumps(dict(plan)),int(time.time()))).lastrowid
            notify(db, member_id, "membership", "Your gym sent a membership offer.")
            return {"id":key,"status":"pending"}

    @app.get("/me/membership-offers")
    def my_offers(user=Depends(api.current_user)):
        api.require_role(user, "trainee")
        with api.database() as db:
            return [dict(r, quote=json.loads(r["quote"])) for r in db.execute("""SELECT o.*,g.name AS gym_name
                FROM membership_offers o JOIN gyms g ON g.id=o.gym_id
                WHERE o.user_id=? AND o.status='pending' AND o.gym_id=?""", (user["id"],user["gym_id"]))]

    class OfferDecision(BaseModel):
        accept: bool

    @app.post("/me/membership-offers/{offer_id}")
    def decide_offer(offer_id: int, data: OfferDecision, user=Depends(api.current_user)):
        api.require_role(user, "trainee")
        with api.database() as db:
            db.execute("BEGIN IMMEDIATE")
            offer = db.execute("""SELECT * FROM membership_offers WHERE id=? AND user_id=?
                AND gym_id=? AND status='pending'""", (offer_id,user["id"],user["gym_id"])).fetchone()
            if not offer:
                raise HTTPException(404, "Offer unavailable.")
            if data.accept:
                plan = db.execute("SELECT * FROM memberships WHERE id=? AND gym_id=? AND active=1",
                                  (offer["membership_id"],user["gym_id"])).fetchone()
                if not plan or any(plan[k] != v for k,v in json.loads(offer["quote"]).items()):
                    raise HTTPException(409, "Membership terms changed. Request a new offer.")
                from .payments import payment_required
                if payment_required(plan, db):
                    raise HTTPException(409, "Use checkout to pay for this membership.")
                start = date.today()
                if user["membership_id"] == plan["id"] and user["membership_end"]:
                    start = max(start, date.fromisoformat(user["membership_end"]))
                end = start + timedelta(days=plan["duration_days"])
                db.execute("UPDATE users SET membership_id=?,membership_start=?,membership_end=? WHERE id=?",
                           (plan["id"],start.isoformat(),end.isoformat(),user["id"]))
                db.execute("""INSERT INTO membership_enrollments(user_id,gym_id,membership_id,plan_name,duration_days,
                    price,benefits,start_date,end_date) VALUES (?,?,?,?,?,?,?,?,?)""",
                    (user["id"],user["gym_id"],plan["id"],plan["name"],plan["duration_days"],plan["price"],
                     plan["benefits"],start.isoformat(),end.isoformat()))
            status = "accepted" if data.accept else "declined"
            db.execute("UPDATE membership_offers SET status=? WHERE id=?", (status,offer_id))
            return {"status":status}
