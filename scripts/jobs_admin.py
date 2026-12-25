"""Inspect queue counts or retry a failed job without exposing its payload."""
import argparse
from backend.main import database

parser = argparse.ArgumentParser()
parser.add_argument("--retry", type=int)
args = parser.parse_args()
with database() as db:
    if args.retry is not None:
        changed = db.execute("""UPDATE background_jobs SET status='pending',attempts=0,
            available_at=0,lease_until=NULL,error_code=NULL WHERE id=? AND status='failed'""",
            (args.retry,)).rowcount
        if not changed:
            raise SystemExit("No failed job with that ID.")
        print("Job queued for retry.")
    else:
        for row in db.execute("SELECT status,COUNT(*) AS count FROM background_jobs GROUP BY status"):
            print(row["status"], row["count"])
        for row in db.execute("SELECT id,kind FROM background_jobs WHERE status='failed' ORDER BY id"):
            print("failed", row["id"], row["kind"])
        for row in db.execute("SELECT status,COUNT(*) AS count FROM account_requests GROUP BY status"):
            print("account requests", row["status"], row["count"])
