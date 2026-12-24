# CTP market-data bridge

OpenTick charts Chinese futures through CTP. The CTP `MdApi` is a closed C++ SDK with a
C++ callback interface, so it runs in this small bridge process instead of inside the
Rattle server. The bridge owns the CTP login and subscriptions and relays live snapshots
to `crates/ctp` over a loopback TCP socket.

```
CTP broker ──CTP protocol──> ctp-bridge (C++ MdApi) ──line protocol──> OpenTick server
```

The default OpenTick build stays dependency-free: CTP support only starts when
`OPENTICK_DATA=ctp`, and the bridge is the only part that links the CTP SDK.

If you already have openctp's `ctpcmd` installed, [`../ctpcmd-bridge`](../ctpcmd-bridge)
is an alternative that runs `ctpprice subscribe` and speaks the same protocol; it needs
no CTP SDK or C++ build. This page describes the self-contained C++ bridge.

## 1. Build the bridge

Get the CTP SDK from your broker, SimNow/OpenCTP, or the exchange vendor. The Linux
x86-64 package normally has this layout:

```
$CTP_HOME/include/ThostFtdcMdApi.h
$CTP_HOME/include/ThostFtdcUserApiStruct.h
$CTP_HOME/include/ThostFtdcUserApiDataType.h
$CTP_HOME/lib/thostmduserapi_se.so
```

Then:

```sh
make -C tools/ctp-bridge CTP_HOME=/opt/ctp
```

If your SDK names the library differently, pass `CTP_MD_LIB=/path/to/thostmduserapi_se.so`.
The bridge does not redistribute CTP headers or binaries.

If `CTP_HOME` does not contain the SDK (for example `/opt/ctp` cannot be created without
root), the build automatically fetches a project-local copy into
`tools/ctp-bridge/.ctp-sdk/` with [`fetch_sdk.sh`](fetch_sdk.sh). That script uses the
ctp2rs mirror of CTP 6.7.2 by default; set `CTP_SDK_URL` to point at your broker's SDK
mirror instead. The local copy is ignored by git.

## 2. Run the bridge

```sh
tools/ctp-bridge/ctp-bridge \
  --front tcp://FRONT_HOST:PORT \
  --broker 9999 \
  --user USER \
  --password PASSWORD \
  --symbols rb2601,au2602 \
  --flow ./ctp_flow/ \
  --listen 127.0.0.1:7700
```

`--front` can be given more than once, and each value may list several comma-separated
fronts. `--symbols` is the list of CTP contracts the bridge subscribes to. Credentials
and front addresses depend on your broker or the OpenCTP/SimNow environment.

The bridge listens on `127.0.0.1:7700` by default. Keep it on a loopback address: the
protocol has no authentication. It retries the CTP connection itself; the OpenTick
adapter retries the bridge connection itself.

## 3. Run OpenTick on CTP data

```sh
OPENTICK_DATA=ctp \
OPENTICK_CTP_SYMBOLS=rb2601,au2602 \
OPENTICK_CTP_CATALOG=tools/ctp-bridge/ctp_instruments.sample.csv \
bazel run //crates/server:opentick
```

| Variable | Default | Meaning |
|---|---|---|
| `OPENTICK_DATA` | `seed` | Set to `ctp` to select the CTP adapter |
| `OPENTICK_CTP_SYMBOLS` | none (required) | Comma-separated contracts; must match the bridge's `--symbols` |
| `OPENTICK_CTP_HOST` / `OPENTICK_CTP_PORT` | `127.0.0.1` / `7700` | Bridge address |
| `OPENTICK_CTP_CATALOG` | `ctp_instruments.csv` | Instrument metadata CSV |
| `OPENTICK_CTP_HISTORY_DIR` | `ctp_history` | Optional CSV history directory |
| `OPENTICK_CTP_STALE_MS` | `300000` | Snapshot age after which the symbol is skipped |

The catalog maps contracts (or product prefixes such as `rb`) to the minimum price step,
contract multiplier, currency and margin leverage:

```csv
symbol,tick_size,multiplier,currency,max_leverage
rb2601,1,10,CNY,10
au,0.02,1000,CNY,10
```

`tools/ctp-bridge/ctp_instruments.sample.csv` has common products; verify the values
against your broker before trading. Without a matching row the adapter falls back to
`tick=0.01`, `multiplier=1`, `CNY`, `max_leverage=10` and prints a warning.

### History

CTP `MdApi` streams real-time snapshots; it has no historical bars. Backfill with optional
CSV files in the history directory:

- `<symbol>.minute.csv` — `time,open,high,low,close,volume`
- `<symbol>.daily.csv` — same columns

`time` is a Unix timestamp in seconds. Files are optional; without them a chart starts
when the adapter starts receiving live ticks. Once OpenTick is running, the server
aggregates live ticks into candles in memory as usual.

## Protocol

One event per line, all fields comma-separated:

```
tick,<symbol>,<epoch_ms>,<last>,<bid>,<ask>,<volume>,<open_interest>,<trading_day>
heartbeat,<epoch_ms>
```

The adapter may send `subscribe,<symbol>,...` after connecting; the current bridge
ignores it and subscribes to its `--symbols` list, so keep the two lists equal.
`volume` is CTP's cumulative trading-day volume; the adapter turns it into per-tick
volume deltas. CTP's invalid sentinel prices are skipped instead of reaching the chart.

## Try it without CTP

A synthetic protocol server is included for development:

```sh
python3 tools/ctp-bridge/mock_bridge.py --symbols rb2601,au2602
OPENTICK_DATA=ctp OPENTICK_CTP_SYMBOLS=rb2601,au2602 \
  OPENTICK_CTP_CATALOG=tools/ctp-bridge/ctp_instruments.sample.csv \
  bazel run //crates/server:opentick
```

The mock generates prices; it is not CTP data and not for trading.

## Limits

- Market data only. Orders stay in OpenTick's paper-trading engine and are never sent
  to CTP.
- This bridge does not crawl historical data from CTP; use the CSV backfill files above.
- A bridge restart reconnects to CTP, but OpenTick history kept in memory only starts
  again from the next live tick unless the CSV files are present.

中文完整说明（配置、协议、安全、历史回填、故障排查）：[`docs/CTP.md`](../../docs/CTP.md)。
