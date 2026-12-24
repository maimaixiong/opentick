import argparse
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(__file__))

from ctpcmd_bridge import format_tick, make_tick, parse_listen


def message(**overrides):
    data = {
        "InstrumentID": "ag2702",
        "LastPrice": 10140.0,
        "BidPrice1": 10139.0,
        "AskPrice1": 10140.0,
        "Volume": 971877,
        "OpenInterest": 277158.0,
        "TradingDay": "20261224",
    }
    data.update(overrides)
    return {"event": "DepthMarketData", "data": data}


class TickParsingTest(unittest.TestCase):
    def test_regular_tick(self):
        tick = make_tick(message(), 1_700_000_000_000)
        self.assertIsNotNone(tick)
        self.assertEqual(tick["symbol"], "ag2702")
        self.assertEqual(tick["last"], 10140.0)
        self.assertEqual(tick["bid"], 10139.0)
        self.assertEqual(tick["ask"], 10140.0)
        self.assertEqual(tick["volume"], 971877.0)
        self.assertEqual(tick["open_interest"], 277158.0)
        self.assertEqual(
            format_tick(tick),
            "tick,ag2702,1700000000000,10140.000000,10139.000000,10140.000000,971877,277158,20261224\n",
        )

    def test_null_quote_fields_become_zero(self):
        tick = make_tick(message(BidPrice1=None, AskPrice1=None, OpenInterest=None), 1_700_000_000_000)
        self.assertIsNotNone(tick)
        self.assertEqual(tick["bid"], 0.0)
        self.assertEqual(tick["ask"], 0.0)
        self.assertEqual(tick["open_interest"], 0.0)

    def test_bad_market_data_is_dropped(self):
        self.assertIsNone(make_tick(message(LastPrice=0), 1))
        self.assertIsNone(make_tick(message(LastPrice=None), 1))
        self.assertIsNone(make_tick(message(InstrumentID="bad,symbol"), 1))
        self.assertIsNotNone(make_tick(message(LastPrice="10140.5"), 1))
        self.assertIsNone(make_tick({"event": "other", "data": {}}, 1))
        self.assertIsNone(make_tick({"code": 9999, "message": "Disconnected."}, 1))

    def test_listen_address(self):
        self.assertEqual(parse_listen("127.0.0.1:7700"), ("127.0.0.1", 7700))
        for bad in ("7700", "127.0.0.1:0", "127.0.0.1:70000", "127.0.0.1:abc"):
            with self.assertRaises(argparse.ArgumentTypeError):
                parse_listen(bad)


if __name__ == "__main__":
    unittest.main()
