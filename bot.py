"""
╔══════════════════════════════════════════════════════════════╗
║              SUI GRID BOT — REAL TRADING MODE               ║
║                                                              ║
║  Ціни:    DeepBook V3 Indexer (Mysten Labs)                 ║
║  Угоди:   DeepBook V3 Mainnet (реальні транзакції)          ║
║  Підпис:  Ed25519 з мнемоніки (.env)                        ║
╚══════════════════════════════════════════════════════════════╝

Залежності:
    pip install aiogram pysui httpx python-dotenv

.env файл:
    TELEGRAM_TOKEN=...
    ADMIN_ID=...
    WALLET_ADDRESS=0x...
    MNEMONIC=слово1 слово2 ... слово12
    BALANCE_MANAGER_ID=0x...   ← після запуску setup_deepbook.py
"""

import asyncio
import os
import json
import logging
import time
import httpx
from dotenv import load_dotenv

from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command
from aiogram.types import (
    ReplyKeyboardMarkup, KeyboardButton,
    InlineKeyboardMarkup, InlineKeyboardButton
)
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s"
)

load_dotenv()

TELEGRAM_TOKEN      = os.getenv("TELEGRAM_TOKEN")
ADMIN_ID            = int(os.getenv("ADMIN_ID", "0"))
WALLET_ADDRESS      = os.getenv("WALLET_ADDRESS", "")
MNEMONIC            = os.getenv("MNEMONIC", "")
BALANCE_MANAGER_ID  = os.getenv("BALANCE_MANAGER_ID", "")

# ══════════════════════════════════════════
# DEEPBOOK V3 MAINNET КОНСТАНТИ
# Джерело: https://docs.sui.io/standards/deepbookv3/contract-information
# Версія 6 (Jan 7, 2026)
# ══════════════════════════════════════════
DEEPBOOK_PKG   = "0x337f4f4f6567fcd778d5454f27c16c70e2f274cc6377ea6249ddf491482ef497"
REGISTRY_ID    = "0xaf16199a2dff736e9f07a845f23c5da6df6f756eddb631aed9d24a93efc4549d"

POOL_SUI_USDC  = "0xe05dafb5133bcffb8d59f4e12465dc0e9faeaa05e3e342a08fe135800e3e4407"
POOL_DEEP_USDC = "0xf948981b806057580f91622417534f491da5f61aeaf33d0ed8e69fd5691c95ce"
CLOCK_ID       = "0x6"

USDC_TYPE = "0xdba34672e30cb065b1f93e3ab55318768fd6fef66c15942c9f7cb846e2f900e7::usdc::USDC"
SUI_TYPE  = "0x0000000000000000000000000000000000000000000000000000000000000002::sui::SUI"
DEEP_TYPE = "0xdeeb7a4662eec9f2f3def03fb937a663dddaa2e215b8078a284d026b7946c270::deep::DEEP"

SUI_RPC            = "https://fullnode.mainnet.sui.io:443"
DEEPBOOK_INDEXER   = "https://deepbook-indexer.mainnet.mystenlabs.com"

# Мінімальний розмір ордера: 1 SUI, 10 DEEP
MIN_SUI_ORDER  = 1.0
MIN_DEEP_ORDER = 10.0
LOT_SIZE_SUI   = 0.1   # кратність ордера
SLIPPAGE       = 0.005  # 0.5% slippage tolerance
SELF_MATCHING_ALLOWED = 0

STATE_FILE = "grid_state.json"
DEX_FEE    = 0.0001   # 1 bps taker fee для SUI/USDC на DeepBook V3


# ══════════════════════════════════════════
# ПІДПИС ТРАНЗАКЦІЙ (pysui)
# ══════════════════════════════════════════
_keypair = None
_sui_client = None

async def _execute_deepbook_market_order(
    pool_id: str,
    base_type: str,
    quote_type: str,
    quantity_raw: int,
    is_bid: bool,
) -> dict:
    try:
        from pysui.sui.sui_types.scalars import ObjectID, SuiU64, SuiU8, SuiBoolean
        from pysui.sui.sui_types.address import SuiAddress
        try:
            from pysui.sui.sui_txn import AsyncTransaction as SuiTransactionAsync
        except ImportError:
            from pysui.sui.sui_txn.async_transaction import SuiTransactionAsync

        tx = SuiTransactionAsync(
            client=_sui_client,
            initial_sender=SuiAddress(WALLET_ADDRESS),
        )
        trade_proof = await tx.move_call(
            target=f"{DEEPBOOK_PKG}::balance_manager::generate_proof_as_owner",
            arguments=[ObjectID(BALANCE_MANAGER_ID)],
            type_arguments=[],
        )
        await tx.move_call(
            target=f"{DEEPBOOK_PKG}::pool::place_market_order",
            arguments=[
                ObjectID(pool_id),
                ObjectID(BALANCE_MANAGER_ID),
                trade_proof,
                SuiU64(0),
                SuiU8(SELF_MATCHING_ALLOWED),
                SuiU64(quantity_raw),
                SuiBoolean(is_bid),
                SuiBoolean(False),
                ObjectID(CLOCK_ID),
            ],
            type_arguments=[base_type, quote_type],
        )
        result = await tx.execute(gas_budget="20000000")

        if result.is_ok():
            return {"success": True, "tx_digest": str(result.result_data.digest)}
        return {"success": False, "error": str(result.result_string)}

    except Exception as e:
        return {"success": False, "error": str(e)}

