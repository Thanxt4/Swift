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

# user เริ่มต้น (สร้างให้อัตโนมัติเมื่อยังไม่มี user ในระบบเลย)
# เปลี่ยนได้ผ่าน environment variable หรือใช้ manage_users.py
DEFAULT_ADMIN_USER = os.environ.get("QC_ADMIN_USER", "admin")
DEFAULT_ADMIN_PASS = os.environ.get("QC_ADMIN_PASS", "admin1234")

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
    """สร้างตาราง users / user_sessions และ admin เริ่มต้น (ถ้ายังไม่มี user)"""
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
        n = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        if n == 0:
            conn.execute(
                "INSERT INTO users (username, password_hash, display_name, role) VALUES (?,?,?,?)",
                (DEFAULT_ADMIN_USER, hash_password(DEFAULT_ADMIN_PASS), "Administrator", "admin"),
            )
            print(f"  🔐 Auth: created default user '{DEFAULT_ADMIN_USER}' (กรุณาเปลี่ยนรหัสผ่าน)")
        conn.commit()
        conn.close()
    print("  ✅ Auth: ready")


def create_user(username: str, password: str, display_name: str = None, role: str = "user"):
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
