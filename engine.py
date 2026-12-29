"""Paper-trading engine for NSE stocks. Virtual money only: it never contacts a broker.

python engine.py            run now (the first run of a day also refreshes the rankings)
python engine.py --reset    start again from the seed capital
python engine.py --rebuild  after a rule change: sell what is outside the new top list and buy that list
python engine.py --test-email   send all three emails to RECIPIENT_EMAIL only

Rules live in config.json. Everything the engine knows is in data/state.json.
"""
import io, json, logging, math, sys, time, urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import yfinance as yf

import mailer
import news
import sectors
from agents import Manager

logging.getLogger("yfinance").setLevel(logging.CRITICAL)
HERE = Path(__file__).parent
STATE, UNIVERSE = HERE / "data/state.json", HERE / "data/universe.csv"
C = json.loads((HERE / "config.json").read_text())
IST = ZoneInfo("Asia/Kolkata")
INDEX = "^CRSLDX"  # Nifty 500


# ---------- prices ----------
def universe():
    """NSE main-board list. Falls back to the saved copy if NSE refuses the request."""
    try:
        req = urllib.request.Request("https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv",
                                     headers={"User-Agent": "Mozilla/5.0"})
        u = pd.read_csv(io.StringIO(urllib.request.urlopen(req, timeout=30).read().decode()))
        u.columns = [c.strip() for c in u.columns]
        u = u[["SYMBOL", "NAME OF COMPANY", "SERIES"]].set_axis(["symbol", "name", "series"], axis=1)
        if len(u) > 1500:
            u.to_csv(UNIVERSE, index=False)
    except Exception as e:
        print("NSE list unavailable, using the saved copy:", e)
    u = pd.read_csv(UNIVERSE, keep_default_na=False)
    return u[u.series.str.strip() == "EQ"].set_index("symbol")["name"]  # EQ only: no trade-to-trade stocks


def download(tickers, **kw):
    parts = []
    for i in range(0, len(tickers), 80):
        for attempt in range(3):
            try:
                d = yf.download(tickers[i:i + 80], progress=False, threads=8, auto_adjust=False, **kw)
                if len(d):
                    parts.append(d)
                    break
            except Exception as e:
                print("retry", i, e)
            time.sleep(5 * (attempt + 1))
    if not parts:
        return pd.DataFrame()
    d = pd.concat(parts, axis=1)
    return d.loc[:, ~d.columns.duplicated()]


def clean(adj):
    """Daily returns with unadjusted splits and impossible jumps set to zero."""
    r = adj.ffill(limit=10).pct_change(fill_method=None)
    ratio = 1 + r
    split = np.zeros(r.shape, bool)
    for q in (1/2, 1/3, 1/4, 1/5, 1/10, 2/3, 3/4, 3/5, 2/5, 1/6, 1/15, 1/20):
        split |= ((ratio / q - 1).abs() < 0.06).values
    r = r.mask((r < -0.24) & split, 0.0)
    return r.mask(r > 0.45, 0.0)