def init_sui_client():
    """Ініціалізує pysui клієнт з мнемоніки. Викликається один раз."""
    global _keypair, _sui_client
    if not MNEMONIC:
        logging.error("MNEMONIC не знайдено у .env!")
        return False
    try:
        from pysui.sui.sui_config import SuiConfig
        from pysui.sui.sui_clients.async_client import SuiClient
        from pysui.abstracts.client_keypair import SignatureScheme

        cfg = SuiConfig.user_config(rpc_url=SUI_RPC)
        cfg.recover_keypair_and_address(
            scheme=SignatureScheme.ED25519,
            mnemonics=MNEMONIC,
            derivation_path="m/44'/784'/0'/0'/0'",
            make_active=True
        )
        _sui_client = SuiClient(cfg)
        logging.info("✅ pysui клієнт ініціалізовано")
        return True
    except ImportError:
        logging.error("pysui не встановлено! pip install pysui")
        return False
    except Exception as e:
        logging.error(f"Помилка ініціалізації pysui: {e}")
        return False


async def execute_market_buy(
    pair: str,
    quantity_base: float,
    price: float
) -> dict:
    """
    Виконує реальну покупку через DeepBook V3 PTB.

    pair: 'SUI_USDC' або 'DEEP_USDC'
    quantity_base: кількість базового токена (SUI або DEEP)
    price: поточна ціна для розрахунку max_quote

    Повертає: {'success': bool, 'tx_digest': str, 'error': str}
    """
    if not _sui_client or not BALANCE_MANAGER_ID:
        return {"success": False, "error": "Sui клієнт або BalanceManager не ініціалізовано"}

    # Вибираємо пул і типи монет
    if pair == "SUI_USDC":
        pool_id    = POOL_SUI_USDC
        base_type  = SUI_TYPE
        quote_type = USDC_TYPE
        base_dec   = 9
        quote_dec  = 6
        min_qty    = MIN_SUI_ORDER
        lot_size   = LOT_SIZE_SUI
    elif pair == "DEEP_USDC":
        pool_id    = POOL_DEEP_USDC
        base_type  = DEEP_TYPE
        quote_type = USDC_TYPE
        base_dec   = 6
        quote_dec  = 6
        min_qty    = MIN_DEEP_ORDER
        lot_size   = 1.0
    else:
        return {"success": False, "error": f"Невідома пара: {pair}"}

    # Округлюємо до lot_size
    qty = round(quantity_base / lot_size) * lot_size
    if qty < min_qty:
        qty = min_qty

    # Max quote = скільки USDC готові витратити (з slippage)
    max_quote = qty * price * (1 + SLIPPAGE)

    # Переводимо в мінімальні одиниці
    qty_raw       = int(qty * (10 ** base_dec))
    logging.info(
        f"[BUY] {pair}: qty={qty} @ ${price:.6f} "
        f"max_quote=${max_quote:.4f}"
    )

    try:
        result = await _execute_deepbook_market_order(
            pool_id=pool_id,
            base_type=base_type,
            quote_type=quote_type,
            quantity_raw=qty_raw,
            is_bid=True,
        )

        if result["success"]:
            digest = result["tx_digest"]
            logging.info(f"✅ BUY виконано: {digest}")
            return {"success": True, "tx_digest": digest, "qty": qty, "price": price}

        err = result["error"]
        logging.error(f"❌ BUY помилка: {err}")
        return {"success": False, "error": err}

    except Exception as e:
        logging.error(f"❌ BUY exception: {e}")
        return {"success": False, "error": str(e)}


async def execute_market_sell(
    pair: str,
    quantity_base: float,
    price: float
) -> dict:
    """
    Виконує реальний продаж через DeepBook V3 PTB.
    Аналогічно до buy але is_bid=False.
    """
    if not _sui_client or not BALANCE_MANAGER_ID:
        return {"success": False, "error": "Sui клієнт або BalanceManager не ініціалізовано"}

    if pair == "SUI_USDC":
        pool_id    = POOL_SUI_USDC
        base_type  = SUI_TYPE
        quote_type = USDC_TYPE
        base_dec   = 9
        lot_size   = LOT_SIZE_SUI
        min_qty    = MIN_SUI_ORDER
    elif pair == "DEEP_USDC":
        pool_id    = POOL_DEEP_USDC
        base_type  = DEEP_TYPE
        quote_type = USDC_TYPE
        base_dec   = 6
        lot_size   = 1.0
        min_qty    = MIN_DEEP_ORDER
    else:
        return {"success": False, "error": f"Невідома пара: {pair}"}

    qty = round(quantity_base / lot_size) * lot_size
    if qty < min_qty:
        qty = min_qty

    qty_raw = int(qty * (10 ** base_dec))

    logging.info(f"[SELL] {pair}: qty={qty} @ ${price:.6f}")

    try:
        result = await _execute_deepbook_market_order(
            pool_id=pool_id,
            base_type=base_type,
            quote_type=quote_type,
            quantity_raw=qty_raw,
            is_bid=False,
        )

        if result["success"]:
            digest = result["tx_digest"]
            logging.info(f"✅ SELL виконано: {digest}")
            return {"success": True, "tx_digest": digest, "qty": qty, "price": price}

        err = result["error"]
        logging.error(f"❌ SELL помилка: {err}")
        return {"success": False, "error": err}

    except Exception as e:
        logging.error(f"❌ SELL exception: {e}")
        return {"success": False, "error": str(e)}


