"""Synthetic, single-edition handoffs from a local downloader."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import myx_hints
from tests.support import FakeAudible, FakeConfig, product, write_json
from tests.test_matching import id3_book, mambook, run

ASIN = "B012345678"
OTHER = "B098765432"


class HandoffTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.mb = mambook("release", id3_book("Bad title", ["Unknown"], 3600), td.name)
        self.path = Path(self.mb.files[0].fullPath)
        self.path.parent.mkdir()
        self.path.write_bytes(b"demo")
        raw = {"handoff": {"asin": ASIN, "files": {str(self.path): 4}}}
        path = write_json(td.name, "jobs.json", {str(self.path): raw})
        self.cfg = FakeConfig(td.name)
        self.cfg.data["Config"].update(hints_file=path, pin_max_runtime_delta_min=20,
                                       pin_max_runtime_delta_pct=8, pin_narrator_veto=1)
        self.mb.applyHints(self.cfg)
        self.client = FakeAudible(by_asin={ASIN: product(ASIN, "Correct book", ["Writer"], 60)},
                                  search=[product(OTHER, "Bad title", ["Unknown"], 60)])

    def test_direct_catalog_lookup_without_fuzzy_scoring(self):
        with patch("myx_utilities.fuzzymatch", side_effect=AssertionError):
            best, _ = run(self.mb, self.client, self.cfg)
        self.assertEqual(best.asin, ASIN)
        self.assertEqual(len(self.client.calls), 1)

    def held(self, calls):
        result, out = run(self.mb, self.client, self.cfg)
        self.assertIsNone(result)
        self.assertIn("Pass 0 held", out)
        self.assertFalse(self.mb.matchFound())
        self.assertEqual(len(self.client.calls), calls)

    def test_conflicting_lowercase_tag(self):
        tags = {"audible_asin": ASIN, "asin": OTHER}
        with patch("subprocess.Popen") as proc:
            proc.return_value.communicate.return_value = (json.dumps({"format": {"duration": 3600, "tags": tags}}), "")
            self.mb.files[0].ffprobe("release")
        self.held(0)

    def test_missing_track(self):
        self.mb.hint["handoff"]["files"]["/other.mp3"] = 100
        self.held(0)

    def test_wrong_size(self):
        self.path.write_bytes(b"changed")
        self.held(0)

    def test_missing_product(self):
        self.client.by_asin.clear()
        self.held(1)

    def test_wrong_product(self):
        self.client.by_asin[ASIN]["asin"] = OTHER
        self.held(1)

    def test_runtime_refusal_never_falls_back(self):
        self.client.by_asin[ASIN]["runtime_length_min"] = 160
        self.held(1)

    def test_narrator_conflict(self):
        self.mb.ffprobeBook.setNarrators("Alex Smith")
        self.client.by_asin[ASIN]["narrators"] = [{"name": "Jamie Jones"}]
        self.held(1)

    def test_invalid_manifest(self):
        for files in ({}, {"relative": 5}, {"/a": False}, {"/a": 0}, {"/a/../b": 10}):
            with self.assertRaises(myx_hints.HintsError):
                myx_hints.normalizeHint({"handoff": {"asin": ASIN, "files": files}})
