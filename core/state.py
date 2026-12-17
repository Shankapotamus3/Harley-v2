# core/state.py
"""Per-user state, cached and written through to Postgres.

StateView is a dict that persists on assignment. Writes commit immediately so callers
do not have to remember to save; a failed commit rolls back the row and restores the
dict so the two never diverge. Assignments that change nothing skip the commit.
"""

import os, json, random, logging
from collections import OrderedDict
from datetime import datetime, timezone, timedelta

from sqlalchemy import (create_engine, Column, Integer, BigInteger, String, DateTime,
                        Boolean, Text, inspect, text as sqltext)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import declarative_base, sessionmaker

logger = logging.getLogger(__name__)
Base = declarative_base()

MAX_CACHED = max(1, int(os.getenv("STATE_CACHE", "500")))
MAX_HISTORY = 20
LOG_BODY_LIMIT = int(os.getenv("LOG_BODY_LIMIT", "4000"))

_INITED = False


class UserState(Base):
    __tablename__ = 'user_states'
    id = Column(BigInteger, primary_key=True)
    user_id = Column(BigInteger, unique=True, nullable=False, index=True)
    username = Column(String(100))
    gender = Column(String(20), default=None)
    variant = Column(String(20), default=None)
    current_outfit = Column(String(100), default=None)
    outfit_items = Column(Text, default=None)
    outfit_detail = Column(Text, default=None)
    location = Column(String(50), default=None)
    location_detail = Column(Text, default=None)
    location_probes = Column(Text, default=None)
    rooms = Column(Text, default=None)
    features = Column(Text, default=None)
    venue = Column(String(50), default=None)
    venue_typical = Column(Text, default=None)
    venue_profile = Column(Text, default=None)
    hide_spot = Column(String(100), default=None)
    asked = Column(Text, default=None)
    slot_skipped = Column(Text, default=None)
    pending = Column(String(50), default=None)
    reward_model = Column(String(50), default=None)
    task_model = Column(String(50), default=None)
    recent_settings = Column(Text, default=None)
    recent_moves = Column(Text, default=None)
    last_kinks_used = Column(Text, default=None)
    history = Column(Text, default=None)
    context_alone = Column(Boolean, default=True)
    context_others = Column(String(100), default=None)
    crowd = Column(String(10), default=None)
    context_privacy = Column(String(20), default=None)
    risk_level = Column(Integer, default=5)
    intensity = Column(String(20), default="standard")
    points = Column(Integer, default=0)
    streak = Column(Integer, default=0)
    consecutive_failures = Column(Integer, default=0)
    total_tasks = Column(Integer, default=0)
    completed_tasks = Column(Integer, default=0)
    cap_day = Column(String(10), default=None)
    tasks_today = Column(Integer, default=0)
    renders_today = Column(Integer, default=0)
    uploads_today = Column(Integer, default=0)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc),
                        onupdate=lambda: datetime.now(timezone.utc))
    next_task_time = Column(DateTime(timezone=True), nullable=True, index=True)
    scheduling_enabled = Column(Boolean, default=True, index=True)
    min_interval = Column(Integer, default=30)
    max_interval = Column(Integer, default=180)
    avatar_gender = Column(String(20), default=None)
    avatar_race = Column(String(20), default=None)
    avatar_build = Column(String(20), default=None)
    avatar_hair = Column(String(20), default=None)
    avatar_genital_size = Column(String(20), default=None)
    last_avatar_sent_at = Column(DateTime(timezone=True), nullable=True)
    avatar_interval_minutes = Column(Integer, default=60)
    avatar_enabled = Column(Boolean, default=False)
    kink_exposure = Column(String(10), default="okay")
    kink_humiliation = Column(String(10), default="okay")
    kink_degradation = Column(String(10), default="okay")
    kink_bondage = Column(String(10), default="okay")
    kink_pain = Column(String(10), default="okay")
    kink_service = Column(String(10), default="okay")
    kink_edging = Column(String(10), default="okay")
    kink_watersports = Column(String(10), default="okay")
    kink_exhibitionism = Column(String(10), default="okay")
    kink_roleplay = Column(String(10), default="okay")
    kink_petplay = Column(String(10), default="okay")
    kink_feminization = Column(String(10), default="okay")
    kink_cbt = Column(String(10), default="okay")
    kink_breathplay = Column(String(10), default="okay")
    kink_sensory = Column(String(10), default="okay")
    kink_temperature = Column(String(10), default="okay")
    kink_marking = Column(String(10), default="okay")
    kink_spanking = Column(String(10), default="okay")
    kink_nipple = Column(String(10), default="okay")
    kink_anal = Column(String(10), default="okay")
    kink_gags = Column(String(10), default="okay")
    kink_social_media = Column(String(10), default="okay")


