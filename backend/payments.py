"""Razorpay Route checkout and membership fulfillment. Single-host SQLite deployment."""
import argparse
import hashlib
import hmac
import html
import json
import os
import re
import secrets
import time
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

import httpx
from fastapi import Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel, Field


def enabled():
    return os.getenv("GYM_MATE_PAYMENTS_ENABLED") == "1"


def gym_today():
    return datetime.now(ZoneInfo(os.getenv("GYM_MATE_TIMEZONE","Asia/Kolkata"))).date()


def payment_required(plan, db=None):
    configured = enabled() or bool(db and plan and db.execute(
        "SELECT 1 FROM gym_payment_accounts WHERE gym_id=?", (plan["gym_id"],)).fetchone())
    return bool(plan and configured and minor(plan["price"]) > 0)


def queue_offer(db, gym_id, user_id, plan):
    """Offer paid plans without granting access during onboarding."""
    db.execute("UPDATE membership_offers SET status='revoked' WHERE gym_id=? AND user_id=? AND status='pending'",
               (gym_id,user_id))
    quote = {k:plan[k] for k in ("name","price","duration_days","benefits")}
    db.execute("""INSERT INTO membership_offers(gym_id,user_id,membership_id,quote,created_at)
        VALUES (?,?,?,?,?)""", (gym_id,user_id,plan["id"],json.dumps(quote),int(time.time())))


def settings():
    key = os.getenv("RAZORPAY_KEY_ID", "")
    secret = os.getenv("RAZORPAY_KEY_SECRET", "")
    webhook = os.getenv("RAZORPAY_WEBHOOK_SECRET", "")
    signing = os.getenv("GYM_MATE_CHECKOUT_SECRET", "")
    origin = os.getenv("GYM_MATE_PUBLIC_URL", "").rstrip("/")
    if not all((key, secret, webhook, signing, origin.startswith("https://"))) or len(signing) < 32:
        raise HTTPException(503, "Payment configuration is incomplete.")
    if not key.startswith(("rzp_test_","rzp_live_")):
        raise HTTPException(503,"Invalid payment key configuration.")
    if not key.startswith("rzp_test_") and os.getenv("GYM_MATE_ALLOW_LIVE_PAYMENTS") != "1":
        raise HTTPException(503, "Live payments are disabled.")
    if os.getenv("GYM_MATE_ENV") == "production" and key.startswith("rzp_test_"):
        raise HTTPException(503, "Test payments require a separate staging environment.")
    return key, secret, webhook, signing, origin


def minor(value):
    try:
        amount = Decimal(str(value)) * 100
        if not amount.is_finite() or amount != amount.to_integral_value() or amount < 0:
            raise ValueError()
        return int(amount)
    except (InvalidOperation, ValueError, OverflowError):
        raise HTTPException(422, "Plan price must have at most two decimal places.")


def gateway(method, path, **kwargs):
    key, secret, *_ = settings()
    try:
        version = kwargs.pop("version", "v1")
        response = httpx.request(method, "https://api.razorpay.com/" + version + "/" + path,
                                 auth=(key, secret), timeout=15, **kwargs)
        response.raise_for_status()
        return response.json()
    except (httpx.HTTPError, ValueError):
        # Never log provider response bodies or credentials.
        raise HTTPException(502, "Payment provider is temporarily unavailable.")


def verify_route(account_id, product_id):
    if not re.fullmatch(r"acc_[A-Za-z0-9]+",account_id) or not re.fullmatch(r"acc_prd_[A-Za-z0-9]+",product_id):
        raise HTTPException(409,"Gym payment account needs verification.")
    account = gateway("GET","accounts/" + account_id,version="v2")
    product = gateway("GET",f"accounts/{account_id}/products/{product_id}",version="v2")
    if (account.get("id") != account_id or account.get("type") != "route" or account.get("status") != "created"
        or product.get("account_id") != account_id or product.get("product_name") != "route"
        or product.get("activation_status") != "activated"):
        raise HTTPException(409,"Gym payment account is not active.")