def rank_market(today, keep=()):
    """Score every eligible stock on closes up to yesterday."""
    names = universe()
    tick = [s + ".NS" for s in names.index]
    d = download(tick, start=(today - timedelta(days=560)).isoformat())
    if d.empty:
        raise RuntimeError("No price history received")
    d = d[d.index.date < today]
    strip = lambda x: x.rename(columns=lambda c: c[:-3])
    adj, close, high, vol = (strip(d[k]) for k in ("Adj Close", "Close", "High", "Volume"))
    good = adj.notna().sum(axis=1) > 0.5 * adj.shape[1]  # drop holiday stubs
    adj, close, high, vol = (x[good] for x in (adj, close, high, vol))
    if adj.shape[1] < 0.7 * len(names) or adj.iloc[-1].notna().mean() < 0.7:
        raise RuntimeError("Price history is incomplete")
    r = clean(adj)
    F = (1 + r.fillna(0)).cumprod().where(adj.ffill(limit=10).notna())
    H = F * (high / close).clip(1, 1.25)
    last = F.iloc[-1]
    hist = adj.notna().sum()
    tv = (close * vol / 1e7).fillna(0).tail(60).median()
    vola = r.tail(120).std() * math.sqrt(252)
    m12 = F.iloc[-22] / F.iloc[-253] - 1
    m6, m3, y1 = last / F.iloc[-127] - 1, last / F.iloc[-64] - 1, last / F.iloc[-253] - 1
    ma50, ma200 = F.tail(50).mean(), F.tail(200).mean()
    below = last / H.tail(250).max() - 1
    price = close.ffill().iloc[-1]
    ok = (hist >= 250) & (tv >= C["min_traded_value_cr"]) & (price >= C["min_price"]) & adj.iloc[-1].notna()
    score = (m6.where(ok).rank(pct=True) + m12.where(ok).rank(pct=True)).rank(pct=True)
    t = pd.DataFrame(dict(name=names, score=score, price=price, m3=m3, m6=m6, m12=m12, y1=y1, below=below, vol=vola, tv=tv,
                          up=(last > ma200) & (ma50 > ma200), above200=last > ma200, ok=ok))
    t = t[t.ok].sort_values("score", ascending=False)
    idx = yf.download(INDEX, period="2y", progress=False, auto_adjust=True)["Close"].iloc[:, 0].dropna()
    idx = idx[idx.index.date < today]
    if len(idx) < 200 or (today - idx.index[-1].date()).days > 7:
        raise RuntimeError("Nifty 500 history is stale")
    gap = float(idx.iloc[-1] / idx.tail(200).mean() - 1)
    t["buy"] = t.up & (t.below > -C["max_below_52w_high"]) & (t.vol < C["max_volatility"]) \
        & (t.m6 < C["max_gain_6m"]) & (t.m3 < C["max_gain_3m"]) & ~t.index.isin(C["never_buy"])
    near = [x for x in dict.fromkeys(list(t[t.buy].head(60).index) + list(keep)) if x in r.columns]
    cor = r[near].tail(120).corr(min_periods=61)
    alike = {x: [y for y in near if y != x and cor.at[x, y] > C["hedger_lookalike_correlation"]] for x in near}
    return t, gap, dict(breadth=round(float(t.above200.mean()), 4), alike=alike, listed=len(names), priced=int(adj.shape[1]), eligible=len(t), buyable=int(t.buy.sum()),
                        asof=str(adj.index[-1].date()), closes=close.ffill().iloc[-1])


def quotes(symbols, today):
    """Latest traded price today, with the day's range. Symbols without a trade today are left out."""
    out = {}
    if not symbols:
        return out
    d = download([s if s[0] == "^" else s + ".NS" for s in symbols], period="1d", interval="5m")
    for s in symbols:
        t = s if s[0] == "^" else s + ".NS"
        try:
            c = d["Close"][t].dropna()
            c.index = c.index.tz_convert(IST)
            c = c[c.index.date == today]
            if len(c):
                out[s] = dict(p=float(c.iloc[-1]), hi=float(d["High"][t].max()), lo=float(d["Low"][t].min()),
                              at=c.index[-1].strftime("%H:%M"))
        except KeyError:
            pass
    return out


# ---------- money ----------
def charges(amount, side):
    """Zero-brokerage delivery trade: STT, exchange and SEBI fees, GST, stamp duty, depository fee."""
    exch = amount * 0.0000307
    return amount * 0.001 + exch * 1.18 + (amount * 0.00015 if side == "BUY" else 15.93)


def value(S):
    return S["cash"] + sum(p["qty"] * p["last"] for p in S["positions"].values())


def company_facts(sym):
    """Industry and latest quarter against the same quarter a year earlier. Context only: no rule uses these."""
    out, cr, pc = [], lambda x: f"₹{x / 1e7:,.0f} crore", lambda x: f"{'up' if x >= 0 else 'down'} {abs(x):.0%}"
    try:
        hit = [x for x in yf.Search(sym + ".NS", max_results=3, news_count=0).quotes if x.get("symbol") == sym + ".NS"]
        if hit and hit[0].get("industry"):
            out.append(f"Industry: {hit[0]['industry']}.")
    except Exception as e:
        print("no industry for", sym, type(e).__name__)
    try:
        q = yf.Ticker(sym + ".NS").quarterly_income_stmt
        now = q.columns[0]
        old = next((c for c in q.columns if 350 <= (now - c).days <= 380), None)
        bits = []
        for label, row in (("sales", "Total Revenue"), ("profit", "Net Income")):
            if old is None or row not in q.index or pd.isna(q.loc[row, now]) or pd.isna(q.loc[row, old]):
                continue
            n, o = float(q.loc[row, now]), float(q.loc[row, old])
            if n < 0:
                bits.append(f"{label} was a loss of {cr(-n)}")
            elif o <= 0:
                bits.append(f"{label} {cr(n)}, after a loss a year earlier")
            else:
                bits.append(f"{label} {cr(n)}, {pc(n / o - 1)} on a year earlier")
        if bits:
            out.append(f"Quarter to {now:%B %Y}: {'; '.join(bits)}.")
    except Exception as e:
        print("no quarterly results for", sym, type(e).__name__)
    return " ".join(out)