class Task(Base):
    __tablename__ = 'tasks'
    id = Column(BigInteger, primary_key=True)
    user_id = Column(BigInteger, nullable=False, index=True)
    task_text = Column(Text, nullable=False)
    risk_level = Column(Integer, nullable=False)
    status = Column(String(20), default="pending", index=True)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    expires_at = Column(DateTime(timezone=True), nullable=False)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    photo_url = Column(Text, nullable=True)
    cloudinary_url = Column(Text, nullable=True)
    cloudinary_public_id = Column(Text, nullable=True)
    verification_attempts = Column(Integer, default=0)
    followup_target = Column(Text, nullable=True)
    blocked_count = Column(Integer, default=0)
    sharpness = Column(Integer, nullable=True)
    exposure_delta = Column(Integer, default=0)
    privacy_level = Column(Text, nullable=True)
    kinks_used = Column(Text, nullable=True)


class AvatarImage(Base):
    __tablename__ = 'avatar_images'
    id = Column(BigInteger, primary_key=True)
    user_id = Column(BigInteger, nullable=False, index=True)
    image_url = Column(Text, nullable=False)
    cloudinary_url = Column(Text, nullable=True)
    cloudinary_public_id = Column(Text, nullable=True)
    gender = Column(String(20))
    race = Column(String(20))
    build = Column(String(20))
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class UserImage(Base):
    __tablename__ = 'user_images'
    id = Column(BigInteger, primary_key=True)
    user_id = Column(BigInteger, nullable=False, index=True)
    telegram_file_id = Column(Text, nullable=False)
    cloudinary_url = Column(Text, nullable=True)
    cloudinary_public_id = Column(Text, nullable=True)
    image_type = Column(String(50), default='user_upload')
    uploaded_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))


class LocationConstraint(Base):
    __tablename__ = 'location_constraints'
    id = Column(BigInteger, primary_key=True)
    user_id = Column(BigInteger, nullable=False, index=True)
    location = Column(String(100), nullable=False, index=True)
    constraint = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    expires_at = Column(DateTime(timezone=True), nullable=False, index=True)
    times_hit = Column(Integer, default=1)


class MessageLog(Base):
    __tablename__ = 'message_log'
    id = Column(BigInteger, primary_key=True)
    user_id = Column(BigInteger, nullable=False, index=True)
    direction = Column(String(3), nullable=False)   # in | out
    kind = Column(String(20), nullable=False)       # text | callback | photo | task | verdict
    body = Column(Text, nullable=False)
    task_id = Column(BigInteger, nullable=True)
    created_at = Column(DateTime(timezone=True), index=True,
                        default=lambda: datetime.now(timezone.utc))


# Old column name -> new. Applied before the add-column pass so data survives a rename.
_RENAMED = {
    ("tasks", "exposure"): "exposure_delta",
    ("tasks", "exposure_label"): "privacy_level",
}


def _url():
    url = (os.environ.get("DATABASE_URL") or "").strip()
    if not url:
        raise SystemExit("DATABASE_URL empty - point it at the Postgres add-on")
    if url.startswith("postgres://"):
        url = url.replace("postgres://", "postgresql://", 1)
    if not url.startswith(("postgresql://", "postgres://", "sqlite")):
        raise SystemExit(f"DATABASE_URL is not a database URL: {url.split('@')[-1]}")
    return url


def _engine_kwargs(url):
    """SQLite rejects pool_size on a memory database."""
    if url.startswith("sqlite"):
        if ":memory:" in url:
            return {"pool_pre_ping": True}
        return {"pool_pre_ping": True, "pool_recycle": 300}
    return {"pool_pre_ping": True, "pool_size": 10, "max_overflow": 20, "pool_recycle": 300}


