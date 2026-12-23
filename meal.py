"""Match short, explicit multi-dish requests against one kitchen and one budget."""

import re

from planner import parse


def requested_lines(text):
    # Do not treat comma-separated Indian currency amounts as item lists.
    text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text)
    parts = re.split(
        r"\s+(?:and|or|aur|ya|plus|then add|along with|with)\s+|[,;+&]", text
    )
    if len(parts) == 1:
        return []
    lines = []
    unknown = False
    for part in parts:
        phrase = part.strip()
        if not phrase:
            continue
        filters, price, qty = parse(phrase)
        if "query" in filters:
            lines.append((filters, qty))
        elif (
            not any(filters.values())
            and price is None
            and not re.search(
                r"\b(?:no|without|avoid|please|thanks|delivery|deliver|allergic|bina|"
                r"dairy|gluten|nuts?|peanuts?|soy|milk|eggs?|shellfish|for|only)\b",
                phrase,
            )
        ):
            unknown = True
    # Never commit the known half of an unresolved request.
    return None if unknown and lines else lines


async def match_meal(lines, shared, room, call, rank):
    """Each subtotal keeps the best prefix for that kitchen. No cart writes."""
    kitchens = None
    for preferences, qty in lines:
        filters = {
            **shared,
            "query": preferences["query"],
            "dish_only": True,
            "max_matches": 25,
            "max_price": room // qty,
        }
        for field in ("min_spice", "max_spice", "cuisine", "min_rating"):
            if field in preferences:
                filters[field] = preferences[field]
        if preferences.get("restaurant_id", shared.get("restaurant_id")) != shared.get(
            "restaurant_id"
        ):
            return []
        found = await call("search_restaurants", **filters)
        if "error" in found:
            raise ValueError(found["error"])
        next_round = {}
        for restaurant in found["restaurants"]:
            rid = restaurant["id"]
            prefixes = {0: (0, [])} if kitchens is None else kitchens.get(rid, {})
            costs = {}
            for price, (score, picks) in prefixes.items():
                for dish in restaurant["matches"]:
                    total = price + dish["price"] * qty
                    if total > room:
                        continue
                    candidate = score + rank(dish)[0]
                    if total not in costs or candidate > costs[total][0]:
                        costs[total] = candidate, picks + [(dish, qty)]
            if costs:
                next_round[rid] = costs
        if not next_round:
            return []
        kitchens = next_round
    return max(
        (
            (score, -total, picks)
            for costs in kitchens.values()
            for total, (score, picks) in costs.items()
        ),
        key=lambda result: result[:2],
    )[2]
