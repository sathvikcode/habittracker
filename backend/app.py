import os
import sqlite3
import uuid
from datetime import date, timedelta
from flask import Flask, request, jsonify, send_from_directory
from flask_cors import CORS

app = Flask(__name__, static_folder=None)
CORS(app)  # not strictly required, but safe to keep

# ---------- Database ----------
DB_PATH = os.path.join(os.path.dirname(__file__), "habits.db")

def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_db():
    conn = get_db()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS sessions (
            token TEXT PRIMARY KEY,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS habits (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            category TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS completions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            habit_id INTEGER NOT NULL,
            date TEXT NOT NULL,
            FOREIGN KEY (habit_id) REFERENCES habits (id),
            UNIQUE(habit_id, date)
        );
    """)
    conn.commit()
    conn.close()

# Auto‑create on first run
init_db()

# ---------- In‑memory session store (resets on deploy, acceptable for demo) ----------
SESSIONS = {}  # token -> "valid"

# Fixed 4‑digit PIN
VALID_PIN = "1234"

# ---------- Helpers ----------
def check_auth():
    token = request.headers.get("X-Token")
    if not token or token not in SESSIONS:
        return False
    return True

def calc_streaks(habit_ids):
    """Return dict of habit_id -> streak (consecutive days up to today)."""
    today = date.today()
    conn = get_db()
    streaks = {}
    for hid in habit_ids:
        rows = conn.execute(
            "SELECT date FROM completions WHERE habit_id = ? ORDER BY date DESC",
            (hid,)
        ).fetchall()
        streak = 0
        # check if today is completed
        if rows and rows[0]["date"] == str(today):
            streak = 1
            expected = today - timedelta(days=1)
            for row in rows[1:]:
                if row["date"] == str(expected):
                    streak += 1
                    expected -= timedelta(days=1)
                else:
                    break
        else:
            # today not completed, streak might be yesterday
            if rows and rows[0]["date"] == str(today - timedelta(days=1)):
                streak = 1
                expected = today - timedelta(days=2)
                for row in rows[1:]:
                    if row["date"] == str(expected):
                        streak += 1
                        expected -= timedelta(days=1)
                    else:
                        break
            else:
                streak = 0
        streaks[hid] = streak
    conn.close()
    return streaks

# ---------- Frontend serving ----------
@app.route("/")
def serve_frontend():
    # serve index.html from ../frontend relative to this file
    frontend_folder = os.path.join(os.path.dirname(__file__), "..", "frontend")
    return send_from_directory(frontend_folder, "index.html")

# ---------- Auth API ----------
@app.route("/api/login", methods=["POST"])
def login():
    data = request.get_json()
    pin = data.get("pin", "")
    if pin == VALID_PIN:
        token = str(uuid.uuid4())
        SESSIONS[token] = True
        return jsonify({"token": token}), 200
    return jsonify({"error": "Invalid PIN"}), 401

# ---------- Habit CRUD ----------
@app.route("/api/habits", methods=["GET"])
def get_habits():
    if not check_auth():
        return jsonify({"error": "Unauthorized"}), 401
    conn = get_db()
    habits = conn.execute("SELECT * FROM habits ORDER BY id").fetchall()
    habit_list = [dict(h) for h in habits]
    # attach streak info
    hid_list = [h["id"] for h in habits]
    streaks = calc_streaks(hid_list)
    for h in habit_list:
        h["streak"] = streaks.get(h["id"], 0)
        # also check if completed today
        today = str(date.today())
        comp = conn.execute("SELECT 1 FROM completions WHERE habit_id=? AND date=?", (h["id"], today)).fetchone()
        h["completed_today"] = bool(comp)
    conn.close()
    return jsonify(habit_list)

@app.route("/api/habits", methods=["POST"])
def add_habit():
    if not check_auth():
        return jsonify({"error": "Unauthorized"}), 401
    data = request.get_json()
    name = data.get("name")
    category = data.get("category")
    if not name or not category:
        return jsonify({"error": "name and category required"}), 400
    allowed_cats = ["Health", "Fitness", "Study", "Sleep", "Other"]
    if category not in allowed_cats:
        return jsonify({"error": "Invalid category"}), 400
    conn = get_db()
    conn.execute("INSERT INTO habits (name, category) VALUES (?, ?)", (name, category))
    conn.commit()
    conn.close()
    return jsonify({"status": "ok"}), 201

@app.route("/api/habits/<int:habit_id>", methods=["DELETE"])
def delete_habit(habit_id):
    if not check_auth():
        return jsonify({"error": "Unauthorized"}), 401
    conn = get_db()
    conn.execute("DELETE FROM completions WHERE habit_id=?", (habit_id,))
    conn.execute("DELETE FROM habits WHERE id=?", (habit_id,))
    conn.commit()
    conn.close()
    return jsonify({"status": "ok"})

@app.route("/api/habits/<int:habit_id>/complete", methods=["POST"])
def complete_habit(habit_id):
    if not check_auth():
        return jsonify({"error": "Unauthorized"}), 401
    today = str(date.today())
    conn = get_db()
    try:
        conn.execute("INSERT INTO completions (habit_id, date) VALUES (?, ?)", (habit_id, today))
        conn.commit()
    except sqlite3.IntegrityError:
        # already completed today
        pass
    conn.close()
    return jsonify({"status": "ok"})

# ---------- Dashboard data ----------
@app.route("/api/dashboard", methods=["GET"])
def dashboard():
    if not check_auth():
        return jsonify({"error": "Unauthorized"}), 401
    today = date.today()
    last_7 = [(today - timedelta(days=i)).isoformat() for i in range(6, -1, -1)]
    conn = get_db()
    # total habits count
    total_habits = conn.execute("SELECT COUNT(*) as cnt FROM habits").fetchone()["cnt"]
    # completions per day
    daily_counts = []
    for d in last_7:
        cnt = conn.execute("SELECT COUNT(*) as cnt FROM completions WHERE date=?", (d,)).fetchone()["cnt"]
        daily_counts.append(cnt)
    conn.close()
    return jsonify({
        "labels": last_7,
        "completions": daily_counts,
        "total_habits": total_habits
    })

if __name__ == "__main__":
    app.run(debug=True)