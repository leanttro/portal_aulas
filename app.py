import os, sqlite3, secrets
from datetime import datetime, timedelta
from functools import wraps
from flask import Flask, render_template, request, redirect, url_for, session, flash, g, abort
from werkzeug.security import generate_password_hash, check_password_hash

BASE = os.path.abspath(os.path.dirname(__file__))
DB_PATH = os.environ.get("DATABASE_PATH", os.path.join(BASE, "instance", "portal.db"))
app = Flask(__name__)
# Em produção, configure SECRET_KEY fixa e forte via variável de ambiente.
# O fallback aleatório evita uma chave previsível em desenvolvimento.
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE", "0") == "1",
)

def generate_csrf_token():
    """Gera um token CSRF associado à sessão atual."""
    if "csrf_token" not in session:
        session["csrf_token"] = secrets.token_urlsafe(32)
    return session["csrf_token"]

app.jinja_env.globals["csrf_token"] = generate_csrf_token

@app.before_request
def protect_post_requests():
    """Rejeita POST sem token CSRF válido antes de executar qualquer rota."""
    if request.method == "POST":
        expected = session.get("csrf_token", "")
        submitted = request.form.get("csrf_token", "")
        if not expected or not submitted or not secrets.compare_digest(expected, submitted):
            abort(400, description="Token de segurança inválido ou expirado. Atualize a página e tente novamente.")

def db():
    if "db" not in g:
        os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys=ON")
    return g.db

@app.teardown_appcontext
def close_db(exc):
    conn = g.pop("db", None)
    if conn is not None: conn.close()

def init_db():
    conn = sqlite3.connect(DB_PATH)
    conn.executescript("""
    PRAGMA foreign_keys=ON;
    CREATE TABLE IF NOT EXISTS users(
      id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT UNIQUE NOT NULL,
      whatsapp TEXT NOT NULL, password_hash TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'student',
      created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS wallets(
      user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
      balance_cents INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS wallet_transactions(
      id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
      amount_cents INTEGER NOT NULL, description TEXT NOT NULL, created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS classes(
      id INTEGER PRIMARY KEY, title TEXT NOT NULL, description TEXT DEFAULT '',
      starts_at TEXT NOT NULL, duration_minutes INTEGER NOT NULL DEFAULT 60,
      price_cents INTEGER NOT NULL DEFAULT 0, min_students INTEGER NOT NULL DEFAULT 3,
      max_students INTEGER NOT NULL DEFAULT 5, allow_below_min INTEGER NOT NULL DEFAULT 0,
      status TEXT NOT NULL DEFAULT 'open', meeting_url TEXT DEFAULT '',
      created_at TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS bookings(
      id INTEGER PRIMARY KEY, class_id INTEGER NOT NULL REFERENCES classes(id),
      user_id INTEGER NOT NULL REFERENCES users(id), status TEXT NOT NULL DEFAULT 'confirmed',
      amount_cents INTEGER NOT NULL, created_at TEXT NOT NULL,
      UNIQUE(class_id,user_id)
    );
    CREATE TABLE IF NOT EXISTS contents(
      id INTEGER PRIMARY KEY, title TEXT NOT NULL, summary TEXT DEFAULT '',
      body TEXT DEFAULT '', url TEXT DEFAULT '', access_level TEXT NOT NULL DEFAULT 'public',
      published INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL
    );
    """)
    # Admin inicial configurável por variáveis de ambiente
    email = os.environ.get("ADMIN_EMAIL", "admin@leanttro.com").lower()
    password = os.environ.get("ADMIN_PASSWORD") or secrets.token_urlsafe(18)
    row = conn.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone()
    if not row:
        cur = conn.execute("INSERT INTO users(name,email,whatsapp,password_hash,role,created_at) VALUES(?,?,?,?,?,?)",
            ("Administrador", email, "", generate_password_hash(password), "admin", datetime.now().isoformat(timespec="minutes")))
        conn.execute("INSERT INTO wallets(user_id,balance_cents,updated_at) VALUES(?,?,?)",
            (cur.lastrowid, 0, datetime.now().isoformat(timespec="minutes")))
        if not os.environ.get("ADMIN_PASSWORD"):
            print("[SEGURANÇA] ADMIN_PASSWORD não definida. Senha inicial aleatória criada: " + password)
    conn.commit(); conn.close()

def current_user():
    if "user_id" not in session: return None
    return db().execute("SELECT * FROM users WHERE id=?", (session["user_id"],)).fetchone()

@app.context_processor
def inject_user():
    return {"current_user": current_user(), "brand_logo": "https://res.cloudinary.com/dhu1cqvrb/image/upload/f_auto,q_auto,h_80/v1779207400/leanttro_bohuce.png"}

def login_required(fn):
    @wraps(fn)
    def wrapper(*a, **kw):
        if not current_user():
            flash("Entre na sua conta para continuar.", "info")
            return redirect(url_for("login", next=request.path))
        return fn(*a, **kw)
    return wrapper

def admin_required(fn):
    @wraps(fn)
    def wrapper(*a, **kw):
        u=current_user()
        if not u or u["role"] != "admin": abort(403)
        return fn(*a, **kw)
    return wrapper

