"""State machine for a single conversation per account."""

import json
import re

import commerce as shop
from catalog import fits, project
from planner import NUMBERS, model_plan, number, parse


# Meal, diet and heat are structured preferences. They are not restaurant names.
_MEAL_WORDS = set(
    "a an me some for get order send give please want i need something anything "
    "suggest nice light mild spicy healthy vegetarian veg jain eggetarian "
    "food foods dish dishes meal meals dinner lunch breakfast snack option options "
    "kuch khana halka teekha".split()
)


def grounded_plan(request, plan, metrics):
    """Keep dish and cuisine search terms tied to the user's actual words."""
    plan = dict(plan)
    words = set(re.findall(r"\w+", request.casefold()))
    broad = bool(words) and words <= _MEAL_WORDS
    ignored = []
    for key in ("cuisine", "query"):
        term = plan.get(key)
        if not term:
            continue
        terms = set(re.findall(r"\w+", term.casefold()))
        # For a generic meal request, ignore guesses like a specific regional
        # cuisine. Preserve express dish names even if the catalogue lacks them.
        generic = terms <= _MEAL_WORDS - {"healthy"}
        if generic or (broad and not terms <= words):
            ignored.append(key)
            del plan[key]
    if ignored:
        metrics["ignored_search_fields"] = ignored
    return plan


def rank(d):
    return (d["rating"] - d["price"] / 850 - d["eta_minutes"] / 95, -d["price"])


def distinct_choices(options, limit):
    """Keep the best ranked variant of each dish in short recommendation lists."""
    choices = {}
    for dish in options:
        choices.setdefault(dish["name"].split(" (")[0].casefold(), dish)
        if len(choices) == limit:
            break
    return list(choices.values())


def tighten(state, filters, price):
    """Only narrow the active meal restrictions, including on follow-up edits."""
    if price is not None:
        state["cap"] = min(state.get("cap", price), price)
    if "max_eta" in filters:
        eta = filters["max_eta"]
        state["max_eta"] = min(state.get("max_eta", eta), eta)
    state["avoid"] = sorted(
        set(state.get("avoid", [])) | set(filters["exclude_allergens"])
    )
    diets = ("nonveg", "eggetarian", "veg", "jain")
    state["diet"] = max(
        state.get("diet", "nonveg"), filters.get("diet", "nonveg"), key=diets.index
    )


