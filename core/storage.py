# core/storage.py
"""Cloudinary upload and delivery. Every path here degrades instead of raising."""

import io, os, time, random, asyncio, logging
from datetime import datetime, timezone
import cloudinary, cloudinary.uploader
from . import render

logger = logging.getLogger(__name__)

FOLDER = os.getenv("CLOUDINARY_FOLDER", "telegram_bot")
MAX_UPLOAD_BYTES = int(os.getenv("IMAGE_MAX_UPLOAD_BYTES", str(20_000_000)))
MAX_SEND_BYTES = int(os.getenv("IMAGE_MAX_SEND_BYTES", str(45_000_000)))

_READY = False


def configured():
    return _READY


def configure():
    """Cloudinary is optional - photos still verify without it, they just are not archived."""
    global _READY
    cloud = (os.getenv("CLOUDINARY_CLOUD_NAME") or "").strip()
    key = (os.getenv("CLOUDINARY_API_KEY") or "").strip()
    secret = (os.getenv("CLOUDINARY_API_SECRET") or "").strip()
    missing = [n for n, v in (("CLOUDINARY_CLOUD_NAME", cloud),
                              ("CLOUDINARY_API_KEY", key),
                              ("CLOUDINARY_API_SECRET", secret)) if not v]
    if missing:
        _READY = False
        logger.warning(f"cloudinary not configured, missing: {', '.join(missing)}")
        return False
    cloudinary.config(cloud_name=cloud, api_key=key, api_secret=secret, secure=True)
    _READY = True
    logger.info(f"cloudinary ready on {cloud}")
    return True


def _public_id(user_id, image_type):
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    return f"{FOLDER}/user_{user_id}/{image_type}_{stamp}_{random.randint(1000, 9999)}"


async def upload(image_bytes, user_id, image_type="user_upload", folder=None):
    """{'url', 'public_id'} or None. Never raises."""
    if not _READY:
        return None
    if not image_bytes:
        return None
    try:
        buf = (io.BytesIO(image_bytes) if isinstance(image_bytes, (bytes, bytearray))
               else image_bytes)
        buf.seek(0)
        result = await asyncio.to_thread(
            cloudinary.uploader.upload, buf,
            public_id=_public_id(user_id, image_type),
            folder=folder or FOLDER,
            resource_type="image",
            overwrite=True, invalidate=True,
            context={"user_id": str(user_id), "image_type": image_type},
            tags=[f"user_{user_id}", image_type, "telegram_bot"])
        return {"url": result.get("secure_url"), "public_id": result.get("public_id")}
    except Exception as e:
        logger.error(f"upload failed: {type(e).__name__}: {e}")
        return None


async def upload_png(png, user_id, prefix="render"):
    r = await upload(png, user_id, image_type=prefix)
    return r.get("url") if r else None


def _shrink(payload, limit):
    """Re-encode down until it fits, or give up and return the best attempt."""
    if len(payload) <= limit:
        return payload
    for quality, side in ((92, 1920), (88, 1440), (82, 1080)):
        smaller = render._reencode(payload, quality, side)
        if not smaller:
            return payload
        if len(smaller) <= limit:
            return smaller
        payload = smaller
    return payload


async def deliver(bot, chat_id, user_id, png, *, caption, reply_to=None, prefix="render"):
    """Send the picture. Bytes first; the archive URL is only a last resort."""
    if not png:
        raise RuntimeError("nothing to deliver")
    if len(png) > MAX_UPLOAD_BYTES:
        png = _shrink(png, MAX_UPLOAD_BYTES)
    payload = await render.upscale(png)
    if not payload:
        payload = png
    final = await asyncio.to_thread(render.finalize_png, payload) or payload
    final = _shrink(final, MAX_SEND_BYTES)

    kw = dict(caption=caption[:1024], write_timeout=180, read_timeout=180)
    if reply_to:
        kw["reply_to_message_id"] = reply_to

    url = await upload_png(final, user_id, prefix)
    try:
        await bot.send_document(chat_id=chat_id, document=final,
                                filename=f"{prefix}_{int(time.time())}.png", **kw)
    except Exception as exc:
        logger.warning(f"send_document failed ({type(exc).__name__}: {exc})")
        if not url:
            raise
        await bot.send_document(chat_id=chat_id, document=url,
                                filename=f"{prefix}_{int(time.time())}.png", **kw)