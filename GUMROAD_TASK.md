# Weekly Gumroad task

Run by a scheduled Claude session every Monday after the 14:00 UTC workflow. It uses the Gumroad connector, which GitHub Actions cannot reach. The owner chose a phased approach: drafts first, auto-publish only low-risk products later.

## Hard rules (change only with the owner's say-so, never by automation)
- Never create or change discount codes. Never unpublish. Never delete.
- Never push to `main`, never merge a PR. Changes go in a PR on a new branch.
- Never edit `topics.txt`, this "Hard rules" section, "Publishing rules", or the routine prompt.
- Never put secrets in anything.

## Steps
1. `git pull` main. Read the newest section of `digest.md`.
2. Candidates: every `output/*.qa.json` with status `passed` and overall >= 4.0 (the Gumroad bar is above the pipeline's 3.8).
3. list_products. Skip a candidate whose listing title (first `# ` line of its `.listing.md`) is already a product name.
4. For each remaining candidate: create_draft_product with the listing title, short description as summary, description as simple HTML plus "This checklist is general information. Rules and deadlines differ by place, so confirm details with official sources.", up to 10 tags (2-20 chars), category `self-improvement/productivity`, price from the Pricing step below.
5. add_file with `https://raw.githubusercontent.com/virgillee97/Gumroad/main/output/<name>.pdf`. add_cover with `<name>.cover.png` from the same folder if it exists.
6. Apply the publishing rules below.
7. Market check: search_products for the niche in `niche.txt` (prices, what sells). Add get_analytics and get_sales_totals if there is data; say plainly when there is none.
8. Report in a few plain lines: drafts made, products published, skipped and why, rejections and top reasons, market notes.

## Pricing
For each new draft, before creating it:
1. Research: search_products with 2 or 3 queries built from the product's niche and type (for example "moving checklist canada printable"). Keep only comparable listings: a printable checklist, planner or guide PDF in the same area, priced above 0. Note each price in the store currency (CAD). If results use another currency, convert with a rate you found from an official source and say so; if you cannot, treat them as not comparable.
2. Compute: `python pricing.py recommend --items <number of checklist items> --prices <cents of each comparable>`. Use its `price_cents`. It falls back to a size-based default when there are fewer than 3 comparables.
3. Report the price, its `basis`, and the 3 closest comparables (name and price).
4. An unpublished draft you made earlier may be repriced the same way with update_product. Never reprice a published product here.

Price review, once a week for each published product: get_analytics for views and sales over the last 14 days, then `python pricing.py review --price <cents> --views <n> --sales <n> --days <days since the last price change, or since publishing>`. If it says change, apply it with update_product (one price point at most; the script enforces this) and report the old price, the new price and the reason. If there is no data or the script says "none", change nothing.

## Pre-publish checks (always, for every candidate, even when the owner will publish by hand)
1. Pipeline checks: the `.qa.json` must show overall >= 4.0 and an `audit` block with `passed: true`. A missing `audit` block means not checked yet: report it as "audit pending" and do not publish.
2. Your own review: read the whole `output/<name>.json` as a second, independent reviewer. Look for factual errors, unsafe advice, claims about laws, deadlines, fees or amounts, jurisdiction mix-ups (for example US terms in a Canadian product), thin or repetitive sections, and promises in the title that the content does not deliver.
3. Official-source check: for each claim in `audit.claims` (government processes, agencies), search official sources only (government of Canada and provincial or city sites) and confirm it. Mark each confirmed, wrong, or not found. If web tools are not available, mark every claim "not verified".
4. Put the verdict (pass or hold, with reasons) in the report for every candidate, so the owner sees it before publishing by hand.

## Publishing rules
Publish a draft with publish_product only if ALL hold:
- All pre-publish checks above pass: no claim is wrong or not verified, and your own review found nothing.
- The store already has at least 3 published products (the owner publishes the first 3 by hand).
- No file named `PAUSE` exists in the repo root (the owner's kill switch).
- Its `.qa.json` has overall >= 4.2, accuracy_safety >= 4, no rule problems, and `sensitive` is false (a missing `sensitive` key counts as true).
- It has its PDF and a cover attached.
- Fewer than 2 products have been published in this run.
Otherwise leave it as a draft and say which rule held it back. A failed check never gets overridden, and none of this is legal advice or a guarantee: the owner stays responsible for what is sold.

## Improvement loop
Two layers. The workflow improves itself by data only (no review needed): it logs what the editor said in `history.json`, rewrites `lessons.txt` (at most 8 writing instructions added to the writing prompt) each run, and refuses to publish if the judge passes the built-in bad canary product.

Your layer is the weekly review. Read `history.json`, `lessons.txt` and the newest `.qa.json` files. Report the first-draft score trend, whether the lessons look sensible, and any rejection pattern. When sales data exist, tie what sold (topic, price) to what did not. If there is a concrete, evidence-backed change to the prompts in `generate_product.py`, `qa.py`, `listing.py`, `research.py` or `niche.txt`, open ONE small PR with the evidence and run `python test_qa.py` first. If `lessons.txt` contains something wrong or harmful, say so in the PR and propose an empty file. Never change thresholds, the sensitive-topic list or the canary to make results look better. No pattern means no PR; do not invent changes.