def blurb(p, G):
    high = "at its 52-week high" if p["below"] > -0.005 else f"{-p['below']:.0%} below its 52-week high"
    return (f"Ranked {p['pos']} of the {G['buyable']} stocks that passed every buy rule. Up {p['m6']:.0%} in 6 months and {p['y1']:.0%} in a year: "
            f"fast growth, but not yet doubled in 6 months. It is {high} and above its 200-day average. " + company_facts(p["sym"])).strip()


def buy(S, p, q, amount, now):
    sym, name, prev, G = p["sym"], p["name"], p["price"], S["signals"]
    why = f"No. {p['pos']} on the buy list, {p['m6']:+.0%} in 6 months, {abs(p['below']):.0%} below high"
    px = q["p"] * (1 + C["slippage"])
    if q["p"] >= prev * 1.045 and q["p"] >= q["hi"] * 0.9995:
        return note(S, now, "SKIP", f"{name}: near its upper circuit, no sellers likely", sym)
    qty = int(min(amount, S["cash"] * 0.998) / (px * 1.0013))
    if qty * px < 20000:
        return
    fee = charges(qty * px, "BUY")
    S["cash"] -= qty * px + fee
    S["fees"] += fee
    text = blurb(p, G)
    S["positions"][sym] = dict(blurb=text, name=name, qty=qty, buy=round(px, 2), cost=round(qty * px + fee, 2), date=str(now.date()),
                               peak=q["p"], last=q["p"], prev=prev, why=why)
    S["trades"].append(dict(t=now.isoformat(timespec="minutes"), side="BUY", sym=sym, name=name, qty=qty,
                            price=round(px, 2), fee=round(fee, 2), why=why, blurb=text))
    print("BUY ", sym, qty, round(px, 2), why)


def sell(S, sym, q, why, now):
    p = S["positions"][sym]
    if q["p"] <= p["prev"] * 0.955 and q["p"] <= q["lo"] * 1.0005:
        p["exit"] = why  # a sale that could not happen is retried at the next run
        return note(S, now, "WAIT", f"{p['name']}: wants to sell but is near its lower circuit, will retry", sym)
    px = q["p"] * (1 - C["slippage"])
    fee = charges(p["qty"] * px, "SELL")
    net = p["qty"] * px - fee
    S["cash"] += net
    S["fees"] += fee
    pnl = net + p.get("div", 0) - p["cost"]
    S["trades"].append(dict(t=now.isoformat(timespec="minutes"), side="SELL", sym=sym, name=p["name"], qty=p["qty"],
                            price=round(px, 2), fee=round(fee, 2), why=why, pnl=round(pnl, 2),
                            pct=round(pnl / p["cost"] * 100, 2), days=(now.date() - datetime.fromisoformat(p["date"]).date()).days))
    S["sold"][sym] = str(now.date())
    del S["positions"][sym]
    print("SELL", sym, round(px, 2), why, round(pnl))


def add(S, sym, q, amount, why, now):
    """Put more money into a stock already held."""
    p = S["positions"][sym]
    px = q["p"] * (1 + C["slippage"])
    if q["p"] >= p["prev"] * 1.045 and q["p"] >= q["hi"] * 0.9995:
        return False
    qty = int(min(amount, S["cash"] * 0.998) / (px * 1.0013))
    if qty * px < 20000:
        return False
    fee = charges(qty * px, "BUY")
    S["cash"] -= qty * px + fee
    S["fees"] += fee
    p["buy"] = round((p["buy"] * p["qty"] + px * qty) / (p["qty"] + qty), 2)
    p["qty"], p["cost"] = p["qty"] + qty, round(p["cost"] + qty * px + fee, 2)
    S["trades"].append(dict(t=now.isoformat(timespec="minutes"), side="BUY", sym=sym, name=p["name"], qty=qty, part=True,
                            price=round(px, 2), fee=round(fee, 2), why=why))
    print("ADD ", sym, qty, round(px, 2), why)
    return True


