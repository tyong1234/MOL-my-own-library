import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
from datetime import datetime, timezone
from flask import Flask, abort, jsonify, request, send_from_directory

app = Flask(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.abspath(
    os.environ.get("DATA_DIR") or os.path.join(BASE_DIR, "data")
)
os.makedirs(DATA_DIR, exist_ok=True)
DB_PATH = os.path.join(DATA_DIR, "book_taste.db")

# Static assets allowed to be served from the app folder (no .py, no .db).
STATIC_EXTENSIONS = {
    ".js", ".css", ".png", ".svg", ".ico", ".jpg", ".jpeg", ".webp",
    ".gif", ".woff", ".woff2", ".ttf", ".map", ".html",
}
ID_RE = re.compile(r"^[a-zA-Z0-9가-힣._-]{2,24}$")


def get_db():
    conn = sqlite3.connect(DB_PATH, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db():
    with get_db() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                pw_salt TEXT NOT NULL,
                pw_hash TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS sessions (
                token TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS user_data (
                user_id INTEGER PRIMARY KEY,
                data_json TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
            );
            CREATE TABLE IF NOT EXISTS friends (
                user_id INTEGER NOT NULL,
                friend_id INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                PRIMARY KEY (user_id, friend_id),
                FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE,
                FOREIGN KEY (friend_id) REFERENCES users(id) ON DELETE CASCADE
            );
            """
        )


def hash_password(password: str, salt_hex: str | None = None):
    if not salt_hex:
        salt_hex = secrets.token_hex(16)
    salt = bytes.fromhex(salt_hex)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 120000)
    return salt_hex, dk.hex()


def verify_password(password: str, salt_hex: str, expected_hex: str) -> bool:
    _, computed = hash_password(password, salt_hex)
    return hmac.compare_digest(computed, expected_hex)


def default_user_data():
    return {
        "interests": [],
        "novel_genres": [],
        "values": [],
        "purposes": [],
        "values_other": "",
        "purposes_other": "",
        "length": "any",
        "mood": "any",
        "fame": 0,
        "saved": [],
        "read": [],
        "notes": {},
        "reviews": {},
        "rp_spent": 0,
        "rp_bonus": 0,
        "owned_items": [],
        "placed_items": [],
        "item_positions": {},
        "library_name": "",
        "claimed_rank_weeks": [],
    }


def sanitize_user_data(raw):
    if not isinstance(raw, dict):
        return default_user_data()

    def str_list(val, max_items=100):
        if not isinstance(val, list):
            return []
        out = []
        seen = set()
        for item in val:
            if isinstance(item, str):
                s = item.strip()[:40]
                if s and s not in seen:
                    seen.add(s)
                    out.append(s)
            if len(out) >= max_items:
                break
        return out

    notes = {}
    if isinstance(raw.get("notes"), dict):
        for k, v in raw["notes"].items():
            if isinstance(k, str) and isinstance(v, str):
                t = v.strip()[:1000]
                if t:
                    notes[k[:40]] = t

    reviews = {}
    if isinstance(raw.get("reviews"), dict):
        for k, v in raw["reviews"].items():
            if isinstance(k, str) and isinstance(v, dict):
                try:
                    rating = int(v.get("rating", 3))
                except (TypeError, ValueError):
                    rating = 3
                rating = max(1, min(5, rating))
                entry = {
                    "scene": str(v.get("scene", ""))[:800].strip(),
                    "pros": str(v.get("pros", ""))[:600].strip(),
                    "cons": str(v.get("cons", ""))[:600].strip(),
                    "rating": rating,
                    "updated_at": str(v.get("updated_at", ""))[:40].strip(),
                }
                if entry["scene"] or entry["pros"] or entry["cons"] or v.get("rating"):
                    reviews[k[:40]] = entry

    length = raw.get("length", "any")
    if length not in ("any", "short", "mid", "long"):
        length = "any"

    mood = raw.get("mood", "any")
    if mood not in ("any", "warm", "cool", "calm", "bright"):
        mood = "any"

    try:
        fame = int(raw.get("fame", 0))
    except (TypeError, ValueError):
        fame = 0
    if fame < 0 or fame > 10:
        fame = 0

    try:
        rp_spent = max(0, int(raw.get("rp_spent", 0)))
    except (TypeError, ValueError):
        rp_spent = 0

    try:
        rp_bonus = max(0, int(raw.get("rp_bonus", 0)))
    except (TypeError, ValueError):
        rp_bonus = 0

    item_positions = {}
    if isinstance(raw.get("item_positions"), dict):
        for k, v in raw["item_positions"].items():
            if isinstance(k, str) and isinstance(v, dict):
                try:
                    px = max(0, min(1580, int(round(float(v.get("x", 0))))))
                    pb = max(0, min(320, int(round(float(v.get("bottom", 42))))))
                    item_positions[k[:40]] = {"x": px, "bottom": pb}
                except (TypeError, ValueError):
                    continue

    library_name = str(raw.get("library_name", ""))[:32].strip()

    return {
        "interests": str_list(raw.get("interests"), 20),
        "novel_genres": str_list(raw.get("novel_genres"), 20),
        "values": str_list(raw.get("values"), 20),
        "purposes": str_list(raw.get("purposes"), 20),
        "values_other": str(raw.get("values_other", ""))[:300].strip(),
        "purposes_other": str(raw.get("purposes_other", ""))[:300].strip(),
        "length": length,
        "mood": mood,
        "fame": fame,
        "saved": str_list(raw.get("saved"), 200),
        "read": str_list(raw.get("read"), 200),
        "notes": notes,
        "reviews": reviews,
        "rp_spent": rp_spent,
        "rp_bonus": rp_bonus,
        "owned_items": str_list(raw.get("owned_items"), 50),
        "placed_items": str_list(raw.get("placed_items"), 50),
        "item_positions": item_positions,
        "library_name": library_name,
        "claimed_rank_weeks": str_list(raw.get("claimed_rank_weeks"), 30),
    }


def get_auth_user(conn):
    token = request.headers.get("X-Session-Token", "").strip()
    if not token:
        auth = request.headers.get("Authorization", "")
        if auth.startswith("Bearer "):
            token = auth[7:].strip()
    if not token:
        return None
    row = conn.execute(
        """
        SELECT u.id, u.username
        FROM sessions s
        JOIN users u ON u.id = s.user_id
        WHERE s.token = ?
        """,
        (token,),
    ).fetchone()
    return row


def now_iso():
    return datetime.now(timezone.utc).isoformat()


init_db()


@app.get("/api/load")
def load():
    # Return only static/non-private metadata so load stays safe on view-only links
    return jsonify(ok=True, book_count=43157, auth_enabled=True)


@app.get("/api/ranking")
def ranking():
    """Return member reading leaderboard (read_count, review_count, saved_count only)."""
    with get_db() as conn:
        auth = get_auth_user(conn)
        me = auth["username"] if auth else None
        rows = conn.execute(
            """
            SELECT u.username, ud.data_json
            FROM users u
            LEFT JOIN user_data ud ON ud.user_id = u.id
            """
        ).fetchall()

    board = []
    for r in rows:
        try:
            d = sanitize_user_data(json.loads(r["data_json"] or "{}"))
        except Exception:
            d = default_user_data()
        read_c = len(d.get("read", []))
        rev_c = len(d.get("reviews", {}))
        saved_c = len(d.get("saved", []))
        score = read_c * 10 + rev_c * 15
        lp = read_c * 30 + rev_c * 40
        lv = 1
        rem = lp
        need = 100
        while rem >= need:
            rem -= need
            lv += 1
            need = 100 + (lv - 1) * 10
        if lv == 1:
            title_kr = "책장을 펼친 사람"
        elif lv == 2:
            title_kr = "첫 줄의 여행자"
        elif lv == 3:
            title_kr = "문장 수집가"
        elif lv == 4:
            title_kr = "책갈피 수호자"
        elif lv == 5:
            title_kr = "서재의 탐색자"
        elif lv <= 7:
            title_kr = "장르를 넘나드는 독서가"
        elif lv <= 9:
            title_kr = "밤을 지새우는 애서가"
        elif lv <= 12:
            title_kr = "서고의 큐레이터"
        elif lv <= 15:
            title_kr = "활자의 연금술사"
        elif lv <= 19:
            title_kr = "지식의 항해사"
        elif lv <= 24:
            title_kr = "서재의 현자"
        else:
            title_kr = "전설의 대사서관"
        board.append({
            "username": r["username"],
            "read_count": read_c,
            "review_count": rev_c,
            "saved_count": saved_c,
            "score": score,
            "lp": lp,
            "level": lv,
            "title": title_kr,
            "is_me": (r["username"] == me),
        })

    board.sort(key=lambda x: (-x["score"], -x["read_count"], -x["review_count"], x["username"]))
    for i, item in enumerate(board, start=1):
        item["rank"] = i

    return jsonify(ok=True, ranking=board[:50], total_users=len(board))


@app.post("/api/auth/social")
def auth_social():
    """Create/login demo account via simulated email/phone/social provider flow."""
    body = request.get_json(silent=True) or {}
    provider = str(body.get("provider", "")).strip().lower()
    raw_id = str(body.get("identifier", "")).strip()
    if provider not in ("phone", "email", "google", "kakao", "apple", "naver"):
        return jsonify(ok=False, error="지원하지 않는 인증 방식이에요."), 400
    if not raw_id:
        raw_id = f"{provider}_user"
    safe_base = "".join(ch for ch in raw_id.split("@")[0] if ch.isalnum() or ch in "._-가-힣")[:16] or provider
    tag = provider if provider in ("google", "kakao", "apple", "naver") else ("tel" if provider == "phone" else "mail")
    username = f"{safe_base}_{tag}"[:24]

    with get_db() as conn:
        row = conn.execute("SELECT id, username FROM users WHERE username = ?", (username,)).fetchone()
        if row:
            user_id = row["id"]
            ud = conn.execute("SELECT data_json FROM user_data WHERE user_id = ?", (user_id,)).fetchone()
            try:
                data = sanitize_user_data(json.loads(ud["data_json"])) if ud else default_user_data()
            except Exception:
                data = default_user_data()
        else:
            data = sanitize_user_data(body.get("data"))
            salt_hex, pw_hash = hash_password(secrets.token_hex(16))
            ts = now_iso()
            cur = conn.execute(
                "INSERT INTO users (username, pw_salt, pw_hash, created_at) VALUES (?, ?, ?, ?)",
                (username, salt_hex, pw_hash, ts),
            )
            user_id = cur.lastrowid
            conn.execute(
                "INSERT INTO user_data (user_id, data_json, updated_at) VALUES (?, ?, ?)",
                (user_id, json.dumps(data, ensure_ascii=False), ts),
            )
        token = secrets.token_urlsafe(32)
        conn.execute(
            "INSERT INTO sessions (token, user_id, created_at) VALUES (?, ?, ?)",
            (token, user_id, now_iso()),
        )
        conn.commit()
    return jsonify(ok=True, token=token, username=username, data=data, demo=True)


@app.post("/api/signup")
def signup():
    body = request.get_json(silent=True) or {}
    username = str(body.get("username", "")).strip()
    password = str(body.get("password", ""))
    initial = body.get("data")

    if not ID_RE.match(username):
        return jsonify(ok=False, error="아이디는 2~24자의 한글·영문·숫자·(._-)만 쓸 수 있어요."), 400
    if len(password) < 4 or len(password) > 100:
        return jsonify(ok=False, error="비밀번호는 4자 이상으로 입력해 주세요."), 400

    salt_hex, pw_hash = hash_password(password)
    ts = now_iso()
    user_data = sanitize_user_data(initial)

    try:
        with get_db() as conn:
            cur = conn.execute(
                "INSERT INTO users (username, pw_salt, pw_hash, created_at) VALUES (?, ?, ?, ?)",
                (username, salt_hex, pw_hash, ts),
            )
            user_id = cur.lastrowid
            token = secrets.token_urlsafe(32)
            conn.execute(
                "INSERT INTO sessions (token, user_id, created_at) VALUES (?, ?, ?)",
                (token, user_id, ts),
            )
            conn.execute(
                "INSERT INTO user_data (user_id, data_json, updated_at) VALUES (?, ?, ?)",
                (user_id, json.dumps(user_data, ensure_ascii=False), ts),
            )
    except sqlite3.IntegrityError:
        return jsonify(ok=False, error="이미 사용 중인 아이디예요. 다른 아이디로 시도해 주세요."), 409

    return jsonify(ok=True, token=token, username=username, data=user_data)


@app.post("/api/login")
def login():
    body = request.get_json(silent=True) or {}
    username = str(body.get("username", "")).strip()
    password = str(body.get("password", ""))

    if not username or not password:
        return jsonify(ok=False, error="아이디와 비밀번호를 모두 입력해 주세요."), 400

    with get_db() as conn:
        user = conn.execute(
            "SELECT id, username, pw_salt, pw_hash FROM users WHERE username = ?",
            (username,),
        ).fetchone()
        if not user or not verify_password(password, user["pw_salt"], user["pw_hash"]):
            return jsonify(ok=False, error="아이디 또는 비밀번호가 맞지 않아요."), 401

        token = secrets.token_urlsafe(32)
        conn.execute(
            "INSERT INTO sessions (token, user_id, created_at) VALUES (?, ?, ?)",
            (token, user["id"], now_iso()),
        )
        row = conn.execute(
            "SELECT data_json FROM user_data WHERE user_id = ?",
            (user["id"],),
        ).fetchone()
        data = sanitize_user_data(json.loads(row["data_json"])) if row else default_user_data()

    return jsonify(ok=True, token=token, username=user["username"], data=data)


@app.post("/api/logout")
def logout():
    token = request.headers.get("X-Session-Token", "").strip()
    if not token:
        auth = request.headers.get("Authorization", "")
        if auth.startswith("Bearer "):
            token = auth[7:].strip()
    if token:
        with get_db() as conn:
            conn.execute("DELETE FROM sessions WHERE token = ?", (token,))
    return jsonify(ok=True)


@app.post("/api/account/delete")
def delete_account():
    with get_db() as conn:
        user = get_auth_user(conn)
        if not user:
            return jsonify(ok=False, error="로그인이 필요해요."), 401
        uid = user["id"]
        conn.execute("DELETE FROM sessions WHERE user_id = ?", (uid,))
        conn.execute("DELETE FROM friends WHERE user_id = ? OR friend_id = ?", (uid, uid))
        conn.execute("DELETE FROM user_data WHERE user_id = ?", (uid,))
        conn.execute("DELETE FROM users WHERE id = ?", (uid,))
    return jsonify(ok=True, deleted=True)


@app.get("/api/me")
def me():
    with get_db() as conn:
        user = get_auth_user(conn)
        if not user:
            return jsonify(ok=False, error="unauthorized"), 401
        row = conn.execute(
            "SELECT data_json FROM user_data WHERE user_id = ?",
            (user["id"],),
        ).fetchone()
        data = sanitize_user_data(json.loads(row["data_json"])) if row else default_user_data()
    return jsonify(ok=True, username=user["username"], data=data)


@app.post("/api/save")
def save_data():
    body = request.get_json(silent=True) or {}
    clean = sanitize_user_data(body.get("data"))
    with get_db() as conn:
        user = get_auth_user(conn)
        if not user:
            return jsonify(ok=False, error="로그인이 필요해요."), 401
        ts = now_iso()
        conn.execute(
            """
            INSERT INTO user_data (user_id, data_json, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET data_json=excluded.data_json, updated_at=excluded.updated_at
            """,
            (user["id"], json.dumps(clean, ensure_ascii=False), ts),
        )
    return jsonify(ok=True, data=clean)


@app.get("/api/friends")
def list_friends():
    with get_db() as conn:
        user = get_auth_user(conn)
        if not user:
            return jsonify(ok=False, error="로그인이 필요해요."), 401
        rows = conn.execute(
            """
            SELECT u.username, ud.data_json
            FROM friends f
            JOIN users u ON u.id = f.friend_id
            LEFT JOIN user_data ud ON ud.user_id = u.id
            WHERE f.user_id = ?
            ORDER BY u.username ASC
            """,
            (user["id"],),
        ).fetchall()
    out = []
    for r in rows:
        try:
            d = sanitize_user_data(json.loads(r["data_json"] or "{}"))
        except Exception:
            d = default_user_data()
        rc = len(d.get("read", []))
        vc = len(d.get("reviews", {}))
        out.append({
            "username": r["username"],
            "read_count": rc,
            "review_count": vc,
            "score": rc * 10 + vc * 15,
        })
    return jsonify(ok=True, friends=out)


@app.get("/api/users/search")
def search_users():
    q = str(request.args.get("q", "")).strip().lower()
    with get_db() as conn:
        user = get_auth_user(conn)
        me_id = user["id"] if user else -1
        friend_ids = set()
        if user:
            frows = conn.execute("SELECT friend_id FROM friends WHERE user_id = ?", (me_id,)).fetchall()
            friend_ids = {fr["friend_id"] for fr in frows}
        rows = conn.execute(
            """
            SELECT u.id, u.username, ud.data_json
            FROM users u
            LEFT JOIN user_data ud ON ud.user_id = u.id
            WHERE u.id != ?
            ORDER BY u.username ASC
            """,
            (me_id,),
        ).fetchall()
    res = []
    for r in rows:
        if q and q not in r["username"].lower():
            continue
        try:
            d = sanitize_user_data(json.loads(r["data_json"] or "{}"))
        except Exception:
            d = default_user_data()
        rc = len(d.get("read", []))
        vc = len(d.get("reviews", {}))
        res.append({
            "username": r["username"],
            "read_count": rc,
            "review_count": vc,
            "score": rc * 10 + vc * 15,
            "is_friend": (r["id"] in friend_ids),
        })
    return jsonify(ok=True, users=res[:30])


@app.post("/api/friends/add")
def add_friend():
    body = request.get_json(silent=True) or {}
    target = str(body.get("username", "")).strip()
    if not target:
        return jsonify(ok=False, error="추가할 아이디를 입력해 주세요."), 400
    with get_db() as conn:
        user = get_auth_user(conn)
        if not user:
            return jsonify(ok=False, error="로그인이 필요해요."), 401
        if target == user["username"]:
            return jsonify(ok=False, error="자기 자신은 친구로 추가할 수 없어요."), 400
        row = conn.execute("SELECT id, username FROM users WHERE username = ?", (target,)).fetchone()
        if not row:
            return jsonify(ok=False, error="해당 아이디를 찾지 못했어요."), 404
        conn.execute(
            "INSERT OR IGNORE INTO friends (user_id, friend_id, created_at) VALUES (?, ?, ?)",
            (user["id"], row["id"], now_iso()),
        )
        conn.commit()
    return jsonify(ok=True, friend=target)


@app.post("/api/friends/remove")
def remove_friend():
    body = request.get_json(silent=True) or {}
    target = str(body.get("username", "")).strip()
    with get_db() as conn:
        user = get_auth_user(conn)
        if not user:
            return jsonify(ok=False, error="로그인이 필요해요."), 401
        row = conn.execute("SELECT id FROM users WHERE username = ?", (target,)).fetchone()
        if row:
            conn.execute("DELETE FROM friends WHERE user_id = ? AND friend_id = ?", (user["id"], row["id"]))
            conn.commit()
    return jsonify(ok=True, removed=target)


@app.get("/api/library/<username>")
def visit_library(username: str):
    """Public read-only snapshot of another user's library (no notes/reviews/secrets)."""
    with get_db() as conn:
        row = conn.execute(
            """
            SELECT u.id, u.username, ud.data_json
            FROM users u
            LEFT JOIN user_data ud ON ud.user_id = u.id
            WHERE u.username = ?
            """,
            (username,),
        ).fetchone()
        if not row:
            return jsonify(ok=False, error="해당 이용자를 찾지 못했어요."), 404
        try:
            d = sanitize_user_data(json.loads(row["data_json"] or "{}"))
        except Exception:
            d = default_user_data()
    return jsonify(
        ok=True,
        username=row["username"],
        library={
            "read": d.get("read", []),
            "saved": d.get("saved", []),
            "placed_items": d.get("placed_items", []),
            "item_positions": d.get("item_positions", {}),
            "library_name": d.get("library_name", ""),
            "read_count": len(d.get("read", [])),
            "review_count": len(d.get("reviews", {})),
        },
    )


# ---------------------------------------------------------------------------
# Standalone web serving: index.html at / and static assets beside app.py
# ---------------------------------------------------------------------------

@app.get("/")
def serve_index():
    return send_from_directory(BASE_DIR, "index.html")


@app.get("/<path:filename>")
def serve_static(filename):
    # Never let the catch-all handle API paths or anything outside BASE_DIR.
    if filename.startswith("api/") or filename == "api":
        abort(404)
    safe = os.path.normpath(filename)
    if safe.startswith("..") or os.path.isabs(safe) or safe.startswith("/"):
        abort(404)
    ext = os.path.splitext(safe)[1].lower()
    if ext not in STATIC_EXTENSIONS:
        abort(404)
    full = os.path.join(BASE_DIR, safe)
    if os.path.commonpath([BASE_DIR, os.path.abspath(full)]) != BASE_DIR:
        abort(404)
    if not os.path.isfile(full):
        abort(404)
    return send_from_directory(BASE_DIR, safe, max_age=3600)


if __name__ == "__main__":
    app.run(
        host="0.0.0.0",
        port=int(os.environ.get("PORT", "5000")),
        debug=False,
    )
