"""Compiler output consumed by the Windows and Linux Wondershot Builders."""
from contextlib import redirect_stdout
import importlib.util
import io
from pathlib import Path
import unittest
from unittest.mock import patch


spec = importlib.util.spec_from_file_location("make_wonder", Path(__file__).resolve().parents[1] / "nx2/make_wonder.py")
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)


class CompileProgressTests(unittest.TestCase):
    def replay(self, *lines, linux=False):
        output = io.StringIO()
        with patch.object(builder, "LINUX", linux), redirect_stdout(output):
            handle = builder.CompileProgress()
            for line in lines:
                handle(line)
        return output.getvalue().splitlines()

    def test_windows_standalone_and_retry(self):
        self.assertEqual(self.replay(
            "3 files, 4 jobs, -D_CRT_SECURE_NO_WARNINGS",
            "  code_030.c         24 MB       0s  (0s)",
            "not compiled yet: one.cpp (2 MB, 8s), tried again alone at the end:",
            "  vk_version.cpp      0 MB       1s  (2s)",
            "  one.cpp             2 MB       3s  (11s, alone)",
        ), ["@@files 1 3", "@@progress 0.5000", "@@files 2 3", "@@progress 0.7000",
            "@@files 3 3", "@@progress 0.9000"])

    def test_timed_build_counts_cache_hits_and_retries_once(self):
        self.assertEqual(self.replay(
            "@@plan 1 2", "@@eta 12", "2 files, 2 jobs, -O1",
            "  cached.c  0 MB  0s  (0s)", "@@file cached.c 0.0 cached",
            "@@file other.c 2.0 failed", "  other.c  1 MB  4s  (6s, alone)",
            "@@file other.c 4.0 again",
        ), ["@@eta 12", "@@files 1 2", "@@progress 0.6000", "@@files 2 2", "@@progress 0.9000"])

    def test_linux_counter_and_partial_failure(self):
        self.assertEqual(self.replay(
            "2 files, 1 jobs, -O1", "  one.c  1 MB  2s  (2s)",
            "FAILED two.c (1 MB, 2s, alone too):", "compiled in 6s, 1 failed", linux=True,
        ), ["@@files 1 2", "@@progress 0.6000"])

    def test_empty_plan(self):
        self.assertEqual(self.replay("0 files, 2 jobs, -O1", "compiled in 0s, 0 failed"), [])
