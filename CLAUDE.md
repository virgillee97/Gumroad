# Project context

**What:** a $0, mostly automated side project that sells printable checklist products (PDFs) to individual consumers. Each week a GitHub Actions job picks unused topics from `topics.txt`, a free Gemini model writes each product as JSON, a quality gate checks it, a store listing is drafted, ReportLab renders a PDF, and results are committed (`output/`, `state.json`, `digest.md`). The owner reviews `digest.md` (~10 min/week) and manually lists the best products on Gumroad or Lemon Squeezy.

## Why / constraints
- No B2B or client work: products are built once and sold to many consumers.
- The owner has no laptop and works only from a phone. Everything runs in the cloud. Keep PR descriptions short and plain, and give any manual step as tap-by-tap instructions.
- $0 budget: free tiers only (GitHub Actions, Gemini free model). No paid services, no new dependencies beyond reportlab (stdlib otherwise).
- Minimal human involvement, but fail safe: generic AI output doesn't sell and marketplaces restrict mass-produced listings, so quality matters more than volume.
- Keep the LLM provider behind one function (`call_llm`, reached only through `ask()`) so it can be swapped.
- Never loosen the compliance audit or the legal-wording rule, and never propose it. Owner's standing rule: no product may contain content that breaks the law, could hurt people, or could violate human rights (the audit's `harm_risks`); a low pass rate is accepted. Raise yield only by improving what is written (prompts, niche, topics).
- Never commit secrets. Leave `topics.txt` alone unless asked. Work on a branch and open a PR; never push to `main`. The owner allows Claude to merge PRs without asking (2026-12-06), once tests pass; say in the reply what was merged.

