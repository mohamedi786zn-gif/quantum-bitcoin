#!/usr/bin/env python3
"""BTC inbound watcher — polls bitcoind bridge wallet for new BTC deposits,
credits the matching QBC user via /bridge/deposit with direction BTC_TO_QBC.

State file btc_watcher_state.json stores processed txids so restarts don't double-credit."""
import json, time, subprocess, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STATE_FILE = ROOT / "btc_watcher_state.json"
API = "http://127.0.0.1:5000"
BTC_NETWORK = "regtest"
BRIDGE_WALLET = "bridge"
POLL_INTERVAL = 30

def rpc(method, params=None):
    args = ["bitcoin-cli", f"-{BTC_NETWORK}", f"-rpcwallet={BRIDGE_WALLET}", method]
    if params:
        args += [str(p) for p in params]
    try:
        out = subprocess.check_output(args, stderr=subprocess.STDOUT, timeout=30)
        return True, out.decode().strip()
    except Exception as e:
        return False, str(e)

def load_state():
    if STATE_FILE.exists():
        try: return json.loads(STATE_FILE.read_text())
        except Exception: pass
    return {"processed_txids": []}

def save_state(st):
    STATE_FILE.write_text(json.dumps(st, indent=2))

def post_qbc_credit(qbc_user, btc_amount, btc_txid, btc_address):
    payload = {
        "user": qbc_user,
        "amount": btc_amount,
        "direction": "BTC_TO_QBC",
        "password": "watcher",   # only checked for presence in /bridge/deposit
        "btc_address": btc_address,
    }
    req = urllib.request.Request(
        f"{API}/bridge/deposit",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        r = urllib.request.urlopen(req, timeout=15)
        return json.loads(r.read())
    except Exception as e:
        return {"error": str(e)}

def loop():
    print(f"BTC watcher started (network={BTC_NETWORK}, poll={POLL_INTERVAL}s)")
    while True:
        state = load_state()
        processed = set(state.get("processed_txids", []))

        ok, out = rpc("listtransactions", ["*", "200"])
        if not ok:
            print("listtransactions failed:", out)
            time.sleep(POLL_INTERVAL); continue

        try:
            txs = json.loads(out)
        except Exception:
            time.sleep(POLL_INTERVAL); continue

        for tx in txs:
            if tx.get("category") != "receive": continue
            txid = tx.get("txid")
            label = tx.get("label", "")
            addr = tx.get("address", "")
            amount = float(tx.get("amount", 0))
            if not txid or not label or amount <= 0: continue
            if txid in processed: continue
            # Confirm count > 0 so reorgs/instant unconfirmed don't credit prematurely
            if tx.get("confirmations", 0) < 1: continue

            print(f"NEW BTC DEPOSIT: {amount} BTC to {addr} (user={label[:16]}...) txid={txid}")
            fee_amount = amount * 0.01
            credit_amount = amount * 0.99
            res = post_qbc_credit(label, credit_amount, txid, addr)
            if "error" in res and not res.get("success"):
                print("  credit failed:", res)
                continue
            if not res.get("swap", {}).get("miner_result", {}).get("success"):
                print("  miner rejected:", res)
                continue
            # Send 1% BTC fee to treasury BTC address
            try:
                import sys
                sys.path.insert(0, str(ROOT))
                import bridge_engine as _be
                tres = _be.get_or_create_treasury_btc_address().get("btc_address")
                if tres:
                    ok_fee, fee_txid = rpc("sendtoaddress", [tres, f"{fee_amount:.8f}"])
                    if ok_fee:
                        _be.record_fee("BTC", fee_amount, txid, fee_txid)
                        print(f"  BTC FEE SENT: {fee_amount} BTC -> treasury txid={fee_txid[:16]}")
                    else:
                        print(f"  BTC FEE FAILED: {fee_txid}")
            except Exception as e:
                print("  fee send error:", e)

            processed.add(txid)
            state["processed_txids"] = list(processed)
            save_state(state)
            print(f"  CREDITED {label[:16]}... {credit_amount} QBC")

        time.sleep(POLL_INTERVAL)

if __name__ == "__main__":
    loop()
