"""Private storage for public gym photographs. Only sanitized JPEGs are served."""
import base64
import binascii
import io
import json
import os
from pathlib import Path
import re
import uuid

from fastapi import Depends, HTTPException, Request, Response
from PIL import Image, ImageOps, UnidentifiedImageError
from pydantic import BaseModel, Field

MAX_BYTES = 5 * 1024 * 1024
KEY = re.compile(r"^[0-9]+-[a-f0-9]{32}\.jpg$")


def backend():
    mode=os.getenv("GYM_MATE_STORAGE","local")
    if mode not in ("local","s3"):
        raise RuntimeError("GYM_MATE_STORAGE must be local or s3.")
    if mode=="s3" and not os.getenv("GYM_MATE_S3_BUCKET"):
        raise RuntimeError("GYM_MATE_S3_BUCKET is required.")
    return mode


def s3():
    import boto3
    return boto3.client("s3",endpoint_url=os.getenv("GYM_MATE_S3_ENDPOINT") or None,
                        region_name=os.getenv("GYM_MATE_S3_REGION") or None)


def local_path(key):
    if not KEY.fullmatch(key):
        raise ValueError("Invalid media key")
    return Path(os.getenv("GYM_MATE_MEDIA_DIR",".gym-mate-media")) / key


def put(key, content):
    if backend()=="s3":
        encryption=os.getenv("GYM_MATE_S3_SSE","AES256")
        options={"ServerSideEncryption":encryption} if encryption else {}
        s3().put_object(Bucket=os.environ["GYM_MATE_S3_BUCKET"],Key=key,Body=content,
                        ContentType="image/jpeg",**options)
    else:
        path=local_path(key)
        path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
        with path.open("xb") as f:
            f.write(content)
        path.chmod(0o600)


def get(key):
    if backend()=="s3":
        result=s3().get_object(Bucket=os.environ["GYM_MATE_S3_BUCKET"],Key=key)
        try:
            return result["Body"].read(MAX_BYTES+1)
        finally:
            result["Body"].close()
    return local_path(key).read_bytes()


def remove(key):
    if backend()=="s3":
        s3().delete_object(Bucket=os.environ["GYM_MATE_S3_BUCKET"],Key=key)
    else:
        local_path(key).unlink(missing_ok=True)


def sanitize(encoded):
    try:
        raw=base64.b64decode(encoded,validate=True)
        if len(raw)>MAX_BYTES:
            raise ValueError("Image too large")
        with Image.open(io.BytesIO(raw)) as source:
            if source.format not in ("JPEG","PNG","WEBP") or source.width*source.height>20_000_000:
                raise ValueError("Unsupported image")
            image=ImageOps.exif_transpose(source)
            image.thumbnail((1600,1600))
            image=image.convert("RGB")
            output=io.BytesIO()
            image.save(output,format="JPEG",quality=85,optimize=True)
            return output.getvalue()
    except (ValueError,binascii.Error,UnidentifiedImageError,OSError,Image.DecompressionBombError):
        raise HTTPException(422,"Use a JPEG, PNG or WebP image under 5 MB and 20 megapixels.") from None


def install(app,api):
    class Upload(BaseModel):
        image: str = Field(min_length=1,max_length=7_000_000)

    def public_base(request):
        base=os.getenv("GYM_MATE_PUBLIC_URL","").rstrip("/")
        if not base:
            if os.getenv("GYM_MATE_ENV")=="production":
                raise HTTPException(503,"Public media URL is not configured.")
            base=str(request.base_url).rstrip("/")
        if os.getenv("GYM_MATE_ENV")=="production" and not base.startswith("https://"):
            raise HTTPException(503,"Public media URL must use HTTPS.")
        return base

    @app.get("/owner/gym-images")
    def list_images(request: Request,user=Depends(api.current_user)):
        api.require_role(user,"owner")
        base=public_base(request)
        with api.database() as db:
            return [{"key":r["key"],"url":base+"/media/"+r["key"]} for r in db.execute(
                "SELECT key FROM gym_media WHERE gym_id=? ORDER BY created_at DESC",(user["gym_id"],))]

    @app.post("/owner/gym-images",status_code=201)
    def upload(data: Upload,request: Request,user=Depends(api.current_user)):
        api.require_role(user,"owner")
        api.throttle(request,"gym-image",str(user["id"]))
        base=public_base(request)
        content=sanitize(data.image)
        key=str(user["gym_id"])+"-"+uuid.uuid4().hex+".jpg"
        try:
            put(key,content)
        except Exception:
            raise HTTPException(503,"Image storage is unavailable.") from None
        try:
            with api.database() as db:
                db.execute("INSERT INTO gym_media(key,gym_id,created_at) VALUES (?,?,unixepoch())",(key,user["gym_id"]))
        except Exception:
            remove(key)
            raise
        return {"url":base+"/media/"+key}

    @app.get("/media/{key}")
    def read(key: str):
        if not KEY.fullmatch(key):
            raise HTTPException(404,"Image unavailable.")
        with api.database() as db:
            if not db.execute("SELECT 1 FROM gym_media WHERE key=?",(key,)).fetchone():
                raise HTTPException(404,"Image unavailable.")
        try:
            content=get(key)
        except Exception:
            raise HTTPException(503,"Image storage is unavailable.") from None
        return Response(content,media_type="image/jpeg",headers={"Cache-Control":"public, max-age=3600",
                                                                 "X-Content-Type-Options":"nosniff"})

    @app.delete("/owner/gym-images/{key}",status_code=204)
    def delete(key: str,user=Depends(api.current_user)):
        api.require_role(user,"owner")
        if not KEY.fullmatch(key):
            raise HTTPException(404,"Image unavailable.")
        with api.database() as db:
            if not db.execute("SELECT 1 FROM gym_media WHERE key=? AND gym_id=?",(key,user["gym_id"])).fetchone():
                raise HTTPException(404,"Image unavailable.")
            try:
                remove(key)
            except Exception:
                raise HTTPException(503,"Image storage is unavailable.") from None
            db.execute("DELETE FROM gym_media WHERE key=?",(key,))
            gym=db.execute("SELECT images FROM gyms WHERE id=?",(user["gym_id"],)).fetchone()
            images=[url for url in json.loads(gym["images"] or "[]") if not url.endswith("/media/"+key)]
            db.execute("UPDATE gyms SET images=? WHERE id=?",(json.dumps(images),user["gym_id"]))
