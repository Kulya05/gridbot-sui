"""
╔══════════════════════════════════════════════════════════════╗
║        DEEPBOOK V3 — ОДНОРАЗОВЕ НАЛАШТУВАННЯ                ║
║                                                              ║
║  Запускається ОДИН РАЗ перед стартом реального трейдингу.   ║
║  Створює BalanceManager на Sui Mainnet.                     ║
║                                                              ║
║  Після виконання: скопіюй BALANCE_MANAGER_ID у .env         ║
╚══════════════════════════════════════════════════════════════╝

Встанови залежності:
    pip install pysui httpx python-dotenv

Запуск:
    python setup_deepbook.py
"""

import asyncio
import os
import httpx
from dotenv import load_dotenv

load_dotenv()

# ── Конфіг ───────────────────────────────────────────────────
MNEMONIC       = os.getenv("MNEMONIC")          # seed phrase з .env
SUI_RPC        = "https://fullnode.mainnet.sui.io:443"

# ── DeepBook V3 Mainnet (актуально станом на Jan 2026) ───────
DEEPBOOK_PKG   = "0x337f4f4f6567fcd778d5454f27c16c70e2f274cc6377ea6249ddf491482ef497"
REGISTRY_ID    = "0xaf16199a2dff736e9f07a845f23c5da6df6f756eddb631aed9d24a93efc4549d"
BALANCE_MANAGER_TYPE = f"{DEEPBOOK_PKG}::balance_manager::BalanceManager"

# ── Типи монет ───────────────────────────────────────────────
USDC_TYPE = "0xdba34672e30cb065b1f93e3ab55318768fd6fef66c15942c9f7cb846e2f900e7::usdc::USDC"
SUI_TYPE  = "0x0000000000000000000000000000000000000000000000000000000000000002::sui::SUI"

# ── Пули ─────────────────────────────────────────────────────
POOL_SUI_USDC  = "0xe05dafb5133bcffb8d59f4e12465dc0e9faeaa05e3e342a08fe135800e3e4407"
POOL_DEEP_USDC = "0xf948981b806057580f91622417534f491da5f61aeaf33d0ed8e69fd5691c95ce"


async def rpc(method: str, params: list) -> dict:
    async with httpx.AsyncClient(timeout=15.0) as client:
        r = await client.post(SUI_RPC, json={
            "jsonrpc": "2.0", "id": 1,
            "method": method, "params": params
        })
        return r.json()


async def get_address_from_mnemonic() -> tuple[str, str]:
    """
    Деривує адресу і приватний ключ з мнемоніки через pysui.
    Повертає (address, private_key_base64).
    """
    try:
        from pysui.sui.sui_config import SuiConfig
        from pysui.abstracts.client_keypair import SignatureScheme

        cfg = SuiConfig.user_config(rpc_url=SUI_RPC)
        _, address = cfg.recover_keypair_and_address(
            scheme=SignatureScheme.ED25519,
            mnemonics=MNEMONIC,
            derivation_path="m/44'/784'/0'/0'/0'",
            make_active=True
        )
        return str(address), None

    except ImportError:
        print("⚠️  pysui не встановлено. Встанови: pip install pysui")
        raise


async def check_balance(address: str) -> dict:
    """Перевіряє баланси SUI і USDC на гаманці."""
    result = {}

    # SUI
    r = await rpc("suix_getBalance", [address, SUI_TYPE])
    raw = int(r.get("result", {}).get("totalBalance", 0))
    result["SUI"] = raw / 1e9

    # USDC
    r = await rpc("suix_getBalance", [address, USDC_TYPE])
    raw = int(r.get("result", {}).get("totalBalance", 0))
    result["USDC"] = raw / 1e6

    return result


