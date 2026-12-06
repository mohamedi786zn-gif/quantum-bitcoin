from flask import Flask, jsonify, request
from flask_cors import CORS
import hashlib
import time
import json
import os
from dilithium_py.ml_dsa import ML_DSA_87

app = Flask(__name__)
CORS(app)

DB_FILE = "chain1771_ledger.json"

def load_ledger():
    if os.path.exists(DB_FILE):
        with open(DB_FILE, "r") as f:
            return json.load(f)
    return {"chain": [], "balances": {}, "mempool": []}

def save_ledger():
    with open(DB_FILE, "w") as f:
        json.dump(ledger, f, indent=2)

ledger = load_ledger()

def get_block_reward(height):
    halvings = height // 210000
    if halvings >= 64: return 0
    return 50 >> halvings

if not ledger["chain"]:
    guardian_pk, guardian_sk = ML_DSA_87.keygen()
    guardian_address = hashlib.sha3_256(guardian_pk).hexdigest()
    genesis_block = {
        "height": 0, "timestamp": time.time(), "previous_hash": "0" * 64,
        "transactions": [{"from": "SYSTEM", "to": guardian_address, "amount": 21000000, "type": "GENESIS"}],
        "nonce": 0, "difficulty": 3
    }
    block_string = json.dumps(genesis_block, sort_keys=True).encode()
    genesis_block["hash"] = hashlib.sha256(block_string).hexdigest()
    ledger["chain"].append(genesis_block)
    ledger["balances"][guardian_address] = 21000000
    save_ledger()

@app.route('/status', methods=['GET'])
def status():
    current_height = len(ledger["chain"])
    return jsonify({
        "height": current_height,
        "supply": sum(ledger["balances"].values()),
        "reward": get_block_reward(current_height),
        "chain": ledger["chain"][-10:]
    })

@app.route('/balance/<address>', methods=['GET'])
def get_balance(address):
    return jsonify({"balance": ledger["balances"].get(address, 0)})

@app.route('/create_wallet', methods=['POST'])
def create_wallet():
    pk, sk = ML_DSA_87.keygen()
    address = hashlib.sha3_256(pk).hexdigest()
    return jsonify({"address": address, "public_key": pk.hex(), "secret_key": sk.hex()})

# --- NEW ROUTE: GET MINING TEMPLATE ---
@app.route('/mine/template', methods=['GET'])
def mine_template():
    miner_address = request.args.get('miner')
    last_block = ledger["chain"][-1]
    current_height = len(ledger["chain"])
    reward = get_block_reward(current_height)
    
    # Build the exact block template
    block_txs = ledger["mempool"].copy()
    block_txs.insert(0, {"from": "COINBASE", "to": miner_address, "amount": reward, "type": "REWARD"})
    
    template = {
        "height": current_height,
        "timestamp": round(time.time(), 4),
        "previous_hash": last_block["hash"],
        "transactions": block_txs,
        "nonce": "__NONCE__",
        "difficulty": 3
    }
    
    # Serialize ONCE so browser and server hash the EXACT same string
    template_string = json.dumps(template, sort_keys=True)
    
    return jsonify({
        "template_string": template_string,
        "template_data": template
    })

@app.route('/mine', methods=['POST'])
def mine():
    data = request.json
    miner_address = data['miner_address']
    provided_nonce = int(data['nonce'])
    template_string = data['template_string']
    
    # Verify PoW by hashing the exact same string the browser hashed
    browser_hash_string = template_string.replace('"__NONCE__"', str(provided_nonce))
    calculated_hash = hashlib.sha256(browser_hash_string.encode()).hexdigest()
    
    if not calculated_hash.startswith("000"):
        return jsonify({"error": "Invalid proof of work", "hash": calculated_hash}), 400
        
    # Accept Block
    template = json.loads(browser_hash_string)
    template["hash"] = calculated_hash
    ledger["chain"].append(template)
    
    reward = template["transactions"][0]["amount"]
    ledger["balances"][miner_address] = ledger["balances"].get(miner_address, 0) + reward
    for tx in template["transactions"][1:]:
        ledger["balances"][tx["from"]] -= tx["amount"]
        ledger["balances"][tx["to"]] = ledger["balances"].get(tx["to"], 0) + tx["amount"]
        
    ledger["mempool"] = []
    save_ledger()
    return jsonify({"success": True, "hash": calculated_hash, "reward": reward})

@app.route('/transfer', methods=['POST'])
def transfer():
    data = request.json
    sender = data['sender'].strip()
    receiver = data['receiver'].strip()
    
    # Two representations: str for signing, float/int for math
    amount_str = str(int(float(data['amount'])))  # "50"
    amount_val = float(amount_str)                # 50.0
    
    signature = bytes.fromhex(data['signature'].strip())
    public_key = bytes.fromhex(data['public_key'].strip())
    
    calculated_address = hashlib.sha3_256(public_key).hexdigest()
    if calculated_address != sender:
        return jsonify({"error": "Invalid public key"}), 400

    tx_string = f"{sender}:{receiver}:{amount_str}".encode()
    print(f"DEBUG: Verifying signature for: {tx_string.decode()}")
    
    if not ML_DSA_87.verify(public_key, tx_string, signature):
        return jsonify({"error": "Invalid signature"}), 400

    if ledger["balances"].get(sender, 0) < amount_val:
        return jsonify({"error": "Insufficient QBC balance"}), 400

    ledger["mempool"].append({"from": sender, "to": receiver, "amount": amount_val, "type": "TRANSFER"})
    save_ledger()
    return jsonify({"success": True, "message": "Added to mempool"})

if __name__ == '__main__':
    app.run(port=5000, host='0.0.0.0')
