"""Payment security tests using a temporary SQLite database and a fake gateway."""
import asyncio
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from cryptography.fernet import Fernet
from fastapi import HTTPException
from starlette.requests import Request

from backend import main as api, payments as pay, mfa


def endpoint(path, method):
    return next(r for r in api.app.routes if getattr(r, "path", None) == path
                and method in getattr(r, "methods", set()))


class PaymentSecurityTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        env = patch.dict(os.environ, {
            "GYM_MATE_DB": str(Path(folder.name) / "test.sqlite3"),
            "GYM_MATE_ENV": "test", "GYM_MATE_PAYMENTS_ENABLED": "1",
            "GYM_MATE_PUBLIC_URL": "https://example.test",
            "RAZORPAY_KEY_ID": "rzp_test_example", "RAZORPAY_KEY_SECRET": "test-secret",
            "RAZORPAY_WEBHOOK_SECRET": "webhook-secret", "GYM_MATE_CHECKOUT_SECRET": "a" * 40,
            "GYM_MATE_MFA_KEY": Fernet.generate_key().decode(),
            "GYM_MATE_JOB_KEY": Fernet.generate_key().decode(),
        })
        env.start()
        self.addCleanup(env.stop)
        async def initialize():
            async with api.lifespan(api.app):
                pass
        asyncio.run(initialize())
        with api.database() as db:
            db.execute("INSERT INTO gyms(id,name) VALUES (1,'Gym A'),(2,'Gym B')")
            db.execute("""INSERT INTO users(id,gym_id,role,name,email,password,email_verified_at)
                VALUES (1,1,'trainee','A','a@example.test','unused',1),
                (2,2,'owner','B','b@example.test','unused',1),
                (3,1,'owner','C','c@example.test','unused',1)""")
            db.execute("""INSERT INTO memberships(id,gym_id,name,duration_days,price)
                VALUES (1,1,'Monthly',30,2000),(2,2,'Other',30,1000)""")
            db.execute("""INSERT INTO gym_payment_accounts(gym_id,account_id,enabled,verified_at,product_id)
                VALUES (1,'acc_GymA',1,1,'acc_prd_A')""")
        self.user = {"id":1,"gym_id":1,"role":"trainee"}
        self.calls = []
        self.status = "captured"
        self.recipient = "acc_GymA"
        self.amount = 200000

    def gateway(self, method, path, **kwargs):
        self.calls.append((method,path))
        if path == "accounts/acc_GymA":
            return {"id":"acc_GymA","type":"route","status":"created"}
        if path == "accounts/acc_GymA/products/acc_prd_A":
            return {"account_id":"acc_GymA","product_name":"route","activation_status":"activated"}
        if method == "POST" and path == "orders":
            self.assertEqual(kwargs["json"]["transfers"][0]["account"], "acc_GymA")
            return {"id":"order_ABC"}
        if path == "payments/pay_ABC":
            return {"id":"pay_ABC","order_id":"order_ABC","amount":self.amount,
                    "currency":"INR","status":self.status}
        if path == "payments/pay_ABC/transfers":
            return {"items":[{"id":"trf_ABC","recipient":self.recipient,"amount":200000,
                              "currency":"INR","status":"processed","settlement_status":"pending"}]}
        raise AssertionError(path)

    def checkout(self, plan=1, key="request_key_1234567890", user=None):
        route = endpoint("/me/membership/checkout","POST")
        model = route.body_field.type_
        return route.endpoint(model(membership_id=plan,request_key=key,
                                    expected_amount_minor=200000,expected_duration_days=30),None,user or self.user)

    def test_checkout_idempotency_and_capture(self):
        with patch.object(pay,"gateway",side_effect=self.gateway), patch.object(api,"throttle"):
            first = self.checkout()
            second = self.checkout(key="another_request_123456789")
            self.assertEqual(first["id"],second["id"])
            self.assertEqual(self.calls.count(("POST","orders")),1)
            result = pay.apply_capture(api,"order_ABC","pay_ABC")
            self.assertEqual(result["state"],"applied")
            self.assertEqual(pay.apply_capture(api,"order_ABC","pay_ABC")["enrollment_id"],result["enrollment_id"])
            self.assertEqual(self.checkout(key="another_request_123456789")["id"],first["id"])
        with api.database() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM membership_enrollments").fetchone()[0],1)

    def test_wrong_gym_amount_and_recipient(self):
        with patch.object(pay,"gateway",side_effect=self.gateway), patch.object(api,"throttle"):
            with self.assertRaises(HTTPException):
                self.checkout(plan=2)
            self.checkout()
            self.amount = 1
            with self.assertRaises(HTTPException):
                pay.apply_capture(api,"order_ABC","pay_ABC")
            self.amount = 200000
            self.recipient = "acc_GymB"
            self.assertEqual(pay.apply_capture(api,"order_ABC","pay_ABC")["state"],"review")
        with api.database() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM membership_enrollments").fetchone()[0],0)

    def test_authorized_does_not_grant_access_and_changed_terms_review(self):
        with patch.object(pay,"gateway",side_effect=self.gateway), patch.object(api,"throttle"):
            self.checkout()
            self.status = "authorized"
            self.assertEqual(pay.apply_capture(api,"order_ABC","pay_ABC")["state"],"authorized")
            with api.database() as db:
                db.execute("UPDATE memberships SET price=2500 WHERE id=1")
            self.status = "captured"
            self.assertEqual(pay.apply_capture(api,"order_ABC","pay_ABC")["state"],"review")

    def test_signature_and_webhook_replay(self):
        self.assertEqual(pay.minor("12.34"),1234)
        with self.assertRaises(HTTPException):
            pay.minor("12.345")
        token = pay.checkout_token(1,int(time.time())+60,"a"*40)
        self.assertEqual(pay.parse_token(token),1)
        with self.assertRaises(HTTPException):
            pay.parse_token(token+"x")
        route = endpoint("/webhooks/razorpay","POST").endpoint
        body = json.dumps({"event":"payment.captured","payload":{"payment":{"entity":{
            "id":"pay_ABC","order_id":"order_ABC"}}}}).encode()
        def request(sig):
            async def receive():
                return {"type":"http.request","body":body,"more_body":False}
            return Request({"type":"http","method":"POST","path":"/webhooks/razorpay",
                "headers":[(b"x-razorpay-signature",sig.encode()),(b"x-razorpay-event-id",b"evt_1")]},receive)
        with self.assertRaises(HTTPException):
            asyncio.run(route(request("fake")))
        with patch.object(pay,"gateway",side_effect=self.gateway), patch.object(api,"throttle"):
            self.checkout()
        async def inline(function,*args):
            return function(*args)
        with patch.object(pay,"apply_capture") as capture, patch.object(pay,"run_in_threadpool",side_effect=inline):
            sig = pay.signature("webhook-secret",body)
            asyncio.run(route(request(sig)))
            asyncio.run(route(request(sig)))
            capture.assert_called_once()

    def test_concurrent_capture_applies_once(self):
        from concurrent.futures import ThreadPoolExecutor
        with patch.object(pay,"gateway",side_effect=self.gateway), patch.object(api,"throttle"):
            self.checkout()
            with ThreadPoolExecutor(max_workers=4) as pool:
                results = list(pool.map(lambda _:pay.apply_capture(api,"order_ABC","pay_ABC"),range(4)))
            self.assertEqual(len({r["enrollment_id"] for r in results}),1)
        with api.database() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM membership_enrollments").fetchone()[0],1)

    def test_late_capture_and_pending_order(self):
        with patch.object(pay,"gateway",side_effect=self.gateway), patch.object(api,"throttle"):
            first = self.checkout()
            route = endpoint("/me/payments/{pid}/abandon","POST")
            self.status = "failed"
            # An unsuccessful provider attempt can be closed after checking the order.
            original = self.gateway
            def gateway(method,path,**kwargs):
                if path == "orders/order_ABC/payments":
                    return {"items":[{"id":"pay_ABC","status":"failed"}]}
                return original(method,path,**kwargs)
            with patch.object(pay,"gateway",side_effect=gateway):
                self.assertEqual(route.endpoint(first["id"],None,self.user)["state"],"abandoned")
            self.status = "captured"
            self.assertEqual(pay.apply_capture(api,"order_ABC","pay_ABC")["state"],"review")
            with self.assertRaises(HTTPException):
                self.checkout(key="new_request_12345678900")

    def test_plan_change_is_scheduled_after_existing_period(self):
        from datetime import timedelta
        today = pay.gym_today()
        end = today + timedelta(days=10)
        with api.database() as db:
            db.execute("UPDATE users SET membership_id=1,membership_start=?,membership_end=? WHERE id=1",
                       ((today-timedelta(days=20)).isoformat(),end.isoformat()))
            db.execute("""INSERT INTO membership_enrollments(user_id,gym_id,membership_id,plan_name,
                duration_days,price,start_date,end_date) VALUES (1,1,1,'Monthly',30,2000,?,?)""",
                ((today-timedelta(days=20)).isoformat(),end.isoformat()))
        with patch.object(pay,"gateway",side_effect=self.gateway), patch.object(api,"throttle"):
            self.checkout()
            result = pay.apply_capture(api,"order_ABC","pay_ABC")
            with api.database() as db:
                period = db.execute("SELECT * FROM membership_enrollments WHERE id=?",
                                    (result["enrollment_id"],)).fetchone()
                self.assertEqual(period["status"],"scheduled")
                self.assertEqual(period["start_date"],end.isoformat())
                self.assertEqual(period["end_date"],(end+timedelta(days=30)).isoformat())
                with patch.object(pay,"gym_today",return_value=end):
                    pay.membership_tick(db,api)
                self.assertEqual(db.execute("SELECT status FROM membership_enrollments WHERE id=?",
                                            (period["id"],)).fetchone()[0],"active")

    def test_checkout_rejects_changed_quote(self):
        route = endpoint("/me/membership/checkout","POST")
        model = route.body_field.type_
        with patch.object(api,"throttle"), patch.object(pay,"gateway",side_effect=self.gateway):
            with self.assertRaises(HTTPException):
                route.endpoint(model(membership_id=1,request_key="request_key_1234567890",
                    expected_amount_minor=100,expected_duration_days=30),None,self.user)
        self.assertEqual(self.calls,[])

    def test_owner_mfa_and_expiry_deduplication(self):
        secret = "JBSWY3DPEHPK3PXP"
        step = int(time.time()) // 30
        with api.database() as db:
            db.execute("INSERT INTO owner_mfa VALUES (?,?, -1,1)",(3,mfa.cipher().encrypt(secret.encode())))
            code = mfa.code_at(secret,step)
            mfa.check(db,3,code)
            with self.assertRaises(HTTPException):
                mfa.check(db,3,code)
            db.execute("UPDATE users SET membership_id=1,membership_start='2020-01-01',membership_end=? WHERE id=1",
                       (pay.gym_today().isoformat(),))
            db.execute("""INSERT INTO membership_enrollments(user_id,gym_id,membership_id,plan_name,duration_days,
                price,start_date,end_date) VALUES (1,1,1,'Monthly',30,2000,'2020-01-01',?)""",(pay.gym_today().isoformat(),))
            pay.membership_tick(db,api)
            pay.membership_tick(db,api)
            self.assertEqual(db.execute("SELECT count(*) FROM customer_alerts WHERE user_id=1").fetchone()[0],1)
            self.assertEqual(db.execute("SELECT count(*) FROM background_jobs WHERE kind='email'").fetchone()[0],1)

    def test_http_authorization_and_mfa_login(self):
        import httpx
        secret = "JBSWY3DPEHPK3PXP"
        with api.database() as db:
            db.execute("UPDATE users SET password=? WHERE id=3",(api.password_hash("owner-password"),))
            db.execute("INSERT INTO owner_mfa VALUES (?,?, -1,1)",(3,mfa.cipher().encrypt(secret.encode())))
            trainee = db.execute("SELECT * FROM users WHERE id=1").fetchone()
            token = api.issue_session(db,trainee)["token"]
        async def inline(function,*args,**kwargs):
            return function(*args,**kwargs)
        async def exercise():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.app),base_url="https://test") as client:
                self.assertEqual((await client.get("/owner/payments")).status_code,401)
                self.assertEqual((await client.get("/owner/payments",headers={"Authorization":"Bearer "+token})).status_code,403)
                login = await client.post("/login",json={"email":"c@example.test","password":"owner-password"})
                self.assertEqual(login.status_code,200)
                self.assertTrue(login.json()["mfa_required"])
                self.assertNotIn("token",login.json())
                result = await client.post("/auth/mfa/login",json={"challenge":login.json()["challenge"],
                    "code":mfa.code_at(secret,int(time.time())//30)})
                self.assertEqual(result.status_code,200)
                headers = {"Authorization":"Bearer "+result.json()["token"]}
                self.assertEqual((await client.get("/owner/payments",headers=headers)).status_code,200)
                replay = await client.post("/auth/mfa/login",json={"challenge":login.json()["challenge"],
                    "code":mfa.code_at(secret,int(time.time())//30)})
                self.assertEqual(replay.status_code,401)
        # This environment may not support AnyIO thread wakeups used by TestClient.
        # Execute sync handlers inline for the ASGI authorization checks.
        with patch("fastapi.routing.run_in_threadpool",side_effect=inline), \
             patch("fastapi.dependencies.utils.run_in_threadpool",side_effect=inline):
            asyncio.run(exercise())


if __name__ == "__main__":
    unittest.main()
