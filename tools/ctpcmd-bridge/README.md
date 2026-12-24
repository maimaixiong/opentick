# ctpcmd bridge

An optional alternative to [the C++ bridge](../ctp-bridge) for machines that already have
[openctp ctpcmd](http://www.openctp.cn/ctpcmd.html) installed. It runs one long-lived
`ctpprice subscribe` process, converts each `DepthMarketData` JSON line into OpenTick's
line protocol, and relays snapshots over a loopback TCP socket. The Rattle adapter in
`crates/ctp` and its environment variables are unchanged.

**Market data only.** The bridge calls `ctpprice` and never invokes `ctporder`, so it
cannot place, cancel or query real orders. Trading in OpenTick stays in the paper engine.

## Requirements

- Python 3 (standard library only)
- `ctpprice` from ctpcmd on `PATH`, or pass `--ctpprice /path/to/ctpprice`
- ctpcmd configured, normally with `~/.config/ctpcmd/ctp.conf` and `brokers.xml`

## Run it

Use an explicit channel. A simulation channel is best for testing; the channel is required
precisely so a live account is never selected silently.

```sh
# terminal 1: start the bridge (market data only)
python3 tools/ctpcmd-bridge/ctpcmd_bridge.py \
  --channel SimNow-Sim \
  --symbols ag2702,rb2605

# terminal 2: start OpenTick on the same symbols
OPENTICK_DATA=ctp OPENTICK_CTP_SYMBOLS=ag2702,rb2605 \
OPENTICK_CTP_CATALOG=tools/ctp-bridge/ctp_instruments.sample.csv \
bazel run //crates/server:opentick
```

If your ctpcmd is configured with a broker's `marketfront` and credentials, the bridge
reuses that configuration. Credentials remain inside ctpcmd: the bridge does not read,
print or pass passwords on the command line.

`--symbols` may include exchange prefixes (`SHFE.rb2605`), because ctpcmd accepts them.
OpenTick's `OPENTICK_CTP_SYMBOLS` must use the plain `InstrumentID` that ctpcmd prints
(`rb2605`). Using plain names in both places is the least surprising.

## Options

| Option | Default | Meaning |
|---|---|---|
| `--symbols` | required | Comma-separated contracts to subscribe to |
| `--channel` | `CTPCMD_CHANNEL` | ctpcmd channel name; required |
| `--config` | ctpcmd's config | `brokers.xml` path |
| `--flowpath` | ctpcmd's flow path | CTP flow directory; created if missing |
| `--listen` | `127.0.0.1:7700` | Bridge listen address; keep it on loopback |
| `--ctpprice` | `PATH` or `~/.local/bin/ctpprice` | `ctpprice` executable |
| `--reconnect-delay` | `2` | Seconds before restarting a stopped `ctpprice` |
| `--heartbeat-interval` | `1` | Seconds between heartbeat lines |

The bridge removes `CTPCMD_TIMEOUT` from the child environment. A timeout would make
`subscribe` exit after a fixed time; this bridge owns the process lifetime instead.

## Protocol

Same lines as the C++ bridge:

```
tick,<symbol>,<epoch_ms>,<last>,<bid>,<ask>,<volume>,<open_interest>,<trading_day>
heartbeat,<epoch_ms>
```

`ctpprice` prints one JSON object per line. The bridge reads `DepthMarketData` events,
takes `InstrumentID`, `LastPrice`, `BidPrice1`, `AskPrice1`, `Volume`, `OpenInterest` and
`TradingDay`, drops unusable snapshots (for example a missing or non-positive last price),
and emits a tick. `null` bid/ask or open interest becomes zero. The timestamp is the
receipt time in epoch milliseconds.

`ctpprice subscribe` has no heartbeat of its own. The bridge sends one every second, so
OpenTick can tell "bridge alive, market quiet" from "bridge gone"; per-symbol snapshots
are still marked stale by the adapter after `OPENTICK_CTP_STALE_MS`.

## Tests

```sh
python3 -m unittest discover -s tools/ctpcmd-bridge -p 'test_*.py'
```

## Differences from the C++ bridge

| | C++ bridge | ctpcmd bridge |
|---|---|---|
| Needs CTP SDK | yes | no |
| Needs ctpcmd | no | yes |
| Data path | CTP MdApi directly | `ctpprice subscribe` JSON |
| Credentials | passed to the bridge | owned by ctpcmd |
| History | CSV backfill | CSV backfill |

Neither bridge supplies history, and neither sends orders to CTP.

中文完整说明（配置、协议、安全、历史回填、故障排查）：[`docs/CTP.md`](../../docs/CTP.md)。
