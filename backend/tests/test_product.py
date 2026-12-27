from datetime import datetime, timedelta, timezone
import os
from unittest.mock import patch
import unittest

from cryptography.fernet import Fernet
import test_workflow


class ProductTest(unittest.TestCase):
    setUp = test_workflow.GymWorkflowTest.setUp
    enter_context_for_test = test_workflow.GymWorkflowTest.enter_context_for_test
    account = test_workflow.GymWorkflowTest.account
    gym_location = test_workflow.GymWorkflowTest.gym_location
    request = test_workflow.GymWorkflowTest.request

    def fixture(self):
        owner=self.request("POST","/gyms",201,name="Owner",gym_name="Gym",
                           **self.gym_location(),**self.account("owner@example.com"))["token"]
        trainer=self.request("POST","/members",201,owner,name="Trainer",role="trainer",**self.account("trainer@example.com"))
        person=self.request("POST","/members",201,owner,name="Trainee",role="trainee",
                            trainer_id=trainer["id"],**self.account("person@example.com"))
        staff=self.request("POST","/members",201,owner,name="Staff",role="receptionist",**self.account("staff@example.com"))
        tokens=[self.request("POST","/login",200,**self.account(email))["token"]
                for email in ("trainer@example.com","person@example.com","staff@example.com")]
        return owner,trainer,person,staff,*tokens

    def test_booking_staff_and_consent(self):
        owner,trainer,person,staff,coach,client,reception=self.fixture()
        start=datetime.now(timezone.utc)+timedelta(days=2)
        slot=self.request("POST","/trainer/availability",201,coach,starts_at=start.isoformat(),
                          ends_at=(start+timedelta(hours=1)).isoformat())
        self.request("POST","/trainer/availability",409,coach,starts_at=start.isoformat(),
                     ends_at=(start+timedelta(hours=1)).isoformat())
        booking=self.request("POST","/appointments",201,client,slot_id=slot["id"])
        self.request("POST","/appointments",409,client,slot_id=slot["id"])
        self.request("PUT","/appointments/"+str(booking["id"]),403,client,status="accepted")
        self.request("PUT","/appointments/"+str(booking["id"]),200,coach,status="accepted")
        self.request("GET","/staff/members",403,reception)
        self.request("PUT","/owner/staff/"+str(staff["id"])+"/permissions",200,owner,attendance=True,memberships=True)
        self.assertEqual(len(self.request("GET","/staff/members",200,reception)),1)
        self.request("GET","/members",403,reception)
        path="/trainees/"+str(person["id"])+"/coaching-entries/goals"
        self.request("GET",path,403,coach)
        self.request("PUT","/me/privacy",200,client,recipient_id=trainer["id"],category="goals",allowed=True)
        self.request("POST","/me/coaching-entry",201,client,kind="goals",title="Run",day=start.date().isoformat())
        self.assertEqual(len(self.request("GET",path,200,coach)),1)
        self.request("PUT","/me/privacy",200,client,recipient_id=trainer["id"],category="goals",allowed=False)
        self.request("GET",path,403,coach)
        self.request("POST","/owner/announcements",201,owner,title="Notice",body="Hours changed")
        self.assertEqual(len(self.request("GET","/announcements",200,client)),1)

    def test_workout_idempotency_and_revision(self):
        self.request("POST","/register",201,role="trainee",name="Person",**self.account("person@example.com"))
        token=self.request("POST","/login",200,**self.account("person@example.com"))["token"]
        data={"workout_date":"2026-12-25","client_id":"draft-1","exercises":[{"name":"Squat"}]}
        first=self.request("POST","/workout-sessions",201,token,**data)
        again=self.request("POST","/workout-sessions",201,token,**data)
        self.assertEqual(first["id"],again["id"])
        path="/workout-sessions/"+str(first["id"])
        updated=self.request("PUT",path,200,token,**data,revision=first["revision"])
        self.assertEqual(updated["revision"],first["revision"]+1)
        self.request("PUT",path,409,token,**data,revision=first["revision"])

    def test_encrypted_job_delivery_and_retry(self):
        from backend.jobs import enqueue, process_one
        from backend.main import database
        with patch.dict(os.environ,{"GYM_MATE_JOB_KEY":Fernet.generate_key().decode()}):
            with database() as db:
                enqueue(db,"email",{"email":"a@example.com","subject":"Verify","body":"secret-code"})
                self.assertNotIn(b"secret-code",db.execute("SELECT payload FROM background_jobs").fetchone()[0])
            with patch("backend.extended.deliver_direct",side_effect=RuntimeError("unavailable")):
                self.assertTrue(process_one())
            with database() as db:
                row=db.execute("SELECT * FROM background_jobs").fetchone()
                self.assertEqual(row["status"],"pending")
                db.execute("UPDATE background_jobs SET available_at=0")
            with patch("backend.extended.deliver_direct") as send:
                self.assertTrue(process_one())
                send.assert_called_once_with("a@example.com","Verify","secret-code")
            with database() as db:
                self.assertEqual(db.execute("SELECT payload FROM background_jobs").fetchone()[0],b"")

    def test_deletion_grace_period_and_owner_review(self):
        from backend.jobs import schedule
        from backend.main import database
        owner,trainer,person,staff,coach,client,reception=self.fixture()
        self.request("POST","/me/deletion-request",202,client,password="test-password")
        self.request("POST","/me/deletion-request",202,owner,password="test-password")
        with patch.dict(os.environ,{"GYM_MATE_JOB_KEY":Fernet.generate_key().decode(),"GYM_MATE_DELETION_GRACE_DAYS":"1"}):
            with database() as db:
                db.execute("UPDATE account_requests SET created_at=0")
                schedule(db)
                states=dict(db.execute("SELECT user_id,status FROM account_requests").fetchall())
                self.assertEqual(states[person["id"]],"completed")
                self.assertIn("owner_review",states.values())
        self.request("GET","/me",401,client)
        self.request("GET","/me",200,owner)

    def test_gym_photo_storage_and_access(self):
        import base64
        import io
        import tempfile
        from urllib.parse import urlparse
        from PIL import Image
        folder=self.enter_context_for_test(tempfile.TemporaryDirectory())
        self.enter_context_for_test(patch.dict(os.environ,{"GYM_MATE_STORAGE":"local","GYM_MATE_MEDIA_DIR":folder}))
        owner,trainer,person,staff,coach,client,reception=self.fixture()
        image=io.BytesIO()
        Image.new("RGB",(20,20),"blue").save(image,format="PNG")
        encoded=base64.b64encode(image.getvalue()).decode()
        self.request("POST","/owner/gym-images",403,coach,image=encoded)
        self.request("POST","/owner/gym-images",422,owner,image="invalid")
        url=self.request("POST","/owner/gym-images",201,owner,image=encoded)["url"]
        key=urlparse(url).path.rsplit("/",1)[-1]
        response=self.client.get("/media/"+key)
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.headers["content-type"],"image/jpeg")
        self.assertEqual(len(self.request("GET","/owner/gym-images",200,owner)),1)
        self.request("DELETE","/owner/gym-images/"+key,403,client)
        self.request("DELETE","/owner/gym-images/"+key,204,owner)
        self.assertEqual(self.client.get("/media/"+key).status_code,404)
