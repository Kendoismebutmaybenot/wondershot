"""Builder opt-in and offline SDK cache checks, without game or NVIDIA files."""
import importlib.util
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("make_wonder", ROOT / "nx2/make_wonder.py")
wonder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wonder)
sys.path.insert(0, str(ROOT / "scripts"))
import fetch


class BuilderDlss(unittest.TestCase):
    def test_plain_build_never_fetches_sdk(self):
        with patch.object(wonder, "ensure_tools"), patch.object(wonder, "provision_dlss") as sdk, \
                patch.object(wonder, "progress", side_effect=StopIteration):
            with self.assertRaises(StopIteration):
                wonder.build("game", "out", "work", "tools", 1)
            sdk.assert_not_called()

    def test_opt_in_requests_only_super_resolution(self):
        for linux, platform in ((False, "windows"), (True, "linux")):
            with tempfile.TemporaryDirectory() as cache, patch.dict(os.environ, LOCALAPPDATA=cache, XDG_CACHE_HOME=cache), \
                    patch.object(wonder, "LINUX", linux), patch.object(fetch.DLSS, "download") as download:
                folder = wonder.provision_dlss(str(ROOT))
                self.assertTrue(Path(folder).is_relative_to(cache))
                files, destination = download.call_args.args
                self.assertEqual(destination, folder)
                names = {path for _, _, path in files}
                self.assertIn("LICENSE.txt", names)
                self.assertIn("include/nvsdk_ngx_vk.h", names)
                self.assertEqual({name for name in names if name.startswith("runtime/")},
                                 {"runtime/" + fetch.DLSS.runtime_name(platform)})


if __name__ == "__main__":
    unittest.main()