def trim(S, sym, q, share, why, now):
    """Sell part of a holding and keep the rest."""
    p = S["positions"][sym]
    qty = int(p["qty"] * share)
    px = q["p"] * (1 - C["slippage"])
    if qty * px < 20000 or (q["p"] <= p["prev"] * 0.955 and q["p"] <= q["lo"] * 1.0005):
        return
    part = qty / p["qty"]
    fee, cost, div = charges(qty * px, "SELL"), p["cost"] * part, p.get("div", 0) * part
    pnl = qty * px - fee + div - cost
    S["cash"] += qty * px - fee
    S["fees"] += fee
    p["qty"], p["cost"] = p["qty"] - qty, round(p["cost"] - cost, 2)
    if div:
        p["div"] -= div
    S["trades"].append(dict(t=now.isoformat(timespec="minutes"), side="SELL", sym=sym, name=p["name"], qty=qty, part=True, price=round(px, 2),
                            fee=round(fee, 2), why=why, pnl=round(pnl, 2), pct=round(pnl / cost * 100, 2),
                            days=(now.date() - datetime.fromisoformat(p["date"]).date()).days))
    print("TRIM", sym, qty, round(px, 2), why)


def record(S, now, d):
    """Keep the agents' arguments, once a day for the same stock and ruling."""
    D = S.setdefault("desk", [])
    if not any(x["t"][:10] == str(now.date()) and x["sym"] == d["sym"] and x["manager"] == d["manager"] for x in D):
        D.append(dict(t=now.isoformat(timespec="minutes"), **d))
    S["desk"] = D[-120:]


def note(S, now, kind, text, sym=None):
    S["log"].append(dict(t=now.isoformat(timespec="minutes"), kind=kind, text=text, sym=sym))
    print(kind, text)


def corporate_actions(S, now):
    """Apply splits and bonuses to share counts, and credit dividends, for ex-dates since the last check."""
    for sym, p in S["positions"].items():
        since = datetime.fromisoformat(p.get("ca", p["date"])).date()
        try:
            a = yf.Ticker(sym + ".NS").actions
            a = a[(a.index.date > since) & (a.index.date <= now.date())]
        except Exception as e:
            print("actions unavailable", sym, e)
            continue
        for _, x in a.iterrows():
            if x.get("Dividends", 0) > 0:
                amt = p["qty"] * float(x["Dividends"])
                S["cash"] += amt
                p["div"] = p.get("div", 0) + amt
                note(S, now, "DIVIDEND", f"{p['name']}: ₹{amt:,.0f} received", sym)
            f = float(x.get("Stock Splits", 0) or 0)
            if f > 0 and f != 1:
                p["qty"] = int(p["qty"] * f)
                for k in ("buy", "peak", "last", "prev"):
                    p[k] /= f
                note(S, now, "SPLIT", f"{p['name']}: share count multiplied by {f:g}", sym)
        p["ca"] = str(now.date())


# ---------- one run ----------
def new_state(now):
    return dict(started=str(now.date()), seed=C["seed_capital"], cash=float(C["seed_capital"]), fees=0.0, positions={},
                trades=[], log=[], sold={}, equity=[], signals=None, runs=[])


