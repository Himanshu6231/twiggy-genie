"""SQLite transactions are the authority for cart ownership and order approval."""

import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import time
from contextlib import contextmanager
from typing import Literal

from pydantic import Field

from catalog import Dish, Profile, Schema, check, dishes, fits, project

DB = os.getenv("DB_PATH", "twiggy.db")
STEP = max(1, int(os.getenv("ORDER_STEP_SECONDS", "20")))
STAGES = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]


@contextmanager
def db():
    con = sqlite3.connect(DB, timeout=8)
    con.row_factory = sqlite3.Row
    try:
        with con:
            con.execute("PRAGMA foreign_keys=ON")
            con.execute("BEGIN IMMEDIATE")
            yield con
    finally:
        con.close()


def setup():
    with db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS users(
            uid TEXT PRIMARY KEY,email TEXT UNIQUE, password TEXT,profile TEXT NOT NULL,
            cart TEXT DEFAULT '{}', revision INTEGER DEFAULT 0, context TEXT DEFAULT '{}');
        CREATE TABLE IF NOT EXISTS sessions(
            digest TEXT PRIMARY KEY,uid TEXT REFERENCES users, expires REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS group_links(
            uid TEXT PRIMARY KEY REFERENCES users, digest TEXT UNIQUE NOT NULL,
            restaurant TEXT NOT NULL, expires REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS previews(
            uid TEXT PRIMARY KEY REFERENCES users, digest TEXT NOT NULL, revision INTEGER,
            expires REAL, second INTEGER DEFAULT 0);
        CREATE TABLE IF NOT EXISTS orders(
            id TEXT PRIMARY KEY,uid TEXT REFERENCES users, snapshot TEXT,created REAL,cancelled INTEGER DEFAULT 0);
        CREATE INDEX IF NOT EXISTS history ON orders(uid,created);
        """)


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


def password_hash(password, salt):
    return hashlib.scrypt(
        password.encode(), salt=salt.encode(), n=2**15, r=8, p=3, maxmem=128 * 1024**2
    ).hex()


def session(c, uid):
    token = secrets.token_urlsafe(32)
    c.execute("DELETE FROM sessions WHERE expires<=?", (time.time(),))
    c.execute(
        "INSERT INTO sessions VALUES (?,?,?)",
        (digest(token), uid, time.time() + 86400 * 7),
    )
    return {"token": token}


def register(p, email=None, password=None):
    uid = secrets.token_hex(16)
    hashed = password_hash(password, uid) if password else None
    with db() as c:
        try:
            c.execute(
                "INSERT INTO users(uid,email,password,profile) VALUES (?,?,?,?)",
                (uid, email, hashed, p.model_dump_json()),
            )
        except sqlite3.IntegrityError:
            raise ValueError("Account already exists. Sign in instead.")
        return session(c, uid)


def login(email, password):
    with db() as c:
        row = c.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
    candidate = password_hash(password, row["uid"] if row else "missing")
    if not row or not hmac.compare_digest(candidate, row["password"]):
        raise ValueError("Incorrect email or password")
    with db() as c:
        return session(c, row["uid"])


def auth(token):
    with db() as c:
        row = c.execute(
            "SELECT uid FROM sessions WHERE digest=? AND expires>?",
            (digest(token), time.time()),
        ).fetchone()
        return row["uid"] if row else None


def user(c, uid):
    return c.execute("SELECT * FROM users WHERE uid=?", (uid,)).fetchone()


def profile(uid):
    with db() as c:
        return Profile.model_validate_json(user(c, uid)["profile"])


def update(uid, p):
    with db() as c:
        c.execute(
            "UPDATE users SET profile=?,cart='{}',context='{}', revision=revision+1 WHERE uid=?",
            (p.model_dump_json(), uid),
        )
        c.execute("DELETE FROM previews WHERE uid=?", (uid,))
        c.execute("DELETE FROM group_links WHERE uid=?", (uid,))
        return p


class Line(Dish):
    quantity: int
    subtotal: int


class Cart(Schema):
    items: list[Line]
    total: int
    budget: int
    eta_minutes: int
    address: str
    city: str
    revision: int


class Preview(Cart):
    confirmation_id: str
    expires_at: float
    requires_second_confirmation: bool


class Order(Cart):
    order_id: str
    status: str
    created: float


class Receipt(Schema):
    status: str
    order: Order | None = None
    confirmation_id: str | None = None
    message: str


def snapshot(row, items=None):
    p = Profile.model_validate_json(row["profile"])
    if items is None:
        items = json.loads(row["cart"])
    lines = []
    for key, qty in items.items():
        if key not in dishes:
            raise ValueError("Unknown dish")
        d = dishes[key]
        check(p, d)
        if not 1 <= qty <= 50:
            raise ValueError("Choose 1–50 portions")
        lines.append(dict(project(p, d), quantity=qty, subtotal=qty * d["price"]))
    if len({i["restaurant_id"] for i in lines}) > 1:
        raise ValueError(
            "One restaurant per cart. Clear it or choose the same kitchen."
        )
    total = sum(i["subtotal"] for i in lines)
    if total > p.budget:
        raise ValueError(
            f"₹{total} exceeds your ₹{p.budget} budget. Change your budget in Profile or choose fewer items."
        )
    return dict(
        items=lines,
        total=total,
        budget=p.budget,
        eta_minutes=max([i["eta_minutes"] for i in lines], default=0),
        city=p.city,
        address=p.address,
        revision=row["revision"],
    )


def view(uid):
    with db() as c:
        return snapshot(user(c, uid))


Action = Literal["add", "set", "remove", "swap", "clear"]


class Portion(Schema):
    dish_id: str = Field(pattern=r"^D[0-9]{4}$")
    quantity: int = Field(default=1, ge=1, le=50)


def check_meal(row, cart):
    """Also enforce restrictions already recorded by Genie across clients."""
    state = json.loads(row["context"])
    if state.get("unverified"):
        raise ValueError(
            "I can’t verify that restriction. Clear the cart to start a new meal."
        )
    if cart["total"] > state.get("cap", cart["budget"]):
        raise ValueError("That exceeds your current meal budget.")
    if cart["eta_minutes"] > state.get("max_eta", cart["eta_minutes"]):
        raise ValueError("That exceeds your current delivery time limit.")
    for line in cart["items"]:
        if set(state.get("avoid", [])).intersection(line["allergens"]):
            raise ValueError(
                "That conflicts with the current meal’s allergen exclusions."
            )
        if not fits(line, state.get("diet", "nonveg")):
            raise ValueError("That conflicts with the current meal’s diet.")


def edit(
    uid,
    dish_id,
    quantity=1,
    action: Action = "add",
    replace_id=None,
    expected_revision=None,
    additional_items=None,
):
    with db() as c:
        row = user(c, uid)
        if expected_revision is not None and row["revision"] != expected_revision:
            raise ValueError("Cart changed. Refresh before editing.")
        items = json.loads(row["cart"])
        if action == "clear":
            items = {}
        elif action == "remove":
            if dish_id not in items:
                raise ValueError("Item is not in your cart")
            del items[dish_id]
        else:
            if action == "swap":
                if replace_id not in items:
                    raise ValueError("Choose an existing entry to replace")
                del items[replace_id]
            items[dish_id] = quantity + (
                0 if action == "set" else items.get(dish_id, 0)
            )
        if additional_items:
            if action != "add":
                raise ValueError("Additional items require the add action.")
            for portion in additional_items:
                items[portion.dish_id] = (
                    items.get(portion.dish_id, 0) + portion.quantity
                )
        # Validate the entire proposed cart before writing even the first line.
        result = snapshot(row, items)
        if action in ("add", "swap", "set"):
            check_meal(row, result)
        save(c, uid, items)
        result["revision"] += 1
        return result


def save(c, uid, items):
    c.execute(
        "UPDATE users SET cart=?,revision=revision+1 WHERE uid=?",
        (json.dumps(items), uid),
    )
    c.execute("DELETE FROM previews WHERE uid=?", (uid,))
    kitchen = dishes[next(iter(items))]["restaurant_id"] if items else ""
    c.execute("DELETE FROM group_links WHERE uid=? AND restaurant<>?", (uid, kitchen))
    if not items:
        # Direct MCP clients and the New chat button can also clear the cart.
        c.execute("UPDATE users SET context='{}' WHERE uid=?", (uid,))


def mint(c, uid, rev, second=False):
    token = secrets.token_urlsafe(32)
    exp = time.time() + 300
    c.execute(
        "INSERT OR REPLACE INTO previews VALUES(?,?,?,?,?)",
        (uid, digest(token), rev, exp, int(second)),
    )
    return token, exp


def preview(uid, expected_revision=None):
    with db() as c:
        row = user(c, uid)
        cart = snapshot(row)
        check_meal(row, cart)
        if not cart["items"]:
            raise ValueError("Your cart is empty")
        if expected_revision is not None and expected_revision != cart["revision"]:
            raise ValueError("Your cart changed. Review it again.")
        # Close invitations in the same transaction that freezes the cart.
        c.execute("DELETE FROM group_links WHERE uid=?", (uid,))
        token, exp = mint(c, uid, cart["revision"])
        return dict(
            cart,
            confirmation_id=token,
            expires_at=exp,
            requires_second_confirmation=cart["total"] > 2000,
        )


def place(uid, confirmation_id):
    with db() as c:
        row = user(c, uid)
        ticket = c.execute("SELECT * FROM previews WHERE uid=?", (uid,)).fetchone()
        if (
            not ticket
            or not hmac.compare_digest(ticket["digest"], digest(confirmation_id))
            or ticket["expires"] <= time.time()
            or ticket["revision"] != row["revision"]
        ):
            raise ValueError(
                "Invalid, used or expired confirmation. Preview your cart again."
            )
        cart = snapshot(row)
        check_meal(row, cart)
        if not cart["items"]:
            raise ValueError("Cart is empty")
        if cart["total"] > 2000 and not ticket["second"]:
            token, _ = mint(c, uid, row["revision"], True)
            return dict(
                status="RECONFIRM_REQUIRED",
                confirmation_id=token,
                message=f"₹{cart['total']} exceeds ₹2,000. Please confirm this total a second time.",
            )
        oid = "TG-" + secrets.token_hex(5).upper()
        now = time.time()
        c.execute(
            "INSERT INTO orders VALUES(?,?,?,?,0)", (oid, uid, json.dumps(cart), now)
        )
        save(c, uid, {})
        return dict(
            status="PLACED",
            message="Order placed",
            order=dict(cart, order_id=oid, status="PLACED", created=now),
        )


def describe(row):
    phase = max(0, min(4, int((time.time() - row["created"]) // STEP)))
    return dict(
        json.loads(row["snapshot"]),
        order_id=row["id"],
        created=row["created"],
        status="CANCELLED" if row["cancelled"] else STAGES[phase],
    )


def track(uid, order_id, cancel=False):
    with db() as c:
        row = c.execute(
            "SELECT * FROM orders WHERE id=? AND uid=?", (order_id, uid)
        ).fetchone()
        if not row:
            raise ValueError("Order not found")
        result = describe(row)
        if cancel:
            if result["status"] not in STAGES[:3]:
                raise ValueError("This order cannot be cancelled now")
            c.execute(
                "UPDATE orders SET cancelled=1 WHERE uid=? AND id=?", (uid, order_id)
            )
            result["status"] = "CANCELLED"
        return result


def history(uid):
    with db() as c:
        return [
            describe(r)
            for r in c.execute(
                "SELECT * FROM orders WHERE uid=? ORDER BY created DESC LIMIT 15",
                (uid,),
            )
        ]
