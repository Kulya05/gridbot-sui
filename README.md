# Sui Grid Bot

Automated Python grid bot for Sui Mainnet trading through DeepBook V3, controlled from Telegram.

## Features

- DeepBook V3 Indexer prices with MEXC fallback.
- Telegram controls for balance, deposit allocation, grid setup, orders, start and stop.
- Two configured pairs: `SUI/USDC` and `DEEP/USDC`.
- Volatility pause when price moves more than 3% per tick.
- DeepBook V3 PTB transaction flow using `pysui`.
- Local transaction lock protection to avoid duplicate trade submissions.

## Safety

This repository must never include live credentials or wallet material.

- Keep real values only in local `.env`.
- Use `.env.example` as the public template.
- Do not commit `grid_state.json`; it can contain runtime trading state.
- Run `scripts/check-secrets.ps1` before publishing or pushing.

## Setup

Use Python 3.11. Python 3.14 is not recommended because of `pysui` compatibility.

```powershell
python -m venv .venv
.\.venv\Scripts\pip install aiogram pysui httpx python-dotenv
Copy-Item .env.example .env
```

Fill `.env`, then create a DeepBook `BalanceManager`:

```powershell
python setup_deepbook.py
```

Copy the returned `BALANCE_MANAGER_ID` into `.env`, then run:

```powershell
python bot.py
```

## Portfolio Note

The DeepBook package, pool IDs, and coin type strings in the source are public on-chain constants. Wallet addresses, Telegram tokens, mnemonics, and `BalanceManager` IDs should stay out of public commits.
