import hmac
import os
import secrets
import sqlite3
import time
from functools import wraps

from flask import (
    Flask, abort, flash, g, redirect, render_template, request, session, url_for,
)
from markupsafe import Markup

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("DB_PATH", os.path.join(BASE_DIR, "store.db"))

DEFAULT_SECRET = "dev-secret-change-me"
DEFAULT_ADMIN_PASSWORD = "admin123"
IS_PRODUCTION = os.environ.get("APP_ENV", "development") == "production"

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", DEFAULT_SECRET)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=IS_PRODUCTION,
    MAX_CONTENT_LENGTH=64 * 1024,
)

ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", DEFAULT_ADMIN_PASSWORD)
STORE_NAME = os.environ.get("STORE_NAME", "ركن الفرح")
STORE_PHONE = os.environ.get("STORE_PHONE", "07700000000")

if IS_PRODUCTION and (app.secret_key == DEFAULT_SECRET or ADMIN_PASSWORD == DEFAULT_ADMIN_PASSWORD):
    raise RuntimeError(
        "In production you must set SECRET_KEY and ADMIN_PASSWORD environment variables."
    )

# Simple in-memory login throttle: max attempts per IP within a window.
LOGIN_MAX_ATTEMPTS = 5
LOGIN_WINDOW_SECONDS = 300
_login_attempts = {}

CATEGORIES = {
    "stationery": {"name": "قرطاسية", "emoji": "✏️"},
    "toys": {"name": "ألعاب", "emoji": "🧸"},
    "gifts": {"name": "هدايا", "emoji": "🎁"},
}

ORDER_STATUSES = {
    "new": "جديد",
    "processing": "قيد التجهيز",
    "delivered": "تم التسليم",
    "cancelled": "ملغي",
}


# ---------------------------------------------------------------- database
def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


SCHEMA = """
CREATE TABLE IF NOT EXISTS products (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    price INTEGER NOT NULL,
    description TEXT DEFAULT '',
    emoji TEXT DEFAULT '🎁',
    image_url TEXT DEFAULT '',
    stock INTEGER NOT NULL DEFAULT 0,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    phone TEXT NOT NULL,
    address TEXT NOT NULL,
    notes TEXT DEFAULT '',
    total INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'new',
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS order_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
    product_id INTEGER,
    name TEXT NOT NULL,
    price INTEGER NOT NULL,
    qty INTEGER NOT NULL
);
"""

SEED_PRODUCTS = [
    # name, category, price (IQD), description, emoji, stock
    ("دفتر مدرسي 100 ورقة", "stationery", 1500, "دفتر مسطر بغلاف مقوى وورق أبيض ناعم.", "📓", 120),
    ("علبة أقلام ملونة 24 لون", "stationery", 5000, "ألوان زاهية وسهلة الاستخدام للرسم والتلوين.", "🖍️", 60),
    ("حقيبة مدرسية", "stationery", 22000, "حقيبة خفيفة بجيوب متعددة وأحزمة مبطنة.", "🎒", 25),
    ("طقم أقلام حبر 10 قطع", "stationery", 3500, "أقلام حبر جاف بكتابة سلسة.", "🖊️", 200),
    ("لعبة مكعبات تركيب", "toys", 12000, "مكعبات ملونة تنمّي الخيال ومهارات التركيب.", "🧩", 40),
    ("دمية دب كبيرة", "toys", 18000, "دمية ناعمة بحجم 60 سم، مناسبة كهدية.", "🧸", 30),
    ("سيارة تحكم عن بعد", "toys", 25000, "سيارة سريعة بريموت وبطارية قابلة للشحن.", "🚗", 15),
    ("لعبة ذكاء للعائلة", "toys", 9000, "لعبة جماعية ممتعة لجميع الأعمار.", "🎲", 35),
    ("علبة هدية فاخرة", "gifts", 8000, "علبة مزخرفة جاهزة للتعبئة مع شريط.", "🎁", 50),
    ("باقة ورد صناعي", "gifts", 15000, "باقة أنيقة تدوم طويلاً.", "💐", 20),
    ("ميدالية مع اسم", "gifts", 4000, "ميدالية مخصصة بحفر الاسم.", "🔑", 80),
    ("كوب هدية مطبوع", "gifts", 6500, "كوب سيراميك بتصميم هدية جميل.", "☕", 45),
]