def run(now=None, rebuild=False):
    now = now or datetime.now(IST)
    today = now.date()
    S = json.loads(STATE.read_text()) if STATE.exists() else new_state(now)
    if now.weekday() > 4 or now.strftime("%H:%M") < "09:20":
        print("Market closed, nothing to do")
        return S, []
    slot = "morning" if now.hour * 60 + now.minute < 690 else "midday" if now.hour * 60 + now.minute < 840 else "afternoon" if now.hour * 60 + now.minute <= 930 else "close"
    if not rebuild and any(r["date"] == str(today) and r["slot"] == slot for r in S["runs"]):
        print("Already ran the", slot, "slot today")
        return S, []
    iq = quotes([INDEX], today).get(INDEX)
    if not iq:
        print("No index trades today: holiday or feed down")
        return S, []
    if rebuild:
        if slot == "close" or not S["positions"]:
            raise SystemExit("Rebuild works only while the market is open and stocks are held")
        slot = "rebuild"
    if slot == "close":
        close_day(S, now, iq["p"])
        return S, []
    first = rebuild or not S["signals"] or "breadth" not in S["signals"] or S["signals"]["date"] != str(today)
    n0 = len(S["trades"])
    if first:
        t, gap, info = rank_market(today, list(S["positions"]))
        closes, alike = info.pop("closes"), info.pop("alike")
        corporate_actions(S, now)
        for sym, p in S["positions"].items():
            if sym in closes.index and pd.notna(closes[sym]):
                p["prev"] = float(closes[sym])
                p["peak"] = max(p["peak"], p["prev"]) if p["date"] < str(today) else p["peak"]
        num = lambda x: None if pd.isna(x) else round(float(x), 4)
        S["signals"] = dict(date=str(today), gap=round(gap, 4), healthy=gap > 0, **info,
                            picks=[dict(sym=s, name=r["name"], pos=i, moves_with=alike.get(s, []), **{k: num(r[k]) for k in ("score", "price", "m3", "m6", "m12", "y1", "below", "vol", "tv")})
                                   for i, (s, r) in enumerate(t[t.buy].head(60).iterrows(), 1)],
                            held={s: dict(score=num(t.score.get(s)), above200=bool(t.above200.get(s, False)), seen=s in t.index)
                                  for s in S["positions"]})
        note(S, now, "SCAN", f"{info['listed']} NSE stocks checked, {info['eligible']} tradeable, {info['buyable']} pass every buy rule")
    G = S["signals"]
    if first or "seen" not in S:
        find_alerts(S, now)
    keep = {p["sym"] for p in G["picks"][:C["positions"]]}
    if rebuild:
        S["seen"] = {s: str(today) for s in list(keep) + list(S.get("seen", {}))}  # a rule change is not a new discovery
        S["alerts"] = [a for a in S["alerts"] if a["mailed"]]
    picks = [p for p in G["picks"] if p["sym"] not in S["positions"]]
    Q = quotes(list(S["positions"]) + [p["sym"] for p in picks[:35]], today)

    N = news.load(today, S["positions"])
    if N and S.get("news", {}).get("date") != N["date"]:
        note(S, now, "NEWS", N["summary"] or "Morning news reviewed")
    S["news"] = N or S.get("news")

    # 1. exits
    for sym in list(S["positions"]):
        p, q = S["positions"][sym], Q.get(sym)
        if not q:
            note(S, now, "WAIT", f"{p['name']}: no trade seen today, holding", sym)
            continue
        p["last"], p["at"] = q["p"], q["at"]
        h = G["held"].get(sym, dict(score=1, above200=True, seen=True))
        gain, off = q["p"] / p["buy"] - 1, q["p"] / p["peak"] - 1
        why = None
        if gain < -C["stop_loss"]:
            why = f"Stop loss: {gain:+.1%} from buy price"
        elif off < -C["trailing_stop"]:
            why = f"Trailing stop: {off:+.1%} from its peak"
        elif not G["healthy"]:
            why = "Market exit: Nifty 500 is below its 200-day average"
        elif h["seen"] and not h["above200"]:
            why = "Trend broken: below its 200-day average"
        elif h["score"] is not None and h["score"] < C["sell_below_rank"]:
            why = f"Lost strength: rank fell to {h['score']:.0%}"
        if rebuild and not why and sym not in keep:
            why = "Rule change: not on the new top list"
        why = why or p.get("exit")
        story = N["stocks"].get(sym) if N else None
        if not why and story and story["call"] == "sell":
            why = "Manager, on the news: " + story["why"]
            record(S, now, dict(sym=sym, name=p["name"], scout="Hold. The price trend is intact.", hedger="No sell rule has been hit.", manager="Sell on the news. " + story["why"], winner="Manager"))
        if why:
            sell(S, sym, q, why, now)

    # 2. the three agents
    total = value(S)
    if first or "peak_value" not in S:
        S["peak_value"] = max(S.get("peak_value", max([S["seed"]] + [e["v"] for e in S["equity"]])) * 0.9996, total)
    boss = Manager(C)
    mood = S["mood"] = boss.mood(S, total, N)
    cooling = lambda sym: sym in S["sold"] and (today - datetime.fromisoformat(S["sold"][sym]).date()).days < C["cooldown_days"]
    M = C.get("mandate") if C.get("mandate") and C["mandate"]["start"] <= str(today) <= C["mandate"]["until"] else None
    S["mandate"] = M
    stories = N["stocks"] if N else {}
    sector = sectors.lookup(list(S["positions"]) + [p["sym"] for p in G["picks"]]) if M else {}
    if M and G["healthy"] and not rebuild:
        moves = sum(t["t"][:10] == str(today) and t["side"] == "SELL" and "Hedger rebalance" in t["why"] for t in S["trades"])
        for sym, g, n in boss.hedger.crowded_sectors(S, sector, M["max_per_sector"]):
            if moves >= M["max_moves_a_day"] or sym not in Q:
                continue
            name = S["positions"][sym]["name"]
            sell(S, sym, Q[sym], f"Hedger rebalance: {n} {g} stocks held, limit {M['max_per_sector']}", now)
            if sym not in S["positions"]:
                moves += 1
                record(S, now, dict(sym=sym, name=name, scout="Hold. It is still climbing.", hedger=f"Sell. We hold {n} {g} stocks and this is the weakest.",
                                    manager="Sold. The Hedger leads the rebalance this week.", winner="Hedger"))
        S["bold"] = boss.hedger.bold(S, sector, stories, M)
        for sym in S["bold"]:
            p = S["positions"].get(sym)
            if p and sym in Q:
                w = p["qty"] * p["last"] / total
                if w < M["bold_size"] * 0.9 and add(S, sym, Q[sym], (M["bold_size"] - w) * total, f"Hedger bold bet: raised from {w:.1%} towards {M['bold_size']:.0%} of the portfolio", now):
                    record(S, now, dict(sym=sym, name=p["name"], scout="Agreed. Put more into the strongest stocks.", hedger=f"Raise it from {w:.1%} to about {M['bold_size']:.0%}.",
                                        manager="Approved as one of this week's bold bets.", winner="Agreed"))
    else:
        S["bold"] = [] if not M else S.get("bold", [])
    if first and G["healthy"] and not rebuild:
        for sym, (share, w) in boss.hedger.trims(S, total).items():
            if sym in Q:
                name = S["positions"][sym]["name"]
                trim(S, sym, Q[sym], share, f"Hedger trim: it had grown to {w:.0%} of the portfolio", now)
                record(S, now, dict(sym=sym, name=name, scout="Keep it all. It is still a winner.", hedger=f"Trim it. It is {w:.0%} of the portfolio.",
                                    manager="Trimmed. One stock should not carry the portfolio.", winner="Hedger"))
        sw = boss.hedger.switch(S, [p for p in picks if p["sym"] in Q and not cooling(p["sym"])], today, M)
        if sw and sw[0] in Q:
            weak, rank, better = sw
            name = S["positions"][weak]["name"]
            sell(S, weak, Q[weak], f"Hedger switch: rank slipped to {rank:.0%}, money moved to a stronger stock", now)
            if weak not in S["positions"]:
                S["last_switch"] = str(today)
                record(S, now, dict(sym=weak, name=name, scout=f"Free up money for {better['name']}, No. {better['pos']} on the list.",
                                    hedger=f"Sell this one. Its rank slipped to {rank:.0%}.", manager="Approved. Money moves from the weakest holding to a stronger one.", winner="Agreed"))
    refused = 0
    if G["healthy"]:
        bold = set(S["bold"])
        for p in sorted(picks, key=lambda p: (p["sym"] not in bold, p["pos"])):
            if len(S["positions"]) >= C["positions"]:
                break
            if M and sum(sector.get(s) == sector.get(p["sym"]) for s in S["positions"]) >= M["max_per_sector"]:
                continue
            q = Q.get(p["sym"])
            if not q or cooling(p["sym"]):
                continue
            if abs(q["p"] / p["price"] - 1) > 0.21:
                note(S, now, "SKIP", f"{p['name']}: price moved over 21% since yesterday, likely a split or bad data", p["sym"])
                continue
            if S["cash"] < 25000:
                break
            size, d = boss.rule(p, S, total, mood, stories.get(p["sym"]), M, p["sym"] in bold)
            n = len(S["trades"])
            if size:
                buy(S, p, q, min(size * total, p["tv"] * 1e7 * C["max_share_of_daily_volume"]), now)
            if len(S["trades"]) > n:
                spent = S["trades"][-1]["qty"] * S["trades"][-1]["price"] / total
                if spent < size * 0.93:
                    d["manager"] += f" Only {spent:.1%} went in, all that cash or the stock's trading volume allowed."
                record(S, now, d)
            elif not size:
                refused += 1
                if refused <= 3:  # enough to show why, without filling the page
                    record(S, now, d)
                if "Cash is" in d["manager"]:
                    break
    elif first:
        note(S, now, "CASH", "Nifty 500 is below its 200-day average, so no new buys")

    for p in G["picks"]:  # holdings bought before notes existed
        h = S["positions"].get(p["sym"])
        if h and not h.get("blurb"):
            h["blurb"] = f"Kept when the rules changed on {now.day} {now:%b}. " + blurb(p, G)

    # 3. record
    find_doubles(S, now)
    finish(S, now, slot, iq["p"], len(S["trades"]) - n0)
    return S, S["trades"][n0:]


