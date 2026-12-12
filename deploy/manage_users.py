"""
manage_users.py — จัดการ user สำหรับหน้า Login

ตัวอย่าง:
  python manage_users.py list
  python manage_users.py add somchai 1234 --name "สมชาย" --role intermediate
  (role: intermediate | finished | admin)
  python manage_users.py passwd intermediate-product newpassword
  python manage_users.py delete somchai

ใช้ DB เดียวกับ main.py ในโฟลเดอร์ data (หรือตาม QC_DATA_DIR)
เปลี่ยนได้ด้วย --db <path>
"""
import argparse
from getpass import getpass
import auth

from local_config import DB_PATH


def main():
    p = argparse.ArgumentParser(description="QC Inspection — user management")
    p.add_argument("--db", default=DB_PATH)
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("list")

    a = sub.add_parser("add")
    a.add_argument("username")
    a.add_argument("password", nargs="?")
    a.add_argument("--name", default=None)
    a.add_argument("--role", default="intermediate", choices=list(auth.ROLES))

    pw = sub.add_parser("passwd")
    pw.add_argument("username")
    pw.add_argument("password")

    d = sub.add_parser("delete")
    d.add_argument("username")

    args = p.parse_args()
    auth.init_auth(args.db)

    if args.cmd == "list":
        for u in auth.list_users():
            print(f"{u['username']:<20} {u['role']:<13} {u['display_name'] or ''}")
    elif args.cmd == "add":
        auth.create_user(args.username, args.password or getpass("Password: "), args.name, args.role)
        print(f"saved user '{args.username}'")
    elif args.cmd == "passwd":
        users = {u["username"]: u for u in auth.list_users()}
        if args.username not in users:
            raise SystemExit(f"user '{args.username}' not found")
        u = users[args.username]
        auth.create_user(args.username, args.password, u["display_name"], u["role"])
        print(f"password changed for '{args.username}'")
    elif args.cmd == "delete":
        print("deleted" if auth.delete_user(args.username) else "not found")


if __name__ == "__main__":
    main()