_DB_URL = _url()
engine = create_engine(_DB_URL, **_engine_kwargs(_DB_URL))
Session = sessionmaker(bind=engine)

_PERSIST = {
    "variant": "variant", "privacy": "context_privacy", "location": "location",
    "location_notes": "location_detail", "rooms": "rooms", "probes": "location_probes",
    "features": "features", "venue": "venue", "venue_typical": "venue_typical",
    "venue_profile": "venue_profile", "hide_spot": "hide_spot",
    "asked": "asked", "slot_skipped": "slot_skipped",
    "pending": "pending",
    "reward_model": "reward_model", "task_model": "task_model",
    "recent_settings": "recent_settings", "recent_moves": "recent_moves",
    "last_kinks_used": "last_kinks_used", "history": "history",
    "outfit_detail": "outfit_detail", "current_outfit": "current_outfit",
    "outfit_items": "outfit_items", "gender": "gender",
    "risk_level": "risk_level", "intensity": "intensity",
    "points": "points", "streak": "streak", "completed_tasks": "completed_tasks",
    "total_tasks": "total_tasks", "consecutive_failures": "consecutive_failures",
    "cap_day": "cap_day", "tasks_today": "tasks_today",
    "renders_today": "renders_today", "uploads_today": "uploads_today",
    "scheduling_enabled": "scheduling_enabled", "next_task_time": "next_task_time",
    "min_interval": "min_interval", "max_interval": "max_interval",
    "context_others": "context_others", "context_alone": "context_alone",
    "crowd": "crowd",
    "avatar_gender": "avatar_gender", "avatar_race": "avatar_race",
    "avatar_build": "avatar_build", "avatar_hair": "avatar_hair",
    "avatar_genital_size": "avatar_genital_size",
    "avatar_enabled": "avatar_enabled", "avatar_interval_minutes": "avatar_interval_minutes",
    "last_avatar_sent_at": "last_avatar_sent_at",
}

for _k in ("exposure", "humiliation", "degradation", "bondage", "pain", "service", "edging",
           "watersports", "exhibitionism", "roleplay", "petplay", "feminization", "cbt",
           "breathplay", "sensory", "temperature", "marking", "spanking", "nipple", "anal",
           "gags", "social_media"):
    _PERSIST[f"kink_{_k}"] = f"kink_{_k}"
del _k

_JSON = {"rooms", "probes", "features", "recent_settings", "recent_moves",
         "last_kinks_used", "outfit_items", "venue_profile", "asked", "slot_skipped",
         "history"}
_JSON_DICT = {"venue_profile", "asked"}

_STATES = OrderedDict()


def _load(key, raw):
    """Decode a persisted field, tolerating whatever is in the column."""
    if key in _JSON:
        empty = {} if key in _JSON_DICT else []
        if raw:
            try:
                val = json.loads(raw)
                if isinstance(val, type(empty)):
                    return val
            except (ValueError, TypeError):
                logger.warning(f"bad json in {key}, resetting")
        return empty
    return raw


def _encode(key, value):
    if key in _JSON:
        if key == "history":
            value = (value or [])[-MAX_HISTORY:]
        return json.dumps(value)
    return value


