# How Twiggy Genie works

```mermaid
flowchart TD
    Web["Browser"] --> Chat
    External["External MCP client"] --> MCP
    subgraph Service["Railway · Docker · one Uvicorn worker"]
        Chat["FastAPI · streaming chat"] --> Agent["Genie"]
        Agent --> Client["Python MCP client"]
        REST["REST tool adapter"] --> Client
        Client --> MCP["Streamable HTTP /mcp"]
        MCP --> Rules["Commerce checks"]
        Web --> Group["Guest invitation API"]
        Group --> Rules
        Rules --> Seed["JSON catalogue"]
        Status["Status simulator and SSE"] --> Web
    end
    Agent -. preferences only .-> Model["Groq · GPT-OSS 120B"]
    Rules --> DB[("SQLite · /data/twiggy.db")]
    DB --> Status
```

## Production deployment

Railway builds the [Dockerfile](Dockerfile) from the GitHub `main` branch. HTTPS requests reach one container on port 8000. FastAPI serves the UI and API from the same origin. The service uses `/health` for readiness and `PUBLIC_ORIGIN` to allow its public MCP host. The bundled catalogue is read-only. Accounts, sessions, cart revisions, pending approvals and order snapshots live on a 500 MB volume mounted at `/data`.

The startup command gives the application user ownership of the mounted directory, drops elevated privileges and runs Uvicorn as `twiggy`. The volume survives container replacement. It is separate from a developer’s local database and is not a backup.

Groq receives the current meal request and a typed preference schema. It can extract filters but cannot place an order. Deterministic rules handle explicit approvals and edits. When model access fails, the local parser takes over and records a diagnostic in the final streamed event.

## One tool surface

The external client reaches the official SDK's stateless Streamable HTTP server over the network. The agent uses the same protocol, bearer token and handlers with an HTTPX ASGI transport in the same process. This avoids a second public network hop. The REST adapter at POST /api/tools/{name} also uses this client. The agent reads profile, conversation state and previous orders locally. Genie edits the cart and checks out through MCP. Guest contributions use a separate add-only REST handler that calls the same commerce validation and transaction code.

POST /api/signup, /api/login and /api/eval/token issue opaque random tokens. POST /api/logout revokes one session. GET and PUT /api/profile read and replace the profile. GET /api/orders returns the latest 15 orders for the bearer. GET /api/orders/{id}/events emits status changes as SSE. POST /api/chat yields newline-delimited tool, delta and done events. The browser never receives a chat confirmation ID. Direct MCP clients receive one because they conduct their own consent dialogue.

## Data model

| Record | Fields and lifetime |
| --- | --- |
| Restaurant, dish | Indexed once from JSON using the original IDs. Each dish has one parent restaurant. CSV is included for inspection. |
| users | uid, optional normalized unique email, scrypt password verifier, profile JSON, one cart map from dish ID to quantity, revision and Genie context JSON |
| sessions | SHA-256 digest of random bearer, user foreign key, seven-day expiry |
| group_links | One row per host, unique invitation digest, kitchen ID and expiry. Startup creates the table on existing volumes. |
| previews | One row per user with token digest, revision, expiry and approval stage. Genie keeps its pending opaque ID in the server-side user context until the next turn. |
| orders | Random order ID, owner, immutable snapshot, creation time and cancellation flag. Indexed by user and creation time. |

Every edit uses a SQLite immediate transaction. No request may supply a user ID to a commerce tool. The server derives the owner from the bearer. The signup password verifier uses the unique random account ID as salt. The UI retains the bearer in session storage. Treat the database and browser session as sensitive.

## Group invitations

After the first item selects a kitchen, the host sends the current revision to POST `/api/group/open`. Opening a link removes any previous preview and replaces any older link. The browser keeps a 256-bit random invitation in tab storage and shares it in a URL fragment. It travels in the guest request body, outside the page request URL. Anyone with the link can join through a separate guest session. Never share the host bearer.

POST `/api/group/menu` returns the kitchen, city, revision, expiry and compatible dishes. It omits the host’s address, personal cart lines and approval data. The server applies the host’s location, profile and active chat constraints on diet, allergens, ETA and budget. Each proposed addition must also meet the guest’s profile diet, allergens and per-addition budget. This cannot guarantee suitability of other people’s dishes.

POST `/api/group/add` checks the invitation, revision, menu and quantity (1–5) inside one SQLite write transaction. It revalidates the resulting cart and advances its revision. A second concurrent writer with the same revision must request a fresh menu. Visible host tabs poll GET `/api/group/status` every four seconds during sharing. The host can revoke via POST `/api/group/close`. Expiry after 15 minutes, logout, a profile change, clearing the cart or switching kitchens also ends access.

Previewing the cart revokes the invitation in the transaction that creates the confirmation ID. A simultaneous guest addition either arrives first and changes the revision, or arrives after closure and fails. Only the host can approve. Group invitations add no new MCP tools.

