"""Encrypted SQLite outbox and single-host worker. Payloads never enter logs."""
import argparse
import json
import os
import time
from urllib.request import Request, urlopen

from cryptography.fernet import Fernet


def cipher():
    key = os.getenv("GYM_MATE_JOB_KEY")
    if not key:
        raise RuntimeError("GYM_MATE_JOB_KEY is required for background jobs")
    return Fernet(key.encode())


def enqueue(db, kind, payload, dedupe=None, delay=0):
    now = int(time.time())
    encrypted = cipher().encrypt(json.dumps(payload).encode())
    db.execute("""INSERT OR IGNORE INTO background_jobs(kind,payload,dedupe_key,available_at,created_at)
        VALUES (?,?,?,?,?)""", (kind, encrypted, dedupe, now + delay, now))


def push_request(path, payload):
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if os.getenv("EXPO_ACCESS_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["EXPO_ACCESS_TOKEN"]
    req = Request("https://exp.host/--/api/v2/push/" + path,
                  data=json.dumps(payload).encode(), headers=headers, method="POST")
    with urlopen(req, timeout=15) as response:
        return json.load(response)["data"]


def schedule(db):
    from .main import audit, password_hash, revoke_shares, archive_forms
    from .extended import deliver_direct
    now = int(time.time())
    # Alerts are idempotent per enrollment and appointment.
    for row in db.execute("""SELECT e.id,e.user_id,e.gym_id,e.end_date FROM membership_enrollments e
        JOIN users u ON u.id=e.user_id AND u.gym_id=e.gym_id WHERE e.status='active'
        AND e.end_date BETWEEN date('now') AND date('now','+7 days')""").fetchall():
        key = f"expiry:{row['id']}"
        if db.execute("INSERT OR IGNORE INTO job_events(key) VALUES (?)", (key,)).rowcount:
            from .main import notify
            notify(db, row["user_id"], "membership", "Your membership expires within seven days.")
    for row in db.execute("""SELECT * FROM appointments WHERE status='accepted'
        AND starts_at BETWEEN ? AND ?""", (now, now + 3600)).fetchall():
        key = f"appointment:{row['id']}:{row['starts_at']}"
        if db.execute("INSERT OR IGNORE INTO job_events(key) VALUES (?)", (key,)).rowcount:
            from .main import notify
            notify(db, row["trainee_id"], "appointment", "Your coaching appointment starts within an hour.")
    grace = max(1, int(os.getenv("GYM_MATE_DELETION_GRACE_DAYS", "7"))) * 86400
    for req in db.execute("""SELECT r.id AS request_id,u.* FROM account_requests r JOIN users u ON u.id=r.user_id
        WHERE r.kind='deletion' AND r.status='pending' AND r.created_at<=?""", (now-grace,)).fetchall():
        uid, gym = req["id"], req["gym_id"]
        if req["role"] == "owner":
            db.execute("UPDATE account_requests SET status='owner_review' WHERE id=?", (req["request_id"],))
            continue
        if gym:
            revoke_shares(db, uid, gym)
            archive_forms(db, uid, gym)
            if req["role"] == "trainer":
                for trainee in db.execute("SELECT id FROM users WHERE gym_id=? AND trainer_id=?", (gym, uid)).fetchall():
                    revoke_shares(db, trainee["id"], gym, uid)
                db.execute("UPDATE users SET trainer_id=NULL WHERE gym_id=? AND trainer_id=?", (gym, uid))
        db.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
        db.execute("DELETE FROM push_devices WHERE user_id=?", (uid,))
        db.execute("DELETE FROM workout_sessions WHERE trainee_id=?", (uid,))
        for table, column in [("progress","trainee_id"),("plans","trainee_id"),("assigned_plans","trainee_id"),
                              ("user_forms","user_id"),("user_form_archive","user_id"),("product_entries","user_id"),
                              ("gym_checkins","user_id"),("privacy_choices","user_id"),("customer_preferences","user_id")]:
            db.execute(f"DELETE FROM {table} WHERE {column}=?", (uid,))
        db.execute("DELETE FROM coaching_messages WHERE trainee_id=? OR trainer_id=?", (uid,uid))
        db.execute("DELETE FROM account_tokens WHERE email=?", (req["email"],))
        db.execute("UPDATE email_invites SET status='revoked' WHERE email=? AND status='pending'", (req["email"],))
        db.execute("UPDATE membership_offers SET status='revoked' WHERE user_id=? AND status='pending'", (uid,))
        db.execute("""UPDATE users SET name='Deleted account',email=?,password=?,email_verified_at=NULL,
            gym_id=NULL,trainer_id=NULL,details='',form_id=NULL,form_answers='{}',membership_id=NULL,
            membership_start=NULL,membership_end=NULL WHERE id=?""",
            (f"deleted-{uid}-{now}@deleted.invalid", password_hash(os.urandom(32).hex()), uid))
        db.execute("UPDATE account_requests SET status='completed' WHERE id=?", (req["request_id"],))
        audit(db, "account_anonymized", uid)


def process_one():
    from .main import database
    from .extended import deliver_direct
    now = int(time.time())
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("""SELECT * FROM background_jobs WHERE
            (status='pending' AND available_at<=?) OR (status='running' AND lease_until<=?)
            ORDER BY id LIMIT 1""", (now,now)).fetchone()
        if not row:
            return False
        db.execute("UPDATE background_jobs SET status='running',attempts=attempts+1,lease_until=? WHERE id=?",
                   (now+120,row["id"]))
    try:
        payload = json.loads(cipher().decrypt(row["payload"]))
        if row["kind"] == "email":
            deliver_direct(payload["email"], payload["subject"], payload["body"])
        elif row["kind"] == "push":
            with database() as db:
                enabled = db.execute("SELECT 1 FROM push_devices WHERE token=? AND enabled=1 AND user_id=?",
                                     (payload["token"],payload["user_id"])).fetchone()
            if enabled:
                result = push_request("send", {"to":payload["token"],"title":"Gym Mate",
                    "body":"You have a new update in Gym Mate.","data":{"kind":payload["kind"]}})
                if result.get("status") != "ok":
                    raise RuntimeError("push_rejected")
                with database() as db:
                    enqueue(db, "receipt", {"id":result["id"],"token":payload["token"]},
                            "receipt:"+result["id"], delay=900)
        elif row["kind"] == "receipt":
            result = push_request("getReceipts", {"ids":[payload["id"]]})
            receipt = result.get(payload["id"])
            if not receipt:
                raise RuntimeError("receipt_pending")
            if receipt.get("details", {}).get("error") == "DeviceNotRegistered":
                with database() as db:
                    db.execute("UPDATE push_devices SET enabled=0 WHERE token=?", (payload["token"],))
            elif receipt.get("status") != "ok":
                raise RuntimeError("receipt_failed")
        else:
            raise RuntimeError("unknown_kind")
    except Exception:
        attempts = row["attempts"] + 1
        with database() as db:
            db.execute("""UPDATE background_jobs SET status=?,available_at=?,lease_until=NULL,error_code='delivery_failed'
                WHERE id=?""", ("failed" if attempts >= 8 else "pending",
                int(time.time()) + min(3600, 15 * 2**attempts),row["id"]))
    else:
        with database() as db:
            # Remove encrypted secrets after successful delivery.
            db.execute("UPDATE background_jobs SET status='done',payload=?,finished_at=?,lease_until=NULL,error_code=NULL WHERE id=?",
                       (b"",int(time.time()),row["id"]))
    return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    cipher()
    from .main import app, lifespan, database
    # Bootstrap the same migrations as the API before processing.
    import asyncio
    async def init():
        async with lifespan(app):
            pass
    asyncio.run(init())
    with database() as db:
        db.execute("CREATE TABLE IF NOT EXISTS job_events (key TEXT PRIMARY KEY)")
    while True:
        with database() as db:
            db.execute("BEGIN IMMEDIATE")
            schedule(db)
        if args.once:
            while process_one():
                pass
            return
        if not process_one():
            time.sleep(5)


if __name__ == "__main__":
    main()
