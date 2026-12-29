"""Three agents that decide each trade together. Plain rules, no AI service: every decision can be replayed and tested.

Scout    looks for growth and asks for big positions in the strongest stocks.
Hedger   looks after the money: smaller positions in jumpy stocks, no crowding, cash after losses, trims and switches.
Manager  settles it. In a calm market the Scout wins. In a shaky market the Hedger wins. Stop losses are never up for debate.
         Each morning a news review (news.py) can make the Manager more careful, refuse a stock, or sell one.
"""
from datetime import datetime

pct = lambda x: f"{x:.1%}"


class Scout:
    def __init__(self, C):
        self.C = C

    def size(self, p):
        base = 1 / self.C["positions"]
        return base * self.C["scout_top_size"] if p["pos"] <= self.C["scout_top_ranks"] else base

    def ask(self, p):
        return f"Buy with {pct(self.size(p))} of the portfolio. No. {p['pos']} on the list, {p['m6']:+.0%} in 6 months."


class Hedger:
    def __init__(self, C):
        self.C = C

    def size(self, p):
        return min(1.3, max(0.6, self.C["hedger_target_swing"] / max(p["vol"], 0.1))) / self.C["positions"]

    def crowded(self, p, held):
        same = [s for s in p.get("moves_with", []) if s in held]
        return same if len(same) >= self.C["hedger_max_lookalikes"] else []

    def cash_floor(self, drop):
        """Share of the portfolio to keep out of new buys after a fall from the peak."""
        return 0.5 if drop <= -0.15 else 0.3 if drop <= -0.10 else 0.0

    def trims(self, S, total):
        """Positions that have grown past the limit, with the share to sell."""
        base, limit = 1 / self.C["positions"], self.C["hedger_trim_at"]
        out = {}
        for sym, p in S["positions"].items():
            w = p["qty"] * p["last"] / total
            if w > limit * base and not p.get("exit"):
                out[sym] = (1 - 0.75 * limit * base / w, w)
        return out

    # ---- the one-week mandate: spread the sectors, back a few strong stocks with more money ----
    def crowded_sectors(self, S, sector, cap):
        """The weakest holdings in any sector that has more than the allowed number of stocks."""
        by, score = {}, S["signals"]["held"]
        for s, p in S["positions"].items():
            if not p.get("exit"):
                by.setdefault(sector.get(s, s), []).append(s)
        strength = lambda s: (score.get(s) or {}).get("score") or 0
        return [(s, g, len(v)) for g, v in by.items() for s in sorted(v, key=strength)[:max(0, len(v) - cap)]]

    def bold(self, S, sector, stories, M):
        """Up to three strong stocks from different sectors. Good news first, then rank. Never one the news warns about."""
        call = lambda s: (stories.get(s) or {}).get("call")
        pool = {p["sym"]: p for p in S["signals"]["picks"][:M["bold_from_top"]] if p["tv"] >= M["bold_min_traded_cr"] and call(p["sym"]) not in ("avoid", "sell") and not (S["positions"].get(p["sym"]) or {}).get("exit")}
        keep = [s for s in S.get("bold", []) if call(s) not in ("avoid", "sell") and s in S["positions"] and not S["positions"][s].get("exit")]
        used = {sector.get(s, s) for s in keep}
        for s in sorted(pool, key=lambda s: (call(s) != "support", pool[s]["pos"])):
            if len(keep) >= M["bold_bets"]:
                break
            full = s not in S["positions"] and sum(sector.get(h) == sector.get(s) for h in S["positions"]) >= M["max_per_sector"]
            if s not in keep and not full and sector.get(s, s) not in used:
                keep.append(s)
                used.add(sector.get(s, s))
        return keep

    def switch(self, S, picks, today, M=None):
        """Once a week, when every slot is full: the weakest holding, if it is slipping and a top stock is waiting."""
        last = S.get("last_switch")
        if len(S["positions"]) < self.C["positions"] or (last and (today - datetime.fromisoformat(last).date()).days < (1 if M else 7)):
            return None
        held = {s: h["score"] for s, h in S["signals"]["held"].items() if s in S["positions"] and h["score"] is not None and not S["positions"][s].get("exit")}
        top = [p for p in picks if p["pos"] <= 5]
        if not held or not top:
            return None
        weak = min(held, key=held.get)
        return (weak, held[weak], top[0]) if held[weak] < (M["switch_below"] if M else self.C["hedger_switch_below"]) else None


