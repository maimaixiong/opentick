#!/usr/bin/env python3
"""Synthetic CTP-bridge protocol server for trying the OpenTick CTP adapter without a
CTP account. It speaks the same line protocol as ctp_md_bridge, with generated prices.

This is a test tool, not market data and not a replacement for the real bridge:

    python3 mock_bridge.py --symbols rb2601,au2602
    OPENTICK_DATA=ctp OPENTICK_CTP_SYMBOLS=rb2601,au2602 \
        OPENTICK_CTP_CATALOG=tools/ctp-bridge/ctp_instruments.sample.csv \
        bazel run //crates/server:opentick
"""

import argparse
import random
import socket
import threading
import time


def parse_address(text):
    host, _, port = text.rpartition(":")
    return host or "127.0.0.1", int(port)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--listen", default="127.0.0.1:7700")
    parser.add_argument("--symbols", required=True, help="comma-separated contracts")
    parser.add_argument("--interval", type=float, default=0.5, help="seconds between ticks")
    parser.add_argument("--start", type=float, default=3500.0, help="starting price")
    args = parser.parse_args()

    symbols = [s.strip() for s in args.symbols.split(",") if s.strip()]
    if not symbols:
        parser.error("at least one symbol is required")
    host, port = parse_address(args.listen)

    state = {}
    for symbol in symbols:
        state[symbol] = {
            "last": args.start + random.uniform(-50.0, 50.0),
            "volume": 0.0,
            "open_interest": 10000.0,
        }

    clients = []
    clients_lock = threading.Lock()

    def send_line(conn, line):
        try:
            conn.sendall(line.encode("utf-8"))
            return True
        except OSError:
            return False

    def broadcast(line):
        with clients_lock:
            current = list(clients)
        for conn in current:
            if not send_line(conn, line):
                with clients_lock:
                    if conn in clients:
                        clients.remove(conn)
                try:
                    conn.close()
                except OSError:
                    pass

    def handle_client(conn):
        with clients_lock:
            clients.append(conn)
        send_line(conn, "status,connected\n")
        # The adapter sends subscribe,...; this mock ignores it and streams every symbol.
        try:
            while conn.recv(4096):
                pass
        except OSError:
            pass
        finally:
            with clients_lock:
                if conn in clients:
                    clients.remove(conn)
            try:
                conn.close()
            except OSError:
                pass

    def ticker():
        while True:
            now_ms = int(time.time() * 1000)
            for symbol in symbols:
                item = state[symbol]
                step = random.uniform(-1.0, 1.0)
                item["last"] = max(0.01, item["last"] + step)
                item["volume"] += random.randint(0, 20)
                line = "tick,%s,%d,%.6f,%.6f,%.6f,%.0f,%.0f,%s\n" % (
                    symbol,
                    now_ms,
                    item["last"],
                    item["last"] - 0.5,
                    item["last"] + 0.5,
                    item["volume"],
                    item["open_interest"],
                    time.strftime("%Y%m%d"),
                )
                broadcast(line)
            broadcast("heartbeat,%d\n" % now_ms)
            time.sleep(max(0.05, args.interval))

    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    server.bind((host, port))
    server.listen(8)
    threading.Thread(target=ticker, daemon=True).start()
    print("mock CTP bridge listening on %s:%d for %s" % (host, port, ",".join(symbols)), flush=True)
    while True:
        conn, _ = server.accept()
        threading.Thread(target=handle_client, args=(conn,), daemon=True).start()


if __name__ == "__main__":
    main()
