"""Scheduling, staff operations and consent-aware coaching tools."""
import json
import os
import time
from datetime import date, datetime, timedelta, timezone
from typing import Literal

from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel, Field, field_validator


def install(app, api):
    class Slot(BaseModel):
        starts_at: datetime
        ends_at: datetime

        @field_validator("starts_at", "ends_at")
        @classmethod
        def aware(cls, value):
            if value.tzinfo is None:
                raise ValueError("Include a timezone offset")
            return value

    def bounds(data):
        start, end = int(data.starts_at.timestamp()), int(data.ends_at.timestamp())
        if start <= int(time.time()) or end <= start or end-start > 4*3600:
            raise HTTPException(422, "Choose a future interval of at most four hours.")
        return start, end

    def require_staff(user, permission):
        if user["role"] == "owner":
            return
        if user["role"] != "receptionist" or not user["gym_id"]:
            raise HTTPException(403, "Staff access unavailable.")
        with api.database() as db:
            row = db.execute("SELECT * FROM staff_permissions WHERE user_id=?", (user["id"],)).fetchone()
            if (not row and permission != "attendance") or (row and not row[permission]):
                raise HTTPException(403, "This staff permission is disabled.")

    class StaffPermissions(BaseModel):
        attendance: bool = True
        memberships: bool = False

    @app.put("/owner/staff/{staff_id}/permissions")
    def staff_permissions(staff_id: int, data: StaffPermissions, user=Depends(api.current_user)):
        api.require_role(user, "owner")
        with api.database() as db:
            if not db.execute("SELECT 1 FROM users WHERE id=? AND gym_id=? AND role='receptionist'",
                              (staff_id,user["gym_id"])).fetchone():
                raise HTTPException(404, "Staff member unavailable.")
            db.execute("""INSERT INTO staff_permissions VALUES (?,?,?) ON CONFLICT(user_id)
                DO UPDATE SET attendance=excluded.attendance,memberships=excluded.memberships""",
                (staff_id,int(data.attendance),int(data.memberships)))
        return data

    @app.get("/owner/staff/{staff_id}/permissions")
    def get_staff_permissions(staff_id: int, user=Depends(api.current_user)):
        api.require_role(user, "owner")
        with api.database() as db:
            if not db.execute("SELECT 1 FROM users WHERE id=? AND gym_id=? AND role='receptionist'",
                              (staff_id,user["gym_id"])).fetchone():
                raise HTTPException(404, "Staff member unavailable.")
            row=db.execute("SELECT attendance,memberships FROM staff_permissions WHERE user_id=?", (staff_id,)).fetchone()
            return dict(row) if row else {"attendance":True,"memberships":False}

    @app.get("/staff/permissions")
    def my_staff_permissions(user=Depends(api.current_user)):
        api.require_role(user, "receptionist")
        with api.database() as db:
            row=db.execute("SELECT attendance,memberships FROM staff_permissions WHERE user_id=?", (user["id"],)).fetchone()
            return dict(row) if row else {"attendance":True,"memberships":False}

    @app.get("/staff/attendance")
    def attendance(day: date, user=Depends(api.current_user)):
        require_staff(user, "attendance")
        with api.database() as db:
            return [dict(r) for r in db.execute("""SELECT c.user_id,u.name,c.day FROM gym_checkins c
                JOIN users u ON u.id=c.user_id WHERE c.gym_id=? AND c.day=? ORDER BY u.name""",
                (user["gym_id"],day.isoformat()))]

    @app.get("/staff/members")
    def staff_members(search: str = "", user=Depends(api.current_user)):
        require_staff(user, "memberships")
        with api.database() as db:
            return [dict(r) for r in db.execute("""SELECT u.id,u.name,u.member_code,u.membership_end,
                m.name AS membership FROM users u LEFT JOIN memberships m ON m.id=u.membership_id
                WHERE u.gym_id=? AND u.role='trainee' AND (u.name LIKE ? OR u.member_code LIKE ?)
                ORDER BY u.name LIMIT 100""", (user["gym_id"],"%"+search+"%","%"+search+"%"))]

    class Limit(BaseModel):
        max_trainees: int = Field(ge=1, le=1000)

    @app.put("/owner/trainers/{trainer_id}/capacity")
    def capacity(trainer_id: int, data: Limit, user=Depends(api.current_user)):
        api.require_role(user, "owner")
        with api.database() as db:
            if not db.execute("SELECT 1 FROM users WHERE id=? AND gym_id=? AND role='trainer'",
                              (trainer_id,user["gym_id"])).fetchone():
                raise HTTPException(404, "Trainer unavailable.")
            db.execute("""INSERT INTO workload_limits VALUES (?,?) ON CONFLICT(trainer_id)
                DO UPDATE SET max_trainees=excluded.max_trainees""", (trainer_id,data.max_trainees))
        return data

    @app.get("/owner/trainers/capacity")
    def capacities(user=Depends(api.current_user)):
        api.require_role(user, "owner")
        with api.database() as db:
            return [dict(r) for r in db.execute("""SELECT u.id,u.name,l.max_trainees,
                COUNT(c.id) AS assigned FROM users u LEFT JOIN workload_limits l ON l.trainer_id=u.id
                LEFT JOIN users c ON c.trainer_id=u.id AND c.gym_id=u.gym_id AND c.role='trainee'
                WHERE u.gym_id=? AND u.role='trainer' GROUP BY u.id ORDER BY u.name""", (user["gym_id"],))]

    @app.post("/trainer/availability", status_code=201)
    def add_availability(data: Slot, user=Depends(api.current_user)):
        api.require_role(user, "trainer")
        start,end=bounds(data)
        if not user["gym_id"]:
            raise HTTPException(409, "Join a gym first.")
        with api.database() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("""SELECT 1 FROM availability WHERE trainer_id=? AND starts_at<? AND ends_at>?""",
                          (user["id"],end,start)).fetchone():
                raise HTTPException(409, "Availability overlaps an existing slot.")
            key=db.execute("INSERT INTO availability(trainer_id,gym_id,starts_at,ends_at) VALUES (?,?,?,?)",
                           (user["id"],user["gym_id"],start,end)).lastrowid
        return {"id":key}

    @app.get("/availability")
    def availability(user=Depends(api.current_user)):
        if user["role"] not in ("trainer","trainee") or not user["gym_id"]:
            raise HTTPException(403, "Availability unavailable.")
        with api.database() as db:
            return [dict(r) for r in db.execute("""SELECT a.*,u.name AS trainer_name FROM availability a
                JOIN users u ON u.id=a.trainer_id AND u.gym_id=a.gym_id WHERE a.gym_id=? AND a.starts_at>?
                AND (?='trainee' OR a.trainer_id=?) ORDER BY a.starts_at LIMIT 300""",
                (user["gym_id"],int(time.time()),user["role"],user["id"]))]

    @app.delete("/trainer/availability/{slot_id}", status_code=204)
    def remove_availability(slot_id: int, user=Depends(api.current_user)):
        api.require_role(user, "trainer")
        with api.database() as db:
            db.execute("BEGIN IMMEDIATE")
            row=db.execute("SELECT * FROM availability WHERE id=? AND trainer_id=? AND gym_id=?",
                           (slot_id,user["id"],user["gym_id"])).fetchone()
            if not row:
                raise HTTPException(404, "Slot unavailable.")
            if db.execute("""SELECT 1 FROM appointments WHERE trainer_id=? AND starts_at<? AND ends_at>?
                AND status IN ('pending','accepted')""",(user["id"],row["ends_at"],row["starts_at"])).fetchone():
                raise HTTPException(409, "Cancel bookings before removing this slot.")
            db.execute("DELETE FROM availability WHERE id=?", (slot_id,))

    class Booking(BaseModel):
        slot_id: int
        replaces_id: int | None = None

    def book(db, user, slot_id, replaces=None):
        slot=db.execute("""SELECT a.* FROM availability a JOIN users t ON t.id=a.trainer_id
            WHERE a.id=? AND a.gym_id=? AND t.gym_id=a.gym_id AND t.role='trainer' AND a.starts_at>?""",
            (slot_id,user["gym_id"],int(time.time()))).fetchone()
        if not slot:
            raise HTTPException(404, "Slot unavailable.")
        if replaces:
            old=db.execute("""SELECT * FROM appointments WHERE id=? AND trainee_id=? AND gym_id=?
                AND status IN ('pending','accepted')""",(replaces,user["id"],user["gym_id"])).fetchone()
            if not old:
                raise HTTPException(404, "Appointment unavailable.")
        if db.execute("""SELECT 1 FROM appointments WHERE status IN ('pending','accepted')
            AND starts_at<? AND ends_at>? AND (trainer_id=? OR trainee_id=?) AND id<>?""",
            (slot["ends_at"],slot["starts_at"],slot["trainer_id"],user["id"],replaces or 0)).fetchone():
            raise HTTPException(409, "This time is already booked.")
        if replaces:
            db.execute("UPDATE appointments SET status='cancelled',updated_at=? WHERE id=?", (int(time.time()),replaces))
        key=db.execute("""INSERT INTO appointments(gym_id,trainer_id,trainee_id,starts_at,ends_at,created_at,updated_at)
            VALUES (?,?,?,?,?,?,?)""",(user["gym_id"],slot["trainer_id"],user["id"],slot["starts_at"],
            slot["ends_at"],int(time.time()),int(time.time()))).lastrowid
        api.notify(db,slot["trainer_id"],"appointment","A trainee requested a coaching appointment.")
        return {"id":key,"status":"pending"}

    @app.post("/appointments", status_code=201)
    def request_booking(data: Booking, user=Depends(api.current_user)):
        api.require_role(user, "trainee")
        if not user["gym_id"]:
            raise HTTPException(409, "Join a gym first.")
        with api.database() as db:
            db.execute("BEGIN IMMEDIATE")
            return book(db,user,data.slot_id,data.replaces_id)

    @app.get("/appointments")
    def list_bookings(user=Depends(api.current_user)):
        if user["role"] not in ("trainer","trainee"):
            raise HTTPException(403, "Appointments unavailable.")
        column="trainer_id" if user["role"]=="trainer" else "trainee_id"
        with api.database() as db:
            return [dict(r) for r in db.execute(f"""SELECT a.*,t.name AS trainer_name,u.name AS trainee_name
                FROM appointments a JOIN users t ON t.id=a.trainer_id JOIN users u ON u.id=a.trainee_id
                WHERE a.gym_id=? AND a.{column}=? ORDER BY a.starts_at DESC LIMIT 200""",
                (user["gym_id"],user["id"]))]

    class BookingDecision(BaseModel):
        status: Literal["accepted","rejected","cancelled"]

    @app.put("/appointments/{appointment_id}")
    def decide_booking(appointment_id: int, data: BookingDecision, user=Depends(api.current_user)):
        with api.database() as db:
            db.execute("BEGIN IMMEDIATE")
            row=db.execute("SELECT * FROM appointments WHERE id=? AND gym_id=?", (appointment_id,user["gym_id"])).fetchone()
            if not row or user["role"] not in ("trainer","trainee") or user["id"] not in (row["trainer_id"],row["trainee_id"]):
                raise HTTPException(404, "Appointment unavailable.")
            if row["status"] not in ("pending","accepted") or row["starts_at"]<=int(time.time()):
                raise HTTPException(409, "Appointment can no longer be changed.")
            if data.status != "cancelled" and (user["id"]!=row["trainer_id"] or row["status"]!="pending"):
                raise HTTPException(403, "Only the trainer can decide a request.")
            db.execute("UPDATE appointments SET status=?,updated_at=? WHERE id=?", (data.status,int(time.time()),appointment_id))
            other=row["trainee_id"] if user["id"]==row["trainer_id"] else row["trainer_id"]
            api.notify(db,other,"appointment","A coaching appointment was updated.")
        return {"status":data.status}

    class Announcement(BaseModel):
        title: str = Field(min_length=1,max_length=120)
        body: str = Field(min_length=1,max_length=4000)

    @app.post("/owner/announcements", status_code=201)
    def publish(data: Announcement, user=Depends(api.current_user)):
        api.require_role(user,"owner")
        with api.database() as db:
            key=db.execute("INSERT INTO announcements(gym_id,author_id,title,body,created_at) VALUES (?,?,?,?,?)",
                (user["gym_id"],user["id"],data.title.strip(),data.body.strip(),int(time.time()))).lastrowid
            for member in db.execute("SELECT id FROM users WHERE gym_id=? AND id<>?",(user["gym_id"],user["id"])):
                api.notify(db,member["id"],"announcement","Your gym published an announcement.")
        return {"id":key}

    @app.get("/announcements")
    def announcements(user=Depends(api.current_user)):
        with api.database() as db:
            return [dict(r) for r in db.execute("""SELECT * FROM announcements WHERE gym_id=? AND archived=0
                ORDER BY id DESC LIMIT 100""",(user["gym_id"],))]

    @app.delete("/owner/announcements/{announcement_id}", status_code=204)
    def archive_announcement(announcement_id: int, user=Depends(api.current_user)):
        api.require_role(user,"owner")
        with api.database() as db:
            if not db.execute("UPDATE announcements SET archived=1 WHERE id=? AND gym_id=?",
                              (announcement_id,user["gym_id"])).rowcount:
                raise HTTPException(404,"Announcement unavailable.")

    class Entry(BaseModel):
        kind: Literal["goals","nutrition","assessments"]
        title: str = Field(min_length=1,max_length=120)
        notes: str = Field(default="",max_length=2000)
        day: date
        target: float | None = Field(default=None,gt=0,le=100000)
        value: float | None = Field(default=None,ge=0,le=100000)
        unit: str = Field(default="",max_length=30)

    @app.post("/me/coaching-entry", status_code=201)
    def add_entry(data: Entry, user=Depends(api.current_user)):
        api.require_role(user,"trainee")
        if data.kind=="assessments":
            raise HTTPException(403, "Assessments are recorded by the authorized trainer.")
        with api.database() as db:
            key=db.execute("INSERT INTO product_entries(user_id,gym_id,kind,data,created_at) VALUES (?,?,?,?,?)",
                (user["id"],user["gym_id"],data.kind,data.model_dump_json(),int(time.time()))).lastrowid
        return {"id":key}

    @app.get("/me/coaching-entries")
    def own_entries(user=Depends(api.current_user)):
        api.require_role(user,"trainee")
        with api.database() as db:
            return [dict(r,data=json.loads(r["data"])) for r in db.execute(
                "SELECT id,kind,data,created_at FROM product_entries WHERE user_id=? ORDER BY id DESC",(user["id"],))]

    @app.delete("/me/coaching-entries/{entry_id}", status_code=204)
    def delete_entry(entry_id: int, user=Depends(api.current_user)):
        api.require_role(user,"trainee")
        with api.database() as db:
            if not db.execute("DELETE FROM product_entries WHERE id=? AND user_id=?", (entry_id,user["id"])).rowcount:
                raise HTTPException(404,"Entry unavailable.")

    @app.get("/trainees/{trainee_id}/coaching-entries/{kind}")
    def shared_entries(trainee_id: int, kind: Literal["goals","nutrition","assessments"], user=Depends(api.current_user)):
        api.require_role(user,"trainer")
        with api.database() as db:
            api.check_trainee(db,user,trainee_id)
            api.require_share(db,user,trainee_id,kind)
            return [dict(r,data=json.loads(r["data"])) for r in db.execute("""SELECT id,kind,data,created_at
                FROM product_entries WHERE user_id=? AND gym_id=? AND kind=? ORDER BY id DESC""",
                (trainee_id,user["gym_id"],kind))]

    @app.post("/trainees/{trainee_id}/assessments", status_code=201)
    def assessment(trainee_id: int, data: Entry, user=Depends(api.current_user)):
        api.require_role(user,"trainer")
        if data.kind!="assessments":
            raise HTTPException(422, "Assessment required.")
        with api.database() as db:
            api.check_trainee(db,user,trainee_id)
            api.require_share(db,user,trainee_id,"assessments")
            key=db.execute("INSERT INTO product_entries(user_id,gym_id,kind,data,created_at) VALUES (?,?,?,?,?)",
                (trainee_id,user["gym_id"],"assessments",data.model_dump_json(),int(time.time()))).lastrowid
            api.notify(db,trainee_id,"assessment","Your trainer recorded a coaching assessment.")
        return {"id":key}

    class Freeze(BaseModel):
        starts_on: date
        ends_on: date

    @app.post("/me/membership-freeze", status_code=201)
    def request_freeze(data: Freeze, user=Depends(api.current_user)):
        api.require_role(user,"trainee")
        if not user["gym_id"] or not user["membership_id"]:
            raise HTTPException(409,"An active membership is required.")
        if data.starts_on<date.today() or data.ends_on<data.starts_on or (data.ends_on-data.starts_on).days>90:
            raise HTTPException(422,"Choose a future period of at most 91 days.")
        with api.database() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("""SELECT 1 FROM membership_freezes WHERE user_id=? AND gym_id=?
                AND status IN ('pending','accepted') AND starts_on<=? AND ends_on>=?""",
                (user["id"],user["gym_id"],data.ends_on.isoformat(),data.starts_on.isoformat())).fetchone():
                raise HTTPException(409,"A freeze already overlaps this period.")
            key=db.execute("""INSERT INTO membership_freezes(user_id,gym_id,starts_on,ends_on,created_at)
                VALUES (?,?,?,?,?)""",(user["id"],user["gym_id"],data.starts_on.isoformat(),data.ends_on.isoformat(),int(time.time()))).lastrowid
        return {"id":key,"status":"pending"}

    @app.get("/membership-freezes")
    def freezes(user=Depends(api.current_user)):
        if user["role"] not in ("owner","trainee"):
            raise HTTPException(403,"Freezes unavailable.")
        col="gym_id" if user["role"]=="owner" else "user_id"
        with api.database() as db:
            return [dict(r) for r in db.execute(f"SELECT * FROM membership_freezes WHERE {col}=? ORDER BY id DESC",
                (user["gym_id"] if col=="gym_id" else user["id"],))]

    class FreezeDecision(BaseModel):
        accept: bool
        code: str = Field(default="",max_length=6)

    @app.put("/owner/membership-freezes/{freeze_id}")
    def decide_freeze(freeze_id: int, data: FreezeDecision, request: Request, user=Depends(api.current_user)):
        api.require_role(user,"owner")
        api.throttle(request,"freeze_decision",str(user["id"]))
        with api.database() as db:
            db.execute("BEGIN IMMEDIATE")
            row=db.execute("SELECT * FROM membership_freezes WHERE id=? AND gym_id=? AND status='pending'",
                           (freeze_id,user["gym_id"])).fetchone()
            if not row:
                raise HTTPException(404,"Freeze unavailable.")
            if data.accept:
                from .payments import enabled, gym_today
                protected = enabled() or db.execute("SELECT 1 FROM gym_payment_accounts WHERE gym_id=?",
                                                     (user["gym_id"],)).fetchone()
                if protected:
                    from .mfa import check
                    check(db,user["id"],data.code)
                member=db.execute("SELECT membership_id,membership_start,membership_end FROM users WHERE id=? AND gym_id=? AND membership_id IS NOT NULL",
                                  (row["user_id"],user["gym_id"])).fetchone()
                if not member or not member["membership_end"]:
                    raise HTTPException(409,"Membership unavailable.")
                if protected and (member["membership_end"] <= gym_today().isoformat()
                    or row["starts_on"] < max(gym_today().isoformat(), member["membership_start"] or "")
                    or row["ends_on"] >= member["membership_end"]):
                    raise HTTPException(409,"Freeze must fall within the current membership period.")
                days=(date.fromisoformat(row["ends_on"])-date.fromisoformat(row["starts_on"])).days+1
                end=(date.fromisoformat(member["membership_end"])+timedelta(days=days)).isoformat()
                db.execute("UPDATE users SET membership_end=? WHERE id=?", (end,row["user_id"]))
                # Keep paid access periods contiguous when a freeze extends the current period.
                db.execute("""UPDATE membership_enrollments SET end_date=? WHERE user_id=? AND gym_id=?
                    AND membership_id=? AND start_date=? AND status='active'""",
                    (end,row["user_id"],user["gym_id"],member["membership_id"],member["membership_start"]))
                for future in db.execute("""SELECT id,start_date,end_date FROM membership_enrollments
                    WHERE user_id=? AND gym_id=? AND status='scheduled' ORDER BY start_date""",
                    (row["user_id"],user["gym_id"])).fetchall():
                    db.execute("UPDATE membership_enrollments SET start_date=?,end_date=? WHERE id=?",
                        ((date.fromisoformat(future["start_date"])+timedelta(days=days)).isoformat(),
                         (date.fromisoformat(future["end_date"])+timedelta(days=days)).isoformat(),future["id"]))
            status="accepted" if data.accept else "rejected"
            db.execute("UPDATE membership_freezes SET status=? WHERE id=?", (status,freeze_id))
            api.notify(db,row["user_id"],"membership","Your membership freeze request was reviewed.")
        return {"status":status}