def signature(secret, body):
    return hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def init(db):
    db.executescript("""
    CREATE TABLE IF NOT EXISTS gym_payment_accounts (
      gym_id INTEGER PRIMARY KEY REFERENCES gyms, account_id TEXT NOT NULL UNIQUE,
      enabled INTEGER NOT NULL DEFAULT 0, verified_at INTEGER NOT NULL, product_id TEXT NOT NULL DEFAULT '');
    CREATE TABLE IF NOT EXISTS gym_account_link_requests (
      id INTEGER PRIMARY KEY, gym_id INTEGER NOT NULL REFERENCES gyms,
      owner_id INTEGER NOT NULL REFERENCES users, created_at INTEGER NOT NULL,
      status TEXT NOT NULL DEFAULT 'pending');
    CREATE UNIQUE INDEX IF NOT EXISTS idx_link_request_pending ON gym_account_link_requests(gym_id)
      WHERE status='pending';
    CREATE TABLE IF NOT EXISTS payments (
      id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users,
      gym_id INTEGER NOT NULL REFERENCES gyms, plan_id INTEGER NOT NULL REFERENCES memberships,
      request_key TEXT NOT NULL, receipt TEXT NOT NULL UNIQUE, account_id TEXT NOT NULL,
      amount_minor INTEGER NOT NULL, currency TEXT NOT NULL, snapshot TEXT NOT NULL,
      basis TEXT NOT NULL, state TEXT NOT NULL, order_id TEXT UNIQUE, provider_payment_id TEXT UNIQUE,
      enrollment_id INTEGER UNIQUE REFERENCES membership_enrollments,
      quote_start TEXT, quote_end TEXT,
      created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL, checked_at INTEGER NOT NULL DEFAULT 0,
      UNIQUE(user_id,request_key));
    CREATE UNIQUE INDEX IF NOT EXISTS idx_payment_open ON payments(user_id)
      WHERE state IN ('creating','unknown','ready','authorized');
    CREATE TABLE IF NOT EXISTS payment_events (
      event_id TEXT PRIMARY KEY, event_type TEXT NOT NULL, received_at INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS payment_request_keys (
      user_id INTEGER NOT NULL REFERENCES users, request_key TEXT NOT NULL,
      payment_id INTEGER NOT NULL REFERENCES payments, PRIMARY KEY(user_id,request_key));
    CREATE TABLE IF NOT EXISTS payment_observations (
      provider_payment_id TEXT PRIMARY KEY, payment_id INTEGER NOT NULL REFERENCES payments,
      state TEXT NOT NULL, amount_minor INTEGER NOT NULL, updated_at INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS payment_audit (
      id INTEGER PRIMARY KEY, payment_id INTEGER, actor_id INTEGER, action TEXT NOT NULL, at INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS payment_review_requests (
      id INTEGER PRIMARY KEY, payment_id INTEGER NOT NULL REFERENCES payments,
      actor_id INTEGER NOT NULL REFERENCES users, reason TEXT NOT NULL, created_at INTEGER NOT NULL,
      status TEXT NOT NULL DEFAULT 'open');
    CREATE UNIQUE INDEX IF NOT EXISTS idx_payment_review_open ON payment_review_requests(payment_id)
      WHERE status='open';
    CREATE TABLE IF NOT EXISTS payment_transfers (
      provider_id TEXT PRIMARY KEY, payment_id INTEGER NOT NULL REFERENCES payments,
      recipient TEXT NOT NULL, amount_minor INTEGER NOT NULL, status TEXT NOT NULL,
      settlement_status TEXT, checked_at INTEGER NOT NULL);
    CREATE INDEX IF NOT EXISTS idx_payment_reconcile ON payments(state,checked_at);
    CREATE INDEX IF NOT EXISTS idx_membership_periods ON membership_enrollments(user_id,gym_id,status,end_date);
    """)
    if "checked_at" not in {r["name"] for r in db.execute("PRAGMA table_info(payments)")}:
        db.execute("ALTER TABLE payments ADD COLUMN checked_at INTEGER NOT NULL DEFAULT 0")
    for column in ("quote_start","quote_end"):
        if column not in {r["name"] for r in db.execute("PRAGMA table_info(payments)")}:
            db.execute(f"ALTER TABLE payments ADD COLUMN {column} TEXT")
    if "product_id" not in {r["name"] for r in db.execute("PRAGMA table_info(gym_payment_accounts)")}:
        db.execute("ALTER TABLE gym_payment_accounts ADD COLUMN product_id TEXT NOT NULL DEFAULT ''")


def audit(db, payment_id, actor, action):
    db.execute("INSERT INTO payment_audit(payment_id,actor_id,action,at) VALUES (?,?,?,?)",
               (payment_id, actor, action, int(time.time())))


def account_notice(db, api, gym_id, message):
    from .jobs import enqueue
    for owner in db.execute("""SELECT id,email FROM users WHERE gym_id=? AND role='owner'
        AND email_verified_at IS NOT NULL""",(gym_id,)).fetchall():
        api.notify(db,owner["id"],"payment_account",message)
        if os.getenv("GYM_MATE_JOB_KEY"):
            enqueue(db,"email",{"email":owner["email"],"subject":"Gym Mate payment account update","body":message})


def basis(db, uid, gym):
    user = db.execute("SELECT gym_id,membership_id,membership_start,membership_end FROM users WHERE id=?", (uid,)).fetchone()
    periods = [tuple(r) for r in db.execute("""SELECT id,membership_id,start_date,end_date,status
        FROM membership_enrollments WHERE user_id=? AND gym_id=? ORDER BY id""", (uid,gym))]
    return json.dumps([tuple(user) if user else None, periods], separators=(",", ":"))


def period(db, uid, gym, user_end, duration):
    today = gym_today()
    last = db.execute("""SELECT MAX(end_date) FROM membership_enrollments
        WHERE user_id=? AND gym_id=? AND status IN ('active','scheduled')""",(uid,gym)).fetchone()[0]
    start = max([today] + [date.fromisoformat(v) for v in (last,user_end) if v])
    return start, start + timedelta(days=duration)


def checkout_token(pid, expiry, key):
    payload = f"{pid}.{expiry}"
    return payload + "." + signature(key, payload.encode())


def parse_token(token):
    *_, key, _origin = settings()
    try:
        pid, expiry, mac = token.split(".")
        if not pid.isdigit() or not expiry.isdigit() or int(expiry) < time.time():
            raise ValueError()
        if not hmac.compare_digest(signature(key, f"{pid}.{expiry}".encode()), mac):
            raise ValueError()
        return int(pid)
    except (ValueError, TypeError):
        raise HTTPException(404, "Checkout unavailable.")


def public_payment(row):
    return {k: row[k] for k in ("id","plan_id","amount_minor","currency","state","enrollment_id","created_at")}


def review(db, row, reason):
    db.execute("UPDATE payments SET state='review',updated_at=? WHERE id=?", (int(time.time()),row["id"]))
    audit(db, row["id"], None, reason)


