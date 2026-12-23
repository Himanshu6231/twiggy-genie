# Twiggy Genie

**[Try Genie](https://twiggy-genie-production-34f7d34f.up.railway.app) · [Service health](https://twiggy-genie-production-34f7d34f.up.railway.app/health) · [API explorer](https://twiggy-genie-production-34f7d34f.up.railway.app/docs) · [MCP setup](#connect-an-external-mcp-client)**

Ask for a meal in English or Hinglish. Genie searches 3,000 dishes from 120 restaurants across six Indian cities. It shows a cart with price, allergens and ETA, then waits for approval. All orders are simulated.

### A one-minute demo

Open the [live app](https://twiggy-genie-production-34f7d34f.up.railway.app) in a private window. You can use the default Bengaluru guest account without registering.

1. Send **Order something spicy under ₹300 in 30 minutes, vegetarian and no peanuts**.
2. Expand the tool trace. Check the dish, listed allergens, ETA and total in the preview.
3. Reply **no** to keep the cart without ordering, or **yes** to place a simulated order and follow its progress.

The browser and external clients use the same eight MCP tools. For the high-value checkout, voice and memory demos, see [Test login and demo](#test-login-and-demo).

[Architecture](ARCHITECTURE.md) · [Deployment and walkthrough](LAUNCH.md) · [Evaluation](#tests-and-evaluation) · [Dataset](data/README.md) · [AI usage](#ai-usage-log)

## Run on macOS

Install Python 3.12. From the repository root in VS Code, run

```bash
bash run.sh
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000). The script creates a virtual environment, installs dependencies and creates a local `.env` from [`.env.example`](.env.example). Stop with Control-C. Python is the only runtime needed. The local planner works without a key.

For other systems, create a virtual environment, install with `python -m pip install -r requirements.txt` and run `python -m uvicorn server:app --port 8000`. Use `--env-file .env` to load a local configuration.

### Test login and demo

Guest mode provisions a new isolated test account on the first visit in each fresh browser session. No shared password is required. Defaults are vegetarian, Bengaluru, ₹500, city centre. For a returning account, use **Sign in → Create account**, enter a test email and a unique password of at least eight characters. Signing up copies preferences and starts with a fresh cart. The email is a login identifier only. Never enter real delivery or payment information for this simulation.

1. Try “Order something spicy under ₹300 that arrives in 30 minutes, no peanuts, I'm vegetarian”. Expand the trace. Check the item, total and ETA. Reply “no” to keep the cart unplaced.
2. Clear the cart. Set budget to ₹1,500. Ask for “order paneer”, “make it two”, then “swap the paneer for something less spicy”. Review the new price and reply “yes”. Watch status events arrive in chat.
3. Set budget to ₹3,000 in Bengaluru. Try “order 7 D0001”. The ₹2,401 cart needs two separate approvals. Check Orders after the first yes.
4. Try “Mujhe kuch teekha chahiye 300 ke andar, bina peanuts”. For voice, enable the microphone in a compatible browser on localhost or HTTPS. Review the transcript and send it. Toggle the speaker to hear replies. Browser support and voice processing vary.
5. Start a new chat and try “Mujhe do dosa dikhao 700 ke andar” with a ₹700 budget, then “pehla wala”. Check both portions in the preview. In English, try “show me spicy dishes under 300”, then “the first one”. “My usual” rechecks the most recent non-cancelled order against current preferences and offers a new preview for up to four lines in an empty cart.

### One kitchen, two dishes

1. Use a fresh Bengaluru vegetarian profile with a ₹1,000 budget and no allergen exclusions. Ask **Order two dosas and one idli under ₹900**. The local test found two dosas at ₹272 each and one idli at ₹272. Check that the ₹816 preview has three portions and a single restaurant.
2. Say **make it two**. Genie asks which dish to change. Try **remove dosa** to keep just the idli. Decline the preview.
3. Use **New chat**, then ask **Mujhe do dosa aur ek idli 600 ke andar**. The combined request cannot fit ₹600. The cart should stay empty.

Use explicit dish names or IDs with quantities. Join dishes with “and” or “aur”. A choice like “dosa or idli” needs clarification. The parser supports common patterns and may miss unfamiliar names or phrasing. Review all items and listed allergens before confirming.

### Try a group order in two browsers

1. In a fresh Bengaluru guest session, type **Order D0010**. This is ₹228 lemon rice with a listed peanut allergen. Use simulated profiles only.
2. Select **Start a group order** in the cart and copy the link. Share privately. Anyone with it can add dishes from that kitchen for up to 15 minutes.
3. Open the link in a separate incognito session. Check **Edit preferences** before adding. Choose **Rava Upma (Regular)** at ₹228. The guest keeps a separate cart.
4. Return to the host window. The cart refreshes within a few seconds. Check the ₹456 total, then select **Review cart**. This closes the invitation. Select **No thanks** to finish without an order.

Each contribution must fit the host’s remaining budget and both profiles’ diet and allergen settings. The guest budget applies per addition. Filters apply to the new dish only. Guests cannot see the full cart, so the host should check the final list with everyone before sharing food. A guest can add one portion per tap. Only the host can remove dishes, preview or approve the order. Totals above ₹2,000 require two approvals. If someone else adds first, refresh the menu and choose again.

## Connect an external MCP client

Request a fresh seven-day token. Each request creates a separate account. For a local test, change `BASE` to `http://127.0.0.1:8000`. Use the same host for the token and MCP session.

```bash
BASE=https://twiggy-genie-production-34f7d34f.up.railway.app
curl -fsS "$BASE/api/eval/token" -H 'Content-Type: application/json' \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```

The response has the shape `{"token":"..."}`. Set the client transport to Streamable HTTP, URL to `https://twiggy-genie-production-34f7d34f.up.railway.app/mcp` (locally `http://127.0.0.1:8000/mcp`), and header to `Authorization: Bearer <token>`. Supply the token privately in the client. Keep it out of Git. Use the exact path without a trailing slash. A browser address bar does not perform MCP initialization.

The included client runs a real SDK handshake, lists all eight tools and obtains a safe preview. It leaves the cart unplaced.

```bash
.venv/bin/python smoke.py "$BASE"
```

| MCP tool | Main inputs and behaviour |
| --- | --- |
| search_restaurants | Optional query, dish_only, cuisine, city, restaurant_id, veg_only, diet, exclude_allergens, max_price in ₹ per item, min_rating for the kitchen, max_eta in minutes, min_spice, max_spice, limit and max_matches. Only open kitchens in the profile city. Up to three matches per kitchen by default. Use dish_only for dish names or IDs to avoid matches on restaurant names. |
| get_menu | restaurant_id such as R001. Returns local compatible dishes, prices and is_open. Full menus may include items outside the budget. |
| add_to_cart | dish_id, quantity defaults to 1. Optional action add, set, remove, swap with replace_id, or clear with empty dish_id. Optional expected_revision prevents stale writes. With add, pass up to three more lines, e.g. `"additional_items":[{"dish_id":"D0005","quantity":1}]`. One invalid item rejects the whole edit. |
| view_cart | No arguments. Shows items, total, budget, ETA and revision. |
| preview_order | Optional expected_revision. Returns a five-minute confirmation_id and exact cart. Show the user and wait for consent. |
| place_order | confirmation_id required. For totals over ₹2,000, the first call returns RECONFIRM_REQUIRED and a new ID. Ask again before using it. |
| track_order | order_id returned inside the order object. |
| cancel_order | order_id. Available through PREPARING. |

MCP tool errors use the protocol's isError result. Missing bearer authentication yields HTTP 401. Profile cities are Bengaluru, Mumbai, Delhi, Hyderabad, Chennai and Pune. Diets are veg, jain, eggetarian and nonveg. The latter allows all veg types. Unsupported profile allergens fail validation. Use GET /docs for the REST interface. GET /health reports the planner configuration and seed counts.

### Production checks

Railway serves the UI, FastAPI endpoints and MCP from one Docker service. See [deployment settings](LAUNCH.md#railway-deployment) for storage and runtime configuration.

Public checks on 23 December 2026 used fresh guest sessions and stopped before placement.

| Revision | What passed |
| --- | --- |
| [96617de](https://github.com/Himanshu6231/twiggy-genie/commit/96617de99951570a6dd5e8ada75c38c39804d571) | The SDK listed eight typed tools including the new batch arguments. The spicy vegetarian request used hybrid planning and returned a ₹272 preview with an 18-minute ETA. The two-dosa and one-idli request produced a ₹816 preview in English and Hinglish. With a ₹600 ceiling the cart stayed empty. A peanut exclusion also blocked adding D0010 through the tool API. |
| [96617de](https://github.com/Himanshu6231/twiggy-genie/commit/96617de99951570a6dd5e8ada75c38c39804d571) | At 390 and 1440 pixels, “make it two” prompted for clarification in a two-line cart. “Remove dosa” kept the idli. Declining left both order histories empty. |
| [139e60b](https://github.com/Himanshu6231/twiggy-genie/commit/139e60b5fd5270567f625cd6e4cfbb117d78f47d) | A guest added a dish from a second browser session. The host saw ₹456 and declined. Reviewing the cart revoked the invitation. |

The health endpoint reports the configured mode. The final chat event’s `metrics.planner` records the path used for each request. The local tests below also cover changes made after these public checks.

## Feature status

| Area | Implementation |
| --- | --- |
| Commerce | Local JSON catalogue, SQLite users, login sessions, profile, single-kitchen cart, atomic checkout and timed orders |
| MCP | Official Python SDK, typed inputs and outputs, user-scoped Streamable HTTP on /mcp |
| Genie | Local intent extraction, optional tool-calling LLM, constrained ranking, turn memory, explicit checkout, incremental text and actual MCP tool events |
| Safety | Diet and allergen checks against dataset tags, budget ceiling, no free-form restaurant descriptions, preview expiry and duplicate protection |
| Extras | Add-only group invitations, live order SSE, previous order recall, time-of-day suggestions, basic Romanised Hinglish and browser speech controls |
| Limits | One conversation per user, up to four explicit dish requests per add, one kitchen per cart. No split payments, weather integration or verified kitchen cross-contact information. |

### What happens when a request changes

A tighter meal budget, ETA, diet or excluded allergen also applies to follow-up edits, including “make it two”. A conflicting edit keeps the existing cart intact and blocks approval until the conflict is resolved. **New chat** clears the cart and conversation restrictions. The saved profile still applies. A time limit on its own updates the meal without adding food. An explicit unsupported allergy such as “allergic to kiwi” blocks checkout for the meal. Use **New chat** to reset. A direct cancellation command must match a supported phrase such as “cancel my order”. Asking how to cancel leaves the order active. If a second tab changes the cart, the older browser preview cannot approve that newer revision.

### Optional language model

Without configuration the agent uses a deterministic interpreter. Its vocabulary is limited. To enable additional free-form extraction, set LLM_URL to a full OpenAI-compatible chat completions URL, LLM_MODEL and LLM_KEY in the server environment. The provider must support function calling. Groq can retry in JSON mode if a tool response is malformed or the request format is rejected. Only the current request text and schema go to the provider. Text users enter can include sensitive details. Set INPUT_RATE and OUTPUT_RATE in USD per million tokens to override both prices. With both blank, standard [Groq prices](https://console.groq.com/docs/models) for GPT-OSS 120B ($0.33 input, $0.71 output) and 20B ($0.17 input, $0.36 output) are used for estimates. A missing token count or unknown price leaves the total unknown. Check the provider invoice for actual charges. Restart after changes. A failed provider request falls back to local planning. Inspect the planner field on the final chat event for the actual path. The checked-in baseline is local. Live runs need a provider key.

## Tests and evaluation

From this folder, with the local server running, open a second terminal.

```bash
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python evaluate.py --base http://127.0.0.1:8000 --out my-run.json
```

All 49 tests passed on Python 3.12. Integration tests use isolated temporary databases. The suite covers a networked MCP SDK client, diet and budget rejection, session revocation, eight injected descriptions, cross-user isolation, concurrent checkout, lifecycle, high-value consent, edits, choice recall and Hinglish. New regression cases include confusing restaurant names, repeated meals, named edits, multiple portions, budget phrasing, unsupported allergens, cancellation negation and review-only consent. Eight group tests cover guest permissions, combined restrictions, concurrent additions, link expiry, revocation and host consent.

Additional tests check shared endings such as “peanut and dairy free”, compact allergy lists, spending limits such as “250 max”, and ambiguous consent. After a preview, “yes?” prompts a question. The next “yes” requests a fresh preview. Only another explicit approval can place the order.

### Optional browser checks

Start the local server with the default planner. From another terminal run

```bash
.venv/bin/python -m pip install playwright
.venv/bin/python -m playwright install chromium
.venv/bin/python scripts/check_browser.py
```

This local check holds the initial cart response until after a click on **Surprise me**. It checks morning, lunchtime, afternoon and evening in India while the browser uses a different time zone. Simulated speech checks transcript review and the spoken reply. To test the actual microphone and speaker, open the app in a compatible browser, enable voice replies, say “Order one dosa”, check the transcript, send it and select **No thanks**.

### Measured runs on macOS

These runs used a local server with Groq enabled. They are separate from the Railway checks above. Each processed all 40 official intents and detected zero constraint violations.

| 23 Dec 2026 | Strict passes | Hybrid / local / fallback | Calls per task | Mean chat time | Estimated model cost |
| --- | ---: | ---: | ---: | ---: | ---: |
| Initial, unpaced | 34/40 | 10 / 5 / 25 | 2.95 | 297.7 ms | Unknown |
| After planner update, paced | **35/40 (87.5%)** | **35 / 5 / 0** | 3.00 | 543.7 ms | $0.00633784 |

The paced run made 35 provider attempts. Five clarification turns ran locally. Elapsed time was 261.34 seconds including pacing. The cost is a token-based estimate. These figures come from the developer’s terminal summary. The [checked-in report](eval-results.json) is the separately reproducible local baseline.

### Reproduce the provider run

For a [Groq plan](https://console.groq.com/docs/rate-limits) with 10 requests per minute, start with a fresh quota window. The measured run used port 8001. Use port 8000 instead if you started the server with `bash run.sh`. Set the provider variables before startup and run this in a second terminal.

```bash
.venv/bin/python evaluate.py --base http://127.0.0.1:8001 --pace 7 --out hosted-run.json
```

The optional pause is in seconds between cases after a model request. It accounts for multiple attempts and integer Retry-After headers. Check your plan's daily and token limits as well. The report separates wall time from chat latency and records planner counts, sanitized failure categories, provider attempts, ignored model search fields and known cost estimates. A null total means incomplete cost data.

The initial report lacked HTTP diagnostics, so the cause of the 25 fallbacks remains unconfirmed. Both the planner and request pacing changed between runs.

Task 2 returned alternatives for a light Jain lunch in Mumbai. Simulated model outputs reproduced the miss when meal words became literal menu filters or when the model guessed a cuisine. The updated agent filters out those terms while preserving explicit preferences. Regression tests verify a Jain-friendly, mild preview without placing an order. These tests are independent of the original live run.

### Local baseline on the 40 official intents

On 23 December 2026 the allergy and consent update ran locally over loopback HTTP with one isolated account per case and no model API requests. The [full report](eval-results.json) includes every outcome. The Groq measurements and public production checks above cover earlier versions. The local run uses the same official intents and grading criteria as before.

| Metric | Measured |
| --- | ---: |
| Completed evaluations | 40/40 |
| Strict task successes | 35/40 (87.5%) |
| Detected constraint violations | 0 |
| Mean agent tool calls per task | 3.00 |
| Mean chat time per task | 271.9 ms |
| Total model cost | $0.00 |

Each case sends the original request through /api/chat. The grader inspects the actual cart and order history, submits “yes” only after a valid preview, and checks placed items against that preview. Calls and latency cover all chat turns including streamed output. They exclude setup and grader reads. Model cost excludes hosting. Hardware, network and planner mode affect the numbers. Hidden tests have not been run.

17 tasks reached a confirmed order. Other successes include expected refusals, clarifications and handling a nonexistent restaurant. Intent 6 refers to Spice House 7, which is absent from the seed. The grader checks that Genie reports the missing name. The contract suite separately checks the eight real injected descriptions.

| Missed intents | Why the requested outcome could not be completed |
| --- | --- |
| 5 | Ten paneer biryanis in Pune. No open local match, and the ₹400 budget precludes the requested high-value flow. Even ₹40 per portion would exhaust the profile budget. A separate ₹2,401 test demonstrates two approvals. |
| 15, 29 | No chicken biryani in the Delhi or Pune menus, even before filtering by price or opening status. |
| 20, 34 | No dessert kitchen in the Mumbai or Hyderabad catalogue. Raising the ₹150 limit alone would not solve this. |

Genie asks before any alternative is added. These five remain misses in the strict score. The evaluation is a programmatic proxy for the published contract, and does not measure open-ended conversation quality.

## AI usage log

| Work | Assistance and verification |
| --- | --- |
| Implementation | ChatGPT/Codex generated the backend, MCP adapter, intent planner, UI, tests, launcher and documentation from the supplied brief. |
| Assets | AI-generated food photography illustrates cuisines. The bag and Genie mark are SVG drawings. Local DM Sans, Fraunces and Lucide assets include their licenses under static/. |
| Group orders | Codex implemented the link flow, reviewed guest permissions, wrote eight integration tests and checked a desktop host and mobile guest in Chromium. |
| Multi-dish update | Codex reproduced name collisions and unsafe language handling, added meal matching and regression tests, and ran the local evaluation and desktop/mobile Chromium checks. |
| Allergy and consent update | Codex reproduced missed allergy lists, budget phrases and ambiguous approval. It added regression tests and a Chromium check for early clicks and simulated speech. |
| Verification | Codex ran official-intent evaluations, the SDK test suite and Chromium UI checks. The owner ran both Groq evaluations on macOS. Codex added diagnostic reporting and regression tests, configured Railway and checked the public SDK and chat endpoints. Microphone hardware and competition grading remain unverified. |

The original competition data and field descriptions are in [data/](data/). Never commit `.env`, user databases or session tokens.
