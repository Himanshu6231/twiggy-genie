"""Extract preferences only. No tool or model can turn prose into checkout consent."""

import json
import os
import re

import httpx
from pydantic import Field

from catalog import ALIASES, ALLERGENS, Diet, Schema, dishes, normalize, restaurants

NAMES = sorted(
    {d["name"].split(" (")[0].lower() for d in dishes.values()}
    | {
        "chicken biryani",
        "veg biryani",
        "biryani",
        "paneer",
        "dosa",
        "prawn",
        "chicken",
        "fried rice",
        "noodles",
        "salad",
        "idli",
        "thali",
        "brownie",
        "rice",
        "chaat",
        "mutton",
        "fish",
        "egg",
        "khichdi",
        "sambar",
        "paratha",
        "chole",
        "manchurian",
        "dal",
        "vada",
        "roll",
        "puri",
        "crab",
    },
    key=lambda n: (-len(n), n),
)
CUISINES = {r["cuisine"].lower() for r in restaurants.values()}
NUMBERS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "ten": 10,
    "ek": 1,
    "do": 2,
    "teen": 3,
    "char": 4,
    "chaar": 4,
    "saat": 7,
    "seven": 7,
    "eight": 8,
    "nine": 9,
}


def number(s):
    return int(s) if s.isdigit() else NUMBERS.get(s, 1)


ALLERGY_TERM = (
    r"\b(?:"
    + "|".join(
        sorted(ALLERGENS | set(ALIASES) | {"nuts", "nut"}, key=lambda x: (-len(x), x))
    ).replace("_", "[ _-]")
    + r")\b"
)
# An exclusion can introduce a list or follow its last item. Use the
# same separators when checking whether an explicit allergy is verifiable.
LIST_JOIN = re.compile(
    r"\s*(?:,\s*(?:(?:and|or|aur|ya)\b)?|[&/]|(?:and|or|aur|ya)\b)\s*(?:to\s+)?"
)
QUALIFIERS = r"(?:(?:any|all|even|traces of|the)\s+)*"
EXCLUSION = (
    r"\b(?:without|no|avoid|allergic to|allergy to|bina|exclude|skip|free of|"
    r"can(?:not|['’]t) (?:eat|have|tolerate)|intolerant to|allergies|"
    r"allerg(?:y|ies)\s*[:=]|don['’]t (?:eat|add|include)|do not (?:eat|add|include))"
    r"\s+" + QUALIFIERS + "$"
)


def remove_exclusions(text):
    """Mask excluded terms without changing offsets or hiding dish names elsewhere."""
    groups = []
    for term in re.finditer(ALLERGY_TERM, text):
        if not groups or not LIST_JOIN.fullmatch(
            text[groups[-1][-1].end() : term.start()]
        ):
            groups.append([])
        groups[-1].append(term)
    avoid = []
    masked = list(text)
    for group in groups:
        if re.search(EXCLUSION, text[: group[0].start()]) or re.match(
            r"[- ]?(?:free|allerg(?:y|ies)|intoleran(?:t|ce)|nahi|nahin|mat|ke bina|se allergy|(?:are |is )?unsafe for me)\b",
            text[group[-1].end() :],
        ):
            for term in group:
                avoid.append(term[0])
                masked[term.start() : term.end()] = " " * len(term[0])
    return "".join(masked), normalize(avoid)


def unverified_restriction(text, exclusions):
    if re.search(
        r"\b(vegan|sesame|mustard|celery|lupin|sulphites?|sulfites?|"
        r"shellfish-free kitchen|cross[- ](?:contact|contamination))\b",
        text,
    ):
        return True
    # Do not silently discard an allergy that has no field in the seed.
    if re.search(r"\ballerg(?:ic|y|ies)\b", text) and not exclusions:
        return True
    for m in re.finditer(
        r"\b(?:allergic to|allergy to|allerg(?:y|ies)\s*[:=]|"
        r"intolerant to|can(?:not|['’]t) (?:eat|have|tolerate))\s*",
        text,
    ):
        rest = re.sub(QUALIFIERS, "", text[m.end() :].strip(), count=1)
        if not re.match(ALLERGY_TERM, rest):
            return True
        while match := re.match(ALLERGY_TERM, rest):
            rest = rest[match.end() :]
            join = LIST_JOIN.match(rest)
            if not join:
                break
            rest = rest[join.end() :]
            if re.match(
                r"(?:please|order|show|find|get|no|under|within|i|can|suggest|avoid|add|veg|vegetarian|jain|budget|in|within|deliver|but)\b",
                rest,
            ):
                break
            if not re.match(ALLERGY_TERM, rest):
                return True
    return False


