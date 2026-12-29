# Multibagger autotrader: setup

Trades ₹1 crore of virtual money in NSE stocks on GitHub, updates a dashboard, and sends three emails. No broker is connected. Allow about 30 minutes.

Do parts A to D first. They give you a working app with emails to yourself. Part E adds public sign-up.

## A. Put the files on GitHub

1. Unzip the download on your computer.
2. On github.com click **+ > New repository**. Name it `multibagger-autotrader`, choose **Public**, and click **Create repository**. (GitHub Pages is free only on public repositories.)
3. Click **uploading an existing file**. Drag in everything inside the unzipped folder, including the `data` folder. Click **Commit changes**.
4. Click **Add file > Create new file**. In the name box type exactly `.github/workflows/trade.yml`. Open `trade.yml` from the unzipped folder in Notepad or TextEdit, copy all of it, paste it in, and click **Commit changes**.

Check: the repository's front page shows `engine.py`, `mailer.py`, `agents.py`, `news.py`, `config.json`, `index.html`, and the folders `data` and `.github`.

## B. Two switches

1. **Settings > Pages > Source**: choose **GitHub Actions**.
2. **Settings > Actions > General > Workflow permissions**: choose **Read and write permissions**, then **Save**.

## C. Your email details

You need a Gmail App Password: turn on 2-Step Verification, then create one at myaccount.google.com/apppasswords.

In **Settings > Secrets and variables > Actions**, click **New repository secret** three times:

| Name (type exactly) | Value |
|---|---|
| `SENDER_EMAIL` | The Gmail address that sends |
| `SENDER_PASSWORD` | The 16-letter App Password |
| `RECIPIENT_EMAIL` | Where you want your own copy |

Secrets do not carry over from your old repository, so add them here again.

## D. First run

1. Open **Actions > Autotrader > Run workflow**. Tick **Send the three test emails to me (no trading in this run)**, and click the green button.
2. Wait for the green tick (2 to 4 minutes). Three emails marked [Test] should arrive.
3. Your dashboard is at `https://YOUR-USERNAME.github.io/multibagger-autotrader/`.
4. Open `config.json` on GitHub, click the pencil, and paste that address between the quotes after `"dashboard_url":`. Commit. The emails will now link to it.
5. In your **old** repository: **Actions > your old workflow > ... > Disable workflow**.

From here it runs by itself. You can stop here if the emails are only for you.

## E. Sign-up for other people

GitHub Pages cannot store sign-ups, and a public repository must never hold email addresses. So the list lives in a private Google Sheet that you own.

1. Signed in to Google as the account that should send confirmations, open sheets.new and name the sheet `Autotrader subscribers`.
2. Click **Extensions > Apps Script**. Delete what is there, paste in all of `signup.gs`, and click the save icon.
3. Choose `setup` in the function menu at the top and click **Run**. Allow the permissions. Google may warn that the app is not verified; it is your own script, so choose **Advanced** and continue.
4. The **Execution log** shows `SUBSCRIBERS_KEY:` and a long code. Copy the code only.
5. Click **Deploy > New deployment**. Click the gear and choose **Web app**. Set it to run as **you**, with access for **anyone** (not "anyone with a Google account"). Click **Deploy** and copy the web app address, which ends in `/exec`.
6. On GitHub, add a fourth secret: name `SUBSCRIBERS_KEY`, value the long code.
7. Edit `config.json` on GitHub: paste the `/exec` address between the quotes after `"signup_url":`. Commit.
8. Run the workflow again with the test box ticked. The log for the **Trade** step should say `Subscribers ready to receive: 0`.
9. Sign up on your dashboard with another address of yours, press the button in the email, then set that row's `approved` cell to TRUE in the sheet.

**Every sign-up waits for your approval.** To approve automatically, change `APPROVE_FIRST` to `false` in the script, then **Deploy > Manage deployments > edit > New version**. Read the next section first.

## F. The reliable timer (about 10 minutes)

GitHub's own schedule can start late or skip a run. This timer runs in your Google account instead. Every 5 minutes it checks whether a run is due, starts it, confirms it was recorded, tries up to 3 times, and emails you if it still fails.

1. On GitHub open **your photo > Settings > Developer settings > Personal access tokens > Fine-grained tokens > Generate new token**. Name it `autotrader timer` and pick the longest expiry offered. Under **Repository access** choose **Only select repositories** and pick `multibagger-autotrader`. Under **Permissions**, add two repository permissions: **Actions: Read and write** and **Contents: Read-only**. Generate it and copy it.
2. Open script.new while signed in to Google. Delete what is there, paste in all of `timer.gs`, and save.
3. Click the gear (**Project Settings**). Under **Script properties** add one: name `GITHUB_TOKEN`, value the token. Save. Never put the token in the code or in this repository.
4. Go back to the editor, choose `start` in the function menu, click **Run**, and allow the permissions.
5. The **Execution log** must say `CONFIRMED`. A new Autotrader run appears on the Actions page within a minute.

To switch it off, run `stop`. When the token expires you get an email: make a new one and replace the value in step 3.

## Before you let the public in

SEBI requires registration as a research analyst for services that include buy, sell or hold recommendations on securities. Naming stocks the app is buying, in emails to the public, may count, even if it is free and marked as virtual. Check with a securities lawyer before approving people you do not know. The dashboard itself is also public and names the same stocks.

## What gets sent

| Email | When |
|---|---|
| Daily newsletter | After the close, about 4:07 pm. Value, Nifty 500, trades, movers, stocks closest to being sold. Fridays add the week |
| New stock alert | Straight after the run that finds it, usually about 9:40 am. About 9 a month on past prices. Also sent when a holding doubles |
| Daily trade update | After the close, every trading day, with the reason for each trade |

- You get all three. A subscriber who picks both the newsletter and the trade update gets only the newsletter, because it lists the trades.
- The first scan only records which stocks are already at the top, so no alert goes out that day.
- A stock counts as new when it enters the top 15 while passing every buy rule, after at least 175 days away.
- Up to 400 people per email. Gmail personal accounts stop at about 500 messages a day, so with all three emails keep the list under about 200.

## Runs

About 9:37 am, 12:07 pm and 2:37 pm India time for trades, and 4:07 pm for closing prices and emails. With the timer from part F they start within about 5 minutes of these times. Without it, GitHub can start late or skip one. Nothing trades after 3:30 pm or on holidays.

Change levels in `config.json`. Block a stock by adding it to `never_buy`, for example `["CUPID"]`.

## If something goes wrong

| You see | Do this |
|---|---|
| Red cross on **Save the portfolio** | Part B step 2 |
| Red cross on **deploy-pages** | Part B step 1 |
| `Missing secrets` in the log | Part C: names must match exactly |
| `SMTPAuthenticationError 535` | Make a new App Password and update `SENDER_PASSWORD` |
| `Could not read subscribers` | Part E: check the `/exec` address, access for anyone, and the key |
| Dashboard says the last run was days ago | **Actions > Autotrader > Enable workflow** |

## Limits of the backtest

It uses daily prices, 0.42% cost each way, no tax, and includes companies later delisted. 51 stocks with unreliable price adjustments were left out. The rules do not check company accounts.
