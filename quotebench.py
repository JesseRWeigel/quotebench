"""QuoteBench: leakage-safe, synthetic fixed-price estimates. Python 3.10+, stdlib."""
import argparse
from dataclasses import dataclass, replace
import json
import math
import random
from statistics import median

@dataclass(frozen=True)
class Quote:
    deal_id: int
    quoted: int
    work: tuple[tuple[str, int], ...]
    complexity: bool

@dataclass(frozen=True)
class Closed:
    deal_id: int
    posted: int
    hours: tuple[tuple[str, float], ...]  # includes out-of-scope effort under a separate key

RATES = {"discovery": 10, "integration": 18, "delivery": 12, "training": 5}
COVERAGE = .80
HOURLY_COST = 100
TARGET_MARGIN = .25

def make_data(seed=27, n=280, scenario="structured"):
    """Only the generator knows these rates. Fitters receive dated proposal and ledger rows."""
    r = random.Random(seed)
    quotes, closed = [], []
    for i in range(n):
        work = [("discovery", r.randint(1, 3))]
        for kind, chance, hi in [("integration", .7, 6), ("delivery", .85, 5), ("training", .7, 4)]:
            if r.random() < chance:
                work.append((kind, r.randint(1, hi)))
        if i >= 200 and r.random() < .13:
            work.append(("migration", r.randint(1, 4)))
        complex_ = r.random() < .32
        common = r.lognormvariate(-.020, .20)
        actual = tuple((k, round(unit * (RATES.get(k, 32) if scenario == "structured" else 12)
                         * common * (1.45 if complex_ and scenario == "structured" else 1)
                         * r.lognormvariate(-.008, .13), 2)) for k, unit in work)
        if r.random() < .16:
            actual += (("scope_change", round(r.uniform(4, 40), 2)),)
        quotes.append(Quote(i, i * 3, tuple(work), complex_))
        closed.append(Closed(i, i * 3 + r.randint(9, 42), actual))
    return quotes, closed

def total(c):
    return sum(h for _, h in c.hours)

def estimate(q, history, method):
    if not history:
        raise ValueError("Need at least one posted historical deal")
    if method == "historical":
        return median(total(c) for _, c in history), False
    if method == "units":
        all_rates = [total(c) / sum(u for _, u in h.work) for h, c in history]
        return sum(u for _, u in q.work) * median(all_rates), False
    by_key, by_kind, pooled = {}, {}, []
    for prior, outcome in history:
        actuals = dict(outcome.hours)
        for kind, units in prior.work:
            if kind in actuals:
                rate = actuals[kind] / units
                by_key.setdefault((kind, prior.complexity), []).append(rate)
                by_kind.setdefault(kind, []).append(rate)
                pooled.append(rate)
    guess, sparse = 0., False
    for kind, units in q.work:
        exact = by_key.get((kind, q.complexity), [])
        generic = by_kind.get(kind, [])
        if len(exact) >= 6:
            rate = median(exact)
        else:
            sparse = True
            rate = median(generic or pooled)
        guess += rate * units
    return guess, sparse

def cutoff(history, day):
    return [(q,c) for q,c in history if q.quoted < day and c.posted < day]

def run(quotes, ledger, method, split=100):
    """Rolling predictions; archived calibration residuals become usable only at actuals posting."""
    by_id = {x.deal_id: x for x in ledger}
    if len(by_id) != len(ledger) or len({q.deal_id for q in quotes}) != len(quotes):
        raise ValueError("Duplicate deal identifiers")
    pairs = [(q, by_id[q.deal_id]) for q in quotes if q.deal_id in by_id]
    if any(c.posted <= q.quoted for q,c in pairs):
        raise ValueError("An outcome cannot precede its quote")
    archive, predictions = [], []
    for index, q in enumerate(sorted(quotes, key=lambda x: (x.quoted, x.deal_id))):
        if index < 25:
            continue
        past = cutoff(pairs, q.quoted)
        point, sparse = estimate(q, past, method)
        residuals = sorted(total(c)/p for _,c,p in archive if c.posted < q.quoted)
        rank = math.ceil((len(residuals) + 1) * COVERAGE)
        # A small calibration set is explicitly sent for review, not called a calibrated bound.
        upper = point * max(1, residuals[rank-1]) if len(residuals) >= 20 and rank <= len(residuals) else None
        flags = []
        if sparse: flags.append("thin task history")
        if upper is None: flags.append("insufficient calibration")
        elif upper / point >= 1.40: flags.append("wide reserve")
        if index >= split:
            predictions.append(dict(deal=q.deal_id, point=round(point, 6), upper=round(upper, 6) if upper is not None else None,
                                    review=flags, history=len(past), calibration=len(residuals)))
        if q.deal_id in by_id:
            archive.append((q, by_id[q.deal_id], point))
    return predictions

