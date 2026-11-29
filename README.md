# Tide ($TIDE)

Read the tide before it turns.

Tide compares hourly funding on Hyperliquid with Binance and posts a Telegram alert when the gap is large enough to beat trading costs within about two days (a funding carry setup). Alerts are public and free: https://t.me/tidealerts

## Status

- Telegram carry alerts: live. The bot is `tide_bot.py`, standard library only, no API keys.
- Website: preview with sample data (`tide.html`)
- Live dashboard: in development
- Token contract: not deployed yet
- Contracts will be published here and verified on the Elysium explorer before launch

## Run the bot

Set `TELEGRAM_TOKEN` and `TELEGRAM_CHAT_ID` as environment variables, then run `python3 tide_bot.py`. Never put the token in the code.

## Principles

- Non-custodial: Tide never holds user funds or asks for keys
- Supply and allocation published in full before any sale
- No APY, no staking rewards, no guaranteed return
- $TIDE is a utility token for a software product, not an investment

## Risk

Funding changes every hour. Carry trades need margin on two exchanges and can lose money. Crypto tokens can lose all their value. Nothing here is financial advice.

## Contact

tideelysium@proton.me