# ══════════════════════════════════════════
# ЦІНИ — DeepBook V3 Indexer + MEXC fallback
# ══════════════════════════════════════════
_price_cache: dict = {}
_cache_time:  dict = {}
CACHE_TTL = 8
price_source_log: dict = {}


async def get_deepbook_price(pair: str) -> float | None:
    now = time.time()
    if pair in _price_cache and (now - _cache_time.get(pair, 0)) < CACHE_TTL:
        return _price_cache[pair]
    try:
        async with httpx.AsyncClient(timeout=6.0) as client:
            r = await client.get(f"{DEEPBOOK_INDEXER}/ticker")
            if r.status_code == 200:
                data = r.json()
                if pair in data:
                    price = float(data[pair]["last_price"])
                    if price > 0:
                        _price_cache[pair] = price
                        _cache_time[pair]  = now
                        price_source_log[pair] = "DeepBook V3"
                        return price
    except Exception as e:
        logging.warning(f"[DeepBook] {pair}: {e}")
    return None


async def get_price_fallback(pair: str) -> float | None:
    symbol = pair.replace("_USDC", "USDT").replace("_", "")
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            r = await client.get(
                f"https://api.mexc.com/api/v3/ticker/price?symbol={symbol}"
            )
            if r.status_code == 200:
                price = float(r.json()["price"])
                price_source_log[pair] = "MEXC (резерв)"
                return price
    except Exception as e:
        logging.error(f"[MEXC] {pair}: {e}")
    return None


async def get_price(pair: str) -> float | None:
    return await get_deepbook_price(pair) or await get_price_fallback(pair)


# ══════════════════════════════════════════
# БАЛАНС ГАМАНЦЯ
# ══════════════════════════════════════════
async def get_wallet_balance() -> dict:
    result = {"SUI": None, "USDC": None}
    if not WALLET_ADDRESS:
        return result
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            r = await client.post(SUI_RPC, json={
                "jsonrpc": "2.0", "id": 1,
                "method": "suix_getBalance",
                "params": [WALLET_ADDRESS, SUI_TYPE]
            })
            if r.status_code == 200:
                result["SUI"] = round(
                    int(r.json().get("result", {}).get("totalBalance", 0)) / 1e9, 4
                )
            r = await client.post(SUI_RPC, json={
                "jsonrpc": "2.0", "id": 2,
                "method": "suix_getBalance",
                "params": [WALLET_ADDRESS, USDC_TYPE]
            })
            if r.status_code == 200:
                result["USDC"] = round(
                    int(r.json().get("result", {}).get("totalBalance", 0)) / 1e6, 2
                )
    except Exception as e:
        logging.warning(f"[Wallet] {e}")
    return result


# ══════════════════════════════════════════
# FSM СТАНИ
# ══════════════════════════════════════════
class SetupDeposit(StatesGroup):
    waiting_total   = State()
    waiting_sui_pct = State()

class EditGrid(StatesGroup):
    waiting_min  = State()
    waiting_max  = State()
    waiting_step = State()


# ══════════════════════════════════════════
# ПАМ'ЯТЬ БОТА
# ══════════════════════════════════════════
def load_state() -> dict:
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE) as f:
                return json.load(f)
        except Exception:
            pass
    return {}


def save_state(state: dict):
    with open(STATE_FILE, "w") as f:
        json.dump(state, f, indent=4, ensure_ascii=False)


def get_pair_state(pair: str) -> dict:
    return load_state().get(pair, {})


# ══════════════════════════════════════════
# ГЛОБАЛЬНИЙ СТАН
# ══════════════════════════════════════════
is_trading_active  = False
price_history: dict = {}
_pending_rebuild: dict = {}
# Черга транзакцій — щоб не дублювати
_tx_in_progress: set = set()