def apply_capture(api, order_id, payment_id):
    """Fetch authoritative provider state outside the write lock; apply once inside it."""
    if not re.fullmatch(r"order_[A-Za-z0-9]+", str(order_id)) or not re.fullmatch(r"pay_[A-Za-z0-9]+", str(payment_id)):
        raise HTTPException(400, "Invalid payment reference.")
    p = gateway("GET", "payments/" + payment_id)
    if p.get("order_id") != order_id or p.get("id") != payment_id:
        raise HTTPException(409, "Payment reference mismatch.")
    transfers = []
    if p.get("status") == "captured" and not p.get("amount_refunded", 0):
        transfers = gateway("GET", "payments/" + payment_id + "/transfers").get("items", [])
    with api.database() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM payments WHERE order_id=?", (order_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Order unavailable.")
        if p.get("amount") != row["amount_minor"] or p.get("currency") != row["currency"]:
            raise HTTPException(409, "Payment amount mismatch.")
        status = p.get("status")
        now = int(time.time())
        db.execute("""INSERT INTO payment_observations VALUES (?,?,?,?,?)
            ON CONFLICT(provider_payment_id) DO UPDATE SET state=excluded.state,updated_at=excluded.updated_at""",
            (payment_id,row["id"],str(status),row["amount_minor"],now))
        if status in ("refunded",) or p.get("amount_refunded", 0):
            if row["state"] == "refunded":
                return public_payment(row)
            db.execute("UPDATE payments SET provider_payment_id=COALESCE(provider_payment_id,?) WHERE id=?",
                       (payment_id,row["id"]))
            review(db,row,"refund_observed")
            return public_payment(db.execute("SELECT * FROM payments WHERE id=?", (row["id"],)).fetchone())
        if status != "captured":
            if status == "authorized" and row["state"] in ("ready","unknown","creating"):
                db.execute("UPDATE payments SET state='authorized',updated_at=? WHERE id=?", (now,row["id"]))
            return public_payment(db.execute("SELECT * FROM payments WHERE id=?", (row["id"],)).fetchone())
        for transfer in transfers:
            if transfer.get("id"):
                db.execute("""INSERT INTO payment_transfers VALUES (?,?,?,?,?,?,?)
                    ON CONFLICT(provider_id) DO UPDATE SET status=excluded.status,
                    settlement_status=excluded.settlement_status,checked_at=excluded.checked_at""",
                    (transfer["id"],row["id"],str(transfer.get("recipient","")),int(transfer.get("amount",0)),
                     str(transfer.get("status","unknown")),transfer.get("settlement_status"),now))
        if transfers and (len(transfers) != 1 or transfers[0].get("status") == "failed"
                          or transfers[0].get("recipient") != row["account_id"]
                          or transfers[0].get("amount") != row["amount_minor"]
                          or transfers[0].get("currency") != row["currency"]):
            db.execute("UPDATE payments SET provider_payment_id=COALESCE(provider_payment_id,?) WHERE id=?",
                       (payment_id,row["id"]))
            review(db,row,"transfer_mismatch")
            return public_payment(db.execute("SELECT * FROM payments WHERE id=?",(row["id"],)).fetchone())
        if not transfers:
            # Keep the order in reconciliation until the Route transfer is visible.
            if row["state"] in ("ready","creating","unknown"):
                db.execute("UPDATE payments SET state='authorized',updated_at=? WHERE id=?",(now,row["id"]))
            return public_payment(db.execute("SELECT * FROM payments WHERE id=?",(row["id"],)).fetchone())
        if row["state"] == "abandoned":
            db.execute("UPDATE payments SET provider_payment_id=COALESCE(provider_payment_id,?) WHERE id=?",(payment_id,row["id"]))
            review(db,row,"late_capture")
        elif row["provider_payment_id"] and row["provider_payment_id"] != payment_id:
            review(db,row,"additional_capture")
        elif row["enrollment_id"] or row["state"] == "review":
            return public_payment(row)
        else:
            db.execute("UPDATE payments SET provider_payment_id=?,updated_at=? WHERE id=?", (payment_id,now,row["id"]))
            user = db.execute("SELECT * FROM users WHERE id=?", (row["user_id"],)).fetchone()
            plan = db.execute("SELECT * FROM memberships WHERE id=? AND gym_id=? AND active=1",
                              (row["plan_id"],row["gym_id"])).fetchone()
            account = db.execute("SELECT * FROM gym_payment_accounts WHERE gym_id=? AND enabled=1", (row["gym_id"],)).fetchone()
            snap = json.loads(row["snapshot"])
            if (not user or user["role"] != "trainee" or user["gym_id"] != row["gym_id"]
                or not plan or not account or account["account_id"] != row["account_id"]
                or basis(db,row["user_id"],row["gym_id"]) != row["basis"]
                or not row["quote_start"] or row["quote_start"] < gym_today().isoformat()
                or any(plan[k] != v for k,v in snap.items())):
                review(db,row,"fulfillment_changed")
            else:
                today = gym_today()
                start = date.fromisoformat(row["quote_start"])
                end = date.fromisoformat(row["quote_end"])
                state = "scheduled" if start > today else "active"
                eid = db.execute("""INSERT INTO membership_enrollments
                    (user_id,gym_id,membership_id,plan_name,duration_days,price,benefits,start_date,end_date,status,payment_status)
                    VALUES (?,?,?,?,?,?,?,?,?,?, 'paid')""",
                    (row["user_id"],row["gym_id"],plan["id"],plan["name"],plan["duration_days"],
                     plan["price"],plan["benefits"],start.isoformat(),end.isoformat(),state)).lastrowid
                if state == "active":
                    db.execute("UPDATE users SET membership_id=?,membership_start=?,membership_end=? WHERE id=?",
                               (plan["id"],start.isoformat(),end.isoformat(),row["user_id"]))
                db.execute("UPDATE payments SET state='applied',enrollment_id=?,updated_at=? WHERE id=?",
                           (eid,now,row["id"]))
                db.execute("""UPDATE membership_offers SET status=CASE WHEN membership_id=? AND quote=?
                    THEN 'accepted' ELSE 'revoked' END WHERE user_id=? AND gym_id=? AND status='pending'""",
                    (plan["id"],json.dumps(snap),row["user_id"],row["gym_id"]))
                audit(db,row["id"],None,"membership_applied")
                api.notify(db,row["user_id"],"membership","Payment confirmed. Your membership period has been recorded.")
        return public_payment(db.execute("SELECT * FROM payments WHERE id=?", (row["id"],)).fetchone())


