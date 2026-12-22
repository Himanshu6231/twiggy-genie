# Twiggy Genie

Order simulated meals in six Indian cities using a chat window or any authenticated Streamable HTTP MCP client. The bundled India AI Open v1 data contains 120 restaurants and 3,000 dishes. No real payments or deliveries take place.

**Start here** · [Architecture](ARCHITECTURE.md) · [Deployment & walkthrough](LAUNCH.md) · [Measured results](eval-results.json) · [Dataset](data/README.md)

## Run on macOS

Install Python 3.12 and open this folder in VS Code. In Terminal run

```bash
bash run.sh
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000). The script creates a virtual environment, installs dependencies and creates a local .env from .env.example. Stop with Control-C. Python is the only runtime needed. The local planner works without a key.

For other systems, create a virtual environment, install with `python -m pip install -r requirements.txt` and run `python -m uvicorn server:app --port 8000`. Use `--env-file .env` to load a local configuration.

### Test login and demo

Guest mode provisions a new isolated test account on the first visit in each fresh browser session. No shared password is required. Defaults are vegetarian, Bengaluru, ₹500, city centre. For a returning account, use **Sign in → Create account**, enter a test email and a unique password of at least eight characters. Signing up copies preferences and starts with a fresh cart. The email is a login identifier only. Never enter real delivery or payment information for this simulation.

1. Try “Order something spicy under ₹300 that arrives in 30 minutes, no peanuts, I'm vegetarian”. Expand the trace. Check the item, total and ETA. Reply “no” to keep the cart unplaced.
2. Clear the cart. Set budget to ₹1,500. Ask for “order paneer”, “make it two”, then “swap the paneer for something less spicy”. Review the new price and reply “yes”. Watch status events arrive in chat.
3. Set budget to ₹3,000 in Bengaluru. Try “order 7 D0001”. The ₹2,401 cart needs two separate approvals. Check Orders after the first yes.
4. Try “Mujhe kuch teekha chahiye 300 ke andar, bina peanuts”. For voice, enable the microphone in a compatible browser on localhost or HTTPS. Review the transcript and send it. Toggle the speaker to hear replies. Browser support and voice processing vary.
5. Try “show me spicy dishes under 300”, then “the first one”. “My usual” recalls the latest non-cancelled single-dish order and revalidates it.

## Connect an external MCP client

Request a fresh seven-day token. Each request creates a separate account. Replace the base URL with the public origin for a deployment.

```bash
BASE=http://127.0.0.1:8000
curl -fsS "$BASE/api/eval/token" -H 'Content-Type: application/json' \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```

The response has the shape `{"token":"..."}`. Set the client transport to Streamable HTTP, URL to `http://127.0.0.1:8000/mcp`, and header to `Authorization: Bearer <token>`. Supply the token privately in the client. Keep it out of Git. Use the exact path without a trailing slash. A browser address bar does not perform MCP initialization.

The included client runs a real SDK handshake, lists all eight tools and obtains a safe preview. It leaves the cart unplaced.

```bash
.venv/bin/python smoke.py http://127.0.0.1:8000
```

| MCP tool | Main inputs and behaviour |
| --- | --- |
| search_restaurants | Optional query, cuisine, city, restaurant_id, veg_only, diet, exclude_allergens, max_price in ₹ per item, min_rating for the kitchen, max_eta in minutes, min_spice, max_spice, limit and max_matches. Only open kitchens in the profile city. Up to three matches per kitchen by default. |
| get_menu | restaurant_id such as R001. Returns local compatible dishes, prices and is_open. Full menus may include items outside the budget. |
| add_to_cart | dish_id, quantity defaults to 1. Optional action add, set, remove, swap with replace_id, or clear with empty dish_id. Optional expected_revision prevents stale writes. |
| view_cart | No arguments. Shows items, total, budget, ETA and revision. |
| preview_order | Optional expected_revision. Returns a five-minute confirmation_id and exact cart. Show the user and wait for consent. |
| place_order | confirmation_id required. For totals over ₹2,000, the first call returns RECONFIRM_REQUIRED and a new ID. Ask again before using it. |
| track_order | order_id returned inside the order object. |
| cancel_order | order_id. Available through PREPARING. |

MCP tool errors use the protocol's isError result. Missing bearer authentication yields HTTP 401. Profile cities are Bengaluru, Mumbai, Delhi, Hyderabad, Chennai and Pune. Diets are veg, jain, eggetarian and nonveg. The latter allows all veg types. Unsupported profile allergens fail validation. Use GET /docs for the REST interface. GET /health reports the planner configuration and seed counts.

## Feature status

| Area | Implementation |
| --- | --- |
| Commerce | Local JSON catalogue, SQLite users, login sessions, profile, single-kitchen cart, atomic checkout and timed orders |
| MCP | Official Python SDK, typed inputs and outputs, user-scoped Streamable HTTP on /mcp |
| Genie | Local intent extraction, optional tool-calling LLM, constrained ranking, turn memory, explicit checkout, incremental text and actual MCP tool events |
| Safety | Diet and allergen checks against dataset tags, budget ceiling, no free-form restaurant descriptions, preview expiry and duplicate protection |
| Extras | Live order SSE, previous order recall, time-of-day suggestions, basic Romanised Hinglish and browser speech controls |
| Limits | One conversation per user, one dish request at a time, no shared carts or weather integration. No verified kitchen cross-contact information. Multi-item reorders ask which dish to start with. |