def init_db():
    db = sqlite3.connect(DB_PATH)
    db.executescript(SCHEMA)
    count = db.execute("SELECT COUNT(*) FROM products").fetchone()[0]
    if count == 0:
        db.executemany(
            "INSERT INTO products (name, category, price, description, emoji, stock) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            SEED_PRODUCTS,
        )
    db.commit()
    db.close()


# ---------------------------------------------------------------- helpers
@app.template_filter("money")
def money(value):
    return f"{int(value):,} د.ع"


@app.context_processor
def inject_globals():
    cart = session.get("cart", {})
    return {
        "store_name": STORE_NAME,
        "store_phone": STORE_PHONE,
        "categories": CATEGORIES,
        "order_statuses": ORDER_STATUSES,
        "cart_count": sum(cart.values()),
        "is_admin": session.get("admin", False),
    }


# ---------------------------------------------------------------- security
def csrf_token():
    token = session.get("_csrf")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf"] = token
    return token


app.jinja_env.globals["csrf_field"] = lambda: Markup(
    f'<input type="hidden" name="csrf_token" value="{csrf_token()}">'
)


@app.before_request
def protect_csrf():
    if request.method in ("POST", "PUT", "PATCH", "DELETE"):
        sent = request.form.get("csrf_token", "")
        expected = session.get("_csrf", "")
        if not expected or not hmac.compare_digest(sent, expected):
            abort(400)


@app.after_request
def security_headers(resp):
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    resp.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; img-src 'self' https: data:; "
        "style-src 'self' https://fonts.googleapis.com 'unsafe-inline'; "
        "font-src https://fonts.gstatic.com; script-src 'self' 'unsafe-inline'; "
        "frame-ancestors 'none'",
    )
    return resp


def login_blocked(ip):
    now = time.time()
    attempts = [t for t in _login_attempts.get(ip, []) if now - t < LOGIN_WINDOW_SECONDS]
    _login_attempts[ip] = attempts
    return len(attempts) >= LOGIN_MAX_ATTEMPTS


def register_failed_login(ip):
    _login_attempts.setdefault(ip, []).append(time.time())


def safe_next(target):
    """Allow only internal /admin redirects (blocks open-redirect tricks)."""
    if target.startswith("/admin") and not target.startswith("//"):
        return target
    return None


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("admin"):
            return redirect(url_for("admin_login", next=request.path))
        return view(*args, **kwargs)
    return wrapped


def cart_lines():
    """Return (lines, total) for the session cart, dropping vanished products."""
    cart = session.get("cart", {})
    lines, total = [], 0
    if not cart:
        return lines, total
    db = get_db()
    marks = ",".join("?" * len(cart))
    rows = db.execute(
        f"SELECT * FROM products WHERE id IN ({marks})", [int(i) for i in cart]
    ).fetchall()
    for row in rows:
        qty = min(cart[str(row["id"])], row["stock"])
        if qty <= 0:
            continue
        subtotal = qty * row["price"]
        total += subtotal
        lines.append({"product": row, "qty": qty, "subtotal": subtotal})
    return lines, total


def parse_int(value, default=0, minimum=0):
    try:
        return max(minimum, int(value))
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------- storefront
@app.route("/")
def index():
    db = get_db()
    latest = db.execute(
        "SELECT * FROM products ORDER BY id DESC LIMIT 8"
    ).fetchall()
    return render_template("index.html", products=latest)


@app.route("/category/<slug>")
def category(slug):
    if slug not in CATEGORIES:
        abort(404)
    db = get_db()
    products = db.execute(
        "SELECT * FROM products WHERE category = ? ORDER BY id DESC", (slug,)
    ).fetchall()
    return render_template(
        "category.html", products=products, title=CATEGORIES[slug]["name"], slug=slug
    )


@app.route("/search")
def search():
    q = request.args.get("q", "").strip()
    products = []
    if q:
        like = f"%{q}%"
        products = get_db().execute(
            "SELECT * FROM products WHERE name LIKE ? OR description LIKE ? ORDER BY id DESC",
            (like, like),
        ).fetchall()
    return render_template("category.html", products=products, title=f"نتائج البحث: {q}", slug=None)


