"""
auth.py — ระบบ Login แบบง่าย (SQLite + session cookie)

ตาราง:
  users          : username, password_hash, display_name, role
  user_sessions  : token, username, expires_at

รหัสผ่านเก็บแบบ PBKDF2-SHA256 (มี salt) — ไม่เก็บ plain text
"""
import os
import hashlib
import secrets
import sqlite3
import datetime
import threading

SESSION_COOKIE = "qc_session"
SESSION_HOURS  = 12

# ── user ของแต่ละส่วนงาน (role = ส่วนที่เข้าได้) ──
#   role "intermediate" → เข้าได้เฉพาะ Intermediate Product
#   role "finished"     → เข้าได้เฉพาะ Finished Product
#   role "admin"        → เข้าได้ทุกส่วน
# เก็บเฉพาะ hash ของรหัสผ่าน (ไม่เก็บรหัสจริงในโค้ด)
# ถ้าเปลี่ยนรหัสผ่านด้วย manage_users.py แล้ว จะไม่ถูกเขียนทับตอนเปิด server
DEFAULT_USERS = [
    ("intermediate-product",
     "pbkdf2_sha256$c0e0ccc81a48dfa504fc8f7449af3eca$30e1329986182f614b8b85ab7d30c03b4f4ca54bb1d0dfd2e3d3cf0a6bdd8980",
     "Intermediate Product", "intermediate"),
    ("finished-product",
     "pbkdf2_sha256$214ba85eb60018f0594ce033a6e0b1b9$62865bba2c489141a35d366bc31f814889da6e957d98275e33f8ad659b10f3a7",
     "Finished Product", "finished"),
]

ROLES = ("intermediate", "finished", "admin")

# ส่วนงานที่แต่ละ role เข้าได้
SECTION_ROLES = {
    "intermediate": ("intermediate", "admin"),
    "finished":     ("finished", "admin"),
}


def can_access(user: dict, section: str) -> bool:
    return bool(user) and user.get("role") in SECTION_ROLES.get(section, ())


def home_path(user: dict) -> str:
    """หน้าแรกหลัง login: admin → เมนูเลือกส่วน, อื่นๆ → ส่วนของตัวเอง"""
    role = (user or {}).get("role")
    if role == "intermediate":
        return "/intermediate"
    if role == "finished":
        return "/finished"
    return "/"


_lock = threading.Lock()
_db_path = None


def _conn() -> sqlite3.Connection:
    conn = sqlite3.connect(_db_path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def hash_password(password: str, salt: str = None) -> str:
    salt = salt or secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 200_000)
    return f"pbkdf2_sha256${salt}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, salt, _ = stored.split("$", 2)
    except ValueError:
        return False
    return secrets.compare_digest(hash_password(password, salt), stored)


def init_auth(db_path: str):
    """สร้างตาราง users / user_sessions และ user เริ่มต้นของแต่ละส่วน (ถ้ายังไม่มี)"""
    global _db_path
    _db_path = db_path
    os.makedirs(os.path.dirname(db_path) or ".", exist_ok=True)
    with _lock:
        conn = _conn()
        conn.execute("""
            CREATE TABLE IF NOT EXISTS users (
                username      TEXT PRIMARY KEY,
                password_hash TEXT NOT NULL,
                display_name  TEXT NULL,
                role          TEXT NOT NULL DEFAULT 'user',
                created_at    TEXT NOT NULL DEFAULT (datetime('now','localtime'))
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS user_sessions (
                token       TEXT PRIMARY KEY,
                username    TEXT NOT NULL,
                expires_at  TEXT NOT NULL
            )
        """)
        for username, pw_hash, display, role in DEFAULT_USERS:
            cur = conn.execute(
                "INSERT OR IGNORE INTO users (username, password_hash, display_name, role) VALUES (?,?,?,?)",
                (username, pw_hash, display, role),
            )
            if cur.rowcount:
                print(f"  🔐 Auth: created user '{username}' ({role})")
        conn.commit()
        conn.close()
    print("  ✅ Auth: ready")


def create_user(username: str, password: str, display_name: str = None, role: str = "intermediate"):
    if role not in ROLES:
        raise ValueError(f"role must be one of {ROLES}")
    with _lock:
        conn = _conn()
        conn.execute(
            "INSERT OR REPLACE INTO users (username, password_hash, display_name, role) VALUES (?,?,?,?)",
            (username, hash_password(password), display_name or username, role),
        )
        conn.commit()
        conn.close()


def delete_user(username: str) -> bool:
    with _lock:
        conn = _conn()
        cur = conn.execute("DELETE FROM users WHERE username=?", (username,))
        conn.execute("DELETE FROM user_sessions WHERE username=?", (username,))
        conn.commit()
        conn.close()
        return cur.rowcount > 0


def list_users():
    conn = _conn()
    rows = conn.execute("SELECT username, display_name, role, created_at FROM users ORDER BY username").fetchall()
    conn.close()
    return [dict(r) for r in rows]


def authenticate(username: str, password: str):
    conn = _conn()
    row = conn.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
    conn.close()
    if row and verify_password(password, row["password_hash"]):
        return {"username": row["username"], "display_name": row["display_name"], "role": row["role"]}
    return None


def create_session(username: str) -> str:
    token = secrets.token_urlsafe(32)
    expires = (datetime.datetime.now() + datetime.timedelta(hours=SESSION_HOURS)).isoformat()
    with _lock:
        conn = _conn()
        conn.execute("DELETE FROM user_sessions WHERE expires_at < ?", (datetime.datetime.now().isoformat(),))
        conn.execute("INSERT INTO user_sessions (token, username, expires_at) VALUES (?,?,?)",
                     (token, username, expires))
        conn.commit()
        conn.close()
    return token


def get_session_user(token: str):
    if not token:
        return None
    conn = _conn()
    row = conn.execute("""
        SELECT u.username, u.display_name, u.role, s.expires_at
        FROM user_sessions s JOIN users u ON u.username = s.username
        WHERE s.token=?
    """, (token,)).fetchone()
    conn.close()
    if not row or row["expires_at"] < datetime.datetime.now().isoformat():
        return None
    return {"username": row["username"], "display_name": row["display_name"], "role": row["role"]}


def delete_session(token: str):
    if not token:
        return
    with _lock:
        conn = _conn()
        conn.execute("DELETE FROM user_sessions WHERE token=?", (token,))
        conn.commit()
        conn.close()
