# Multibagger autotrader

Paper trading of ₹1 crore of virtual money in NSE stocks. No broker is connected; never add real orders without the owner asking for it.

- `engine.py`: ranks NSE stocks on the first run of the day, then sells, buys and records. One run per slot (morning, midday, afternoon, close). Nothing trades after 3:30 pm IST.
- `agents.py`: Scout (growth, big sizes), Hedger (sizing, lookalikes, cash, trims, weekly switch), Manager (settles conflicts by market mood). Plain rules, no AI service. Settings start with `scout_` and `hedger_`.
- `sectors.py`: sector groups, remembered in `data/sectors.json`.
- `news.py`: checks the Manager's morning news review in `data/news.json` and limits what it can do. `python news.py --todo` lists the stocks to review. A scheduled Claude task writes the file each trading morning; its push starts the morning run.
- `mailer.py`: daily newsletter, new-stock alert, daily trade update.
- `config.json`: rule levels, `never_buy`, `signup_url`, `dashboard_url`.
- `signup.gs`: Google Apps Script for sign-ups. It runs in the owner's private Google Sheet, not here.
- `tick.py`: starts the check that is due by pushing `data/tick.json`, and confirms it was recorded. Scheduled Claude tasks run it at 12:07, 14:37 and 16:07 IST; the 9:04 news review starts the morning check. The cron lines are only a fallback.
- `index.html`: dashboard. The top (green and red map, value, key figures) is always shown; every detail section is hidden and opens by its `#id` or with More details. It reads `data/state.json`, `data/backtest.json` and `config.json`.
- `.github/workflows/trade.yml`: the schedule, in UTC. The root `trade.yml` is only a copy for reference.

Rules for changes
- `data/state.json` is the live portfolio and the workflow commits to it. Run `git pull --rebase` before every push, never hand-edit it, and never run `--reset` unless asked.
- This repository and its logs are public. Never commit or print secrets or subscriber addresses.
- Keep `APPROVE_FIRST = true` in `signup.gs` unless the owner says otherwise (SEBI research analyst rules may apply to public picks).
- The rule levels came from a backtest. Say so before changing them; one new number is not an improvement without a test.

Check with `python -m py_compile engine.py mailer.py`. To check a deployment, open the latest run in Actions, then https://akhilchugh.github.io/multibagger-autotrader/.

Selection rule since 28 Dec 2026: skip stocks up 100% or more in 3 or 6 months (`max_gain_3m`, `max_gain_6m`, new buys only), then rank by raw 6- and 12-month gain. In tests, lower caps gave fewer doublers and unstable returns. `python engine.py --rebuild` re-selects the whole portfolio after a rule change; it trades, so run it only when asked.

Agents since 29 Dec 2026: chosen on 2018-22. Against the same rules without agents, the full backtest gave the same yearly return (about 25%) and a smaller worst fall (29% against 35%). In 2023-26 alone they returned slightly less.

Mandate, 30 Dec 2026 to 1 Jan 2027 (`mandate` in `config.json`, asked for by the owner): the Hedger has the final word, at most 2 stocks per sector, up to 3 bold bets of about 10%, daily switches. It ends by itself. Tests: 2 per sector gave smaller worst falls in both periods; buying jumpier stocks (yearly swing over 60%) as bold bets cut returns in both, so bold means bigger, not jumpier.