@app.route("/product/<int:product_id>")
def product(product_id):
    row = get_db().execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
    if row is None:
        abort(404)
    return render_template("product.html", p=row)


# ---------------------------------------------------------------- cart
@app.route("/cart")
def cart():
    lines, total = cart_lines()
    return render_template("cart.html", lines=lines, total=total)


@app.route("/cart/add/<int:product_id>", methods=["POST"])
def cart_add(product_id):
    row = get_db().execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
    if row is None:
        abort(404)
    qty = parse_int(request.form.get("qty"), default=1, minimum=1)
    cart = session.get("cart", {})
    new_qty = min(cart.get(str(product_id), 0) + qty, row["stock"])
    if new_qty <= 0:
        flash("هذا المنتج غير متوفر حالياً.", "error")
        return redirect(request.referrer or url_for("index"))
    cart[str(product_id)] = new_qty
    session["cart"] = cart
    flash(f"تمت إضافة «{row['name']}» إلى السلة.", "ok")
    return redirect(request.referrer or url_for("cart"))


@app.route("/cart/update", methods=["POST"])
def cart_update():
    cart = {}
    db = get_db()
    for key, value in request.form.items():
        if not key.startswith("qty_"):
            continue
        pid = parse_int(key[4:], default=0)
        qty = parse_int(value, default=0)
        row = db.execute("SELECT stock FROM products WHERE id = ?", (pid,)).fetchone()
        if row and qty > 0:
            cart[str(pid)] = min(qty, row["stock"])
    session["cart"] = cart
    return redirect(url_for("cart"))


@app.route("/cart/remove/<int:product_id>", methods=["POST"])
def cart_remove(product_id):
    cart = session.get("cart", {})
    cart.pop(str(product_id), None)
    session["cart"] = cart
    return redirect(url_for("cart"))


@app.route("/checkout", methods=["GET", "POST"])
def checkout():
    lines, total = cart_lines()
    if not lines:
        flash("سلتك فارغة.", "error")
        return redirect(url_for("cart"))

    if request.method == "POST":
        name = request.form.get("name", "").strip()
        phone = request.form.get("phone", "").strip()
        address = request.form.get("address", "").strip()
        notes = request.form.get("notes", "").strip()
        if not (name and phone and address):
            flash("يرجى تعبئة الاسم ورقم الهاتف والعنوان.", "error")
            return render_template("checkout.html", lines=lines, total=total, form=request.form)

        db = get_db()
        cur = db.execute(
            "INSERT INTO orders (name, phone, address, notes, total) VALUES (?, ?, ?, ?, ?)",
            (name, phone, address, notes, total),
        )
        order_id = cur.lastrowid
        for line in lines:
            p = line["product"]
            db.execute(
                "INSERT INTO order_items (order_id, product_id, name, price, qty) VALUES (?, ?, ?, ?, ?)",
                (order_id, p["id"], p["name"], p["price"], line["qty"]),
            )
            db.execute(
                "UPDATE products SET stock = MAX(stock - ?, 0) WHERE id = ?",
                (line["qty"], p["id"]),
            )
        db.commit()
        session["cart"] = {}
        return redirect(url_for("order_done", order_id=order_id))

    return render_template("checkout.html", lines=lines, total=total, form={})


@app.route("/order/<int:order_id>/done")
def order_done(order_id):
    order = get_db().execute("SELECT * FROM orders WHERE id = ?", (order_id,)).fetchone()
    if order is None:
        abort(404)
    return render_template("order_done.html", order=order)


# ---------------------------------------------------------------- admin
@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():
    if request.method == "POST":
        ip = request.remote_addr or "unknown"
        if login_blocked(ip):
            flash("محاولات كثيرة. حاول مرة أخرى بعد بضع دقائق.", "error")
            return render_template("admin_login.html"), 429
        sent = request.form.get("password", "")
        if hmac.compare_digest(sent.encode(), ADMIN_PASSWORD.encode()):
            session.clear()
            session["admin"] = True
            return redirect(safe_next(request.args.get("next", "")) or url_for("admin_products"))
        register_failed_login(ip)
        flash("كلمة المرور غير صحيحة.", "error")
    return render_template("admin_login.html")