async def create_balance_manager(address: str) -> str | None:
    """
    Створює BalanceManager через PTB і повертає його ID.

    DeepBook V3 BalanceManager створюється через PTB:
    balance_manager::new() -> transfer::public_share_object()

    Для підпису PTB використовується pysui.
    """
    print("\n🏗  Створюю BalanceManager на Sui Mainnet...")
    print("   Це займе ~5 секунд і коштує ~0.001 SUI газу\n")

    try:
        from pysui.sui.sui_clients.async_client import SuiClient
        from pysui.sui.sui_config import SuiConfig
        from pysui.abstracts.client_keypair import SignatureScheme
        from pysui.sui.sui_types.address import SuiAddress
        try:
            from pysui.sui.sui_txn import AsyncTransaction as SuiTransactionAsync
        except ImportError:
            from pysui.sui.sui_txn.async_transaction import SuiTransactionAsync

        cfg = SuiConfig.user_config(rpc_url=SUI_RPC)
        cfg.recover_keypair_and_address(
            scheme=SignatureScheme.ED25519,
            mnemonics=MNEMONIC,
            derivation_path="m/44'/784'/0'/0'/0'",
            make_active=True
        )
        client = SuiClient(cfg)

        tx = SuiTransactionAsync(client=client, initial_sender=SuiAddress(address))
        balance_manager = await tx.move_call(
            target=f"{DEEPBOOK_PKG}::balance_manager::new",
            arguments=[],
            type_arguments=[],
        )
        await tx.move_call(
            target="0x2::transfer::public_share_object",
            arguments=[balance_manager],
            type_arguments=[BALANCE_MANAGER_TYPE],
        )

        result = await tx.execute(gas_budget="10000000")

        if result.is_ok():
            object_changes = getattr(result.result_data, "object_changes", None) or []
            for change in object_changes:
                if (
                    isinstance(change, dict)
                    and change.get("type") == "created"
                    and change.get("objectType") == BALANCE_MANAGER_TYPE
                ):
                    bm_id = change.get("objectId")
                    print(f"✅ BalanceManager створено!")
                    print(f"   ID: {bm_id}")
                    print(f"\n📋 Додай у .env:")
                    print(f"   BALANCE_MANAGER_ID={bm_id}")
                    return str(bm_id)

            print("✅ Транзакція успішна, але ID BalanceManager не знайдено в object_changes.")
            print("   Відкрий digest у Sui Explorer і знайди created object типу BalanceManager.")
            return None
        else:
            print(f"❌ Помилка: {result.result_string}")
            return None

    except ImportError:
        print("⚠️  pysui не встановлено. Встанови: pip install pysui")
        return None
    except Exception as e:
        print(f"❌ Помилка створення BalanceManager: {e}")
        print("\n💡 Альтернатива: створи через Sui CLI:")
        print("   sui client ptb \\")
        print(f"     --move-call {DEEPBOOK_PKG}::balance_manager::new \\")
        print("     --assign bm \\")
        print(f"     --move-call 0x2::transfer::public_share_object \"<{BALANCE_MANAGER_TYPE}>\" bm \\")
        print("     --gas-budget 10000000")
        return None


async def main():
    if not MNEMONIC:
        print("❌ MNEMONIC не знайдено у .env!")
        print("   Додай: MNEMONIC=слово1 слово2 ... слово12")
        return

    print("=" * 60)
    print("  DeepBook V3 — Налаштування")
    print("=" * 60)

    # Отримуємо адресу
    print("\n🔑 Отримую адресу гаманця...")
    try:
        address, _ = await get_address_from_mnemonic()
        print(f"   Адреса: {address}")
    except Exception:
        print("   Вкажи адресу вручну у WALLET_ADDRESS у .env")
        address = os.getenv("WALLET_ADDRESS")
        if not address:
            return

    # Перевіряємо баланси
    print("\n💼 Поточні баланси:")
    balances = await check_balance(address)
    print(f"   SUI:  {balances['SUI']}")
    print(f"   USDC: {balances['USDC']}")

    if balances["SUI"] < 0.05:
        print("\n⚠️  Замало SUI для газу! Потрібно мінімум 0.05 SUI")
        return

    if balances["USDC"] < 10:
        print("\n⚠️  Замало USDC! Поповни гаманець перед стартом")
        print("   Конвертуй SUI → USDC через Slush або Cetus")

    # Перевіряємо чи вже є BalanceManager
    existing = os.getenv("BALANCE_MANAGER_ID")
    if existing:
        print(f"\n✅ BalanceManager вже існує: {existing}")
        print("   Пропускаю створення.")
        print("\n🚀 Готово! Можеш запускати bot.py")
        return

    # Створюємо BalanceManager
    bm_id = await create_balance_manager(address)

    if bm_id:
        print("\n" + "=" * 60)
        print("✅ Налаштування завершено!")
        print(f"\nДодай у .env файл:")
        print(f"BALANCE_MANAGER_ID={bm_id}")
        print("\nПотім запускай: python bot.py")
        print("=" * 60)
    else:
        print("\n❌ Не вдалося створити BalanceManager автоматично.")
        print("   Спробуй через Sui CLI (команда вище)")


if __name__ == "__main__":
    asyncio.run(main())
