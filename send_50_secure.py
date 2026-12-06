import json, base64, hashlib, requests, sys
from dilithium_py.ml_dsa import ML_DSA_87

print("=== CHAIN 1771 SECURE TRANSFER ===")
file_path = input("Wallet file path: ").strip()
password = input("Wallet password: ").strip()

try:
    with open(file_path, 'r') as f: b64 = f.read().strip()
    encrypted = base64.b64decode(b64).decode('latin-1')
    decrypted = ""
    for i in range(len(encrypted)):
        decrypted += chr(ord(encrypted[i]) ^ ord(password[i % len(password)]))
    wallet = json.loads(decrypted)
    alice_addr = wallet['address'].strip()
    alice_sk = wallet['secret_key'].strip()
    alice_pk = wallet['public_key'].strip()
    print(f"✅ Wallet: {alice_addr[:16]}...")
except Exception as e:
    print(f"❌ Error: {e}"); sys.exit(1)

bob_pk, _ = ML_DSA_87.keygen()
bob_addr = hashlib.sha3_256(bob_pk).hexdigest()
print(f"👤 Receiver: {bob_addr[:16]}...")

amount = 10.0
priority_fee = 0.05 # Fast

# Sign exact string: sender:receiver:amount:fee
tx_string = f"{alice_addr}:{bob_addr}:{amount}:{priority_fee}".encode()
signature = ML_DSA_87.sign(bytes.fromhex(alice_sk), tx_string)

payload = {
    "sender": alice_addr, "receiver": bob_addr, "amount": amount,
    "priority_fee": priority_fee,
    "signature": signature.hex(), "public_key": alice_pk
}

resp = requests.post("http://127.0.0.1:5000/transfer", json=payload)
print("📩 Server Response:", resp.json())
