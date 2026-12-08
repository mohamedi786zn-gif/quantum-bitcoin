# 🏛️ Quantum Bitcoin — Chain 1771

**The world's first practical, post-quantum, sovereign digital economy.**

Quantum Bitcoin is not a prototype or a testnet. It is a live, functional blockchain running on the internet, designed to withstand the threat of quantum computing (Shor's Algorithm). 

It is built on the principles of absolute sovereignty, 0% Riba (interest), and a perpetual Waqf (Treasury) for the development of the network.

---

## 🌐 Live Network
*   **Live Node:** [https://chain1771.ottomanroyale.co.za](https://chain1771.ottomanroyale.co.za)
*   **Genesis Hash:** `03f2c78ca3f0fa354ffab27222af8aae06b1c290077d90013b9abbde10720721ef86676508830ce5321b2cdedd7fc8a603caf1a32a1acac253a12fd38434514d`
*   **Current Difficulty:** Epoch 1 (4 Zeros)
*   **Max Supply:** 21,000,000 QBC

---

## 🛡️ Why Quantum Bitcoin? (The Threat)
Bitcoin (and Ethereum, and banks) rely on ECDSA cryptography. In 1994, Peter Shor proved that a quantum computer could break ECDSA in polynomial time. When a quantum computer with ~1,500 logical qubits is built, every legacy crypto wallet will be exposed.

**Quantum Bitcoin solves this today.**
1.  **Signatures:** We do not use ECDSA. We use **ML-DSA-87 (Dilithium5)**, standardized by NIST in 2024 at Security Level 5. Shor's algorithm cannot break lattice cryptography.
2.  **Hashing:** We use **SHA-512** for mining. A quantum computer using Grover's algorithm would only reduce our security to 256 bits (still unbreakable).
3.  **Wallets:** We use **Argon2id** (memory-hard hashing) and **AES-GCM 256-bit encryption**. If your encrypted wallet file is stolen, a supercomputer would take millions of years to brute-force the password.

---

## ⚖️ The Economy (How it works)
Chain 1771 is designed to be self-sustaining.
*   **Mining Reward:** 50 QBC per block. Halves every 210,000 blocks.
*   **Miner Allocation:** The miner receives 45 QBC, and 5 QBC (10%) is automatically routed to the **Network Treasury**.
*   **Transaction Fee:** Every transfer incurs a 1% network fee. This fee goes entirely to the **Network Treasury**.
*   **The Treasury:** A sovereign, multi-sig vault designed to fund developers, maintain the servers, and act as a Waqf (charity) for the Ummah.

---

## 🚀 How to Join the Network (For Users)

### 1. Generate a Wallet
*   Go to the [Live Node](https://chain1771.ottomanroyale.co.za).
*   Click **🆕 Generate New Wallet**.
*   You will be prompted to set a strong password. **This password encrypts your private keys on your device.** We do not store it. If you lose it, you lose your funds.
*   A `.txt` backup file will download to your phone/computer. **Save this file.** It is the only way to restore your wallet.

### 2. Start Mining
*   Click **▶ START MINING**.
*   Your browser will use your CPU/GPU via Web Crypto to search for a valid SHA-512 block hash.
*   The current difficulty is 4 zeros (fast). When a block is found, the reward is instantly deposited into your wallet.

### 3. Send & Receive
*   Click **📋 Show Public Address** to get your receiving address.
*   To send, paste the recipient's address, enter the amount, and type your wallet password. The browser signs the transaction locally before broadcasting it.

---

## 💻 How to Run a Node (For Developers)

If you want to run the node locally, help secure the network, or build on top of it:

### Requirements
*   Python 3.10+
*   Flask, dilithium-py (See `requirements.txt`)

### Installation
```bash
git clone https://github.com/mohamedi786zn-gif/quantum-bitcoin.git
cd quantum-bitcoin
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