def install(app, api):
    class Checkout(BaseModel):
        membership_id: int
        expected_amount_minor: int = Field(gt=0)
        expected_duration_days: int = Field(gt=0,le=3650)
        request_key: str = Field(min_length=16,max_length=100,pattern=r"^[A-Za-z0-9_-]+$")

    @app.get("/me/payment-options")
    def options(user=Depends(api.current_user)):
        api.require_role(user,"trainee")
        with api.database() as db:
            plans = [dict(r) for r in db.execute("""SELECT id,name,price,duration_days,benefits FROM memberships
                WHERE gym_id=? AND active=1 ORDER BY id""", (user["gym_id"],))]
            account = db.execute("SELECT enabled FROM gym_payment_accounts WHERE gym_id=?", (user["gym_id"],)).fetchone()
            required = bool(enabled() or db.execute("SELECT 1 FROM gym_payment_accounts WHERE gym_id=?",
                                                   (user["gym_id"],)).fetchone())
            return {"plans":plans,"payments_required":required,
                    "online_enabled":bool(enabled() and account and account["enabled"])}

    @app.get("/owner/payment-account")
    def account_status(user=Depends(api.current_user)):
        api.require_role(user,"owner")
        with api.database() as db:
            row = db.execute("SELECT enabled,verified_at FROM gym_payment_accounts WHERE gym_id=?", (user["gym_id"],)).fetchone()
            pending = bool(db.execute("SELECT 1 FROM gym_account_link_requests WHERE gym_id=? AND status='pending'",
                                      (user["gym_id"],)).fetchone())
            return dict(row,request_pending=pending) if row else {"enabled":False,"verified_at":None,"request_pending":pending}

    class LinkRequest(BaseModel):
        code: str = Field(pattern=r"^[0-9]{6}$")

    @app.post("/owner/payment-account/request")
    def request_link(data: LinkRequest, request: Request, user=Depends(api.current_user)):
        api.require_role(user,"owner")
        api.throttle(request,"payment_link_request",str(user["id"]))
        from .mfa import check
        with api.database() as db:
            db.execute("BEGIN IMMEDIATE")
            check(db,user["id"],data.code)
            inserted = db.execute("""INSERT OR IGNORE INTO gym_account_link_requests(gym_id,owner_id,created_at)
                VALUES (?,?,?)""",(user["gym_id"],user["id"],int(time.time()))).rowcount
            if inserted:
                account_notice(db,api,user["gym_id"],"A payment account connection or change was requested for your gym.")
            audit(db,None,user["id"],"account_link_requested")
        return {"status":"pending"}

    @app.post("/me/membership/checkout")
    def checkout(data: Checkout, request: Request, user=Depends(api.current_user)):
        api.require_role(user,"trainee")
        if not enabled():
            raise HTTPException(503,"Online payments are unavailable.")
        key, _, _, signing, origin = settings()
        api.throttle(request,"payment_checkout",str(user["id"]))
        with api.database() as db:
            db.execute("BEGIN IMMEDIATE")
            latest = db.execute("SELECT * FROM users WHERE id=? AND role='trainee'",(user["id"],)).fetchone()
            if not latest or latest["gym_id"] != user["gym_id"]:
                raise HTTPException(409,"Gym association changed. Refresh your account.")
            user = latest
            row = db.execute("""SELECT p.* FROM payments p LEFT JOIN payment_request_keys k ON k.payment_id=p.id
                WHERE p.user_id=? AND (k.request_key=? OR p.request_key=?) LIMIT 1""",
                             (user["id"],data.request_key,data.request_key)).fetchone()
            if row:
                if (row["plan_id"] != data.membership_id or row["amount_minor"] != data.expected_amount_minor
                    or json.loads(row["snapshot"])["duration_days"] != data.expected_duration_days):
                    raise HTTPException(409,"Request key already used for another plan.")
                pid = row["id"]
                create = False
                if row["state"] == "ready":
                    current = db.execute("SELECT * FROM memberships WHERE id=? AND gym_id=? AND active=1",
                                         (row["plan_id"],row["gym_id"])).fetchone()
                    if (not current or user["gym_id"] != row["gym_id"]
                        or any(current[k] != v for k,v in json.loads(row["snapshot"]).items())
                        or basis(db,user["id"],row["gym_id"]) != row["basis"]):
                        raise HTTPException(409,"Membership terms changed. Close the previous checkout first.")
            else:
                if not user["gym_id"]:
                    raise HTTPException(409,"Join a gym before paying.")
                if db.execute("SELECT 1 FROM payments WHERE user_id=? AND state='review' LIMIT 1",
                              (user["id"],)).fetchone():
                    raise HTTPException(409,"A previous payment needs review by your gym.")
                plan = db.execute("SELECT * FROM memberships WHERE id=? AND gym_id=? AND active=1",
                                  (data.membership_id,user["gym_id"])).fetchone()
                account = db.execute("SELECT * FROM gym_payment_accounts WHERE gym_id=? AND enabled=1", (user["gym_id"],)).fetchone()
                if not plan or not account:
                    raise HTTPException(409,"Plan or gym payment account unavailable.")
                amount = minor(plan["price"])
                if amount <= 0:
                    raise HTTPException(422,"Free plans do not require checkout.")
                if amount != data.expected_amount_minor or plan["duration_days"] != data.expected_duration_days:
                    raise HTTPException(409,"Plan terms changed. Refresh the membership options.")
                existing = db.execute("""SELECT * FROM payments WHERE user_id=?
                    AND state IN ('creating','unknown','ready','authorized')""", (user["id"],)).fetchone()
                if existing:
                    if existing["gym_id"] != user["gym_id"] or existing["plan_id"] != data.membership_id:
                        raise HTTPException(409,"A previous checkout is still unresolved.")
                    pid, create = existing["id"], False
                    if (existing["state"] == "ready" and
                        (basis(db,user["id"],user["gym_id"]) != existing["basis"] or
                         any(plan[k] != v for k,v in json.loads(existing["snapshot"]).items()))):
                        raise HTTPException(409,"Membership terms changed. Close the previous checkout first.")
                else:
                    snap = {k:plan[k] for k in ("name","price","duration_days","benefits")}
                    start,end = period(db,user["id"],user["gym_id"],user["membership_end"],plan["duration_days"])
                    receipt = "gm_" + secrets.token_hex(16)
                    now = int(time.time())
                    pid = db.execute("""INSERT INTO payments(user_id,gym_id,plan_id,request_key,receipt,account_id,
                        amount_minor,currency,snapshot,basis,state,created_at,updated_at,quote_start,quote_end)
                        VALUES (?,?,?,?,?,?,?,'INR',?,?,'creating',?,?,?,?)""",
                        (user["id"],user["gym_id"],plan["id"],data.request_key,receipt,account["account_id"],
                         amount,json.dumps(snap),basis(db,user["id"],user["gym_id"]),now,now,
                         start.isoformat(),end.isoformat())).lastrowid
                    create = True
                    audit(db,pid,user["id"],"checkout_created")
            db.execute("INSERT OR IGNORE INTO payment_request_keys VALUES (?,?,?)",
                       (user["id"],data.request_key,pid))
        if create:
            try:
                verify_route(account["account_id"],account["product_id"])
            except HTTPException:
                with api.database() as db:
                    db.execute("UPDATE payments SET state='failed',updated_at=? WHERE id=? AND state='creating'",
                               (int(time.time()),pid))
                raise
            try:
                # Route transfers are created with the order and executed after capture.
                order = gateway("POST","orders",json={"amount":amount,"currency":"INR","receipt":receipt,
                    "partial_payment":False,"transfers":[{"account":account["account_id"],"amount":amount,"currency":"INR"}]})
                if not re.fullmatch(r"order_[A-Za-z0-9]+", str(order.get("id",""))):
                    raise HTTPException(502,"Invalid provider response.")
                with api.database() as db:
                    db.execute("UPDATE payments SET order_id=?,state='ready',updated_at=? WHERE id=? AND state='creating'",
                               (order["id"],int(time.time()),pid))
            except HTTPException:
                with api.database() as db:
                    db.execute("UPDATE payments SET state='unknown',updated_at=? WHERE id=? AND state='creating'", (int(time.time()),pid))
                raise
        with api.database() as db:
            row = db.execute("SELECT * FROM payments WHERE id=?", (pid,)).fetchone()
            result = public_payment(row)
            if row["state"] == "ready" and row["order_id"]:
                token = checkout_token(pid,int(time.time())+1800,signing)
                result["checkout_url"] = origin + "/checkout/" + token
            return result

    @app.post("/me/payments/{pid}/abandon")
    def abandon(pid: int, request: Request, user=Depends(api.current_user)):
        api.require_role(user,"trainee")
        api.throttle(request,"payment_abandon",str(user["id"]))
        with api.database() as db:
            row = db.execute("SELECT * FROM payments WHERE id=? AND user_id=?",(pid,user["id"])).fetchone()
        if not row or row["state"] != "ready" or not row["order_id"]:
            raise HTTPException(409,"Checkout cannot be closed yet.")
        attempts = gateway("GET","orders/" + row["order_id"] + "/payments").get("items",[])
        for p in attempts:
            if p.get("status") in ("captured","authorized","refunded"):
                return apply_capture(api,row["order_id"],p["id"])
        with api.database() as db:
            db.execute("BEGIN IMMEDIATE")
            changed = db.execute("UPDATE payments SET state='abandoned',updated_at=? WHERE id=? AND state='ready'",
                                 (int(time.time()),pid)).rowcount
            if not changed:
                raise HTTPException(409,"Payment status changed. Refresh it first.")
            audit(db,pid,user["id"],"checkout_abandoned")
            return public_payment(db.execute("SELECT * FROM payments WHERE id=?",(pid,)).fetchone())

    @app.get("/checkout/{token}", response_class=HTMLResponse)
    def checkout_page(token: str):
        pid = parse_token(token)
        key, _, _, _, origin = settings()
        with api.database() as db:
            row = db.execute("SELECT p.*,g.name AS gym_name FROM payments p JOIN gyms g ON g.id=p.gym_id WHERE p.id=?", (pid,)).fetchone()
            if row:
                plan = db.execute("SELECT * FROM memberships WHERE id=? AND gym_id=? AND active=1",
                                  (row["plan_id"],row["gym_id"])).fetchone()
                account = db.execute("SELECT account_id FROM gym_payment_accounts WHERE gym_id=? AND enabled=1",
                                     (row["gym_id"],)).fetchone()
                if (not plan or not account or account["account_id"] != row["account_id"]
                    or basis(db,row["user_id"],row["gym_id"]) != row["basis"]
                    or any(plan[k] != v for k,v in json.loads(row["snapshot"]).items())
                    or not row["quote_start"] or row["quote_start"] < gym_today().isoformat()):
                    raise HTTPException(409,"Membership terms changed. Return to Gym Mate.")
        if not row or row["state"] != "ready" or not row["order_id"]:
            raise HTTPException(409,"Checkout is no longer available. Return to Gym Mate to check status.")
        config = json.dumps({"key":key,"amount":row["amount_minor"],"currency":row["currency"],
            "name":row["gym_name"],"order_id":row["order_id"]}).replace("<","\\u003c").replace(">","\\u003e").replace("&","\\u0026")
        nonce = secrets.token_urlsafe(24)
        page = f"""<!doctype html><html><head><meta name="referrer" content="no-referrer">
        <meta name="viewport" content="width=device-width,initial-scale=1"><title>Gym Mate checkout</title></head>
        <body><h1>Gym Mate checkout</h1><p>{html.escape(json.loads(row["snapshot"])["name"])} ·
        INR {row["amount_minor"]/100:.2f}</p><p>Access from {html.escape(row["quote_start"] or "")}
        until {html.escape(row["quote_end"] or "")} (end date exclusive).</p>
        <p>{html.escape(json.loads(row["snapshot"])["benefits"])}</p>
        <p>Complete payment securely with Razorpay. Return to Gym Mate to check status.</p>
        <button id="pay">Open Razorpay checkout</button><p id="message"></p>
        <script nonce="{nonce}" src="https://checkout.razorpay.com/v1/checkout.js"></script>
        <script nonce="{nonce}">const options={config};
        options.handler=async function(result){{
          document.getElementById('message').textContent='Confirming payment. Return to Gym Mate.';
          try {{await fetch('/checkout/{token}/verify',{{method:'POST',headers:{{'Content-Type':'application/json'}},body:JSON.stringify(result)}});}} catch(e) {{}}
        }};
        document.getElementById('pay').onclick=function(){{new Razorpay(options).open();}};
        </script></body></html>"""
        # Razorpay checkout loads bank/UPI resources in its own frames. Configure CSP at the proxy
        # with provider-required domains after real-device testing.
        return HTMLResponse(page,headers={"Referrer-Policy":"no-referrer","Cache-Control":"no-store",
            "X-Frame-Options":"DENY","Content-Security-Policy":
            f"default-src 'self'; script-src 'nonce-{nonce}' https://*.razorpay.com; style-src 'self' 'unsafe-inline' https:; frame-src https:; connect-src 'self' https:; img-src 'self' https: data:; font-src https: data:; frame-ancestors 'none'; base-uri 'none'; form-action 'self' https:"})

    class Verify(BaseModel):
        razorpay_payment_id: str = Field(max_length=80)
        razorpay_order_id: str = Field(max_length=80)
        razorpay_signature: str = Field(max_length=128)

    @app.post("/checkout/{token}/verify")
    def verify(token: str, data: Verify, request: Request):
        pid = parse_token(token)
        api.throttle(request,"checkout_verify")
        _, secret, *_ = settings()
        with api.database() as db:
            row = db.execute("SELECT * FROM payments WHERE id=?", (pid,)).fetchone()
        if not row or row["order_id"] != data.razorpay_order_id:
            raise HTTPException(404,"Order unavailable.")
        expected = signature(secret, (row["order_id"] + "|" + data.razorpay_payment_id).encode())
        if not re.fullmatch(r"[a-f0-9]{64}",data.razorpay_signature) or not hmac.compare_digest(expected,data.razorpay_signature):
            raise HTTPException(400,"Invalid payment signature.")
        return apply_capture(api,row["order_id"],data.razorpay_payment_id)

    @app.post("/webhooks/razorpay")
    async def webhook(request: Request):
        _, _, secret, *_ = settings()
        chunks = bytearray()
        async for chunk in request.stream():
            if len(chunks) + len(chunk) > 256_000:
                raise HTTPException(413,"Webhook too large.")
            chunks.extend(chunk)
        body = bytes(chunks)
        supplied = request.headers.get("x-razorpay-signature","")
        if not re.fullmatch(r"[a-f0-9]{64}",supplied) or not hmac.compare_digest(signature(secret,body),supplied):
            raise HTTPException(400,"Invalid webhook signature.")
        event_id = request.headers.get("x-razorpay-event-id","")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,120}",event_id):
            raise HTTPException(400,"Invalid event identifier.")
        try:
            payload = json.loads(body)
            kind = payload["event"]
        except (ValueError, KeyError, TypeError):
            raise HTTPException(400,"Invalid webhook.")
        with api.database() as db:
            if db.execute("SELECT 1 FROM payment_events WHERE event_id=?", (event_id,)).fetchone():
                return {"ok":True}
        if kind in ("payment.captured","payment.authorized","payment.refunded"):
            try:
                p = payload["payload"]["payment"]["entity"]
                with api.database() as db:
                    ours = db.execute("SELECT 1 FROM payments WHERE order_id=?",(p["order_id"],)).fetchone()
                if ours:
                    await run_in_threadpool(apply_capture,api,p["order_id"],p["id"])
            except (KeyError, TypeError):
                raise HTTPException(400,"Invalid payment event.")
        elif kind in ("refund.created","refund.processed","refund.failed"):
            try:
                refund = payload["payload"]["refund"]["entity"]
                payment_id = refund["payment_id"]
                with api.database() as db:
                    linked = db.execute("SELECT order_id FROM payments WHERE provider_payment_id=?",
                                        (payment_id,)).fetchone()
                if linked:
                    await run_in_threadpool(apply_capture,api,linked["order_id"],payment_id)
            except (KeyError, TypeError):
                raise HTTPException(400,"Invalid refund event.")
        with api.database() as db:
            db.execute("INSERT OR IGNORE INTO payment_events VALUES (?,?,?)", (event_id,kind,int(time.time())))
        return {"ok":True}

    @app.get("/me/payments")
    def my_payments(user=Depends(api.current_user)):
        api.require_role(user,"trainee")
        with api.database() as db:
            return [public_payment(r) for r in db.execute("SELECT * FROM payments WHERE user_id=? ORDER BY id DESC LIMIT 100", (user["id"],))]

    @app.get("/me/payments/{pid}")
    def payment_status(pid: int, user=Depends(api.current_user)):
        api.require_role(user,"trainee")
        with api.database() as db:
            row = db.execute("SELECT * FROM payments WHERE id=? AND user_id=?", (pid,user["id"])).fetchone()
            if not row:
                raise HTTPException(404,"Payment unavailable.")
            return public_payment(row)

    @app.get("/me/payments/{pid}/receipt")
    def receipt(pid: int, user=Depends(api.current_user)):
        api.require_role(user,"trainee")
        with api.database() as db:
            row = db.execute("""SELECT p.*,g.name AS gym_name FROM payments p JOIN gyms g ON g.id=p.gym_id
                WHERE p.id=? AND p.user_id=? AND p.enrollment_id IS NOT NULL""",(pid,user["id"])).fetchone()
            if not row:
                raise HTTPException(404,"Receipt unavailable.")
            return {"reference":row["provider_payment_id"],"gym":row["gym_name"],
                    "plan":json.loads(row["snapshot"])["name"],"amount_minor":row["amount_minor"],
                    "currency":row["currency"],"recorded_at":row["created_at"],"status":row["state"]}

    @app.get("/owner/payments")
    def owner_payments(user=Depends(api.current_user)):
        api.require_role(user,"owner")
        with api.database() as db:
            return [dict(public_payment(r),trainee_name=r["trainee_name"],reference=r["provider_payment_id"],
                         plan_name=json.loads(r["snapshot"])["name"],
                         transfers=[dict(t) for t in db.execute("""SELECT status,settlement_status,amount_minor
                             FROM payment_transfers WHERE payment_id=?""",(r["id"],))])
                for r in db.execute("""SELECT p.*,u.name AS trainee_name FROM payments p JOIN users u ON u.id=p.user_id
                    WHERE p.gym_id=? ORDER BY p.id DESC LIMIT 200""", (user["gym_id"],))]

    class ReviewRequest(BaseModel):
        reason: str = Field(min_length=5,max_length=500)
        code: str = Field(pattern=r"^[0-9]{6}$")

    @app.post("/owner/payments/{pid}/review")
    def request_review(pid: int, data: ReviewRequest, request: Request, user=Depends(api.current_user)):
        api.require_role(user,"owner")
        api.throttle(request,"payment_review",str(user["id"]))
        with api.database() as db:
            db.execute("BEGIN IMMEDIATE")
            from .mfa import check
            check(db,user["id"],data.code)
            row = db.execute("SELECT 1 FROM payments WHERE id=? AND gym_id=?", (pid,user["gym_id"])).fetchone()
            if not row:
                raise HTTPException(404,"Payment unavailable.")
            db.execute("""INSERT OR IGNORE INTO payment_review_requests(payment_id,actor_id,reason,created_at)
                VALUES (?,?,?,?)""", (pid,user["id"],data.reason,int(time.time())))
            audit(db,pid,user["id"],"review_requested")
        return {"status":"requested"}