# ══════════════════════════════════════════
# МЕНЕДЖЕР СІТКИ
# ══════════════════════════════════════════
class GridManager:
    def __init__(self, pair: str, min_p: float, max_p: float, step_pct: float):
        self.pair = pair
        self.step = step_pct
        self._ensure_grid(min_p, max_p, step_pct)

    def _ensure_grid(self, min_p, max_p, step_pct):
        state = load_state()
        if self.pair not in state:
            state[self.pair] = {
                "profit": 0.0, "total_profit": 0.0,
                "levels": [],
                "min": min_p, "max": max_p, "step": step_pct,
                "deposit": 0.0, "amount_per_level": 0.0,
            }
        if not state[self.pair]["levels"]:
            logging.info(f"🏗 Будую сітку для {self.pair}...")
            curr = min_p
            while curr <= max_p * 1.001:
                state[self.pair]["levels"].append({
                    "price": round(curr, 6), "status": "BUY",
                    "bought_at": None, "amount": 0.0,
                    "qty_base": 0.0,   # реальна кількість куплених токенів
                    "tx_buy": None,    # digest транзакції покупки
                })
                curr *= (1 + step_pct / 100)
            save_state(state)
        self.step = state[self.pair].get("step", step_pct)

    def set_deposit(self, deposit_usdc: float):
        state  = load_state()
        levels = state[self.pair]["levels"]
        count  = len(levels)
        apl    = round(deposit_usdc / count, 4) if count else 0.0
        state[self.pair]["deposit"]          = deposit_usdc
        state[self.pair]["amount_per_level"] = apl
        for i in range(count):
            state[self.pair]["levels"][i]["amount"] = apl
        save_state(state)

    def has_open_sell_orders(self) -> int:
        return sum(
            1 for l in get_pair_state(self.pair).get("levels", [])
            if l["status"] == "SELL"
        )

    def rebuild(self, min_p: float, max_p: float, step_pct: float):
        self.step = step_pct
        state = load_state()
        old   = state.get(self.pair, {})
        state[self.pair] = {
            "profit": 0.0,
            "total_profit": old.get("total_profit", 0.0) + old.get("profit", 0.0),
            "levels": [],
            "min": min_p, "max": max_p, "step": step_pct,
            "deposit": old.get("deposit", 0.0),
            "amount_per_level": 0.0,
        }
        save_state(state)
        self._ensure_grid(min_p, max_p, step_pct)
        if old.get("deposit", 0.0) > 0:
            self.set_deposit(old["deposit"])

    async def check_and_trade(self, current_price: float) -> list[str]:
        """
        Перевіряє сітку і виконує реальні транзакції через DeepBook V3.
        Повертає список повідомлень для Telegram.
        """
        state    = load_state()
        pair_st  = state[self.pair]
        levels   = pair_st["levels"]
        messages = []
        changed  = False

        for i, level in enumerate(levels):
            amount      = level.get("amount", pair_st.get("amount_per_level", 0.0))
            sell_target = round(level["price"] * (1 + self.step / 100), 6)

            # ── СИГНАЛ НА ПОКУПКУ ──
            if level["status"] == "BUY" and current_price <= level["price"]:
                lock_key = f"{self.pair}_buy_{i}"
                if lock_key in _tx_in_progress:
                    continue
                _tx_in_progress.add(lock_key)

                # Розраховуємо кількість базового токена
                qty_base = amount / level["price"] if level["price"] else 0
                if qty_base < (MIN_SUI_ORDER if self.pair == "SUI_USDC" else MIN_DEEP_ORDER):
                    _tx_in_progress.discard(lock_key)
                    continue

                # Виконуємо реальну транзакцію
                tx_result = await execute_market_buy(self.pair, qty_base, current_price)
                _tx_in_progress.discard(lock_key)

                if tx_result["success"]:
                    actual_qty = tx_result.get("qty", qty_base)
                    state[self.pair]["levels"][i].update({
                        "status":    "SELL",
                        "bought_at": current_price,
                        "amount":    amount,
                        "qty_base":  actual_qty,
                        "tx_buy":    tx_result.get("tx_digest"),
                    })
                    changed = True
                    messages.append(
                        f"🛒 <b>ПОКУПКА</b> | {self.pair}\n"
                        f"├ Ціна: <code>{current_price}$</code>\n"
                        f"├ Витрачено: <code>{amount}$</code> USDC\n"
                        f"├ Куплено: <code>{actual_qty}</code> токенів\n"
                        f"├ Контр-ордер: <code>{sell_target}$</code>\n"
                        f"└ TX: <code>{tx_result.get('tx_digest', '—')[:20]}...</code>"
                    )
                else:
                    messages.append(
                        f"⚠️ <b>ПОМИЛКА ПОКУПКИ</b> | {self.pair}\n"
                        f"├ Рівень: <code>{level['price']}$</code>\n"
                        f"└ Причина: {tx_result.get('error', '?')[:100]}"
                    )

            # ── СИГНАЛ НА ПРОДАЖ ──
            elif level["status"] == "SELL" and current_price >= sell_target:
                lock_key = f"{self.pair}_sell_{i}"
                if lock_key in _tx_in_progress:
                    continue
                _tx_in_progress.add(lock_key)

                bought_at = level.get("bought_at", level["price"])
                qty_base  = level.get("qty_base", 0.0)

                if qty_base <= 0:
                    qty_base = amount / bought_at if bought_at else 0

                tx_result = await execute_market_sell(self.pair, qty_base, current_price)
                _tx_in_progress.discard(lock_key)

                if tx_result["success"]:
                    # Правильний прибуток: виручка - витрати - комісії
                    actual_qty  = tx_result.get("qty", qty_base)
                    gross_sell  = actual_qty * current_price
                    fee_buy     = amount * DEX_FEE
                    fee_sell    = gross_sell * DEX_FEE
                    net_profit  = round(gross_sell - amount - fee_buy - fee_sell, 4)
                    profit_pct  = round(net_profit / amount * 100, 2) if amount else 0

                    state[self.pair]["profit"] = round(
                        pair_st.get("profit", 0) + net_profit, 4
                    )
                    state[self.pair]["levels"][i].update({
                        "status": "BUY", "bought_at": None,
                        "qty_base": 0.0, "tx_buy": None,
                    })
                    changed = True
                    messages.append(
                        f"✅ <b>ПРОДАЖ</b> | {self.pair}\n"
                        f"├ Куплено по: <code>{bought_at}$</code>\n"
                        f"├ Продано по: <code>{current_price}$</code>\n"
                        f"├ Обсяг: <code>{actual_qty}</code> токенів\n"
                        f"├ Прибуток: <b>+{net_profit}$ (+{profit_pct}%)</b>\n"
                        f"├ Всього: <b>{round(state[self.pair]['profit'], 4)}$</b>\n"
                        f"└ TX: <code>{tx_result.get('tx_digest', '—')[:20]}...</code>"
                    )
                else:
                    messages.append(
                        f"⚠️ <b>ПОМИЛКА ПРОДАЖУ</b> | {self.pair}\n"
                        f"├ Рівень: <code>{sell_target}$</code>\n"
                        f"└ Причина: {tx_result.get('error', '?')[:100]}"
                    )

        if changed:
            save_state(state)
        return messages

    def info(self) -> dict:
        data   = get_pair_state(self.pair)
        levels = data.get("levels", [])
        apl    = data.get("amount_per_level", 0.0)
        sell_l = [l for l in levels if l["status"] == "SELL"]
        frozen = sum(l.get("amount", apl) for l in sell_l)
        return {
            "profit":       round(data.get("profit", 0), 4),
            "total_profit": round(data.get("total_profit", 0), 4),
            "total":        len(levels),
            "buy_ready":    sum(1 for l in levels if l["status"] == "BUY"),
            "sell_ready":   len(sell_l),
            "min":          data.get("min", "?"),
            "max":          data.get("max", "?"),
            "step":         data.get("step", "?"),
            "deposit":      data.get("deposit", 0.0),
            "amount_per_level": apl,
            "frozen_usdc":  round(frozen, 2),
            "free_usdc":    round(data.get("deposit", 0.0) - frozen, 2),
        }

    def open_orders(self) -> list[dict]:
        data   = get_pair_state(self.pair)
        levels = data.get("levels", [])
        apl    = data.get("amount_per_level", 0.0)
        result = []
        for i, l in enumerate(levels):
            if l["status"] == "SELL":
                bought_at   = l.get("bought_at", l["price"])
                amount      = l.get("amount", apl)
                qty         = l.get("qty_base", 0.0)
                sell_target = round(l["price"] * (1 + self.info()["step"] / 100), 6)
                result.append({
                    "idx":       i + 1,
                    "bought_at": bought_at,
                    "sell_at":   sell_target,
                    "amount":    amount,
                    "qty":       qty,
                    "tx_buy":    l.get("tx_buy"),
                })
        return result


