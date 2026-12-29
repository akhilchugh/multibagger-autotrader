"""The Manager's morning news review: checks data/news.json before the engine uses it.

python news.py        check the file and list any problems
python news.py --todo print the stocks to review this morning

A news story can only do these things:
  avoid    no new buy in that stock (or sector) today
  sell     sell a holding, at most two a day, and only with sources from two different sites
  support  let the Scout's size stand in a shaky market
  cautious treat the market as shaky, even if the numbers look calm
It can never buy a stock that failed the rules, raise a size above the Scout's, or cancel a stop loss.
"""
import json, re, sys
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

HERE = Path(__file__).parent
FILE = HERE / "data/news.json"
CALLS = ("support", "neutral", "avoid", "sell")


def site(url):
    h = (urlparse(url).hostname or "").lower()
    p = h.split(".")
    return ".".join(p[-3:] if len(p) > 2 and p[-2] in ("co", "com", "gov", "org", "net", "nic") else p[-2:])


def check(N, today, held=()):
    """Returns the usable review and a list of what was dropped. Anything unclear is dropped, never guessed."""
    bad = []
    if not isinstance(N, dict) or N.get("date") != str(today):
        return None, ["No review dated today"]
    text = lambda x, n: re.sub(r"\s+", " ", str(x or "")).strip()[:n]

    def sources(x):
        out = [dict(title=text(s.get("title"), 120), url=str(s["url"])) for s in (x.get("sources") or []) if isinstance(s, dict) and str(s.get("url", "")).startswith("https://")]
        return out[:4]

    m = N.get("market") or {}
    out = dict(date=N["date"], at=text(N.get("at"), 20), summary=text(N.get("summary"), 500),
               market=dict(view="cautious" if m.get("view") == "cautious" else "normal", why=text(m.get("why"), 400), sources=sources(m)), sectors=[], stocks={})
    if out["market"]["view"] == "cautious" and not out["market"]["sources"]:
        out["market"]["view"] = "normal"
        bad.append("Market view dropped: no source")
    for x in (N.get("sectors") or [])[:12]:
        s = dict(name=text(x.get("name"), 60), view=x.get("view") if x.get("view") in ("good", "neutral", "bad") else "neutral", why=text(x.get("why"), 300), sources=sources(x))
        out["sectors"].append(s) if s["sources"] else bad.append(f"Sector {s['name']}: no source")
    sells = 0
    for x in (N.get("stocks") or [])[:60]:
        sym, call = text(x.get("sym"), 20).upper(), x.get("call")
        s = dict(call=call, why=text(x.get("why"), 400), sources=sources(x))
        if call not in CALLS or not re.fullmatch(r"[A-Z0-9&-]+", sym):
            bad.append(f"{sym or 'a stock'}: unclear entry")
            continue
        if call != "neutral" and not s["sources"]:
            bad.append(f"{sym}: {call} without a source, treated as neutral")
            s["call"] = "neutral"
        if s["call"] == "sell":
            if len({site(u["url"]) for u in s["sources"]}) < 2 or sells >= 2:
                bad.append(f"{sym}: sell needs two different sites and at most two a day, treated as avoid")
                s["call"] = "avoid"
            elif sym in held:
                sells += 1
        out["stocks"][sym] = s
    return out, bad


def load(today, held=()):
    try:
        N, bad = check(json.loads(FILE.read_text()), today, held)
    except Exception as e:
        N, bad = None, [f"News file not readable: {type(e).__name__}"]
    for b in bad:
        print("news:", b)
    return N


if __name__ == "__main__":
    today = datetime.now(ZoneInfo("Asia/Kolkata")).date()
    S = json.loads((HERE / "data/state.json").read_text())
    if "--todo" in sys.argv:
        print("HELD")
        for k, p in S["positions"].items():
            print(f"  {k} | {p['name']} | {p['last'] / p['buy'] - 1:+.1%} since bought" + (" | waiting to sell" if p.get("exit") else ""))
        print("NEXT IN LINE")
        for p in [p for p in S["signals"]["picks"] if p["sym"] not in S["positions"]][:10]:
            print(f"  {p['sym']} | {p['name']} | {p['m6']:+.0%} in 6 months")
    else:
        N, bad = check(json.loads(FILE.read_text()), today, S["positions"])
        print("\n".join(bad) or "No problems")
        if not N:
            raise SystemExit(1)
        print(N["market"]["view"], {k: v["call"] for k, v in N["stocks"].items()})
