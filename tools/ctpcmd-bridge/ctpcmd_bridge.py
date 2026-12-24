#!/usr/bin/env python3
"""Bridge openctp ctpcmd's ctpprice subscribe stream to OpenTick's CTP adapter.

This is an optional alternative to tools/ctp-bridge for machines that already have
ctpcmd installed. It runs one long-lived `ctpprice subscribe` process, converts each
DepthMarketData JSON line into OpenTick's line protocol, and relays it over a loopback
TCP socket. The Rattle adapter in crates/ctp stays unchanged.

Only market data is used. ctporder is never invoked, so this tool cannot place orders.

The channel is required (or set CTPCMD_CHANNEL) so a live channel is never selected
silently. Prefer SimNow-Sim when testing. Credentials are taken from ctpcmd's own
configuration or CTPCMD_USER / CTPCMD_PASSWORD environment variables; this bridge does
not read or print them.
"""

import argparse
import json
import math
import os
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time

PROTOCOL_VERSION = 1


def now_ms():
    return int(time.time() * 1000)


def log(message):
    sys.stderr.write("[ctpcmd-bridge] %s\n" % message)
    sys.stderr.flush()


def finite_number(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    return number


def positive_price(value):
    number = finite_number(value)
    if number is None or number <= 0:
        return None
    return number


def non_negative(value):
    number = finite_number(value)
    if number is None or number < 0:
        return 0.0
    return number


def valid_symbol(symbol):
    if not isinstance(symbol, str) or not symbol or len(symbol) > 48:
        return False
    return all(ch.isalnum() or ch in "._-&" for ch in symbol)


def make_tick(message, received_ms):
    """Converts one ctpprice JSON object into the fields of a `tick` line.

    Returns None for events that are not a usable DepthMarketData snapshot.
    """
    if not isinstance(message, dict):
        return None
    if message.get("event") != "DepthMarketData":
        return None
    data = message.get("data")
    if not isinstance(data, dict):
        return None
    symbol = data.get("InstrumentID")
    if not valid_symbol(symbol):
        return None
    last = positive_price(data.get("LastPrice"))
    if last is None:
        return None
    bid = positive_price(data.get("BidPrice1")) or 0.0
    ask = positive_price(data.get("AskPrice1")) or 0.0
    volume = non_negative(data.get("Volume"))
    open_interest = non_negative(data.get("OpenInterest"))
    trading_day = data.get("TradingDay")
    if not isinstance(trading_day, str) or not trading_day.isdigit():
        trading_day = "-"
    return {
        "symbol": symbol,
        "epoch_ms": received_ms,
        "last": last,
        "bid": bid,
        "ask": ask,
        "volume": volume,
        "open_interest": open_interest,
        "trading_day": trading_day,
    }


def format_tick(tick):
    return (
        "tick,%s,%d,%.6f,%.6f,%.6f,%.0f,%.0f,%s\n"
        % (
            tick["symbol"],
            tick["epoch_ms"],
            tick["last"],
            tick["bid"],
            tick["ask"],
            tick["volume"],
            tick["open_interest"],
            tick["trading_day"],
        )
    )


def parse_listen(value):
    host, sep, port_text = value.rpartition(":")
    if not sep or not host:
        raise argparse.ArgumentTypeError("expected HOST:PORT, for example 127.0.0.1:7700")
    try:
        port = int(port_text)
    except ValueError:
        raise argparse.ArgumentTypeError("invalid port: %s" % port_text)
    if port <= 0 or port > 65535:
        raise argparse.ArgumentTypeError("port must be between 1 and 65535")
    return host, port


class Bridge:
    def __init__(self, args):
        self.args = args
        self.stop_event = threading.Event()
        self.clients = []
        self.clients_lock = threading.Lock()
        self.write_lock = threading.Lock()
        self.latest_lock = threading.Lock()
        self.latest = {}
        self.child_lock = threading.Lock()
        self.child = None
        self.server = None
        self.reader_thread = None
        self.heartbeat_thread = None

    def _log_start(self):
        log("listening on %s" % self.args.listen)
        log("market data only: ctpprice subscribe; ctporder is never called")
        log("channel: %s" % self.args.channel)
        if "live" in self.args.channel.lower():
            log("warning: channel name contains 'live'; prefer a simulation channel for testing")

    def _child_env(self):
        env = os.environ.copy()
        # A timeout would make subscribe exit after a fixed time. The bridge owns process
        # lifetime, so do not inherit a one from the caller.
        env.pop("CTPCMD_TIMEOUT", None)
        if self.args.flowpath:
            os.makedirs(self.args.flowpath, exist_ok=True)
            env["CTPCMD_FLOWPATH"] = os.path.expanduser(self.args.flowpath)
        return env

    def _ctpprice_command(self):
        return [
            self.args.ctpprice,
            "--no-pretty",
            "--channel",
            self.args.channel,
        ] + (["--config", self.args.config] if self.args.config else []) + [
            "subscribe",
            self.args.symbols,
        ]

    def _send_line(self, conn, line):
        with self.write_lock:
            try:
                conn.sendall(line.encode("utf-8"))
                return True
            except OSError:
                return False

    def _drop_client(self, conn):
        with self.clients_lock:
            if conn not in self.clients:
                return
            self.clients.remove(conn)
        try:
            conn.close()
        except OSError:
            pass

    def _broadcast(self, line):
        with self.clients_lock:
            clients = list(self.clients)
        for conn in clients:
            if not self._send_line(conn, line):
                self._drop_client(conn)

    def _handle_client(self, conn):
        with self.clients_lock:
            self.clients.append(conn)
        self._send_line(conn, "status,connected\n")
        with self.latest_lock:
            current = list(self.latest.values())
        for line in current:
            if not self._send_line(conn, line):
                self._drop_client(conn)
                return
        conn.settimeout(1.0)
        try:
            while not self.stop_event.is_set():
                try:
                    data = conn.recv(4096)
                except socket.timeout:
                    continue
                except OSError:
                    break
                if not data:
                    break
        finally:
            self._drop_client(conn)

    def _accept_loop(self):
        while not self.stop_event.is_set():
            try:
                conn, _ = self.server.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            conn.settimeout(1.0)
            threading.Thread(target=self._handle_client, args=(conn,), daemon=True).start()

    def _heartbeat_loop(self):
        interval = self.args.heartbeat_interval
        while not self.stop_event.wait(interval):
            self._broadcast("heartbeat,%d\n" % now_ms())

    def _reader_loop(self):
        while not self.stop_event.is_set():
            command = self._ctpprice_command()
            try:
                child = subprocess.Popen(
                    command,
                    stdout=subprocess.PIPE,
                    stderr=None,
                    text=True,
                    bufsize=1,
                    env=self._child_env(),
                )
            except OSError as error:
                log("could not start ctpprice: %s" % error)
                self.stop_event.wait(self.args.reconnect_delay)
                continue

            with self.child_lock:
                self.child = child
            log("started ctpprice for %s; subscription channel %s" % (self.args.symbols, self.args.channel))
            try:
                for line in child.stdout:
                    if self.stop_event.is_set():
                        break
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        message = json.loads(line)
                    except json.JSONDecodeError:
                        log("ignoring non-JSON line from ctpprice")
                        continue
                    if isinstance(message, dict) and "code" in message and message.get("code") != 0:
                        log("ctpprice error: code=%s message=%s" % (message.get("code"), message.get("message", "")))
                        continue
                    tick = make_tick(message, now_ms())
                    if tick is None:
                        continue
                    text = format_tick(tick)
                    with self.latest_lock:
                        self.latest[tick["symbol"]] = text
                    self._broadcast(text)
            finally:
                with self.child_lock:
                    self.child = None
                if child.poll() is None:
                    child.terminate()
                try:
                    child.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()
                if not self.stop_event.is_set():
                    log("ctpprice exited (code %s); restarting" % child.returncode)
                    self.stop_event.wait(self.args.reconnect_delay)

    def start(self):
        if not os.path.isfile(self.args.ctpprice) or not os.access(self.args.ctpprice, os.X_OK):
            raise RuntimeError("ctpprice is not executable: %s" % self.args.ctpprice)
        host, port = self.args.parsed_listen
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind((host, port))
        server.listen(8)
        server.settimeout(0.5)
        self.server = server
        self._log_start()
        self.reader_thread = threading.Thread(target=self._reader_loop, daemon=True)
        self.heartbeat_thread = threading.Thread(target=self._heartbeat_loop, daemon=True)
        self.reader_thread.start()
        self.heartbeat_thread.start()

    def serve(self):
        try:
            self._accept_loop()
        finally:
            self.stop()

    def stop(self):
        self.stop_event.set()
        with self.child_lock:
            child = self.child
        if child is not None and child.poll() is None:
            child.terminate()
        if self.server is not None:
            try:
                self.server.close()
            except OSError:
                pass
        if self.reader_thread is not None and self.reader_thread.is_alive():
            self.reader_thread.join(timeout=5)
        with self.child_lock:
            child = self.child
        if child is not None and child.poll() is None:
            child.kill()
        with self.clients_lock:
            clients = list(self.clients)
            self.clients = []
        for conn in clients:
            try:
                conn.close()
            except OSError:
                pass


def default_ctpprice():
    return os.environ.get("CTPPRICE_BIN") or shutil.which("ctpprice") or os.path.expanduser("~/.local/bin/ctpprice")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--symbols", required=True, help="comma-separated contracts, e.g. ag2702,rb2605 or SHFE.rb2605")
    parser.add_argument("--channel", default=os.environ.get("CTPCMD_CHANNEL"), help="ctpcmd broker channel (required; or set CTPCMD_CHANNEL)")
    parser.add_argument("--config", default=os.environ.get("CTPCMD_CONFIG"), help="brokers.xml path (default: ctpcmd's own)")
    parser.add_argument("--flowpath", default=os.environ.get("CTPCMD_FLOWPATH"), help="CTP flow directory")
    parser.add_argument("--listen", default="127.0.0.1:7700", help="local listen address (default 127.0.0.1:7700)")
    parser.add_argument("--ctpprice", default=default_ctpprice(), help="path to ctpprice (default: PATH or ~/.local/bin/ctpprice)")
    parser.add_argument("--reconnect-delay", type=float, default=2.0, help="seconds to wait before restarting ctpprice")
    parser.add_argument("--heartbeat-interval", type=float, default=1.0, help="seconds between heartbeat lines")
    args = parser.parse_args()

    if not args.channel:
        parser.error("--channel is required (for example --channel SimNow-Sim); or set CTPCMD_CHANNEL")
    symbols = [part.strip() for part in args.symbols.split(",") if part.strip()]
    if not symbols:
        parser.error("--symbols must name at least one contract")
    args.symbols = ",".join(symbols)
    try:
        args.parsed_listen = parse_listen(args.listen)
    except argparse.ArgumentTypeError as error:
        parser.error("--listen: %s" % error)
    if args.heartbeat_interval <= 0 or args.reconnect_delay < 0:
        parser.error("intervals must be positive")
    args.ctpprice = os.path.expanduser(args.ctpprice)
    if args.config:
        args.config = os.path.expanduser(args.config)
    if args.flowpath:
        args.flowpath = os.path.expanduser(args.flowpath)

    bridge = Bridge(args)

    def on_signal(_signum, _frame):
        bridge.stop_event.set()

    signal.signal(signal.SIGINT, on_signal)
    signal.signal(signal.SIGTERM, on_signal)

    try:
        bridge.start()
    except (OSError, RuntimeError) as error:
        log(str(error))
        return 1
    bridge.serve()
    return 0


if __name__ == "__main__":
    sys.exit(main())
