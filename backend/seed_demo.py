"""Add fictional Gym Mate demo data to a local SQLite database.

Run from the repository root:
    .venv/bin/python -m backend.seed_demo --database gym-mate.sqlite3
The reserved @gymmate-demo.example accounts use the password below.
Existing accounts are never overwritten. Run only against a development database.
"""
import argparse
import os
from datetime import date, timedelta
from pathlib import Path

from fastapi.testclient import TestClient

PASSWORD = "GymMateDemo!2026"
ACCOUNTS = {
    "owner": "owner@gymmate-demo.example",
    "trainer": "trainer@gymmate-demo.example",
    "trainee": "trainee@gymmate-demo.example",
    "trainee2": "trainee2@gymmate-demo.example",
    "onboarding": "onboarding@gymmate-demo.example",
    "applicant": "applicant@gymmate-demo.example",
    "independent_trainer": "independent-trainer@gymmate-demo.example",
    "second_owner": "second-owner@gymmate-demo.example",
    "second_trainer": "second-trainer@gymmate-demo.example",
    "second_trainee": "second-trainee@gymmate-demo.example",
    "departed": "departed@gymmate-demo.example",
}


def seed(simple=False):
    from .main import app, database

    # Refuse to overwrite or duplicate an existing/partially seeded namespace.
    with database() as db:
        has_users = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='users'").fetchone()
        emails = tuple(ACCOUNTS.values())
        placeholders = ",".join("?" for _ in emails)
        existing = {row["email"] for row in db.execute(
            f"SELECT email FROM users WHERE email IN ({placeholders})", emails)} if has_users else set()
    if existing:
        if set(ACCOUNTS.values()).issubset(existing):
            print("Demo accounts already exist. No changes made.")
            return
        raise SystemExit("Partial demo data exists. No changes made. Use a fresh development database or inspect the existing demo records.")

    from unittest.mock import patch
    mailbox = {}
    accounts = set()
    with patch("backend.extended.deliver", side_effect=lambda email, subject, body: mailbox.__setitem__(email, body.split()[-1])), TestClient(app) as client:
        def call(method, path, token=None, expected=200, **body):
            if method == "POST" and path in ("/gyms", "/register"):
                email = body["email"]
                role = "owner" if path == "/gyms" else body["role"]
                gym = {k: body[k] for k in ("gym_name","latitude","longitude","address","city","state","postal_code") if k in body}
                call("POST", "/auth/register/start", email=email, name=body["name"], role=role, gym=gym)
                result = call("POST", "/auth/register/complete", token=mailbox[email], password=body["password"])
                accounts.add(email)
                return result
            if method == "POST" and path == "/members":
                email = body["email"]
                invite = {k: body[k] for k in ("email","role","trainer_id","membership_id","form_ids") if k in body}
                call("POST", "/members/invite", token, expected=201, **invite)
                result = call("POST", "/auth/invitation/complete", token=mailbox[email],
                              name=body["name"], password=body["password"])
                accounts.add(email)
                return result["user"]
            headers = {"Authorization": "Bearer " + token} if token else {}
            if path in ("/auth/register/complete", "/auth/invitation/complete"):
                body["token"] = token
                headers = {}
            response = client.request(method, path, headers=headers, json=body or None)
            if response.status_code != expected:
                raise RuntimeError(f"{method} {path}: {response.status_code} {response.text}")
            return response.json() if response.content else None

        def credentials(key, name):
            return {"name": name, "email": ACCOUNTS[key], "password": PASSWORD}

        def login(key):
            return call("POST", "/login", email=ACCOUNTS[key], password=PASSWORD)["token"]

        location = dict(latitude=12.9716, longitude=77.5946, address="100 Demo Avenue, Bengaluru",
                        city="Bengaluru", state="Karnataka", postal_code="560001")
        owner_session = call("POST", "/gyms", expected=201, **credentials("owner", "Priya Demo"),
                             gym_name="Violet Gym Demo" if simple else "Violet Strength Studio", **location)
        owner = owner_session["token"]
        gym_id = owner_session["user"]["gym_id"]
        call("PUT", "/my-gym", owner, gym_name="Violet Gym Demo" if simple else "Violet Strength Studio", **location,
             contact="studio@gymmate-demo.example", facilities=["Weights", "Cardio", "Yoga"],
             images=[], active=True, discoverable=True)

        second_location = dict(location, latitude=12.978, longitude=77.603, address="200 Demo Avenue, Bengaluru")
        second = call("POST", "/gyms", expected=201, **credentials("second_owner", "Nikhil Demo"),
                      gym_name="Harbor Gym Demo" if simple else "Harbor Fitness Demo", **second_location)["token"]
        call("PUT", "/my-gym", second, gym_name="Harbor Gym Demo" if simple else "Harbor Fitness Demo", **second_location,
             facilities=["Weights", "Treadmills"], active=True, discoverable=True)

        forms = []
        for name, fields in [
            ("Training goals", [{"id": "goal", "label": "Training goal", "type": "choice",
                                 "options": ["Strength", "Endurance", "Mobility"], "required": True}]),
            ("Member intake", [{"id": "experience", "label": "Training experience", "type": "text", "required": True}]),
        ]:
            forms.append(call("POST", "/forms", owner, expected=201, name=name, role="trainee", fields=fields)["id"])
        trainer_form = call("POST", "/forms", owner, expected=201, name="Coach profile", role="trainer",
                            fields=[{"id": "specialty", "label": "Specialty", "type": "text", "required": True}])["id"]
        monthly = call("POST", "/memberships", owner, expected=201, name="Monthly Access",
                       duration_days=30, price=2500, description="Gym floor access", benefits="Weights and cardio")
        call("POST", "/memberships", owner, expected=201, name="Quarterly Coaching",
             duration_days=90, price=6500, description="Gym and coaching", benefits="Group classes")

        def member(key, name, role, token=owner, **extra):
            return call("POST", "/members", token, expected=201, **credentials(key, name), role=role, **extra)

        def complete_forms(token, answers):
            assigned = call("GET", "/me/forms", token)["forms"]
            for form in assigned:
                fields = {field["id"] for field in form["fields"]}
                call("PUT", f"/me/forms/{form['id']}", token,
                     answers={key: value for key, value in answers.items() if key in fields})

        trainer = member("trainer", "Riya Demo", "trainer", form_ids=[trainer_form])
        coach = login("trainer")
        complete_forms(coach, {"specialty": "Strength"})
        trainee = member("trainee", "Alex Demo", "trainee", trainer_id=trainer["id"],
                         membership_id=monthly["id"], form_ids=forms)
        client_token = login("trainee")
        complete_forms(client_token, {"goal": "Strength", "experience": "Intermediate"})
        trainee2 = member("trainee2", "Sam Demo", "trainee", trainer_id=trainer["id"],
                          membership_id=monthly["id"], form_ids=forms)
        complete_forms(login("trainee2"), {"goal": "Endurance", "experience": "Beginner"})
        member("onboarding", "Taylor Demo", "trainee", trainer_id=trainer["id"], form_ids=forms)
        other_coach = member("second_trainer", "Meera Demo", "trainer", token=second)
        member("second_trainee", "Jordan Demo", "trainee", token=second, trainer_id=other_coach["id"])
        member("departed", "Morgan Demo", "trainee")
        call("POST", "/me/leave-gym", login("departed"))

        call("POST", "/register", expected=201, **credentials("applicant", "Casey Demo"), role="trainee")
        call("POST", f"/gyms/{gym_id}/requests", login("applicant"), expected=201, membership_id=monthly["id"])
        call("POST", "/register", expected=201, **credentials("independent_trainer", "Avery Demo"), role="trainer")
        ad = call("POST", "/owner/ads", owner, expected=201, title="Strength Coach", published=True,
                  details={"gender": "any", "qualifications": "Fitness certification", "experience": "1 year",
                           "salary": "INR 30000 per month", "employment_type": "Full-time",
                           "description": "Coach small strength groups", "contact": "studio@gymmate-demo.example"})
        call("POST", f"/ads/{ad['id']}/apply", login("independent_trainer"), expected=201)

        schedule = {
            "Monday": {"rest_day": False, "workout": [
                {"exercise": "Bench press", "kind": "weighted", "sets": 3, "reps": 10, "weight": 40},
                {"exercise": "Push-ups", "kind": "bodyweight", "sets": 3, "reps": 12}],
                "diet": [{"meal": "Lunch", "foods": ["Rice", "Lentils", "Vegetables"], "quantity": "1 plate"}]},
            "Tuesday": {"rest_day": True, "workout": [], "diet": []},
            "Wednesday": {"rest_day": False, "workout": [
                {"exercise": "Goblet squat", "kind": "weighted", "sets": 3, "reps": 10, "weight": 20}],
                "diet": [{"meal": "Breakfast", "foods": ["Oats", "Banana"], "quantity": "1 bowl"}]},
        }
        template = call("POST", "/templates", coach, expected=201, name="Strength Foundations",
                        category="Strength", difficulty="Intermediate", tags=["Strength", "Demo"],
                        duration_days=7, schedule=schedule, instructions="Warm up before lifting.")
        for person in (trainee, trainee2):
            call("POST", f"/trainees/{person['id']}/assigned-plans", coach, expected=201,
                 template_id=template["id"], name=template["name"], schedule=schedule)
        today = date.today()
        for offset in range(7):
            day = (today - timedelta(days=offset)).isoformat()
            call("PUT", f"/trainees/{trainee['id']}/plans/{day}", coach,
                 workout="Bench press · 3 sets × 10 reps\nPush-ups · 3 sets × 12 reps",
                 diet="Breakfast: oats and banana\nLunch: rice, lentils and vegetables")
            if offset:
                call("PUT", f"/trainees/{trainee['id']}/plans/{day}/completion", client_token,
                     workout_done=True, diet_done=True)
            call("PUT", f"/trainees/{trainee['id']}/progress/{day}", client_token, expected=204,
                 weight_kg=72.5 + offset * 0.1, notes="Demo training check-in")
        for offset in (1, 3, 5, 8, 11, 15):
            day = (today - timedelta(days=offset)).isoformat()
            call("POST", "/workout-sessions", client_token, expected=201, workout_date=day,
                 status="completed", notes="Demo strength session", exercises=[
                     {"name": "Bench press", "exercise_type": "weighted", "sets": [
                         {"set_number": i + 1, "weight_kg": 42.5 - offset * 0.5,
                          "repetitions": 10, "completed": True} for i in range(3)]},
                     {"name": "Push-ups", "exercise_type": "bodyweight", "sets": [
                         {"set_number": 1, "repetitions": 12, "completed": True}]},
                     {"name": "Plank", "exercise_type": "duration", "sets": [
                         {"set_number": 1, "duration_seconds": 45, "completed": True}]}])
        print("Demo data created. All accounts use", PASSWORD)
        for role, email in ACCOUNTS.items():
            print(f"{role}: {email}")


def main():
    global ACCOUNTS, PASSWORD
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", required=True, help="Path to the local development SQLite database")
    parser.add_argument("--simple", action="store_true", help="Use @gym.exm and Gym12345Demo! for local demo accounts")
    args = parser.parse_args()
    if args.simple:
        ACCOUNTS = {key: email.split("@")[0] + "@gym.exm" for key, email in ACCOUNTS.items()}
        PASSWORD = "Gym12345Demo!"
    path = Path(args.database).expanduser().resolve()
    os.environ["GYM_MATE_DB"] = str(path)
    seed(simple=args.simple)


if __name__ == "__main__":
    main()
