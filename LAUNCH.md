# Deployment and walkthrough

[Live demo](https://twiggy-genie-production-34f7d34f.up.railway.app) · [Public source](https://github.com/Himanshu6231/twiggy-genie) · [MCP client instructions](README.md#connect-an-external-mcp-client)

## Local verification

Clone the repository, open it in VS Code and run `bash run.sh`. Visit [the local app](http://127.0.0.1:8000). Guest mode works immediately. Keep the server running and use another terminal for the checks below.

```bash
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python smoke.py
.venv/bin/python evaluate.py --out my-run.json
```

Use a separate output file for each run. The checked-in baseline was measured without a paid model. For a model-enabled run, see [the pacing instructions](README.md#reproduce-the-provider-run).

## Railway deployment

GitHub `main` is linked to the production service. After each push, compare the latest GitHub commit with the active Railway deployment. If Railway still shows the previous revision and no build is pending, deploy the tested commit from the linked repository. Wait for success, then run the public checks below.

| Setting | Value or purpose |
| --- | --- |
| Dockerfile | Repository root, Python 3.12, one Uvicorn worker |
| Network | HTTPS on the public domain, target port 8000, `PORT=8000` |
| Health check | `/health`, 120-second timeout |
| Public origin | `PUBLIC_ORIGIN=https://twiggy-genie-production-34f7d34f.up.railway.app` |
| Persistent storage | 500 MB mounted at `/data`, `DB_PATH=/data/twiggy.db` |
| Simulator | `ORDER_STEP_SECONDS=20` |
| Provider | `LLM_URL=https://api.groq.com/openai/v1/chat/completions`, `LLM_MODEL=openai/gpt-oss-120b` |
| Secret | Store `LLM_KEY` in Railway Variables. For local development use an ignored `.env` file. |

The deployed volume starts with root ownership. The service uses `RAILWAY_RUN_UID=0` **together with** the following startup override to fix the mount permissions and drop privileges before serving HTTP. For a writable mount owned by the image user, use the default Dockerfile command without either override.

```sh
python -c "import os,pwd; u=pwd.getpwnam('twiggy'); os.chown('/data',u.pw_uid,u.pw_gid); os.setgroups([]); os.setgid(u.pw_gid); os.setuid(u.pw_uid); import uvicorn; uvicorn.run('server:app',host='0.0.0.0',port=int(os.environ['PORT']))"
```

## Public verification

Run these checks from the project directory. The smoke test creates one isolated guest and stops at a cart preview.

```bash
BASE=https://twiggy-genie-production-34f7d34f.up.railway.app
curl -fsS "$BASE/health"
.venv/bin/python smoke.py "$BASE"
```

In a fresh browser session, try the spicy shortcut and choose **No thanks**. The cart should remain editable. Check that no order appears. If the UI works but MCP rejects the host, compare `PUBLIC_ORIGIN` with the actual origin. If chat falls back to local mode, inspect the final event’s `metrics.diagnostic`. Never paste a provider key into a chat or issue.

Before submitting, verify that the repository and app are public, the Git history contains no secrets, and hosting covers the required period through 31 January 2027. Check usage and renewal dates in Railway. The submission deadline is 27 December 2026 at 11:59 PM IST. The form locks both URLs on submission.

After deployment, run the [two-browser group demo](README.md#try-a-group-order-in-two-browsers). Check that the guest can add, the host sees ₹456 and the old link stops working after review. Decline the preview. If the page lacks the group button, check the active Railway deployment commit against GitHub main.

## Three-line submission draft

Twiggy Genie supports voice, Hinglish and shared group orders across six cities. It checks diet, allergens and budget, then asks the host to approve the cart.<br>
I used FastAPI, SQLite and Groq with eight MCP tools shared by the chat app and external assistants. The paced evaluation passed 35 of 40 tasks with zero detected constraint violations.<br>
Next I would expand menu coverage and test more Hinglish conversations.

## Walkthrough prompts

**Why is the confirmation ID enforced in code?**<br>
A model can misread text. The server binds approval to the owner, cart revision and five-minute expiry. A successful checkout uses the approval exactly once. Above ₹2,000, the first approval only creates a second challenge.

**When does Genie ask instead of acting?**<br>
“Make it two” with an empty cart needs a dish name. With exactly one item it updates the quantity and previews again. A missing meal triggers a question or clearly labelled alternatives. A fresh yes is needed after edits.

**How do you keep a multi-dish order within budget?**<br>
I compare the possible totals at each kitchen while keeping the best meal at each total. The cart accepts the winning combination in one transaction. Try “two dosas and one idli” in Bengaluru with a ₹1,000 profile. An ₹816 meal fits under ₹900. At ₹600 the whole request fails and the cart stays unchanged. Start a new chat between the two attempts.

**What did the official evaluation miss?**<br>
The seeded Dosa Junction 7 sells desserts. A search for “dosa” could match the restaurant name and select gulab jamun. Genie now restricts dish requests to food names or IDs. A regression test also checks that searching for the restaurant itself still works.

**Which evaluation failed and what changed?**<br>
In the first Groq run, “get me a light Jain lunch” returned alternatives. We reproduced the miss by simulating a model that treated “lunch” as a dish or guessed a cuisine. Genie now drops these guesses for broad meal requests and keeps dietary and spice filters. The paced run passed this case. The five remaining misses involve unavailable dishes, so we count them as misses even when Genie handles them safely.

**What did the AI do?**<br>
Review the AI usage log in the README. Explain your own testing, decisions and changes accurately. Be ready to walk through commerce.py, the MCP handlers in server.py, the approval branch in genie.py and the grader in evaluate.py.