## Combining dishes

Genie recognizes up to four explicit lines and calls `search_restaurants` for each through MCP. Dish searches match dish names and IDs. In the seed, Dosa Junction 7 sells desserts, so matching the restaurant name alone could put a sweet in a dosa order.

For each kitchen, `meal.py` keeps the highest-scoring partial meal at each reachable subtotal. Each next dish extends only meals from that kitchen. The planner drops over-budget combinations and returns the best complete match, with lower cost breaking a tie. This avoids choosing a highly rated first dish that leaves too little money for the rest. It uses the same price, rating and ETA score as single-dish ranking.

Genie sends one `add_to_cart` call with the first item, optional `additional_items` and the expected revision. SQLite validates the merged snapshot and writes once. A failed item, budget conflict or stale revision cannot leave a partial edit. Successful edits invalidate old approvals. The preview still requires explicit consent, including a second approval above ₹2,000. The optional arguments preserve existing single-item clients and all eight tool names.

## Confirmation and safety

```mermaid
flowchart TD
    Cart["Validated cart"] --> Preview["Preview valid for five minutes"]
    Preview --> Consent{"Explicit approval?"}
    Consent -- No --> Stop["No order"]
    Consent -- Yes --> Valid{"Same user, revision and valid ID?"}
    Valid -- No --> Stop
    Valid -- Yes --> Large{"Above ₹2,000 and first approval?"}
    Large -- Yes --> Again["Rotate ID and ask again"]
    Again --> Consent
    Large -- No --> Commit["Commit order and consume preview"]
```

An LLM cannot authorize checkout. A model may supply search preferences. The chat state machine accepts only a separate approval turn. It checks for a question mark before stripping punctuation, so “yes?” and “cancel my order?” cannot place or cancel orders. For external assistants the server validates the per-user ID and approval stages. It cannot independently observe what a human said inside another application, so those clients must display the preview and wait for consent.

Genie stores the preview revision alongside its pending confirmation ID. If a browser sends an older revision with “yes”, Genie refuses before calling the order tool. A second high-value prompt retains the same revision. Cart edits and profile saves invalidate the ticket. Re-previewing replaces it. Placement rechecks the snapshot and consumes the approval in the same transaction as the order insert and cart reset. Simultaneous attempts therefore create at most one order. If the browser loses a response, inspect Orders before trying again.

The profile budget is a hard ceiling. A typed request can tighten it. Genie carries stricter diet, allergen, budget and ETA limits through the conversation, validates edits against the remaining cart and checks the full cart before showing another preview. A new chat resets these temporary restrictions. Commerce checks the saved profile and meal limits already recorded by Genie when adding, previewing and placing. A standalone MCP search is read-only. An external assistant must carry its own extra search preferences into later turns. The server computes totals from original prices and accepts no caller-provided prices. The simulation charges no taxes or delivery fees. Only one kitchen can serve a cart. A single-line swap may move to another one. Failed mutations roll back intact.

Only whitelisted restaurant fields enter memory. Free-form descriptions are discarded before serialization and are never placed into a model prompt. The chat provider sees the request text and a constrained preference schema. Restaurant names and user-facing text are escaped in the browser. Dataset allergens are labels, with aliases normalized on input. Jain requires both vegetarian and Jain-friendly flags. Eggetarians may have veg and egg. The app cannot verify undeclared ingredients or cross-contact.

## How Genie chooses

A pending approval, a quantity edit, selecting a displayed option, swapping, and order tracking have explicit paths. An unresolved reference or vague request prompts a single question. In local mode, the planner extracts dish, cuisine, quantity, exclusions, spice, price and time from known phrases. Optional function calling fills additional preferences. Search intersects these constraints with the profile. Genie ranks candidates by matching the meal period first and then by dish rating minus price divided by 850 minus ETA divided by 95. “Show me” lists options. A direct request adds the best eligible match and previews it. If nothing matches, Genie asks before any substitution.

The simulator calculates the phase from elapsed wall time. With the default 20-second step an order reaches delivery at 80 seconds. Status therefore survives a restart without background jobs. SSE emits updates when the phase changes. Cancellation stops at OUT_FOR_DELIVERY. The accelerated demo clock is independent of the catalogue estimate.

ETA uses the provided coordinates or a city-centre fallback. Travel minutes equal the great-circle distance in km divided by 24 km/h, multiplied by 60 and rounded up. The slowest prep time in the cart is added once. A text address is a delivery label, not geocoded. The seed's is_open flag is authoritative so demos are repeatable regardless of time zone.

## Trade-offs

One process and a persistent volume keep setup simple. SQLite serializes writes and Genie has process-local conversation locks. Running multiple replicas requires a shared transactional store, shared conversation locking, and a shared event channel. A public production service should add quotas, account verification, session lifecycle management, retention cleanup for guest users and monitoring. Keep optional model usage capped when exposing the public test-token endpoint. No payment rails are connected.