@app.route("/")
def index():
    upcoming = db().execute("SELECT * FROM workshops WHERE status='open' AND starts_at>=? ORDER BY starts_at LIMIT 3",
                             (datetime.now().isoformat(timespec="minutes"),)).fetchall()
    return render_template("portal.html", page="index", upcoming=upcoming,
                           settings={r["key"]:r["value"] for r in db().execute("SELECT * FROM portal_settings")})

@app.route("/metodologia")
def metodologia(): return render_template("portal.html", page="metodologia")

@app.route("/conteudos")
def conteudos():
    u=current_user()
    levels=["public"]
    if u: levels.append("registered")
    if u and u["role"] in ("student","admin"): levels.append("student")
    q="SELECT * FROM contents WHERE published=1 AND access_level IN ("+",".join("?"*len(levels))+") ORDER BY created_at DESC"
    return render_template("portal.html", page="conteudos", contents=db().execute(q, levels).fetchall())

@app.route("/cadastro", methods=["GET","POST"])
def cadastro():
    if request.method=="POST":
        name=request.form.get("name","").strip(); email=request.form.get("email","").strip().lower()
        whatsapp=request.form.get("whatsapp","").strip(); password=request.form.get("password","")
        if not all([name,email,whatsapp,password]) or len(password)<8:
            flash("Preencha todos os campos. A senha precisa ter pelo menos 8 caracteres.", "error")
        else:
            try:
                cur=db().execute("INSERT INTO users(name,email,whatsapp,password_hash,created_at) VALUES(?,?,?,?,?)",
                    (name,email,whatsapp,generate_password_hash(password),datetime.now().isoformat(timespec="minutes")))
                db().execute("INSERT INTO wallets(user_id,updated_at) VALUES(?,?)",(cur.lastrowid,datetime.now().isoformat(timespec="minutes")))
                db().execute("INSERT OR IGNORE INTO student_credits(user_id,balance,updated_at) VALUES(?,?,?)",(cur.lastrowid,0,datetime.now().isoformat(timespec="minutes")))
                db().commit(); session["user_id"]=cur.lastrowid
                flash("Cadastro criado. Sua área de aluno está liberada.", "success")
                return redirect(url_for("aluno"))
            except sqlite3.IntegrityError: flash("Este e-mail já está cadastrado.", "error")
    return render_template("portal.html", page="cadastro")

@app.route("/login", methods=["GET","POST"])
def login():
    if request.method=="POST":
        email=request.form.get("email","").strip().lower()
        user=db().execute("SELECT * FROM users WHERE email=?",(email,)).fetchone()
        if user and check_password_hash(user["password_hash"],request.form.get("password","")):
            session.clear(); session["user_id"]=user["id"]
            return redirect(request.args.get("next") or url_for("aluno"))
        flash("E-mail ou senha inválidos.", "error")
    return render_template("portal.html", page="login")

@app.route("/sair", methods=["POST"])
def sair():
    session.clear()
    return redirect(url_for("index"))

@app.route("/recuperar-senha", methods=["GET","POST"])
def recuperar_senha():
    if request.method=="POST":
        # MVP: não revela se o e-mail existe. Fluxo real de envio depende da configuração SMTP.
        flash("Se o e-mail estiver cadastrado, entre em contato com atendimento@leanttro.com para redefinir sua senha. O envio automático será ativado na próxima etapa.", "info")
        return redirect(url_for("login"))
    return render_template("portal.html", page="recuperar_senha")

@app.route("/aluno")
@login_required
def aluno():
    if current_user()["role"]=="admin": return redirect(url_for("education.education_admin"))
    return redirect(url_for("education.my_participations"))

# Endereços antigos levam para as telas novas
@app.route("/agenda")
def agenda(): return redirect(url_for("education.workshops"))

@app.route("/minhas-aulas")
@app.route("/biblioteca")
@login_required
def antigas():
    return redirect(url_for("conteudos" if request.path=="/biblioteca" else "education.my_participations"))

@app.route("/perfil", methods=["GET","POST"])
@login_required
def perfil():
    u=current_user()
    if request.method=="POST":
        db().execute("UPDATE users SET name=?,whatsapp=? WHERE id=?",
          (request.form.get("name","").strip(),request.form.get("whatsapp","").strip(),u["id"]))
        db().commit(); flash("Perfil atualizado.", "success"); return redirect(url_for("perfil"))
    return render_template("portal.html", page="perfil")

@app.route("/admin")
@admin_required
def admin():
    return redirect(url_for("education.education_admin"))

@app.errorhandler(403)
def forbidden(e): return render_template("portal.html", page="erro", code=403, message="Você não tem permissão para acessar esta página."),403
@app.errorhandler(404)
def not_found(e): return render_template("portal.html", page="erro", code=404, message="Esta página não foi encontrada."),404

with app.app_context():
    init_db()

# Módulo educacional incremental: preserva rotas e funcionalidades legadas.
if __name__ == "__main__":
    import sys
    sys.modules.setdefault("app", sys.modules[__name__])
import education  # noqa: E402,F401

if __name__=="__main__":
    app.run(host="0.0.0.0",port=int(os.environ.get("PORT",5000)),debug=os.environ.get("FLASK_DEBUG")=="1")
