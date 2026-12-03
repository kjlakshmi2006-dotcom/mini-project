import sqlite3
from werkzeug.security import generate_password_hash, check_password_hash
from database.db import get_db


def register_student(name, email, password):
    """Registers a student into the `students` table (and syncs `users` for compatibility)."""
    name = name.strip()
    email = email.strip().lower()

    if not name or not email or not password:
        return False, "All fields (Name, Email, Password) are required."

    if len(password) < 6:
        return False, "Password must be at least 6 characters."

    password_hash = generate_password_hash(password)

    conn = get_db()
    cursor = conn.cursor()
    try:
        cursor.execute("""
            INSERT INTO students (name, email, password_hash)
            VALUES (?, ?, ?)
        """, (name, email, password_hash))
        student_id = cursor.lastrowid

        # Also mirror into `users` table if email not present (for legacy compatibility)
        cursor.execute("SELECT id FROM users WHERE LOWER(email) = ?", (email,))
        if not cursor.fetchone():
            base_uname = name
            cursor.execute("SELECT id FROM users WHERE LOWER(username) = LOWER(?)", (base_uname,))
            if cursor.fetchone():
                base_uname = f"{name}_{student_id}"
            cursor.execute("""
                INSERT INTO users (username, email, password_hash, learning_level, diagnostic_completed)
                VALUES (?, ?, ?, 'undetermined', 0)
            """, (base_uname, email, password_hash))

        conn.commit()
        return True, {"id": student_id, "name": name, "username": name, "email": email}
    except sqlite3.IntegrityError:
        return False, "An account with this email address already exists."
    finally:
        conn.close()


def authenticate_student(email_or_name, password):
    """Authenticates a student against `students` (with fallback check in `users`)."""
    query = email_or_name.strip()
    conn = get_db()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT * FROM students
        WHERE LOWER(email) = LOWER(?) OR LOWER(name) = LOWER(?)
        LIMIT 1
    """, (query, query))
    student = cursor.fetchone()

    if student:
        conn.close()
        if not check_password_hash(student["password_hash"], password):
            return False, "Invalid email/name or password."
        s_dict = dict(student)
        s_dict["username"] = s_dict["name"]
        return True, s_dict

    # Fallback: check legacy `users` table and migrate into `students` if valid
    cursor.execute("""
        SELECT * FROM users
        WHERE LOWER(email) = LOWER(?) OR LOWER(username) = LOWER(?)
        LIMIT 1
    """, (query, query))
    user = cursor.fetchone()
    if user and check_password_hash(user["password_hash"], password):
        cursor.execute("""
            INSERT OR IGNORE INTO students (name, email, password_hash)
            VALUES (?, ?, ?)
        """, (user["username"], user["email"], user["password_hash"]))
        conn.commit()
        cursor.execute("SELECT * FROM students WHERE LOWER(email) = LOWER(?)", (user["email"],))
        migrated = cursor.fetchone()
        conn.close()
        if migrated:
            s_dict = dict(migrated)
            s_dict["username"] = s_dict["name"]
            return True, s_dict

    conn.close()
    return False, "Invalid email/name or password."


def get_student_by_id(student_id):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("SELECT id, name, email, created_at FROM students WHERE id = ?", (student_id,))
    student = cursor.fetchone()
    if student:
        conn.close()
        d = dict(student)
        d["username"] = d["name"]
        return d

    cursor.execute(
        "SELECT id, username, email, learning_level, diagnostic_completed, created_at FROM users WHERE id = ?",
        (student_id,)
    )
    user = cursor.fetchone()
    conn.close()
    if user:
        d = dict(user)
        d["name"] = d["username"]
        return d
    return None


# Legacy helpers kept intact for existing test_app.py compatibility
def register_user(username, email, password):
    username = username.strip()
    email = email.strip().lower()

    if not username or not email or not password:
        return False, "All fields are required."

    if len(password) < 6:
        return False, "Password must be at least 6 characters."

    password_hash = generate_password_hash(password)

    conn = get_db()
    cursor = conn.cursor()
    try:
        cursor.execute("""
            INSERT INTO users (username, email, password_hash, learning_level, diagnostic_completed)
            VALUES (?, ?, ?, 'undetermined', 0)
        """, (username, email, password_hash))
        user_id = cursor.lastrowid
        cursor.execute("""
            INSERT OR IGNORE INTO students (name, email, password_hash)
            VALUES (?, ?, ?)
        """, (username, email, password_hash))
        conn.commit()
        return True, {"id": user_id, "username": username, "email": email}
    except sqlite3.IntegrityError as e:
        err_msg = str(e).lower()
        if "username" in err_msg:
            return False, "Username is already taken."
        elif "email" in err_msg:
            return False, "Email address is already registered."
        return False, "Account already exists."
    finally:
        conn.close()


def authenticate_user(username_or_email, password):
    query = username_or_email.strip()
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT * FROM users 
        WHERE LOWER(username) = LOWER(?) OR LOWER(email) = LOWER(?)
    """, (query, query))
    user = cursor.fetchone()
    conn.close()

    if not user:
        return False, "Invalid username/email or password."

    if not check_password_hash(user["password_hash"], password):
        return False, "Invalid username/email or password."

    return True, dict(user)


def get_user_by_id(user_id):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id, username, email, learning_level, diagnostic_completed, created_at FROM users WHERE id = ?",
        (user_id,)
    )
    user = cursor.fetchone()
    conn.close()
    return dict(user) if user else None


def update_user_level(user_id, level, diagnostic_completed=True):
    conn = get_db()
    cursor = conn.cursor()
    cursor.execute("""
        UPDATE users 
        SET learning_level = ?, diagnostic_completed = ?
        WHERE id = ?
    """, (level, 1 if diagnostic_completed else 0, user_id))
    conn.commit()
    conn.close()
