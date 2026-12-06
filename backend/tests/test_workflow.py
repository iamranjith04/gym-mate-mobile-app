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
        self.client = self.enter_context_for_test(TestClient(app))

    def enter_context_for_test(self, manager):
        value = manager.__enter__()
        self.addCleanup(manager.__exit__, None, None, None)
        return value

    def account(self, email):
        return {"email": email, "password": "test-password"}

    def request(self, method, path, expected, token=None, **body):
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        response = self.client.request(method, path, json=body or None, headers=headers)
        self.assertEqual(response.status_code, expected, response.text)
        if expected != 204:
            return response.json()

    def test_owner_trainer_and_trainee_workflow(self):
        owner = self.request("POST", "/gyms", 201, name="Owner", gym_name="Gym",
                             **self.account("owner@example.com"))["token"]
        trainer_account = self.account("trainer@example.com")
        trainee_account = self.account("trainee@example.com")
        trainer = self.request("POST", "/members", 201, owner, name="Trainer", role="trainer",
                               **trainer_account)
        trainee = self.request("POST", "/members", 201, owner, name="Trainee", role="trainee",
                               trainer_id=trainer["id"], details="Build strength", **trainee_account)
        coach = self.request("POST", "/login", 200, **trainer_account)["token"]
        client = self.request("POST", "/login", 200, **trainee_account)["token"]
        self.assertEqual(self.request("GET", "/members", 200, coach), [trainee])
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
                             **self.account("first@example.com"))["token"]
        second = self.request("POST", "/gyms", 201, name="Second", gym_name="Second gym",
                              **self.account("second@example.com"))["token"]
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
                             **self.account("owner@example.com"))["token"]
        joined = self.request("POST", "/members", 201, owner, name="Independent Trainer",
                              role="trainer", **account)
        self.assertEqual(joined["id"], created["user"]["id"])
        self.assertIsNotNone(joined["gym_id"])
        signed_in = self.request("POST", "/login", 200, **account)
        self.assertEqual(signed_in["user"]["id"], joined["id"])

    def test_multiple_ordered_forms_gate_onboarding_until_complete(self):
        owner = self.request("POST", "/gyms", 201, name="Owner", gym_name="Gym",
                             **self.account("owner@example.com"))["token"]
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
