from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.main import app


class GymWorkflowTest(unittest.TestCase):
    def setUp(self):
        folder = self.enter_context_for_test(tempfile.TemporaryDirectory())
        self.enter_context_for_test(patch.dict("os.environ", {"GYM_MATE_DB": str(Path(folder) / "test.sqlite3")}))
        self.mail = {}
        self.enter_context_for_test(patch("backend.extended.deliver",
            side_effect=lambda email, subject, body: self.mail.__setitem__(email, body.split()[-1])))
        self.accounts = set()
        self.invites = set()
        self.client = self.enter_context_for_test(TestClient(app))

    def enter_context_for_test(self, manager):
        value = manager.__enter__()
        self.addCleanup(manager.__exit__, None, None, None)
        return value

    def account(self, email):
        return {"email": email, "password": "test-password"}

    def gym_location(self, city="Test city", latitude=12.9716, longitude=77.5946):
        return {"latitude": latitude, "longitude": longitude, "address": "1 Test Road",
                "city": city, "state": "Test state", "postal_code": "560001"}

    def request(self, method, path, expected, token=None, **body):
        # Fixture helpers exercise the email flows while keeping workflow tests concise.
        if method == "POST" and path in ("/gyms", "/register"):
            email = body["email"].lower()
            role = "owner" if path == "/gyms" else body["role"]
            gym = {k: body[k] for k in ("gym_name","latitude","longitude","address","city","state","postal_code") if k in body}
            self.request("POST", "/auth/register/start", 200, email=email, name=body["name"], role=role, gym=gym)
            result = self.request("POST", "/auth/register/complete", 200, token=self.mail[email],
                                  password=body["password"])
            self.accounts.add(email)
            return result
        if method == "POST" and path == "/members":
            email = body["email"].lower()
            invite_body = {k: body[k] for k in ("email","role","trainer_id","membership_id","form_ids") if k in body}
            response = self.request("POST", "/members/invite", expected, token, **invite_body)
            if expected != 201:
                return response
            self.invites.add(response["invitation_id"])
            if email in self.accounts:
                return response
            session = self.request("POST", "/auth/invitation/complete", 200,
                token=self.mail[email], password=body["password"], name=body["name"])
            self.accounts.add(email)
            return session["user"]
        if method == "POST" and path.startswith("/me/invitations/"):
            invite_id = int(path.rsplit("/", 1)[1])
            if invite_id in self.invites:
                path = f"/me/email-invites/{invite_id}"
        # Keyword token is also a JSON field for the public token endpoints.
        if path in ("/auth/register/complete", "/auth/invitation/complete"):
            body["token"] = token
            token = None
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        response = self.client.request(method, path, json=body or None, headers=headers)
        self.assertEqual(response.status_code, expected, response.text)
        if expected != 204:
            return response.json()

    def test_owner_trainer_and_trainee_workflow(self):
        owner = self.request("POST", "/gyms", 201, name="Owner", gym_name="Gym",
                             **self.gym_location(), **self.account("owner@example.com"))["token"]
        trainer_account = self.account("trainer@example.com")
        trainee_account = self.account("trainee@example.com")
        trainer = self.request("POST", "/members", 201, owner, name="Trainer", role="trainer",
                               **trainer_account)
        trainee = self.request("POST", "/members", 201, owner, name="Trainee", role="trainee",
                               trainer_id=trainer["id"], details="Build strength", **trainee_account)
        coach = self.request("POST", "/login", 200, **trainer_account)["token"]
        client = self.request("POST", "/login", 200, **trainee_account)["token"]
        self.assertEqual(self.request("GET", "/members", 200, coach), [trainee])
        for category in ("workouts", "progress"):
            self.request("PUT", "/me/privacy", 200, client, recipient_id=trainer["id"], category=category, allowed=True)
        path = '/trainees/' + str(trainee["id"])
        date = "/2026-12-05"
        plan = path + "/plans" + date
        self.assertIsNone(self.request("GET", plan, 200, client))
        self.request("PUT", plan, 200, coach, workout="Squats", diet="Lunch")
        self.assertEqual(self.request("GET", plan, 200, client)["workout"], "Squats")
        self.request("PUT", plan, 403, client, workout="Edited", diet="")
        self.request("PUT", plan + "/completion", 200, client, workout_done=True, diet_done=True)
        self.request("PUT", path + "/progress" + date, 204, client, weight_kg=72.5, notes="Felt strong")
        history = self.request("GET", path + "/history", 200, coach)
        self.assertTrue(history["plans"][0]["workout_done"])
        self.assertEqual(history["progress"][0]["weight_kg"], 72.5)
        edited = self.request("PUT", plan, 200, coach, workout="Lunges", diet="Lunch")
        self.assertFalse(edited["workout_done"])
        self.assertTrue(edited["diet_done"])
        self.request("POST", "/logout", 204, client)
        self.request("GET", plan, 401, client)

    def test_accounts_cannot_cross_gym_boundaries(self):
        first = self.request("POST", "/gyms", 201, name="First", gym_name="First gym",
                             **self.gym_location(), **self.account("first@example.com"))["token"]
        second = self.request("POST", "/gyms", 201, name="Second", gym_name="Second gym",
                              **self.gym_location("Far city", 40.7128, -74.006), **self.account("second@example.com"))["token"]
        trainer_account = self.account("trainer@example.com")
        trainer = self.request("POST", "/members", 201, first, name="Trainer", role="trainer",
                               **trainer_account)
        trainee_account = self.account("trainee@example.com")
        self.request("POST", "/members", 422, second, name="Trainee", role="trainee",
                     trainer_id=trainer["id"], **trainee_account)
        trainee = self.request("POST", "/members", 201, first, name="Trainee", role="trainee",
                               trainer_id=trainer["id"], **trainee_account)
        other_account = self.account("other@example.com")
        self.request("POST", "/members", 201, second, name="Other trainer", role="trainer",
                     **other_account)
        coach = self.request("POST", "/login", 200, **other_account)["token"]
        path = '/trainees/' + str(trainee["id"])
        self.request("GET", path + "/history", 404, coach)
        self.request("PUT", path + "/plans/2026-12-05", 404, coach, workout="Test", diet="")

    def test_independent_account_can_later_join_a_gym(self):
        account = self.account("independent@example.com")
        created = self.request("POST", "/register", 201, name="Independent Trainer",
                               role="trainer", **account)
        self.assertIsNone(created["user"]["gym_id"])
        owner = self.request("POST", "/gyms", 201, name="Owner", gym_name="Gym",
                             **self.gym_location(), **self.account("owner@example.com"))["token"]
        joined = self.request("POST", "/members", 201, owner, name="Independent Trainer",
                              role="trainer", **account)
        self.assertIsNone(self.request("GET", "/me/association", 200, created["token"])["gym"])
        self.request("POST", f"/me/invitations/{joined['invitation_id']}", 200, created["token"], accept=True)
        association = self.request("GET", "/me/association", 200, created["token"])
        self.assertIsNotNone(association["gym"]["id"])
        signed_in = self.request("POST", "/login", 200, **account)
        self.assertEqual(signed_in["user"]["id"], created["user"]["id"])

    def test_multiple_ordered_forms_gate_onboarding_until_complete(self):
        owner = self.request("POST", "/gyms", 201, name="Owner", gym_name="Gym",
                             **self.gym_location(), **self.account("owner@example.com"))["token"]
        form_ids = []
        for title in ("Basics", "Goals"):
            form = self.request("POST", "/forms", 201, owner, name=title, role="trainer",
                                fields=[{"id": "answer", "label": title, "type": "text", "required": True}])
            form_ids.append(form["id"])
        self.request("POST", "/members", 201, owner, name="Trainer", role="trainer",
                     form_ids=form_ids, **self.account("trainer@example.com"))
        token = self.request("POST", "/login", 200, **self.account("trainer@example.com"))["token"]
        forms = self.request("GET", "/me/forms", 200, token)
        self.assertEqual(forms["total"], 2)
        self.assertEqual(forms["forms"][0]["name"], "Basics")
        self.request("GET", "/members", 403, token)
        self.request("PUT", f"/me/forms/{form_ids[0]}", 200, token, answers={"answer": "Ready"})
        self.request("PUT", f"/me/forms/{form_ids[1]}", 200, token, answers={"answer": "Strength"})
        self.request("GET", "/members", 200, token)

        replacement = self.request("PUT", f"/forms/{form_ids[0]}", 200, owner, name="Basics revised",
                                   role="trainer", description="Version two", fields=[
                                       {"id": "answer", "label": "Updated", "type": "text", "required": True}])
        self.assertEqual(replacement["version"], 2)
        archived = {form["id"]: form["archived"] for form in self.request("GET", "/forms", 200, owner)}
        self.assertTrue(archived[form_ids[0]])
        self.assertFalse(archived[replacement["id"]])

    def test_location_discovery_jobs_and_membership_requests(self):
        owner = self.request("POST", "/gyms", 201, name="Owner", gym_name="Near Gym",
                             **self.gym_location(), **self.account("owner@example.com"))["token"]
        far_owner = self.request("POST", "/gyms", 201, name="Far Owner", gym_name="Far Gym",
                                 **self.gym_location("Far city", 40.7128, -74.006),
                                 **self.account("far-owner@example.com"))["token"]
        plan = self.request("POST", "/memberships", 201, owner, name="Monthly", duration_days=30,
                            price=50, description="Access", benefits="Classes")
        gym_profile = self.request("GET", "/my-gym", 200, owner)
        self.assertEqual(gym_profile["city"], "Test city")
        self.assertEqual(gym_profile["latitude"], 12.9716)

        trainer_account = self.account("near-trainer@example.com")
        trainer = self.request("POST", "/members", 201, owner, name="Trainer", role="trainer",
                               **trainer_account)
        trainer_token = self.request("POST", "/login", 200, **trainer_account)["token"]
        job = self.request("POST", "/owner/ads", 201, owner, title="Coach",
                           details={"gender": "any", "qualifications": "CPT", "experience": "2 years",
                                    "salary": "50k", "employment_type": "Full-time",
                                    "description": "Coach members", "contact": "jobs@example.test"},
                           published=True)
        nearby_jobs = self.request("GET", "/jobs/discover?latitude=12.9716&longitude=77.5946&radius_m=2000",
                                   200, trainer_token)
        self.assertEqual([item["id"] for item in nearby_jobs], [job["id"]])
        far_jobs = self.request("GET", "/jobs/discover?latitude=40.7128&longitude=-74.006&radius_m=2000",
                                200, trainer_token)
        self.assertEqual(far_jobs, [])

        trainee_account = self.account("near-trainee@example.com")
        trainee = self.request("POST", "/register", 201, name="Trainee", role="trainee",
                               **trainee_account)
        trainee_token = trainee["token"]
        gyms = self.request("GET", "/gyms/discover?latitude=12.9716&longitude=77.5946&radius_m=1000&max_price=60",
                            200, trainee_token)
        self.assertEqual(len(gyms), 1)
        self.assertEqual(gyms[0]["membership_plans"][0]["id"], plan["id"])
        self.request("POST", f"/gyms/{gyms[0]['id']}/requests", 201, trainee_token,
                     membership_id=plan["id"])
        requests = self.request("GET", "/owner/membership-requests", 200, owner)
        request_id = requests[0]["id"]
        self.request("PUT", f"/owner/membership-requests/{request_id}", 200, owner,
                     status="accepted", trainer_id=trainer["id"])
        self.request("PUT", f"/memberships/{plan['id']}", 200, owner, name="Monthly", duration_days=30,
                     price=75, description="Access", benefits="Classes", active=True)
        detail = self.request("GET", f"/members/{trainee['user']['id']}", 200, owner)
        self.assertEqual(detail["membership_history"][0]["price"], 50)

    def test_archived_forms_are_preserved_restorable_and_not_assignable(self):
        owner = self.request("POST", "/gyms", 201, name="Owner", gym_name="Gym",
                             **self.gym_location(), **self.account("owner@example.com"))["token"]
        form = self.request("POST", "/forms", 201, owner, name="Goals", role="trainee",
                            fields=[{"id":"goal","label":"Goal","type":"text"}])
        member = self.request("POST", "/members", 201, owner, name="Trainee", role="trainee",
                              form_ids=[form["id"]], **self.account("trainee@example.com"))
        self.request("DELETE", f"/forms/{form['id']}", 204, owner)
        visible = self.request("GET", "/forms", 200, owner)
        self.assertTrue(next(item for item in visible if item["id"] == form["id"])["archived"])
        self.request("POST", "/members", 422, owner, name="Another trainee", role="trainee",
                     form_ids=[form["id"]], **self.account("another@example.com"))
        trainee_token=self.request("POST", "/login", 200, **self.account("trainee@example.com"))["token"]
        assigned=self.request("GET", "/me/forms", 200, trainee_token)["forms"]
        self.assertEqual([item["id"] for item in assigned],[form["id"]])
        self.assertFalse(assigned[0]["submitted"])
        self.request("POST", f"/forms/{form['id']}/restore", 200, owner)
        self.request("POST", "/members", 201, owner, name="Another trainee", role="trainee",
                     form_ids=[form["id"]], **self.account("another@example.com"))

    def test_rejoining_another_gym_keeps_previous_form_assignments_private(self):
        first_owner=self.request("POST","/gyms",201,name="First owner",gym_name="First gym",
                                 **self.gym_location(),**self.account("first@example.com"))["token"]
        old_form=self.request("POST","/forms",201,first_owner,name="Old gym form",role="trainee",
                              fields=[{"id":"answer","label":"Answer","type":"text"}])
        account=self.account("returning@example.com")
        self.request("POST","/register",201,name="Returning trainee",role="trainee",**account)
        invitation=self.request("POST","/members",201,first_owner,name="Returning trainee",role="trainee",
                     form_ids=[old_form["id"]],**account)
        trainee_token=self.request("POST","/login",200,**account)["token"]
        self.request("POST",f"/me/invitations/{invitation['invitation_id']}",200,trainee_token,accept=True)
        self.request("POST","/me/leave-gym",200,trainee_token)
        self.assertEqual(self.request("GET","/me/forms",200,trainee_token)["forms"],[])
        second_owner=self.request("POST","/gyms",201,name="Second owner",gym_name="Second gym",
                                  **self.gym_location("Other city",13.0,77.6),**self.account("second@example.com"))["token"]
        new_form=self.request("POST","/forms",201,second_owner,name="New gym form",role="trainee",
                              fields=[{"id":"new","label":"New answer","type":"text"}])
        invitation=self.request("POST","/members",201,second_owner,name="Returning trainee",role="trainee",
                     form_ids=[new_form["id"]],**account)
        self.request("POST",f"/me/invitations/{invitation['invitation_id']}",200,trainee_token,accept=True)
        current=self.request("GET","/me/forms",200,trainee_token)["forms"]
        self.assertEqual([item["id"] for item in current],[new_form["id"]])
        owner_members=self.request("GET","/members",200,second_owner)
        self.assertEqual([item["id"] for item in owner_members[0]["forms"]],[new_form["id"]])

    def test_leaving_gym_notifies_owner_and_revokes_previous_trainer_access(self):
        owner = self.request("POST", "/gyms", 201, name="Owner", gym_name="Gym",
                             **self.gym_location(), **self.account("owner@example.com"))["token"]
        trainer_account = self.account("trainer@example.com")
        trainer = self.request("POST", "/members", 201, owner, name="Trainer", role="trainer",
                               **trainer_account)
        trainee_account = self.account("trainee@example.com")
        trainee = self.request("POST", "/members", 201, owner, name="Trainee", role="trainee",
                               trainer_id=trainer["id"], **trainee_account)
        trainer_token = self.request("POST", "/login", 200, **trainer_account)["token"]
        trainee_token = self.request("POST", "/login", 200, **trainee_account)["token"]
        path=f"/trainees/{trainee['id']}/plans/2026-12-10"
        self.request("PUT", path, 200, trainer_token, workout="Squats", diet="")
        self.request("POST", "/me/leave-gym", 200, trainer_token)
        self.request("GET", f"/trainees/{trainee['id']}/history", 404, trainer_token)
        notifications=self.request("GET", "/owner/notifications", 200, owner)
        self.assertEqual(notifications[0]["details"]["affected_trainees"][0]["id"],trainee["id"])
        self.request("POST", "/me/leave-gym", 200, trainee_token)
        self.request("GET", "/trainees/{}/history".format(trainee["id"]), 200, trainee_token)
        self.request("GET", f"/members/{trainee['id']}", 404, owner)

    def test_workout_sessions_support_per_set_values_and_role_boundaries(self):
        trainee_account=self.account("workout@example.com")
        trainee=self.request("POST","/register",201,name="Independent",role="trainee",**trainee_account)
        token=trainee["token"]
        session=self.request("POST","/workout-sessions",201,token,workout_date="2026-12-10",status="completed",exercises=[{
            "name":"Chest press","exercise_type":"weighted","sets":[
                {"set_number":1,"weight_kg":10,"repetitions":15,"completed":True},
                {"set_number":2,"weight_kg":20,"repetitions":15,"completed":True},
                {"set_number":3,"weight_kg":25,"repetitions":12,"completed":True}] }])
        self.assertEqual([row["weight_kg"] for row in session["exercises"][0]["sets"]],[10,20,25])
        analytics=self.request("GET","/workout-progress?trainee_id={}&exercise=Chest%20press".format(trainee["user"]["id"]),200,token)
        chest=analytics["exercises"][0]
        self.assertEqual(chest["max_weight_kg"],25)
        self.assertEqual(chest["total_volume"],10*15+20*15+25*12)
        other=self.request("POST","/register",201,name="Other",role="trainee",**self.account("other@example.com"))["token"]
        self.request("PUT",f"/workout-sessions/{session['id']}",404,other,workout_date="2026-12-10",status="draft")
        self.request("PUT",f"/workout-sessions/{session['id']}",200,token,workout_date="2026-12-10",status="draft")

    def test_job_discovery_does_not_depend_on_gym_directory_visibility(self):
        owner=self.request("POST","/gyms",201,name="Owner",gym_name="Hiring gym",
                           **self.gym_location(),**self.account("owner@example.com"))["token"]
        gym=self.request("GET","/my-gym",200,owner)
        self.request("PUT","/my-gym",200,owner,gym_name=gym["name"],latitude=gym["latitude"],longitude=gym["longitude"],
                     address=gym["address"],city=gym["city"],state=gym["state"],postal_code=gym["postal_code"],
                     contact="",facilities=[],images=[],active=True,discoverable=False)
        account=self.account("trainer@example.com")
        trainer=self.request("POST","/register",201,name="Trainer",role="trainer",**account)["token"]
        job=self.request("POST","/owner/ads",201,owner,title="Strength coach",published=True,details={
            "gender":"any","qualifications":"CPT","experience":"2 years","salary":"$50k",
            "employment_type":"Full-time","description":"Coach members","contact":"jobs@example.test"})
        nearby=self.request("GET","/jobs/discover?latitude=12.9716&longitude=77.5946&radius_m=2000",200,trainer)
        self.assertEqual([item["id"] for item in nearby],[job["id"]])
        self.request("PUT",f"/owner/ads/{job['id']}",200,owner,title=job["title"],details=job["details"],published=True,status="closed")
        closed=self.request("GET","/jobs/discover?latitude=12.9716&longitude=77.5946&radius_m=2000",200,trainer)
        self.assertEqual(closed,[])

    def test_invitation_requires_account_consent_and_cannot_be_replayed(self):
        owner=self.request("POST","/gyms",201,name="Owner",gym_name="Gym",
                           **self.gym_location(),**self.account("owner@example.com"))["token"]
        member=self.request("POST","/register",201,name="Trainee",role="trainee",
                            **self.account("trainee@example.com"))
        stranger=self.request("POST","/register",201,name="Other",role="trainee",
                              **self.account("other@example.com"))["token"]
        invitation=self.request("POST","/members",201,owner,name="Trainee",role="trainee",
                                email="trainee@example.com")["invitation_id"]
        self.assertEqual(self.request("GET","/members",200,owner),[])
        self.request("POST",f"/me/invitations/{invitation}",404,stranger,accept=True)
        self.request("POST",f"/me/invitations/{invitation}",200,member["token"],accept=True)
        self.request("POST",f"/me/invitations/{invitation}",404,member["token"],accept=True)
        self.assertEqual(len(self.request("GET","/members",200,owner)),1)

    def test_password_change_revokes_all_sessions(self):
        account=self.account("user@example.com")
        first=self.request("POST","/register",201,name="User",role="trainee",**account)["token"]
        second=self.request("POST","/login",200,**account)["token"]
        self.request("POST","/me/password",403,first,current_password="wrong-password",new_password="new-long-password")
        self.request("POST","/me/password",204,first,current_password=account["password"],new_password="new-long-password")
        self.request("GET","/me/association",401,first)
        self.request("GET","/me/association",401,second)
        self.request("POST","/login",401,**account)
        self.request("POST","/login",200,email=account["email"],password="new-long-password")

    def test_login_is_throttled(self):
        for _ in range(10):
            self.request("POST","/login",401,email="missing@example.com",password="wrong-password")
        self.request("POST","/login",429,email="missing@example.com",password="wrong-password")

    def test_job_offer_needs_acceptance_and_cannot_be_replayed(self):
        owner=self.request("POST","/gyms",201,name="Owner",gym_name="Gym",
                           **self.gym_location(),**self.account("owner@example.com"))["token"]
        trainer=self.request("POST","/register",201,name="Trainer",role="trainer",
                             **self.account("trainer@example.com"))["token"]
        ad=self.request("POST","/owner/ads",201,owner,title="Coach",published=True,details={
            "gender":"any","qualifications":"CPT","experience":"2 years","salary":"50k",
            "employment_type":"Full-time","description":"Coaching","contact":"jobs@example.test"})
        application=self.request("POST",f"/ads/{ad['id']}/apply",201,trainer)
        path=f"/owner/applications/{application['id']}"
        self.request("PUT",path,200,owner,status="accepted")
        self.assertIsNone(self.request("GET","/me/association",200,trainer)["gym"])
        self.request("PUT",path,409,owner,status="accepted")
        invite=self.request("GET","/me/invitations",200,trainer)[0]
        self.request("POST",f"/me/invitations/{invite['id']}",200,trainer,accept=True)
        self.assertIsNotNone(self.request("GET","/me/association",200,trainer)["gym"])

    def test_recovery_tokens_are_single_use_and_revoke_sessions(self):
        account = self.account("recover@example.com")
        session = self.request("POST", "/register", 201, name="Recover", role="trainee", **account)
        self.request("POST", "/auth/forgot-password", 200, email="missing@example.com")
        self.assertNotIn("missing@example.com", self.mail)
        self.request("POST", "/auth/forgot-password", 200, email=account["email"])
        code = self.mail[account["email"]]
        response = self.client.post("/auth/reset-password", json={"token": code, "password": "new-long-password"})
        self.assertEqual(response.status_code, 200, response.text)
        replay = self.client.post("/auth/reset-password", json={"token": code, "password": "another-long-password"})
        self.assertEqual(replay.status_code, 400)
        self.request("GET", "/me", 401, session["token"])
        self.request("POST", "/login", 200, email=account["email"], password="new-long-password")

    def test_registration_requires_mailbox_proof_and_legacy_routes_are_closed(self):
        response = self.client.post("/register", json={"name":"User","role":"trainee",**self.account("x@example.com")})
        self.assertEqual(response.status_code, 410)
        self.request("POST", "/auth/register/start", 200, name="User", role="trainee", email="x@example.com")
        code = self.mail["x@example.com"]
        self.request("POST", "/login", 401, **self.account("x@example.com"))
        response = self.client.post("/auth/register/complete", json={"token": code, "password": "a-long-password"})
        self.assertEqual(response.status_code, 200, response.text)
        replay = self.client.post("/auth/register/complete", json={"token": code, "password": "another-long-password"})
        self.assertEqual(replay.status_code, 400)

    def test_privacy_grants_can_be_revoked_and_do_not_expose_old_gym_workouts(self):
        owner = self.request("POST", "/gyms", 201, name="Owner", gym_name="Gym",
                             **self.gym_location(), **self.account("owner@example.com"))["token"]
        coach = self.request("POST", "/members", 201, owner, name="Coach", role="trainer", **self.account("coach@example.com"))
        person = self.request("POST", "/members", 201, owner, name="Trainee", role="trainee",
                              trainer_id=coach["id"], **self.account("person@example.com"))
        trainer = self.request("POST", "/login", 200, **self.account("coach@example.com"))["token"]
        trainee = self.request("POST", "/login", 200, **self.account("person@example.com"))["token"]
        self.request("POST", "/workout-sessions", 201, trainee, workout_date="2026-12-10", status="draft", exercises=[])
        path = "/workout-sessions?trainee_id=" + str(person["id"])
        self.request("GET", path, 403, trainer)
        self.request("PUT", "/me/privacy", 200, trainee, recipient_id=coach["id"], category="workouts", allowed=True)
        self.assertEqual(len(self.request("GET", path, 200, trainer)), 1)
        self.request("PUT", "/me/privacy", 200, trainee, recipient_id=coach["id"], category="workouts", allowed=False)
        self.request("GET", path, 403, trainer)
        self.request("PUT", "/me/privacy", 404, trainee, recipient_id=99999, category="workouts", allowed=True)
        self.request("GET", "/me/data-export", 200, trainee)

    def test_historical_workouts_require_separate_consent_after_gym_change(self):
        first = self.request("POST", "/gyms", 201, name="Owner A", gym_name="Gym A",
                             **self.gym_location(), **self.account("a@example.com"))["token"]
        coach_a = self.request("POST", "/members", 201, first, name="Coach A", role="trainer", **self.account("ca@example.com"))
        person = self.request("POST", "/members", 201, first, name="Person", role="trainee",
                              trainer_id=coach_a["id"], **self.account("person@example.com"))
        trainee = self.request("POST", "/login", 200, **self.account("person@example.com"))["token"]
        self.request("POST", "/workout-sessions", 201, trainee, workout_date="2026-12-10", status="draft")
        self.request("POST", "/me/leave-gym", 200, trainee)
        second = self.request("POST", "/gyms", 201, name="Owner B", gym_name="Gym B",
                              **self.gym_location(), **self.account("b@example.com"))["token"]
        coach_b = self.request("POST", "/members", 201, second, name="Coach B", role="trainer", **self.account("cb@example.com"))
        invite = self.request("POST", "/members", 201, second, name="Person", role="trainee",
                              trainer_id=coach_b["id"], **self.account("person@example.com"))
        self.request("POST", f"/me/invitations/{invite['invitation_id']}", 200, trainee, accept=True)
        trainer = self.request("POST", "/login", 200, **self.account("cb@example.com"))["token"]
        self.request("PUT", "/me/privacy", 200, trainee, recipient_id=coach_b["id"], category="workouts", allowed=True)
        path = f"/workout-sessions?trainee_id={person['id']}"
        self.assertEqual(self.request("GET", path, 200, trainer), [])
        self.request("PUT", "/me/privacy", 200, trainee, recipient_id=coach_b["id"], category="past_workouts", allowed=True)
        self.assertEqual(len(self.request("GET", path, 200, trainer)), 1)

    def test_membership_offer_requires_acceptance_and_rejects_changed_terms(self):
        owner = self.request("POST", "/gyms", 201, name="Owner", gym_name="Gym",
                             **self.gym_location(), **self.account("owner@example.com"))["token"]
        person = self.request("POST", "/members", 201, owner, name="Person", role="trainee", **self.account("person@example.com"))
        trainee = self.request("POST", "/login", 200, **self.account("person@example.com"))["token"]
        plan = self.request("POST", "/memberships", 201, owner, name="Monthly", duration_days=30, price=50)
        offer_path = f"/owner/members/{person['id']}/membership-offer"
        offer = self.request("POST", offer_path, 201, owner, membership_id=plan["id"])
        self.assertEqual(self.request("GET", "/me/membership", 200, trainee), [])
        self.request("PUT", f"/memberships/{plan['id']}", 200, owner, name="Monthly", duration_days=30, price=60)
        self.request("POST", f"/me/membership-offers/{offer['id']}", 409, trainee, accept=True)
        offer = self.request("POST", offer_path, 201, owner, membership_id=plan["id"])
        self.request("POST", f"/me/membership-offers/{offer['id']}", 200, trainee, accept=True)
        self.request("POST", f"/me/membership-offers/{offer['id']}", 404, trainee, accept=True)
        self.assertEqual(self.request("GET", "/me/membership", 200, trainee)[0]["price"], 60)
        self.request("POST", "/me/membership/cancel", 200, trainee)
