from flask import Flask, jsonify, request, send_from_directory
from flask_cors import CORS
import hashlib
import time
import json

import json as _json, os as _os
WALLET_COUNT_FILE = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "wallet_count.json")
def _load_wallet_count():
    try:
        with open(WALLET_COUNT_FILE) as f: return int(_json.load(f).get("count", 0))
    except Exception: return 0
def _bump_wallet_count():
    n = _load_wallet_count() + 1
    with open(WALLET_COUNT_FILE, "w") as f: _json.dump({"count": n}, f)
    return n
from decimal import Decimal, InvalidOperation
import os
from dilithium_py.ml_dsa import ML_DSA_87
from genesis_block import GENESIS_BLOCK, GENESIS_HASH, GUARDIAN_ADDRESS

app = Flask(__name__)
CORS(app)

DB_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "chain1771_ledger.json")

# === CONFIGURATION ===
SATOSHI = 100000000
MAX_SUPPLY_QUANTS = 21000000 * SATOSHI

# Load Treasury Wallet
TREASURY_ADDRESS = "9c72cd71ec79838c63c3a897ea956c3f897722a8752cad8cfabe83549246d377e4cbb36d0767e1a1cc3a2ba8c1a45a268268501cdbb6e862f8be2ea8676e12d2"
try:
    with open("treasury_wallet.json", "r") as f:
        treasury_data = json.load(f)
        TREASURY_ADDRESS = treasury_data["address"]
        print(f"💰 Treasury Address Loaded: {TREASURY_ADDRESS[:16]}...")
except Exception as e:
    print(f"⚠️ Treasury wallet not found. Using fallback.")

BASE_FEE = 100000
DUST_THRESHOLD = 10000
MAX_MEMPOOL_SIZE = 100
BRIDGE_QBC_ADDRESS = "8e381019e73897a79253b69692fd77fbd6cb400d1dfa10a301f6abffe55dcb72ee3dd5dce349158b944611ef90a3a371ed437c08bd4ea0d9f2f06d75b110bf65"

BLOCK_MAX_TXS = 10

def load_ledger():
    if os.path.exists(DB_FILE):
        with open(DB_FILE, "r") as f:
            data = json.load(f)
            data.setdefault('mempool', [])
            data.setdefault('difficulty', 6)
            return data
    return {"chain": [GENESIS_BLOCK.copy()], "balances": {GUARDIAN_ADDRESS: 0}, "mempool": [], "difficulty": 6}

def save_ledger():
    with open(DB_FILE, "w") as f:
        json.dump(ledger, f, indent=2)

ledger = load_ledger()

def get_current_difficulty(height):
    if height < 2160:
        return 4
    elif height < 4320:
        return 5
    else:
        return 6

def get_block_reward(height):
    halvings = height // 210000
    if halvings >= 64: return 0
    return (50 * SATOSHI) >> halvings

# ---- CHAINNOTE-NFT REGISTRY ----
import json as _cn_json, os as _cn_os
_CN_PUBLIC_FILE = _cn_os.path.join(_cn_os.path.dirname(_cn_os.path.abspath(__file__)), "chainnotes.json")
_CN_PRIVATE_FILE = _cn_os.path.join(_cn_os.path.dirname(_cn_os.path.abspath(__file__)), "chainnotes_private.json")
_CN_DENOMS = {10, 20, 50, 100}
_CN_FEE_PCT = 0.01

def _load_chainnotes():
    if _cn_os.path.exists(_CN_PUBLIC_FILE):
        try:
            with open(_CN_PUBLIC_FILE) as f: return _cn_json.load(f)
        except Exception: pass
    return {}

def _save_chainnotes(d):
    with open(_CN_PUBLIC_FILE, "w") as f: _cn_json.dump(d, f, indent=2)

def _load_chainnotes_private():
    if _cn_os.path.exists(_CN_PRIVATE_FILE):
        try:
            with open(_CN_PRIVATE_FILE) as f: return _cn_json.load(f)
        except Exception: pass
    return {}

def _save_chainnotes_private(d):
    with open(_CN_PRIVATE_FILE, "w") as f: _cn_json.dump(d, f, indent=2)

def _is_valid_qbc_address(addr):
    if not isinstance(addr, str): return False
    a = addr.strip().lower()
    if a.startswith("0x"): return False
    if len(a) != 128: return False
    try: int(a, 16); return True
    except Exception: return False

def _find_block_by_height(h):
    for b in ledger["chain"]:
        if b.get("height") == h:
            return b
    return None




@app.route('/')
def index():
    return send_from_directory(os.path.dirname(os.path.abspath(__file__)), 'index_v9.html')