def reconcile(api):
    """Recover orders and captures after interrupted requests. Run from the worker."""
    if not os.getenv("RAZORPAY_KEY_ID"):
        return
    with api.database() as db:
        now = int(time.time())
        rows = db.execute("""SELECT * FROM payments WHERE
            (state IN ('creating','unknown','ready','authorized','abandoned') AND checked_at<?)
            OR (state='applied' AND checked_at<?)
            ORDER BY checked_at LIMIT 25""",(now-60,now-3600)).fetchall()
    for row in rows:
        with api.database() as db:
            db.execute("UPDATE payments SET checked_at=? WHERE id=?",(int(time.time()),row["id"]))
        try:
            order_id = row["order_id"]
            if not order_id:
                orders = gateway("GET","orders",params={"receipt":row["receipt"]}).get("items",[])
                matches = [o for o in orders if o.get("receipt") == row["receipt"]
                           and o.get("amount") == row["amount_minor"] and o.get("currency") == row["currency"]]
                if len(matches) != 1:
                    continue  # Ambiguous creation needs operator review; never create blindly.
                order_id = matches[0]["id"]
                with api.database() as db:
                    db.execute("""UPDATE payments SET order_id=?,state='ready',updated_at=?
                        WHERE id=? AND order_id IS NULL""", (order_id,int(time.time()),row["id"]))
            payments = gateway("GET","orders/" + order_id + "/payments").get("items",[])
            if row["state"] == "authorized" and payments and all(p.get("status") == "failed" for p in payments):
                with api.database() as db:
                    db.execute("UPDATE payments SET state='ready' WHERE id=? AND state='authorized'",(row["id"],))
            for p in payments:
                if p.get("status") in ("captured","authorized","refunded"):
                    apply_capture(api,order_id,p["id"])
        except HTTPException:
            continue  # Retry on the next worker pass.


