# Submission

## Push to GitHub (from the project folder)
Create an empty **public** repo on github.com (no README), then:
```bash
git init -b main
git status            # confirm no .env or .db files are listed
git add .
git commit -m "Import Twiggy Genie baseline (generated with Claude)"
git remote add origin https://github.com/bhattsana/twiggy-genie.git
git push -u origin main
```
Commit later changes separately as you make them.

## Claude Desktop
See README, "Test token and MCP clients"; replace `$URL` and `<token>`.

## Three lines (only after `llm_smoke.py` and the deploy check pass)
Twiggy Genie orders food by chat in six cities, respecting diet, allergies and budget.
FastAPI, React and Postgres: an 8-tool MCP server, plus an LLM agent that uses the same tools.
Diet, allergy and confirmation rules run in backend code. Next: unseen evals and order memory.

If the LLM is not working, replace "an LLM agent" with "a rule-based agent".

## Links
- GitHub: ______
- Live app: ______
- MCP endpoint: ______/mcp

## Checklist
- [ ] Public repo, no secrets in files or history
- [ ] Live link works in an incognito window
- [ ] `verify_deploy.py` passes on the live URL
- [ ] MCP Inspector connected to the live `/mcp`
- [ ] `/health` shows `"planner":"llm"`; `llm_smoke.py` transcript read
- [ ] README has the live URL, latest eval numbers and your AI-usage entry
- [ ] Deadline confirmed with organisers