class StateView(dict):
    def __init__(self, row, session):
        super().__init__()
        self._row = row
        self._session = session
        for key, col in _PERSIST.items():
            super().__setitem__(key, _load(key, getattr(row, col, None)))

    def __setitem__(self, key, value):
        had, prev = key in self, self.get(key)
        super().__setitem__(key, value)
        col = _PERSIST.get(key)
        if not col:
            return
        try:
            encoded = _encode(key, value)
            if getattr(self._row, col, None) == encoded:
                return
            setattr(self._row, col, encoded)
            self._session.commit()
        except Exception as exc:
            logger.warning(f"state write failed for {key}: {exc}")
            self._revert(key, had, prev)

    def __delitem__(self, key):
        had, prev = key in self, self.get(key)
        super().__delitem__(key)
        col = _PERSIST.get(key)
        if not col:
            return
        try:
            setattr(self._row, col, None)
            self._session.commit()
        except Exception as exc:
            logger.warning(f"state clear failed for {key}: {exc}")
            self._revert(key, had, prev)

    def _revert(self, key, had, prev):
        """Roll the row back and put the dict back the way it was, so they agree."""
        try:
            self._session.rollback()
            if had:
                super().__setitem__(key, prev)
            elif key in self:
                super().__delitem__(key)
        except Exception:
            logger.exception(f"rollback failed, dropping state for {self._row.user_id}")
            drop_state(self._row.user_id)

    def update(self, *args, **kwargs):
        for k, v in dict(*args, **kwargs).items():
            self[k] = v

    def save(self):
        try:
            self._session.commit()
        except Exception:
            self._session.rollback()
            logger.exception("state save failed")

    def setdefault(self, key, default=None):
        if key in self and self[key] is not None:
            return self[key]
        self[key] = default
        return self[key]

    def push(self, key, value, limit):
        """Append to a persisted list and keep the tail."""
        self[key] = ((self.get(key) or []) + [value])[-limit:]

    @property
    def user_id(self):
        return self._row.user_id


def get_state(user_id):
    view = _STATES.get(user_id)
    if view is not None:
        _STATES.move_to_end(user_id)
        return view
    session = get_session()
    try:
        row = session.query(UserState).filter_by(user_id=user_id).first()
        if not row:
            row = UserState(
                user_id=user_id, username="",
                next_task_time=datetime.now(timezone.utc)
                + timedelta(minutes=random.randint(30, 180)))
            session.add(row)
            try:
                session.commit()
            except IntegrityError:
                session.rollback()
                row = session.query(UserState).filter_by(user_id=user_id).first()
                if row is None:
                    raise
    except Exception:
        session.close()
        raise
    view = StateView(row, session)
    _STATES[user_id] = view
    while len(_STATES) > MAX_CACHED:
        _, old = _STATES.popitem(last=False)
        _close(old)
    return view


def _close(view):
    try:
        view._session.commit()
    except Exception:
        pass
    try:
        view._session.close()
    except Exception:
        logger.warning("could not close evicted session")


def drop_state(user_id):
    view = _STATES.pop(user_id, None)
    if view is not None:
        _close(view)


def get_session():
    return Session()


def log_event(user_id, direction, kind, body, task_id=None):
    """Best-effort audit row. Never raises into a handler."""
    if not user_id:
        return
    session = get_session()
    try:
        session.add(MessageLog(user_id=user_id, direction=direction, kind=kind,
                               body=(body or "")[:LOG_BODY_LIMIT], task_id=task_id))
        session.commit()
    except Exception:
        session.rollback()
        logger.warning("message log write failed")
    finally:
        session.close()


def all_user_ids():
    session = get_session()
    try:
        return [r.user_id for r in session.query(UserState.user_id).all()]
    finally:
        session.close()


def session_of(state):
    return state._session


def ensure_schema():
    """Rename known old columns, then add columns the model has and the table lacks."""
    insp = inspect(engine)
    existing = set(insp.get_table_names())
    for table in Base.metadata.sorted_tables:
        if table.name not in existing:
            continue
        have = {c["name"] for c in insp.get_columns(table.name)}
        for (tbl, old), new in _RENAMED.items():
            if tbl != table.name or old not in have or new in have:
                continue
            logger.warning(f"renaming: {table.name}.{old} -> {new}")
            with engine.begin() as conn:
                conn.execute(sqltext(
                    f'ALTER TABLE {table.name} RENAME COLUMN "{old}" TO "{new}"'))
            have.discard(old)
            have.add(new)
        for column in table.columns:
            if column.name in have:
                continue
            ddl = column.type.compile(engine.dialect)
            logger.warning(f"migrating: {table.name}.{column.name}")
            with engine.begin() as conn:
                conn.execute(sqltext(
                    f'ALTER TABLE {table.name} ADD COLUMN IF NOT EXISTS "{column.name}" {ddl}'))


def init_db():
    """Create missing tables, then bring existing ones up to date. Safe to call twice."""
    global _INITED
    if _INITED:
        return
    Base.metadata.create_all(engine)
    ensure_schema()
    _INITED = True