# ══════════════════════════════════════════
# ВОЛАТИЛЬНІСТЬ
# ══════════════════════════════════════════
def is_volatile(pair: str, price: float, threshold: float = 3.0) -> bool:
    hist = price_history.setdefault(pair, [])
    hist.append(price)
    if len(hist) > 60:
        hist.pop(0)
    if len(hist) >= 2:
        return abs((hist[-1] - hist[-2]) / hist[-2]) * 100 >= threshold
    return False


# ══════════════════════════════════════════
# ІНІЦІАЛІЗАЦІЯ
# ══════════════════════════════════════════
grid_sui  = GridManager("SUI_USDC",  0.82,   1.15,   2.5)
grid_deep = GridManager("DEEP_USDC", 0.0240, 0.0350, 3.0)
all_grids = [grid_sui, grid_deep]

bot = Bot(token=TELEGRAM_TOKEN)
dp  = Dispatcher(storage=MemoryStorage())


# ══════════════════════════════════════════
# КЛАВІАТУРА
# ══════════════════════════════════════════
def main_keyboard():
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text="📊 Статус"),    KeyboardButton(text="💹 Ціни")],
            [KeyboardButton(text="▶️ Запустити"), KeyboardButton(text="⏹ Зупинити")],
            [KeyboardButton(text="📋 Ордери"),    KeyboardButton(text="💼 Баланс")],
            [KeyboardButton(text="⚙️ Сітка"),     KeyboardButton(text="💰 Депозит")],
            [KeyboardButton(text="🗑 Скинути прибуток")],
        ],
        resize_keyboard=True
    )

def is_admin(msg: types.Message) -> bool:
    return msg.from_user.id == ADMIN_ID


# ══════════════════════════════════════════
# HANDLERS
# ══════════════════════════════════════════

@dp.message(Command("start"))
async def cmd_start(message: types.Message):
    if not is_admin(message): return
    bm_ok  = "✅" if BALANCE_MANAGER_ID else "❌ не вказано у .env"
    key_ok = "✅" if MNEMONIC else "❌ не вказано у .env"
    await message.answer(
        "👋 <b>Sui Grid Bot — Реальний трейдинг</b>\n\n"
        f"🔑 Мнемоніка: {key_ok}\n"
        f"🏦 BalanceManager: {bm_ok}\n"
        f"📡 Ціни: DeepBook V3 Indexer\n"
        f"⚡️ Угоди: DeepBook V3 Mainnet\n\n"
        "⚠️ Встанови депозит через <b>💰 Депозит</b> перед стартом.\n\n"
        "Обери дію 👇",
        reply_markup=main_keyboard(),
        parse_mode="HTML"
    )