def save(S):
    STATE.parent.mkdir(exist_ok=True)
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(S, indent=1, ensure_ascii=False, allow_nan=False))
    tmp.replace(STATE)


def find_alerts(S, now):
    """A new candidate: enters the top ranks while passing every buy rule, after at least alert_quiet_days away."""
    G, today = S["signals"], now.date()
    top = G["picks"][:C["alert_top_rank"]]
    seeding = "seen" not in S  # the first scan only records who is already there
    seen = S.setdefault("seen", {})
    S.setdefault("alerts", [])
    for p in top:
        last = seen.get(p["sym"])
        fresh = not last or (today - datetime.fromisoformat(last).date()).days > C["alert_quiet_days"]
        if fresh and not seeding and G["healthy"]:
            S["alerts"].append(dict(kind="new", date=str(today), mailed=False, **p))
            note(S, now, "ALERT", f"New candidate: {p['name']}", p["sym"])
        seen[p["sym"]] = str(today)


def find_doubles(S, now):
    for sym, p in S["positions"].items():
        if p["last"] >= 2 * p["buy"] and not p.get("doubled"):
            p["doubled"] = True
            S.setdefault("alerts", []).append(dict(kind="doubled", date=str(now.date()), mailed=False, sym=sym, name=p["name"],
                                                   price=p["last"], buy=p["buy"], since=p["date"]))
            note(S, now, "DOUBLED", f"{p['name']} has doubled since the app bought it", sym)


