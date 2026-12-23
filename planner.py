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


def parse(text):
    text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text)
    text = (
        text.replace("biryanis", "biryani")
        .replace("dosas", "dosa")
        .replace("desserts", "dessert")
        .replace("veggie", "veg")
        .replace("tikka masala", "butter masala")
    )
    words = "|".join(
        sorted(ALLERGENS | set(ALIASES) | {"nuts", "nut"}, key=len, reverse=True)
    ).replace("_", "[ _-]")
    avoid = []
    original = text
    last_avoid = None
    for m in re.finditer(r"\b(" + words + r")\b", original):
        continuation = last_avoid is not None and re.fullmatch(
            r"\s*(?:,|/|&|and|or|aur|ya|,\s*and|,\s*or)\s*",
            original[last_avoid:m.start()],
        )
        if continuation or re.search(
            r"\b(?:without|no|avoid|allergic to|allergy to|bina|exclude|skip|free of)"
            r"\s+(?:any\s+)?$",
            original[: m.start()],
        ) or re.match(
            r"[- ]?(?:free|allerg(?:y|ies)|nahi|nahin|mat|ke bina|se allergy)\b",
            original[m.end() :],
        ):
            avoid.append(m[0])
            last_avoid = m.end()
            text = text[: m.start()] + " " * len(m[0]) + text[m.end() :]
    filters = {"exclude_allergens": normalize(avoid)}
    if re.search(r"\bjain\b", text):
        filters["diet"] = "jain"
    elif "eggetarian" in text:
        filters["diet"] = "eggetarian"
    elif re.search(r"(?<!non )(?<!non-)\b(veg|vegetarian|shakahari)\b", text):
        filters["diet"] = "veg"
    if re.search(r"\b(mild|light|halka|kam teekha|not spicy|less spicy|low spice)\b", text):
        filters["max_spice"] = 2
    elif re.search(r"\b(spicy|hot|teekha|teekhi|tikha|teekhe)\b", text):
        filters["min_spice"] = 4
    m = re.search(r"(\d+)\s*(?:min|minute|mins)", text)
    if m:
        filters["max_eta"] = int(m[1])
    m = re.search(
        r"(under|below|less than|within|up to|upto|budget(?: of)?|maximum|max|₹|rs\.?)\s*(?:₹|rs\.?)?\s*(\d+)(?!\d|\s*min)",
        text,
    )
    price = None
    if m:
        price = int(m[2]) - int(m[1] in ("under", "below", "less than"))
    elif m := re.search(r"(\d+)\s*(?:(?:rupees|rs|rupaye)\s*)?(ke andar|se kam)", text):
        price = int(m[1]) - int(m[2] == "se kam")
    elif m := re.search(r"(\d+)\s*(?:rupees|rs|rupaye)\b", text):
        price = int(m[1]) - int("kam" in m[0])
    if m:
        text = text[: m.start()] + " " + text[m.end() :]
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
        if key in text:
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
    if m := re.search(r"\bd\d{4}\b", text):
        filters["query"] = m[0].upper()
    amount = re.search(
        r"(?:^|\b(?:order|add|for|get|me|chahiye|mujhe|it|to|quantity|send|pack)\s+)"
        r"(\d+|" + "|".join(NUMBERS) + r")\b(?!\s*(?:min|star|rs|rupee))", text,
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
        instruction += " Return a single JSON object following this schema: " + json.dumps(params)
    else:
        body["tools"] = [{
            "type": "function",
            "function": {
                "name": "find_food",
                "description": "Extract food preferences. Omit unknown fields.",
                "parameters": params,
            },
        }]
        body["tool_choice"] = "required" if groq else {
            "type": "function", "function": {"name": "find_food"}
        }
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
        400: "request_rejected", 401: "authentication_failed",
        403: "permission_denied", 404: "endpoint_or_model_missing",
        413: "request_too_large", 422: "invalid_request", 429: "rate_limited",
    }.get(code, "provider_error")
    # Only expose known error labels, never credentials, headers or response text.
    try:
        label = response.json()["error"]["code"]
        if label in ("model_not_found", "model_decommissioned", "tool_use_failed",
                     "invalid_api_key", "rate_limit_exceeded", "json_validate_failed"):
            reason = label
    except (ValueError, KeyError, TypeError):
        pass
    return f"HTTP_{code}_{reason}"


async def model_plan(text, metrics):
    settings = {k: os.getenv(k, "").strip() for k in ("LLM_URL", "LLM_KEY", "LLM_MODEL")}
    missing = [k for k, v in settings.items() if not v]
    if missing:
        metrics.update(planner="local", diagnostic="missing_" + "_".join(missing))
        return {}
    url, key, model = settings["LLM_URL"].rstrip("/"), settings["LLM_KEY"], settings["LLM_MODEL"]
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
        async with httpx.AsyncClient(timeout=httpx.Timeout(15, connect=5), trust_env=False) as client:
            for json_mode in ([False, True] if groq else [False]):
                mode = "json" if json_mode else "tool"
                metrics["provider_attempts"] += 1
                response = await client.post(
                    url, headers={"Authorization": "Bearer " + key},
                    json=_payload(text, model, json_mode, groq)
                )
                if not response.is_success:
                    if response.status_code == 429:
                        retry = response.headers.get("retry-after", "").strip()
                        if retry.isascii() and retry.isdigit() and len(retry) <= 8:
                            metrics["retry_after_seconds"] = int(retry)
                    reason = _status(response)
                    attempts.append(mode + "_" + reason)
                    if (response.status_code in (400, 422) and
                            "model_" not in reason and "api_key" not in reason):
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
        attempts.append("certificate_error" if "CERTIFICATE_VERIFY_FAILED" in str(exc) else "connection_failed")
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
    result = asyncio.run(model_plan("Suggest spicy vegetarian food under 300 rupees", info))
    print("Planner:", info["planner"])
    print("Diagnostic:", info["diagnostic"])
    if info["planner"] == "hybrid":
        print("Recognized fields:", ", ".join(sorted(result)) or "none")
