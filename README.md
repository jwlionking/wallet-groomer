# wallet-groomer

Collects small confirmed UTXOs in a BTC-fork QT wallet and merges them into
fewer outputs. Dry-run by default. Nothing is broadcast unless you pass
`--broadcast`.

This is the v2 rewrite of the 2024 script. The old version counted mixed
addresses wrong, rounded amounts through `float()`, and sent transactions in a
tight loop with no prompt.

## Install

```
python3 -m pip install -r requirements.txt
```

Enable RPC in `coin.conf` (Avian defaults shown):

```
rpcuser=user
rpcpassword=a-long-secret
rpcallowip=127.0.0.1
rpcport=7896
server=1
```

Do not expose `rpcport` past localhost.

## Usage

```
# Plan only — prints the consolidation, does not touch the wallet
python3 coin-groomer.py --rpc-port 7896 --ticker AVN

# Unlock + actually send
python3 coin-groomer.py --broadcast --passphrase "wallet-pass" --rpc-port 7896

# Keep going after each send (wait for 1 confirmation yourself or --wait)
python3 coin-groomer.py --broadcast --loop --wait 30 --max-inputs 200
```

Environment overrides: `RPCUSER`, `RPCPASSWORD`, `RPCHOST`, `RPCPORT`,
`RPCURL`, `WALLET_PASSPHRASE`.

### Useful flags

| Flag | Default | Meaning |
| --- | --- | --- |
| `--max-input` | 25 | UTXOs this large are not treated as "small" |
| `--min-conf` | 6 | Skip younger coins (the 2024 script used 100) |
| `--max-inputs` | 200 | Cap per transaction (lower if you hit tx-size) |
| `--fee` | 0.001 | Flat fee floor |
| `--sat-per-vbyte` | 0 | If set, fee is max(flat, vbytes × rate) |
| `--include-large` / `--no-include-large` | include | Sweep large UTXOs on the chosen address |
| `--fold-dust` / `--no-fold-dust` | fold | Merge dust-only addresses into the same tx |

Windows: `cleanup_wallet.bat` now just calls `coin-groomer.py`. It does **not**
silently install Python.

## What changed in v2

- Integer satoshi math (no `float()` round-trip)
- Correct small/total UTXO counts
- Dry-run default; `--broadcast` is explicit
- Empty wallet no longer crashes
- `signrawtransactionwithwallet` with fallback to `signrawtransaction`
- RPC passwords are URL-encoded
- CI builds `coin-groomer.py` (it used to look for `avian-groomer.py`)

## Safety

This tool creates raw transactions against a local daemon. Review the printed
plan. Keep `rpcallowip=127.0.0.1`. Never put RPC credentials in a public gist.