class Manager:
    def __init__(self, C):
        self.C, self.scout, self.hedger = C, Scout(C), Hedger(C)

    def mood(self, S, total, N=None):
        G, drop = S["signals"], total / S["peak_value"] - 1
        wide = G["breadth"] > 0.5
        worry = bool(N) and N["market"]["view"] == "cautious"
        calm = wide and drop > -0.08 and not worry
        why = f"{G['breadth']:.0%} of stocks are above their 200-day average and the portfolio is {abs(drop):.1%} below its peak" + (f". News: {N['market']['why'].rstrip('.')}" if worry else "")
        return dict(calm=calm, drop=round(drop, 4), why=why, text=("Calm" if calm else "Shaky") + f" market: {why}. " + ("The Scout gets the final word on size." if calm else "The Hedger gets the final word."))

    def rule(self, p, S, total, mood, story=None, M=None, bold=False):
        """Returns the share of the portfolio to spend (0 = refused) and a record of the argument."""
        want, safe = self.scout.size(p), self.hedger.size(p)
        crowd = self.hedger.crowded(p, S["positions"])
        floor = 0 if mood["calm"] else self.hedger.cash_floor(mood["drop"])
        invested = 1 - S["cash"] / total
        room = max(0, 1 - floor - invested)
        views, conflict = [], False
        if crowd:
            views.append(f"Refuse: it moves with {len(crowd)} stocks already held ({', '.join(crowd[:3])}).")
            conflict = True
        if abs(safe / want - 1) > 0.1:
            views.append(f"Use {pct(safe)}: its price swings {p['vol']:.0%} a year.")
            conflict = True
        if floor:
            views.append(f"Keep {floor:.0%} in cash after the recent fall.")
        call = story["call"] if story else None
        if call in ("avoid", "sell"):
            size, ruling, winner = 0, "Refused on the news. " + story["why"], "Manager"
        elif M and bold and room >= want * 0.5:
            size, winner = min(M["bold_size"], max(room, 0)), "Hedger"
            ruling = f"Buy with {pct(size)}. This is one of the Hedger's bold bets this week."
        elif M and not crowd:
            size, winner = min(want, safe, room), "Hedger" if safe < want * 0.9 else "Agreed"
            ruling = f"Buy with {pct(size)}. The Hedger has the final word this week."
            if size < 0.02:
                size, ruling, winner = 0, "Refused. Cash is being kept back.", "Hedger"
        elif crowd and not (mood["calm"] and p["pos"] <= 5):
            size, ruling, winner = 0, "Refused. Too many similar stocks.", "Hedger"
        elif mood["calm"]:
            size, winner = want, "Scout" if conflict else "Agreed"
            ruling = f"Buy with {pct(want)}. " + ("The market is calm, so the Scout's size stands." if conflict else "Both agree.")
        elif call == "support" and room >= want:
            size, winner = want, "Scout" if conflict else "Agreed"
            ruling = f"Buy with {pct(want)}. The market is shaky, but the news backs this stock. {story['why']}"
        else:
            size = min(want, safe, room)
            winner = "Hedger" if size < want * 0.9 else "Agreed"
            ruling = f"Buy with {pct(size)}. " + ("The market is shaky, so the safer size stands." if winner == "Hedger" else "Both agree.")
            if size < 0.02:
                size, ruling, winner = 0, "Refused. Cash is being kept back.", "Hedger"
        return size, dict(sym=p["sym"], name=p["name"], scout=self.scout.ask(p), hedger=" ".join(views) or "No objection.", manager=ruling, winner=winner)
