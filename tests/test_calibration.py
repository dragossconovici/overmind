import unittest

from engine import calibration as cb
from engine import run


def factors(structure, momentum):
    return [{"id": "structure", "vote": structure}, {"id": "momentum", "vote": momentum}]


class CalibrationTest(unittest.TestCase):
    def test_daily_is_contrarian_on_structure(self):
        down, up = cb.daily_p_up(factors(-2, 0)), cb.daily_p_up(factors(2, 0))
        self.assertGreater(down, cb.BASE["D"])
        self.assertLess(up, cb.BASE["D"])
        self.assertEqual(cb.probability("D", factors(-2, 0), 5)["direction"], "bullish")

    def test_no_claimed_edge_on_w_and_h4(self):
        for tf in ("W", "H4"):
            for s in (-2, 2):
                p = cb.probability(tf, factors(s, 1), 4)
                self.assertEqual((p["p_up"], p["edge"], p["direction"]), (cb.BASE[tf], False, "neutral"))

    def test_missing_votes_fall_back_to_base_rate(self):
        for f in ([], [{"id": "structure", "vote": None}, {"id": "momentum", "vote": 1}]):
            p = cb.probability("D", f, 5)
            self.assertEqual((p["p_up"], p["edge"]), (cb.BASE["D"], False))


class TrackRecordTest(unittest.TestCase):
    def closed(self, prices):
        return {"D": [{"t": i * 86400, "c": float(p)} for i, p in enumerate(prices)]}

    def entry(self, **kw):
        return dict({"tf": "D", "candle_t": 0, "made_at": "x", "bias": "bearish", "confidence": 70,
                     "price": 110.0, "outcome": None}, **kw)

    def test_reference_is_the_final_close_and_wrong_old_results_are_fixed(self):
        # published with a wrong reference (110 instead of 100) and counted as a hit
        old = self.entry(outcome="hit", price_after=105.0)
        h = run.update_history({"entries": [old]}, {}, self.closed([100, 101, 102, 103, 104, 105]))
        e = h["entries"][0]
        self.assertEqual((e["price"], e["price_after"], e["outcome"]), (100.0, 105.0, "miss"))
        self.assertEqual(h["stats"]["D"]["always_up"], 100)
        # evaluated once, then frozen even if the source revises its prices
        again = run.update_history(h, {}, self.closed([200, 1, 1, 1, 1, 1]))["entries"][0]
        self.assertEqual((again["price"], again["outcome"]), (100.0, "miss"))

    def test_waits_for_the_full_horizon(self):
        h = run.update_history({"entries": [self.entry()]}, {}, self.closed([100, 101, 102, 103, 104]))
        self.assertIsNone(h["entries"][0]["outcome"])

    def test_candle_missing_from_series_uses_time(self):
        c = {"D": [{"t": i * 86400 + 3600, "c": 90.0} for i in range(8)]}
        e = run.update_history({"entries": [self.entry()]}, {}, c)["entries"][0]
        self.assertEqual((e["price"], e["outcome"]), (110.0, "hit"))


if __name__ == "__main__":
    unittest.main()
