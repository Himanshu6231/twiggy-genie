"""A temporary, add-only invitation to one kitchen. Checkout stays with the host."""

import json
import secrets
import time

from fastapi import APIRouter, Request
from pydantic import Field

import catalog as cat
import commerce as shop

router = APIRouter(prefix="/api/group", tags=["Group ordering"])
LIFETIME = 15 * 60


class OpenGroup(cat.Schema):
    revision: int = Field(ge=0)


class Invite(cat.Schema):
    invite: str = Field(min_length=40, max_length=64)


class Contribution(Invite):
    revision: int = Field(ge=0)
    dish_id: str = Field(pattern=r"^D[0-9]{4}$")
    quantity: int = Field(ge=1, le=5, default=1)


@router.post("/open")
def open_group(req: Request, body: OpenGroup):
    uid = req.state.uid
    with shop.db() as c:
        host = shop.user(c, uid)
        cart = shop.snapshot(host)
        shop.check_meal(host, cart)
        if cart["revision"] != body.revision:
            raise ValueError("Your cart changed. Refresh before sharing.")
        if not cart["items"]:
            raise ValueError("Add a dish to choose a kitchen first.")
        kitchen = cart["items"][0]["restaurant_id"]
        invite = secrets.token_urlsafe(32)
        expires = time.time() + LIFETIME
        c.execute(
            "DELETE FROM group_links WHERE uid=? OR expires<=?", (uid, time.time())
        )
        c.execute(
            "INSERT INTO group_links VALUES (?,?,?,?)",
            (uid, shop.digest(invite), kitchen, expires),
        )
        # Starting a group invalidates any earlier approval, even before a guest joins.
        c.execute("DELETE FROM previews WHERE uid=?", (uid,))
        state = json.loads(host["context"])
        state.pop("ticket", None)
        state.pop("preview_revision", None)
        c.execute("UPDATE users SET context=? WHERE uid=?", (json.dumps(state), uid))
        return {"invite": invite, "expires_at": expires}


@router.get("/status")
def status(req: Request):
    with shop.db() as c:
        uid = req.state.uid
        link = c.execute(
            "SELECT expires FROM group_links WHERE uid=? AND expires>?",
            (uid, time.time()),
        ).fetchone()
        return {
            "expires_at": link["expires"] if link else None,
            "revision": shop.user(c, uid)["revision"],
        }


@router.post("/close")
def close_group(req: Request):
    with shop.db() as c:
        c.execute("DELETE FROM group_links WHERE uid=?", (req.state.uid,))
        return {"closed": True}


def shared_menu(c, guest_uid, invite):
    link = c.execute(
        "SELECT * FROM group_links WHERE digest=? AND expires>?",
        (shop.digest(invite), time.time()),
    ).fetchone()
    if not link:
        raise ValueError("This invitation has ended. Ask the host for a fresh link.")
    if link["uid"] == guest_uid:
        raise ValueError("This is your invitation. Share it with a friend.")
    host = shop.user(c, link["uid"])
    guest = cat.Profile.model_validate_json(shop.user(c, guest_uid)["profile"])
    owner = cat.Profile.model_validate_json(host["profile"])
    state = json.loads(host["context"])
    cart = shop.snapshot(host)
    shop.check_meal(host, cart)
    kitchen = link["restaurant"]
    cap = min(owner.budget, state.get("cap", owner.budget))
    remaining = min(guest.budget, cap - cart["total"])
    avoid = set(guest.allergens) | set(state.get("avoid", []))
    # Menus are projected at the host's destination. Guests never get the
    # delivery address, profile, private cart lines, session or confirmation ID.
    options = []
    for dish in cat.menu(owner, kitchen)["dishes"]:
        if not cat.fits(dish, guest.diet) or not cat.fits(
            dish, state.get("diet", "nonveg")
        ):
            continue
        if avoid.intersection(dish["allergens"]) or dish["price"] > remaining:
            continue
        if dish["eta_minutes"] > state.get("max_eta", 100000):
            continue
        options.append(dish)
    result = {
        "restaurant": cat.restaurants[kitchen]["name"],
        "city": owner.city,
        "revision": cart["revision"],
        "expires_at": link["expires"],
        "dishes": options,
    }
    return host, result, remaining


@router.post("/menu")
def group_menu(req: Request, body: Invite):
    with shop.db() as c:
        return shared_menu(c, req.state.uid, body.invite)[1]


@router.post("/add")
def contribute(req: Request, body: Contribution):
    with shop.db() as c:
        host, menu, remaining = shared_menu(c, req.state.uid, body.invite)
        if menu["revision"] != body.revision:
            raise ValueError("The group cart changed. Refresh the menu and try again.")
        dish = next((d for d in menu["dishes"] if d["id"] == body.dish_id), None)
        if dish is None or dish["price"] * body.quantity > remaining:
            raise ValueError("That choice no longer fits the group order.")
        items = json.loads(host["cart"])
        items[body.dish_id] = items.get(body.dish_id, 0) + body.quantity
        shop.check_meal(host, shop.snapshot(host, items))
        shop.save(c, host["uid"], items)
        return {"added": dish["name"], "quantity": body.quantity}
