from flask import Flask, jsonify, request, send_from_directory
from flask_cors import CORS
import hashlib
import time
import json
import os
from dilithium_py.ml_dsa import ML_DSA_87

# === CANONICAL GENESIS ===
# This file defines the chain's identity. Do not regenerate it.
from genesis_block import GENESIS_BLOCK, GENESIS_HASH, GUARDIAN_ADDRESS

app = Flask(__name__)
CORS(app)

DB_FILE = os.path.expanduser("~/ottoman_quantum_bitcoin/chain1771_ledger.json")

# === CONFIGURATION ===
BASE_FEE = 0.001
DUST_THRESHOLD = 0.0001
WITHDRAWAL_DELAY = 3600
MAX_MEMPOOL_SIZE = 100
BLOCK_MAX_TXS = 10
TARGET_BLOCK_TIME = 600 
RETARGET_INTERVAL = 10

def save_ledger():
    with open(DB_FILE, "w") as f:
        json.dump(ledger, f, indent=2)

def load_ledger():
    if not os.path.exists(DB_FILE):
        return None
    with open(DB_FILE, "r") as f:
        data = json.load(f)
        # Upgrade legacy files
        data.setdefault('mempool', [])
        data.setdefault('pending_withdrawals', [])
        data.setdefault('difficulty', 6)
        return data

def verify_chain(chain):
    """Verifies that every block links to the previous one and that the hashes are valid."""
    if not chain:
        return True
    for i in range(1, len(chain)):
        prev = chain[i-1]
        curr = chain[i]
        if curr["previous_hash"] != prev["hash"]:
            print(f"❌ Chain broken at block {i}: previous_hash mismatch")
            return False
        
        # Recompute hash
        block_data = {k: v for k, v in curr.items() if k != "hash"}
        calculated = hashlib.sha512(json.dumps(block_data, sort_keys=True).encode()).hexdigest()
        if calculated != curr["hash"]:
            print(f"❌ Block {i} hash mismatch (data tampered)")
            return False
    return True

def verify_balances(chain, balances):
    """Recompute balances from the chain and verify they match the stored state."""
    computed = {}
    for block in chain:
        for tx in block.get("transactions", []):
            t = tx.get("type")
            if t == "GENESIS":
                # Genesis mints 0 to guardian. No balance change.
                if tx["to"] not in computed:
                    computed[tx["to"]] = 0
            elif t == "REWARD":
                computed[tx["to"]] = computed.get(tx["to"], 0) + tx["amount"]
            elif t == "TRANSFER":
                sender = tx["from"]
                receiver = tx["to"]
                amt = tx["amount"]
                fee = tx.get("total_fee", 0)
                computed[sender] = computed.get(sender, 0) - amt - fee
                computed[receiver] = computed.get(receiver, 0) + amt
            elif t == "FAUCET":
                computed[tx["from"]] = computed.get(tx["from"], 0) - tx["amount"]
                computed[tx["to"]] = computed.get(tx["to"], 0) + tx["amount"]
    
    # Compare
    for addr, expected in computed.items():
        actual = balances.get(addr, 0)
        if abs(expected - actual) > 0.0001:
            print(f"❌ Balance mismatch for {addr[:16]}...: chain says {expected}, ledger says {actual}")
            return False
    # Check for extra balances not derivable from chain
    for addr, actual in balances.items():
        expected = computed.get(addr, 0)
        if abs(expected - actual) > 0.0001:
            print(f"❌ Extra balance for {addr[:16]}...: not in chain, ledger says {actual}")
            return False
    return True

def create_genesis():
    print(f"Loading canonical Genesis: {GENESIS_HASH[:16]}...")
    # Use the canonical Genesis block. This is the same on every node.
    return {
        "chain": [GENESIS_BLOCK.copy()],
        "balances": {GUARDIAN_ADDRESS: 0},
        "mempool": [],
        "pending_withdrawals": [],
        "difficulty": 6
    }

# --- INITIALIZATION ---
ledger = load_ledger()

if ledger is None:
    ledger = create_genesis()
    save_ledger()
    GENESIS_HASH = ledger["chain"][0]["hash"]
    print(f"✅ New Chain Created. Genesis Hash: {GENESIS_HASH[:16]}...")