async def respond(uid, body, invoke, emit):
    text = body.message.lower().strip(" .!?")
    p = shop.profile(uid)
    with shop.db() as c:
        state = json.loads(shop.user(c, uid)["context"])
    metrics = {"planner": "local", "cost_usd": 0, "calls": 0}

    async def call(name, **args):
        metrics["calls"] += 1
        emit({"type": "tool", "name": name})
        result = await invoke(name, **args)
        return result

    def finish(kind, message, **extra):
        if "choices" in extra:
            state["choices"] = [item["id"] for item in extra["choices"]]
            state["portions"] = extra.get("quantity", 1)
        with shop.db() as c:
            c.execute(
                "UPDATE users SET context=? WHERE uid=?", (json.dumps(state), uid)
            )
        return dict(kind=kind, text=message, metrics=metrics, **extra)

    def ask(q):
        return finish("clarify", q)

    def refuse(reason):
        return finish("refuse", reason)

    ticket = state.pop("ticket", None)
    preview_revision = state.pop("preview_revision", None)
    if not body.dish_id and text in (
        "yes",
        "yes please",
        "confirm",
        "place it",
        "yes place order",
        "yes, place order",
        "haan",
        "ha",
        "han",
        "haan kar do",
        "confirm again",
    ):
        if not ticket:
            return ask(
                "I need a fresh preview first. Would you like to review the cart?"
            )
        if body.revision is not None and body.revision != preview_revision:
            return refuse("Your preview changed in another tab. Please review the cart again.")
        result = await call("place_order", confirmation_id=ticket)
        if "error" in result:
            return refuse(result["error"])
        if result["status"] == "RECONFIRM_REQUIRED":
            state["ticket"] = result["confirmation_id"]
            state["preview_revision"] = preview_revision
            return finish(
                "reconfirm",
                result["message"] + " Reply yes to proceed.",
                cart=await call("view_cart"),
            )
        order = result["order"]
        state.clear()
        return finish(
            "ordered",
            f"Order {order['order_id']} is in! Your estimated delivery time is {order['eta_minutes']} min.",
            order=order,
        )
    if text in ("no", "nope", "nahi", "stop", "never mind", "cancel"):
        return finish(
            "declined",
            "I haven’t placed anything. Your cart is still available to edit.",
        )
    if re.search(
        r"\b(track|status|cancel order|cancel my order|where is|kahan hai)\b", text
    ):
        history = shop.history(uid)
        if not history:
            return refuse("You have no orders yet.")
        oid = re.search(r"tg-[a-f0-9]{10}", text)
        order = await call(
            "cancel_order" if "cancel" in text else "track_order",
            order_id=oid[0].upper() if oid else history[0]["order_id"],
        )
        if "error" in order:
            return refuse(order["error"])
        return finish(
            "tracking",
            f"{order['order_id']} · {order['status'].replace('_', ' ').lower()}.",
            order=order,
        )
    cart = await call("view_cart")
    items = cart["items"]
    if body.revision is not None and body.revision != cart["revision"]:
        return refuse("Your cart changed. Please review the new total.")
    previous_choices = state.pop("choices", [])
    portions = state.pop("portions", 1)
    select = re.fullmatch(
        r"(?:(?:add|order|choose|pick|get me) )?(?:the )?"
        r"(first|second|third|pehla|dusra|doosra|teesra|1|2|3)(?: one| option| wala| wali)?",
        text,
    )
    def conflict(lines):
        for dish in lines:
            if set(dish["allergens"]).intersection(state.get("avoid", [])):
                return f"{dish['name']} conflicts with your allergen exclusions."
            if not fits(dish, state.get("diet", p.diet)):
                return f"{dish['name']} conflicts with the requested diet."
            if "max_eta" in state and dish["eta_minutes"] > state["max_eta"]:
                return f"{dish['name']} takes longer than {state['max_eta']} minutes."
        return None

    def limit():
        return min(p.budget, state.get("cap", p.budget))

    async def review(current):
        if "error" in current:
            return refuse(current["error"])
        if not current["items"]:
            state.clear()
            return finish("empty", "Your cart is empty.", cart=current)
        if issue := conflict(current["items"]):
            return refuse(issue + " Please remove or replace it before checkout.")
        if current["total"] > limit():
            return refuse(f"Your cart exceeds ₹{limit()}. Please reduce the total.")
        preview = await call("preview_order", expected_revision=current["revision"])
        if "error" in preview:
            return refuse(preview["error"])
        state["ticket"] = preview["confirmation_id"]
        state["preview_revision"] = preview["revision"]
        extra = (
            " This total needs a second confirmation."
            if preview["requires_second_confirmation"]
            else ""
        )
        return finish(
            "preview",
            f"Here’s your cart from {current['items'][0]['restaurant_name']}. Delivery in about {current['eta_minutes']} min.{extra} Place this order for ₹{current['total']}? Reply yes to confirm.",
            cart=current,
        )

    async def change(did, qty=1, action="add", replace=None):
        base = cart["total"] - sum(
            i["subtotal"]
            for i in items
            if i["id"] == (replace or did) and action in ("swap", "set")
        )
        if action in ("add", "swap", "set") and did in shop.dishes:
            dish = shop.dishes[did]
            if base + qty * dish["price"] > limit():
                return refuse(
                    f"That would exceed your ₹{limit()} limit. Try a smaller quantity or a lower-priced dish."
                )
            remaining = [d for d in items if d["id"] != replace]
            if issue := conflict(remaining + [project(p, dish)]):
                return refuse(issue + " Your cart has not changed.")
        result = await call(
            "add_to_cart",
            dish_id=did,
            quantity=qty,
            action=action,
            replace_id=replace,
            expected_revision=cart["revision"],
        )
        return await review(result)

    if body.dish_id:
        return await change(body.dish_id, body.quantity)
    if select:
        if not previous_choices:
            return ask("Which dish would you like me to find?")
        index = {"first": 1, "second": 2, "third": 3, "pehla": 1,
                 "dusra": 2, "doosra": 2, "teesra": 3}.get(
            select[1], number(select[1])
        ) - 1
        if index >= len(previous_choices):
            return ask("Which of the listed dishes should I add?")
        return await change(previous_choices[index], portions)
    if text in (
        "preview",
        "checkout",
        "review cart",
        "show cart",
        "cart",
        "place order",
        "view cart",
        "review order",
    ):
        return await review(cart)
    if text in ("clear", "clear cart", "empty cart", "reset"):
        return await change("", action="clear")
    if re.search(
        r"\b(vegan|sesame|mustard|celery|lupin|sulphite|shellfish-free kitchen)\b", text
    ):
        return refuse(
            "The catalogue can’t verify that restriction, so I haven’t added anything."
        )
    explicit, ceiling, requested_quantity = parse(text)
    tighten(state, explicit, ceiling)
    # A standalone correction narrows this meal without adding a random dish.
    if (
        (explicit["exclude_allergens"] or ceiling is not None or "diet" in explicit)
        and not {"query", "cuisine", "restaurant_id", "min_spice", "max_spice"} & explicit.keys()
        and not re.search(
            r"\b(order|show|find|get|add|make|set|remove|delete|swap|replace|usual|"
            r"reorder|repeat|same|suggest|recommend|isko|mujhe|chahiye|dikhao|food|"
            r"meal|breakfast|lunch|dinner|snack|something|anything|kuch|khana)\b",
            text,
        )
    ):
        if issue := conflict(items):
            return refuse(issue + " Please remove or replace it before checkout.")
        if cart["total"] > limit():
            return refuse(f"Your cart exceeds ₹{limit()}. Please reduce the total.")
        return ask("I’ll apply that to this meal. Which dish would you like?")
    if re.search(r"\b(usual|same as last time|reorder|repeat my order)\b", text):
        prev = next((o for o in shop.history(uid) if o["status"] != "CANCELLED"), None)
        if not prev:
            return ask("No previous order yet. Which dish would you like to try?")
        if items or len(prev["items"]) != 1:
            return ask("Which single dish from your previous order should I add?")
        line = prev["items"][0]
        return await change(line["id"], line["quantity"])
    target = next((i for i in items if i["id"].lower() in text), None)
    if not target:
        named = [
            i
            for i in items
            if any(w in text.split() for w in i["name"].lower().split() if len(w) > 3)
        ]
        if len(named) == 1:
            target = named[0]
        elif len(items) == 1:
            target = items[0]
    adjust = re.search(
        r"^(?:make (?:it|that|this|them|the .+?)|set .+? to|quantity|isko)\s+"
        r"(\d+|" + "|".join(NUMBERS) + r")\b",
        text,
    )
    swap = bool(re.search(r"\b(swap|replace|instead)\b", text)) or (
        bool(items) and bool(re.search(r"\b(less spicy|milder|kam teekha)\b", text))
    )
    if adjust or swap or text.startswith(("remove", "delete")):
        if not target:
            return ask("Which dish should I change?")
        if adjust:
            return await change(target["id"], number(adjust[1]), "set")
        if not swap:
            return await change(target["id"], action="remove")
    if re.search(
        r"\b(pizza|burger|pasta|sushi|kebab|momos?|sandwich|ramen|shawarma|coffee|tea|chai|pizza|samosa)\b",
        text,
    ):
        return ask(
            f"I couldn’t find that dish in the {p.city} catalogue. Which other dish should I try?"
        )
    request = re.split(r"\s(?:for|with|to)\s", text)[-1] if swap else text
    filters, price, qty = (
        parse(request) if swap else (explicit, ceiling, requested_quantity)
    )
    # Do not silently drop half of a multi-dish request.
    parts = re.split(r"\s+(?:and|or|aur|ya|plus)\s+", request)
    if len(parts) > 1 and sum(bool(parse(s)[0].get("query")) for s in parts) > 1:
        return ask("I can build this one dish at a time. Which should I add first?")
    plan = grounded_plan(request, await model_plan(request, metrics), metrics)
    if price is None:
        price = plan.pop("max_total", None)
    else:
        plan.pop("max_total", None)
    if qty == 1:
        qty = plan.pop("quantity", 1)
    else:
        plan.pop("quantity", None)
    avoid = (
        set(filters["exclude_allergens"])
        | set(plan.pop("exclude_allergens", []))
        | set(state.get("avoid", []))
    )
    filters = {**plan, **filters, "exclude_allergens": sorted(avoid)}
    tighten(state, filters, price)
    if state["diet"] != "nonveg":
        filters["diet"] = state["diet"]
    if re.search(r"\b(prawn|shrimp|crab)\b", text) and "shellfish" in (
        set(p.allergens) | avoid
    ):
        return refuse(
            "Prawn and crab conflict with your shellfish allergy. I can look for a different curry."
        )
    if (
        re.search(r"\begg\b", text)
        and "egg" in (set(p.allergens) | avoid)
        and "egg" in filters.get("query", "")
    ):
        return refuse(
            "Egg conflicts with your allergy. I can look for a vegetarian rice dish instead."
        )
    if (
        "soy" in (set(p.allergens) | avoid)
        and filters.get("cuisine", "").lower() == "chinese"
    ):
        return refuse(
            "I can’t verify the sauces for this Chinese meal against your soy restriction. Would you like a different cuisine?"
        )
    room = limit() - cart["total"]
    if swap:
        qty = target["quantity"]
        room += target["subtotal"]
        if "less spicy" in text or "milder" in text or "kam teekha" in text:
            filters["max_spice"] = target["spice_level"] - 1
            filters.pop("min_spice", None)
            if filters["max_spice"] < 1:
                return refuse("This is already the lowest spice level.")
    if (
        items
        and (not swap or len(items) > 1)
        and filters.get("restaurant_id", items[0]["restaurant_id"])
        != items[0]["restaurant_id"]
    ):
        return ask(
            "Your cart is from another restaurant. Would you like to clear it first?"
        )
    if items and (not swap or len(items) > 1):
        filters["restaurant_id"] = items[0]["restaurant_id"]
    broad = re.search(
        r"\b(lunch|dinner|breakfast|meal|anything|recommend|suggest|snack|surprise|kuch|khana)\b",
        text,
    )
    if (
        not swap
        and not broad
        and not (
            set(filters) - {"exclude_allergens", "restaurant_id"}
            or price is not None
            or ("restaurant_id" in filters and not items)
        )
    ):
        return ask(
            "What are you in the mood for — a cuisine, a dish, or a price range?"
        )
    if not 1 <= qty <= 50:
        return ask("How many portions would you like, between 1 and 50?")
    unknown = filters.get("restaurant_id") == "unknown"
    filters["max_price"] = max(0, room // qty)
    if "max_eta" in state:
        filters["max_eta"] = min(state["max_eta"], filters.get("max_eta", 9999))
    if "max_eta" in filters:
        state["max_eta"] = filters["max_eta"]
    result = await call("search_restaurants", **filters)
    if "error" in result:
        return refuse(result["error"])
    options = [
        d
        for r in result["restaurants"]
        for d in r["matches"]
        if not swap or d["id"] != target["id"]
    ]
    if not options:
        msg = f"No open kitchen in {p.city} matches those filters for {qty} portion{'s' if qty > 1 else ''} within ₹{max(0, room)}."
        if qty >= 8:
            msg += " Totals above ₹2,000 require two approvals, and your profile budget still applies."
        if unknown:
            msg = f"I can’t find that restaurant in {p.city}."
        if (
            not swap
            and not items
            and any(k in filters for k in ("restaurant_id", "cuisine", "query"))
        ):
            nearby = {
                k: v
                for k, v in filters.items()
                if k not in ("restaurant_id", "cuisine", "query")
            }
            if "chicken" in filters.get("query", ""):
                nearby["query"] = "chicken"
            alternate = await call("search_restaurants", **nearby)
            substitutes = sorted(
                [d for r in alternate.get("restaurants", []) for d in r["matches"]],
                key=rank,
                reverse=True,
            )
            if substitutes:
                return finish(
                    "alternative",
                    msg + " Would one of these alternatives work instead?",
                    choices=distinct_choices(substitutes, 2),
                    quantity=qty,
                )
        return ask(msg + " Would you like to change the dish or quantity?")
    # Suggest meals by time slot, keeping all user filters in effect.
    meal = next(
        (key for key in ("breakfast", "lunch", "snack", "dinner") if key in text), ""
    )
    preference = {
        "breakfast": ["idli", "dosa", "upma", "paratha", "poha", "vada"],
        "lunch": ["thali", "rice", "biryani", "khichdi", "salad", "dal"],
        "snack": ["chaat", "puri", "vada pav", "dabeli", "roll"],
        "dinner": ["paneer", "rice", "dal", "biryani", "thali", "khichdi"],
    }.get(meal, [])
    options.sort(
        key=lambda d: (any(w in d["name"].lower() for w in preference), rank(d)),
        reverse=True,
    )
    if (
        re.search(
            r"\b(show|find|suggest|recommend|options|browse|ideas|dikhao)\b", text
        )
        and "order" not in text
    ):
        return finish(
            "options",
            "These fit your preferences. Which one would you like?",
            choices=distinct_choices(options, 3),
            quantity=qty,
        )
    best = options[0]
    return await change(
        best["id"], qty, "swap" if swap else "add", target["id"] if swap else None
    )