def membership_tick(db, api):
    """Activate scheduled periods and enqueue expiry notices once per period."""
    from .jobs import enqueue
    today = gym_today()
    day = today.isoformat()
    for row in db.execute("""SELECT e.* FROM membership_enrollments e JOIN users u
        ON u.id=e.user_id AND u.gym_id=e.gym_id WHERE e.status='scheduled'
        AND e.start_date<=? ORDER BY e.start_date,e.id""",(day,)).fetchall():
        if row["end_date"] > day:
            db.execute("""UPDATE users SET membership_id=?,membership_start=?,membership_end=? WHERE id=?""",
                       (row["membership_id"],row["start_date"],row["end_date"],row["user_id"]))
            db.execute("UPDATE membership_enrollments SET status='active' WHERE id=?",(row["id"],))
        else:
            db.execute("UPDATE membership_enrollments SET status='expired' WHERE id=?",(row["id"],))
    db.execute("UPDATE membership_enrollments SET status='expired' WHERE status='active' AND end_date<=?",(day,))
    rows = db.execute("""SELECT e.id,e.user_id,e.end_date,u.email,u.name FROM membership_enrollments e
        JOIN users u ON u.id=e.user_id AND u.gym_id=e.gym_id
        WHERE e.status IN ('active','expired') AND u.email_verified_at IS NOT NULL
        AND e.end_date BETWEEN ? AND ? AND NOT EXISTS (
          SELECT 1 FROM membership_enrollments n WHERE n.user_id=e.user_id AND n.gym_id=e.gym_id
          AND n.status IN ('active','scheduled') AND n.end_date>e.end_date)
        AND u.membership_id=e.membership_id""",
        ((today-timedelta(days=30)).isoformat(),(today+timedelta(days=7)).isoformat())).fetchall()
    for row in rows:
        kind = "expired" if row["end_date"] <= day else "expiring"
        key = f"membership:{row['id']}:{row['end_date']}:{kind}"
        if not db.execute("INSERT OR IGNORE INTO job_events(key) VALUES (?)",(key,)).rowcount:
            continue
        message = ("Your membership has expired. Renew or choose a new plan in Gym Mate."
                   if kind == "expired" else "Your membership expires within seven days.")
        api.notify(db,row["user_id"],"membership",message)
        enqueue(db,"email",{"email":row["email"],"subject":"Gym Mate membership " + kind,
                            "body":message},key + ":email")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Operator-assisted Route account linking")
    parser.add_argument("action",choices=["link","disable","resolve-empty","resolve-refund","close-review","list-review","list-links"])
    parser.add_argument("--gym-id",type=int,required=True)
    parser.add_argument("--account-id")
    parser.add_argument("--product-id")
    parser.add_argument("--confirm-gym-name")
    parser.add_argument("--expected-old-account-id")
    parser.add_argument("--payment-id",type=int)
    parser.add_argument("--confirm-no-order",action="store_true")
    parser.add_argument("--revoke-access",action="store_true",
                        help="Confirm revocation of the refunded membership period")
    parser.add_argument("--operator",help="Auditable operator identifier")
    args = parser.parse_args()
    if args.action not in ("list-review","list-links") and (not args.operator or not re.fullmatch(r"[A-Za-z0-9_-]{1,40}",args.operator)):
        parser.error("Supply a valid --operator identifier for changes.")
    from . import main as api
    database = api.database
    if args.action == "link":
        if not args.account_id or not re.fullmatch(r"acc_[A-Za-z0-9]+",args.account_id):
            parser.error("A valid provider linked account ID is required.")
        if not args.product_id or not re.fullmatch(r"acc_prd_[A-Za-z0-9]+",args.product_id):
            parser.error("A valid Route product ID is required.")
        account = gateway("GET","accounts/" + args.account_id,version="v2")
        product = gateway("GET",f"accounts/{args.account_id}/products/{args.product_id}",version="v2")
        if (account.get("id") != args.account_id or account.get("type") != "route"
            or account.get("status") != "created" or product.get("account_id") != args.account_id
            or product.get("product_name") != "route" or product.get("activation_status") != "activated"):
            parser.error("Route account and product must be activated.")
        with database() as db:
            db.execute("BEGIN IMMEDIATE")
            gym = db.execute("SELECT name FROM gyms WHERE id=? AND active=1",(args.gym_id,)).fetchone()
            if not gym or args.confirm_gym_name != gym["name"]:
                parser.error("Active gym not found.")
            old = db.execute("SELECT * FROM gym_payment_accounts WHERE gym_id=?",(args.gym_id,)).fetchone()
            if old and old["account_id"] != args.account_id:
                if old["enabled"] or args.expected_old_account_id != old["account_id"]:
                    parser.error("Disable the old account and supply its ID after verifying the change.")
                if db.execute("""SELECT 1 FROM payments WHERE gym_id=? AND state IN
                    ('creating','unknown','ready','authorized')""",(args.gym_id,)).fetchone():
                    parser.error("Resolve outstanding checkouts before changing the account.")
                db.execute("UPDATE gym_payment_accounts SET account_id=? WHERE gym_id=?",
                           (args.account_id,args.gym_id))
            db.execute("""INSERT INTO gym_payment_accounts(gym_id,account_id,enabled,verified_at,product_id) VALUES (?,?,1,?,?)
                ON CONFLICT(gym_id) DO UPDATE SET enabled=1,verified_at=excluded.verified_at,product_id=excluded.product_id""",
                (args.gym_id,args.account_id,int(time.time()),args.product_id))
            db.execute("UPDATE gym_account_link_requests SET status='completed' WHERE gym_id=? AND status='pending'",
                       (args.gym_id,))
            audit(db,None,None,f"operator_{args.operator}_linked_gym_{args.gym_id}")
            account_notice(db,api,args.gym_id,"Your gym payment account configuration was updated.")
    elif args.action == "disable":
        with database() as db:
            db.execute("UPDATE gym_payment_accounts SET enabled=0 WHERE gym_id=?",(args.gym_id,))
            audit(db,None,None,f"operator_{args.operator}_disabled_gym_{args.gym_id}")
            account_notice(db,api,args.gym_id,"Your gym payment account was disabled.")
    elif args.action == "resolve-empty":
        if not args.payment_id or not args.confirm_no_order:
            parser.error("Supply --payment-id and --confirm-no-order after provider review.")
        with database() as db:
            row = db.execute("SELECT * FROM payments WHERE id=? AND gym_id=?",
                             (args.payment_id,args.gym_id)).fetchone()
        if not row or row["state"] not in ("creating","unknown") or row["order_id"] or time.time()-row["created_at"] < 1800:
            parser.error("Only unresolved order creation older than 30 minutes can be closed.")
        orders = gateway("GET","orders",params={"receipt":row["receipt"]}).get("items",[])
        if orders:
            parser.error("Provider has an order. Let reconciliation recover it.")
        with database() as db:
            db.execute("BEGIN IMMEDIATE")
            changed = db.execute("""UPDATE payments SET state='failed',updated_at=?
                WHERE id=? AND order_id IS NULL AND state IN ('creating','unknown')""",
                (int(time.time()),row["id"])).rowcount
            if not changed:
                parser.error("Payment state changed.")
            audit(db,row["id"],None,f"operator_{args.operator}_closed_empty_order")
    elif args.action == "resolve-refund":
        if not args.payment_id:
            parser.error("Supply --payment-id after completing the refund with Razorpay.")
        with database() as db:
            row = db.execute("SELECT * FROM payments WHERE id=? AND gym_id=? AND state='review'",
                             (args.payment_id,args.gym_id)).fetchone()
        if not row or not row["provider_payment_id"]:
            parser.error("A payment under review is required.")
        if row["enrollment_id"] and not args.revoke_access:
            parser.error("Use --revoke-access after reviewing the membership consequences.")
        payment = gateway("GET","payments/" + row["provider_payment_id"])
        if (payment.get("order_id") != row["order_id"] or payment.get("status") != "refunded"
            or payment.get("amount_refunded") != row["amount_minor"]):
            parser.error("A full provider-confirmed refund is required.")
        with database() as db:
            db.execute("BEGIN IMMEDIATE")
            if row["enrollment_id"]:
                period = db.execute("SELECT * FROM membership_enrollments WHERE id=?",(row["enrollment_id"],)).fetchone()
                db.execute("UPDATE membership_enrollments SET status='ended',payment_status='refunded' WHERE id=?",
                           (row["enrollment_id"],))
                db.execute("""UPDATE users SET membership_id=NULL,membership_start=NULL,membership_end=NULL
                    WHERE id=? AND gym_id=? AND membership_id=? AND membership_start=?""",
                    (row["user_id"],row["gym_id"],period["membership_id"],period["start_date"]))
            db.execute("UPDATE payments SET state='refunded',updated_at=? WHERE id=? AND state='review'",
                       (int(time.time()),row["id"]))
            db.execute("UPDATE payment_review_requests SET status='closed' WHERE payment_id=?",(row["id"],))
            audit(db,row["id"],None,f"operator_{args.operator}_confirmed_refund")
    elif args.action == "close-review":
        if not args.payment_id:
            parser.error("Supply --payment-id after completing the review.")
        with database() as db:
            db.execute("BEGIN IMMEDIATE")
            changed = db.execute("""UPDATE payment_review_requests SET status='closed' WHERE payment_id=?
                AND status='open' AND payment_id IN (SELECT id FROM payments WHERE gym_id=?)""",
                (args.payment_id,args.gym_id)).rowcount
            if not changed:
                parser.error("Open review request unavailable.")
            audit(db,args.payment_id,None,f"operator_{args.operator}_closed_review_request")
    elif args.action == "list-links":
        with database() as db:
            for row in db.execute("""SELECT id,gym_id,owner_id FROM gym_account_link_requests
                WHERE gym_id=? AND status='pending'""",(args.gym_id,)):
                print(row["id"],row["gym_id"],row["owner_id"])
        raise SystemExit(0)
    else:
        with database() as db:
            rows = db.execute("""SELECT id,state,provider_payment_id FROM payments WHERE gym_id=?
                AND (state IN ('review','unknown','creating') OR id IN
                (SELECT payment_id FROM payment_review_requests WHERE status='open')) ORDER BY id""",
                (args.gym_id,)).fetchall()
            for row in rows:
                print(row["id"],row["state"],row["provider_payment_id"] or "-")
        return_code = 0
        raise SystemExit(return_code)
    print("Payment account configuration updated.")
