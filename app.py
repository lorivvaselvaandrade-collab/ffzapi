import os, sqlite3, secrets, string
from datetime import datetime, timezone, timedelta
from functools import wraps
from flask import Flask, request, jsonify, render_template, redirect, url_for, session, flash
from werkzeug.security import generate_password_hash, check_password_hash

ROOT = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("FFZAPI_DB", os.path.join(ROOT, "ffzapi.sqlite3"))
app = Flask(__name__)
app.secret_key = os.environ.get("FFZAPI_SECRET", secrets.token_hex(32))
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE="Lax",
                  SESSION_COOKIE_SECURE=os.environ.get("FFZAPI_HTTPS", "0") == "1")

def db():
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    return c

def now():
    return datetime.now(timezone.utc).isoformat()

def parse_utc(value):
    if not value: return None
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None: parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)

def is_expired(value):
    expiry = parse_utc(value)
    return expiry is not None and expiry <= datetime.now(timezone.utc)

def init_db():
    with db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS admins(id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS licenses(id INTEGER PRIMARY KEY, license_key TEXT UNIQUE NOT NULL,
          hwid TEXT, status TEXT NOT NULL DEFAULT 'active', created_at TEXT NOT NULL, note TEXT DEFAULT '', expires_at TEXT);
        CREATE TABLE IF NOT EXISTS activations(id INTEGER PRIMARY KEY, license_key TEXT NOT NULL,
          hwid TEXT NOT NULL, activated_at TEXT NOT NULL);
        """)
        columns = {r["name"] for r in c.execute("PRAGMA table_info(licenses)").fetchall()}
        if "expires_at" not in columns:
            c.execute("ALTER TABLE licenses ADD COLUMN expires_at TEXT")
            # Keys antigas recebem validade padrão de 30 dias contados da criação.
            legacy = c.execute("SELECT id, created_at FROM licenses WHERE expires_at IS NULL").fetchall()
            for item in legacy:
                try:
                    created = datetime.fromisoformat(item["created_at"])
                    if created.tzinfo is None:
                        created = created.replace(tzinfo=timezone.utc)
                    expiry = (created + timedelta(days=30)).astimezone(timezone.utc).isoformat()
                    c.execute("UPDATE licenses SET expires_at=? WHERE id=?", (expiry, item["id"]))
                except (TypeError, ValueError):
                    pass
        username = os.environ.get("FFZAPI_ADMIN_USER", "ffz")
        password = os.environ.get("FFZAPI_ADMIN_PASSWORD", "trickffz67")
        if not c.execute("SELECT 1 FROM admins WHERE username=?", (username,)).fetchone():
            c.execute("INSERT INTO admins(username,password_hash) VALUES(?,?)",
                      (username, generate_password_hash(password)))

def admin_required(fn):
    @wraps(fn)
    def wrapped(*a, **kw):
        if not session.get("admin"): return redirect(url_for("login"))
        return fn(*a, **kw)
    return wrapped

@app.get("/")
def index():
    return redirect(url_for("dashboard"))

@app.route("/login", methods=["GET","POST"])
def login():
    if request.method == "POST":
        username, password = request.form.get("username",""), request.form.get("password","")
        with db() as c:
            row = c.execute("SELECT * FROM admins WHERE username=?", (username,)).fetchone()
        if row and check_password_hash(row["password_hash"], password):
            session.clear(); session["admin"] = username
            return redirect(url_for("dashboard"))
        flash("Usuário ou senha inválidos.", "error")
    return render_template("login.html")

@app.post("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))

@app.get("/dashboard")
@admin_required
def dashboard():
    with db() as c:
        keys = c.execute("SELECT * FROM licenses ORDER BY id DESC").fetchall()
        last_act_rows = c.execute(
            "SELECT license_key, MAX(activated_at) AS last_activated_at FROM activations GROUP BY license_key"
        ).fetchall()
        last_activations = {r["license_key"]: r["last_activated_at"] for r in last_act_rows}
        total = len(keys)
        banned = sum(1 for key in keys if key["status"] == "banned")
        expired_ids = {
            key["id"] for key in keys
            if key["status"] == "active" and is_expired(key["expires_at"])
        }
        active = sum(
            1 for key in keys
            if key["status"] == "active" and key["id"] not in expired_ids
        )
        bound_keys = [
            {
                "id": key["id"],
                "license_key": key["license_key"],
                "note": key["note"],
                "status": key["status"],
                "hwid": key["hwid"],
                "expires_at": key["expires_at"],
                "last_activated_at": last_activations.get(key["license_key"]) or key["created_at"],
            }
            for key in keys if key["hwid"]
        ]
    return render_template(
        "dashboard.html", keys=keys, total=total, active=active,
        banned=banned, expired_ids=expired_ids, bound_keys=bound_keys
    )

@app.post("/keys/create")
@admin_required
def create_key():
    alphabet = string.ascii_uppercase + string.digits
    key = "FFZ-" + "-".join("".join(secrets.choice(alphabet) for _ in range(5)) for _ in range(3))
    raw_val = request.form.get("duration_value", request.form.get("duration_days", "30"))
    unit = request.form.get("duration_unit", "days")
    try:
        amount = max(0, min(525600, int(raw_val)))
    except ValueError:
        amount = 30
        unit = "days"

    if amount == 0:
        expires_at = None
    elif unit == "minutes":
        expires_at = (datetime.now(timezone.utc) + timedelta(minutes=amount)).replace(microsecond=0).isoformat()
    elif unit == "hours":
        expires_at = (datetime.now(timezone.utc) + timedelta(hours=amount)).replace(microsecond=0).isoformat()
    else:
        amount = min(36500, amount)
        expires_at = (datetime.now(timezone.utc) + timedelta(days=amount)).replace(microsecond=0).isoformat()

    with db() as c:
        c.execute("INSERT INTO licenses(license_key,created_at,note,expires_at) VALUES(?,?,?,?)",
                  (key, now(), request.form.get("note","")[:120], expires_at))
    flash(f"Key criada: {key}", "success")
    return redirect(url_for("dashboard"))

@app.post("/keys/<int:key_id>/reset")
@admin_required
def reset_hwid(key_id):
    with db() as c:
        c.execute("UPDATE licenses SET hwid=NULL WHERE id=?", (key_id,))
        c.execute("DELETE FROM activations WHERE license_key=(SELECT license_key FROM licenses WHERE id=?)", (key_id,))
    flash("HWID resetado. A próxima máquina poderá ativar esta key.", "success")
    return redirect(url_for("dashboard"))

@app.post("/keys/<int:key_id>/delete")
@admin_required
def delete_key(key_id):
    with db() as c:
        row = c.execute("SELECT license_key FROM licenses WHERE id=?", (key_id,)).fetchone()
        if row: c.execute("DELETE FROM activations WHERE license_key=?", (row["license_key"],))
        c.execute("DELETE FROM licenses WHERE id=?", (key_id,))
    flash("Key deletada.", "success")
    return redirect(url_for("dashboard"))

@app.post("/keys/<int:key_id>/ban")
@admin_required
def ban_key(key_id):
    with db() as c: c.execute("UPDATE licenses SET status='banned' WHERE id=?", (key_id,))
    flash("Key banida.", "success")
    return redirect(url_for("dashboard"))

@app.post("/keys/<int:key_id>/unban")
@admin_required
def unban_key(key_id):
    with db() as c: c.execute("UPDATE licenses SET status='active' WHERE id=?", (key_id,))
    flash("Key reativada.", "success")
    return redirect(url_for("dashboard"))

@app.post("/api/v1/license/activate")
def activate():
    data = request.get_json(silent=True) or {}
    key, hwid = str(data.get("key","")).strip(), str(data.get("hwid","")).strip().lower()
    if not key or len(key) > 100 or not hwid or len(hwid) > 256:
        return jsonify(ok=False, message="Key ou HWID inválido."), 400
    with db() as c:
        row = c.execute("SELECT * FROM licenses WHERE license_key=?", (key,)).fetchone()
        if not row: return jsonify(ok=False, message="Key não encontrada."), 404
        if row["status"] != "active": return jsonify(ok=False, message="Esta key está banida/inativa."), 403
        if is_expired(row["expires_at"]):
            return jsonify(ok=False, message="Esta key expirou.", expires_at=row["expires_at"]), 403
        if row["hwid"] and row["hwid"] != hwid:
            return jsonify(ok=False, message="Esta key já está vinculada a outro computador."), 403
        if not row["hwid"]:
            c.execute("UPDATE licenses SET hwid=? WHERE id=? AND hwid IS NULL", (hwid,row["id"]))
            latest = c.execute("SELECT hwid FROM licenses WHERE id=?", (row["id"],)).fetchone()
            if latest["hwid"] != hwid:
                return jsonify(ok=False, message="A key foi ativada em outro computador. Tente novamente."), 409
        c.execute("INSERT INTO activations(license_key,hwid,activated_at) VALUES(?,?,?)",
                  (key, hwid, now()))
    return jsonify(ok=True, message="Licença FFZTRICK validada.", expires_at=row["expires_at"])

@app.post("/api/v1/license/check")
def check_license():
    data = request.get_json(silent=True) or {}
    key, hwid = str(data.get("key","")).strip(), str(data.get("hwid","")).strip().lower()
    if not key or not hwid:
        return jsonify(ok=False, message="Key ou HWID inválido."), 400
    with db() as c:
        row = c.execute("SELECT * FROM licenses WHERE license_key=?", (key,)).fetchone()
        if not row: return jsonify(ok=False, message="Key não encontrada."), 404
        if row["status"] != "active": return jsonify(ok=False, message="Esta key foi desativada ou banida."), 403
        if not row["hwid"] or row["hwid"] != hwid:
            return jsonify(ok=False, message="Esta key não pertence a este computador ou teve o HWID resetado."), 403
        if is_expired(row["expires_at"]):
            return jsonify(ok=False, message="Sua key expirou.", expires_at=row["expires_at"]), 403
        return jsonify(ok=True, message="Licença ativa.", expires_at=row["expires_at"], hwid=row["hwid"])

@app.get("/health")
def health():
    return jsonify(service="ffzapi", status="ok")

init_db()

if __name__ == "__main__":
    app.run(host=os.environ.get("FFZAPI_HOST","127.0.0.1"),
            port=int(os.environ.get("FFZAPI_PORT","5000")), debug=False)
