"""In-place Builder updates preserve the launch path and recover from copy failures."""
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location('builder_update', Path(__file__).resolve().parents[1] / 'nx2/builder_update.py')
updater = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(updater)

OLD, NEW = 'v0.1.1-alpha.33', 'v0.1.1-alpha.34'


class BuilderReplaceTests(unittest.TestCase):
    def setUp(self):
        # The installer resolves its paths. Windows TEMP can use an 8.3 alias;
        # use the same canonical paths for expected results and cleanup markers.
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.source = self.base / 'WondershotBuilder-updates' / 'download'
        self.target = self.base / 'My Builder'
        for app, tag in ((self.source, NEW), (self.target, OLD)):
            for name in ('WondershotBuilder.exe', 'WondershotBuilder.dll', 'WondershotBuilder.runtimeconfig.json',
                         'tools/python/python.exe', 'tools/nx2/make_wonder.py', 'tools/nx2/builder_update.py'):
                file = app / name
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text(tag + ':' + name, encoding='utf-8')
            (app / 'builder_version.txt').write_text(tag, encoding='utf-8')
            (app / 'tools/version.txt').write_text(tag, encoding='utf-8')
        for name in ('logs/build.log', 'tools/llvm-mingw/cache', 'build-workspace/dump/keep', 'settings.json'):
            file = self.target / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text('keep me', encoding='utf-8')

    def contents(self):
        return {file.relative_to(self.target).as_posix(): file.read_bytes()
                for file in self.target.rglob('*') if file.is_file()}

    def test_update_replaces_original_and_preserves_user_files(self):
        before = self.contents()
        exe = updater.replace_files(self.source, self.target)
        self.assertEqual(exe, self.target / 'WondershotBuilder.exe')
        self.assertEqual(updater.wonder.builder_release(str(self.target)), NEW)
        for file in self.source.rglob('*'):
            if file.is_file():
                self.assertEqual((self.target / file.relative_to(self.source)).read_bytes(), file.read_bytes())
        for name, data in before.items():
            if not (self.source / name).exists():
                self.assertEqual((self.target / name).read_bytes(), data)
        self.assertEqual(list(self.target.glob('.builder-update-*')), [])

    def manifests(self):
        (self.source / 'tools/version.txt').write_bytes((NEW + '\n').encode('ascii'))
        updater.manifest.generate(self.source, NEW)
        # Generate ownership only from the original package, not the test user's data.
        for name in ('logs/build.log', 'tools/llvm-mingw/cache', 'build-workspace/dump/keep', 'settings.json'):
            (self.target / name).unlink()
        updater.manifest.generate(self.target, OLD)
        (self.target / 'settings.json').write_bytes(b'keep me')

    def test_normalize_exact_legacy_game_update_stamp_to_manifest_bytes(self):
        self.manifests()
        (self.target / 'tools/version.txt').write_bytes((NEW + '\r\n').encode('ascii'))
        updater.replace_files(self.source, self.target)
        self.assertEqual((self.target / 'tools/version.txt').read_bytes(), (NEW + '\n').encode('ascii'))
        self.assertEqual((self.target / 'settings.json').read_bytes(), b'keep me')

    def test_modified_version_or_other_file_still_aborts_without_side_effects(self):
        self.manifests()
        for path, value in [('tools/version.txt', OLD + '\r\n'), ('tools/version.txt', NEW + '\r\nextra'),
                            ('tools/nx2/make_wonder.py', NEW + '\r\n')]:
            with self.subTest(path=path, value=value):
                f = self.target / path
                original = f.read_bytes()
                f.write_bytes(value.encode('ascii'))
                before = self.contents()
                with self.assertRaisesRegex(ValueError, 'modified or unowned'):
                    updater.replace_files(self.source, self.target)
                self.assertEqual(before, self.contents())
                f.write_bytes(original)

    def test_mid_update_failure_restores_original_files_and_version(self):
        before = self.contents()
        replace = os.replace
        count = 0

        def fail_once(source, dest):
            nonlocal count
            count += 1
            if count == 4:
                raise PermissionError('fixture: locked destination')
            return replace(source, dest)

        with patch.object(updater.os, 'replace', side_effect=fail_once), self.assertRaises(PermissionError):
            updater.replace_files(self.source, self.target)
        self.assertEqual(self.contents(), before)
        self.assertEqual(list(self.target.glob('.builder-update-*')), [])

    def test_incomplete_download_does_not_change_install(self):
        before = self.contents()
        (self.source / 'WondershotBuilder.dll').unlink()
        with self.assertRaisesRegex(ValueError, 'incomplete'):
            updater.replace_files(self.source, self.target)
        self.assertEqual(self.contents(), before)

    def test_identical_locked_dll_is_skipped_and_progress_finishes(self):
        rel = 'D3DCompiler_47_cor3.dll'
        for folder in (self.target, self.source):
            (folder / rel).write_bytes(b'identical runtime')
        progress = []
        with (self.target / rel).open('rb'):
            updater.replace_files(self.source, self.target, progress.append)
        self.assertEqual(progress, sorted(set(progress)))
        self.assertEqual((progress[0], progress[-1]), (0, 100))

    def test_downgrade_and_overlapping_folders_are_rejected(self):
        before = self.contents()
        (self.target / 'builder_version.txt').write_text('v0.1.1-alpha.35', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'newer'):
            updater.replace_files(self.source, self.target)
        for target in (self.source, self.source / 'nested'):
            with self.subTest(target=target), self.assertRaisesRegex(ValueError, 'separate'):
                updater.replace_files(self.source, target)
        self.assertEqual((self.target / 'WondershotBuilder.exe').read_bytes(), before['WondershotBuilder.exe'])

    def test_prunes_old_stock_downloads_and_protects_other_folders(self):
        import shutil
        def fixture(tag, suffix):
            item = self.source.parent / f'{tag}-{suffix}'
            shutil.copytree(self.source, item)
            for file in ('builder_version.txt', 'tools/version.txt'):
                (item / file).write_text(tag, encoding='utf-8')
            os.utime(item, (10, 10))
            return item

        stale = fixture(OLD, 'abcdef01')
        done = fixture(OLD, 'abcdef02')
        (done / 'builder_update_target.txt').write_text(str(self.target), encoding='utf-8')
        active = fixture(OLD, 'abcdef03')
        personal = fixture(OLD, 'abcdef04')
        (personal / 'settings.json').write_text('keep these settings')
        foreign = fixture(OLD, 'abcdef05')
        (foreign / 'builder_update_target.txt').write_text(str(self.base / 'Other Builder'), encoding='utf-8')
        waiting = fixture(OLD, 'abcdef06')
        os.utime(waiting, (950, 950))
        newer = fixture('v0.1.1-alpha.35', 'abcdef07')
        updater.prune_old_downloads(self.source, self.target, lambda f: f == active, now=1000)
        self.assertFalse(stale.exists() or done.exists())
        self.assertTrue(all(f.exists() for f in (self.target, self.source, active, personal, foreign, waiting, newer)))

    def test_prunes_failed_updates_and_ones_holding_python_bytecode(self):
        import shutil
        def fixture(tag, suffix, *extra):
            item = self.source.parent / f'{tag}-{suffix}'
            shutil.copytree(self.source, item)
            for file in ('builder_version.txt', 'tools/version.txt'):
                (item / file).write_text(tag, encoding='utf-8')
            (item / 'tools/host').mkdir()
            (item / 'tools/host/only_in_this_release.c').write_text('gone from later releases')
            updater.manifest.generate(item, tag)
            for name in extra:
                (item / name).parent.mkdir(parents=True, exist_ok=True)
                (item / name).write_text('later', encoding='utf-8')
            os.utime(item, (10, 10))
            return item

        cache = 'tools/python/Lib/__pycache__/argparse.cpython-314.pyc'
        bytecode = fixture(OLD, 'abcdef01', cache)
        (bytecode / 'builder_update_target.txt').write_text(str(self.target), encoding='utf-8')
        failed = fixture(OLD, 'abcdef02', 'builder-update.log')
        retried = fixture(NEW, 'abcdef03', 'builder-update.log')
        kept = [fixture(OLD, 'abcdef04', cache, 'tools/python/Lib/mine.py'), fixture(OLD, 'abcdef05', 'notes.pyc'),
                fixture(OLD, 'abcdef06', 'tools/host/only_in_this_release.c')]
        (kept[2] / 'tools/host/only_in_this_release.c').write_text('edited by hand')
        folder = fixture(OLD, 'abcdef07')
        (folder / 'My files').mkdir()
        os.utime(folder, (10, 10))
        updater.prune_old_downloads(self.source, self.target, now=1000)
        self.assertEqual([f.name for f in (bytecode, failed, retried) if f.exists()], [])
        self.assertTrue(all(f.exists() for f in (*kept, folder, self.source, self.target)))

    def test_an_update_clears_leftovers_after_restarting_the_builder(self):
        calls = []

        class Started:
            def __init__(self, args, **kwargs):
                calls.append(args[1])
                self.stdin = open(os.devnull, 'w')
            def __enter__(self):
                return self
            def __exit__(self, *error):
                return False

        def prune(source, target, in_use):
            calls.append((source, target, in_use(self.source / 'x'), in_use(self.source.parent / 'idle')))
            raise OSError('a leftover is locked')

        script = self.source / 'tools/nx2/builder_update.py'
        with (patch.object(updater, '__file__', str(script)), patch.object(updater, 'wait_for_exit'),
              patch.object(updater.subprocess, 'Popen', Started), patch.object(updater, 'prune_old_downloads', prune),
              patch.object(updater, '_builder_processes', return_value=[self.source / 'x/tools/python/python.exe']),
              patch.object(sys, 'argv', ['builder_update.py', '--target', str(self.target), '--wait-pid', '1'])):
            self.assertEqual(updater.main(), 0)
        self.assertEqual(calls, ['--update-progress', '--cleanup-builder-update', (self.source, self.target, True, False)])
        self.assertFalse((self.source / 'builder-update.log').exists())

    @unittest.skipUnless(os.name == 'nt', 'Windows process handles')
    def test_waits_for_specific_process_to_exit(self):
        with subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(0.2)']) as child:
            updater.wait_for_exit(child.pid)
            self.assertIsNotNone(child.poll())
        with self.assertRaises(ValueError):
            updater.wait_for_exit(os.getpid())


if __name__ == '__main__':
    unittest.main(verbosity=2)