@dp.message(F.text == "📊 Статус")
async def btn_status(message: types.Message):
    if not is_admin(message): return
    icon = "🟢 <b>АКТИВНИЙ</b>" if is_trading_active else "🔴 <b>ЗУПИНЕНИЙ</b>"
    bm_short = f"{BALANCE_MANAGER_ID[:8]}...{BALANCE_MANAGER_ID[-4:]}" if BALANCE_MANAGER_ID else "не вказано"
    text = f"📊 <b>Статус бота</b> — {icon}\n"
    text += f"🏦 BalanceManager: <code>{bm_short}</code>\n\n"

    for g in all_grids:
        info  = g.info()
        price = await get_price(g.pair)
        src   = price_source_log.get(g.pair, "—")
        p_str = f"{price}$" if price else "недоступна"
        dep_str = f"${info['deposit']}" if info["deposit"] > 0 else "не встановлено"

        text += (
            f"━━━━━━━━━━━━━━━\n"
            f"🔹 <b>{g.pair}</b>\n"
            f"├ Ціна: <code>{p_str}</code> <i>({src})</i>\n"
            f"├ Діапазон: <code>{info['min']}$–{info['max']}$</code> крок <code>{info['step']}%</code>\n"
            f"├ Депозит: <code>{dep_str}</code> | На рівень: <code>${info['amount_per_level']}</code>\n"
            f"├ Рівнів: <code>{info['total']}</code> "
            f"(BUY: <code>{info['buy_ready']}</code> | SELL: <code>{info['sell_ready']}</code>)\n"
            f"├ 💼 В ордерах: <code>${info['frozen_usdc']}</code>\n"
            f"├ 💵 Вільно: <code>${info['free_usdc']}</code>\n"
            f"├ 💰 Сесія: <b>+{info['profit']}$</b>\n"
            f"└ 📈 Всього: <b>+{info['total_profit']}$</b>\n\n"
        )

    await message.answer(text, parse_mode="HTML")


@dp.message(F.text == "💹 Ціни")
async def btn_prices(message: types.Message):
    if not is_admin(message): return
    lines = ["💹 <b>Поточні ціни (DeepBook V3)</b>\n"]
    for g in all_grids:
        price = await get_price(g.pair)
        src   = price_source_log.get(g.pair, "—")
        lines.append(
            f"• <b>{g.pair}</b>: <code>{price if price else '??'}$</code> <i>({src})</i>"
        )
    await message.answer("\n".join(lines), parse_mode="HTML")


@dp.message(F.text == "💼 Баланс")
async def btn_balance(message: types.Message):
    if not is_admin(message): return
    await message.answer("⏳ Запитую баланс...", parse_mode="HTML")
    bal       = await get_wallet_balance()
    sui_price = await get_price("SUI_USDC")
    sui_val   = f" (~<code>${round(bal['SUI'] * sui_price, 2)}</code>)" if bal["SUI"] and sui_price else ""
    addr_s    = f"{WALLET_ADDRESS[:6]}...{WALLET_ADDRESS[-4:]}" if WALLET_ADDRESS else "?"
    await message.answer(
        f"💼 <b>Баланс гаманця</b>\n<i>{addr_s}</i>\n\n"
        f"├ SUI:  <code>{bal['SUI']}</code>{sui_val}\n"
        f"└ USDC: <code>{bal['USDC']}</code> USDC\n\n"
        f"<i>⚡️ Реальний трейдинг — баланс змінюється після кожної угоди</i>",
        parse_mode="HTML"
    )


@dp.message(F.text == "📋 Ордери")
async def btn_orders(message: types.Message):
    if not is_admin(message): return
    text    = "📋 <b>Відкриті ордери (SELL)</b>\n\n"
    has_any = False

    for g in all_grids:
        orders = g.open_orders()
        if not orders:
            text += f"<b>{g.pair}</b>: немає відкритих ордерів\n\n"
            continue
        has_any = True
        info    = g.info()
        text   += f"<b>{g.pair}</b> — {len(orders)} ордерів\n"
        text   += f"💼 В ордерах: <code>${info['frozen_usdc']}</code> | Вільно: <code>${info['free_usdc']}</code>\n\n"
        for o in orders:
            tx = f"\n     TX: <code>{o['tx_buy'][:12]}...</code>" if o.get("tx_buy") else ""
            text += (
                f"  #{o['idx']}  "
                f"куп. <code>{o['bought_at']}$</code> → "
                f"прод. <code>{o['sell_at']}$</code>  "
                f"| <code>{round(o['qty'], 4)}</code> tok "
                f"| <code>${o['amount']}</code>{tx}\n"
            )
        text += "\n"

    if not has_any:
        text += "<i>Всі рівні вільні</i>"
    await message.answer(text, parse_mode="HTML")


@dp.message(F.text == "▶️ Запустити")
async def btn_start(message: types.Message):
    if not is_admin(message): return
    global is_trading_active

    if not BALANCE_MANAGER_ID:
        await message.answer(
            "❌ <b>BALANCE_MANAGER_ID не вказано у .env!</b>\n\n"
            "Спочатку запусти: <code>python setup_deepbook.py</code>\n"
            "і додай отриманий ID у .env",
            parse_mode="HTML"
        )
        return

    if not MNEMONIC:
        await message.answer("❌ <b>MNEMONIC не вказано у .env!</b>", parse_mode="HTML")
        return

    if not any(g.info()["deposit"] > 0 for g in all_grids):
        await message.answer(
            "⚠️ Спочатку встанови депозит через <b>💰 Депозит</b>",
            parse_mode="HTML"
        )
        return

    if is_trading_active:
        await message.answer("⚠️ Бот вже працює.")
        return

    is_trading_active = True
    await message.answer(
        "✅ <b>Реальний трейдинг запущено!</b>\n\n"
        "⚡️ Угоди виконуються через DeepBook V3 Mainnet.\n"
        "💸 Кожна угода — реальна транзакція на блокчейні.\n"
        "Сповіщення з TX digest приходитимуть сюди.",
        parse_mode="HTML"
    )


