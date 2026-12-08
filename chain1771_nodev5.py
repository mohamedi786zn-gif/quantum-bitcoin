from flask import Flask, jsonify, request, send_from_directory
from flask_cors import CORS
import hashlib
import time
import json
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
TREASURY_ADDRESS = "TREASURY_CHAIN_1771"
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
BLOCK_MAX_TXS = 10
TARGET_BLOCK_TIME = 600
RETARGET_INTERVAL = 10


# === CONFIGURATION ===
BASE_FEE = 100000        # 0.001 QBC in Quants (8 decimals)
DUST_THRESHOLD = 10000   # 0.0001 QBC in Quants
MAX_MEMPOOL_SIZE = 100
BLOCK_MAX_TXS = 10
TARGET_BLOCK_TIME = 600  # 10 minutes in seconds
RETARGET_INTERVAL = 10   # Adjust difficulty every 10 blocks
SATOSHI = 100000000

import json
from decimal import Decimal, InvalidOperation
try:
    with open("treasury_wallet.json", "r") as f:
        treasury_data = json.load(f)
        TREASURY_ADDRESS = treasury_data["address"]
        print(f"💰 Treasury Address Loaded: {TREASURY_ADDRESS[:16]}...")
except Exception as e:
    TREASURY_ADDRESS = TREASURY_ADDRESS
    print(f"⚠️ Treasury wallet not found. Using fallback.")
      # 1 QBC = 100,000,000 Quants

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
    # 50 QBC in Quants, shifted right for halvings
    return (50 * SATOSHI) >> halvings

def retarget_difficulty():
    if len(ledger["chain"]) < RETARGET_INTERVAL + 1:
        return
    recent = ledger["chain"][-RETARGET_INTERVAL:]
    time_diff = recent[-1]["timestamp"] - recent[0]["timestamp"]
    avg_time = time_diff / RETARGET_INTERVAL
    old_diff = ledger["difficulty"]
    
    if avg_time < TARGET_BLOCK_TIME / 2:
        ledger["difficulty"] += 1
        print(f"📈 Difficulty increased: {old_diff} -> {ledger['difficulty']}")
    elif avg_time > TARGET_BLOCK_TIME * 2:
        ledger["difficulty"] = max(1, ledger["difficulty"] - 1)
        print(f"📉 Difficulty decreased: {old_diff} -> {ledger['difficulty']}")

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
    return jsonify({"address": address, "public_key": pk.hex(), "secret_key": sk.hex()})

@app.route('/transfer', methods=['POST'])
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





@app.route('/mine/template', methods=['GET'])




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
            
    ledger["mempool"] = [tx for tx in ledger["mempool"] if f"{tx['from']}:{tx['to']}:{tx['amount']}:{tx['fee']}" not in included_tx_ids]
    
    save_ledger()
    
    # Return the miner's portion as the reward
    miner_reward = template["transactions"][0]["amount"] / SATOSHI
    return jsonify({"success": True, "hash": calculated_hash, "reward": miner_reward})

if __name__ == '__main__':
    print(f"Quantum Bitcoin Node running. Epoch Difficulty: {get_current_difficulty(len(ledger['chain']))} zeros")
    app.run(port=5000, host='0.0.0.0')
