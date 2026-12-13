# 📈 Market Pulse

A free, serverless market-intelligence bot that runs on GitHub Actions:

- **☀️🌙 AI market brief:** twice a day on Telegram (~8am and ~9pm SGT), sent as short messages: market pulse and economic calendar, sector watch (AI/semis, cyber, biotech, energy, rates), watchlist, world situation, and **☕ Thoughts during coffee time** (one world issue, both sides, and a question to think about during the day).
- **🐋 Insider & whale tracker:** hourly checks of SEC EDGAR for insider open-market buys, large insider sales (with 10b5-1 plan detection), 5%+ stake filings (13D/13G), and unusual trading volume.
- **🖥 Dashboard:** a terminal-style web page on GitHub Pages that shows everything above, with a history of past briefs.

**Stack:** Python · GitHub Actions (cron) · Gemini API · Telegram Bot API · SEC EDGAR · Yahoo Finance · GitHub Pages
**Cost:** $0. No server and no card needed.

```
.github/workflows/brief.yml    schedules for the 2 daily briefs
.github/workflows/whales.yml   hourly whale/insider scan
config.yaml                    ← tickers, sectors, thresholds (edit this)
src/brief.py                   brief: data → Gemini → Telegram
src/whales.py                  SEC Form 4 / 13D/G parser + volume spikes
src/market_data.py, news.py    Yahoo prices, RSS headlines, econ calendar
docs/                          dashboard (GitHub Pages) + data/*.json
tests/test_offline.py          offline tests (no network needed)
```

## 🏗 Architecture

**Live dashboard:** https://londonbridgess.github.io/market-news/

```mermaid
flowchart LR
    subgraph Actions[GitHub Actions - cron]
        B[brief.py]
        W[whales.py]
    end
    Y[Yahoo Finance prices] --> B
    N[RSS headlines + economic calendar] --> B
    B --> G[Gemini API]
    G --> B
    B --> T[Telegram bot - send only]
    E[SEC EDGAR: Form 4, 13D/13G] --> W
    W --> T
    B --> D[(docs/data/*.json)]
    W --> D
    D --> P[GitHub Pages dashboard]
```

**Security:** least-privilege tokens, SHA-pinned Actions and hash-pinned dependencies (details in the 🔐 Security notes section below).

---

## ⚙️ Setup (about 20 minutes, works on a Chromebook)

### 1 · Telegram bot
1. In Telegram, open **@BotFather**, send `/newbot` and follow the prompts. Copy the **bot token**.
2. Open your new bot and send it any message (for example `hi`).
3. In Chrome, open `https://api.telegram.org/bot<YOUR_TOKEN>/getUpdates`
   and find `"chat":{"id": 123456789`. That number is your **chat ID**.

### 2 · Gemini API key (free)
Go to **aistudio.google.com**, choose **Get API key**, then **Create API key**, and copy it.

### 3 · GitHub repo
1. On GitHub, create a **new public repository** called `market-news` (public = free Pages and unlimited Actions minutes).
2. Unzip `market-pulse.zip` in the Chromebook **Files** app. Click **⋮** and turn on **Show hidden files**, so the `.github` folder is visible.
3. In the repo, choose **Add file → Upload files** and drag in **everything inside** the `market-pulse` folder, including `.github`. Commit.
4. Check that `.github/workflows/` shows up in the repo. If it doesn't, use **Add file → Create new file**, name it `.github/workflows/brief.yml`, paste the file's contents, and do the same for `whales.yml`.

### 4 · Secrets (never put keys in code)
In the repo, go to **Settings → Secrets and variables → Actions → New repository secret** and add:

| Name | Value |
|---|---|
| `TELEGRAM_BOT_TOKEN` | token from BotFather |
| `TELEGRAM_CHAT_ID` | your chat ID |
| `GEMINI_API_KEY` | key from AI Studio |
| `SEC_USER_AGENT` | `Your Name your@email.com` (the SEC asks scripts to identify themselves) |

### 5 · Permissions and Pages
- **Settings → Actions → General → Workflow permissions:** choose **Read and write**, then **Save**.
- **Settings → Pages → Source:** choose **Deploy from a branch**, then **main** and **/docs**, then **Save**.
  Your dashboard will be at `https://<username>.github.io/market-news/`

### 6 · Test it
Go to **Actions → Market brief → Run workflow**, pick `morning`, and click **Run**. Messages should arrive in about 1–2 minutes.
Then go to **Actions → Whale tracker → Run workflow**.

After that, everything runs automatically.

---

## 🕒 Schedule (SGT)

| What | When |
|---|---|
| Morning recap | ~8:00am Tue–Sat (after each US session) |
| Pre-open brief | ~9:00pm Mon–Fri |
| Whale scan | every hour (volume spikes only during US market hours) |

GitHub can run scheduled jobs a few minutes late at busy times. That's normal.

## 🛠 Customise
Edit **`config.yaml`** to add or remove tickers, change sectors and news searches, set the insider-sale threshold, or change the volume multiple. To change the times, edit the `cron:` lines (they're in **UTC**, so SGT = UTC + 8).

## 🧪 Run locally
```bash
pip install --require-hashes -r requirements.txt
python -m tests.test_offline          # offline tests
# update pins: edit requirements.in, then
# uv pip compile requirements.in --python-version 3.12 --generate-hashes -o requirements.txt
python -m src.brief --dry-run         # print the brief instead of sending
python -m src.whales --dry-run
```

## 🔐 Security notes
- **Secrets:** API keys live only in GitHub encrypted Actions secrets, are masked in logs, and are given only to the single step that needs them. Nothing sensitive is ever written to `docs/data/`.
- **Least privilege:** the default workflow token is read-only. Write access is granted per job, and the token is only handed to the final "save data" step (`persist-credentials: false`), so Python packages never see a git credential.
- **Supply chain:** GitHub Actions are pinned to full commit SHAs, and every Python package (including dependencies of dependencies) is pinned to an exact version with SHA-256 hashes (`pip install --require-hashes`). Dependabot opens weekly PRs for updates.
- **Injection:** workflow inputs go through environment variables, never inlined into shell. The bot never reads incoming Telegram messages (send-only), so there are no commands to abuse.
- **XSS:** the dashboard inserts all text with `textContent`; Telegram output is HTML-escaped.
- **Token hygiene:** network errors are logged without URLs (the Telegram token is part of the API URL).
- **Repo settings to enable:** Settings → Advanced Security → turn on **Secret Protection + Push protection**, **Dependabot alerts**, **Dependabot security updates**. Account: enable **2FA**.

## 🩹 Troubleshooting
- **No Telegram message:** open the failed run in the **Actions** tab and read the log. Check the secret names (exact spelling) and that you messaged your bot once.
- **"AI summary unavailable":** Gemini hit a limit or the model name changed. Update `gemini_model` in `config.yaml`.
- **Dashboard still shows sample data:** it switches to real data after the first successful run. Refresh after about 1 minute.

*Not financial advice. Data may be delayed.*
