"""Incremental migrations for product tables. Legacy bootstrap remains in main."""
import time

MIGRATIONS = [
    (1, [
        """CREATE TABLE background_jobs (
            id INTEGER PRIMARY KEY, kind TEXT NOT NULL, payload BLOB NOT NULL,
            dedupe_key TEXT UNIQUE, status TEXT NOT NULL DEFAULT 'pending',
            attempts INTEGER NOT NULL DEFAULT 0, available_at INTEGER NOT NULL,
            lease_until INTEGER, created_at INTEGER NOT NULL, finished_at INTEGER,
            error_code TEXT)""",
        "CREATE INDEX idx_jobs_ready ON background_jobs(status,available_at,lease_until)",
        """CREATE TABLE push_devices (
            user_id INTEGER NOT NULL REFERENCES users, token TEXT NOT NULL UNIQUE,
            enabled INTEGER NOT NULL DEFAULT 1, updated_at INTEGER NOT NULL,
            PRIMARY KEY(user_id,token))""",
        """CREATE TABLE appointments (
            id INTEGER PRIMARY KEY, gym_id INTEGER NOT NULL REFERENCES gyms,
            trainer_id INTEGER NOT NULL REFERENCES users, trainee_id INTEGER NOT NULL REFERENCES users,
            starts_at INTEGER NOT NULL, ends_at INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
            created_at INTEGER NOT NULL, updated_at INTEGER NOT NULL)""",
        "CREATE INDEX idx_appointments_trainer ON appointments(trainer_id,starts_at,ends_at,status)",
        """CREATE TABLE availability (
            id INTEGER PRIMARY KEY, trainer_id INTEGER NOT NULL REFERENCES users,
            gym_id INTEGER NOT NULL REFERENCES gyms, starts_at INTEGER NOT NULL, ends_at INTEGER NOT NULL,
            UNIQUE(trainer_id,starts_at,ends_at))""",
        """CREATE TABLE announcements (
            id INTEGER PRIMARY KEY, gym_id INTEGER NOT NULL REFERENCES gyms,
            author_id INTEGER NOT NULL REFERENCES users, title TEXT NOT NULL, body TEXT NOT NULL,
            created_at INTEGER NOT NULL, archived INTEGER NOT NULL DEFAULT 0)""",
        """CREATE TABLE membership_freezes (
            id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users, gym_id INTEGER NOT NULL REFERENCES gyms,
            starts_on TEXT NOT NULL, ends_on TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
            created_at INTEGER NOT NULL)""",
        """CREATE TABLE product_entries (
            id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users, gym_id INTEGER,
            kind TEXT NOT NULL, data TEXT NOT NULL, created_at INTEGER NOT NULL)""",
        """CREATE TABLE staff_permissions (
            user_id INTEGER PRIMARY KEY REFERENCES users, attendance INTEGER NOT NULL DEFAULT 1,
            memberships INTEGER NOT NULL DEFAULT 0)""",
        """CREATE TABLE workload_limits (
            trainer_id INTEGER PRIMARY KEY REFERENCES users, max_trainees INTEGER NOT NULL)""",
        """CREATE TABLE workout_idempotency (
            user_id INTEGER NOT NULL REFERENCES users, client_id TEXT NOT NULL, session_id INTEGER NOT NULL,
            PRIMARY KEY(user_id,client_id))""",
    ]),
    (2, [
        "ALTER TABLE workout_sessions ADD COLUMN revision INTEGER NOT NULL DEFAULT 1",
        "CREATE TABLE IF NOT EXISTS job_events (key TEXT PRIMARY KEY)",
    ]),
    (3, [
        """CREATE TABLE gym_media (
            key TEXT PRIMARY KEY, gym_id INTEGER NOT NULL REFERENCES gyms, created_at INTEGER NOT NULL)""",
    ]),
]


def migrate(db):
    db.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, applied_at INTEGER NOT NULL)")
    db.commit()
    for version, statements in MIGRATIONS:
        db.execute("BEGIN IMMEDIATE")
        try:
            if not db.execute("SELECT 1 FROM schema_migrations WHERE version=?", (version,)).fetchone():
                for statement in statements:
                    db.execute(statement)
                db.execute("INSERT INTO schema_migrations VALUES (?,?)", (version, int(time.time())))
            db.commit()
        except Exception:
            db.rollback()
            raise
