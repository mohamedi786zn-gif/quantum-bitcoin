#!/usr/bin/env python3
"""
OTTOMAN SOVEREIGN BRIDGE ENGINE
A real two-way bridge with its own wallet, ledger, and mempool.
"""
import os
import json
import time
import hashlib
from pathlib import Path
from decimal import Decimal, InvalidOperation

BASE = Path(__file__).resolve().parent
BRIDGE_LEDGER = BASE / "bridge_ledger.json"
BRIDGE_WALLET = BASE / "bridge_wallet.json"
BRIDGE_MEMPOOL = BASE / "bridge_mempool.json"

def load_json(path, default):
    if os.path.exists(path):
        try:
            with open(path) as f:
                return json.load(f)
        except:
            return default
    return default

def save_json(path, data):
    with open(path, "w") as f:
        json.dump(data, f, indent=2)

def init_bridge():
    # 1. Ensure bridge wallet exists
    if not os.path.exists(BRIDGE_WALLET):
        from ecdsa import SigningKey, SECP256k1
        from dilithium_py.ml_dsa import ML_DSA_87
        secp = SigningKey.generate(curve=SECP256k1)
        mldsa_pk, mldsa_sk = ML_DSA_87.keygen()
        wallet = {
            "secp_priv": secp.to_string().hex(),
            "secp_pub": secp.verifying_key.to_string().hex(),
            "mldsa_pk": mldsa_pk.hex(),
            "mldsa_sk": mldsa_sk.hex(),
            "qbc_address": hashlib.sha3_512(mldsa_pk).hexdigest()
        }
        save_json(BRIDGE_WALLET, wallet)
        print(f"✅ Bridge wallet created: {wallet['qbc_address'][:16]}...")
    
    # 2. Ensure bridge ledger exists
    if not os.path.exists(BRIDGE_LEDGER):
        ledger = {
            "balances": {},       # user_address -> {"QBC": 0, "BTC": 0}
            "pending_swaps": [],  # swaps in mempool
            "confirmed_swaps": [],# confirmed on-chain
            "total_btc_in": 0,
            "total_btc_out": 0,
            "total_qbc_in": 0,
            "total_qbc_out": 0
        }
        save_json(BRIDGE_LEDGER, ledger)
        print("✅ Bridge ledger initialized.")
    
    # 3. Ensure bridge mempool exists
    if not os.path.exists(BRIDGE_MEMPOOL):
        save_json(BRIDGE_MEMPOOL, [])
        print("✅ Bridge mempool initialized.")