def close_day(S, now, idx):
    """After 3:30 pm: record closing prices. Never trades."""
    Q = quotes(list(S["positions"]), now.date())
    for sym, p in S["positions"].items():
        if sym in Q:
            p["last"], p["at"] = Q[sym]["p"], Q[sym]["at"]
            p["peak"] = max(p["peak"], p["last"])
    find_doubles(S, now)
    finish(S, now, "close", idx, 0)


def finish(S, now, slot, idx, trades):
    stamp = now.isoformat(timespec="minutes")
    S["equity"].append(dict(t=stamp, v=round(value(S), 2), idx=round(idx, 2)))
    S["runs"] = (S["runs"] + [dict(date=str(now.date()), slot=slot, at=now.strftime("%H:%M"), trades=trades)])[-400:]
    S["log"], S["alerts"], S["updated"], S["rules"] = S["log"][-400:], S.get("alerts", [])[-200:], stamp, C
    save(S)


if __name__ == "__main__":
    if "--reset" in sys.argv:
        save(new_state(datetime.now(IST)))
        print("Reset to the seed capital")
    elif "--test-email" in sys.argv:
        mailer.test(json.loads(STATE.read_text()))
    else:
        S, new = run(rebuild="--rebuild" in sys.argv)
        if mailer.send_due(S, datetime.now(IST)):
            save(S)
        print(f"Value ₹{value(S):,.0f} | cash ₹{S['cash']:,.0f} | {len(S['positions'])} positions | {len(new)} trades")
