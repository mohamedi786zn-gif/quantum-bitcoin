import json
import base64
import hashlib
import requests
from dilithium_py.ml_dsa import ML_DSA_87

print("=== CHAIN 1771 SECURE TRANSFER ===")

file_path = input("Enter the path to your wallet file: ").strip()
password = input("Enter your wallet password: ").strip()

try:
    with open(file_path, 'r') as f:
        b64_data = f.read().strip()
        
    encrypted = base64.b64decode(b64_data).decode('latin-1')
    decrypted = ""
    for i in range(len(encrypted)):
        decrypted += chr(ord(encrypted[i]) ^ ord(password[i % len(password)]))
        
    wallet = json.loads(decrypted)
    
    # CRITICAL: strip all whitespace from the keys
    alice_addr = wallet['address'].strip()
    alice_sk_hex = wallet['secret_key'].strip()
    alice_pk_hex = wallet['public_key'].strip()
    
    print(f"\n✅ Wallet loaded: {alice_addr[:16]}...")
    
except Exception as e:
    print(f"❌ Failed to decrypt wallet: {e}")
    exit(1)

bob_pk, bob_sk = ML_DSA_87.keygen()
bob_addr = hashlib.sha3_256(bob_pk).hexdigest()
print(f"👤 Receiver (Bob): {bob_addr[:16]}...")

amount = 50
# CRITICAL: match the server's exact format: addr:addr:50
tx_string = f"{alice_addr}:{bob_addr}:{amount}".encode()
print(f"🔏 Signing payload: {tx_string.decode()[:40]}...")

signature = ML_DSA_87.sign(bytes.fromhex(alice_sk_hex), tx_string)
print("✍️  Transaction signed with ML-DSA-87")

payload = {
    "sender": alice_addr,
    "receiver": bob_addr,
    "amount": amount,
    "signature": signature.hex(),
    "public_key": alice_pk_hex
}

print("\n📡 Broadcasting to Chain 1771 Node...")
resp = requests.post("http://127.0.0.1:5000/transfer", json=payload)
print("📩 Server Response:", resp.json())

if resp.status_code == 200:
    print("\n⏳ Transaction added to mempool.")
    print("👉 Go to your browser and click 'START MINING' to include this transaction in a block!")