@dp.message(F.text == "⏹ Зупинити")
async def btn_stop(message: types.Message):
    if not is_admin(message): return
    global is_trading_active
    if not is_trading_active:
        await message.answer("⚠️ Бот і так не активний.")
        return
    is_trading_active = False
    await message.answer(
        "⏹ <b>Торги зупинено.</b>\n"
        "Відкриті SELL ордери залишаються — бот продасть їх при відновленні.",
        parse_mode="HTML"
    )


@dp.message(F.text == "🗑 Скинути прибуток")
async def btn_reset(message: types.Message):
    if not is_admin(message): return
    state = load_state()
    for g in all_grids:
        if g.pair in state:
            state[g.pair]["profit"] = 0.0
    save_state(state)
    await message.answer("🗑 Прибуток сесії скинуто. Загальний збережено.", parse_mode="HTML")


# ── ДЕПОЗИТ FSM ──────────────────────────────────────────────

@dp.message(F.text == "💰 Депозит")
async def btn_deposit(message: types.Message, state: FSMContext):
    if not is_admin(message): return
    bal      = await get_wallet_balance()
    usdc_str = f"{bal['USDC']}$" if bal["USDC"] is not None else "невідомо"
    await state.set_state(SetupDeposit.waiting_total)
    await message.answer(
        f"💰 <b>Налаштування депозиту</b>\n\n"
        f"Реальний баланс USDC на гаманці: <code>{usdc_str}</code>\n\n"
        f"Скільки USDC виділяєш на торгівлю?\n"
        f"(наприклад: <code>100</code>):",
        parse_mode="HTML"
    )


@dp.message(SetupDeposit.waiting_total)
async def fsm_dep_total(message: types.Message, state: FSMContext):
    try:
        val = float(message.text.replace(",", "."))
        if val <= 0: raise ValueError
    except ValueError:
        await message.answer("❌ Введи позитивне число:")
        return
    await state.update_data(total=val)
    await state.set_state(SetupDeposit.waiting_sui_pct)
    await message.answer(
        f"✅ Загальний депозит: <code>{val}$</code>\n\n"
        f"Скільки % на <b>SUI/USDC</b>? (решта → DEEP/USDC)\n"
        f"Наприклад <code>70</code> → SUI: ${round(val*0.7,2)}, DEEP: ${round(val*0.3,2)}",
        parse_mode="HTML"
    )


@dp.message(SetupDeposit.waiting_sui_pct)
async def fsm_dep_pct(message: types.Message, state: FSMContext):
    try:
        pct = float(message.text.replace(",", "."))
        if not 1 <= pct <= 99: raise ValueError
    except ValueError:
        await message.answer("❌ Введи відсоток від 1 до 99:")
        return
    data     = await state.get_data()
    await state.clear()
    total    = data["total"]
    sui_dep  = round(total * pct / 100, 2)
    deep_dep = round(total - sui_dep, 2)
    grid_sui.set_deposit(sui_dep)
    grid_deep.set_deposit(deep_dep)
    si = grid_sui.info()
    di = grid_deep.info()
    await message.answer(
        f"✅ <b>Депозит встановлено!</b>\n\n"
        f"🔹 <b>SUI/USDC</b>: <code>${sui_dep}</code> ({pct}%) | на рівень: <code>${si['amount_per_level']}</code>\n"
        f"🔹 <b>DEEP/USDC</b>: <code>${deep_dep}</code> ({round(100-pct)}%) | на рівень: <code>${di['amount_per_level']}</code>\n\n"
        f"Натискай <b>▶️ Запустити</b>",
        parse_mode="HTML"
    )


# ── СІТКА FSM ────────────────────────────────────────────────

@dp.message(F.text == "⚙️ Сітка")
async def btn_grid(message: types.Message, state: FSMContext):
    if not is_admin(message): return
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="SUI/USDC",  callback_data="edit_SUI_USDC")],
        [InlineKeyboardButton(text="DEEP/USDC", callback_data="edit_DEEP_USDC")],
    ])
    await message.answer("⚙️ Яку пару налаштувати?", reply_markup=kb)


@dp.callback_query(F.data.startswith("edit_"))
async def cb_pair(callback: types.CallbackQuery, state: FSMContext):
    pair = callback.data.replace("edit_", "")
    await state.update_data(pair=pair)
    await state.set_state(EditGrid.waiting_min)
    for g in all_grids:
        if g.pair == pair:
            info = g.info()
            await callback.message.answer(
                f"⚙️ <b>{pair}</b>\n"
                f"Зараз: <code>{info['min']}$–{info['max']}$</code>, крок <code>{info['step']}%</code>\n\n"
                f"Введи <b>нижню межу</b>:",
                parse_mode="HTML"
            )
    await callback.answer()


@dp.message(EditGrid.waiting_min)
async def fsm_min(message: types.Message, state: FSMContext):
    try:
        val = float(message.text.replace(",", "."))
    except ValueError:
        await message.answer("❌ Невірне число:")
        return
    await state.update_data(min_price=val)
    await state.set_state(EditGrid.waiting_max)
    await message.answer(f"✅ Нижня: <code>{val}$</code>\n\nВведи <b>верхню межу</b>:", parse_mode="HTML")


