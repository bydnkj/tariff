#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Pages 部署保底：线上落后才补发构建，且不与正在进行的构建重复。"""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
import pages_deploy_guard as p  # noqa: E402


class TestPagesGuard(unittest.TestCase):
    def setUp(self):
        self._http, self._token = p.http, p.TOKEN
        p.TOKEN = "fake"
        self.calls = []
        self.live_count = 204
        self.head_count = 204
        self.build_status = "built"

        def fake(url, method="GET", body=None, api=False):
            self.calls.append((method, url))
            if api and url.endswith("/pages/builds/latest"):
                return {"status": self.build_status}
            if "rdtscx.github.io" in url:
                return {"count": self.live_count, "version": "v1"}
            if "raw.githubusercontent" in url:
                return {"count": self.head_count, "version": "v1"}
            return {}

        p.http = fake

    def tearDown(self):
        p.http, p.TOKEN = self._http, self._token

    def posts(self):
        return [c for c in self.calls if c[0] == "POST"]

    def test_01_no_rebuild_when_consistent(self):
        p.main()
        self.assertEqual(self.posts(), [])

    def test_02_rebuild_when_online_behind_main(self):
        self.live_count, self.head_count = 203, 204
        p.main()
        self.assertEqual(len(self.posts()), 1)
        self.assertTrue(self.posts()[0][1].endswith("/pages/builds"))

    def test_03_no_rebuild_while_build_in_flight(self):
        self.live_count, self.head_count = 203, 204
        self.build_status = "queued"
        p.main()
        self.assertEqual(self.posts(), [])

    def test_04_signature_uses_count_and_version(self):
        self.assertEqual(p.signature({"count": 3, "version": "a"}), (3, "a"))
        self.assertIsNone(p.signature("bad"))
        self.assertEqual(len(p.MANIFESTS), 4)


if __name__ == "__main__":
    unittest.main(verbosity=2)
