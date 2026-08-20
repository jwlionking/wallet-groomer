#!/usr/bin/env python3
"""Wallet Groomer — consolidate small UTXOs on a BTC-fork QT daemon.

Dry-run by default. Pass --broadcast to actually send. Integer satoshi math.
Falls back between signrawtransactionwithwallet and signrawtransaction.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.parse
from decimal import Decimal, ROUND_DOWN, getcontext
from typing import Any

getcontext().prec = 28
COIN = Decimal("100000000")


def to_sats(value: Any) -> int:
    return int((Decimal(str(value)) * COIN).to_integral_value(rounding=ROUND_DOWN))


def from_sats(sats: int) -> str:
    sign = "-" if sats < 0 else ""
    abs_sats = abs(sats)
    whole, frac = divmod(abs_sats, 100_000_000)
    return f"{sign}{whole}.{frac:08d}"


def rpc_url(user: str, password: str, host: str, port: str) -> str:
    return (
        f"http://{urllib.parse.quote(user, safe='')}:{urllib.parse.quote(password, safe='')}"
        f"@{host}:{port}"
    )


def connect(url: str):
    try:
        from bitcoinrpc.authproxy import AuthServiceProxy
    except ImportError:
        sys.stderr.write("Install python-bitcoinrpc: python3 -m pip install python-bitcoinrpc\n")
        sys.exit(2)
    proxy = AuthServiceProxy(url, timeout=60)
    proxy.getblockchaininfo()
    return proxy


def sign_raw(proxy, raw_hex: str) -> dict:
    try:
        return proxy.signrawtransactionwithwallet(raw_hex)
    except Exception:
        return proxy.signrawtransaction(raw_hex)


def unlock(proxy, passphrase: str, seconds: int) -> None:
    if not passphrase:
        return
    try:
        proxy.walletpassphrase(passphrase, seconds)
    except Exception as exc:
        sys.stderr.write(f"walletpassphrase failed: {exc}\n")
        sys.exit(1)


def classify(amount: int, confs: int, args: argparse.Namespace) -> str:
    if confs < args.min_conf:
        return "immature"
    if amount < args.dust_sats:
        return "dust"
    if amount < args.min_input_sats:
        return "dust"
    if amount < args.max_input_sats:
        return "small"
    return "large"


def plan_once(coins: list[dict], args: argparse.Namespace) -> dict | None:
    groups: dict[str, list[dict]] = {}
    for coin in coins:
        script = coin.get("scriptPubKey") or coin.get("address") or ""
        groups.setdefault(script, []).append(coin)

    scored = []
    for script, utxos in groups.items():
        small = [
            u
            for u in utxos
            if classify(to_sats(u["amount"]), int(u.get("confirmations") or 0), args) == "small"
        ]
        dust = [
            u
            for u in utxos
            if classify(to_sats(u["amount"]), int(u.get("confirmations") or 0), args) == "dust"
        ]
        scored.append((len(small), len(dust), script, utxos))
    scored.sort(reverse=True)
    if not scored or (scored[0][0] < args.min_small and scored[0][0] + scored[0][1] < 2):
        return None

    use = {scored[0][2]}
    if args.fold_dust:
        for _small_n, _dust_n, script, utxos in scored[1:]:
            live = [
                u
                for u in utxos
                if classify(to_sats(u["amount"]), int(u.get("confirmations") or 0), args)
                != "immature"
            ]
            if live and all(
                classify(to_sats(u["amount"]), int(u.get("confirmations") or 0), args) == "dust"
                for u in live
            ):
                use.add(script)

    inputs = []
    for coin in coins:
        script = coin.get("scriptPubKey") or coin.get("address") or ""
        if script not in use:
            continue
        kind = classify(to_sats(coin["amount"]), int(coin.get("confirmations") or 0), args)
        if kind == "immature":
            continue
        if kind == "large" and not args.include_large:
            continue
        inputs.append(coin)
        if len(inputs) >= args.max_inputs:
            break
    if len(inputs) < 2:
        return None

    in_sats = sum(to_sats(c["amount"]) for c in inputs)
    vbytes = 10 + 148 * len(inputs) + 34
    fee = args.fee_sats
    if args.sat_per_vbyte > 0:
        fee = max(fee, int(vbytes * args.sat_per_vbyte))
    net = in_sats - fee
    if net <= args.dust_sats:
        return None

    outputs: list[int] = []
    remaining = net
    while remaining > 0:
        chunk = min(args.max_output_sats, remaining)
        if 0 < remaining - chunk < args.leftover_sats:
            chunk = remaining
        outputs.append(chunk)
        remaining -= chunk
        vbytes = 10 + 148 * len(inputs) + 34 * len(outputs)
        if args.sat_per_vbyte > 0:
            fee = max(args.fee_sats, int(vbytes * args.sat_per_vbyte))
    if not outputs:
        return None
    drift = in_sats - fee - sum(outputs)
    outputs[-1] += drift
    if outputs[-1] <= 0:
        return None
    return {"inputs": inputs, "outputs": outputs, "fee": fee, "vbytes": vbytes}


def emit_plan(plan: dict, ticker: str) -> None:
    in_sats = sum(to_sats(c["amount"]) for c in plan["inputs"])
    print(
        f"Plan: {len(plan['inputs'])} inputs ({from_sats(in_sats)} {ticker}) -> "
        f"{len(plan['outputs'])} outputs, fee {from_sats(plan['fee'])} {ticker}, "
        f"~{plan['vbytes']} vB"
    )
    for i, out in enumerate(plan["outputs"], 1):
        print(f"  output {i}: {from_sats(out)} {ticker}")


def send_plan(proxy, plan: dict, args: argparse.Namespace) -> str:
    if not args.broadcast:
        print("Dry-run only — no getnewaddress, no sign, no send.")
        print("Re-run with --broadcast after you are happy with the plan.")
        return ""
    vins = [{"txid": c["txid"], "vout": c["vout"]} for c in plan["inputs"]]
    vouts: dict[str, Decimal] = {}
    for amount in plan["outputs"]:
        addr = proxy.getnewaddress("consolidate")
        vouts[addr] = Decimal(from_sats(amount))
    raw = proxy.createrawtransaction(vins, vouts)
    signed = sign_raw(proxy, raw)
    if not signed.get("complete"):
        raise RuntimeError(f"Signing incomplete: {signed}")
    txid = proxy.sendrawtransaction(signed["hex"])
    print(f"Broadcast txid: {txid}")
    return txid


def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Consolidate small UTXOs. Dry-run unless --broadcast.")
    p.add_argument("--rpc-user", default=os.environ.get("RPCUSER", "user"))
    p.add_argument("--rpc-password", default=os.environ.get("RPCPASSWORD", "password"))
    p.add_argument("--rpc-host", default=os.environ.get("RPCHOST", "127.0.0.1"))
    p.add_argument("--rpc-port", default=os.environ.get("RPCPORT", "7896"))
    p.add_argument("--rpc-url", default=os.environ.get("RPCURL"))
    p.add_argument("--passphrase", default=os.environ.get("WALLET_PASSPHRASE", ""))
    p.add_argument("--unlock-seconds", type=int, default=300)
    p.add_argument("--max-input", type=str, default="25")
    p.add_argument("--min-input", type=str, default="0.01")
    p.add_argument("--dust", type=str, default="0.0001")
    p.add_argument("--max-output", type=str, default="10000")
    p.add_argument("--leftover", type=str, default="10")
    p.add_argument("--fee", type=str, default="0.001")
    p.add_argument("--sat-per-vbyte", type=float, default=0)
    p.add_argument("--max-inputs", type=int, default=200)
    p.add_argument("--min-conf", type=int, default=6)
    p.add_argument("--min-small", type=int, default=3)
    p.add_argument("--ticker", default="COIN")
    p.add_argument("--include-large", action="store_true", default=True)
    p.add_argument("--no-include-large", action="store_false", dest="include_large")
    p.add_argument("--fold-dust", action="store_true", default=True)
    p.add_argument("--no-fold-dust", action="store_false", dest="fold_dust")
    p.add_argument("--broadcast", action="store_true", help="Actually send (off by default)")
    p.add_argument("--loop", action="store_true", help="Keep planning until clean")
    p.add_argument("--wait", type=int, default=0, help="Seconds to wait between loop iterations")
    p.add_argument("--json", action="store_true")
    args = p.parse_args()
    args.max_input_sats = to_sats(args.max_input)
    args.min_input_sats = to_sats(args.min_input)
    args.dust_sats = to_sats(args.dust)
    args.max_output_sats = to_sats(args.max_output)
    args.leftover_sats = to_sats(args.leftover)
    args.fee_sats = to_sats(args.fee)
    return args


def main() -> int:
    args = parse_args()
    url = args.rpc_url or rpc_url(args.rpc_user, args.rpc_password, args.rpc_host, args.rpc_port)
    try:
        proxy = connect(url)
    except Exception as exc:
        sys.stderr.write(f"Could not connect to coin daemon: {exc}\n")
        return 1
    unlock(proxy, args.passphrase, args.unlock_seconds)

    sent = []
    while True:
        coins = proxy.listunspent(1, 99999999)
        if not coins:
            print("Wallet has no spendable UTXOs.")
            break
        plan = plan_once(coins, args)
        if plan is None:
            print("Wallet already clean under these knobs.")
            break
        emit_plan(plan, args.ticker)
        if args.json:
            print(json.dumps({
                "inputs": [{"txid": c["txid"], "vout": c["vout"]} for c in plan["inputs"]],
                "outputs_sats": plan["outputs"],
                "fee_sats": plan["fee"],
            }))
        txid = send_plan(proxy, plan, args)
        if txid:
            sent.append(txid)
        if not args.loop or not args.broadcast:
            break
        if args.wait:
            time.sleep(args.wait)
    if sent:
        print(f"Broadcast {len(sent)} transaction(s).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
