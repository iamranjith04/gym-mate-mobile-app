"""TOTP for gym owners. Secrets are encrypted; login challenges are single-use."""
import base64
import hashlib
import hmac
import os
import re
import secrets
import struct
import time
from urllib.parse import quote

from cryptography.fernet import Fernet, InvalidToken
from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel, Field


def cipher():
    try:
        return Fernet(os.environ["GYM_MATE_MFA_KEY"].encode())
    except (KeyError, ValueError):
        raise HTTPException(503,"Owner authentication is not configured.")


def init(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS owner_mfa (
      user_id INTEGER PRIMARY KEY REFERENCES users, secret BLOB NOT NULL,
      last_step INTEGER NOT NULL, enabled INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS mfa_challenges (
      digest TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users,
      expires INTEGER NOT NULL, used INTEGER NOT NULL DEFAULT 0);
    """)


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def code_at(secret, step):
    key = base64.b32decode(secret,casefold=True)
    raw = hmac.new(key,struct.pack(">Q",step),hashlib.sha1).digest()
    offset = raw[-1] & 15
    value = (struct.unpack(">I",raw[offset:offset+4])[0] & 0x7fffffff) % 1000000
    return f"{value:06d}"


def check(db, uid, code, pending=False):
    if not re.fullmatch(r"[0-9]{6}",code):
        raise HTTPException(403,"Enter a fresh authenticator code.")
    row = db.execute("SELECT * FROM owner_mfa WHERE user_id=?",(uid,)).fetchone()
    if not row or bool(row["enabled"]) == pending:
        raise HTTPException(403,"Owner authentication is unavailable.")
    try:
        secret = cipher().decrypt(row["secret"]).decode()
    except InvalidToken:
        raise HTTPException(503,"Owner authentication is unavailable.")
    step = int(time.time()) // 30
    for candidate in (step,step-1,step+1):
        if candidate > row["last_step"] and hmac.compare_digest(code_at(secret,candidate),code):
            db.execute("UPDATE owner_mfa SET last_step=? WHERE user_id=?",(candidate,uid))
            return
    raise HTTPException(403,"Invalid or already used authentication code.")


def challenge(db, uid):
    raw = secrets.token_urlsafe(32)
    db.execute("DELETE FROM mfa_challenges WHERE expires<=?",(int(time.time()),))
    db.execute("INSERT INTO mfa_challenges(digest,user_id,expires) VALUES (?,?,?)",
               (digest(raw),uid,int(time.time())+300))
    return {"mfa_required":True,"challenge":raw}


def install(app, api):
    class Setup(BaseModel):
        password: str = Field(min_length=8,max_length=128)
    class Code(BaseModel):
        code: str = Field(pattern=r"^[0-9]{6}$")
    class LoginCode(Code):
        challenge: str = Field(min_length=32,max_length=100)

    @app.get("/owner/mfa")
    def status(user=Depends(api.current_user)):
        api.require_role(user,"owner")
        with api.database() as db:
            row = db.execute("SELECT enabled FROM owner_mfa WHERE user_id=?",(user["id"],)).fetchone()
            return {"enabled":bool(row and row["enabled"])}

    @app.post("/owner/mfa/setup")
    def setup(data: Setup, request: Request, user=Depends(api.current_user)):
        api.require_role(user,"owner")
        api.throttle(request,"mfa_setup",str(user["id"]))
        encryption = cipher()
        with api.database() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT password FROM users WHERE id=?",(user["id"],)).fetchone()
            if not api.verify_password(data.password,row["password"]):
                raise HTTPException(403,"Incorrect password.")
            if db.execute("SELECT 1 FROM owner_mfa WHERE user_id=? AND enabled=1",(user["id"],)).fetchone():
                raise HTTPException(409,"Owner authentication is already enabled.")
            secret = base64.b32encode(secrets.token_bytes(20)).decode()
            db.execute("""INSERT INTO owner_mfa VALUES (?,?, -1,0)
                ON CONFLICT(user_id) DO UPDATE SET secret=excluded.secret,last_step=-1,enabled=0""",
                (user["id"],encryption.encrypt(secret.encode())))
            api.audit(db,"mfa_setup",user["id"],gym_id=user["gym_id"])
        uri = "otpauth://totp/" + quote("Gym Mate:" + user["email"],safe="") + "?secret=" + secret + "&issuer=Gym%20Mate"
        return {"secret":secret,"uri":uri}

    @app.post("/owner/mfa/confirm")
    def confirm(data: Code, request: Request, user=Depends(api.current_user)):
        api.require_role(user,"owner")
        api.throttle(request,"mfa_confirm",str(user["id"]))
        with api.database() as db:
            db.execute("BEGIN IMMEDIATE")
            check(db,user["id"],data.code,pending=True)
            db.execute("UPDATE owner_mfa SET enabled=1 WHERE user_id=?",(user["id"],))
            db.execute("DELETE FROM sessions WHERE user_id=? AND digest!=?",
                       (user["id"],api.digest_token(user["session_token"]) if "session_token" in user else ""))
            api.audit(db,"mfa_enabled",user["id"],gym_id=user["gym_id"])
        return {"enabled":True,"sign_in_again":True}

    @app.post("/auth/mfa/login")
    def finish(data: LoginCode, request: Request):
        api.throttle(request,"mfa_login",digest(data.challenge))
        with api.database() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM mfa_challenges WHERE digest=? AND used=0 AND expires>?",
                             (digest(data.challenge),int(time.time()))).fetchone()
            if not row:
                raise HTTPException(401,"Sign in again.")
            user = db.execute("SELECT * FROM users WHERE id=? AND role='owner' AND email_verified_at IS NOT NULL",
                              (row["user_id"],)).fetchone()
            if not user:
                raise HTTPException(401,"Sign in again.")
            check(db,user["id"],data.code)
            db.execute("UPDATE mfa_challenges SET used=1 WHERE digest=?",(digest(data.challenge),))
            api.audit(db,"mfa_login",user["id"],gym_id=user["gym_id"])
            return api.issue_session(db,user)


if __name__ == "__main__":
    import argparse
    from .main import database, audit
    parser = argparse.ArgumentParser(description="Operator-assisted owner authenticator recovery")
    parser.add_argument("--user-id",type=int,required=True)
    parser.add_argument("--verified-identity",action="store_true",required=True,
                        help="Attest that the operator independently verified the owner's identity")
    args = parser.parse_args()
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        user = db.execute("SELECT id,gym_id FROM users WHERE id=? AND role='owner'",(args.user_id,)).fetchone()
        if not user:
            parser.error("Owner unavailable.")
        db.execute("DELETE FROM owner_mfa WHERE user_id=?",(user["id"],))
        db.execute("DELETE FROM mfa_challenges WHERE user_id=?",(user["id"],))
        db.execute("DELETE FROM sessions WHERE user_id=?",(user["id"],))
        audit(db,"operator_mfa_recovery",user["id"],gym_id=user["gym_id"])
    print("Authenticator reset. The owner must sign in and enroll again.")