@dp.message(EditGrid.waiting_max)
async def fsm_max(message: types.Message, state: FSMContext):
    try:
        val = float(message.text.replace(",", "."))
    except ValueError:
        await message.answer("❌ Невірне число:")
        return
    data = await state.get_data()
    if val <= data["min_price"]:
        await message.answer("❌ Верхня має бути більше нижньої:")
        return
    await state.update_data(max_price=val)
    await state.set_state(EditGrid.waiting_step)
    await message.answer(f"✅ Верхня: <code>{val}$</code>\n\nВведи <b>крок</b> у %:", parse_mode="HTML")


@dp.message(EditGrid.waiting_step)
async def fsm_step(message: types.Message, state: FSMContext):
    try:
        val = float(message.text.replace(",", "."))
        if not 0 < val <= 20: raise ValueError
    except ValueError:
        await message.answer("❌ Крок від 0.1 до 20:")
        return

    data = await state.get_data()
    await state.clear()
    pair, min_p, max_p, step = data["pair"], data["min_price"], data["max_price"], val

    for g in all_grids:
        if g.pair == pair:
            open_c = g.has_open_sell_orders()
            if open_c > 0:
                _pending_rebuild[pair] = {"min": min_p, "max": max_p, "step": step}
                kb = InlineKeyboardMarkup(inline_keyboard=[[
                    InlineKeyboardButton(text="✅ Так", callback_data=f"confirm_rebuild_{pair}"),
                    InlineKeyboardButton(text="❌ Ні",  callback_data=f"cancel_rebuild_{pair}"),
                ]])
                frozen = g.info()["frozen_usdc"]
                await message.answer(
                    f"⚠️ <b>Увага!</b> {open_c} відкритих ордерів на <code>${frozen}</code>.\n"
                    f"Rebuild закриє їх без прибутку. Продовжити?",
                    reply_markup=kb, parse_mode="HTML"
                )
                return
            g.rebuild(min_p, max_p, step)
            info = g.info()
            await message.answer(
                f"✅ <b>{pair} перебудовано!</b>\n"
                f"<code>{min_p}$–{max_p}$</code>, крок <code>{step}%</code>, рівнів: <code>{info['total']}</code>",
                parse_mode="HTML"
            )
            return


@dp.callback_query(F.data.startswith("confirm_rebuild_"))
async def cb_confirm(callback: types.CallbackQuery):
    pair   = callback.data.replace("confirm_rebuild_", "")
    params = _pending_rebuild.pop(pair, None)
    if not params:
        await callback.message.answer("❌ Параметри не знайдено.")
        await callback.answer()
        return
    for g in all_grids:
        if g.pair == pair:
            g.rebuild(params["min"], params["max"], params["step"])
            info = g.info()
            await callback.message.answer(
                f"✅ <b>{pair} перебудовано!</b> Рівнів: <code>{info['total']}</code>\n"
                f"<i>Попередній прибуток збережено в загальній статистиці.</i>",
                parse_mode="HTML"
            )
    await callback.answer()


@dp.callback_query(F.data.startswith("cancel_rebuild_"))
async def cb_cancel(callback: types.CallbackQuery):
    _pending_rebuild.pop(callback.data.replace("cancel_rebuild_", ""), None)
    await callback.message.answer("↩️ Перебудову скасовано.")
    await callback.answer()


# ══════════════════════════════════════════
# ТОРГОВИЙ ЦИКЛ
# ══════════════════════════════════════════
async def trading_loop():
    paused: set = set()

    while True:
        if is_trading_active:
            for g in all_grids:
                if g.info()["deposit"] <= 0:
                    continue
                price = await get_price(g.pair)
                if not price:
                    logging.warning(f"Немає ціни для {g.pair}")
                    continue

                if is_volatile(g.pair, price):
                    if g.pair not in paused:
                        paused.add(g.pair)
                        try:
                            await bot.send_message(
                                ADMIN_ID,
                                f"⚠️ <b>Висока волатильність!</b>\n"
                                f"<b>{g.pair}</b> призупинено (>3% за такт).\n"
                                f"Торги відновляться автоматично.",
                                parse_mode="HTML"
                            )
                        except Exception:
                            pass
                    continue

                if g.pair in paused:
                    paused.discard(g.pair)
                    try:
                        await bot.send_message(
                            ADMIN_ID,
                            f"✅ <b>{g.pair}</b> — ринок стабільний, відновлюю.",
                            parse_mode="HTML"
                        )
                    except Exception:
                        pass

                events = await g.check_and_trade(price)
                for ev in events:
                    try:
                        await bot.send_message(ADMIN_ID, ev, parse_mode="HTML")
                    except Exception:
                        pass

        await asyncio.sleep(10)


# ══════════════════════════════════════════
# ЗАПУСК
# ══════════════════════════════════════════
async def main():
    logging.info("🚀 Grid Bot | DeepBook V3 Real Trading | Mainnet")

    # Ініціалізуємо Sui клієнт
    if not init_sui_client():
        logging.warning(
            "⚠️  Sui клієнт не ініціалізовано — торги будуть недоступні. "
            "Перевір MNEMONIC у .env і встанови pysui."
        )

    if not BALANCE_MANAGER_ID:
        logging.warning(
            "⚠️  BALANCE_MANAGER_ID не вказано! "
            "Запусти setup_deepbook.py спочатку."
        )

    asyncio.create_task(trading_loop())
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
