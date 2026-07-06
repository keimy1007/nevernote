#!/usr/bin/env python3
"""NeverNote server — 標準ライブラリのみで動くメモアプリサーバー。

起動:  python3 server.py  →  http://localhost:5000
データ: data/<ノートブック>.json に保存、画像は image/ に保存。
"""
import base64
import binascii
import datetime
import json
import os
import re
import uuid
from http.server import HTTPServer, SimpleHTTPRequestHandler
from urllib.parse import urlparse, parse_qs

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(ROOT, "data")
IMAGE_DIR = os.path.join(ROOT, "image")
BOOKS = ("note1", "note2", "note3")
PORT = int(os.environ.get("PORT", 5000))

os.makedirs(DATA_DIR, exist_ok=True)
os.makedirs(IMAGE_DIR, exist_ok=True)


def book_path(book):
    if book not in BOOKS:
        raise ValueError("unknown notebook: %s" % book)
    return os.path.join(DATA_DIR, book + ".json")


def load_notes(book):
    path = book_path(book)
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save_notes(book, notes):
    path = book_path(book)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(notes, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def save_image(image):
    """base64画像を image/ に保存し、相対パスを返す。"""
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
    """note["image"] の画像ファイルを安全に削除する。"""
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
    def send_json(self, obj, status=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def read_json_body(self):
        length = int(self.headers.get("Content-Length", 0))
        if length <= 0:
            return {}
        return json.loads(self.rfile.read(length).decode("utf-8"))

    # --- routing -----------------------------------------------------
    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/api/notes":
            qs = parse_qs(parsed.query)
            book = qs.get("book", ["note1"])[0]
            try:
                self.send_json({"book": book, "notes": load_notes(book)})
            except ValueError as e:
                self.send_json({"error": str(e)}, 400)
            return
        super().do_GET()

    def do_POST(self):
        parsed = urlparse(self.path)
        try:
            if parsed.path == "/api/notes":
                self.create_note()
            elif parsed.path == "/api/bookmarks/clear":
                self.clear_bookmarks()
            else:
                self.send_json({"error": "not found"}, 404)
        except (ValueError, KeyError, json.JSONDecodeError, binascii.Error) as e:
            self.send_json({"error": str(e)}, 400)

    def do_PATCH(self):
        parsed = urlparse(self.path)
        m = re.fullmatch(r"/api/notes/([0-9a-f-]+)", parsed.path)
        if not m:
            self.send_json({"error": "not found"}, 404)
            return
        try:
            body = self.read_json_body()
            book = body["book"]
            notes = load_notes(book)
            for note in notes:
                if note["id"] == m.group(1):
                    if "bookmarked" in body:
                        note["bookmarked"] = bool(body["bookmarked"])
                    save_notes(book, notes)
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
        try:
            qs = parse_qs(parsed.query)
            book = qs.get("book", ["note1"])[0]
            notes = load_notes(book)
            remaining = [n for n in notes if n["id"] != m.group(1)]
            if len(remaining) == len(notes):
                self.send_json({"error": "note not found"}, 404)
                return
            for note in notes:
                if note["id"] == m.group(1):
                    delete_image(note.get("image"))
            save_notes(book, remaining)
            self.send_json({"ok": True})
        except ValueError as e:
            self.send_json({"error": str(e)}, 400)

    # --- actions -----------------------------------------------------
    def create_note(self):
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
        notes = load_notes(book)
        notes.append(note)
        save_notes(book, notes)
        self.send_json(note, 201)

    def clear_bookmarks(self):
        body = self.read_json_body()
        book = body["book"]
        notes = load_notes(book)
        for note in notes:
            note["bookmarked"] = False
        save_notes(book, notes)
        self.send_json({"ok": True})

    def log_message(self, fmt, *args):
        pass  # 静かに動かす


if __name__ == "__main__":
    print("NeverNote: http://localhost:%d" % PORT)
    HTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