def parse(text):
    text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text)
    text = (
        text.replace("biryanis", "biryani")
        .replace("dosas", "dosa")
        .replace("idlis", "idli")
        .replace("vadas", "vada")
        .replace("parathas", "paratha")
        .replace("rolls", "roll")
        .replace("thalis", "thali")
        .replace("brownies", "brownie")
        .replace("desserts", "dessert")
        .replace("veggie", "veg")
        .replace("tikka masala", "butter masala")
    )
    text, avoid = remove_exclusions(text)
    # Treat a negative meat preference conservatively. Remove the prohibited
    # food word from the query so "rice without chicken" cannot select it.
    meat_free = r"\b(?:no|without|avoid|don['’]t eat|do not eat)\s+(?:any\s+)?(?:chicken|mutton|beef|pork|fish|meat|non[ -]?veg(?:etarian)?)\b"
    vegetarian = bool(re.search(meat_free, text))
    text = re.sub(meat_free, " ", text)
    filters = {"exclude_allergens": avoid}
    if re.search(r"\bjain\b", text):
        filters["diet"] = "jain"
    elif vegetarian or re.search(r"\bmeat[- ]free\b", text):
        filters["diet"] = "veg"
    elif "eggetarian" in text:
        filters["diet"] = "eggetarian"
    elif re.search(r"(?<!non )(?<!non-)\b(veg|vegetarian|shakahari)\b", text):
        filters["diet"] = "veg"
    if re.search(
        r"\b(mild|light|halka|kam teekha|not spicy|less spicy|low spice)\b", text
    ):
        filters["max_spice"] = 2
    elif re.search(r"\b(spicy|hot|teekha|teekhi|tikha|teekhe)\b", text):
        filters["min_spice"] = 4
    times = list(
        re.finditer(
            r"\b(?:(under|less than|below)\s+)?(\d+)\s*(?:minutes?|mins?)\b", text
        )
    )
    if times:
        filters["max_eta"] = max(0, min(int(m[2]) - int(bool(m[1])) for m in times))
        for m in reversed(times):
            text = text[: m.start()] + " " + text[m.end() :]
    # Parse currency before portions. Keep the tightest explicit ceiling.
    money = re.compile(
        r"(?:(?P<op>\b(?:under|below|less than|within|up ?to|at most|"
        r"(?:no|not) more than|(?:do not|don['’]t|never) (?:spend more than|exceed)|"
        r"budget(?:\s+(?:of|is))?|maximum|max|limit(?: is)?))"
        r"\s*[:=]?\s*(?:₹|rs\.?|inr)?\s*|(?:₹|\brs\.?|\binr)\s*)"
        r"(?P<amount>\d+)(?!\d)(?:\s*(?:rupees|rs|rupaye))?"
        r"(?:\s*(?P<suffix>ke andar|se kam))?"
        r"|\b(?P<bare>\d+)\s*(?:(?:rupees|rs|rupaye)\s*)?(?P<hindi>ke andar|se kam)"
        r"|\b(?P<rupees>\d+)\s*(?:rupees|rs|rupaye|inr|max(?:imum)?)\b"
    )
    ceilings = []
    for m in reversed(list(money.finditer(text))):
        amount = int(m["amount"] or m["bare"] or m["rupees"])
        strict = m["op"] in ("under", "below", "less than") or "se kam" in m[0]
        ceilings.append(amount - int(strict))
        text = text[: m.start()] + " " + text[m.end() :]
    price = min(ceilings, default=None)
    if m := re.search(
        r"(?:rated?|rating|stars?)\s*(?:above|over|at least)?\s*([1-5](?:\.\d)?)", text
    ):
        filters["min_rating"] = float(m[1])
    restaurant = re.search(r"\bfrom\s+([a-z ]+?\s+\d+)\b", text)
    if restaurant:
        filters["restaurant_id"] = next(
            (
                r["id"]
                for r in restaurants.values()
                if r["name"].lower() == restaurant[1]
            ),
            "unknown",
        )
        text = text.replace(restaurant[0], "")
    elif m := re.search(r"\br\d{3}\b", text):
        filters["restaurant_id"] = m[0].upper()
    for key in [
        *sorted(CUISINES - {"biryani", "desserts"}),
        "dessert",
        "sweet",
        "meetha",
        "mithai",
    ]:
        if re.search(r"\b" + re.escape(key) + r"\b", text):
            filters["cuisine"] = (
                "Desserts" if key in ("dessert", "sweet", "meetha", "mithai") else key
            )
            break
    query = next(
        (name for name in NAMES if re.search(r"\b" + re.escape(name) + r"\b", text)), ""
    )
    if query == "veg biryani":
        query = "veg dum biryani"
    if query:
        filters["query"] = query
    if not restaurant:
        named = next(
            (
                r
                for r in restaurants.values()
                if re.search(r"\b" + re.escape(r["name"].lower()) + r"\b", text)
            ),
            None,
        )
        if named:
            filters["restaurant_id"] = named["id"]
            if (
                query
                and query in named["name"].lower()
                and query not in text.replace(named["name"].lower(), "")
            ):
                filters.pop("query", None)
    if m := re.search(r"\bd\d{4}\b", text):
        filters["query"] = m[0].upper()
    # English "do you have" and "do not" are not a Hindi portion count.
    text = re.sub(r"\bdo (?=you|we|i|not|they|have)\b", "", text)
    amount = re.search(
        r"(?:^|\b(?:order|add|for|get|me|want|need|like|chahiye|mujhe|it|to|quantity|send|pack|please|bring)\s+)"
        r"(\d+|" + "|".join(NUMBERS) + r")\b(?!\s*(?:min|star|rs|rupee))",
        text,
    )
    if not amount and query:
        amount = re.search(
            r"\b(\d+|"
            + "|".join(NUMBERS)
            + r")\s+(?:veg |spicy |mild )?"
            + re.escape(query.lower())
            + r"\b",
            text,
        )
    return filters, price, number(amount[1]) if amount else 1


