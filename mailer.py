"""The three emails: daily newsletter, new-stock alert, daily trade update.

Needs the secrets SENDER_EMAIL, SENDER_PASSWORD and RECIPIENT_EMAIL. The owner always gets all three.
Subscribers come from the Google Sheet when SUBSCRIBERS_KEY and signup_url are set.
Addresses are never printed: run logs on a public repository are public.
"""
import json, os, smtplib, ssl, urllib.parse, urllib.request
from datetime import datetime, timedelta
from email.message import EmailMessage
from html import escape
from pathlib import Path

C = json.loads((Path(__file__).parent / "config.json").read_text())
LIMIT = 400  # Gmail stops a personal account at about 500 a day
HOST, PORT = os.environ.get("SMTP_HOST", "smtp.gmail.com"), int(os.environ.get("SMTP_PORT", "587"))
env = lambda k: os.environ.get(k, "").strip()
rs = lambda x: ("-" if x < 0 else "") + "₹" + indian(abs(x))
pc = lambda x, d=1: f"{x * 100:+.{d}f}%"


def indian(x):
    s = str(round(x))
    head, tail = s[:-3], s[-3:]
    parts = []
    while len(head) > 2:
        parts.insert(0, head[-2:])
        head = head[:-2]
    return ",".join(([head] if head else []) + parts + [tail])


# ---------- who gets it ----------
def subscribers():
    if not (C["signup_url"] and env("SUBSCRIBERS_KEY")):
        return []
    body = urllib.parse.urlencode(dict(action="list", key=env("SUBSCRIBERS_KEY"))).encode()
    with urllib.request.urlopen(urllib.request.Request(C["signup_url"], data=body), timeout=60) as r:
        d = json.loads(r.read().decode())
    if not d.get("ok"):
        raise RuntimeError("the sign-up sheet refused the key")
    return d["subscribers"]


def people(topic):
    out = {env("RECIPIENT_EMAIL").lower(): None}
    try:
        for s in subscribers():
            wants = s["topics"]
            if topic in wants and not (topic == "trades" and "daily" in wants):  # the newsletter already lists the trades
                out.setdefault(s["email"].lower(), s["token"])
    except Exception as e:
        print("::warning::Could not read subscribers, sending to the owner only:", type(e).__name__)
    return dict(list(out.items())[:LIMIT])


# ---------- building blocks ----------
def table(head, rows):
    cell = lambda t, x, i: f'<{t} style="padding:7px 8px;border-bottom:1px solid #dde2e6;text-align:{"left" if i == 0 else "right"};font-size:14px">{escape(str(x))}</{t}>'
    return '<table style="border-collapse:collapse;width:100%;margin:0 0 18px">' + "<tr>" + "".join(cell("th", h, i) for i, h in enumerate(head)) + "</tr>" + "".join(
        "<tr>" + "".join(cell("td", x, i) for i, x in enumerate(r)) + "</tr>" for r in rows) + "</table>"


class Mail:
    def __init__(self, subject, title):
        self.subject, self.html, self.text = subject, [f'<h1 style="font-size:24px;line-height:1.2;margin:0 0 14px">{escape(title)}</h1>'], [title, ""]

    def p(self, t):
        self.html.append(f'<p style="margin:0 0 14px">{escape(t)}</p>')
        self.text += [t, ""]

    def h(self, t):
        self.html.append(f'<h2 style="font-size:17px;margin:20px 0 6px">{escape(t)}</h2>')
        self.text += [t.upper()]

    def t(self, head, rows):
        self.html.append(table(head, rows))
        self.text += [" | ".join(map(str, r)) for r in rows] + [""]

    def build(self, to, token):
        foot = "Virtual money only. These are automatic results from a paper portfolio, not investment advice, and not a suggestion to buy or sell."
        link = f'{C["signup_url"]}?a=unsubscribe&t={urllib.parse.quote(token)}' if token else ""
        m = EmailMessage()
        m["Subject"], m["From"], m["To"] = self.subject, f"Multibagger autotrader <{env('SENDER_EMAIL')}>", to
        if link:
            m["List-Unsubscribe"] = f"<{link}>"
        dash = C["dashboard_url"]
        m.set_content("\n".join(self.text + ([f"Dashboard: {dash}"] if dash else []) + [foot] + ([f"Unsubscribe: {link}"] if link else [])))
        m.add_alternative('<div style="font:16px/1.5 Arial,sans-serif;color:#0c0e10;max-width:620px;margin:auto;padding:16px">' + "".join(self.html)
                          + (f'<p><a href="{escape(dash)}">Open the dashboard</a></p>' if dash else "")
                          + f'<p style="font-size:13px;color:#4d565e;border-top:1px solid #dde2e6;padding-top:12px">{foot}'
                          + (f' <a href="{escape(link)}">Unsubscribe</a>' if link else "") + "</p></div>", subtype="html")
        return m


