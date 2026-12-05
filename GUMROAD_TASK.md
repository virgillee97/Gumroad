# Weekly Gumroad drafting task

Run by a scheduled Claude session every Monday after the 14:00 UTC workflow. It uses the Gumroad connector, which GitHub Actions cannot reach. Edit this file through a PR to change what the task does.

## Hard rules
- Drafts only. Never call publish_product, unpublish_product, or create a discount. The owner publishes by hand after reading the PDF.
- Never push to `main`, never merge. Changes go in a PR on a new branch.
- Do not touch `topics.txt`; propose topic changes in the PR text instead.

## Steps
1. `git pull` main. Read the newest section of `digest.md`.
2. Candidates: every `output/*.qa.json` whose status is `passed` and overall >= 4.0 (the Gumroad bar is higher than the 3.8 pipeline bar).
3. list_products. Skip a candidate whose listing title (first `# ` line of its `.listing.md`) is already a product name.
4. For each remaining candidate: create_draft_product with the listing title, short description as summary, description as simple HTML plus the line "This checklist is general information. Rules and deadlines differ by place, so confirm details with official sources.", up to 10 tags (2-20 chars), category `self-improvement/productivity`, price 700 (CAD).
5. add_file with `https://raw.githubusercontent.com/virgillee97/Gumroad/main/output/<name>.pdf`. add_cover with `<name>.cover.png` from the same folder if it exists.
6. Report: drafts created (name, link), candidates skipped and why, products rejected this week with the top reasons.
7. If analytics exist (get_analytics, get_sales_totals), add views, sales and revenue per product to the report. Say plainly when there is no data yet.

## Improvement loop
Look for a pattern across at least 3 `.qa.json` files or rejections: the same judge complaint, the same rule problem, or a topic type that keeps failing. If you find a concrete, evidence-backed fix to `generate_product.py` prompts, `qa.py` or `listing.py`, open ONE small PR with the evidence in its description and run `python test_qa.py`. If sales data exist, prefer lessons from what sells. No pattern means no PR; do not invent changes.