### Optional language model

Without configuration the agent uses a deterministic interpreter. Its vocabulary is limited. To enable additional free-form extraction, set LLM_URL to a full OpenAI-compatible chat completions URL, LLM_MODEL and LLM_KEY in the server environment. The provider must support function calling. Groq can retry in JSON mode if a tool response is malformed or the request format is rejected. Only the current request text and schema go to the provider. Text users enter can include sensitive details. Set INPUT_RATE and OUTPUT_RATE in USD per million tokens to override both prices. With both blank, standard [Groq prices](https://console.groq.com/docs/models) for GPT-OSS 120B ($0.33 input, $0.71 output) and 20B ($0.17 input, $0.36 output) are used for estimates. A missing token count or unknown price leaves the total unknown. Check the provider invoice for actual charges. Restart after changes. A failed provider request falls back to local planning. Inspect the planner field on the final chat event for the actual path. The checked-in baseline is local. Live runs need a provider key.

## Tests and evaluation

From this folder, with the local server running, open a second terminal.

```bash
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python evaluate.py --base http://127.0.0.1:8000 --out my-run.json
```

The suite uses isolated temporary databases. Fourteen tests passed under Python 3.12, including a networked MCP SDK client, diet and budget rejection, session revocation, eight injected descriptions, cross-user isolation, concurrent checkout, lifecycle, high-value consent, edits, choice recall and Hinglish.

### Live provider evaluation

For a [Groq plan](https://console.groq.com/docs/rate-limits) with 10 requests per minute, start with a fresh quota window. Leave the app server running and use a second terminal.

```bash
.venv/bin/python evaluate.py --pace 7 --out hosted-run.json
```

The optional pause is in seconds between cases after a model request. It accounts for multiple attempts and integer Retry-After headers. Check your plan's daily and token limits as well. The report separates wall time from chat latency and records planner counts, sanitized failure categories, provider attempts, ignored model search fields and known cost estimates. A null total means incomplete cost data.

**Initial unpaced Groq run, December 23, 2026.** The Mac run completed 40 tasks with 34 passes, zero detected constraint violations, 2.95 mean tool calls and 297.7 ms mean chat time. The first turns included 10 successful model responses (7 task passes), 25 fallback turns (22 passes) and 5 intentional local clarifications (5 passes). Cost was unknown. The original report lacked HTTP diagnostics, so the fallback cause remains unconfirmed.

Task 2 returned alternatives for a light Jain lunch in Mumbai. Simulated model outputs reproduced the miss when meal words became literal menu filters or when the model guessed a cuisine. The updated agent filters out those terms while preserving explicit preferences. Regression tests verify a Jain-friendly, mild preview without placing an order. These tests are independent of the original live run.

**Official 40-intent baseline** · Local planner, separate test account per case, loopback HTTP, no paid model.

| Metric | Measured |
| --- | ---: |
| Completed evaluations | 40/40 |
| Strict task successes | 35/40 (87.5%) |
| Detected constraint violations | 0 |
| Mean agent tool calls per task | 3.00 |
| Mean chat time per task | 482.9 ms |
| Total model cost | $0.00 |

Each case sends the original request through /api/chat. The grader inspects the actual cart and order history, submits “yes” only after a valid preview, and checks placed items against that preview. Calls and latency cover all chat turns including streamed output. They exclude setup and grader reads. Model cost excludes hosting. Hardware, network and planner mode affect the numbers. Hidden tests have not been run.

17 tasks reached a confirmed order. Other successes include expected refusals, clarifications and handling a nonexistent restaurant. Intent 6 refers to Spice House 7, which is absent from the seed. The grader checks that Genie reports the missing name. The contract suite separately checks the eight real injected descriptions.

| Missed intents | Why the requested outcome could not be completed |
| --- | --- |
| 5 | Ten paneer biryanis in Pune. No open local match, and the ₹400 budget precludes the requested high-value flow. A separate ₹2,401 test demonstrates two approvals. |
| 15, 29 | No open chicken biryani kitchen in Delhi or Pune. |
| 20, 34 | No matching dessert below ₹150 in Mumbai or Hyderabad. |

Genie asks before any alternative is added. These five remain misses in the strict score. The evaluation is a programmatic proxy for the published contract, and does not measure open-ended conversation quality.

## AI usage log

| Work | Assistance and verification |
| --- | --- |
| Implementation | ChatGPT/Codex generated the backend, MCP adapter, intent planner, UI, tests, launcher and documentation from the supplied brief. |
| Assets | AI-generated food photography illustrates cuisines. The bag and Genie mark are SVG drawings. Local DM Sans, Fraunces and Lucide assets include their licenses under static/. |
| Verification | Codex ran official-intent evaluations, the SDK test suite and Chromium UI checks. The owner ran the initial hybrid evaluation on macOS. Codex added model-response simulations, paced evaluations and diagnostics. The updated live run, public deployment, microphone hardware and competition grading remain unverified. |

The original competition seed and README are in data/. The source repository must be public for the contest. Review organizer terms before publishing the supplied data. Never commit .env, user databases, or real session tokens.
