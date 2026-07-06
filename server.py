#!/usr/bin/env python3
"""NeverNote server — 標準ライブラリのみで動くマルチユーザー対応メモアプリ。

起動:  python3 server.py  →  http://localhost:5000
データ: data/users.json         … アカウント（パスワードはPBKDF2ハッシュ）
        data/sessions.json      … ログインセッション
        data/users/<名前>/<ノートブック>.json … 各ユーザーのメモ
        image/                  … 添付画像
"""
import base64
import binascii
import datetime
import hashlib
import json
import os
import re
import secrets
import threading
import time
import uuid
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(ROOT, "data")
IMAGE_DIR = os.path.join(ROOT, "image")
USERS_FILE = os.path.join(DATA_DIR, "users.json")
SESSIONS_FILE = os.path.join(DATA_DIR, "sessions.json")
BOOKS = ("note1", "note2", "note3")
HOST = os.environ.get("HOST", "0.0.0.0")
PORT = int(os.environ.get("PORT", 5000))
SESSION_COOKIE = "nevernote_session"
SESSION_TTL = datetime.timedelta(days=30)
USERNAME_RE = re.compile(r"[A-Za-z0-9_-]{1,32}\Z")

# ---- 公開運用向けの設定（環境変数で指定） ----
# 招待コード。設定すると新規登録にコードの入力が必要になる（公開時は設定を推奨）
INVITE_CODE = os.environ.get("NEVERNOTE_INVITE_CODE", "")
# リバースプロキシ(Caddy/cloudflared等)の背後で動かすときに 1 にする
TRUST_PROXY = os.environ.get("NEVERNOTE_TRUST_PROXY") == "1"
MAX_BODY = 15 * 1024 * 1024  # リクエスト上限 15MB（画像込み）
LOGIN_WINDOW = 600            # ログイン失敗を数える時間窓（秒）
LOGIN_MAX_FAILS = 5           # 時間窓内に許す失敗回数

LOCK = threading.Lock()  # data/ 以下の読み書きを直列化する
FAILED_LOGINS = {}       # IPアドレス -> 失敗時刻のリスト（総当たり対策）

os.makedirs(DATA_DIR, exist_ok=True)
os.makedirs(IMAGE_DIR, exist_ok=True)


# ---- 低レベルIO -------------------------------------------------------

def load_json(path, default):
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def book_path(user, book):
    if book not in BOOKS:
        raise ValueError("unknown notebook: %s" % book)
    return os.path.join(DATA_DIR, "users", user, book + ".json")


# ---- パスワード / セッション ------------------------------------------

def hash_password(password, salt):
    return hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), bytes.fromhex(salt), 200_000
    ).hex()


def create_session(sessions, user):
    token = secrets.token_urlsafe(32)
    sessions[token] = {
        "user": user,
        "expires": (datetime.datetime.now() + SESSION_TTL).isoformat(),
    }
    return token


def prune_sessions(sessions):
    now = datetime.datetime.now().isoformat()
    for token in [t for t, s in sessions.items() if s["expires"] < now]:
        del sessions[token]


# ---- 画像 --------------------------------------------------------------

def save_image(image):
    data = base64.b64decode(image["data"], validate=True)
    ext = os.path.splitext(image.get("name", ""))[1].lower()
    if ext not in (".jpg", ".jpeg", ".png", ".gif", ".webp"):
        ext = ".jpg"
    name = "img%s_%s%s" % (
        datetime.datetime.now().strftime("%Y%m%d%H%M%S"),
        uuid.uuid4().hex[:6],
        ext,
    )
    with open(os.path.join(IMAGE_DIR, name), "wb") as f:
        f.write(data)
    return "image/" + name


