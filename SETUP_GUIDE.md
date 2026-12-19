# Setup guide (Step 1)

## A. Create a Bitget Demo API key (virtual money)
1. Log in to bitget.com (KYC must be complete).
2. Switch the account to **Demo** mode (toggle near your profile / "Demo Trading").
3. Go to **Personal Center > API Key Management > Create Demo API Key**.
4. Permissions: **Read + Trade only** (include Futures trading, the bot shorts via USDT-M futures at 1x). Do **not** enable Withdraw or Transfer.
5. Set a passphrase and write down the API key, secret and passphrase.
6. Never paste these keys into chat. They go only into the `.env` file on your server.

After creating it, make sure the demo **USDT-M Futures** account holds the demo USDT
(transfer from spot to futures inside the demo account if needed).

## B. Get a small server that runs 24/7
Any Linux VPS with 1 vCPU / 1 GB RAM is enough (roughly INR 400 to 800 per month):
AWS Lightsail (Mumbai), DigitalOcean (Bangalore), Hetzner, or Oracle Cloud free tier.
Choose Ubuntu 24.04.

## C. Install and run the bot on the server
```bash
sudo apt update && sudo apt install -y python3-venv git
git clone https://github.com/<you>/crypto-trading-bot.git && cd crypto-trading-bot
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env && nano .env      # paste demo keys, set TRADING_MODE=demo
python -m bot.main --once              # one test pass
```

Keep it running after you log out (systemd service):
```bash
sudo tee /etc/systemd/system/tradingbot.service >/dev/null <<UNIT
[Unit]
Description=Crypto trading bot
After=network-online.target
[Service]
WorkingDirectory=$PWD
ExecStart=$PWD/.venv/bin/python -m bot.main
Restart=always
User=$USER
[Install]
WantedBy=multi-user.target
UNIT
sudo systemctl daemon-reload && sudo systemctl enable --now tradingbot
journalctl -u tradingbot -f            # watch the logs
```

## Modes
| TRADING_MODE | What happens |
|---|---|
| `paper` | Local simulation with live Bitget prices. No key needed. |
| `demo`  | Real orders on Bitget's demo account (virtual funds). |
| `live`  | REAL MONEY. Also needs `I_APPROVE_REAL_MONEY=yes`. Step 4 only. |
