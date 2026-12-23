"""Immutable seed, public projections and policy shared by every entry point."""

import json
import math
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


def seed(name):
    return json.loads((Path(__file__).parent / "data" / f"{name}.json").read_text())


CENTRES = {
    "Bengaluru": (12.9716, 77.5946),
    "Mumbai": (19.076, 72.8777),
    "Delhi": (28.6139, 77.209),
    "Hyderabad": (17.385, 78.4867),
    "Chennai": (13.0827, 80.2707),
    "Pune": (18.5204, 73.8567),
}
# Free text never crosses the catalogue boundary.
restaurants = {
    r["id"]: {
        k: r[k]
        for k in (
            "id",
            "name",
            "city",
            "cuisine",
            "rating",
            "is_open",
            "lat",
            "lng",
            "open_hours",
            "price_band",
        )
    }
    for r in seed("restaurants")
}
dishes = {d["id"]: d for d in seed("dishes")}
menus = {rid: [] for rid in restaurants}
for d in dishes.values():
    menus[d["restaurant_id"]].append(d)
ALLERGENS = {"egg", "gluten", "dairy", "shellfish", "tree_nut", "peanut", "soy"}
ALIASES = {
    "peanuts": "peanut",
    "moongfali": "peanut",
    "mungfali": "peanut",
    "moongphali": "peanut",
    "peanut_butter": "peanut",
    "groundnut": "peanut",
    "groundnuts": "peanut",
    "milk": "dairy",
    "doodh": "dairy",
    "lactose": "dairy",
    "soya": "soy",
    "eggs": "egg",
    "anda": "egg",
    "ande": "egg",
    "tree_nuts": "tree_nut",
    "wheat": "gluten",
    "cashew": "tree_nut",
    "almond": "tree_nut",
    "almonds": "tree_nut",
    "cashews": "tree_nut",
    "kaju": "tree_nut",
    "badam": "tree_nut",
    "walnuts": "tree_nut",
    "walnut": "tree_nut",
    "shrimp": "shellfish",
    "prawn": "shellfish",
    "prawns": "shellfish",
    "shrimps": "shellfish",
    "crab": "shellfish",
    "crabs": "shellfish",
    "pistachio": "tree_nut",
    "pistachios": "tree_nut",
    "hazelnut": "tree_nut",
    "hazelnuts": "tree_nut",
}


def normalize(values):
    result = set()
    for val in values:
        key = re.sub(r"[ -]+", "_", val.strip().lower())
        if key in ("nuts", "nut"):
            result.update(["tree_nut", "peanut"])
        else:
            result.add(ALIASES.get(key, key))
    if result - ALLERGENS:
        raise ValueError(
            "Unrecognized allergen. Supported: " + ", ".join(sorted(ALLERGENS))
        )
    return sorted(result)


Diet = Literal["veg", "jain", "nonveg", "eggetarian"]