def summarize(predictions, ledger):
    hours = {c.deal_id:total(c) for c in ledger}
    pairs = [(p,hours[p["deal"]]) for p in predictions if p["deal"] in hours]
    bounded = [(p,h) for p,h in pairs if p["upper"] is not None]
    avg = lambda vals: round(sum(vals)/len(vals), 4) if vals else None
    return dict(n=len(pairs), mae_hours=avg([abs(p["point"]-h) for p,h in pairs]),
                upper_coverage=avg([h <= p["upper"] for p,h in bounded]),
                upper_hours=avg([p["upper"] for p,h in bounded]),
                point_quote_below_cost=avg([h > p["point"]/(1-TARGET_MARGIN) for p,h in pairs]),
                risk_quote_below_cost=avg([h > p["upper"]/(1-TARGET_MARGIN) for p,h in bounded]),
                review_share=avg([bool(p["review"]) for p,h in pairs]),
                review_overrun=avg([h > p["upper"] for p,h in bounded if p["review"]]),
                clear_overrun=avg([h > p["upper"] for p,h in bounded if not p["review"]]))

def quote_price(prediction):
    """Illustrative currency-neutral role rate; null means no calibrated suggestion."""
    upper = prediction["upper"]
    return math.ceil(upper * HOURLY_COST/(1-TARGET_MARGIN)) if upper is not None else None

def tests():
    q,c=make_data()
    target=q[180].quoted
    original=run(q,c,"task")
    edited=[replace(x,hours=(("delivery", 90000),)) if x.posted >= target else x for x in c]
    changed=run(q,edited,"task")
    assert [x for x in original if q[x["deal"]].quoted<=target] == [x for x in changed if q[x["deal"]].quoted<=target], "Future/equal-time labels changed an earlier estimate"
    hidden=[x for x in c if x.posted < target]
    assert [x for x in original if q[x["deal"]].quoted<=target] == [x for x in run(q,hidden,"task") if q[x["deal"]].quoted<=target], "Missing future labels changed earlier forecasts"
    assert original == run(list(reversed(q)),list(reversed(c)),"task"), "Input order changes predictions"
    first=run(q,c,"task",split=25)[0]
    assert first["upper"] is None and quote_price(first) is None and "insufficient calibration" in first["review"]
    migration_deals=[p for p in original if "migration" in dict(q[p["deal"]].work) and p["deal"] < 220]
    assert migration_deals and all("thin task history" in p["review"] for p in migration_deals), "Novel work was not flagged"
    assert quote_price({"upper":75})==10000
    assert all(p["upper"] is None or p["upper"]>=p["point"] for p in original)
    print("7 checks passed: availability boundary; missing future labels; input order; sparse calibration; novel tasks; pricing; reserve monotonicity.")

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--scenario",choices=["structured","flat"],default="structured")
    ap.add_argument("--seed",type=int,default=27)
    ap.add_argument("--test",action="store_true")
    ap.add_argument("--details",action="store_true")
    args=ap.parse_args()
    if args.test:
        tests()
        return
    q,c=make_data(args.seed,scenario=args.scenario)
    details={m:run(q,c,m) for m in ["historical","units","task"]}
    report={"scenario":args.scenario,"seed":args.seed,"total_deals":len(q),"holdout_first_deal":100,
            "upper_target":COVERAGE,"target_margin":TARGET_MARGIN,
            "metrics":{m:summarize(p,c) for m,p in details.items()}}
    if args.details:
        report["predictions"]={m:[dict(p,illustrative_price=quote_price(p)) for p in ps] for m,ps in details.items()}
    print(json.dumps(report,indent=2))

if __name__=="__main__":
    main()
