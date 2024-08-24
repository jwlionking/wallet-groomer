@echo off
REM Clear the screen
cls

REM Check if Python is installed
python --version >nul 2>&1
IF %ERRORLEVEL% NEQ 0 (
    echo Python is not installed.
    echo Downloading and installing Python...
    
    REM Download Python installer (ensure this link is the latest version)
    powershell -Command "Invoke-WebRequest -Uri 'https://www.python.org/ftp/python/3.11.4/python-3.11.4-amd64.exe' -OutFile 'python_installer.exe'"

    REM Install Python silently (add to PATH, install pip)
    python_installer.exe /quiet InstallAllUsers=1 PrependPath=1

    REM Cleanup installer
    del python_installer.exe

    REM Check if installation was successful
    python --version >nul 2>&1
    IF %ERRORLEVEL% NEQ 0 (
        echo Python installation failed. Exiting...
        pause
        exit /b 1
    ) ELSE (
        echo Python installed successfully.
    )
) ELSE (
    echo Python is already installed.
)

REM Display the title in blue using ANSI escape codes (requires ANSI support in the terminal)
echo(
echo [94m
echo ███    ██ █████   ██     ██     ███████ ████████            
echo ███    ██ ██  ██  ██     ██     ██          ██             
echo ██  █  ██ ███████ ██     ██     █████       ██             
echo ██ ███ ██ ██   ██ ██     ██     ██          ██             
echo  ███ ███ ██   ██ ███████ ███████ ███████    ██             
echo                                                           
echo  ██████ ██████  ██████  ██████ ███    ███ ███████ ██████  
echo ██      ██  ██ ██   ██ ██   ██ ████  ████ ██      ██  ██ 
echo ██  ███ ██████  ██   ██ ██   ██ ██ ████ ██ █████   ██████  
echo ██   ██ ██  ██  ██   ██ ██   ██ ██  ██  ██ ██      ██  ██ 
echo  ██████ ██  ██  ██████  ██████ ██      ██ ███████ ██  ██ 
echo                                                           
echo [0m

REM Display disclaimer
echo DISCLAIMER: Be sure you unlocked your wallet prior to using this.
echo Use the following command to unlock your wallet: walletpassphrase password 300
echo.

REM Set the default values for RPC server info
set /p rpc_user=Enter your RPC username [default: user]: 
if "%rpc_user%"=="" set rpc_user=user

set /p rpc_password=Enter your RPC password [default: password]: 
if "%rpc_password%"=="" set rpc_password=password

set /p rpc_host=Enter your RPC host [default: 127.0.0.1]: 
if "%rpc_host%"=="" set rpc_host=127.0.0.1

set /p rpc_port=Enter your RPC port (e.g., 7896): 
if "%rpc_port%"=="" set rpc_port=7896

REM Combine the RPC server information
set rpc_server=http://%rpc_user%:%rpc_password%@%rpc_host%:%rpc_port%

REM Call the Python script with the provided arguments
python -c "
import sys
import operator
from decimal import *
from bitcoinrpc.authproxy import AuthServiceProxy
import argparse

rpc_server = '%rpc_server%'

parser = argparse.ArgumentParser(description='This script generates transaction(s) to cleanup your wallet.')
parser.add_argument('-i', '--max_amt_input', type=float, default=25,
  help='The maximum input amount of a single transaction to consolidate (default: 25 coins)')
parser.add_argument('-n', '--max_num_tx', type=int, default=500,
  help='The maximum number of transactions to consolidate at once. Lower this if you are getting a tx-size error (default: 500)')
parser.add_argument('-o', '--max_amt_per_output', type=float, default=10000,
  help='The maximum amount (in coins) to send to a single output address (default: 10000 coins)')
parser.add_argument('-f', '--fee', type=float, default=0.001,
  help='The amount of fees (in coins) to use for the transaction')

args = parser.parse_args()

try:
  b = AuthServiceProxy(rpc_server)
  b.getblockchaininfo()
except:
  print(\"Couldn't connect to coin daemon\")
  sys.exit(1)

min_fee = Decimal(args.fee)

while True:
  coins = b.listunspent(1, 99999999)
  scripts = {}
  for coin in coins:
    script = coin['scriptPubKey']
    if script not in scripts:
      scripts[script] = (0, Decimal(0), 0)
    if (coin['amount'] < Decimal(args.max_amt_input) and coin['amount'] >= Decimal(0.01) and coin['confirmations'] > 100):
      scripts[script] = (scripts[script][0] + 1, scripts[script][1] + coin['amount'], scripts[script][0] + 1)
    else:
      scripts[script] = (scripts[script][0], scripts[script][1] + coin['amount'], scripts[script][0] + 1)

  most_overused = max(scripts.items(), key=operator.itemgetter(1))[0]

  if(scripts[most_overused][2] < 3 or scripts[most_overused][1] < Decimal(0.01)):
    print(\"Wallet already clean.\")
    sys.exit(0)

  usescripts = set([most_overused])

  for script in scripts.keys():
    if scripts[script][1] < Decimal(0.00010000):
      usescripts.add(script)

  amt = Decimal(0)
  txouts = []
  for coin in coins:
    if len(txouts) >= args.max_num_tx:
      break
    if coin['scriptPubKey'] in usescripts:
      amt += coin['amount']
      txout = {}
      txout['txid'] = coin['txid']
      txout['vout'] = coin['vout']
      txouts.append(txout)

  print('Creating tx from %d inputs of total value %s:' % (len(txouts), amt))
  for script in usescripts:
    print('  Script %s has %d txins and %s coins value.' % (script, scripts[script][2], str(scripts[script][1])))

  out = {}
  na = amt - min_fee
  while na > 0:
    amount = min(Decimal(args.max_amt_per_output), na)
    if ((na - amount) < 10):
      amount = na
    addr = b.getnewaddress('consolidate')
    if (Decimal(str(float(amount))) > 0):
      if addr not in out:
        out[addr] = float(0)
      out[addr] += float(amount)
    na -= Decimal(str(float(amount)))
  print('Paying %s coins (%s fee) to:' % (sum([Decimal(str(out[k])) for k in out.keys()]), amt - sum([Decimal(str(out[k])) for k in out.keys()])))
  for o in out.keys():
    print('  %s %s' % (o, out[o]))

  txn = b.createrawtransaction(txouts, out)
  signed_txn = b.signrawtransaction(txn)
  print('Bytes: %d Fee: %s' % (len(signed_txn['hex']) / 2, amt - sum([Decimal(str(out[x])) for x in out.keys()])))

  txid = b.sendrawtransaction(signed_txn['hex'])
  print('Transaction sent! txid: %s\\n' % txid)
"
pause