@app.route('/status', methods=['GET'])
def status():
    current_height = len(ledger["chain"])
    total_quants = sum(ledger["balances"].values())
    
    # Calculate Treasury Balance
    treasury_balance_quants = ledger["balances"].get(TREASURY_ADDRESS, 0)
    
    return jsonify({
        "name": "Quantum Bitcoin",
        "height": current_height,
        "supply": total_quants / SATOSHI, 
        "max_supply": 21000000,
        "treasury_balance": treasury_balance_quants / SATOSHI,
        "reward": get_block_reward(current_height) / SATOSHI,
        "difficulty": get_current_difficulty(current_height),
        "mempool_count": len(ledger["mempool"]),
        "wallet_count": ledger.get("wallet_count", 0),
        "chain": ledger["chain"][-10:]
    })

@app.route('/balance/<address>', methods=['GET'])
def get_balance(address):
    if address.startswith("0x"): address = address[2:]
    # Return decimal for UI
    return jsonify({"balance": ledger["balances"].get(address, 0) / SATOSHI})

@app.route('/create_wallet', methods=['POST'])
def create_wallet():
    pk, sk = ML_DSA_87.keygen()
    address = hashlib.sha3_512(pk).hexdigest()
    btc_addr = None
    try:
        import bridge_engine
        r = bridge_engine.get_or_create_btc_address(address)
        if r.get("ok"):
            btc_addr = r.get("btc_address")
    except Exception as e:
        print("btc address gen failed:", e)
    return jsonify({"address": address, "public_key": pk.hex(), "secret_key": sk.hex(), "btc_address": btc_addr})

@app.route('/transfer', methods=['POST'])

def apply_bridge_swap_to_miner(user, amount, direction, bridge_swap_id="", btc_address=""):
    """In-process swap applied to miner ledger + mempool. No HTTP round-trip."""
    user = str(user).strip().lower()
    if user.startswith("0x"):
        user = user[2:]
    if not user:
        return {"success": False, "error": "user required"}

    try:
        amount_f = float(amount)
    except Exception:
        return {"success": False, "error": "invalid amount"}
    if amount_f <= 0:
        return {"success": False, "error": "amount must be > 0"}
    if amount_f > 1.0:
        return {"success": False, "error": "max 1 QBC per swap"}
    if direction not in ("QBC_TO_BTC", "BTC_TO_QBC"):
        return {"success": False, "error": "invalid direction"}

    amount_quants = int(round(amount_f * SATOSHI))
    if amount_quants <= 0:
        return {"success": False, "error": "amount too small"}

    bridge_addr = BRIDGE_QBC_ADDRESS

    if direction == "QBC_TO_BTC":
        if ledger["balances"].get(user, 0) < amount_quants:
            return {"success": False, "error": "insufficient QBC balance"}
        ledger["balances"][user] = ledger["balances"].get(user, 0) - amount_quants
        ledger["balances"][bridge_addr] = ledger["balances"].get(bridge_addr, 0) + amount_quants
        tx = {
            "from": user, "to": bridge_addr, "amount": amount_quants,
            "fee": 0, "total_fee": 0, "priority_fee": 0,
            "type": "SWAP", "swap_id": bridge_swap_id,
            "direction": "QBC_TO_BTC", "btc_address": btc_address,
        }
    else:
        if ledger["balances"].get(bridge_addr, 0) < amount_quants:
            return {"success": False, "error": "bridge QBC float insufficient"}
        ledger["balances"][bridge_addr] = ledger["balances"].get(bridge_addr, 0) - amount_quants
        ledger["balances"][user] = ledger["balances"].get(user, 0) + amount_quants
        tx = {
            "from": bridge_addr, "to": user, "amount": amount_quants,
            "fee": 0, "total_fee": 0, "priority_fee": 0,
            "type": "SWAP", "swap_id": bridge_swap_id,
            "direction": "BTC_TO_QBC", "btc_address": btc_address,
        }

    ledger["mempool"].append(tx)
    if len(ledger["mempool"]) > MAX_MEMPOOL_SIZE:
        ledger["mempool"] = ledger["mempool"][:MAX_MEMPOOL_SIZE]
    save_ledger()
    return {
        "success": True,
        "tx": tx,
        "user_balance_quants": ledger["balances"].get(user, 0),
        "bridge_balance_quants": ledger["balances"].get(bridge_addr, 0),
        "mempool_count": len(ledger["mempool"]),
    }

