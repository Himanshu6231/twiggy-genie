# From VS Code to the Round 2 submission

## Start and inspect

Extract the ZIP. Open the folder containing README.md in VS Code. Use Terminal → New Terminal and run `bash run.sh`. On the first run, Python 3.12 and an internet connection for dependencies are needed. Visit [the local app](http://127.0.0.1:8000). Guest mode works immediately. Keep the first terminal open.

In a second terminal run the three checks below. The second and third need the server to be running.

```bash
.venv/bin/python -m unittest discover -s tests -v
.venv/bin/python smoke.py
.venv/bin/python evaluate.py --out my-run.json
```

Review the output. A new machine will have different latency. Your local test results should stay separate from the checked-in baseline unless you intentionally update the report.

## GitHub

Create an empty **public** repository under your own GitHub account after the brief unlock. The screenshot asks for commits across five days. Record genuine work as you test, improve and deploy. Do not backdate commits. This ZIP has no Git history. If you use a different GitHub owner or repository name, change the remote below.

```bash
git init -b main
git status --short
git add .github .dockerignore .env.example .gitignore Dockerfile requirements.txt run.sh *.py *.md data static tests eval-results.json
git diff --cached --stat
git diff --cached --name-only
```

Check that .env, .venv, database files, private keys and local session details are absent. After reviewing the staged files, publish using your own GitHub authentication.

```bash
git commit -m "Build Twiggy commerce, MCP checkout and Genie with official evals"
git remote add origin https://github.com/Himanshu6231/twiggy-genie.git
git push -u origin main
```

Practical follow-up work includes adding your own Hinglish examples and regression tests, testing an external assistant, configuring a language model, checking a small mobile screen, and documenting the real deployment and measured results. Push verified changes as you make them.

## Host one service

Choose a host for a long-running Python or Docker web process with a persistent writable disk, outbound HTTPS if using a model, inbound HTTPS and streaming responses. No static frontend host alone can run this application. Check any fees and availability before choosing a plan. The container configuration is included but has not been built in this workspace.

1. Connect the public repository as a single Docker web service. Use the root Dockerfile. Choose an always-on instance and a persistent volume mounted at /data. Ensure UID 10001 can write to it. Set DB_PATH=/data/twiggy.db. If the platform manages permissions differently, use its writable persistent path.
2. Alternatively use a Python 3.12 web service, install with `python -m pip install -r requirements.txt`, and start with `python -m uvicorn server:app --host 0.0.0.0 --port "$PORT" --workers 1`. Set DB_PATH to the location of the persistent database. Set health check path to /health.
3. Set PUBLIC_ORIGIN to the exact public HTTPS origin without a trailing slash or path, then restart. A provided RENDER_EXTERNAL_URL is also recognized. This setting controls which public host MCP accepts. Keep the same external URL after submission.
4. Leave model variables empty for the local baseline. To use a model, set the server variables described in README.md through the hosting dashboard. Run evaluations again with that configuration and report the actual results. Use a provider spending limit.
5. Check /health, /mcp and /api/eval/token on the public domain. Verify with the following commands from your Mac, replacing the example domain.

```bash
BASE=https://your-service.example
curl -fsS "$BASE/health"
.venv/bin/python smoke.py "$BASE"
.venv/bin/python evaluate.py --base "$BASE" --out hosted-run.json
```

Confirm the root page works in an incognito browser without your developer login. Place one simulated order, verify tracking after a restart, and check that chat streams and the cart still works. If MCP rejects the host, check PUBLIC_ORIGIN. If tracking arrives all at once, disable proxy buffering. Keep the service available through **January 31, 2027**. The screenshot shows **December 27, 2026 at 11:59 PM IST** as the deadline and warns that submission links lock.

## Three-line submission draft

Twiggy Genie finds meals that fit a user’s diet, allergens, budget and ETA, then previews the cart before ordering.  
FastAPI and the Python MCP SDK expose eight tools shared by the chat app and external assistants. SQLite transactions protect checkout.  
Next I’d improve alternative suggestions for unavailable dishes and test a wider range of Hinglish conversations.

## Walkthrough prompts

**Why is the confirmation ID enforced in code?**  
A model can misread text. The server binds approval to the owner, cart revision and five-minute expiry. A successful checkout uses the approval exactly once. Above ₹2,000, the first approval only creates a second challenge.

**When does Genie ask instead of acting?**  
“Make it two” with an empty cart needs a dish name. With exactly one item it updates the quantity and previews again. A missing meal triggers a question or clearly labelled alternatives. A fresh yes is needed after edits.

**Which evaluation failed and what changed?**  
Delhi and Pune had no open chicken biryani kitchen. The first version could only ask the user to change the request. The revised version searches for alternatives within the remaining filters and asks the user to choose. Both cases still count as misses because the requested meal was unavailable. Demonstrate intent 15 with a nonveg Delhi profile, then compare it to Mumbai.

**What did the AI do?**  
Review the AI usage log in the README. Explain your own testing, decisions and changes accurately. Be ready to walk through commerce.py, the MCP handlers in server.py, the approval branch in genie.py and the grader in evaluate.py.