# ---------- the three emails ----------
def value(S):
    return S["cash"] + sum(p["qty"] * p["last"] for p in S["positions"].values())


def change(S, since):
    """Portfolio and Nifty 500 move since the last reading before a date."""
    before = [e for e in S["equity"] if e["t"][:10] < since]
    a, b = before[-1] if before else S["equity"][0], S["equity"][-1]
    return b["v"] / a["v"] - 1, b["idx"] / a["idx"] - 1


def trades_on(S, day):
    return [t for t in S["trades"] if t["t"][:10] == day]


def trade_rows(ts):
    return [(f"{t['side'].title()} {t['name']}", indian(t["qty"]), f"₹{t['price']:,.2f}", f"{rs(t['pnl'])} ({t['pct']:+.1f}%)" if "pnl" in t else "") for t in ts]


def stop(p):
    return max(p["buy"] * (1 - C["stop_loss"]), p["peak"] * (1 - C["trailing_stop"]))


def newsletter(S, day):
    v, (mine, nifty) = value(S), change(S, day)
    nice = datetime.fromisoformat(day).strftime("%d %b").lstrip("0")
    m = Mail(f"Portfolio {pc(mine)} on {nice}, Nifty 500 {pc(nifty)}", f"{rs(v)}, {pc(mine)} today")
    total = S["equity"][-1]["idx"] / S["equity"][0]["idx"] - 1
    m.p(f"Since the start on {S['started']}: {pc(v / S['seed'] - 1)}, against {pc(total)} for the Nifty 500. {len(S['positions'])} stocks held and {rs(S['cash'])} in cash.")
    if datetime.fromisoformat(day).weekday() == 4:
        w = change(S, str(datetime.fromisoformat(day).date() - timedelta(days=4)))
        m.p(f"This week: {pc(w[0])}, against {pc(w[1])} for the Nifty 500.")
    N = S.get("news") or {}
    if N.get("date") == day:
        m.h("What the Manager read this morning")
        m.p(N["summary"])
        for k, v in list(N["stocks"].items()):
            if v["call"] in ("avoid", "sell"):
                m.p(f"{k}: {v['call']}. {v['why']}")
    ts = trades_on(S, day)
    m.h("Trades today")
    m.t(("Trade", "Shares", "Price", "Result"), trade_rows(ts)) if ts else m.p("None.")
    desk = [d for d in S.get("desk", []) if d["t"][:10] == day and d["winner"] != "Agreed"]
    if desk:
        m.h("Where the agents disagreed")
        for d in desk[:6]:
            m.p(f"{d['name']}. Scout: {d['scout']} Hedger: {d['hedger']} Manager: {d['manager']}")
    new = [a for a in S.get("alerts", []) if a["date"] == day and a["kind"] == "new"]
    if new:
        m.h("New multibagger candidates")
        m.t(("Stock", "Price", "6 months"), [(a["name"], f"₹{a['price']:,.2f}", pc(a["m6"], 0)) for a in new])
    held = sorted(S["positions"].values(), key=lambda p: p["last"] / (p["buy"] if p["date"] == day else p["prev"]), reverse=True)
    row = lambda p: (p["name"], pc(p["last"] / (p["buy"] if p["date"] == day else p["prev"]) - 1), pc(p["last"] / p["buy"] - 1))
    if held:
        m.h("Biggest moves among holdings")
        m.t(("Stock", "Today", "Since bought"), [row(p) for p in (held if len(held) <= 6 else held[:3] + held[-3:])])
        m.h("Closest to being sold")
        near = sorted(held, key=lambda p: 1 - stop(p) / p["last"])[:3]
        m.t(("Stock", "Now", "Sells at", "Room"), [(p["name"], f"₹{p['last']:,.2f}", f"₹{stop(p):,.2f}", f"{(1 - stop(p) / p['last']) * 100:.0f}%") for p in near])
    G = S["signals"]
    if G:
        m.h("Market check")
        m.p(f"The Nifty 500 is {abs(G['gap']) * 100:.1f}% {'above' if G['healthy'] else 'below'} its 200-day average, so the app {'can buy' if G['healthy'] else 'stays in cash'}.")
    return m