def transfer():
    try:
        data = request.json
        sender = data['sender'].strip().lower()
        if sender.startswith("0x"): sender = sender[2:]
        
        receiver = data['receiver'].strip().lower()
        if receiver.startswith("0x"): receiver = receiver[2:]
        
        # Amounts in Quants
        amount_quants = int(float(data['amount']) * SATOSHI)
        priority_fee_quants = int(float(data.get('priority_fee', 0.005)) * SATOSHI)
        total_fee_quants = BASE_FEE + priority_fee_quants
        
        if amount_quants < DUST_THRESHOLD: return jsonify({"error": "Dust threshold"}), 400
        if len(receiver) != 128: return jsonify({"error": "Invalid address"}), 400
        try: int(receiver, 16)
        except ValueError: return jsonify({"error": "Invalid hex"}), 400

        signature = bytes.fromhex(data['signature'].strip())
        public_key = bytes.fromhex(data['public_key'].strip())
        
        calculated_address = hashlib.sha3_512(public_key).hexdigest()
        if calculated_address != sender: return jsonify({"error": "Invalid public key"}), 400

        # Note: the signed string uses the human-readable decimals for compatibility
        tx_string = f"{sender}:{receiver}:{int(float(data['amount']))}:{float(data.get('priority_fee', 0.005))}".encode()
        if not ML_DSA_87.verify(public_key, tx_string, signature): return jsonify({"error": "Invalid sig"}), 400

        if ledger["balances"].get(sender, 0) < (amount_quants + total_fee_quants): return jsonify({"error": "Insufficient funds"}), 400

        ledger["mempool"].append({
            "from": sender, "to": receiver, 
            "amount": amount_quants, 
            "fee": fee_quants, 
            "total_fee": total_fee_quants, 
            "type": "TRANSFER"
        })
        ledger["mempool"].sort(key=lambda tx: tx["priority_fee"], reverse=True)
        if len(ledger["mempool"]) > MAX_MEMPOOL_SIZE: ledger["mempool"] = ledger["mempool"][:MAX_MEMPOOL_SIZE]
        
        save_ledger()
        return jsonify({"success": True, "message": "Added to mempool"})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/sign_and_send', methods=['POST'])
def sign_and_send():
    try:
        data = request.json
        sender = data['sender'].strip().lower()
        receiver = data['receiver'].strip().lower()
        if receiver.startswith("0x"): receiver = receiver[2:]
        
        # Use the exact integer quants sent by the frontend
        amount_quants = int(data['amount_quants'])
        priority_fee_quants = int(data['priority_fee_quants'])
        
        if amount_quants <= 0: return jsonify({"error": "Amount must be > 0"}), 400
        if priority_fee_quants < 0: return jsonify({"error": "Fee cannot be negative"}), 400

        # The 1% Fee
        tx_fee_quants = int(amount_quants * 0.01)
        if tx_fee_quants < 10000: tx_fee_quants = 10000 
        
        total_deduction = amount_quants + tx_fee_quants + priority_fee_quants
        
        sk_hex = data.get('secret_key')
        pk_hex = data.get('public_key')
        if not sk_hex or not pk_hex:
            return jsonify({"error": "Keys required"}), 400
            
        sk = bytes.fromhex(sk_hex)
        pk = bytes.fromhex(pk_hex)
        
        calculated_addr = hashlib.sha3_512(pk).hexdigest()
        if calculated_addr != sender:
            return jsonify({"error": "Public key mismatch"}), 400
            
        test_msg = b"verify_key_match"
        test_sig = ML_DSA_87.sign(sk, test_msg)
        if not ML_DSA_87.verify(pk, test_msg, test_sig):
            return jsonify({"error": "Secret key mismatch"}), 400
            
        # STRICT SIGNING STRING (Matches Frontend)
        tx_string = f"{sender}:{receiver}:{amount_quants}:{priority_fee_quants}".encode()
        signature = ML_DSA_87.sign(sk, tx_string)
        
        if ledger["balances"].get(sender, 0) < total_deduction:
            return jsonify({"error": "Insufficient funds (Amount + Fees)"}), 400
            
        tx_raw = f"{sender}:{receiver}:{amount_quants}:{time.time()}".encode()
        tx_id = hashlib.sha512(tx_raw).hexdigest()
        
        ledger["mempool"].append({
            "tx_id": tx_id,
            "from": sender, "to": receiver, 
            "amount": amount_quants, 
            "fee": tx_fee_quants,
            "priority_fee": priority_fee_quants,
            "type": "TRANSFER"
        })
        
        ledger["mempool"].sort(key=lambda tx: tx["priority_fee"], reverse=True)
        save_ledger()
        
        return jsonify({"success": True, "message": "Added to mempool"})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route('/history/<address>', methods=['GET'])