class Schema(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Profile(Schema):
    city: str = "Bengaluru"
    diet: Diet = "veg"
    allergens: list[str] = Field(default_factory=list, max_length=30)
    budget: int = Field(default=500, gt=0, le=100000)
    address: str = Field(default="City centre", min_length=1, max_length=180)
    lat: float | None = Field(None, ge=-90, le=90)
    lng: float | None = Field(None, ge=-180, le=180)

    @field_validator("city")
    @classmethod
    def city_name(cls, v):
        v = {"bangalore": "bengaluru", "new delhi": "delhi"}.get(v.lower(), v.lower())
        if v.title() not in CENTRES:
            raise ValueError("Choose a supported city")
        return v.title()

    @field_validator("allergens")
    @classmethod
    def supported(cls, v):
        return normalize(v)

    @model_validator(mode="after")
    def pair(self):
        if (self.lat is None) != (self.lng is None):
            raise ValueError("Provide both coordinates")
        return self


class Dish(Schema):
    id: str
    restaurant_id: str
    restaurant_name: str
    cuisine: str
    name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    price: int
    prep_minutes: int
    rating: float
    eta_minutes: int


class Restaurant(Schema):
    id: str
    name: str
    city: str
    cuisine: str
    rating: float
    is_open: bool
    open_hours: str
    price_band: int
    eta_minutes: int
    min_price: int
    matches: list[Dish]


class Results(Schema):
    restaurants: list[Restaurant]


class Menu(Schema):
    restaurant_id: str
    name: str
    is_open: bool
    dishes: list[Dish]


def eta(p, r):
    lat, lng = CENTRES[p.city] if p.lat is None else (p.lat, p.lng)
    a, b = map(math.radians, [lat, r["lat"]])
    h = (
        math.sin((a - b) / 2) ** 2
        + math.cos(a) * math.cos(b) * math.sin(math.radians(lng - r["lng"]) / 2) ** 2
    )
    return math.ceil(2 * 6371 * math.asin(math.sqrt(min(1, h))) * 60 / 24)


def fits(d, diet):
    return {
        "nonveg": True,
        "veg": d["veg_type"] == "veg",
        "jain": d["jain_friendly"] and d["veg_type"] == "veg",
        "eggetarian": d["veg_type"] in ("egg", "veg"),
    }[diet]


def check(p, d):
    r = restaurants[d["restaurant_id"]]
    if r["city"] != p.city:
        raise ValueError("Outside your delivery city")
    if not r["is_open"]:
        raise ValueError("Restaurant is closed")
    if not fits(d, p.diet):
        raise ValueError("Conflicts with your diet")
    if set(d["allergens"]).intersection(p.allergens):
        raise ValueError("Conflicts with your allergens")


def project(p, d):
    r = restaurants[d["restaurant_id"]]
    return dict(
        d,
        restaurant_name=r["name"],
        cuisine=r["cuisine"],
        eta_minutes=d["prep_minutes"] + eta(p, r),
    )


def menu(p, restaurant_id):
    r = restaurants.get(restaurant_id)
    if not r or r["city"] != p.city:
        raise ValueError("Restaurant unavailable in your city")
    return dict(
        restaurant_id=r["id"],
        name=r["name"],
        is_open=r["is_open"],
        dishes=[
            project(p, d)
            for d in menus[r["id"]]
            if fits(d, p.diet) and not set(p.allergens).intersection(d["allergens"])
        ],
    )


def search(
    p,
    query="",
    cuisine="",
    veg_only=False,
    max_price=None,
    min_rating=0,
    max_eta=None,
    min_spice=1,
    max_spice=5,
    diet=None,
    exclude_allergens=None,
    restaurant_id=None,
    city=None,
    limit=20,
    max_matches=3,
    dish_only=False,
):
    # A kitchen called Dosa Junction can sell desserts. A dish query should
    # never select those by accident, even when there is no local match.
    term = query.strip().casefold()
    by_id = bool(re.fullmatch(r"d\d{4}", term))
    match_name = re.compile(r"(?<!\w)" + re.escape(term) + r"(?!\w)").search
    dish_only = (
        dish_only
        or by_id
        or (
            bool(term)
            and any(match_name(d["name"].casefold()) for d in dishes.values())
        )
    )
    blocked = set(normalize(exclude_allergens or [])) | set(p.allergens)
    rows = []
    for rid, r in restaurants.items():
        if (
            r["city"] != p.city
            or not r["is_open"]
            or (city and city.lower() != p.city.lower())
        ):
            continue
        if restaurant_id and restaurant_id != rid:
            continue
        if r["rating"] < min_rating or cuisine.lower() not in r["cuisine"].lower():
            continue
        matches = []
        for d in menus[rid]:
            if (
                not fits(d, p.diet)
                or (diet and not fits(d, diet))
                or (veg_only and d["veg_type"] != "veg")
            ):
                continue
            if blocked.intersection(d["allergens"]) or d["price"] > min(
                p.budget, max_price if max_price is not None else p.budget
            ):
                continue
            if not min_spice <= d["spice_level"] <= max_spice:
                continue
            if term:
                if by_id and d["id"].casefold() != term:
                    continue
                if not by_id and not match_name(d["name"].casefold()):
                    if dish_only or not any(
                        term in r[k].casefold() for k in ("name", "cuisine", "id")
                    ):
                        continue
            item = project(p, d)
            if max_eta is None or item["eta_minutes"] <= max_eta:
                matches.append(item)
        if matches:
            matches.sort(key=lambda d: (-d["rating"], d["eta_minutes"], d["price"]))
            rows.append(
                dict(
                    {k: v for k, v in r.items() if k not in ("lat", "lng")},
                    matches=matches[:max_matches],
                    min_price=min(d["price"] for d in matches),
                    eta_minutes=min(d["eta_minutes"] for d in matches),
                )
            )
    return {
        "restaurants": sorted(rows, key=lambda r: (-r["rating"], r["eta_minutes"]))[
            :limit
        ]
    }
