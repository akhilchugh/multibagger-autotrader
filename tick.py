"""Starts the check that is due now by pushing data/tick.json, then confirms it was recorded. Never trades itself."""
import json, subprocess, time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).parent
now = lambda: datetime.now(ZoneInfo("Asia/Kolkata"))
git = lambda *a: subprocess.run(["git", *a], cwd=HERE, check=True, capture_output=True, text=True).stdout


def slot(t):
    m = t.hour * 60 + t.minute
    return None if m < 560 else "morning" if m < 690 else "midday" if m < 840 else "afternoon" if m <= 930 else "close"


def recorded(day, name):
    git("pull", "--rebase")
    S = json.loads((HERE / "data/state.json").read_text())
    return S if any(r["date"] == day and r["slot"] == name for r in S["runs"]) else None


def main():
    day, name = str(now().date()), slot(now())
    if now().weekday() > 4 or day in json.loads((HERE / "config.json").read_text()).get("holidays", []) or not name:
        return print("Nothing due: market holiday, weekend or too early")
    S = recorded(day, name)
    for attempt in (1, 2):
        if S:
            break
        if slot(now()) != name:
            return print(f"FAILED: the {name} window closed before the check was recorded")
        (HERE / "data/tick.json").write_text(json.dumps(dict(at=now().isoformat(timespec="seconds"), slot=name)) + "\n")
        git("add", "data/tick.json")
        git("commit", "-m", f"Start the {name} check")
        git("pull", "--rebase")
        git("push")
        print(f"Started the {name} check at {now():%H:%M:%S}, attempt {attempt}", flush=True)
        for _ in range(16):
            time.sleep(15)
            S = recorded(day, name)
            if S:
                break
    if not S:
        return print(f"FAILED: the {name} check was started twice but not recorded. See the Actions page on GitHub.")
    v = S["cash"] + sum(p["qty"] * p["last"] for p in S["positions"].values())
    print(f"OK: {name} check recorded. Portfolio ₹{v:,.0f} ({v / S['seed'] - 1:+.2%}), {len(S['positions'])} stocks, cash ₹{S['cash']:,.0f}")
    last = [r for r in S["runs"] if r["date"] == day and r["slot"] == name][-1]["at"]
    for t in S["trades"]:
        if t["t"][:16] == f"{day}T{last}":
            print(f"{t['side']} {t['qty']} {t['name']} at ₹{t['price']:,.2f}. {t['why']}" + (f" Result ₹{t['pnl']:,.0f}" if "pnl" in t else ""))
    for x in S["log"]:
        if x["t"][:16] == f"{day}T{last}" and x["kind"] in ("WAIT", "SPLIT", "DIVIDEND", "DOUBLED", "ALERT"):
            print(x["kind"], x["text"])
    if name == "close":
        print("Emails sent today:", "yes" if S.get("mailed", {}).get("daily") == day else "no, the email details are missing or the send failed")


main()