else:
    # Verify integrity on startup
    if ledger["chain"][0]["hash"] != GENESIS_HASH:
        print(f"❌ CRITICAL: Genesis hash mismatch!")
        print(f"   Expected: {GENESIS_HASH}")
        print(f"   Found:    {ledger['chain'][0]['hash']}")
        print(f"   This ledger is from a different chain.")
        exit(1)
    
    if not verify_chain(ledger["chain"]):
        print("❌ CRITICAL ERROR: Ledger is corrupted or tampered. Refusing to start.")
        exit(1)
    if not verify_balances(ledger["chain"], ledger["balances"]):
        print("❌ CRITICAL ERROR: Balances do not match chain. Refusing to start.")
        exit(1)
    print(f"✅ Ledger loaded and verified. Height: {len(ledger['chain'])}")

def get_block_reward(height):
    halvings = height // 210000
    if halvings >= 64: return 0
    return 50 >> halvings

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

# --- API ROUTES ---

@app.route('/')
def index():
    project_dir = os.path.dirname(os.path.abspath(__file__))
    return send_from_directory(project_dir, 'index.html')

@app.route('/whitepaper')
def whitepaper():
    project_dir = os.path.dirname(os.path.abspath(__file__))
    return send_from_directory(project_dir, 'whitepaper.html')

@app.route('/status', methods=['GET'])
def status():
    current_height = len(ledger["chain"])
    return jsonify({
        "height": current_height,
        "supply": sum(ledger["balances"].values()),
        "reward": get_block_reward(current_height),
        "difficulty": ledger["difficulty"],
        "mempool_count": len(ledger["mempool"]),
        "chain": ledger["chain"][-10:]
    })

@app.route('/balance/<address>', methods=['GET'])
def get_balance(address):
    if address.startswith("0x"): address = address[2:]
    return jsonify({"balance": ledger["balances"].get(address, 0)})

@app.route('/create_wallet', methods=['POST'])
def create_wallet():
    pk, sk = ML_DSA_87.keygen()
    address = hashlib.sha3_512(pk).hexdigest()
    return jsonify({"address": address, "public_key": pk.hex(), "secret_key": sk.hex()})

@app.route('/mempool', methods=['GET'])
def get_mempool():
    return jsonify({"count": len(ledger["mempool"]), "transactions": ledger["mempool"]})