def delete_image(rel_path):
    if not rel_path:
        return
    name = os.path.basename(rel_path)  # パス走査対策でファイル名だけ使う
    path = os.path.join(IMAGE_DIR, name)
    if os.path.exists(path):
        os.remove(path)


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=ROOT, **kwargs)

    # --- helpers -----------------------------------------------------
    def send_json(self, obj, status=200, set_cookie=None):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        if set_cookie is not None:
            self.send_header("Set-Cookie", set_cookie)
        self.end_headers()
        self.wfile.write(body)

    def read_json_body(self):
        length = int(self.headers.get("Content-Length", 0))
        if length <= 0:
            return {}
        if length > MAX_BODY:
            raise ValueError("リクエストが大きすぎます（画像は15MBまで）")
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def client_ip(self):
        if TRUST_PROXY:
            xff = self.headers.get("X-Forwarded-For")
            if xff:
                return xff.split(",")[0].strip()
        return self.client_address[0]

    def session_token(self):
        header = self.headers.get("Cookie", "")
        for part in header.split(";"):
            name, _, value = part.strip().partition("=")
            if name == SESSION_COOKIE:
                return value
        return None

    def current_user(self):
        token = self.session_token()
        if not token:
            return None
        with LOCK:
            sessions = load_json(SESSIONS_FILE, {})
            session = sessions.get(token)
        if not session or session["expires"] < datetime.datetime.now().isoformat():
            return None
        return session["user"]

    def require_user(self):
        user = self.current_user()
        if not user:
            self.send_json({"error": "ログインしてください"}, 401)
        return user

    def cookie_for(self, token, max_age):
        cookie = "%s=%s; Path=/; HttpOnly; SameSite=Lax; Max-Age=%d" % (
            SESSION_COOKIE, token, max_age,
        )
        # HTTPS終端のプロキシ越しなら Secure を付ける
        if TRUST_PROXY and self.headers.get("X-Forwarded-Proto") == "https":
            cookie += "; Secure"
        return cookie

    # --- routing -----------------------------------------------------
    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/api/config":
            self.send_json({"invite_required": bool(INVITE_CODE)})
            return
        if parsed.path == "/api/me":
            user = self.current_user()
            if user:
                self.send_json({"user": user})
            else:
                self.send_json({"user": None}, 401)
            return
        if parsed.path == "/api/notes":
            user = self.require_user()
            if not user:
                return
            qs = parse_qs(parsed.query)
            book = qs.get("book", ["note1"])[0]
            try:
                with LOCK:
                    notes = load_json(book_path(user, book), [])
                self.send_json({"book": book, "notes": notes})
            except ValueError as e:
                self.send_json({"error": str(e)}, 400)
            return
        # data/ 以下（アカウント情報・他人のメモ）は静的配信しない
        if parsed.path == "/data" or parsed.path.startswith("/data/"):
            self.send_json({"error": "forbidden"}, 403)
            return
        super().do_GET()

    def do_POST(self):
        parsed = urlparse(self.path)
        routes = {
            "/api/register": self.register,
            "/api/login": self.login,
            "/api/logout": self.logout,
            "/api/notes": self.create_note,
            "/api/bookmarks/clear": self.clear_bookmarks,
        }
        handler = routes.get(parsed.path)
        if not handler:
            self.send_json({"error": "not found"}, 404)
            return
        try:
            handler()
        except (ValueError, KeyError, json.JSONDecodeError, binascii.Error) as e:
            self.send_json({"error": str(e)}, 400)

    def do_PATCH(self):
        m = re.fullmatch(r"/api/notes/([0-9a-f-]+)", urlparse(self.path).path)
        if not m:
            self.send_json({"error": "not found"}, 404)
            return
        user = self.require_user()
        if not user:
            return
        try:
            body = self.read_json_body()
            book = body["book"]
            with LOCK:
                path = book_path(user, book)
                notes = load_json(path, [])
                for note in notes:
                    if note["id"] == m.group(1):
                        if "bookmarked" in body:
                            note["bookmarked"] = bool(body["bookmarked"])
                        save_json(path, notes)
                        self.send_json(note)
                        return
            self.send_json({"error": "note not found"}, 404)
        except (ValueError, KeyError, json.JSONDecodeError) as e:
            self.send_json({"error": str(e)}, 400)

    def do_DELETE(self):
        parsed = urlparse(self.path)
        m = re.fullmatch(r"/api/notes/([0-9a-f-]+)", parsed.path)
        if not m:
            self.send_json({"error": "not found"}, 404)
            return
        user = self.require_user()
        if not user:
            return
        try:
            qs = parse_qs(parsed.query)
            book = qs.get("book", ["note1"])[0]
            with LOCK:
                path = book_path(user, book)
                notes = load_json(path, [])
                remaining = [n for n in notes if n["id"] != m.group(1)]
                if len(remaining) == len(notes):
                    self.send_json({"error": "note not found"}, 404)
                    return
                for note in notes:
                    if note["id"] == m.group(1):
                        delete_image(note.get("image"))
                save_json(path, remaining)
            self.send_json({"ok": True})
        except ValueError as e:
            self.send_json({"error": str(e)}, 400)

    # --- auth actions --------------------------------------------------
    def register(self):
        body = self.read_json_body()
        username = body.get("username", "").strip()
        password = body.get("password", "")
        if INVITE_CODE and not secrets.compare_digest(
            body.get("invite", ""), INVITE_CODE
        ):
            raise ValueError("招待コードが違います")
        if not USERNAME_RE.match(username):
            raise ValueError("ユーザー名は英数字・-・_ で1〜32文字にしてください")
        if len(password) < 4:
            raise ValueError("パスワードは4文字以上にしてください")
        with LOCK:
            users = load_json(USERS_FILE, {})
            if username in users:
                self.send_json({"error": "そのユーザー名は使われています"}, 409)
                return
            salt = secrets.token_hex(16)
            users[username] = {"salt": salt, "hash": hash_password(password, salt)}
            save_json(USERS_FILE, users)
            sessions = load_json(SESSIONS_FILE, {})
            prune_sessions(sessions)
            token = create_session(sessions, username)
            save_json(SESSIONS_FILE, sessions)
        self.send_json(
            {"user": username}, 201,
            set_cookie=self.cookie_for(token, int(SESSION_TTL.total_seconds())),
        )

    def login(self):
        body = self.read_json_body()
        username = body.get("username", "").strip()
        password = body.get("password", "")
        # 総当たり対策：同一IPからの失敗が続いたら一時的に拒否する
        ip = self.client_ip()
        now = time.time()
        with LOCK:
            fails = [t for t in FAILED_LOGINS.get(ip, []) if now - t < LOGIN_WINDOW]
            FAILED_LOGINS[ip] = fails
        if len(fails) >= LOGIN_MAX_FAILS:
            self.send_json(
                {"error": "ログイン失敗が続いたため一時的にロックしています。10分ほど待ってください"},
                429,
            )
            return
        with LOCK:
            users = load_json(USERS_FILE, {})
            record = users.get(username)
            ok = record and secrets.compare_digest(
                record["hash"], hash_password(password, record["salt"])
            )
            if not ok:
                FAILED_LOGINS.setdefault(ip, []).append(now)
                self.send_json({"error": "ユーザー名かパスワードが違います"}, 401)
                return
            FAILED_LOGINS.pop(ip, None)
            sessions = load_json(SESSIONS_FILE, {})
            prune_sessions(sessions)
            token = create_session(sessions, username)
            save_json(SESSIONS_FILE, sessions)
        self.send_json(
            {"user": username},
            set_cookie=self.cookie_for(token, int(SESSION_TTL.total_seconds())),
        )

    def logout(self):
        token = self.session_token()
        if token:
            with LOCK:
                sessions = load_json(SESSIONS_FILE, {})
                sessions.pop(token, None)
                save_json(SESSIONS_FILE, sessions)
        self.send_json({"ok": True}, set_cookie=self.cookie_for("", 0))

    # --- note actions ----------------------------------------------------
    def create_note(self):
        user = self.require_user()
        if not user:
            return
        body = self.read_json_body()
        book = body["book"]
        tags = [t.strip() for t in body.get("tags", "").split() if t.strip()]
        content = body.get("content", "").strip()
        if not content and not body.get("image"):
            raise ValueError("content is required")
        note = {
            "id": uuid.uuid4().hex,
            "date": datetime.datetime.now().strftime("%Y/%m/%d %H:%M"),
            "tags": tags,
            "content": content,
            "image": save_image(body["image"]) if body.get("image") else None,
            "bookmarked": False,
        }
        with LOCK:
            path = book_path(user, book)
            notes = load_json(path, [])
            notes.append(note)
            save_json(path, notes)
        self.send_json(note, 201)

    def clear_bookmarks(self):
        user = self.require_user()
        if not user:
            return
        body = self.read_json_body()
        book = body["book"]
        with LOCK:
            path = book_path(user, book)
            notes = load_json(path, [])
            for note in notes:
                note["bookmarked"] = False
            save_json(path, notes)
        self.send_json({"ok": True})

    def log_message(self, fmt, *args):
        pass  # 静かに動かす


if __name__ == "__main__":
    print("NeverNote: http://%s:%d" % (HOST, PORT))
    if INVITE_CODE:
        print("招待コードが有効です（新規登録にはコードが必要）")
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
