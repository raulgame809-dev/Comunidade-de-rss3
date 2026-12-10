"""Small companion API for a P2P-first desktop/mobile app.

Direct WebRTC is a client concern. This API provides identity, friend/device
coordination, WebRTC signaling, and a short-lived opaque encrypted-message
mailbox when direct delivery is unavailable.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import sqlite3
import tempfile
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request as UrlRequest, urlopen
import uuid
from datetime import datetime, timedelta, timezone
from functools import wraps
from pathlib import Path

from flask import Flask, g, jsonify, make_response, render_template, request, send_file
from werkzeug.security import check_password_hash, generate_password_hash

API_PREFIX = "/api/v1"
USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{3,24}$")
DEVICE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,80}$")
MESSAGE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,100}$")
ENCODED_RE = re.compile(r"^[A-Za-z0-9+/_=-]+$")
SIGNAL_KINDS = {"offer", "answer", "candidate", "hangup"}
TOKEN_TTL_SECONDS = 30 * 24 * 60 * 60
MESSAGE_TTL_SECONDS = 7 * 24 * 60 * 60
SIGNAL_TTL_SECONDS = 15 * 60
DEVICE_ONLINE_SECONDS = 90
MAX_MESSAGE_CHARS = 65536
MAX_PENDING_MESSAGES_PER_DEVICE = 500
MAX_DEVICES_PER_USER = 5
PROFILE_POSITIONS = {"GK", "Finalizador", "Assistente", "Skiller"}
PROFILE_PLATFORMS = {"PC", "Console", "Mobile"}
PROFILE_USER_ID_RE = re.compile(r"^[a-f0-9]{32}$")
EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
TERMS_VERSION = "2026-12-05"
PROFILE_LOCK = threading.RLock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  user_id TEXT PRIMARY KEY,
  username TEXT NOT NULL,
  username_norm TEXT NOT NULL UNIQUE,
  password_hash TEXT NOT NULL,
  created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS auth_tokens (
  token_hash TEXT PRIMARY KEY,
  user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  created_at REAL NOT NULL,
  expires_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS auth_tokens_user_idx ON auth_tokens(user_id);
CREATE TABLE IF NOT EXISTS account_private (
  user_id TEXT PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
  email TEXT NOT NULL,
  email_norm TEXT NOT NULL UNIQUE,
  game_username TEXT NOT NULL,
  game_username_norm TEXT NOT NULL UNIQUE,
  terms_version TEXT NOT NULL,
  terms_accepted_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS user_presence (
  user_id TEXT PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
  last_seen_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS notifications (
  notification_id TEXT PRIMARY KEY,
  user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  kind TEXT NOT NULL,
  title TEXT NOT NULL,
  body TEXT NOT NULL,
  transfer_request_id TEXT,
  friend_request_id TEXT,
  team_join_request_id TEXT,
  game_invite_id TEXT,
  created_at REAL NOT NULL,
  delivered_at REAL,
  read_at REAL
);
CREATE INDEX IF NOT EXISTS notifications_user_recent_idx ON notifications(user_id, created_at DESC);
CREATE TABLE IF NOT EXISTS transfer_requests (
  request_id TEXT PRIMARY KEY,
  team_user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  player_user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  membership_type TEXT NOT NULL CHECK(membership_type IN ('ofc','multi')),
  status TEXT NOT NULL CHECK(status IN ('pending','accepted','declined','cancelled')),
  created_at REAL NOT NULL,
  updated_at REAL NOT NULL,
  CHECK(team_user_id <> player_user_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS one_pending_transfer_per_pair
  ON transfer_requests(team_user_id, player_user_id) WHERE status='pending';
CREATE TABLE IF NOT EXISTS team_memberships (
  team_user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  player_user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  membership_type TEXT NOT NULL CHECK(membership_type IN ('ofc','multi')),
  created_at REAL NOT NULL,
  PRIMARY KEY(team_user_id, player_user_id),
  CHECK(team_user_id <> player_user_id)
);
CREATE TABLE IF NOT EXISTS admin_accounts (
  user_id TEXT PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
  granted_by TEXT NOT NULL REFERENCES users(user_id),
  created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS user_bans (
  user_id TEXT PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
  banned_by TEXT NOT NULL REFERENCES users(user_id),
  reason TEXT NOT NULL,
  created_at REAL NOT NULL,
  expires_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS goalkeeper_season_totals (
  stat_id TEXT PRIMARY KEY,
  user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  season TEXT NOT NULL,
  platform TEXT NOT NULL CHECK(platform IN ('Mobile','Console','PC')),
  saves INTEGER NOT NULL CHECK(saves BETWEEN 0 AND 1000000),
  source_note TEXT NOT NULL,
  confirmed_by TEXT NOT NULL REFERENCES users(user_id),
  confirmed_at REAL NOT NULL,
  UNIQUE(user_id, season)
);
CREATE INDEX IF NOT EXISTS goalkeeper_season_rank_idx ON goalkeeper_season_totals(season,platform,saves DESC);
CREATE TABLE IF NOT EXISTS reports (
  report_id TEXT PRIMARY KEY,
  reporter_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  target_user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  category TEXT NOT NULL,
  reason TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','resolved','dismissed')),
  created_at REAL NOT NULL,
  reviewed_by TEXT REFERENCES users(user_id),
  reviewed_at REAL,
  resolution TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS reports_pending_idx ON reports(status, created_at DESC);
CREATE TABLE IF NOT EXISTS team_join_requests (
  request_id TEXT PRIMARY KEY,
  team_user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  player_user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  status TEXT NOT NULL CHECK(status IN ('pending','trial','accepted','declined','cancelled')),
  created_at REAL NOT NULL,
  updated_at REAL NOT NULL,
  CHECK(team_user_id <> player_user_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS one_pending_team_join
  ON team_join_requests(team_user_id, player_user_id) WHERE status IN ('pending','trial');
CREATE TABLE IF NOT EXISTS game_invites (
  invite_id TEXT PRIMARY KEY,
  sender_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  recipient_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  status TEXT NOT NULL CHECK(status IN ('pending','accepted','declined','cancelled')),
  created_at REAL NOT NULL,
  updated_at REAL NOT NULL,
  CHECK(sender_id <> recipient_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS one_pending_game_invite
  ON game_invites(sender_id,recipient_id) WHERE status='pending';
CREATE TABLE IF NOT EXISTS chat_threads (
  thread_id TEXT PRIMARY KEY,
  participant_a TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  participant_b TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  kind TEXT NOT NULL CHECK(kind IN ('friend','trial')),
  created_at REAL NOT NULL,
  archived_at REAL,
  CHECK(participant_a <> participant_b),
  UNIQUE(participant_a, participant_b, kind)
);
CREATE TABLE IF NOT EXISTS chat_messages (
  message_id TEXT PRIMARY KEY,
  thread_id TEXT NOT NULL REFERENCES chat_threads(thread_id) ON DELETE CASCADE,
  sender_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  body TEXT NOT NULL CHECK(length(body) BETWEEN 1 AND 2000),
  created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS chat_messages_thread_recent_idx ON chat_messages(thread_id, created_at DESC);
CREATE TABLE IF NOT EXISTS tournaments (
  tournament_id TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  mode TEXT NOT NULL CHECK(mode IN ('x1','teams')),
  has_groups INTEGER NOT NULL CHECK(has_groups IN (0,1)),
  group_count INTEGER,
  eligibility TEXT NOT NULL CHECK(eligibility IN ('all','manual')),
  allowed_ids_json TEXT NOT NULL DEFAULT '[]',
  status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open','closed')),
  created_by TEXT NOT NULL REFERENCES users(user_id),
  created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS tournaments_open_idx ON tournaments(status, created_at DESC);
CREATE TABLE IF NOT EXISTS tournament_entries (
  entry_id TEXT PRIMARY KEY,
  tournament_id TEXT NOT NULL REFERENCES tournaments(tournament_id) ON DELETE CASCADE,
  participant_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  created_at REAL NOT NULL,
  UNIQUE(tournament_id, participant_id)
);
CREATE TABLE IF NOT EXISTS email_outbox (
  email_id TEXT PRIMARY KEY,
  notification_id TEXT NOT NULL UNIQUE REFERENCES notifications(notification_id) ON DELETE CASCADE,
  user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','sending','sent','failed')),
  attempts INTEGER NOT NULL DEFAULT 0,
  next_attempt_at REAL NOT NULL,
  last_error TEXT NOT NULL DEFAULT '',
  created_at REAL NOT NULL,
  sent_at REAL
);
CREATE INDEX IF NOT EXISTS email_outbox_ready_idx ON email_outbox(status, next_attempt_at);
CREATE TABLE IF NOT EXISTS devices (
  device_id TEXT PRIMARY KEY,
  user_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  label TEXT NOT NULL DEFAULT '',
  public_key TEXT NOT NULL,
  created_at REAL NOT NULL,
  last_seen_at REAL NOT NULL,
  revoked_at REAL
);
CREATE INDEX IF NOT EXISTS devices_user_idx ON devices(user_id, revoked_at);
CREATE TABLE IF NOT EXISTS friend_requests (
  request_id TEXT PRIMARY KEY,
  sender_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  recipient_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  status TEXT NOT NULL CHECK(status IN ('pending','accepted','declined','cancelled')),
  created_at REAL NOT NULL,
  updated_at REAL NOT NULL,
  CHECK(sender_id <> recipient_id)
);
CREATE UNIQUE INDEX IF NOT EXISTS one_pending_friend_request
  ON friend_requests(sender_id, recipient_id) WHERE status='pending';
CREATE TABLE IF NOT EXISTS friendships (
  user_a TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  user_b TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  created_at REAL NOT NULL,
  PRIMARY KEY(user_a, user_b),
  CHECK(user_a < user_b)
);
CREATE TABLE IF NOT EXISTS inbox (
  recipient_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  recipient_device_id TEXT NOT NULL REFERENCES devices(device_id) ON DELETE CASCADE,
  message_id TEXT NOT NULL,
  sender_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  sender_device_id TEXT NOT NULL REFERENCES devices(device_id) ON DELETE CASCADE,
  ciphertext TEXT NOT NULL,
  created_at REAL NOT NULL,
  expires_at REAL NOT NULL,
  PRIMARY KEY(recipient_id, recipient_device_id, message_id)
);
CREATE INDEX IF NOT EXISTS inbox_expiry_idx ON inbox(expires_at);
CREATE INDEX IF NOT EXISTS inbox_recipient_idx ON inbox(recipient_id, recipient_device_id, created_at);
CREATE TABLE IF NOT EXISTS signals (
  signal_id TEXT PRIMARY KEY,
  recipient_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  recipient_device_id TEXT NOT NULL REFERENCES devices(device_id) ON DELETE CASCADE,
  sender_id TEXT NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
  sender_device_id TEXT NOT NULL REFERENCES devices(device_id) ON DELETE CASCADE,
  kind TEXT NOT NULL,
  payload TEXT NOT NULL,
  created_at REAL NOT NULL,
  expires_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS signals_expiry_idx ON signals(expires_at);
CREATE INDEX IF NOT EXISTS signals_recipient_idx ON signals(recipient_id, recipient_device_id, created_at);
CREATE TABLE IF NOT EXISTS rate_limits (
  bucket TEXT PRIMARY KEY,
  window_start REAL NOT NULL,
  hits INTEGER NOT NULL
);
"""


def now_ts() -> float:
    return time.time()