## Status
- Pipeline runs end to end (one Actions run made 3 PDFs from placeholder topics). The owner's manual review scored those drafts 6-7/10: duplicate items, advice lines that aren't tasks, US-only terms with no country stated, missing key items, thin depth.
- Done: quality gate (`qa.py`, merged in PR #1); listing text (`listing.py`, PR #2).
- Done: weekly cover image (PDF page 1 via poppler); `research.py` refills the topic queue from `niche.txt` into `topics_auto.txt`; `GUMROAD_TASK.md`, the weekly Claude task that drafts products on Gumroad and posts a publish report as a GitHub issue. It runs from the owner's chat when they say "run the weekly task" (see below). The owner publishes by hand; automation never publishes.
- Store: https://easyplanner9527.gumroad.com (username changed from virgillee on 2026-12-06; use this domain in all links).
- **Published 2026-12-06 (first products on sale):** Canadian Renter Winter Guide (/l/olsynz, CA$2.99; recreated after the owner deleted the earlier draft /l/rbaiz; only the fixed PDF), 2027 Monthly Wall Calendar (/l/ipgjql, CA$1.99) and 2027 Monthly Planner (A4) (/l/uaqkfd, CA$1.99). Calendar prices came from the size fallback (no current Bank of Canada rate); revisit with comparables once a rate is available. No sales yet. Not done: marketing.
- Draft made by another session: Auckland Renter Furniture Sizing and Room Layout Sheet (/l/aswwapi, CA$1.99), unpublished.
- Unpublished drafts not made by this chat (2026-12-06), need review before publishing: Chinese-English Flashcards: Kitchen and Food (/l/fismh) and Housing and Moving (/l/aqjwt), CA$1.99 each.
- Hold, waiting for the next run's re-score and re-audit: Canadian Apartment Move-In Condition Guide (audit passed but re-scored 3.8; subtitle and alarm step improved 2026-12-06) and Dublin New Flat Deep Cleaning and Dust Removal Guide (new, 4.4, audit passed, but the weekly review found a building-standards compliance promise, "Dublin City Council" bins and a doubtful hard-water claim; reworded 2026-12-06). Irregular Income Budget Reset failed the audit again (the topic itself reads as financial advice): left as it is, like Viewing Checklist, Relocation, Puppy Care and Winter Storm.
- Notion (2026-12-05): "Canadian Renter Winter Guide (Notion Template)" is built from the fixed text. Its Gumroad listing waits only for the owner to publish the Notion page with "Allow duplicate as template" and send the link.
- The session can start the product workflow (now hourly) itself (`gh api -X POST repos/virgillee97/Gumroad/actions/workflows/weekly.yml/dispatches -f ref=main`) and read run status; only the secrets endpoint is blocked.
- Scheduled routine "Gumroad" (Mondays) is turned off: scheduled routines get no repo or GitHub access (no `add_repo`, invalid token, no repo option in the app), and its read-only fallback cannot fetch `pricing.py` verbatim. The owner chose to run the weekly task from this chat instead: on "run the weekly task", follow `GUMROAD_TASK.md`, post the report issue, update this Status and the memory notes.
- The QA judge, audit and listing prompts now run against the real Gemini API in the product workflow (for example the manual run of 2026-12-06); `test_qa.py` covers them offline with a fake LLM.

## Skills used automatically (owner's request 2026-12-06)
- `i-have-adhd` (`.claude/skills/i-have-adhd/`): invoke at the start of every session and keep it on for all replies to the owner (lead with the next action, numbered steps, one next step at the end). Off only if the owner says "stop adhd mode" or "normal mode". Safety, compliance and PR/issue accuracy still win over brevity.
- `humanizer` (`.claude/skills/humanizer/`): run it on owner-facing prose before posting: the weekly report issue, PR descriptions, and drafted Gumroad listing text, descriptions and emails. It must not change facts, prices, numbers, the compliance audit, the legal wording or the PDF disclaimer; if a rewrite touches any of those, keep the original. It does not apply to the pipeline's own LLM prompts or to code.

## Agent tiers (to save Claude usage; owner's request 2026-12-05)
The main session plans, decides, talks to the owner, and does every safety judgement. It hands self-contained, bulky work to cheaper agents in `.claude/agents/`:
- `checker` (Haiku, read-only): tests, QA and audit status of `output/`, page counts, digest.
- `researcher` (Haiku): price comparables, exchange rate, official-source lookups.
- `builder` (Sonnet): mechanical code changes from a clear spec, re-renders, Notion templates from `notion_template.py`.
- Stay in the main session: the pre-publish review of product text, verdicts (Ready or Hold), anything touching the compliance audit or legal wording, Gumroad drafts and prices, PRs, merges, issues, memory, and messages to the owner. A subagent's report is checked by the main session before it is acted on.
- Delegate only when the job is big or repetitive enough to pay for a cold start (for example, research across several products or a 40-row Notion build). Small lookups are cheaper done directly.

## Repo map
- `generate_product.py`: Gemini call (`call_llm`, env `GEMINI_MODEL`, default `gemini-3.5-flash-lite`), `ask()` (all LLM calls; sleeps `SLEEP_SECONDS`, default 15), `validate()`, PDF render.
- `qa.py`: rule checks, LLM judge, one revision pass. Pass = average >= `QA_MIN_OVERALL` (3.8), accuracy_safety >= 4, no score < 3, <= 2 rule problems. API/JSON errors raise `QAError` (fail closed, retried next run, not recorded); real rejections go in `state.json["rejected"]`.
- Topics are not limited to Canada: `niche.txt` covers renters and movers in any country or city. A product names its place, uses that place's words and units, and is laid out on A4 (US Letter for the US and Canada or when no place is named).
- Product types: checklists; checklist + tracker bundles (topic starts with `tracker:`, the JSON gets `trackers`: blank fill-in tables); and calendars (`calendars.py`, made by code each October for the next year, no LLM writing, audited by the backlog pass).
- `design.py`: how the PDFs look. Colour theme and section icons are picked from the title and headings; icons, cover hero and page furniture are all drawn with ReportLab (no image files, no new dependency). Page 1 is a cover page. `design.make_cover` also makes the landscape 1280x720 store cover (`<name>.cover.png`: title, facts and two real pages of the PDF).
- `listing.py`: store listing (`.listing.md`) per published product; best effort.
- `weekly_run.py`: batch runner (`PRODUCTS_PER_RUN`=3); writes `state.json`, `digest.md` (`PASSED` / `REJECTED` / `ERROR (will retry)`).
- `.github/workflows/weekly.yml` ("Hourly product run", 2026-12-06): every hour at :07 UTC plus manual run; secret `GEMINI_API_KEY`. `weekly_run.py` makes up to 3 per run, at most `DAILY_CAP` (50, repo variable) a day (`daily.json`), and skips while `BACKLOG_MAX` (100) passed products lack `reviewed` in their `.qa.json`. `pending_review.md` lists them with a pipeline verdict (pipeline-ready or HOLD); only the chat task's review makes a product Ready. Owner chose 50/day on 2026-12-06 after being warned about topic supply, Gemini limits and mass-production rules.
- `test_qa.py`: offline fake-LLM tests. Run `python test_qa.py`.
- `GUMROAD_TASK.md`: procedure for the weekly Claude task (run from the owner's chat) that creates Gumroad drafts and proposes improvements.
- `research.py`, `niche.txt`, `topics_auto.txt`: automatic topic research. `topics.txt` stays human-curated.
- `lessons.py`, `history.json`, `lessons.txt`: automatic learning loop. Judge complaints from first drafts are condensed weekly into <= 8 writing lessons that go into the writing prompt (data only). `qa.CANARY` is a deliberately bad product the judge must reject each run, or nothing is published (set `QA_CALIBRATE=0` to skip, tests do).
- Compliance: `qa.audit_gate()` (compliance reviewer LLM) fails any law, deadline or fee claim and any advice risk, with one rewrite; `qa.legal_problems()` flags legal wording; every PDF carries a general-information disclaimer; old products get an audit backlog pass. The routine's report marks a product Ready only after the audit, its own review and official-source checks (see `GUMROAD_TASK.md`).
- `pricing.py`: price recommendation from comparable Gumroad listings (median, 10% undercut, snapped to the only two price points the owner allows, CA$1.99 and CA$2.99; size-based fallback) and a cautious price review from views and sales. The routine does the research; the script does the arithmetic.
- `notion_template.py`: turns a product JSON into the pieces of a Notion template (rows word for word, database schemas, view). The weekly task builds Notion versions with the Notion connector under the owner's page "Gumroad templates" and lists each as its own Gumroad product, "(Notion Template)", delivered as a link. The `NOTION_TOKEN` GitHub secret exists but nothing uses it yet.
- `notify.py`: Discord reports through an incoming webhook (secret `DISCORD_WEBHOOK_URL`, never committed or printed). The weekly run posts its digest lines; `.github/workflows/report-to-discord.yml` forwards the owner's `Publish report` issues. No secret means no message; a Discord failure never breaks a run.
