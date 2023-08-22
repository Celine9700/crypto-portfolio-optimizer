"""A second, slower ledger written separately from src/ledger.cpp, using exact decimals and a different method.

The C++ book settles futures into cash each day and adds up daily gains. This one never settles. It keeps the cash that
each trade and funding payment moved, then values what is left: equity = capital + cash flows + holdings at current prices.
The futures wallet is likewise rebuilt from entry prices. If both agree to the last unit, neither has a private mistake.
"""
from collections import defaultdict
from decimal import Decimal as D, getcontext

getcontext().prec = 60
SMALL = D("1e-8")
UNIT = D("1e-22")


def replay(lines, maintenance):
    capital = None
    quantity = defaultdict(D)
    spot_flow, perp_flow = defaultdict(D), defaultdict(D)     # minus what was paid for what is now held
    price, high = {}, {}
    paid = dict(funding=D(0), fee=D(0), spread=D(0), impact=D(0), penalty=D(0))
    traded = held = wallet_flows = topped = D(0)
    base, base_quantity, shortfalls, days = {}, {}, 0, []

    def totals():
        spot = sum((spot_flow[c] + q * price[c][0] for c, q in quantity.items() if c in price), D(0))
        perp = sum((perp_flow[c] - q * price[c][1] for c, q in quantity.items() if c in price), D(0))
        return dict(spot=spot, perp=perp, **paid)

    before = totals()
    for line in lines:
        kind, *fields = line.split()
        n = [int(x) for x in fields]
        if kind == "C":
            capital = n[0] * SMALL
        elif kind == "V":
            price[n[1]] = (n[2] * SMALL, n[3] * SMALL)
        elif kind == "F":
            amount = quantity[n[1]] * (n[2] * SMALL) * (n[3] * SMALL)
            paid["funding"] += amount
            wallet_flows += amount
        elif kind == "T":
            coin, q = n[1], D(n[2]).scaleb(-6)
            legs = n[3] * SMALL, n[4] * SMALL
            price[coin] = legs
            size = [abs(q) * p for p in legs]
            for name, (i, j) in dict(fee=(5, 6), spread=(7, 8), impact=(9, 10), penalty=(11, 11)).items():
                paid[name] -= size[0] * n[i] * SMALL + size[1] * n[j] * SMALL
            quantity[coin] += q
            spot_flow[coin] -= q * legs[0]
            perp_flow[coin] += q * legs[1]
            traded += sum(size)
        elif kind == "R":
            now = totals()
            held = sum((q * price[c][0] for c, q in quantity.items() if c in price), D(0))
            wallet_start = capital + sum(now.values()) - held
            wallet_flows = D(0)
            base = {c: price[c][1] for c in quantity if c in price}
            high = dict(base)
        elif kind == "M":
            high[n[1]] = n[2] * SMALL
        elif kind == "H":
            left = wallet_start + wallet_flows - sum((quantity[c] * (high[c] - base[c]) for c in base), D(0))
            needed = sum((quantity[c] * high[c] for c in base), D(0)) * maintenance * SMALL
            if left < needed:
                shortfalls += 1
                topped += needed - left
                wallet_flows += needed - left
        elif kind == "E":
            now = totals()
            equity = capital + sum(now.values())
            days.append([n[0], equity, *(now[k] - before[k] for k in now), traded, held, shortfalls, topped])
            before, traded, topped, shortfalls = now, D(0), D(0), 0
        else:
            raise ValueError(line)
    return days


def as_text(days):
    """The same whole-number format that the C++ program prints."""
    whole = lambda v: str(int((v / UNIT).to_integral_exact()))
    return ["D " + " ".join([str(t), *(whole(v) for v in values[:-2]), str(values[-2]), whole(values[-1])]) for t, *values in days]