def iso_time(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp, timezone.utc).isoformat(timespec="seconds")


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def db_connect(path: str) -> sqlite3.Connection:
    connection = sqlite3.connect(path, timeout=10, isolation_level="DEFERRED")
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys=ON")
    connection.execute("PRAGMA busy_timeout=10000")
    return connection


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(__name__)
    app.config.from_mapping(
        DATABASE=os.environ.get("RSS_BACKEND_DB", str(Path(__file__).parent / "data" / "companion.sqlite3")),
        MAX_CONTENT_LENGTH=16 * 1024 * 1024,
        ALLOWED_ORIGINS=[origin.strip() for origin in os.environ.get("RSS_ALLOWED_ORIGINS", "").split(",") if origin.strip()],
        PROFILE_DIR=os.environ.get("RSS_PROFILE_DIR", str(Path(__file__).parent / "data" / "perfis")),
        RSS_OWNER_USERNAME=os.environ.get("RSS_OWNER_USERNAME", "").strip().casefold(),
        RSS_ADMIN_USERNAME=(os.environ.get("RSS_ADMIN_USERNAME", "DitadormbappeOFC").strip() or "DitadormbappeOFC").casefold(),
        RESEND_API_KEY=os.environ.get("RESEND_API_KEY", ""),
        RSS_EMAIL_FROM=os.environ.get("RSS_EMAIL_FROM", ""),
        RESEND_API_URL="https://api.resend.com/emails",
        TESTING=False,
    )
    if test_config:
        app.config.update(test_config)
    Path(app.config["DATABASE"]).parent.mkdir(parents=True, exist_ok=True)
    Path(app.config["PROFILE_DIR"]).mkdir(parents=True, exist_ok=True)
    connection = db_connect(app.config["DATABASE"])
    try:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.executescript(SCHEMA)
        notification_columns = {row["name"] for row in connection.execute("PRAGMA table_info(notifications)").fetchall()}
        if "friend_request_id" not in notification_columns:
            connection.execute("ALTER TABLE notifications ADD COLUMN friend_request_id TEXT")
        if "team_join_request_id" not in notification_columns:
            connection.execute("ALTER TABLE notifications ADD COLUMN team_join_request_id TEXT")
        if "game_invite_id" not in notification_columns:
            connection.execute("ALTER TABLE notifications ADD COLUMN game_invite_id TEXT")
    finally:
        connection.close()

    def get_db() -> sqlite3.Connection:
        if "db" not in g:
            g.db = db_connect(app.config["DATABASE"])
        return g.db

    @app.teardown_appcontext
    def close_db(_error=None):
        connection = g.pop("db", None)
        if connection is not None:
            connection.close()

    @app.before_request
    def enforce_origin_and_https_dev_boundary():
        origin = request.headers.get("Origin")
        allowed = app.config["ALLOWED_ORIGINS"]
        if origin and origin != request.host_url.rstrip("/") and origin not in allowed:
            return jsonify(error="Origem não autorizada."), 403
        if request.method == "OPTIONS":
            return make_response("", 204)

    @app.after_request
    def secure_api_response(response):
        if request.path.startswith(API_PREFIX):
            response.headers["Cache-Control"] = "no-store"
            response.headers["Pragma"] = "no-cache"
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["Referrer-Policy"] = "no-referrer"
            origin = request.headers.get("Origin")
            if origin and origin in app.config["ALLOWED_ORIGINS"]:
                response.headers["Access-Control-Allow-Origin"] = origin
                response.headers["Vary"] = "Origin"
                response.headers["Access-Control-Allow-Headers"] = "Authorization, Content-Type"
                response.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, DELETE, OPTIONS"
        return response

    def api_error(message: str, status: int):
        return jsonify(error=message), status

    def rate_limit(bucket: str, limit: int, window_seconds: int) -> bool:
        # A short SQLite transaction keeps limits consistent across worker processes.
        connection = get_db()
        current = now_ts()
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute("SELECT window_start,hits FROM rate_limits WHERE bucket=?", (bucket,)).fetchone()
        if row is None or current - row["window_start"] >= window_seconds:
            connection.execute(
                "INSERT INTO rate_limits(bucket,window_start,hits) VALUES(?,?,1) "
                "ON CONFLICT(bucket) DO UPDATE SET window_start=excluded.window_start,hits=1",
                (bucket, current),
            )
            connection.commit()
            return True
        if row["hits"] >= limit:
            connection.rollback()
            return False
        connection.execute("UPDATE rate_limits SET hits=hits+1 WHERE bucket=?", (bucket,))
        connection.commit()
        return True

    def client_bucket(scope: str) -> str:
        # Store a one-way digest rather than the raw network address.
        ip_digest = hashlib.sha256((request.remote_addr or "unknown").encode()).hexdigest()[:24]
        return f"{scope}:{ip_digest}"

    def current_user():
        header = request.headers.get("Authorization", "")
        if not header.startswith("Bearer "):
            return None
        token = header[7:].strip()
        if len(token) < 32:
            return None
        return get_db().execute(
            "SELECT u.user_id,u.username FROM auth_tokens t JOIN users u ON u.user_id=t.user_id "
            "WHERE t.token_hash=? AND t.expires_at>?",
            (token_digest(token), now_ts()),
        ).fetchone()

    def require_auth(handler):
        @wraps(handler)
        def wrapped(*args, **kwargs):
            user = current_user()
            if user is None:
                return api_error("Entre na sua conta para continuar.", 401)
            g.current_user = user
            ban = get_db().execute("SELECT expires_at FROM user_bans WHERE user_id=?", (user["user_id"],)).fetchone()
            if ban and ban["expires_at"] > now_ts():
                return jsonify(error="Sua conta está suspensa temporariamente.", banned_until=iso_time(ban["expires_at"])), 403
            if ban:
                get_db().execute("DELETE FROM user_bans WHERE user_id=?", (user["user_id"],))
                get_db().commit()
            return handler(*args, **kwargs)
        return wrapped

    def json_object():
        body = request.get_json(silent=True)
        return body if isinstance(body, dict) else None

    def is_friend(connection, first: str, second: str) -> bool:
        a, b = sorted((first, second))
        return connection.execute("SELECT 1 FROM friendships WHERE user_a=? AND user_b=?", (a, b)).fetchone() is not None

    def active_device(connection, user_id: str, device_id: str):
        return connection.execute(
            "SELECT * FROM devices WHERE user_id=? AND device_id=? AND revoked_at IS NULL",
            (user_id, device_id),
        ).fetchone()

    def prune_expired(connection, table: str, current: float):
        if table not in {"inbox", "signals"}:
            raise ValueError("unexpected expiry table")
        connection.execute(f"DELETE FROM {table} WHERE expires_at<=?", (current,))

    def default_profile(user_id: str, username: str, role: str = "player", team_name: str = "") -> dict:
        display = team_name if role == "team" else username
        return {
            "user_id": user_id,
            "username": username,
            "role": role,
            "display_name": display,
            "roblox_alias": "",
            "team_name": team_name if role == "team" else "",
            "region": "",
            "open_positions": [],
            "roster_limit": 8,
            "team_ids": [],
            "ofc_team_ids": [],
            "game_username": "",
            "position": "",
            "platform": "",
            "bio": "",
            "stats_goals": None,
            "stats_assists": None,
            "stats_saves": None,
            "accent_color": "green",
            "team_created_at": iso_time(now_ts()) if role == "team" else "",
            "updated_at": iso_time(now_ts()),
        }

    def profile_file(user_id: str) -> Path:
        if not isinstance(user_id, str) or not PROFILE_USER_ID_RE.fullmatch(user_id):
            raise ValueError("invalid profile id")
        return Path(app.config["PROFILE_DIR"]) / f"{user_id}.json"

    def read_profile(user_id: str, username: str) -> dict:
        path = profile_file(user_id)
        with PROFILE_LOCK:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except FileNotFoundError:
                return default_profile(user_id, username)
            except (OSError, json.JSONDecodeError):
                app.logger.exception("Não foi possível ler o perfil %s", user_id)
                raise
        if not isinstance(data, dict) or data.get("user_id") != user_id:
            raise ValueError("profile file malformed")
        data["username"] = username
        return data

    def write_profile(profile: dict) -> None:
        path = profile_file(profile["user_id"])
        with PROFILE_LOCK:
            fd, temp_name = tempfile.mkstemp(prefix=f".{profile['user_id']}.", suffix=".tmp", dir=path.parent)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as file_obj:
                    json.dump(profile, file_obj, ensure_ascii=False, separators=(",", ":"))
                    file_obj.flush()
                    os.fsync(file_obj.fileno())
                os.replace(temp_name, path)
            finally:
                if os.path.exists(temp_name):
                    os.unlink(temp_name)

    def public_profile(profile: dict) -> dict:
        result = {key: profile.get(key, "") for key in ("user_id", "username", "role", "display_name", "team_name", "region", "open_positions", "roster_limit", "team_ids",  "ofc_team_ids", "game_username", "position", "platform", "bio", "stats_goals", "stats_assists", "stats_saves", "accent_color", "team_created_at", "updated_at")}
        result["roblox_alias"] = profile.get("roblox_alias") or profile.get("display_name", "")
        for kind in ("avatar", "banner", "proof"):
            result[f"{kind}_url"] = f"{API_PREFIX}/profiles/{profile['user_id']}/media/{kind}" if profile.get(f"{kind}_filename") else ""
        return result

    @app.get("/")
    def download_page():
        return render_template("download.html")

    @app.get(f"{API_PREFIX}/health")
    def health():
        return jsonify(status="ok", service="rss-companion-api", version=1)

    @app.post(f"{API_PREFIX}/auth/register")
    def register():
        if not rate_limit(client_bucket("register"), 5, 3600):
            return api_error("Muitas tentativas de cadastro. Tente mais tarde.", 429)
        body = json_object()
        if not body:
            return api_error("Envie username e password em JSON.", 400)
        username = body.get("username")
        password = body.get("password")
        email = body.get("email")
        game_username = body.get("game_username")
        accepted_terms = body.get("accepted_terms")
        terms_version = body.get("terms_version")
        role = body.get("role", "player")
        team_name = body.get("team_name", "")
        if not isinstance(username, str) or not USERNAME_RE.fullmatch(username):
            return api_error("O nick do site deve ter 3–24 caracteres: letras, números ou _.", 400)
        if not isinstance(password, str) or not 8 <= len(password) <= 128:
            return api_error("A senha deve ter entre 8 e 128 caracteres.", 400)
        if not isinstance(role, str) or role not in {"player", "team"}:
            return api_error("Escolha um perfil de jogador ou de time.", 400)
        if role == "team" and (not isinstance(team_name, str) or not 3 <= len(team_name.strip()) <= 32):
            return api_error("O nome do time deve ter entre 3 e 32 caracteres.", 400)
        if not isinstance(game_username, str) or not re.fullmatch(r"[A-Za-z0-9_]{3,20}", game_username.strip()):
            return api_error("O nick do Roblox deve ter 3–20 caracteres: letras, números ou _.", 400)
        if not isinstance(email, str) or len(email.strip()) > 254 or not EMAIL_RE.fullmatch(email.strip()):
            return api_error("Digite um e-mail válido (até 254 caracteres).", 400)
        if accepted_terms is not True or terms_version != TERMS_VERSION:
            return api_error("Leia e aceite os Termos de Uso atuais para criar a conta.", 400)
        team_name = team_name.strip() if role == "team" else ""
        email = email.strip()
        game_username = game_username.strip()
        current = now_ts()
        user_id = uuid.uuid4().hex
        connection = get_db()
        try:
            connection.execute(
                "INSERT INTO users(user_id,username,username_norm,password_hash,created_at) VALUES(?,?,?,?,?)",
                (user_id, username, username.casefold(), generate_password_hash(password), current),
            )
            connection.execute(
                "INSERT INTO account_private(user_id,email,email_norm,game_username,game_username_norm,terms_version,terms_accepted_at) VALUES(?,?,?,?,?,?,?)",
                (user_id, email, email.casefold(), game_username, game_username.casefold(), terms_version, current),
            )
            connection.commit()
        except sqlite3.IntegrityError as exc:
            connection.rollback()
            message = "Esse nick do site já está em uso." if "username_norm" in str(exc) else "Esse e-mail ou nick do Roblox já está cadastrado."
            return api_error(message, 409)
        try:
            initial_profile = default_profile(user_id, username, role, team_name)
            initial_profile["game_username"] = game_username
            write_profile(initial_profile)
        except OSError:
            app.logger.exception("Não foi possível criar o perfil inicial")
            return api_error("Conta criada, mas não foi possível iniciar o perfil. Tente entrar novamente.", 500)
        token = secrets.token_urlsafe(32)
        get_db().execute(
            "INSERT INTO auth_tokens(token_hash,user_id,created_at,expires_at) VALUES(?,?,?,?)",
            (token_digest(token), user_id, current, current + TOKEN_TTL_SECONDS),
        )
        get_db().commit()
        return jsonify(token=token, expires_at=iso_time(current + TOKEN_TTL_SECONDS), user={"id": user_id, "username": username, "role": role, "team_name": team_name, "game_username": game_username}), 201

    @app.post(f"{API_PREFIX}/auth/login")
    def login():
        if not rate_limit(client_bucket("login"), 20, 900):
            return api_error("Muitas tentativas de login. Aguarde e tente novamente.", 429)
        body = json_object()
        if not body or not isinstance(body.get("username"), str) or not isinstance(body.get("password"), str):
            return api_error("Envie username e password em JSON.", 400)
        user = get_db().execute(
            "SELECT user_id,username,password_hash FROM users WHERE username_norm=?",
            (body["username"].casefold(),),
        ).fetchone()
        if not user or not check_password_hash(user["password_hash"], body["password"]):
            return api_error("Usuário ou senha incorretos.", 401)
        try:
            profile = read_profile(user["user_id"], user["username"])
        except (OSError, ValueError, json.JSONDecodeError):
            return api_error("Não foi possível ler o perfil desta conta.", 503)
        account_role = profile.get("role", "player")
        requested_role = body.get("role", account_role)
        if not isinstance(requested_role, str) or requested_role not in {"player", "team"} or requested_role != account_role:
            return api_error("O tipo de conta selecionado não corresponde a esse usuário.", 403)
        current = now_ts()
        token = secrets.token_urlsafe(32)
        get_db().execute(
            "INSERT INTO auth_tokens(token_hash,user_id,created_at,expires_at) VALUES(?,?,?,?)",
            (token_digest(token), user["user_id"], current, current + TOKEN_TTL_SECONDS),
        )
        get_db().commit()
        return jsonify(token=token, expires_at=iso_time(current + TOKEN_TTL_SECONDS), user={"id": user["user_id"], "username": user["username"], "role": account_role, "team_name": profile.get("team_name", "")})

    @app.post(f"{API_PREFIX}/auth/logout")
    @require_auth
    def logout():
        header = request.headers.get("Authorization", "")
        get_db().execute("DELETE FROM auth_tokens WHERE token_hash=?", (token_digest(header[7:].strip()),))
        get_db().commit()
        return jsonify(logged_out=True)

    @app.delete(f"{API_PREFIX}/me/account")
    @require_auth
    def delete_my_account():
        body = json_object()
        if not body or not isinstance(body.get("password"), str) or not isinstance(body.get("confirmation_username"), str):
            return api_error("Confirme sua senha e digite seu nick do site para excluir a conta.", 400)
        user_id = g.current_user["user_id"]
        username = g.current_user["username"]
        if body["confirmation_username"].strip().casefold() != username.casefold():
            return api_error("O nick de confirmação não corresponde à sua conta.", 400)
        account = get_db().execute("SELECT password_hash FROM users WHERE user_id=?", (user_id,)).fetchone()
        if account is None or not check_password_hash(account["password_hash"], body["password"]):
            return api_error("A senha atual está incorreta.", 401)
        if is_admin(user_id):
            return api_error("Contas de administração não podem ser excluídas por este menu. Transfira os acessos primeiro.", 409)

        connection = get_db()
        connection.execute("BEGIN IMMEDIATE")
        # Preserve records with restrictive foreign keys instead of silently orphaning them.
        blockers = (
            ("tournaments", "created_by"),
            ("admin_accounts", "granted_by"),
            ("user_bans", "banned_by"),
            ("goalkeeper_season_totals", "confirmed_by"),
        )
        for table, column in blockers:
            if connection.execute(f"SELECT 1 FROM {table} WHERE {column}=? LIMIT 1", (user_id,)).fetchone():
                connection.rollback()
                return api_error("Há registros administrativos ligados a esta conta. Peça à administração para transferi-los antes da exclusão.", 409)
        try:
            connection.execute("UPDATE reports SET reviewed_by=NULL WHERE reviewed_by=?", (user_id,))
            connection.execute("DELETE FROM users WHERE user_id=?", (user_id,))
            connection.commit()
        except sqlite3.IntegrityError:
            connection.rollback()
            return api_error("Não foi possível excluir a conta porque há registros ligados a ela.", 409)

        # The account is already deleted from the database; remove its private profile and uploads.
        directory = Path(app.config["PROFILE_DIR"])
        try:
            with PROFILE_LOCK:
                for path in [profile_file(user_id), *directory.glob(f"{user_id}-*")]:
                    if path.is_file():
                        path.unlink()
        except OSError:
            app.logger.exception("A conta %s foi removida, mas alguns arquivos de perfil ficaram pendentes de limpeza", user_id)
        return jsonify(deleted=True)

    @app.get(f"{API_PREFIX}/me")
    @require_auth
    def me():
        user = g.current_user
        profile = read_profile(user["user_id"], user["username"])
        return jsonify(user={"id": user["user_id"], "username": user["username"], "role": profile.get("role", "player"), "display_name": profile.get("display_name", user["username"])})

    @app.get(f"{API_PREFIX}/me/profile")
    @require_auth
    def get_my_profile():
        user = g.current_user
        try:
            profile = read_profile(user["user_id"], user["username"])
        except (OSError, ValueError, json.JSONDecodeError):
            return api_error("Não foi possível ler seu perfil agora.", 503)
        result = public_profile(profile)
        if profile.get("role") == "player":
            rows = get_db().execute("SELECT m.team_user_id,m.membership_type,u.username FROM team_memberships m JOIN users u ON u.user_id=m.team_user_id WHERE m.player_user_id=? ORDER BY u.username_norm", (user["user_id"],)).fetchall()
            result["teams"] = []
            for row in rows:
                team_profile = read_profile(row["team_user_id"], row["username"])
                result["teams"].append({"user_id": row["team_user_id"], "team_name": team_profile.get("team_name") or row["username"], "membership_type": row["membership_type"]})
        return jsonify(profile=result)

    @app.put(f"{API_PREFIX}/me/profile")
    @require_auth
    def update_my_profile():
        multipart = request.mimetype == "multipart/form-data"
        body = request.form if multipart else json_object()
        if body is None:
            return api_error("Envie os campos do perfil em JSON ou formulário.", 400)
        allowed = {"display_name", "roblox_alias", "game_username", "position", "platform", "bio", "team_name", "region", "open_positions", "roster_limit", "accent_color", "stats_goals", "stats_assists", "stats_saves", "ofc_team_ids"}
        if set(body.keys()) - allowed:
            return api_error("O perfil contém campos não permitidos.", 400)
        user = g.current_user
        try:
            profile = read_profile(user["user_id"], user["username"])
        except (OSError, ValueError, json.JSONDecodeError):
            return api_error("Não foi possível ler seu perfil agora.", 503)
        role = profile.get("role", "player")

        def get_value(key, fallback=None):
            return body.get(key, profile.get(key, fallback))

        def list_value(key, fallback):
            raw = body.get(key)
            if raw is None:
                return fallback
            if isinstance(raw, str):
                try:
                    raw = json.loads(raw)
                except json.JSONDecodeError:
                    return None
            return raw

        bio = get_value("bio", "")
        if not isinstance(bio, str) or len(bio.strip()) > 240:
            return api_error("A bio pode ter até 240 caracteres.", 400)
        if role == "team":
            team_name = get_value("team_name", "")
            region = get_value("region", "")
            open_positions = list_value("open_positions", [])
            raw_roster_limit = body.get("roster_limit", profile.get("roster_limit", 8))
            try:
                roster_limit = int(raw_roster_limit)
            except (TypeError, ValueError):
                return api_error("Informe um limite numérico para o elenco.", 400)
            if not 1 <= roster_limit <= 40:
                return api_error("O limite do elenco deve ficar entre 1 e 40 jogadores.", 400)
            if not isinstance(team_name, str) or not 3 <= len(team_name.strip()) <= 32:
                return api_error("O nome do time deve ter entre 3 e 32 caracteres.", 400)
            if not isinstance(region, str) or len(region.strip()) > 48:
                return api_error("A região pode ter até 48 caracteres.", 400)
            if not isinstance(open_positions, list) or len(open_positions) > 4 or any(not isinstance(item, str) or item not in PROFILE_POSITIONS for item in open_positions) or len(set(open_positions)) != len(open_positions):
                return api_error("Selecione posições válidas para as vagas.", 400)
            profile.update({"team_name": team_name.strip(), "display_name": team_name.strip(), "region": region.strip(), "open_positions": open_positions, "roster_limit": roster_limit, "bio": bio.strip()})
            if not profile.get("team_created_at"):
                account = get_db().execute("SELECT created_at FROM users WHERE user_id=?", (user["user_id"],)).fetchone()
                profile["team_created_at"] = iso_time(account["created_at"] if account else now_ts())
        else:
            display_name = body.get("roblox_alias", body.get("display_name", profile.get("display_name", profile["username"])))
            game_username = get_value("game_username", "")
            position = get_value("position", "")
            platform = get_value("platform", "")
            if not isinstance(display_name, str) or not 3 <= len(display_name.strip()) <= 32 or any(ord(char) < 32 for char in display_name):
                return api_error("O apelido deve ter entre 3 e 32 caracteres.", 400)
            if not isinstance(game_username, str) or not re.fullmatch(r"[A-Za-z0-9_]{3,20}", game_username):
                return api_error("O nick do Roblox deve ter de 3 a 20 letras, números ou _.", 400)
            if not isinstance(position, str) or (position and position not in PROFILE_POSITIONS):
                return api_error("Selecione GK, Finalizador, Assistente ou Skiller.", 400)
            if not isinstance(platform, str) or (platform and platform not in PROFILE_PLATFORMS):
                return api_error("Selecione PC, Console ou Mobile.", 400)
            profile.update({"display_name": display_name.strip(), "roblox_alias": display_name.strip(), "game_username": game_username.strip(), "position": position, "platform": platform, "bio": bio.strip()})
            team_ids = [row[0] for row in get_db().execute("SELECT team_user_id FROM team_memberships WHERE player_user_id=?", (user["user_id"],)).fetchall()]
            ofc_ids = list_value("ofc_team_ids", profile.get("ofc_team_ids", []))
            if not isinstance(ofc_ids, list) or any(not isinstance(team_id, str) or team_id not in team_ids for team_id in ofc_ids) or len(ofc_ids) > 3 or len(set(ofc_ids)) != len(ofc_ids):
                return api_error("Escolha no máximo três times OFC entre os seus vínculos atuais.", 400)
            profile["team_ids"] = team_ids
            profile["ofc_team_ids"] = ofc_ids

            stat_keys = ("stats_goals", "stats_assists", "stats_saves")
            stat_changed = any(key in body for key in stat_keys)
            if stat_changed:
                stats = []
                for key in stat_keys:
                    raw = body.get(key)
                    try:
                        value = int(raw)
                    except (TypeError, ValueError):
                        return api_error("Preencha gols, assistências e defesas como números inteiros.", 400)
                    if value < 0 or value > 100000:
                        return api_error("Cada estatística deve ficar entre 0 e 100000.", 400)
                    stats.append(value)
                if "proof" not in request.files:
                    return api_error("Envie uma imagem de comprovação ao atualizar as estatísticas.", 400)
                profile.update(dict(zip(stat_keys, stats)))

        accent = body.get("accent_color", profile.get("accent_color", "green"))
        if not isinstance(accent, str) or accent not in {"green", "amber", "blue", "purple"}:
            return api_error("Escolha um tema de perfil válido.", 400)
        profile["accent_color"] = accent

        uploads = {kind: request.files.get(kind) for kind in ("avatar", "banner", "proof")}
        prepared_uploads = {}
        for kind, uploaded in uploads.items():
            if uploaded is None or not uploaded.filename:
                continue
            data = uploaded.stream.read(5 * 1024 * 1024 + 1)
            if not data or len(data) > 5 * 1024 * 1024:
                return api_error("Cada imagem deve ter até 5 MB.", 413)
            if data.startswith(b"\x89PNG\r\n\x1a\n"):
                extension = "png"
            elif data.startswith(b"\xff\xd8\xff"):
                extension = "jpg"
            elif len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
                extension = "webp"
            else:
                return api_error("Use uma imagem PNG, JPG ou WebP válida.", 400)
            prepared_uploads[kind] = (extension, data)
        directory = Path(app.config["PROFILE_DIR"])
        try:
            directory.mkdir(parents=True, exist_ok=True)
            for kind, (extension, data) in prepared_uploads.items():
                filename = f"{user['user_id']}-{kind}.{extension}"
                for previous in directory.glob(f"{user['user_id']}-{kind}.*"):
                    if previous.is_file():
                        previous.unlink()
                (directory / filename).write_bytes(data)
                profile[f"{kind}_filename"] = filename
        except OSError:
            app.logger.exception("Não foi possível salvar imagens do perfil %s", user["user_id"])
            return api_error("Não foi possível salvar as imagens do perfil agora.", 500)

        # Keep the account's private Roblox nick in sync with the public profile setting.
        if role == "player":
            try:
                connection = get_db()
                connection.execute("UPDATE account_private SET game_username=?,game_username_norm=? WHERE user_id=?", (profile["game_username"], profile["game_username"].casefold(), user["user_id"]))
                for team_id in team_ids:
                    connection.execute("UPDATE team_memberships SET membership_type=? WHERE team_user_id=? AND player_user_id=?", ("ofc" if team_id in ofc_ids else "multi", team_id, user["user_id"]))
                connection.commit()
            except sqlite3.IntegrityError:
                get_db().rollback()
                return api_error("Esse nick Roblox já está associado a outra conta.", 409)
        profile["updated_at"] = iso_time(now_ts())
        try:
            write_profile(profile)
        except OSError:
            app.logger.exception("Não foi possível salvar o perfil %s", user["user_id"])
            return api_error("Não foi possível salvar o perfil agora.", 500)
        return jsonify(profile=public_profile(profile))

    @app.get(f"{API_PREFIX}/profiles")
    @require_auth
    def search_profiles():
        query = request.args.get("q", "").strip().casefold()
        role_filter = request.args.get("type", "all").strip().lower()
        if role_filter not in {"all", "player", "team"}:
            return api_error("Tipo de pesquisa inválido.", 400)
        if len(query) > 40 or (len(query) < 2 and not (query == "" and role_filter == "team")):
            return jsonify(profiles=[])
        ordering = "RANDOM()" if query == "" and role_filter == "team" else "username_norm"
        users = get_db().execute(f"SELECT user_id,username,created_at FROM users ORDER BY {ordering} LIMIT 5000").fetchall()
        results = []
        try:
            for account in users:
                profile = read_profile(account["user_id"], account["username"])
                role = profile.get("role", "player")
                if role_filter != "all" and role != role_filter:
                    continue
                keys = ("username", "display_name", "team_name", "region", "game_username", "position", "platform", "open_positions")
                haystack = " ".join(str(profile.get(key, "")) for key in keys).casefold()
                if query not in haystack:
                    continue
                item = public_profile(profile)
                if role == "team":
                    created = profile.get("team_created_at") or iso_time(account["created_at"])
                    try:
                        item["team_age_days"] = max(0, int((now_ts() - datetime.fromisoformat(created.replace("Z", "+00:00")).timestamp()) / 86400))
                    except (ValueError, AttributeError):
                        item["team_age_days"] = max(0, int((now_ts() - account["created_at"]) / 86400))
                    roster_rows = get_db().execute("SELECT u.user_id,u.username FROM team_memberships m JOIN users u ON u.user_id=m.player_user_id WHERE m.team_user_id=? ORDER BY u.username_norm", (account["user_id"],)).fetchall()
                    item["roster"] = [public_profile(read_profile(row["user_id"], row["username"])) for row in roster_rows]
                    item["roster_count"] = len(roster_rows)
                    item["roster_limit"] = int(profile.get("roster_limit", 8) or 8)
                    item["is_full"] = item["roster_count"] >= item["roster_limit"]
                results.append(item)
                if len(results) >= 20:
                    break
        except (OSError, ValueError, json.JSONDecodeError):
            return api_error("Não foi possível pesquisar perfis agora.", 503)
        return jsonify(profiles=results)

    def profile_role(user_id: str) -> str:
        account = get_db().execute("SELECT username FROM users WHERE user_id=?", (user_id,)).fetchone()
        if not account:
            return ""
        return read_profile(user_id, account["username"]).get("role", "player")

    def is_owner(user_id: str) -> bool:
        owner_username = app.config.get("RSS_OWNER_USERNAME", "").strip().casefold()
        if not owner_username:
            return False
        row = get_db().execute("SELECT username_norm FROM users WHERE user_id=?", (user_id,)).fetchone()
        return bool(row and row["username_norm"] == owner_username)

    def is_admin(user_id: str) -> bool:
        if is_owner(user_id) or get_db().execute("SELECT 1 FROM admin_accounts WHERE user_id=?", (user_id,)).fetchone() is not None:
            return True
        configured_admin = app.config.get("RSS_ADMIN_USERNAME", "").strip().casefold()
        if not configured_admin:
            return False
        row = get_db().execute("SELECT username_norm FROM users WHERE user_id=?", (user_id,)).fetchone()
        return bool(row and row["username_norm"] == configured_admin)

    def admin_required(handler):
        @wraps(handler)
        def wrapped(*args, **kwargs):
            if not is_admin(g.current_user["user_id"]):
                return api_error("Esta área é exclusiva para administradores autorizados.", 403)
            return handler(*args, **kwargs)
        return wrapped

    def owner_required(handler):
        @wraps(handler)
        def wrapped(*args, **kwargs):
            if not is_owner(g.current_user["user_id"]):
                return api_error("Somente a conta proprietária pode gerenciar administradores.", 403)
            return handler(*args, **kwargs)
        return wrapped

    def admin_recipient_ids(connection):
        ids = {row[0] for row in connection.execute("SELECT user_id FROM admin_accounts").fetchall()}
        owner = app.config.get("RSS_OWNER_USERNAME", "").strip().casefold()
        if owner:
            row = connection.execute("SELECT user_id FROM users WHERE username_norm=?", (owner,)).fetchone()
            if row:
                ids.add(row["user_id"])
        configured_admin = app.config.get("RSS_ADMIN_USERNAME", "").strip().casefold()
        if configured_admin:
            row = connection.execute("SELECT user_id FROM users WHERE username_norm=?", (configured_admin,)).fetchone()
            if row:
                ids.add(row["user_id"])
        return ids

    def insert_notification(connection, recipient_id: str, kind: str, title: str, body: str, transfer_request_id: str | None = None, friend_request_id: str | None = None, team_join_request_id: str | None = None, game_invite_id: str | None = None):
        current = now_ts()
        presence = connection.execute("SELECT last_seen_at FROM user_presence WHERE user_id=?", (recipient_id,)).fetchone()
        delivered_at = current if presence and current - presence["last_seen_at"] <= 60 else None
        notification_id = uuid.uuid4().hex
        connection.execute(
            "INSERT INTO notifications(notification_id,user_id,kind,title,body,transfer_request_id,friend_request_id,team_join_request_id,game_invite_id,created_at,delivered_at,read_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,NULL)",
            (notification_id, recipient_id, kind, title, body, transfer_request_id, friend_request_id, team_join_request_id, game_invite_id, current, delivered_at),
        )
        connection.execute("INSERT INTO email_outbox(email_id,notification_id,user_id,next_attempt_at,created_at) VALUES(?,?,?,?,?)", (uuid.uuid4().hex, notification_id, recipient_id, current, current))
        return notification_id

    def notification_json(row):
        return {
            "id": row["notification_id"], "kind": row["kind"], "title": row["title"], "body": row["body"],
            "transfer_request_id": row["transfer_request_id"], "friend_request_id": row["friend_request_id"], "team_join_request_id": row["team_join_request_id"], "game_invite_id": row["game_invite_id"], "created_at": iso_time(row["created_at"]),
            "delivered_at": iso_time(row["delivered_at"]) if row["delivered_at"] else None,
            "read": row["read_at"] is not None,
        }

    def process_email_outbox_once():
        api_key = app.config.get("RESEND_API_KEY", "").strip()
        sender = app.config.get("RSS_EMAIL_FROM", "").strip()
        if not api_key or not sender:
            return
        connection = db_connect(app.config["DATABASE"])
        try:
            current = now_ts()
            connection.execute("BEGIN IMMEDIATE")
            connection.execute("UPDATE email_outbox SET status='pending',next_attempt_at=? WHERE status='sending' AND created_at<?", (current, current - 300))
            rows = connection.execute("SELECT email_id FROM email_outbox WHERE status='pending' AND next_attempt_at<=? ORDER BY created_at LIMIT 10", (current,)).fetchall()
            ids = [row["email_id"] for row in rows]
            if ids:
                connection.executemany("UPDATE email_outbox SET status='sending',attempts=attempts+1 WHERE email_id=? AND status='pending'", [(email_id,) for email_id in ids])
            connection.commit()
            for email_id in ids:
                row = connection.execute("SELECT e.email_id,e.attempts,e.user_id,n.title,n.body,p.email FROM email_outbox e JOIN notifications n ON n.notification_id=e.notification_id JOIN account_private p ON p.user_id=e.user_id WHERE e.email_id=?", (email_id,)).fetchone()
                if not row:
                    connection.execute("UPDATE email_outbox SET status='failed',last_error='Destinatário sem e-mail privado' WHERE email_id=?", (email_id,))
                    connection.commit()
                    continue
                payload = json.dumps({"from": sender, "to": [row["email"]], "subject": f"RSS Companion · {row['title']}", "text": f"{row['title']}\n\n{row['body']}\n\nAbra o app RSS Companion para responder ou ver mais detalhes."}).encode("utf-8")
                outbound = UrlRequest(app.config.get("RESEND_API_URL", "https://api.resend.com/emails"), data=payload, headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json", "Accept": "application/json"}, method="POST")
                try:
                    with urlopen(outbound, timeout=15) as response:
                        if response.status < 200 or response.status >= 300:
                            raise URLError(f"Resend respondeu HTTP {response.status}")
                    connection.execute("UPDATE email_outbox SET status='sent',sent_at=?,last_error='' WHERE email_id=?", (now_ts(), email_id))
                except (HTTPError, URLError, TimeoutError, OSError) as exc:
                    retry = row["attempts"] < 8
                    delay = min(3600, 30 * (2 ** min(row["attempts"], 7)))
                    connection.execute("UPDATE email_outbox SET status=?,next_attempt_at=?,last_error=? WHERE email_id=?", ("pending" if retry else "failed", now_ts() + delay, str(exc)[:500], email_id))
                    app.logger.warning("Falha no envio de e-mail Resend (%s): %s", email_id, exc)
                connection.commit()
        finally:
            connection.close()

    def email_worker():
        while True:
            try:
                process_email_outbox_once()
            except Exception:
                app.logger.exception("Falha ao processar a fila de e-mails")
            time.sleep(10)

    @app.post(f"{API_PREFIX}/teams/<team_id>/join-requests")
    @require_auth
    def request_team_membership(team_id):
        player_id = g.current_user["user_id"]
        if profile_role(player_id) != "player":
            return api_error("Somente jogadores podem pedir entrada em um elenco.", 403)
        if not PROFILE_USER_ID_RE.fullmatch(team_id):
            return api_error("Time inválido.", 400)
        account = get_db().execute("SELECT user_id,username FROM users WHERE user_id=?", (team_id,)).fetchone()
        if not account:
            return api_error("Time não encontrado.", 404)
        team_profile = read_profile(team_id, account["username"])
        if team_profile.get("role") != "team":
            return api_error("Esse perfil não é um time.", 400)
        connection = get_db()
        members = connection.execute("SELECT COUNT(*) AS n FROM team_memberships WHERE team_user_id=?", (team_id,)).fetchone()["n"]
        if members >= int(team_profile.get("roster_limit", 8) or 8):
            return api_error("O elenco está cheio e não está aceitando pedidos.", 409)
        if connection.execute("SELECT 1 FROM team_memberships WHERE team_user_id=? AND player_user_id=?", (team_id, player_id)).fetchone():
            return api_error("Você já faz parte desse elenco.", 409)
        if connection.execute("SELECT 1 FROM team_join_requests WHERE team_user_id=? AND player_user_id=? AND status IN ('pending','trial')", (team_id, player_id)).fetchone():
            return api_error("Você já tem um pedido ativo para esse time.", 409)
        current = now_ts()
        request_id = uuid.uuid4().hex
        connection.execute("INSERT INTO team_join_requests(request_id,team_user_id,player_user_id,status,created_at,updated_at) VALUES(?,?,?,'pending',?,?)", (request_id, team_id, player_id, current, current))
        team_name = team_profile.get("team_name") or account["username"]
        player_name = g.current_user["username"]
        notification_id = insert_notification(connection, team_id, "team_join_request", "Pedido para entrar no elenco", f"{player_name} quer entrar no {team_name}. Abra Administração do time para aceitar direto ou chamar para teste.", team_join_request_id=request_id)
        delivery = connection.execute("SELECT delivered_at FROM notifications WHERE notification_id=?", (notification_id,)).fetchone()
        connection.commit()
        return jsonify(request_id=request_id, status="pending", delivery="immediate" if delivery and delivery["delivered_at"] else "queued"), 201

    @app.get(f"{API_PREFIX}/teams/join-requests")
    @require_auth
    def list_team_join_requests():
        team_id = g.current_user["user_id"]
        if profile_role(team_id) != "team":
            return api_error("Somente contas de time podem revisar pedidos do elenco.", 403)
        rows = get_db().execute("SELECT r.request_id,r.player_user_id,r.status,r.created_at,u.username FROM team_join_requests r JOIN users u ON u.user_id=r.player_user_id WHERE r.team_user_id=? AND r.status IN ('pending','trial') ORDER BY r.created_at", (team_id,)).fetchall()
        items = []
        for row in rows:
            player = read_profile(row["player_user_id"], row["username"])
            items.append({"request_id": row["request_id"], "player": public_profile(player), "status": row["status"], "created_at": iso_time(row["created_at"])})
        return jsonify(requests=items)

    @app.get(f"{API_PREFIX}/teams/join-requests/mine")
    @require_auth
    def list_my_team_join_requests():
        player_id = g.current_user["user_id"]
        if profile_role(player_id) != "player":
            return api_error("Somente jogadores podem consultar seus pedidos de elenco.", 403)
        rows = get_db().execute("SELECT r.request_id,r.team_user_id,r.status,r.created_at,u.username FROM team_join_requests r JOIN users u ON u.user_id=r.team_user_id WHERE r.player_user_id=? AND r.status IN ('pending','trial') ORDER BY r.created_at DESC", (player_id,)).fetchall()
        requests = []
        for row in rows:
            team = read_profile(row["team_user_id"], row["username"])
            requests.append({"request_id": row["request_id"], "team_id": row["team_user_id"], "team_name": team.get("team_name") or row["username"], "status": row["status"], "created_at": iso_time(row["created_at"])})
        return jsonify(requests=requests)

    @app.post(f"{API_PREFIX}/teams/join-requests/<request_id>/respond")
    @require_auth
    def respond_team_join_request(request_id):
        team_id = g.current_user["user_id"]
        if profile_role(team_id) != "team":
            return api_error("Somente o dono do time pode responder a esses pedidos.", 403)
        body = json_object()
        decision = body.get("decision") if body else None
        if decision not in {"accept", "trial", "decline"}:
            return api_error("Escolha aceitar direto, chamar para teste ou recusar.", 400)
        connection = get_db()
        row = connection.execute("SELECT * FROM team_join_requests WHERE request_id=? AND team_user_id=? AND status IN ('pending','trial')", (request_id, team_id)).fetchone()
        if not row:
            return api_error("Pedido não encontrado ou já respondido.", 404)
        player_account = connection.execute("SELECT username FROM users WHERE user_id=?", (row["player_user_id"],)).fetchone()
        player_profile = read_profile(row["player_user_id"], player_account["username"])
        current = now_ts()
        connection.execute("UPDATE notifications SET read_at=? WHERE user_id=? AND team_join_request_id=? AND read_at IS NULL", (current, team_id, request_id))
        if decision == "trial":
            connection.execute("UPDATE team_join_requests SET status='trial',updated_at=? WHERE request_id=?", (current, request_id))
            a, b = sorted((team_id, row["player_user_id"]))
            thread = connection.execute("SELECT thread_id FROM chat_threads WHERE participant_a=? AND participant_b=? AND kind='trial'", (a, b)).fetchone()
            if not thread:
                connection.execute("INSERT INTO chat_threads(thread_id,participant_a,participant_b,kind,created_at) VALUES(?,?,?,'trial',?)", (uuid.uuid4().hex, a, b, current))
            else:
                connection.execute("UPDATE chat_threads SET archived_at=NULL WHERE thread_id=?", (thread["thread_id"],))
            insert_notification(connection, row["player_user_id"], "team_trial", "Convite para teste", f"{g.current_user['username']} quer conversar com você para um teste. A sala já aparece em Amigos → Conversas.", team_join_request_id=request_id)
            connection.commit()
            return jsonify(status="trial", chat_created=True)
        if decision == "decline":
            connection.execute("UPDATE team_join_requests SET status='declined',updated_at=? WHERE request_id=?", (current, request_id))
            connection.execute("UPDATE chat_threads SET archived_at=? WHERE participant_a IN (?,?) AND participant_b IN (?,?) AND kind='trial'", (current, team_id, row["player_user_id"], team_id, row["player_user_id"]))
            insert_notification(connection, row["player_user_id"], "team_join_declined", "Pedido de elenco recusado", f"{g.current_user['username']} não aceitou o pedido de entrada no time.", team_join_request_id=request_id)
            connection.commit()
            return jsonify(status="declined")
        team_account = connection.execute("SELECT username FROM users WHERE user_id=?", (team_id,)).fetchone()
        team_profile = read_profile(team_id, team_account["username"])
        current_members = connection.execute("SELECT COUNT(*) AS n FROM team_memberships WHERE team_user_id=?", (team_id,)).fetchone()["n"]
        if current_members >= int(team_profile.get("roster_limit", 8) or 8):
            connection.rollback()
            return api_error("O elenco ficou cheio antes de confirmar a entrada.", 409)
        membership_type = "multi" if connection.execute("SELECT COUNT(*) AS n FROM team_memberships WHERE player_user_id=? AND membership_type='ofc'", (row["player_user_id"],)).fetchone()["n"] >= 3 else "ofc"
        connection.execute("INSERT INTO team_memberships(team_user_id,player_user_id,membership_type,created_at) VALUES(?,?,?,?)", (team_id, row["player_user_id"], membership_type, current))
        connection.execute("UPDATE team_join_requests SET status='accepted',updated_at=? WHERE request_id=?", (current, request_id))
        memberships = connection.execute("SELECT team_user_id,membership_type FROM team_memberships WHERE player_user_id=?", (row["player_user_id"],)).fetchall()
        player_profile["team_ids"] = [membership["team_user_id"] for membership in memberships]
        player_profile["ofc_team_ids"] = [membership["team_user_id"] for membership in memberships if membership["membership_type"] == "ofc"]
        player_profile["updated_at"] = iso_time(current)
        try:
            write_profile(player_profile)
        except OSError:
            connection.rollback()
            return api_error("Não foi possível atualizar o perfil do jogador.", 500)
        insert_notification(connection, row["player_user_id"], "team_join_accepted", "Entrada no elenco aprovada", f"{team_profile.get('team_name') or team_account['username']} aceitou sua entrada como {membership_type.upper()}.", team_join_request_id=request_id)
        connection.commit()
        return jsonify(status="accepted", membership_type=membership_type)

    @app.post(f"{API_PREFIX}/friends/<friend_id>/chat")
    @require_auth
    def open_friend_chat(friend_id):
        current_user_id = g.current_user["user_id"]
        connection = get_db()
        if not is_friend(connection, current_user_id, friend_id):
            return api_error("Só é possível abrir conversa com um amigo aceito.", 403)
        a, b = sorted((current_user_id, friend_id))
        row = connection.execute("SELECT thread_id FROM chat_threads WHERE participant_a=? AND participant_b=? AND kind='friend'", (a, b)).fetchone()
        if row:
            thread_id = row["thread_id"]
        else:
            thread_id = uuid.uuid4().hex
            connection.execute("INSERT INTO chat_threads(thread_id,participant_a,participant_b,kind,created_at) VALUES(?,?,?,'friend',?)", (thread_id, a, b, now_ts()))
            connection.commit()
        return jsonify(thread_id=thread_id, status="created", messaging_enabled=True)

    @app.post(f"{API_PREFIX}/friends/<friend_id>/game-invites")
    @require_auth
    def invite_friend_to_play(friend_id):
        sender_id = g.current_user["user_id"]
        connection = get_db()
        if not is_friend(connection, sender_id, friend_id):
            return api_error("Só é possível convidar amigos aceitos para jogar.", 403)
        if not rate_limit(f"game-invite:{sender_id}", 30, 3600):
            return api_error("Você enviou muitos convites. Tente mais tarde.", 429)
        target = connection.execute("SELECT username FROM users WHERE user_id=?", (friend_id,)).fetchone()
        if not target:
            return api_error("Amigo não encontrado.", 404)
        invite_id = uuid.uuid4().hex
        current = now_ts()
        try:
            connection.execute("INSERT INTO game_invites(invite_id,sender_id,recipient_id,status,created_at,updated_at) VALUES(?,?,?,'pending',?,?)", (invite_id, sender_id, friend_id, current, current))
            notification_id = insert_notification(connection, friend_id, "game_invite", "Convite para jogar agora", f"{g.current_user['username']} chamou você para jogar agora.", game_invite_id=invite_id)
            delivery = connection.execute("SELECT delivered_at FROM notifications WHERE notification_id=?", (notification_id,)).fetchone()
            connection.commit()
        except sqlite3.IntegrityError:
            connection.rollback()
            return api_error("Já existe um convite pendente para essa pessoa.", 409)
        return jsonify(invite_id=invite_id, status="pending", delivery="immediate" if delivery and delivery["delivered_at"] else "queued"), 201

    @app.post(f"{API_PREFIX}/game-invites/<invite_id>/respond")
    @require_auth
    def respond_game_invite(invite_id):
        body = json_object()
        decision = body.get("decision") if body else None
        if decision not in {"accept", "decline"}:
            return api_error("Escolha aceitar ou recusar.", 400)
        connection = get_db()
        row = connection.execute("SELECT * FROM game_invites WHERE invite_id=? AND recipient_id=? AND status='pending'", (invite_id, g.current_user["user_id"])).fetchone()
        if not row:
            return api_error("Convite não encontrado ou já respondido.", 404)
        current = now_ts()
        status = "accepted" if decision == "accept" else "declined"
        connection.execute("UPDATE game_invites SET status=?,updated_at=? WHERE invite_id=?", (status, current, invite_id))
        connection.execute("UPDATE notifications SET read_at=? WHERE user_id=? AND game_invite_id=? AND read_at IS NULL", (current, g.current_user["user_id"], invite_id))
        result = connection.execute("SELECT username FROM users WHERE user_id=?", (g.current_user["user_id"],)).fetchone()
        insert_notification(connection, row["sender_id"], "game_invite_response", "Resposta ao convite de jogo", f"{result['username'] if result else 'Seu amigo'} {'aceitou' if decision == 'accept' else 'recusou'} seu convite para jogar agora.", game_invite_id=invite_id)
        connection.commit()
        return jsonify(status=status)

    @app.get(f"{API_PREFIX}/chats")
    @require_auth
    def list_chats():
        user_id = g.current_user["user_id"]
        rows = get_db().execute("SELECT t.thread_id,t.kind,t.created_at,CASE WHEN t.participant_a=? THEN t.participant_b ELSE t.participant_a END AS other_id,u.username,(SELECT m.body FROM chat_messages m WHERE m.thread_id=t.thread_id ORDER BY m.created_at DESC LIMIT 1) AS last_message,(SELECT m.created_at FROM chat_messages m WHERE m.thread_id=t.thread_id ORDER BY m.created_at DESC LIMIT 1) AS last_message_at FROM chat_threads t JOIN users u ON u.user_id=CASE WHEN t.participant_a=? THEN t.participant_b ELSE t.participant_a END WHERE (t.participant_a=? OR t.participant_b=?) AND t.archived_at IS NULL ORDER BY COALESCE(last_message_at,t.created_at) DESC", (user_id, user_id, user_id, user_id)).fetchall()
        result = []
        for row in rows:
            profile = read_profile(row["other_id"], row["username"])
            result.append({"thread_id": row["thread_id"], "kind": row["kind"], "created_at": iso_time(row["created_at"]), "other_user": public_profile(profile), "messaging_enabled": row["kind"] == "friend", "last_message": row["last_message"], "last_message_at": iso_time(row["last_message_at"]) if row["last_message_at"] else None})
        return jsonify(chats=result)

    def chat_message_json(row):
        return {"message_id": row["message_id"], "sender_id": row["sender_id"], "sender_username": row["sender_username"], "body": row["body"], "created_at": iso_time(row["created_at"])}

    def accessible_friend_thread(connection, thread_id, user_id):
        row = connection.execute("SELECT thread_id,participant_a,participant_b FROM chat_threads WHERE thread_id=? AND kind='friend' AND archived_at IS NULL AND (participant_a=? OR participant_b=?)", (thread_id, user_id, user_id)).fetchone()
        if not row or not is_friend(connection, row["participant_a"], row["participant_b"]):
            return None
        return row

    @app.get(f"{API_PREFIX}/chats/<thread_id>/messages")
    @require_auth
    def list_chat_messages(thread_id):
        connection = get_db()
        if not accessible_friend_thread(connection, thread_id, g.current_user["user_id"]):
            return api_error("Conversa não encontrada ou sem permissão.", 404)
        rows = connection.execute("SELECT * FROM (SELECT m.message_id,m.sender_id,u.username AS sender_username,m.body,m.created_at FROM chat_messages m JOIN users u ON u.user_id=m.sender_id WHERE m.thread_id=? ORDER BY m.created_at DESC LIMIT 100) ORDER BY created_at ASC", (thread_id,)).fetchall()
        return jsonify(thread_id=thread_id, messages=[chat_message_json(row) for row in rows], retention="mensagens armazenadas no servidor até exclusão da conta")

    @app.post(f"{API_PREFIX}/chats/<thread_id>/messages")
    @require_auth
    def send_chat_message(thread_id):
        body = json_object()
        text = body.get("body") if body else None
        if not isinstance(text, str):
            return api_error("Escreva uma mensagem de texto.", 400)
        text = text.strip()
        if not text or len(text) > 2000:
            return api_error("A mensagem deve ter entre 1 e 2.000 caracteres.", 400)
        connection = get_db()
        if not accessible_friend_thread(connection, thread_id, g.current_user["user_id"]):
            return api_error("Conversa não encontrada ou sem permissão.", 404)
        if not rate_limit(f"chat-send:{g.current_user['user_id']}", 60, 60):
            return api_error("Você enviou mensagens rápido demais. Aguarde um minuto.", 429)
        message_id = uuid.uuid4().hex
        created = now_ts()
        connection.execute("INSERT INTO chat_messages(message_id,thread_id,sender_id,body,created_at) VALUES(?,?,?,?,?)", (message_id, thread_id, g.current_user["user_id"], text, created))
        connection.commit()
        row = connection.execute("SELECT m.message_id,m.sender_id,u.username AS sender_username,m.body,m.created_at FROM chat_messages m JOIN users u ON u.user_id=m.sender_id WHERE m.message_id=?", (message_id,)).fetchone()
        return jsonify(message=chat_message_json(row)), 201

    @app.get(f"{API_PREFIX}/transfers/players")
    @require_auth
    def transfer_player_search():
        if profile_role(g.current_user["user_id"]) != "team":
            return api_error("A busca de transferências é exclusiva para contas de time.", 403)
        query = request.args.get("q", "").strip().casefold()
        if len(query) < 2 or len(query) > 40:
            return jsonify(players=[])
        users = get_db().execute("SELECT user_id,username FROM users ORDER BY username_norm LIMIT 5000").fetchall()
        players = []
        try:
            for account in users:
                profile = read_profile(account["user_id"], account["username"])
                if profile.get("role", "player") != "player":
                    continue
                if get_db().execute("SELECT 1 FROM team_memberships WHERE team_user_id=? AND player_user_id=?", (g.current_user["user_id"], account["user_id"])).fetchone():
                    continue
                searchable = " ".join(str(profile.get(key, "")) for key in ("username", "display_name", "game_username", "position", "platform")).casefold()
                if query in searchable:
                    online_row = get_db().execute("SELECT last_seen_at FROM user_presence WHERE user_id=?", (account["user_id"],)).fetchone()
                    player_data = public_profile(profile)
                    player_data["online"] = bool(online_row and now_ts() - online_row["last_seen_at"] <= 60)
                    players.append(player_data)
                    if len(players) >= 25:
                        break
        except (OSError, ValueError, json.JSONDecodeError):
            return api_error("Não foi possível pesquisar jogadores agora.", 503)
        return jsonify(players=players)

    @app.post(f"{API_PREFIX}/transfers/requests")
    @require_auth
    def create_transfer_request():
        team_id = g.current_user["user_id"]
        if profile_role(team_id) != "team":
            return api_error("Somente um time pode enviar pedido de filiação.", 403)
        body = json_object()
        if not body:
            return api_error("Informe o jogador e o tipo de vínculo.", 400)
        player_id = body.get("player_id")
        membership_type = body.get("membership_type", "ofc")
        if not isinstance(player_id, str) or not PROFILE_USER_ID_RE.fullmatch(player_id):
            return api_error("Jogador inválido.", 400)
        if not isinstance(membership_type, str) or membership_type not in {"ofc", "multi"}:
            return api_error("Escolha vínculo OFC ou Multi.", 400)
        if player_id == team_id:
            return api_error("Não é possível convidar a própria conta.", 400)
        player_account = get_db().execute("SELECT user_id,username FROM users WHERE user_id=?", (player_id,)).fetchone()
        if not player_account:
            return api_error("Jogador não encontrado.", 404)
        try:
            player_profile = read_profile(player_id, player_account["username"])
            team_account = get_db().execute("SELECT username FROM users WHERE user_id=?", (team_id,)).fetchone()
            team_profile = read_profile(team_id, team_account["username"])
        except (OSError, ValueError, json.JSONDecodeError):
            return api_error("Não foi possível ler os perfis agora.", 503)
        if player_profile.get("role", "player") != "player":
            return api_error("Só é possível convidar um perfil de jogador.", 400)
        current_members = get_db().execute("SELECT COUNT(*) AS n FROM team_memberships WHERE team_user_id=?", (team_id,)).fetchone()["n"]
        if current_members >= int(team_profile.get("roster_limit", 8) or 8):
            return api_error("O elenco do time está cheio.", 409)
        connection = get_db()
        if connection.execute("SELECT 1 FROM team_memberships WHERE team_user_id=? AND player_user_id=?", (team_id, player_id)).fetchone():
            return api_error("Esse jogador já está filiado ao seu time.", 409)
        if connection.execute("SELECT 1 FROM transfer_requests WHERE team_user_id=? AND player_user_id=? AND status='pending'", (team_id, player_id)).fetchone():
            return api_error("Já existe um pedido pendente para esse jogador.", 409)
        current = now_ts()
        request_id = uuid.uuid4().hex
        try:
            connection.execute(
                "INSERT INTO transfer_requests(request_id,team_user_id,player_user_id,membership_type,status,created_at,updated_at) VALUES(?,?,?,?,?,?,?)",
                (request_id, team_id, player_id, membership_type, "pending", current, current),
            )
            team_name = team_profile.get("team_name") or team_profile.get("display_name") or team_account["username"]
            notification_id = insert_notification(connection, player_id, "transfer_invite", "Pedido de filiação", f"{team_name} convidou você como {'OFC' if membership_type == 'ofc' else 'Multi'}. Veja e responda em Avisos.", request_id)
            delivery_row = connection.execute("SELECT delivered_at FROM notifications WHERE notification_id=?", (notification_id,)).fetchone()
            delivery = "immediate" if delivery_row and delivery_row["delivered_at"] else "queued"
            connection.commit()
        except sqlite3.IntegrityError:
            connection.rollback()
            return api_error("Já existe um pedido pendente para esse jogador.", 409)
        return jsonify(request_id=request_id, status="pending", delivery=delivery), 201

    @app.get(f"{API_PREFIX}/transfers/requests")
    @require_auth
    def list_transfer_requests():
        if profile_role(g.current_user["user_id"]) != "team":
            return api_error("A lista de transferências é exclusiva para contas de time.", 403)
        rows = get_db().execute(
            "SELECT tr.*,u.username FROM transfer_requests tr JOIN users u ON u.user_id=tr.player_user_id WHERE tr.team_user_id=? ORDER BY tr.created_at DESC LIMIT 100",
            (g.current_user["user_id"],),
        ).fetchall()
        output = []
        for row in rows:
            player = read_profile(row["player_user_id"], row["username"])
            output.append({"request_id": row["request_id"], "player": public_profile(player), "membership_type": row["membership_type"], "status": row["status"], "created_at": iso_time(row["created_at"])})
        return jsonify(requests=output)

    @app.post(f"{API_PREFIX}/transfers/requests/<request_id>/respond")
    @require_auth
    def respond_transfer_request(request_id):
        player_id = g.current_user["user_id"]
        if profile_role(player_id) != "player":
            return api_error("Somente um jogador pode responder a um convite de filiação.", 403)
        body = json_object()
        decision = body.get("decision") if body else None
        if not isinstance(decision, str) or decision not in {"accept", "decline"}:
            return api_error("Escolha aceitar ou recusar o convite.", 400)
        connection = get_db()
        request_row = connection.execute(
            "SELECT * FROM transfer_requests WHERE request_id=? AND player_user_id=? AND status='pending'",
            (request_id, player_id),
        ).fetchone()
        if not request_row:
            return api_error("Convite não encontrado ou já respondido.", 404)
        player_account = connection.execute("SELECT username FROM users WHERE user_id=?", (player_id,)).fetchone()
        try:
            player_profile = read_profile(player_id, player_account["username"])
            team_account = connection.execute("SELECT username FROM users WHERE user_id=?", (request_row["team_user_id"],)).fetchone()
            team_profile = read_profile(request_row["team_user_id"], team_account["username"])
        except (OSError, ValueError, json.JSONDecodeError):
            return api_error("Não foi possível ler os perfis agora.", 503)
        current = now_ts()
        if decision == "accept":
            if connection.execute("SELECT 1 FROM team_memberships WHERE team_user_id=? AND player_user_id=?", (request_row["team_user_id"], player_id)).fetchone():
                return api_error("Você já está filiado a esse time.", 409)
            current_members = connection.execute("SELECT COUNT(*) AS n FROM team_memberships WHERE team_user_id=?", (request_row["team_user_id"],)).fetchone()["n"]
            if current_members >= int(team_profile.get("roster_limit", 8) or 8):
                return api_error("O elenco do time ficou cheio antes da aceitação.", 409)
            accepted_type = request_row["membership_type"]
            if accepted_type == "ofc":
                ofc_count = connection.execute("SELECT COUNT(*) AS n FROM team_memberships WHERE player_user_id=? AND membership_type='ofc'", (player_id,)).fetchone()["n"]
                if ofc_count >= 3:
                    accepted_type = "multi"
            connection.execute("INSERT INTO team_memberships(team_user_id,player_user_id,membership_type,created_at) VALUES(?,?,?,?)", (request_row["team_user_id"], player_id, accepted_type, current))
            team_ids = list(dict.fromkeys((player_profile.get("team_ids") or []) + [request_row["team_user_id"]]))
            ofc_ids = list(dict.fromkeys(player_profile.get("ofc_team_ids") or []))
            if accepted_type == "ofc":
                ofc_ids.append(request_row["team_user_id"])
            player_profile.update({"team_ids": team_ids, "ofc_team_ids": ofc_ids, "updated_at": iso_time(current)})
            try:
                write_profile(player_profile)
            except OSError:
                connection.rollback()
                return api_error("Não foi possível salvar a filiação agora.", 500)
            status = "accepted"
            title = "Convite aceito"
            message = f"{player_profile.get('display_name', player_account['username'])} aceitou o convite de filiação como {'OFC' if accepted_type == 'ofc' else 'Multi'}."
        else:
            status = "declined"
            title = "Convite recusado"
            message = f"{player_profile.get('display_name', player_account['username'])} recusou o convite de filiação."
        connection.execute("UPDATE transfer_requests SET status=?,updated_at=? WHERE request_id=?", (status, current, request_id))
        connection.execute("UPDATE notifications SET read_at=? WHERE user_id=? AND transfer_request_id=? AND read_at IS NULL", (current, player_id, request_id))
        insert_notification(connection, request_row["team_user_id"], "transfer_response", title, message, request_id)
        connection.commit()
        return jsonify(request_id=request_id, status=status)

    @app.get(f"{API_PREFIX}/notifications")
    @require_auth
    def get_notifications():
        user_id = g.current_user["user_id"]
        connection = get_db()
        current = now_ts()
        connection.execute("INSERT INTO user_presence(user_id,last_seen_at) VALUES(?,?) ON CONFLICT(user_id) DO UPDATE SET last_seen_at=excluded.last_seen_at", (user_id, current))
        connection.execute("UPDATE notifications SET delivered_at=? WHERE user_id=? AND delivered_at IS NULL", (current, user_id))
        rows = connection.execute("SELECT * FROM notifications WHERE user_id=? ORDER BY created_at DESC LIMIT 100", (user_id,)).fetchall()
        unread = connection.execute("SELECT COUNT(*) AS n FROM notifications WHERE user_id=? AND read_at IS NULL", (user_id,)).fetchone()["n"]
        connection.commit()
        return jsonify(notifications=[notification_json(row) for row in rows], unread_count=unread)

    @app.post(f"{API_PREFIX}/notifications/<notification_id>/read")
    @require_auth
    def mark_notification_read(notification_id):
        current = now_ts()
        cursor = get_db().execute("UPDATE notifications SET read_at=COALESCE(read_at,?) WHERE notification_id=? AND user_id=?", (current, notification_id, g.current_user["user_id"]))
        get_db().commit()
        if not cursor.rowcount:
            return api_error("Aviso não encontrado.", 404)
        return jsonify(read=True)

    @app.get(f"{API_PREFIX}/profiles/<user_id>")
    @require_auth
    def get_public_profile(user_id):
        user = get_db().execute("SELECT user_id,username FROM users WHERE user_id=?", (user_id,)).fetchone()
        if not user:
            return api_error("Perfil não encontrado.", 404)
        try:
            profile = read_profile(user["user_id"], user["username"])
        except (OSError, ValueError, json.JSONDecodeError):
            return api_error("Não foi possível ler esse perfil agora.", 503)
        result = public_profile(profile)
        if profile.get("role") == "team":
            roster_rows = get_db().execute("SELECT u.user_id,u.username FROM team_memberships m JOIN users u ON u.user_id=m.player_user_id WHERE m.team_user_id=? ORDER BY u.username_norm", (user_id,)).fetchall()
            result["roster"] = [public_profile(read_profile(row["user_id"], row["username"])) for row in roster_rows]
            result["roster_count"] = len(roster_rows)
            result["roster_limit"] = int(profile.get("roster_limit", 8) or 8)
            result["is_full"] = result["roster_count"] >= result["roster_limit"]
            created = profile.get("team_created_at")
            if created:
                try:
                    result["team_age_days"] = max(0, int((now_ts() - datetime.fromisoformat(created.replace("Z", "+00:00")).timestamp()) / 86400))
                except (ValueError, AttributeError):
                    result["team_age_days"] = 0
        else:
            rows = get_db().execute("SELECT m.team_user_id,m.membership_type,u.username FROM team_memberships m JOIN users u ON u.user_id=m.team_user_id WHERE m.player_user_id=? ORDER BY u.username_norm", (user_id,)).fetchall()
            result["teams"] = []
            for row in rows:
                team_profile = read_profile(row["team_user_id"], row["username"])
                result["teams"].append({"user_id": row["team_user_id"], "team_name": team_profile.get("team_name") or row["username"], "membership_type": row["membership_type"], "avatar_url": public_profile(team_profile)["avatar_url"]})
        return jsonify(profile=result)

    @app.get(f"{API_PREFIX}/profiles/<user_id>/media/<kind>")
    @require_auth
    def get_profile_media(user_id, kind):
        if not PROFILE_USER_ID_RE.fullmatch(user_id) or kind not in {"avatar", "banner", "proof"}:
            return api_error("Imagem de perfil não encontrada.", 404)
        directory = Path(app.config["PROFILE_DIR"])
        matches = list(directory.glob(f"{user_id}-{kind}.*"))
        if not matches or matches[0].suffix.lower() not in {".png", ".jpg", ".webp"}:
            return api_error("Imagem de perfil não encontrada.", 404)
        mimetype = {".png": "image/png", ".jpg": "image/jpeg", ".webp": "image/webp"}[matches[0].suffix.lower()]
        return send_file(matches[0], mimetype=mimetype, conditional=True, max_age=0)

    @app.get(f"{API_PREFIX}/rankings/top-gk")
    @require_auth
    def get_top_goalkeepers():
        season = request.args.get("season", datetime.now(timezone.utc).strftime("%Y-%m"))
        platform = request.args.get("platform", "Mobile")
        if not isinstance(season, str) or not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", season):
            return api_error("Informe uma temporada no formato AAAA-MM.", 400)
        if platform not in {"Mobile", "Console", "PC"}:
            return api_error("Plataforma inválida.", 400)
        rows = get_db().execute(
            "SELECT s.user_id,s.saves,u.username FROM goalkeeper_season_totals s JOIN users u ON u.user_id=s.user_id WHERE s.season=? AND s.platform=? ORDER BY s.saves DESC,u.username_norm LIMIT 100",
            (season, platform),
        ).fetchall()
        entries = []
        for row in rows:
            profile = read_profile(row["user_id"], row["username"])
            entries.append({"user_id": row["user_id"], "username": row["username"], "display_name": profile.get("display_name") or row["username"], "platform": platform, "saves": row["saves"]})
        return jsonify(season=season, platform=platform, entries=entries, basis="defesas mensais confirmadas pela administração")

    @app.post(f"{API_PREFIX}/admin/top-gk")
    @require_auth
    @admin_required
    def set_top_goalkeeper_total():
        body = json_object()
        if not body:
            return api_error("Informe jogador, temporada, defesas e referência da conferência.", 400)
        username = body.get("username")
        season = body.get("season")
        source_note = body.get("source_note")
        try:
            saves = int(body.get("saves"))
        except (TypeError, ValueError):
            return api_error("O total de defesas deve ser um número inteiro.", 400)
        if not isinstance(username, str) or not USERNAME_RE.fullmatch(username):
            return api_error("Informe o nick único do site do jogador.", 400)
        if not isinstance(season, str) or not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", season):
            return api_error("Informe a temporada no formato AAAA-MM.", 400)
        if not 0 <= saves <= 1000000:
            return api_error("O total de defesas deve ficar entre 0 e 1.000.000.", 400)
        if not isinstance(source_note, str) or not 4 <= len(source_note.strip()) <= 240:
            return api_error("Descreva a referência usada para conferir as defesas (4–240 caracteres).", 400)
        account = get_db().execute("SELECT user_id,username FROM users WHERE username_norm=?", (username.casefold(),)).fetchone()
        if not account:
            return api_error("Jogador não encontrado.", 404)
        profile = read_profile(account["user_id"], account["username"])
        if profile.get("role") != "player" or profile.get("position") != "GK":
            return api_error("O perfil precisa ser de jogador e estar marcado como GK.", 400)
        platform = profile.get("platform")
        if platform not in {"Mobile", "Console", "PC"}:
            return api_error("O jogador precisa ter uma plataforma válida no perfil.", 400)
        current = now_ts()
        get_db().execute(
            "INSERT INTO goalkeeper_season_totals(stat_id,user_id,season,platform,saves,source_note,confirmed_by,confirmed_at) VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(user_id,season) DO UPDATE SET platform=excluded.platform,saves=excluded.saves,source_note=excluded.source_note,confirmed_by=excluded.confirmed_by,confirmed_at=excluded.confirmed_at",
            (uuid.uuid4().hex, account["user_id"], season, platform, saves, source_note.strip(), g.current_user["user_id"], current),
        )
        get_db().commit()
        return jsonify(confirmed=True, username=account["username"], season=season, platform=platform, saves=saves), 201

    @app.get(f"{API_PREFIX}/admin/status")
    @require_auth
    def admin_status():
        user_id = g.current_user["user_id"]
        configured = bool(app.config.get("RSS_OWNER_USERNAME", "").strip() or app.config.get("RSS_ADMIN_USERNAME", "").strip())
        return jsonify(is_admin=is_admin(user_id), is_owner=is_owner(user_id), owner_configured=configured)

    @app.get(f"{API_PREFIX}/admin/accounts")
    @require_auth
    @admin_required
    def search_admin_accounts():
        query = request.args.get("q", "").strip().casefold()
        if len(query) < 2 or len(query) > 40:
            return jsonify(accounts=[])
        rows = get_db().execute("SELECT user_id,username FROM users ORDER BY username_norm LIMIT 5000").fetchall()
        accounts = []
        for row in rows:
            if query not in row["username"].casefold():
                continue
            profile = read_profile(row["user_id"], row["username"])
            accounts.append({"user_id": row["user_id"], "username": row["username"], "display_name": profile.get("display_name", row["username"]), "role": profile.get("role", "player"), "is_admin": is_admin(row["user_id"])})
            if len(accounts) >= 30:
                break
        return jsonify(accounts=accounts)

    @app.get(f"{API_PREFIX}/admin/admins")
    @require_auth
    @owner_required
    def list_admin_accounts():
        rows = get_db().execute("SELECT a.user_id,u.username,a.created_at FROM admin_accounts a JOIN users u ON u.user_id=a.user_id ORDER BY u.username_norm").fetchall()
        return jsonify(admins=[{"user_id": row["user_id"], "username": row["username"], "created_at": iso_time(row["created_at"])} for row in rows])

    @app.post(f"{API_PREFIX}/admin/admins")
    @require_auth
    @owner_required
    def grant_admin():
        body = json_object()
        username = body.get("username") if body else None
        if not isinstance(username, str) or not USERNAME_RE.fullmatch(username):
            return api_error("Informe o nome de usuário da conta existente.", 400)
        connection = get_db()
        account = connection.execute("SELECT user_id,username FROM users WHERE username_norm=?", (username.casefold(),)).fetchone()
        if not account:
            return api_error("A conta ainda não existe. Peça para ela se cadastrar primeiro.", 404)
        if is_owner(account["user_id"]):
            return api_error("A conta proprietária já possui acesso administrativo.", 409)
        try:
            connection.execute("INSERT INTO admin_accounts(user_id,granted_by,created_at) VALUES(?,?,?)", (account["user_id"], g.current_user["user_id"], now_ts()))
            insert_notification(connection, account["user_id"], "admin_granted", "Acesso administrativo concedido", "Sua conta recebeu permissões de administração no RSS Companion.")
            connection.commit()
        except sqlite3.IntegrityError:
            connection.rollback()
            return api_error("Essa conta já é administradora.", 409)
        return jsonify(granted=True, username=account["username"]), 201

    @app.delete(f"{API_PREFIX}/admin/admins/<user_id>")
    @require_auth
    @owner_required
    def revoke_admin(user_id):
        if is_owner(user_id):
            return api_error("A conta proprietária não pode ser removida da Administração.", 400)
        connection = get_db()
        row = connection.execute("SELECT username FROM users WHERE user_id=?", (user_id,)).fetchone()
        cursor = connection.execute("DELETE FROM admin_accounts WHERE user_id=?", (user_id,))
        connection.commit()
        if not cursor.rowcount:
            return api_error("Administrador não encontrado.", 404)
        if row:
            insert_notification(connection, user_id, "admin_revoked", "Acesso administrativo removido", "Sua conta não possui mais permissões de administração.")
            connection.commit()
        return jsonify(revoked=True)

    @app.post(f"{API_PREFIX}/reports")
    @require_auth
    def submit_report():
        if not rate_limit(f"report:{g.current_user['user_id']}", 10, 3600):
            return api_error("Você enviou muitas denúncias. Tente mais tarde.", 429)
        body = json_object()
        target_id = body.get("target_user_id") if body else None
        reason = body.get("reason") if body else None
        category = body.get("category", "perfil") if body else "perfil"
        if not isinstance(target_id, str) or not PROFILE_USER_ID_RE.fullmatch(target_id) or target_id == g.current_user["user_id"]:
            return api_error("Selecione uma conta válida para denunciar.", 400)
        if not isinstance(reason, str) or not 8 <= len(reason.strip()) <= 1000:
            return api_error("Explique a denúncia em 8 a 1000 caracteres.", 400)
        if not isinstance(category, str) or category not in {"perfil", "amistoso", "campeonato", "conduta", "outro"}:
            return api_error("Selecione uma categoria válida.", 400)
        connection = get_db()
        target = connection.execute("SELECT username FROM users WHERE user_id=?", (target_id,)).fetchone()
        if not target:
            return api_error("Conta não encontrada.", 404)
        report_id = uuid.uuid4().hex
        current = now_ts()
        connection.execute("INSERT INTO reports(report_id,reporter_id,target_user_id,category,reason,status,created_at) VALUES(?,?,?,?,?,'pending',?)", (report_id, g.current_user["user_id"], target_id, category, reason.strip(), current))
        for admin_id in admin_recipient_ids(connection):
            insert_notification(connection, admin_id, "new_report", "Nova denúncia para revisão", f"Uma denúncia ({category}) aguarda análise na Administração.")
        connection.commit()
        return jsonify(report_id=report_id, status="pending"), 201

    @app.get(f"{API_PREFIX}/admin/reports")
    @require_auth
    @admin_required
    def list_reports():
        rows = get_db().execute("SELECT r.*,reporter.username AS reporter_name,target.username AS target_name FROM reports r JOIN users reporter ON reporter.user_id=r.reporter_id JOIN users target ON target.user_id=r.target_user_id WHERE r.status='pending' ORDER BY r.created_at LIMIT 200").fetchall()
        return jsonify(reports=[{"report_id": row["report_id"], "reporter": row["reporter_name"], "target_user_id": row["target_user_id"], "target_username": row["target_name"], "category": row["category"], "reason": row["reason"], "created_at": iso_time(row["created_at"])} for row in rows])

    @app.post(f"{API_PREFIX}/admin/reports/<report_id>/resolve")
    @require_auth
    @admin_required
    def resolve_report(report_id):
        body = json_object()
        decision = body.get("decision") if body else None
        if decision not in {"dismiss", "ban"}:
            return api_error("Escolha arquivar ou banir a conta denunciada.", 400)
        connection = get_db()
        report = connection.execute("SELECT * FROM reports WHERE report_id=? AND status='pending'", (report_id,)).fetchone()
        if not report:
            return api_error("Denúncia não encontrada ou já revisada.", 404)
        current = now_ts()
        resolution = "dismissed"
        if decision == "ban":
            try:
                days = int(body.get("days"))
            except (TypeError, ValueError):
                return api_error("Informe por quantos dias suspender a conta (1 a 365).", 400)
            if not 1 <= days <= 365:
                return api_error("A suspensão deve ficar entre 1 e 365 dias.", 400)
            target = connection.execute("SELECT username FROM users WHERE user_id=?", (report["target_user_id"],)).fetchone()
            connection.execute("INSERT INTO user_bans(user_id,banned_by,reason,created_at,expires_at) VALUES(?,?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET banned_by=excluded.banned_by,reason=excluded.reason,created_at=excluded.created_at,expires_at=excluded.expires_at", (report["target_user_id"], g.current_user["user_id"], report["reason"], current, current + days * 86400))
            insert_notification(connection, report["target_user_id"], "temporary_ban", "Suspensão temporária", f"Sua conta foi suspensa por {days} dias após revisão de uma denúncia.")
            resolution = f"ban:{days}"
        connection.execute("UPDATE reports SET status=?,reviewed_by=?,reviewed_at=?,resolution=? WHERE report_id=?", ("resolved" if decision == "ban" else "dismissed", g.current_user["user_id"], current, resolution, report_id))
        insert_notification(connection, report["reporter_id"], "report_reviewed", "Denúncia revisada", "A equipe concluiu a análise da denúncia enviada por você.")
        connection.commit()
        return jsonify(status=resolution)

    @app.post(f"{API_PREFIX}/admin/bans")
    @require_auth
    @admin_required
    def create_ban():
        body = json_object()
        target_id = body.get("user_id") if body else None
        reason = body.get("reason") if body else None
        try:
            days = int(body.get("days")) if body else 0
        except (TypeError, ValueError):
            days = 0
        if not isinstance(target_id, str) or not PROFILE_USER_ID_RE.fullmatch(target_id) or not isinstance(reason, str) or len(reason.strip()) < 5 or not 1 <= days <= 365:
            return api_error("Informe usuário, motivo e duração de 1 a 365 dias.", 400)
        if is_owner(target_id) or (is_admin(target_id) and not is_owner(g.current_user["user_id"])):
            return api_error("Somente a conta proprietária pode suspender outra conta administrativa.", 403)
        connection = get_db()
        if not connection.execute("SELECT 1 FROM users WHERE user_id=?", (target_id,)).fetchone():
            return api_error("Conta não encontrada.", 404)
        current = now_ts()
        connection.execute("INSERT INTO user_bans(user_id,banned_by,reason,created_at,expires_at) VALUES(?,?,?,?,?) ON CONFLICT(user_id) DO UPDATE SET banned_by=excluded.banned_by,reason=excluded.reason,created_at=excluded.created_at,expires_at=excluded.expires_at", (target_id, g.current_user["user_id"], reason.strip(), current, current + days * 86400))
        insert_notification(connection, target_id, "temporary_ban", "Suspensão temporária", f"Sua conta foi suspensa por {days} dias após revisão administrativa.")
        connection.commit()
        return jsonify(banned=True, expires_at=iso_time(current + days * 86400))

    @app.post(f"{API_PREFIX}/admin/tournaments")
    @require_auth
    @admin_required
    def create_tournament():
        body = json_object()
        if not body:
            return api_error("Informe os dados do campeonato.", 400)
        name = body.get("name")
        mode = body.get("mode")
        has_groups = body.get("has_groups")
        eligibility = body.get("eligibility", "all")
        if not isinstance(name, str) or not 3 <= len(name.strip()) <= 80:
            return api_error("O nome deve ter entre 3 e 80 caracteres.", 400)
        if mode not in {"x1", "teams"} or not isinstance(has_groups, bool) or eligibility not in {"all", "manual"}:
            return api_error("Formato, fase de grupos ou elegibilidade inválidos.", 400)
        group_count = body.get("group_count")
        if has_groups:
            try:
                group_count = int(group_count)
            except (TypeError, ValueError):
                return api_error("Informe quantos grupos terá o campeonato.", 400)
            if not 2 <= group_count <= 32:
                return api_error("O campeonato deve ter de 2 a 32 grupos.", 400)
        else:
            group_count = None
        allowed_usernames = body.get("allowed_usernames", [])
        if not isinstance(allowed_usernames, list) or len(allowed_usernames) > 256 or any(not isinstance(name, str) or not USERNAME_RE.fullmatch(name) for name in allowed_usernames):
            return api_error("A lista manual deve conter até 256 nomes de usuário válidos.", 400)
        allowed_ids = []
        connection = get_db()
        if eligibility == "manual":
            if not allowed_usernames:
                return api_error("Adicione ao menos uma conta permitida para a lista manual.", 400)
            for username in allowed_usernames:
                account = connection.execute("SELECT user_id FROM users WHERE username_norm=?", (username.casefold(),)).fetchone()
                if not account:
                    return api_error(f"A conta {username} não existe.", 404)
                if profile_role(account["user_id"]) != ("player" if mode == "x1" else "team"):
                    return api_error(f"A conta {username} não corresponde ao formato escolhido.", 400)
                allowed_ids.append(account["user_id"])
        tournament_id = uuid.uuid4().hex
        current = now_ts()
        connection.execute("INSERT INTO tournaments(tournament_id,name,mode,has_groups,group_count,eligibility,allowed_ids_json,created_by,created_at) VALUES(?,?,?,?,?,?,?,?,?)", (tournament_id, name.strip(), mode, int(has_groups), group_count, eligibility, json.dumps(allowed_ids), g.current_user["user_id"], current))
        eligible = connection.execute("SELECT user_id FROM users").fetchall()
        for account in eligible:
            user_role = profile_role(account["user_id"])
            if user_role != ("player" if mode == "x1" else "team"):
                continue
            if eligibility == "manual" and account["user_id"] not in allowed_ids:
                continue
            insert_notification(connection, account["user_id"], "tournament_created", "Novo campeonato oficial", f"{name.strip()} foi criado. Abra Campeonatos Oficiais para ver os detalhes.")
        connection.commit()
        return jsonify(tournament_id=tournament_id, status="open"), 201

    @app.get(f"{API_PREFIX}/tournaments")
    @require_auth
    def list_tournaments():
        role = profile_role(g.current_user["user_id"])
        mode = "x1" if role == "player" else "teams"
        rows = get_db().execute("SELECT * FROM tournaments WHERE status='open' AND mode=? ORDER BY created_at DESC LIMIT 100", (mode,)).fetchall()
        items = []
        for row in rows:
            allowed = json.loads(row["allowed_ids_json"] or "[]")
            eligible = row["eligibility"] == "all" or g.current_user["user_id"] in allowed
            entries = get_db().execute("SELECT COUNT(*) AS n FROM tournament_entries WHERE tournament_id=?", (row["tournament_id"],)).fetchone()["n"]
            items.append({"tournament_id": row["tournament_id"], "name": row["name"], "mode": row["mode"], "has_groups": bool(row["has_groups"]), "group_count": row["group_count"], "eligibility": row["eligibility"], "eligible": eligible, "entry_count": entries, "created_at": iso_time(row["created_at"])})
        return jsonify(tournaments=items)

    @app.post(f"{API_PREFIX}/tournaments/<tournament_id>/join")
    @require_auth
    def join_tournament(tournament_id):
        user_id = g.current_user["user_id"]
        row = get_db().execute("SELECT * FROM tournaments WHERE tournament_id=? AND status='open'", (tournament_id,)).fetchone()
        if not row:
            return api_error("Campeonato não encontrado ou encerrado.", 404)
        role = profile_role(user_id)
        if row["mode"] == "x1" and role != "player" or row["mode"] == "teams" and role != "team":
            return api_error("Este campeonato não aparece para esse tipo de conta.", 403)
        allowed = json.loads(row["allowed_ids_json"] or "[]")
        if row["eligibility"] == "manual" and user_id not in allowed:
            return api_error("Sua conta não está na lista permitida.", 403)
        try:
            get_db().execute("INSERT INTO tournament_entries(entry_id,tournament_id,participant_id,created_at) VALUES(?,?,?,?)", (uuid.uuid4().hex, tournament_id, user_id, now_ts()))
            get_db().commit()
        except sqlite3.IntegrityError:
            get_db().rollback()
            return api_error("Sua conta já está inscrita.", 409)
        return jsonify(joined=True), 201

    @app.post(f"{API_PREFIX}/devices")
    @require_auth
    def register_device():
        body = json_object()
        if not body:
            return api_error("Envie os dados do aparelho em JSON.", 400)
        device_id, public_key = body.get("device_id"), body.get("public_key")
        label = body.get("label", "")
        if not isinstance(device_id, str) or not DEVICE_ID_RE.fullmatch(device_id):
            return api_error("Identificador de aparelho inválido.", 400)
        if not isinstance(public_key, str) or not 32 <= len(public_key) <= 4096 or not ENCODED_RE.fullmatch(public_key):
            return api_error("Chave pública inválida.", 400)
        if not isinstance(label, str) or len(label) > 48:
            return api_error("Nome do aparelho longo demais.", 400)
        connection = get_db()
        owner = connection.execute("SELECT user_id,revoked_at FROM devices WHERE device_id=?", (device_id,)).fetchone()
        if owner and owner["user_id"] != g.current_user["user_id"]:
            return api_error("Esse identificador já pertence a outro aparelho.", 409)
        active_count = connection.execute(
            "SELECT COUNT(*) AS n FROM devices WHERE user_id=? AND revoked_at IS NULL",
            (g.current_user["user_id"],),
        ).fetchone()["n"]
        if (not owner or owner["revoked_at"] is not None) and active_count >= MAX_DEVICES_PER_USER:
            return api_error("Limite de cinco aparelhos por conta.", 409)
        current = now_ts()
        connection.execute(
            "INSERT INTO devices(device_id,user_id,label,public_key,created_at,last_seen_at,revoked_at) VALUES(?,?,?,?,?,?,NULL) "
            "ON CONFLICT(device_id) DO UPDATE SET label=excluded.label,public_key=excluded.public_key,last_seen_at=excluded.last_seen_at,revoked_at=NULL",
            (device_id, g.current_user["user_id"], label.strip(), public_key, current, current),
        )
        connection.commit()
        return jsonify(device_id=device_id, registered=True), 201

    @app.get(f"{API_PREFIX}/devices")
    @require_auth
    def list_devices():
        rows = get_db().execute(
            "SELECT device_id,label,created_at,last_seen_at FROM devices WHERE user_id=? AND revoked_at IS NULL ORDER BY created_at",
            (g.current_user["user_id"],),
        ).fetchall()
        return jsonify(devices=[dict(row) for row in rows])

    @app.delete(f"{API_PREFIX}/devices/<device_id>")
    @require_auth
    def revoke_device(device_id):
        connection = get_db()
        row = active_device(connection, g.current_user["user_id"], device_id)
        if not row:
            return api_error("Aparelho não encontrado.", 404)
        current = now_ts()
        connection.execute("UPDATE devices SET revoked_at=? WHERE device_id=?", (current, device_id))
        connection.execute("DELETE FROM inbox WHERE recipient_device_id=? OR sender_device_id=?", (device_id, device_id))
        connection.execute("DELETE FROM signals WHERE recipient_device_id=? OR sender_device_id=?", (device_id, device_id))
        connection.commit()
        return jsonify(revoked=True)

    @app.post(f"{API_PREFIX}/devices/<device_id>/heartbeat")
    @require_auth
    def heartbeat(device_id):
        connection = get_db()
        if not active_device(connection, g.current_user["user_id"], device_id):
            return api_error("Aparelho não registrado.", 403)
        current = now_ts()
        connection.execute("UPDATE devices SET last_seen_at=? WHERE device_id=?", (current, device_id))
        connection.commit()
        return jsonify(online=True, seen_at=iso_time(current))

    @app.post(f"{API_PREFIX}/friends/requests")
    @require_auth
    def send_friend_request():
        if not rate_limit(f"friend-request:{g.current_user['user_id']}", 30, 3600):
            return api_error("Você enviou muitos pedidos de amizade. Tente depois.", 429)
        body = json_object()
        username = body.get("username") if body else None
        if not isinstance(username, str) or not USERNAME_RE.fullmatch(username):
            return api_error("Informe um nome de usuário válido.", 400)
        connection = get_db()
        recipient = connection.execute("SELECT user_id,username FROM users WHERE username_norm=?", (username.casefold(),)).fetchone()
        if not recipient:
            return api_error("Conta não encontrada.", 404)
        sender_id, recipient_id = g.current_user["user_id"], recipient["user_id"]
        if sender_id == recipient_id or is_friend(connection, sender_id, recipient_id):
            return api_error("Esse pedido não pode ser enviado.", 409)
        pending_reverse = connection.execute(
            "SELECT request_id FROM friend_requests WHERE sender_id=? AND recipient_id=? AND status='pending'",
            (recipient_id, sender_id),
        ).fetchone()
        current = now_ts()
        if pending_reverse:
            request_id = pending_reverse["request_id"]
            connection.execute("UPDATE friend_requests SET status='accepted',updated_at=? WHERE request_id=?", (current, request_id))
            connection.execute("UPDATE notifications SET read_at=? WHERE user_id=? AND friend_request_id=? AND read_at IS NULL", (current, sender_id, request_id))
            a, b = sorted((sender_id, recipient_id))
            connection.execute("INSERT OR IGNORE INTO friendships(user_a,user_b,created_at) VALUES(?,?,?)", (a, b, current))
            insert_notification(connection, recipient_id, "friend_request_accepted", "Pedido de amizade aceito", f"{g.current_user['username']} aceitou seu pedido de amizade.", friend_request_id=request_id)
            connection.commit()
            return jsonify(accepted=True, friend={"id": recipient_id, "username": recipient["username"]}), 200
        request_id = uuid.uuid4().hex
        try:
            connection.execute(
                "INSERT INTO friend_requests(request_id,sender_id,recipient_id,status,created_at,updated_at) VALUES(?,?,?,'pending',?,?)",
                (request_id, sender_id, recipient_id, current, current),
            )
            insert_notification(connection, recipient_id, "friend_request", "Pedido de amizade", f"{g.current_user['username']} quer adicionar você como amigo.", friend_request_id=request_id)
            connection.commit()
        except sqlite3.IntegrityError:
            return api_error("Já existe um pedido pendente entre essas contas.", 409)
        return jsonify(request_id=request_id, status="pending"), 201

    @app.get(f"{API_PREFIX}/friends/requests")
    @require_auth
    def get_friend_requests():
        user_id = g.current_user["user_id"]
        rows = get_db().execute(
            "SELECT r.request_id,r.sender_id,u.username,r.created_at FROM friend_requests r "
            "JOIN users u ON u.user_id=r.sender_id WHERE r.recipient_id=? AND r.status='pending' ORDER BY r.created_at",
            (user_id,),
        ).fetchall()
        return jsonify(requests=[{"request_id": row["request_id"], "user": {"id": row["sender_id"], "username": row["username"]}, "created_at": iso_time(row["created_at"])} for row in rows])

    @app.post(f"{API_PREFIX}/friends/requests/<request_id>/accept")
    @require_auth
    def accept_friend_request(request_id):
        connection = get_db()
        current_user_id = g.current_user["user_id"]
        row = connection.execute(
            "SELECT sender_id,recipient_id FROM friend_requests WHERE request_id=? AND recipient_id=? AND status='pending'",
            (request_id, current_user_id),
        ).fetchone()
        if not row:
            return api_error("Pedido não encontrado.", 404)
        current = now_ts()
        a, b = sorted((row["sender_id"], row["recipient_id"]))
        connection.execute("UPDATE friend_requests SET status='accepted',updated_at=? WHERE request_id=?", (current, request_id))
        connection.execute("UPDATE notifications SET read_at=? WHERE user_id=? AND friend_request_id=? AND read_at IS NULL", (current, current_user_id, request_id))
        connection.execute("INSERT OR IGNORE INTO friendships(user_a,user_b,created_at) VALUES(?,?,?)", (a, b, current))
        sender = connection.execute("SELECT username FROM users WHERE user_id=?", (row["sender_id"],)).fetchone()
        insert_notification(connection, row["sender_id"], "friend_request_accepted", "Pedido de amizade aceito", f"{sender['username'] if sender else 'A pessoa'} aceitou seu pedido de amizade.", friend_request_id=request_id)
        connection.commit()
        friend = connection.execute("SELECT user_id,username FROM users WHERE user_id=?", (row["sender_id"],)).fetchone()
        return jsonify(accepted=True, friend={"id": friend["user_id"], "username": friend["username"]})

    @app.post(f"{API_PREFIX}/friends/requests/<request_id>/decline")
    @require_auth
    def decline_friend_request(request_id):
        connection = get_db()
        current = now_ts()
        request_row = connection.execute("SELECT sender_id FROM friend_requests WHERE request_id=? AND recipient_id=? AND status='pending'", (request_id, g.current_user["user_id"])).fetchone()
        if not request_row:
            return api_error("Pedido não encontrado.", 404)
        connection.execute("UPDATE friend_requests SET status='declined',updated_at=? WHERE request_id=?", (current, request_id))
        connection.execute("UPDATE notifications SET read_at=? WHERE user_id=? AND friend_request_id=? AND read_at IS NULL", (current, g.current_user["user_id"], request_id))
        insert_notification(connection, request_row["sender_id"], "friend_request_declined", "Pedido de amizade recusado", f"{g.current_user['username']} recusou seu pedido de amizade.", friend_request_id=request_id)
        connection.commit()
        return jsonify(declined=True)

    @app.delete(f"{API_PREFIX}/friends/requests/<request_id>")
    @require_auth
    def cancel_friend_request(request_id):
        connection = get_db()
        cursor = connection.execute(
            "UPDATE friend_requests SET status='cancelled',updated_at=? WHERE request_id=? AND sender_id=? AND status='pending'",
            (now_ts(), request_id, g.current_user["user_id"]),
        )
        connection.commit()
        if cursor.rowcount == 0:
            return api_error("Pedido não encontrado.", 404)
        return jsonify(cancelled=True)

    @app.get(f"{API_PREFIX}/friends")
    @require_auth
    def list_friends():
        connection = get_db()
        user_id = g.current_user["user_id"]
        rows = connection.execute(
            "SELECT u.user_id,u.username FROM friendships f JOIN users u ON u.user_id=CASE WHEN f.user_a=? THEN f.user_b ELSE f.user_a END "
            "WHERE f.user_a=? OR f.user_b=? ORDER BY u.username_norm",
            (user_id, user_id, user_id),
        ).fetchall()
        current = now_ts()
        friends = []
        for row in rows:
            online = connection.execute(
                "SELECT 1 FROM devices WHERE user_id=? AND revoked_at IS NULL AND last_seen_at>=? LIMIT 1",
                (row["user_id"], current - DEVICE_ONLINE_SECONDS),
            ).fetchone() is not None
            profile = read_profile(row["user_id"], row["username"])
            item = public_profile(profile)
            item["id"] = row["user_id"]
            item["online"] = online
            friends.append(item)
        return jsonify(friends=friends)

    @app.get(f"{API_PREFIX}/friends/<friend_id>/devices")
    @require_auth
    def get_friend_devices(friend_id):
        user_id = g.current_user["user_id"]
        connection = get_db()
        if not is_friend(connection, user_id, friend_id):
            return api_error("Aparelho visível apenas para amigos aceitos.", 403)
        current = now_ts()
        rows = connection.execute(
            "SELECT device_id,label,public_key,last_seen_at FROM devices WHERE user_id=? AND revoked_at IS NULL ORDER BY created_at",
            (friend_id,),
        ).fetchall()
        return jsonify(devices=[{"device_id": row["device_id"], "label": row["label"], "public_key": row["public_key"], "online": row["last_seen_at"] >= current - DEVICE_ONLINE_SECONDS} for row in rows])

    @app.delete(f"{API_PREFIX}/friends/<friend_id>")
    @require_auth
    def remove_friend(friend_id):
        user_id = g.current_user["user_id"]
        a, b = sorted((user_id, friend_id))
        connection = get_db()
        cursor = connection.execute("DELETE FROM friendships WHERE user_a=? AND user_b=?", (a, b))
        if cursor.rowcount == 0:
            connection.rollback()
            return api_error("Amizade não encontrada.", 404)
        connection.execute("DELETE FROM inbox WHERE (sender_id=? AND recipient_id=?) OR (sender_id=? AND recipient_id=?)", (user_id, friend_id, friend_id, user_id))
        connection.execute("DELETE FROM signals WHERE (sender_id=? AND recipient_id=?) OR (sender_id=? AND recipient_id=?)", (user_id, friend_id, friend_id, user_id))
        connection.commit()
        return jsonify(removed=True)

    @app.post(f"{API_PREFIX}/p2p/signals")
    @require_auth
    def send_signal():
        body = json_object()
        if not body:
            return api_error("Corpo JSON inválido.", 400)
        recipient_id, sender_device_id = body.get("recipient_user_id"), body.get("sender_device_id")
        recipient_device_id, kind, payload = body.get("recipient_device_id"), body.get("kind"), body.get("payload")
        sender_id = g.current_user["user_id"]
        if not isinstance(recipient_id, str) or not is_friend(get_db(), sender_id, recipient_id):
            return api_error("Sinalização permitida apenas entre amigos aceitos.", 403)
        if not isinstance(kind, str) or kind not in SIGNAL_KINDS or not isinstance(payload, dict):
            return api_error("Tipo ou conteúdo de sinal inválido.", 400)
        if not isinstance(sender_device_id, str) or not DEVICE_ID_RE.fullmatch(sender_device_id) or not isinstance(recipient_device_id, str) or not DEVICE_ID_RE.fullmatch(recipient_device_id):
            return api_error("Identificador de aparelho inválido.", 400)
        try:
            payload_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        except (TypeError, ValueError):
            return api_error("Conteúdo do sinal inválido.", 400)
        if len(payload_json.encode("utf-8")) > 16000:
            return api_error("Sinal grande demais.", 413)
        connection = get_db()
        if not active_device(connection, sender_id, sender_device_id) or not active_device(connection, recipient_id, recipient_device_id):
            return api_error("Aparelho não registrado ou revogado.", 403)
        if not rate_limit(f"signal:{sender_id}", 120, 60):
            return api_error("Muitos sinais em pouco tempo.", 429)
        current = now_ts()
        prune_expired(connection, "signals", current)
        waiting = connection.execute("SELECT COUNT(*) AS n FROM signals WHERE recipient_id=? AND recipient_device_id=?", (recipient_id, recipient_device_id)).fetchone()["n"]
        if waiting >= 100:
            return api_error("Fila de sinalização ocupada. Tente novamente.", 429)
        signal_id = uuid.uuid4().hex
        connection.execute(
            "INSERT INTO signals(signal_id,recipient_id,recipient_device_id,sender_id,sender_device_id,kind,payload,created_at,expires_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (signal_id, recipient_id, recipient_device_id, sender_id, sender_device_id, kind, payload_json, current, current + SIGNAL_TTL_SECONDS),
        )
        connection.commit()
        return jsonify(signal_id=signal_id, queued=True, expires_at=iso_time(current + SIGNAL_TTL_SECONDS)), 201

    @app.get(f"{API_PREFIX}/p2p/signals")
    @require_auth
    def get_signals():
        device_id = request.args.get("device_id", "")
        user_id = g.current_user["user_id"]
        connection = get_db()
        if not active_device(connection, user_id, device_id):
            return api_error("Aparelho não registrado.", 403)
        current = now_ts()
        prune_expired(connection, "signals", current)
        connection.commit()
        rows = connection.execute(
            "SELECT signal_id,sender_id,sender_device_id,kind,payload,created_at,expires_at FROM signals WHERE recipient_id=? AND recipient_device_id=? ORDER BY created_at LIMIT 50",
            (user_id, device_id),
        ).fetchall()
        return jsonify(signals=[{"signal_id": row["signal_id"], "sender_id": row["sender_id"], "sender_device_id": row["sender_device_id"], "kind": row["kind"], "payload": json.loads(row["payload"]), "created_at": iso_time(row["created_at"]), "expires_at": iso_time(row["expires_at"])} for row in rows])

    @app.post(f"{API_PREFIX}/p2p/signals/<signal_id>/ack")
    @require_auth
    def ack_signal(signal_id):
        body = json_object()
        device_id = body.get("device_id") if body else None
        connection = get_db()
        if not isinstance(device_id, str) or not active_device(connection, g.current_user["user_id"], device_id):
            return api_error("Aparelho não registrado.", 403)
        cursor = connection.execute("DELETE FROM signals WHERE signal_id=? AND recipient_id=? AND recipient_device_id=?", (signal_id, g.current_user["user_id"], device_id))
        connection.commit()
        return (jsonify(acknowledged=True) if cursor.rowcount else api_error("Sinal não encontrado.", 404))

    @app.post(f"{API_PREFIX}/p2p/inbox")
    @require_auth
    def queue_message():
        body = json_object()
        if not body:
            return api_error("Corpo JSON inválido.", 400)
        recipient_id = body.get("recipient_user_id")
        recipient_device_id = body.get("recipient_device_id")
        sender_device_id = body.get("sender_device_id")
        message_id = body.get("message_id")
        ciphertext = body.get("ciphertext")
        sender_id = g.current_user["user_id"]
        if not isinstance(recipient_id, str) or not is_friend(get_db(), sender_id, recipient_id):
            return api_error("Caixa offline permitida apenas entre amigos aceitos.", 403)
        if not isinstance(sender_device_id, str) or not DEVICE_ID_RE.fullmatch(sender_device_id) or not isinstance(recipient_device_id, str) or not DEVICE_ID_RE.fullmatch(recipient_device_id):
            return api_error("Identificador de aparelho inválido.", 400)
        if not isinstance(message_id, str) or not MESSAGE_ID_RE.fullmatch(message_id):
            return api_error("Identificador da mensagem inválido.", 400)
        if not isinstance(ciphertext, str) or not ciphertext or len(ciphertext) > MAX_MESSAGE_CHARS or not ENCODED_RE.fullmatch(ciphertext):
            return api_error("Envelope codificado inválido ou grande demais.", 400)
        connection = get_db()
        if not active_device(connection, sender_id, sender_device_id) or not active_device(connection, recipient_id, recipient_device_id):
            return api_error("Aparelho não registrado ou revogado.", 403)
        if not rate_limit(f"inbox-send:{sender_id}", 60, 60):
            return api_error("Muitos envios em pouco tempo.", 429)
        current = now_ts()
        prune_expired(connection, "inbox", current)
        duplicate = connection.execute(
            "SELECT 1 FROM inbox WHERE recipient_id=? AND recipient_device_id=? AND message_id=?",
            (recipient_id, recipient_device_id, message_id),
        ).fetchone()
        if duplicate:
            return jsonify(message_id=message_id, queued=True, duplicate=True), 200
        pending = connection.execute(
            "SELECT COUNT(*) AS n FROM inbox WHERE recipient_id=? AND recipient_device_id=?",
            (recipient_id, recipient_device_id),
        ).fetchone()["n"]
        if pending >= MAX_PENDING_MESSAGES_PER_DEVICE:
            return api_error("Caixa temporária cheia; tente novamente mais tarde.", 429)
        expires_at = current + MESSAGE_TTL_SECONDS
        connection.execute(
            "INSERT INTO inbox(recipient_id,recipient_device_id,message_id,sender_id,sender_device_id,ciphertext,created_at,expires_at) VALUES(?,?,?,?,?,?,?,?)",
            (recipient_id, recipient_device_id, message_id, sender_id, sender_device_id, ciphertext, current, expires_at),
        )
        connection.commit()
        return jsonify(message_id=message_id, queued=True, expires_at=iso_time(expires_at)), 201

    @app.get(f"{API_PREFIX}/p2p/inbox")
    @require_auth
    def get_inbox():
        user_id = g.current_user["user_id"]
        device_id = request.args.get("device_id", "")
        connection = get_db()
        if not active_device(connection, user_id, device_id):
            return api_error("Aparelho não registrado.", 403)
        current = now_ts()
        prune_expired(connection, "inbox", current)
        connection.commit()
        rows = connection.execute(
            "SELECT message_id,sender_id,sender_device_id,ciphertext,created_at,expires_at FROM inbox WHERE recipient_id=? AND recipient_device_id=? ORDER BY created_at LIMIT 100",
            (user_id, device_id),
        ).fetchall()
        return jsonify(retention_days=7, messages=[{"message_id": row["message_id"], "sender_id": row["sender_id"], "sender_device_id": row["sender_device_id"], "ciphertext": row["ciphertext"], "created_at": iso_time(row["created_at"]), "expires_at": iso_time(row["expires_at"])} for row in rows])

    @app.post(f"{API_PREFIX}/p2p/inbox/<message_id>/ack")
    @require_auth
    def ack_message(message_id):
        body = json_object()
        device_id = body.get("device_id") if body else None
        connection = get_db()
        if not isinstance(device_id, str) or not active_device(connection, g.current_user["user_id"], device_id):
            return api_error("Aparelho não registrado.", 403)
        cursor = connection.execute(
            "DELETE FROM inbox WHERE recipient_id=? AND recipient_device_id=? AND message_id=?",
            (g.current_user["user_id"], device_id, message_id),
        )
        connection.commit()
        return (jsonify(acknowledged=True) if cursor.rowcount else api_error("Mensagem não encontrada.", 404))

    @app.get(f"{API_PREFIX}/export")
    @require_auth
    def export_account_data():
        """Export only server-side account/friend metadata; chat history stays on devices."""
        user_id = g.current_user["user_id"]
        connection = get_db()
        friends = connection.execute(
            "SELECT u.username FROM friendships f JOIN users u ON u.user_id=CASE WHEN f.user_a=? THEN f.user_b ELSE f.user_a END WHERE f.user_a=? OR f.user_b=? ORDER BY u.username_norm",
            (user_id, user_id, user_id),
        ).fetchall()
        devices = connection.execute("SELECT device_id,label,created_at FROM devices WHERE user_id=? AND revoked_at IS NULL", (user_id,)).fetchall()
        profile = read_profile(user_id, g.current_user["username"])
        private = get_db().execute("SELECT email,game_username,terms_version,terms_accepted_at FROM account_private WHERE user_id=?", (user_id,)).fetchone()
        account = {"id": user_id, "username": g.current_user["username"]}
        if private:
            account.update({"email": private["email"], "game_username": private["game_username"], "terms_version": private["terms_version"], "terms_accepted_at": iso_time(private["terms_accepted_at"])})
        return jsonify(export_version=1, exported_at=iso_time(now_ts()), account=account, profile=public_profile(profile), friends=[row["username"] for row in friends], devices=[{"device_id": row["device_id"], "label": row["label"], "created_at": row["created_at"]} for row in devices], note="O histórico do chat e as chaves privadas não ficam no servidor. Envelopes cifrados não entregues podem ficar na caixa temporária por até 7 dias e não fazem parte deste export.")

    @app.errorhandler(413)
    def request_too_large(_error):
        return jsonify(error="Requisição grande demais."), 413

    if not app.config.get("TESTING") and app.config.get("RESEND_API_KEY") and app.config.get("RSS_EMAIL_FROM"):
        threading.Thread(target=email_worker, name="rss-email-outbox", daemon=True).start()
    return app


app = create_app()

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", "8001")), debug=False)