def trade_update(S, day):
    ts = trades_on(S, day)
    nice = datetime.fromisoformat(day).strftime("%d %b").lstrip("0")
    buys, sells = sum(t["side"] == "BUY" for t in ts), sum(t["side"] == "SELL" for t in ts)
    m = Mail(f"Trades on {nice}: {buys} bought, {sells} sold" if ts else f"No trades on {nice}", f"{buys} bought, {sells} sold" if ts else "No trades today")
    if not ts:
        m.p("No holding hit a sell rule, and no slot opened for a new stock.")
    for t in ts:
        m.p(f"{'Bought' if t['side'] == 'BUY' else 'Sold'} {indian(t['qty'])} {t['name']} ({t['sym']}) at ₹{t['price']:,.2f}, {t['t'][11:16]}. {t['blurb'] if t.get('blurb') else t['why'] + '.'}"
            + (f" Result {rs(t['pnl'])} ({t['pct']:+.1f}%) after {t['days']} days." if "pnl" in t else ""))
    m.p(f"Portfolio {rs(value(S))}, cash {rs(S['cash'])}.")
    return m


def alert(S, items):
    new, dbl = [a for a in items if a["kind"] == "new"], [a for a in items if a["kind"] == "doubled"]
    names = ", ".join(a["name"].replace(" Limited", "") for a in (new or dbl)[:2]) + (f" and {len(new or dbl) - 2} more" if len(new or dbl) > 2 else "")
    m = Mail(f"New multibagger candidate: {names}" if new else f"Doubled: {names}", "New multibagger candidate" + ("s" if len(new) > 1 else "") if new else "A holding has doubled")
    for a in new:
        m.p(f"{a['name']} ({a['sym']}) closed at ₹{a['price']:,.2f}. It is {pc(a['m6'], 0)} over 6 months, {pc(a.get('y1', a['m12']), 0)} over 12, and {abs(a['below']) * 100:.0f}% below its 52-week high."
            + (" The app holds it." if a["sym"] in S["positions"] else " The app does not hold it yet."))
    if new:
        m.p("A candidate has newly entered the top 15 while passing every buy rule. On past prices from 2018, about 16 in 100 such stocks had doubled a year later, against 9 in 100 of all eligible stocks. About 14 in 100 lost more than 30%.")
    for a in dbl:
        m.p(f"{a['name']} ({a['sym']}) is at ₹{a['price']:,.2f}, twice the ₹{a['buy']:,.2f} the app paid on {a['since']}.")
    return m


# ---------- sending ----------
def deliver(mail, to):
    """One message per person, so nobody sees another address. Returns how many were accepted."""
    sent = 0
    with smtplib.SMTP(HOST, PORT, timeout=60) as s:
        if PORT == 587:
            s.starttls(context=ssl.create_default_context())
            s.login(env("SENDER_EMAIL"), env("SENDER_PASSWORD").replace(" ", ""))
        for addr, token in to.items():
            try:
                s.send_message(mail.build(addr, token))
                sent += 1
            except smtplib.SMTPRecipientsRefused:
                print("::warning::One address was refused")
    print(f"Sent to {sent} of {len(to)}: {mail.subject}")
    return sent


def ready():
    missing = [k for k in ("SENDER_EMAIL", "SENDER_PASSWORD", "RECIPIENT_EMAIL") if not env(k)]
    if missing:
        print("Emails are off. Missing secrets:", ", ".join(missing))
    return not missing


def send_due(S, now):
    """Send whatever is waiting. Returns True when the state changed and must be saved."""
    day = str(now.date())
    fresh = [a for a in S.get("alerts", []) if not a["mailed"]]
    done = S.get("mailed", {})
    closed = any(r["date"] == day and r["slot"] == "close" for r in S["runs"])
    jobs = [("alerts", lambda: alert(S, fresh))] if fresh else []
    if closed:
        jobs += [(k, lambda f=f: f(S, day)) for k, f in (("daily", newsletter), ("trades", trade_update)) if done.get(k) != day]
    if not jobs or not ready():
        return False
    changed = False
    for topic, make in jobs:
        try:
            if deliver(make(), people(topic)):
                changed = True
                if topic == "alerts":
                    for a in fresh:
                        a["mailed"] = True
                else:
                    S.setdefault("mailed", {})[topic] = day
        except Exception as e:
            print(f"::warning::The {topic} email failed: {type(e).__name__} {getattr(e, 'smtp_code', '')}. Trades are saved.")
    return changed


def test(S):
    if not ready():
        raise SystemExit(1)
    day = S["equity"][-1]["t"][:10]
    me = {env("RECIPIENT_EMAIL"): None}
    sample = [dict(kind="new", **p) for p in S["signals"]["picks"][:1]]
    for m in (newsletter(S, day), trade_update(S, day), alert(S, sample)):
        m.subject = "[Test] " + m.subject
        deliver(m, me)
    try:
        print("Subscribers ready to receive:", len(subscribers()) if C["signup_url"] else "sign-up not connected yet")
    except Exception as e:
        print("::warning::Sign-up sheet not reachable:", type(e).__name__)