def get_history(address):
    if address.startswith("0x"): address = address[2:]
    history = []
    
    for block in reversed(ledger["chain"]):
        for tx in block.get("transactions", []):
            tx_type = tx.get("type")
            
            if tx_type == "TRANSFER" and (tx["from"] == address or tx["to"] == address):
                direction = "SENT" if tx["from"] == address else "RECEIVED"
                history.append({
                    "block": block["height"],
                    "type": direction,
                    "amount": tx["amount"] / SATOSHI,
                    "tx_id": tx.get("tx_id", "LEGACY"),
                    "counterparty": tx["to"] if direction == "SENT" else tx["from"],
                    "timestamp": block["timestamp"]
                })
            elif tx_type == "REWARD" and tx["to"] == address:
                history.append({
                    "block": block["height"],
                    "type": "MINED",
                    "amount": tx["amount"] / SATOSHI,
                    "tx_id": "N/A",
                    "counterparty": "COINBASE",
                    "timestamp": block["timestamp"]
                })
            elif tx_type in ["TREASURY_FEE", "TREASURY_TAX"] and tx["to"] == address:
                 history.append({
                    "block": block["height"],
                    "type": "TREASURY_FEE",
                    "amount": tx["amount"] / SATOSHI,
                    "tx_id": "N/A",
                    "counterparty": "NETWORK",
                    "timestamp": block["timestamp"]
                })
                
    return jsonify({"history": history})


@app.route('/nur/status', methods=['GET'])
def nur_status():
    return jsonify({
        "name": "Quantum Bitcoin (Chain 1771)",
        "chain_height": len(ledger["chain"]),
        "supply": sum(ledger["balances"].values()) / SATOSHI,
        "max_supply": 21000000,
        "treasury_balance": ledger["balances"].get(TREASURY_ADDRESS, 0) / SATOSHI,
        "difficulty": get_current_difficulty(len(ledger["chain"])),
        "latest_block_hash": ledger["chain"][-1]["hash"] if ledger["chain"] else "N/A"
    })


# --- BRIDGE ENGINE ---
from bridge_engine import init_bridge, get_bridge_status, process_deposit

import bridge_engine as _be
_be.MINER_LEDGER = ledger
_be.MINER_SAVE = save_ledger
_be.MINER_SATOSHI = SATOSHI
_be.MINER_MAX_MEMPOOL = MAX_MEMPOOL_SIZE
_be.MINER_BRIDGE_ADDR = BRIDGE_QBC_ADDRESS
_be.TREASURY_ADDRESS_REF[0] = TREASURY_ADDRESS
init_bridge()

@app.route('/bridge')
def bridge_page():
    return send_from_directory(os.path.dirname(os.path.abspath(__file__)), 'bridge.html')

@app.route('/bridge/status', methods=['GET'])
def bridge_status():
    return jsonify(get_bridge_status())

@app.route('/bridge/deposit', methods=['POST'])
def bridge_deposit():
    try:
        data = request.json
        user = data['user'].strip().lower()
        if user.startswith("0x"): user = user[2:]
        amount = float(data['amount'])
        direction = data['direction']
        password = data.get('password', '')
        btc_address = data.get('btc_address', '')
        if not password:
            return jsonify({"error": "Password required"}), 400
        tx_hash = hashlib.sha256(f"{user}:{amount}:{direction}:{time.time()}".encode()).hexdigest()
        swap = process_deposit(user, amount, direction, tx_hash, btc_address)
        return jsonify({"success": True, "swap": swap})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/bridge/swap', methods=['POST'])
def bridge_swap():
    data = request.json or {}
    result = apply_bridge_swap_to_miner(
        user=data.get('user', ''),
        amount=data.get('amount', 0),
        direction=data.get('direction', ''),
        bridge_swap_id=data.get('bridge_swap_id', ''),
        btc_address=data.get('btc_address', ''),
    )
    if not result.get("success"):
        return jsonify({"error": result.get("error", "swap failed")}), 400
    return jsonify(result)

