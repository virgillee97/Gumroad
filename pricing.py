#!/usr/bin/env python3
"""Price recommendations, kept in code so the weekly Claude routine does no arithmetic.

The routine collects comparable prices with Gumroad's search_products, then runs:
  python pricing.py recommend --items 36 --pages 4 --prices 499 799 999 1200
  python pricing.py review --price 99 --views 140 --sales 0 --days 20
Prices are cents in the store currency. Stdlib only.
"""
import argparse
import json
import statistics

POINTS = [99]  # owner's rule (2026-12-06): every product is CA$0.99, nothing else
MIN_COMPARABLES = 3
UNDERCUT = 0.9          # a new seller with no reviews prices a little under the market
COMPARABLE_RANGE = (100, 5000)  # ignore free listings and big premium bundles
SMALL_PAGES = 5
MIN_VIEWS, MIN_DAYS, RAISE_CONVERSION = 100, 14, 0.08


def snap(cents: float) -> int:
    return min(POINTS, key=lambda p: (abs(p - cents), p))


def step(price: int, direction: int) -> int:
    """Move one price point up (+1) or down (-1), staying inside the allowed range."""
    i = POINTS.index(snap(price)) + direction
    return POINTS[max(0, min(len(POINTS) - 1, i))]


def fallback(items: int, pages: int = 0) -> int:
    small = items < 30 or 0 < pages <= SMALL_PAGES
    return POINTS[0] if small else POINTS[-1]


def recommend(prices: list, items: int, pages: int = 0) -> dict:
    comps = [p for p in prices if COMPARABLE_RANGE[0] <= p <= COMPARABLE_RANGE[1]]
    if len(comps) < MIN_COMPARABLES:
        return {"price_cents": fallback(items, pages), "basis": "fallback (too few comparables)",
                "comparables": len(comps)}
    median = statistics.median(comps)
    price = snap(median * UNDERCUT)
    while price > 2 * median and price > POINTS[0]:  # never far above the market
        price = step(price, -1)
    if items < 24 or 0 < pages <= SMALL_PAGES:  # small product: one point under the market
        price = step(price, -1)
    elif items >= 60:
        price = step(price, +1)
    return {"price_cents": price, "basis": f"median {int(median)} of {len(comps)} comparables",
            "comparables": len(comps)}


def review(price: int, views: int, sales: int, days_since_change: int) -> dict:
    """Adjust a live price by at most one point, only with enough data and time."""
    if days_since_change < MIN_DAYS or views < MIN_VIEWS:
        return {"price_cents": price, "change": "none", "why": "not enough data yet"}
    if sales == 0:
        new = step(price, -1)
        return {"price_cents": new, "change": "down" if new != price else "none",
                "why": f"{views} views, no sales"}
    if sales / views >= RAISE_CONVERSION:
        new = step(price, +1)
        return {"price_cents": new, "change": "up" if new != price else "none",
                "why": f"conversion {sales / views:.0%}"}
    return {"price_cents": price, "change": "none", "why": "conversion in the normal range"}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("recommend")
    r.add_argument("--items", type=int, required=True)
    r.add_argument("--pages", type=int, default=0, help="PDF page count, 0 if unknown")
    r.add_argument("--prices", type=int, nargs="*", default=[])
    v = sub.add_parser("review")
    v.add_argument("--price", type=int, required=True)
    v.add_argument("--views", type=int, required=True)
    v.add_argument("--sales", type=int, required=True)
    v.add_argument("--days", type=int, required=True)
    a = ap.parse_args()
    print(json.dumps(recommend(a.prices, a.items, a.pages) if a.cmd == "recommend"
                     else review(a.price, a.views, a.sales, a.days)))