@app.route("/admin/logout")
def admin_logout():
    session.pop("admin", None)
    return redirect(url_for("index"))


@app.route("/admin")
@admin_required
def admin_products():
    products = get_db().execute("SELECT * FROM products ORDER BY id DESC").fetchall()
    return render_template("admin_products.html", products=products)


def read_product_form():
    f = request.form
    return {
        "name": f.get("name", "").strip(),
        "category": f.get("category", ""),
        "price": parse_int(f.get("price")),
        "description": f.get("description", "").strip(),
        "emoji": f.get("emoji", "").strip() or "🎁",
        "image_url": f.get("image_url", "").strip(),
        "stock": parse_int(f.get("stock")),
    }


@app.route("/admin/product/new", methods=["GET", "POST"])
@admin_required
def admin_product_new():
    if request.method == "POST":
        data = read_product_form()
        if not data["name"] or data["category"] not in CATEGORIES or data["price"] <= 0:
            flash("يرجى إدخال الاسم والقسم وسعر صحيح.", "error")
            return render_template("admin_product_form.html", p=data, mode="new")
        db = get_db()
        db.execute(
            "INSERT INTO products (name, category, price, description, emoji, image_url, stock) "
            "VALUES (:name, :category, :price, :description, :emoji, :image_url, :stock)",
            data,
        )
        db.commit()
        flash("تمت إضافة المنتج.", "ok")
        return redirect(url_for("admin_products"))
    return render_template(
        "admin_product_form.html",
        p={"name": "", "category": "stationery", "price": "", "description": "",
           "emoji": "🎁", "image_url": "", "stock": 10},
        mode="new",
    )


@app.route("/admin/product/<int:product_id>/edit", methods=["GET", "POST"])
@admin_required
def admin_product_edit(product_id):
    db = get_db()
    row = db.execute("SELECT * FROM products WHERE id = ?", (product_id,)).fetchone()
    if row is None:
        abort(404)
    if request.method == "POST":
        data = read_product_form()
        if not data["name"] or data["category"] not in CATEGORIES or data["price"] <= 0:
            flash("يرجى إدخال الاسم والقسم وسعر صحيح.", "error")
            return render_template("admin_product_form.html", p=data, mode="edit", pid=product_id)
        data["id"] = product_id
        db.execute(
            "UPDATE products SET name=:name, category=:category, price=:price, "
            "description=:description, emoji=:emoji, image_url=:image_url, stock=:stock "
            "WHERE id=:id",
            data,
        )
        db.commit()
        flash("تم حفظ التعديلات.", "ok")
        return redirect(url_for("admin_products"))
    return render_template("admin_product_form.html", p=row, mode="edit", pid=product_id)


@app.route("/admin/product/<int:product_id>/delete", methods=["POST"])
@admin_required
def admin_product_delete(product_id):
    db = get_db()
    db.execute("DELETE FROM products WHERE id = ?", (product_id,))
    db.commit()
    flash("تم حذف المنتج.", "ok")
    return redirect(url_for("admin_products"))


@app.route("/admin/orders")
@admin_required
def admin_orders():
    db = get_db()
    orders = db.execute("SELECT * FROM orders ORDER BY id DESC").fetchall()
    items = {}
    for it in db.execute("SELECT * FROM order_items ORDER BY id").fetchall():
        items.setdefault(it["order_id"], []).append(it)
    return render_template("admin_orders.html", orders=orders, items=items)


@app.route("/admin/order/<int:order_id>/status", methods=["POST"])
@admin_required
def admin_order_status(order_id):
    status = request.form.get("status")
    if status in ORDER_STATUSES:
        db = get_db()
        db.execute("UPDATE orders SET status = ? WHERE id = ?", (status, order_id))
        db.commit()
    return redirect(url_for("admin_orders"))


@app.errorhandler(404)
def not_found(_e):
    return render_template("404.html"), 404


init_db()

if __name__ == "__main__":
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1", host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