@app.route('/bridge/my_btc/<qbc_user>', methods=['GET'])
def bridge_my_btc(qbc_user):
    """Per-user BTC view: their BTC address, BTC balance, QBC balance."""
    try:
        import bridge_engine
        u = qbc_user.strip().lower()
        if u.startswith("0x"): u = u[2:]
        btc_addr = bridge_engine.get_or_create_btc_address(u).get('btc_address')
        btc_bal = bridge_engine.get_btc_balance_for_user(u)
        qbc_bal = ledger["balances"].get(u, 0) / SATOSHI
        return jsonify({
            "qbc_address": u,
            "btc_address": btc_addr,
            "btc_balance": btc_bal,
            "qbc_balance": qbc_bal,
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/chainnote/mint', methods=['POST'])
def chainnote_mint():
    try:
        data = request.json or {}
        minter = (data.get('minter') or '').strip().lower()
        denomination = int(data.get('denomination', 0))
        if not _is_valid_qbc_address(minter):
            return jsonify({"error": "invalid QBC address"}), 400
        if denomination not in _CN_DENOMS:
            return jsonify({"error": f"denomination must be one of {sorted(_CN_DENOMS)}"}), 400

        if not ledger["chain"]:
            return jsonify({"error": "no blocks in chain"}), 400
        anchor_block = ledger["chain"][-1]
        anchor_height = anchor_block.get("height", 0)
        anchor_hash = anchor_block.get("hash", "")
        anchor_nonce = anchor_block.get("nonce", 0)

        fee = denomination * _CN_FEE_PCT
        total_cost = denomination + fee
        cost_quants = int(round(total_cost * SATOSHI))
        minter_bal = ledger["balances"].get(minter, 0)
        if minter_bal < cost_quants:
            return jsonify({"error": "insufficient QBC balance", "need": total_cost, "have": minter_bal / SATOSHI}), 400

        ledger["balances"][minter] = minter_bal - cost_quants
        ledger["balances"][TREASURY_ADDRESS] = ledger["balances"].get(TREASURY_ADDRESS, 0) + cost_quants

        unique_id = hashlib.sha256(f"cn:{minter}:{denomination}:{anchor_height}:{time.time()}:{os.urandom(8).hex()}".encode()).hexdigest()[:24]
        salt = os.urandom(16).hex()
        qhash = hashlib.sha512(f"{anchor_hash}:{anchor_nonce}:{salt}".encode()).hexdigest()[:32]
        now = time.time()
        note = {
            "unique_id": unique_id,
            "denomination": denomination,
            "value": denomination,
            "fee": fee,
            "qhash": qhash,
            "anchor_block_height": anchor_height,
            "anchor_block_hash": anchor_hash,
            "anchor_block_nonce": anchor_nonce,
            "minted_at": now,
            "owner": minter,
            "status": "ACTIVE",
            "history": [{"event": "MINT", "to": minter, "at": now}],
            "redeem_proof": None,
            "redeemed_by": None,
            "redeemed_at": None,
        }
        public = _load_chainnotes()
        public[unique_id] = note
        _save_chainnotes(public)
        private = _load_chainnotes_private()
        private[unique_id] = {"original_minter": minter, "salt": salt}
        _save_chainnotes_private(private)

        tx = {
            "from": minter, "to": TREASURY_ADDRESS, "amount": cost_quants,
            "fee": 0, "total_fee": 0, "priority_fee": 0,
            "type": "CHAINNOTE_MINT", "tx_id": hashlib.sha256(f"cnmint:{unique_id}:{now}".encode()).hexdigest(),
            "unique_id": unique_id, "denomination": denomination,
            "anchor_block_height": anchor_height, "anchor_block_hash": anchor_hash,
            "qhash": qhash, "timestamp": now,
        }
        ledger["mempool"].append(tx)
        save_ledger()
        return jsonify({"success": True, "note": note, "tx_id": tx["tx_id"]})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/chainnote/transfer', methods=['POST'])
def chainnote_transfer():
    try:
        data = request.json or {}
        uid = data.get('unique_id', '')
        frm = (data.get('from') or '').strip().lower()
        to = (data.get('to') or '').strip().lower()
        if not uid or not _is_valid_qbc_address(frm) or not _is_valid_qbc_address(to):
            return jsonify({"error": "unique_id, from, to required (valid QBC addresses)"}), 400
        public = _load_chainnotes()
        if uid not in public:
            return jsonify({"error": "note not found"}), 404
        note = public[uid]
        if note.get("status") != "ACTIVE":
            return jsonify({"error": "note not active (maybe redeemed)"}), 400
        if note.get("owner") != frm:
            return jsonify({"error": "from is not the current owner"}), 403
        now = time.time()
        note["owner"] = to
        note["history"].append({"event": "TRANSFER", "from": frm, "to": to, "at": now})
        public[uid] = note
        _save_chainnotes(public)
        tx = {
            "from": frm, "to": to, "amount": 0, "fee": 0, "total_fee": 0, "priority_fee": 0,
            "type": "CHAINNOTE_TRANSFER", "tx_id": hashlib.sha256(f"cntransfer:{uid}:{now}".encode()).hexdigest(),
            "unique_id": uid, "timestamp": now,
        }
        ledger["mempool"].append(tx)
        save_ledger()
        return jsonify({"success": True, "note": note, "tx_id": tx["tx_id"]})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/chainnote/redeem', methods=['POST'])
def chainnote_redeem():
    try:
        data = request.json or {}
        uid = data.get('unique_id', '')
        owner = (data.get('owner') or '').strip().lower()
        if not uid or not _is_valid_qbc_address(owner):
            return jsonify({"error": "unique_id, owner required"}), 400
        public = _load_chainnotes()
        if uid not in public:
            return jsonify({"error": "note not found"}), 404
        note = public[uid]
        if note.get("status") != "ACTIVE":
            return jsonify({"error": "note already redeemed"}), 400
        if note.get("owner") != owner:
            return jsonify({"error": "owner is not the current owner"}), 403
        denomination = note.get("denomination", 0)
        denom_quants = int(round(denomination * SATOSHI))
        treasury_bal = ledger["balances"].get(TREASURY_ADDRESS, 0)
        if treasury_bal < denom_quants:
            return jsonify({"error": "treasury insufficient to redeem"}), 400
        now = time.time()
        ledger["balances"][TREASURY_ADDRESS] -= denom_quants
        ledger["balances"][owner] = ledger["balances"].get(owner, 0) + denom_quants
        redeem_proof = hashlib.sha512(f"{uid}:{owner}:{note.get('block_height',0)}:{now}".encode()).hexdigest()
        note["status"] = "REDEEMED"
        note["redeem_proof"] = redeem_proof
        note["redeemed_by"] = owner
        note["redeemed_at"] = now
        note["history"].append({"event": "REDEEM", "by": owner, "at": now, "proof": redeem_proof})
        public[uid] = note
        _save_chainnotes(public)
        tx = {
            "from": TREASURY_ADDRESS, "to": owner, "amount": denom_quants,
            "fee": 0, "total_fee": 0, "priority_fee": 0,
            "type": "CHAINNOTE_REDEEM", "tx_id": hashlib.sha256(f"cnredeem:{uid}:{now}".encode()).hexdigest(),
            "unique_id": uid, "redeem_proof": redeem_proof, "timestamp": now,
        }
        ledger["mempool"].append(tx)
        save_ledger()
        return jsonify({"success": True, "note": note, "tx_id": tx["tx_id"], "redeem_proof": redeem_proof})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/chainnote/<unique_id>', methods=['GET'])
def chainnote_get(unique_id):
    public = _load_chainnotes()
    if unique_id not in public:
        return jsonify({"error": "note not found"}), 404
    return jsonify(public[unique_id])

@app.route('/chainnote/list/<address>', methods=['GET'])
def chainnote_list_for(address):
    if address.startswith("0x"): address = address[2:]
    public = _load_chainnotes()
    private = _load_chainnotes_private()
    owned = {}
    for uid, note in public.items():
        if note.get("owner") == address:
            n = dict(note)
            priv = private.get(uid, {})
            if priv.get("original_minter") == address:
                n["is_original_minter"] = True
            owned[uid] = n
    return jsonify({"count": len(owned), "notes": owned})

@app.route('/chainnotes', methods=['GET'])
def chainnote_list_all():
    public = _load_chainnotes()
    return jsonify({"count": len(public), "notes": public})

@app.route('/mine/template', methods=['GET'])
def mine_template():
    miner_address = request.args.get('miner')
    if miner_address.startswith("0x"): miner_address = miner_address[2:]
    
    last_block = ledger["chain"][-1]
    current_height = len(ledger["chain"])
    reward = get_block_reward(current_height)
    
    # ENFORCE 21M CAP
    current_supply = sum(ledger["balances"].values())
    if current_supply + reward > MAX_SUPPLY_QUANTS:
        reward = MAX_SUPPLY_QUANTS - current_supply
        
    block_txs = ledger["mempool"][:BLOCK_MAX_TXS]
    total_fees = sum(tx["fee"] for tx in block_txs)
    
    # --- THE SPLIT BLOCK REWARD ---
    # 10% goes to Treasury, 90% goes to Miner
    treasury_tax = int(reward * 0.10)
    miner_reward = reward - treasury_tax
    
    if miner_reward > 0:
        block_txs.insert(0, {"from": "COINBASE", "to": miner_address, "amount": miner_reward, "type": "REWARD"})
    
    if treasury_tax > 0:
        block_txs.insert(1, {"from": "COINBASE", "to": TREASURY_ADDRESS, "amount": treasury_tax, "type": "TREASURY_FEE"})
    
    # Transactions fees (1%) also go to the Treasury
    if total_fees > 0:
        block_txs.insert(2, {"from": "COINBASE", "to": TREASURY_ADDRESS, "amount": total_fees, "type": "TREASURY_FEE"})
    
    template = {
        "height": current_height,
        "timestamp": round(time.time(), 4),
        "previous_hash": last_block["hash"],
        "transactions": block_txs,
        "nonce": "__NONCE__",
        "difficulty": get_current_difficulty(current_height)
    }
    
    template_string = json.dumps(template, sort_keys=True)
    template_hash = hashlib.sha512(template_string.replace('"__NONCE__"', "0").encode()).hexdigest()
    return jsonify({"template_string": template_string, "template_data": template, "template_hash": template_hash})

@app.route('/mine', methods=['POST'])
def mine():
    data = request.json
    provided_nonce = int(data['nonce'])
    template_string = data['template_string']
    provided_template_hash = data['template_hash']
    
    calculated_template_hash = hashlib.sha512(template_string.replace('"__NONCE__"', "0").encode()).hexdigest()
    if calculated_template_hash != provided_template_hash: return jsonify({"error": "Tampered"}), 400
        
    browser_hash_string = template_string.replace('"__NONCE__"', str(provided_nonce))
    calculated_hash = hashlib.sha512(browser_hash_string.encode()).hexdigest()
    
    current_height = len(ledger["chain"])
    expected_difficulty = get_current_difficulty(current_height)
    if not calculated_hash.startswith("0" * expected_difficulty):
        return jsonify({"error": "Invalid PoW"}), 400
        
    template = json.loads(browser_hash_string)
    template["hash"] = calculated_hash
    ledger["chain"].append(template)
    
    included_tx_ids = set()
    for tx in template["transactions"]:
        if tx["type"] == "REWARD":
            ledger["balances"][tx["to"]] = ledger["balances"].get(tx["to"], 0) + tx["amount"]
        elif tx["type"] == "TREASURY_FEE" or tx["type"] == "TREASURY_FEE":
            ledger["balances"][tx["to"]] = ledger["balances"].get(tx["to"], 0) + tx["amount"]
        elif tx["type"] == "TRANSFER":
            tx_id = f"{tx['from']}:{tx['to']}:{tx['amount']}:{tx['fee']}"
            included_tx_ids.add(tx_id)
            ledger["balances"][tx["from"]] -= (tx["amount"] + tx["fee"])
            ledger["balances"][tx["to"]] = ledger["balances"].get(tx["to"], 0) + tx["amount"]
        elif tx["type"] in ("CHAINNOTE_MINT", "CHAINNOTE_TRANSFER", "CHAINNOTE_REDEEM"):
            # Registry is updated at API time; here just record in block AND mark for mempool clear
            cn_txid = tx.get("tx_id", "")
            if cn_txid:
                included_tx_ids.add(cn_txid)
        elif tx["type"] == "SWAP":
            tx_id = f"{tx['from']}:{tx['to']}:{tx['amount']}:0"
            included_tx_ids.add(tx_id)
            # Balances already applied by apply_bridge_swap_to_miner(); record + confirm only
            try:
                import bridge_engine
                if tx.get("swap_id"):
                    bridge_engine.confirm_swap(tx["swap_id"], template.get("hash", ""))
            except Exception as e:
                print("confirm_swap failed:", e)
        elif tx["type"] == "BANKNOTE_MINT":
            # Register the minted banknote
            try:
                bn = _load_banknotes()
                bn_id = tx.get("banknote_id")
                if bn_id:
                    bn[bn_id] = {
                        "owner": tx.get("to", ""),
                        "block_height": tx.get("block_height", 0),
                        "block_hash": tx.get("block_hash", ""),
                        "nonce": tx.get("nonce", 0),
                        "tx_count": tx.get("tx_count", 0),
                        "rarity": tx.get("rarity", "COMMON"),
                        "minted_at": tx.get("timestamp", time.time()),
                        "history": [{"event": "MINT", "to": tx.get("to", ""), "at": tx.get("timestamp", time.time())}],
                    }
                    _save_banknotes(bn)
                    print(f"BANKNOTE MINTED: {bn_id} rarity={tx.get('rarity')} owner={tx.get('to','')[:16]}")
            except Exception as e:
                print("banknote mint failed:", e)
        elif tx["type"] == "BANKNOTE_TRANSFER":
            try:
                bn = _load_banknotes()
                bn_id = tx.get("banknote_id")
                if bn_id and bn_id in bn and bn[bn_id].get("owner") == tx.get("from"):
                    bn[bn_id]["owner"] = tx.get("to", "")
                    bn[bn_id].setdefault("history", []).append({
                        "event": "TRANSFER", "from": tx.get("from"), "to": tx.get("to"),
                        "at": tx.get("timestamp", time.time()),
                    })
                    _save_banknotes(bn)
                    print(f"BANKNOTE TRANSFER: {bn_id} -> {tx.get('to','')[:16]}")
            except Exception as e:
                print("banknote transfer failed:", e)
            
    
    # ============================================================
    # BRIDGE FUNDING + EMERGENCY (Script A)
    # ============================================================
    current_height = len(ledger["chain"]) - 1
    treasury_bal = ledger["balances"].get(TREASURY_ADDRESS, 0)

    # 1) EMERGENCY FIRST: if treasury <= 20 QBC and not fired
    if treasury_bal <= 20 * SATOSHI and not ledger.get("emergency_fired", False):
        half = treasury_bal // 2
        if half > 0:
            em_tx_id = hashlib.sha256(f"emergency:{current_height}:{time.time()}".encode()).hexdigest()
            em_tx = {
                "from": TREASURY_ADDRESS,
                "to": BRIDGE_QBC_ADDRESS,
                "amount": half,
                "fee": 0, "total_fee": 0, "priority_fee": 0,
                "type": "BRIDGE_EMERGENCY_FUNDING",
                "tx_id": em_tx_id,
                "height": current_height,
            }
            ledger["balances"][TREASURY_ADDRESS] -= half
            ledger["balances"][BRIDGE_QBC_ADDRESS] = ledger["balances"].get(BRIDGE_QBC_ADDRESS, 0) + half
            ledger["chain"][-1]["transactions"].append(em_tx)
            ledger["emergency_fired"] = True
            treasury_bal -= half
            print(f"BRIDGE_EMERGENCY_FUNDING: {half / SATOSHI} QBC -> bridge at h={current_height}")

    # 2) EMERGENCY RESET: if treasury climbs above 50 QBC, reset flag
    if treasury_bal > 50 * SATOSHI and ledger.get("emergency_fired", False):
        ledger["emergency_fired"] = False
        print(f"BRIDGE_EMERGENCY flag reset at h={current_height} (treasury={treasury_bal / SATOSHI} QBC)")

    # 3) SCHEDULED FUNDING: every 100 blocks, treasury -> bridge 250 QBC
    if current_height % 100 == 0:
        fund_amount = 250 * SATOSHI
        if treasury_bal >= fund_amount:
            fund_tx_id = hashlib.sha256(f"funding:{current_height}:{time.time()}".encode()).hexdigest()
            fund_tx = {
                "from": TREASURY_ADDRESS,
                "to": BRIDGE_QBC_ADDRESS,
                "amount": fund_amount,
                "fee": 0, "total_fee": 0, "priority_fee": 0,
                "type": "BRIDGE_FUNDING",
                "tx_id": fund_tx_id,
                "height": current_height,
            }
            ledger["balances"][TREASURY_ADDRESS] -= fund_amount
            ledger["balances"][BRIDGE_QBC_ADDRESS] = ledger["balances"].get(BRIDGE_QBC_ADDRESS, 0) + fund_amount
            ledger["chain"][-1]["transactions"].append(fund_tx)
            print(f"BRIDGE_FUNDING: 250 QBC -> bridge at h={current_height}")
        else:
            ledger.setdefault("funding_skipped", []).append({
                "height": current_height,
                "reason": "treasury insufficient",
                "treasury_bal_quants": treasury_bal,
            })
            print(f"BRIDGE_FUNDING skipped at h={current_height}: treasury={treasury_bal / SATOSHI} QBC (<250)")

    ledger["mempool"] = [
        tx for tx in ledger["mempool"]
        if f"{tx['from']}:{tx['to']}:{tx['amount']}:{tx['fee']}" not in included_tx_ids
        and tx.get("tx_id", "") not in included_tx_ids
    ]
    
    save_ledger()
    
    # Return the miner's portion as the reward
    miner_reward = template["transactions"][0]["amount"] / SATOSHI
    return jsonify({"success": True, "hash": calculated_hash, "reward": miner_reward})

if __name__ == '__main__':
    print(f"Quantum Bitcoin Node running. Epoch Difficulty: {get_current_difficulty(len(ledger['chain']))} zeros")
    app.run(port=5000, host='0.0.0.0')