class Preferences(Schema):
    query: str = Field("", max_length=60)
    cuisine: str = Field("", max_length=32)
    diet: Diet | None = None
    max_eta: int | None = Field(None, ge=1, le=180)
    max_total: int | None = Field(None, ge=1, le=100000)
    quantity: int = Field(1, ge=1, le=50)
    exclude_allergens: list[str] = Field(default_factory=list)
    min_spice: int | None = Field(None, ge=1, le=5)
    max_spice: int | None = Field(None, ge=1, le=5)


GROQ_CHAT = "https://api.groq.com/openai/v1/chat/completions"
SYSTEM = (
    "Extract only explicit meal preferences from English or Hinglish. "
    "Leave out unspecified fields. Use query for dish names only. "
    "Use veg, jain, eggetarian or nonveg for diet. Use numbers for "
    "rupees, quantities, minutes and spice (1 to 5). Never approve orders. "
    "A meal period, diet or adjective alone is never a dish name. "
    "Only include a cuisine explicitly named by the user. "
    "If unclear return an empty object."
)


def _parameters():
    # Present optional fields without Pydantic defaults or null unions.
    properties = {}
    for name, entry in Preferences.model_json_schema()["properties"].items():
        spec = entry.get("anyOf", [entry])[0]
        properties[name] = {
            k: v for k, v in spec.items() if k not in ("title", "default")
        }
    return {"type": "object", "properties": properties, "additionalProperties": False}


def _payload(text, model, json_mode, groq):
    params = _parameters()
    body = {"model": model}
    instruction = SYSTEM
    if groq and model.startswith("openai/gpt-oss-"):
        body["reasoning_effort"] = "low"
    if json_mode:
        body["response_format"] = {"type": "json_object"}
        instruction += (
            " Return a single JSON object following this schema: " + json.dumps(params)
        )
    else:
        body["tools"] = [
            {
                "type": "function",
                "function": {
                    "name": "find_food",
                    "description": "Extract food preferences. Omit unknown fields.",
                    "parameters": params,
                },
            }
        ]
        body["tool_choice"] = (
            "required"
            if groq
            else {"type": "function", "function": {"name": "find_food"}}
        )
    body["messages"] = [
        {"role": "system", "content": instruction},
        {"role": "user", "content": text},
    ]
    return body


def _extract(data, json_mode):
    message = data["choices"][0]["message"]
    if json_mode:
        raw = message["content"]
    else:
        calls = message["tool_calls"]
        if len(calls) != 1 or calls[0]["function"]["name"] != "find_food":
            raise ValueError("Unexpected tool")
        raw = calls[0]["function"]["arguments"]
    obj = json.loads(raw) if isinstance(raw, str) else raw
    if not isinstance(obj, dict):
        raise ValueError("Unexpected format")
    obj = {k: v for k, v in obj.items() if v is not None}
    if isinstance(obj.get("diet"), str):
        obj["diet"] = {"vegetarian": "veg", "non-veg": "nonveg"}.get(
            obj["diet"].lower(), obj["diet"].lower()
        )
    plan = Preferences.model_validate(obj).model_dump(
        exclude_defaults=True, exclude_none=True
    )
    if "exclude_allergens" in plan:
        plan["exclude_allergens"] = normalize(plan["exclude_allergens"])
    return plan


# USD per million tokens. Estimates at Groq's standard published prices,
# not an invoice. Override both rates together for other pricing arrangements.
GROQ_RATES = {
    "openai/gpt-oss-120b": (0.33, 0.71),
    "openai/gpt-oss-20b": (0.17, 0.36),
}