@app.route('/transfer', methods=['POST'])
def transfer():
    try:
        data = request.json
        sender = data['sender'].strip().lower()
        if sender.startswith("0x"): sender = sender[2:]
        
        receiver = data['receiver'].strip().lower()
        if receiver.startswith("0x"): receiver = receiver[2:]
        
        amount_str = str(int(float(data['amount'])))
        amount_val = float(amount_str)
        priority_fee = float(data.get('priority_fee', 0.005))
        total_fee = BASE_FEE + priority_fee
        
        if amount_val < DUST_THRESHOLD:
            return jsonify({"error": f"Below dust threshold ({DUST_THRESHOLD} QBC)"}), 400
        if len(receiver) != 128:
            return jsonify({"error": "Invalid address length (must be 128 hex chars, with or without 0x)"}), 400
        try: int(receiver, 16)
        except ValueError: return jsonify({"error": "Invalid hex address"}), 400
        if sender == receiver:
            return jsonify({"error": "Cannot send to yourself"}), 400

        signature = bytes.fromhex(data['signature'].strip())
        public_key = bytes.fromhex(data['public_key'].strip())
        
        calculated_address = hashlib.sha3_512(public_key).hexdigest()
        if calculated_address != sender:
            return jsonify({"error": "Invalid public key for sender"}), 400

        tx_string = f"{sender}:{receiver}:{amount_str}:{priority_fee}".encode()
        if not ML_DSA_87.verify(public_key, tx_string, signature):
            return jsonify({"error": "Invalid ML-DSA-87 signature"}), 400

        if ledger["balances"].get(sender, 0) < (amount_val + total_fee):
            return jsonify({"error": "Insufficient QBC balance for amount + fee"}), 400

        ledger["mempool"].append({
            "from": sender, "to": receiver, "amount": amount_val,
            "priority_fee": priority_fee, "total_fee": total_fee, "type": "TRANSFER"
        })
        ledger["mempool"].sort(key=lambda tx: tx["priority_fee"], reverse=True)
        
        if len(ledger["mempool"]) > MAX_MEMPOOL_SIZE:
            ledger["mempool"] = ledger["mempool"][:MAX_MEMPOOL_SIZE]
            
        save_ledger()
        return jsonify({"success": True, "message": "Added to mempool"})
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/mine/template', methods=['GET'])
def mine_template():
    miner_address = request.args.get('miner')
    if not miner_address:
        return jsonify({"error": "Miner address required"}), 400
    if miner_address.startswith("0x"): miner_address = miner_address[2:]
    
    last_block = ledger["chain"][-1]
    current_height = len(ledger["chain"])
    reward = get_block_reward(current_height)
    
    block_txs = ledger["mempool"][:BLOCK_MAX_TXS]
    total_fees = sum(tx["total_fee"] for tx in block_txs)
    coinbase_amount = reward + total_fees
    
    block_txs.insert(0, {"from": "COINBASE", "to": miner_address, "amount": coinbase_amount, "type": "REWARD"})
    
    template = {
        "height": current_height,
        "timestamp": round(time.time(), 4),
        "previous_hash": last_block["hash"],
        "transactions": block_txs,
        "nonce": "__NONCE__",
        "difficulty": ledger["difficulty"]
    }
    
    template_string = json.dumps(template, sort_keys=True)
    # Compute a checksum for the template to prevent mismatch
    template_hash = hashlib.sha512(template_string.replace('"__NONCE__"', "0").encode()).hexdigest()
    
    return jsonify({
        "template_string": template_string,
        "template_data": template,
        "template_hash": template_hash
    })

@app.route('/mine', methods=['POST'])
def mine():
    data = request.json
    miner_address = data['miner_address']
    if miner_address.startswith("0x"): miner_address = miner_address[2:]
    
    provided_nonce = int(data['nonce'])
    template_string = data['template_string']
    provided_template_hash = data['template_hash']
    
    # 1. Verify template hash
    calculated_template_hash = hashlib.sha512(template_string.replace('"__NONCE__"', "0").encode()).hexdigest()
    if calculated_template_hash != provided_template_hash:
        return jsonify({"error": "Template was tampered with"}), 400
        
    # 2. Verify proof of work
    browser_hash_string = template_string.replace('"__NONCE__"', str(provided_nonce))
    calculated_hash = hashlib.sha512(browser_hash_string.encode()).hexdigest()
    target_prefix = "0" * ledger["difficulty"]
    
    if not calculated_hash.startswith(target_prefix):
        return jsonify({"error": "Invalid proof of work", "hash": calculated_hash}), 400
        
    template = json.loads(browser_hash_string)
    template["hash"] = calculated_hash
    ledger["chain"].append(template)
    
    # 3. Process rewards and transfers
    reward = template["transactions"][0]["amount"]
    ledger["balances"][miner_address] = ledger["balances"].get(miner_address, 0) + reward
    
    included_tx_ids = set()
    for tx in template["transactions"][1:]:
        tx_id = f"{tx['from']}:{tx['to']}:{tx['amount']}:{tx['priority_fee']}"
        included_tx_ids.add(tx_id)
        ledger["balances"][tx["from"]] -= (tx["amount"] + tx["total_fee"])
        ledger["balances"][tx["to"]] = ledger["balances"].get(tx["to"], 0) + tx["amount"]
        
    ledger["mempool"] = [
        tx for tx in ledger["mempool"]
        if f"{tx['from']}:{tx['to']}:{tx['amount']}:{tx['priority_fee']}" not in included_tx_ids
    ]
    
    if len(ledger["chain"]) % RETARGET_INTERVAL == 0:
        retarget_difficulty()
        
    save_ledger()
    return jsonify({"success": True, "hash": calculated_hash, "reward": reward})

if __name__ == '__main__':
    print(f"Chain 1771 Node running. Difficulty: {ledger['difficulty']} zeros")
    app.run(port=5000, host='0.0.0.0')