def get_bridge_status():
    wallet = load_json(BRIDGE_WALLET, {})
    ledger = load_json(BRIDGE_LEDGER, {})
    mempool = load_json(BRIDGE_MEMPOOL, [])
    return {
        "bridge_wallet_address": wallet.get("qbc_address", "N/A"),
        "bridge_btc_pubkey": wallet.get("secp_pub", "N/A"),
        "btc_addresses": wallet.get("btc_addresses", {}),
        "incoming_logs": ledger.get("incoming_logs", []),
        "pending_swaps_count": len(mempool),
        "pending_swaps": mempool,
        "confirmed_swaps_count": len(ledger.get("confirmed_swaps", [])),
        "confirmed_swaps": ledger.get("confirmed_swaps", []),
        "bridge_mempool": mempool,
        "btc_mempool": ledger.get("btc_mempool", []),
        "qbc_mempool_count": ledger.get("qbc_mempool_count", 0),
        "total_btc_in": ledger.get("total_btc_in", 0),
        "total_btc_out": ledger.get("total_btc_out", 0),
        "total_qbc_in": ledger.get("total_qbc_in", 0),
        "total_qbc_out": ledger.get("total_qbc_out", 0),
        "balances": ledger.get("balances", {}),
        "bridge_qbc_balance": (MINER_LEDGER["balances"].get(MINER_BRIDGE_ADDR, 0) / MINER_SATOSHI) if MINER_LEDGER else 0.0,
        "bridge_btc_balance": 0.0,
        "treasury_btc_address": get_or_create_treasury_btc_address().get("btc_address"),
        "treasury_btc_balance": get_treasury_btc_balance(),
        "next_funding_block": ((len(MINER_LEDGER["chain"]) if MINER_LEDGER else 0) // 100 + 1) * 100,
        "total_fees_qbc": total_fees("QBC"),
        "total_fees_btc": total_fees("BTC"),
    }

def process_deposit(user_address, amount, direction, tx_hash, btc_address=""):
    ledger_data = load_json(BRIDGE_LEDGER, {})
    if user_address not in ledger_data["balances"]:
        ledger_data["balances"][user_address] = {"QBC": 0, "BTC": 0}
    if direction == "BTC_TO_QBC":
        ledger_data["balances"][user_address]["BTC"] += amount
        ledger_data["total_btc_in"] += amount
    elif direction == "QBC_TO_BTC":
        ledger_data["balances"][user_address]["QBC"] += amount
        ledger_data["total_qbc_in"] += amount
    swap = {
        "id": hashlib.sha256(f"{user_address}:{amount}:{direction}:{time.time()}".encode()).hexdigest()[:16],
        "user": user_address, "amount": amount, "direction": direction,
        "status": "PENDING", "tx_hash": tx_hash,
        "timestamp": time.time(), "btc_address": btc_address,
    }
    result = apply_bridge_swap_to_miner(
        user=user_address, amount=amount, direction=direction,
        bridge_swap_id=swap["id"], btc_address=btc_address,
    )
    swap["miner_result"] = result
    if not result.get("success"):
        swap["status"] = "FAILED"
        swap["error"] = result.get("error", "miner rejected swap")
        ledger_data.setdefault("failed_swaps", []).append(swap)
        save_json(BRIDGE_LEDGER, ledger_data)
        print("BRIDGE SWAP FAILED:", swap["error"])
        return swap
    ledger_data["pending_swaps"].append(swap)
    save_json(BRIDGE_LEDGER, ledger_data)
    mempool = load_json(BRIDGE_MEMPOOL, [])
    mempool.append(swap)
    save_json(BRIDGE_MEMPOOL, mempool)
    return swap

def confirm_swap(swap_id, block_hash):
    ledger = load_json(BRIDGE_LEDGER, {})
    mempool = load_json(BRIDGE_MEMPOOL, [])

    matched = None
    for swap in ledger["pending_swaps"]:
        if swap["id"] == swap_id:
            swap["status"] = "CONFIRMED"
            swap["block_hash"] = block_hash
            swap["confirmed_at"] = time.time()
            matched = swap
            break

    if matched and matched.get("direction") == "QBC_TO_BTC":
        btc_addr = matched.get("btc_address", "")
        amount = matched.get("amount", 0)
        fee_amount = amount * 0.01
        net_amount = amount * 0.99
        if btc_addr and amount > 0:
            # Send 99% BTC to user
            ok, result = bitcoin_rpc("sendtoaddress", [btc_addr, f"{net_amount:.8f}"])
            if ok:
                matched["btc_txid"] = result
                matched["btc_status"] = "SENT"
                matched["btc_net_amount"] = net_amount
                matched["btc_fee_amount"] = fee_amount
                print(f"BTC PAYOUT SENT: {net_amount} BTC -> {btc_addr} txid={result}")
                # Fee in QBC: move 1% from bridge QBC -> treasury QBC as BRIDGE_FEE tx
                try:
                    fee_quants = int(round(fee_amount * MINER_SATOSHI))
                    bridge_bal = MINER_LEDGER["balances"].get(MINER_BRIDGE_ADDR, 0)
                    treasury_addr = TREASURY_ADDRESS_REF[0] if TREASURY_ADDRESS_REF else None
                    if bridge_bal >= fee_quants and treasury_addr:
                        fee_tx_id = hashlib.sha256(f"fee:{swap_id}:{time.time()}".encode()).hexdigest()
                        fee_tx = {
                            "from": MINER_BRIDGE_ADDR,
                            "to": treasury_addr,
                            "amount": fee_quants,
                            "fee": 0, "total_fee": 0, "priority_fee": 0,
                            "type": "BRIDGE_FEE",
                            "tx_id": fee_tx_id,
                            "swap_id": swap_id,
                        }
                        MINER_LEDGER["balances"][MINER_BRIDGE_ADDR] -= fee_quants
                        MINER_LEDGER["balances"][treasury_addr] = MINER_LEDGER["balances"].get(treasury_addr, 0) + fee_quants
                        MINER_LEDGER["mempool"].append(fee_tx)
                        if MINER_SAVE: MINER_SAVE()
                        record_fee("QBC", fee_amount, swap_id, fee_tx_id)
                        matched["qbc_fee_tx_id"] = fee_tx_id
                        print(f"QBC FEE TX: {fee_amount} QBC -> treasury txid={fee_tx_id[:16]}")
                except Exception as e:
                    print("fee tx failed:", e)
            else:
                matched["btc_status"] = "FAILED"
                matched["btc_error"] = result
                print(f"BTC PAYOUT FAILED: {result}")
        else:
            matched["btc_status"] = "NO_ADDRESS"

    if matched:
        ledger["confirmed_swaps"].append(matched)
        ledger["pending_swaps"].remove(matched)

    mempool = [m for m in mempool if m["id"] != swap_id]
    save_json(BRIDGE_LEDGER, ledger)
    save_json(BRIDGE_MEMPOOL, mempool)
    return True

if __name__ == "__main__":
    init_bridge()
    print(json.dumps(get_bridge_status(), indent=2))


# ---- MINER INTEGRATION (set from chain1771_nodev5 at startup) ----
MINER_LEDGER = None
TREASURY_ADDRESS_REF = [None]
MINER_SAVE = None
MINER_SATOSHI = 100000000
MINER_MAX_MEMPOOL = 100
MINER_BRIDGE_ADDR = "8e381019e73897a79253b69692fd77fbd6cb400d1dfa10a301f6abffe55dcb72ee3dd5dce349158b944611ef90a3a371ed437c08bd4ea0d9f2f06d75b110bf65"

def apply_bridge_swap_to_miner(user, amount, direction, bridge_swap_id="", btc_address=""):
    if MINER_LEDGER is None:
        return {"success": False, "error": "miner ledger not attached"}
    user = str(user).strip().lower()
    if user.startswith("0x"): user = user[2:]
    if not user:
        return {"success": False, "error": "user required"}
    try: amount_f = float(amount)
    except Exception: return {"success": False, "error": "invalid amount"}
    if amount_f <= 0: return {"success": False, "error": "amount must be > 0"}
    if amount_f > 1.0: return {"success": False, "error": "max 1 QBC per swap"}
    if direction not in ("QBC_TO_BTC", "BTC_TO_QBC"):
        return {"success": False, "error": "invalid direction"}
    amount_quants = int(round(amount_f * MINER_SATOSHI))
    if amount_quants <= 0: return {"success": False, "error": "amount too small"}
    bridge_addr = MINER_BRIDGE_ADDR
    if direction == "QBC_TO_BTC":
        if MINER_LEDGER["balances"].get(user, 0) < amount_quants:
            return {"success": False, "error": "insufficient QBC balance"}
        MINER_LEDGER["balances"][user] = MINER_LEDGER["balances"].get(user, 0) - amount_quants
        MINER_LEDGER["balances"][bridge_addr] = MINER_LEDGER["balances"].get(bridge_addr, 0) + amount_quants
        tx = {"from": user, "to": bridge_addr, "amount": amount_quants,
              "fee": 0, "total_fee": 0, "priority_fee": 0, "type": "SWAP",
              "swap_id": bridge_swap_id, "direction": "QBC_TO_BTC", "btc_address": btc_address}
    else:
        if MINER_LEDGER["balances"].get(bridge_addr, 0) < amount_quants:
            return {"success": False, "error": "bridge QBC float insufficient"}
        MINER_LEDGER["balances"][bridge_addr] = MINER_LEDGER["balances"].get(bridge_addr, 0) - amount_quants
        MINER_LEDGER["balances"][user] = MINER_LEDGER["balances"].get(user, 0) + amount_quants
        tx = {"from": bridge_addr, "to": user, "amount": amount_quants,
              "fee": 0, "total_fee": 0, "priority_fee": 0, "type": "SWAP",
              "swap_id": bridge_swap_id, "direction": "BTC_TO_QBC", "btc_address": btc_address}
    MINER_LEDGER["mempool"].append(tx)
    if len(MINER_LEDGER["mempool"]) > MINER_MAX_MEMPOOL:
        MINER_LEDGER["mempool"] = MINER_LEDGER["mempool"][:MINER_MAX_MEMPOOL]
    if MINER_SAVE: MINER_SAVE()
    return {"success": True, "tx": tx,
            "user_balance_quants": MINER_LEDGER["balances"].get(user, 0),
            "bridge_balance_quants": MINER_LEDGER["balances"].get(bridge_addr, 0),
            "mempool_count": len(MINER_LEDGER["mempool"])}


# ---- BITCOIND RPC ----
import subprocess as _subprocess
BTC_NETWORK = "regtest"   # switch to "mainnet" for VPS

def bitcoin_rpc(method, params=None, wallet="bridge"):
    """Call bitcoin-cli. Returns (ok, result_or_error)."""
    args = ["bitcoin-cli", f"-{BTC_NETWORK}", f"-rpcwallet={wallet}", method]
    if params:
        for p in params:
            args.append(str(p))
    try:
        out = _subprocess.check_output(args, stderr=_subprocess.STDOUT, timeout=30)
        return True, out.decode().strip()
    except _subprocess.CalledProcessError as e:
        return False, e.output.decode().strip()
    except Exception as e:
        return False, str(e)



# ---- PER-USER BTC ADDRESS ----
def get_or_create_btc_address(qbc_user):
    """Return the BTC address bound to qbc_user, creating it on first call.
    Label in bitcoind = qbc_user, so the watcher can map back."""
    qbc_user = str(qbc_user).strip().lower()
    if qbc_user.startswith("0x"): qbc_user = qbc_user[2:]
    if not qbc_user:
        return {"ok": False, "error": "qbc_user required"}

    # Check if already bound (listreceivedbyaddress returns all addresses + labels)
    ok, out = bitcoin_rpc("listreceivedbyaddress", ["0", "true", "true"])
    if ok:
        try:
            entries = json.loads(out)
            for e in entries:
                if e.get("label") == qbc_user:
                    return {"ok": True, "btc_address": e["address"], "created": False}
        except Exception:
            pass

    # Generate new + label it with the QBC address
    ok, addr = bitcoin_rpc("getnewaddress", [qbc_user])
    if not ok:
        return {"ok": False, "error": f"getnewaddress failed: {addr}"}
    addr = addr.strip()

    ok, label_res = bitcoin_rpc("setlabel", [addr, qbc_user])
    return {"ok": True, "btc_address": addr, "created": True}

def get_btc_address_for_user(qbc_user):
    """Lookup only — does not create. Returns None if user has no BTC address."""
    qbc_user = str(qbc_user).strip().lower()
    if qbc_user.startswith("0x"): qbc_user = qbc_user[2:]
    if not qbc_user: return None
    ok, out = bitcoin_rpc("listreceivedbyaddress", ["0", "true", "true"])
    if not ok: return None
    try:
        for e in json.loads(out):
            if e.get("label") == qbc_user:
                return e["address"]
    except Exception:
        pass
    return None

def get_btc_balance_for_user(qbc_user):
    """BTC balance received at this user's address (not spent elsewhere)."""
    btc_addr = get_btc_address_for_user(qbc_user)
    if not btc_addr: return 0.0
    # Use listreceivedbyaddress — confirmed balance for that address
    ok, out = bitcoin_rpc("listreceivedbyaddress", ["0", "true", "true"])
    if not ok: return 0.0
    try:
        for e in json.loads(out):
            if e.get("address") == btc_addr:
                return float(e.get("amount", 0))
    except Exception:
        pass
    return 0.0



# ---- TREASURY BTC + FEE LEDGER ----
BRIDGE_FEES_FILE = BASE / "bridge_fees.json"
TREASURY_BTC_KEY = "treasury_btc_address"

def _load_bridge_wallet():
    return load_json(BRIDGE_WALLET, {})

def _save_bridge_wallet(w):
    save_json(BRIDGE_WALLET, w)

def get_or_create_treasury_btc_address():
    w = _load_bridge_wallet()
    addr = w.get(TREASURY_BTC_KEY)
    if addr:
        return {"ok": True, "btc_address": addr, "created": False}
    # check bitcoind for an address labeled 'treasury'
    ok, out = bitcoin_rpc("listreceivedbyaddress", ["0", "true", "true"])
    if ok:
        try:
            for e in json.loads(out):
                if e.get("label") == "treasury":
                    w[TREASURY_BTC_KEY] = e["address"]
                    _save_bridge_wallet(w)
                    return {"ok": True, "btc_address": e["address"], "created": False}
        except Exception:
            pass
    # create new
    ok, addr = bitcoin_rpc("getnewaddress", ["treasury"])
    if not ok:
        return {"ok": False, "error": f"getnewaddress failed: {addr}"}
    addr = addr.strip()
    bitcoin_rpc("setlabel", [addr, "treasury"])
    w[TREASURY_BTC_KEY] = addr
    _save_bridge_wallet(w)
    return {"ok": True, "btc_address": addr, "created": True}

def get_treasury_btc_balance():
    addr = get_or_create_treasury_btc_address().get("btc_address")
    if not addr:
        return 0.0
    ok, out = bitcoin_rpc("listreceivedbyaddress", ["0", "true", "true"])
    if not ok: return 0.0
    try:
        for e in json.loads(out):
            if e.get("address") == addr:
                return float(e.get("amount", 0))
    except Exception:
        pass
    return 0.0

def record_fee(asset, amount, swap_id, tx_id):
    fees = load_json(BRIDGE_FEES_FILE, {"qbc": [], "btc": []})
    fees.setdefault(asset.lower(), []).append({
        "timestamp": time.time(),
        "swap_id": swap_id,
        "amount": amount,
        "tx_id": tx_id,
        "asset": asset.upper(),
        "to": "treasury",
    })
    save_json(BRIDGE_FEES_FILE, fees)

def total_fees(asset):
    fees = load_json(BRIDGE_FEES_FILE, {"qbc": [], "btc": []})
    return sum(float(f.get("amount", 0)) for f in fees.get(asset.lower(), []))