def _cost(data, model, groq):
    # Billing configuration must never turn a good model response into a failure.
    try:
        usage = data["usage"]
        rates = (os.getenv("INPUT_RATE"), os.getenv("OUTPUT_RATE"))
        if not any(rates) and groq:
            rates = GROQ_RATES.get(model, (None, None))
        value = (
            int(usage["prompt_tokens"]) * float(rates[0])
            + int(usage["completion_tokens"]) * float(rates[1])
        ) / 1e6
        return value if 0 <= value < float("inf") else None
    except (KeyError, ValueError, TypeError, OverflowError):
        return None


def _status(response):
    code = response.status_code
    reason = {
        400: "request_rejected",
        401: "authentication_failed",
        403: "permission_denied",
        404: "endpoint_or_model_missing",
        413: "request_too_large",
        422: "invalid_request",
        429: "rate_limited",
    }.get(code, "provider_error")
    # Only expose known error labels, never credentials, headers or response text.
    try:
        label = response.json()["error"]["code"]
        if label in (
            "model_not_found",
            "model_decommissioned",
            "tool_use_failed",
            "invalid_api_key",
            "rate_limit_exceeded",
            "json_validate_failed",
        ):
            reason = label
    except (ValueError, KeyError, TypeError):
        pass
    return f"HTTP_{code}_{reason}"


async def model_plan(text, metrics):
    settings = {
        k: os.getenv(k, "").strip() for k in ("LLM_URL", "LLM_KEY", "LLM_MODEL")
    }
    missing = [k for k, v in settings.items() if not v]
    if missing:
        metrics.update(planner="local", diagnostic="missing_" + "_".join(missing))
        return {}
    url, key, model = (
        settings["LLM_URL"].rstrip("/"),
        settings["LLM_KEY"],
        settings["LLM_MODEL"],
    )
    if url == "https://api.groq.com/openai/v1":
        url = GROQ_CHAT
    groq = url == GROQ_CHAT
    metrics.update(planner="fallback", cost_usd=None, provider_attempts=0)
    if key.lower().startswith("bearer "):
        metrics["diagnostic"] = "remove_Bearer_prefix_from_LLM_KEY"
        return {}
    if key.startswith("gsk_") and not groq:
        metrics["diagnostic"] = "check_Groq_LLM_URL"
        return {}
    attempts = []
    costs = []
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(15, connect=5), trust_env=False
        ) as client:
            for json_mode in [False, True] if groq else [False]:
                mode = "json" if json_mode else "tool"
                metrics["provider_attempts"] += 1
                response = await client.post(
                    url,
                    headers={"Authorization": "Bearer " + key},
                    json=_payload(text, model, json_mode, groq),
                )
                if not response.is_success:
                    if response.status_code == 429:
                        retry = response.headers.get("retry-after", "").strip()
                        if retry.isascii() and retry.isdigit() and len(retry) <= 8:
                            metrics["retry_after_seconds"] = int(retry)
                    reason = _status(response)
                    attempts.append(mode + "_" + reason)
                    if (
                        response.status_code in (400, 422)
                        and "model_" not in reason
                        and "api_key" not in reason
                    ):
                        continue
                    break
                try:
                    data = response.json()
                    costs.append(_cost(data, model, groq))
                    plan = _extract(data, json_mode)
                except (ValueError, TypeError, IndexError, KeyError, AttributeError):
                    attempts.append(mode + "_invalid_output")
                    continue
                metrics.update(planner="hybrid", response_mode=mode)
                attempts.append(mode + "_ok")
                metrics["diagnostic"] = " -> ".join(attempts)
                if None not in costs and len(costs) == len(attempts):
                    metrics["cost_usd"] = sum(costs)
                return plan
    except httpx.TimeoutException:
        attempts.append("timeout")
    except httpx.ConnectError as exc:
        attempts.append(
            "certificate_error"
            if "CERTIFICATE_VERIFY_FAILED" in str(exc)
            else "connection_failed"
        )
    except (httpx.InvalidURL, httpx.UnsupportedProtocol):
        attempts.append("invalid_LLM_URL")
    except (httpx.HTTPError, ValueError, TypeError) as exc:
        attempts.append(type(exc).__name__)
    metrics["diagnostic"] = " -> ".join(attempts)
    return {}


if __name__ == "__main__":
    import asyncio
    from pathlib import Path
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).with_name(".env"))
    info = {}
    result = asyncio.run(
        model_plan("Suggest spicy vegetarian food under 300 rupees", info)
    )
    print("Planner:", info["planner"])
    print("Diagnostic:", info["diagnostic"])
    if info["planner"] == "hybrid":
        print("Recognized fields:", ", ".join(sorted(result)) or "none")
