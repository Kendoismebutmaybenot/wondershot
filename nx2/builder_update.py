"""Finish a verified Builder update after its running process exits."""
import argparse
import contextlib
import ctypes
import filecmp
import os
import re
import stat
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import tempfile
import time
import traceback

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import make_wonder as wonder
import builder_manifest as manifest


def wait_for_exit(pid):
    if pid <= 0 or pid == os.getpid():
        raise ValueError('Invalid Builder process id.')
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.restype = ctypes.c_void_p
    kernel.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_bool, ctypes.c_uint32]
    kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = kernel.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE, no termination rights
    if not handle:
        if ctypes.get_last_error() == 87:  # The process has already exited.
            return
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        if kernel.WaitForSingleObject(handle, 120_000) != 0:
            raise TimeoutError('The Builder has not closed. Close it and retry the update.')
    finally:
        kernel.CloseHandle(handle)


def _plan(source, target, tag, old, progress):
    delta = (source / manifest.BASE).exists()
    needed = {'WondershotBuilder.exe', 'WondershotBuilder.dll', 'WondershotBuilder.runtimeconfig.json',
              'tools/nx2/make_wonder.py', 'tools/nx2/builder_update.py', *manifest.STAMPS}
    if not delta:
        needed.add('tools/python/python.exe')
    present, _ = _staged_files(source)
    present -= {'builder-update.log', 'builder_update_target.txt'}
    if (not wonder.BUILDER_TAG.fullmatch(tag) or
            wonder.installed_version(str(source / 'tools')) != tag or not needed <= present):
        raise ValueError('The downloaded Builder is incomplete.')
    if not (target / 'WondershotBuilder.exe').is_file() or wonder.newer(old, tag):
        raise ValueError('The installed Builder is missing or newer than this update.')
    checked = set()
    installed = manifest.safe(target, manifest.MANIFEST, checked)
    before, after = {}, {}
    if delta:
        before, after = manifest.patch_files(source, target, old, tag)
        files = manifest.changed(before, after)
        removes = before.keys() - after.keys()
        if not files <= present or present - after.keys() - {manifest.BASE, manifest.MANIFEST}:
            raise ValueError('Invalid patch payload.')
    else:
        if manifest.MANIFEST in present:
            after = manifest.load(source / manifest.MANIFEST, tag)
            # Older launchers start the bundled Python without -B. Its startup
            # imports can create bytecode before this script gains control.
            present -= {p for p in present - after.keys() if p.startswith('tools/python/')
                        and '/__pycache__/' in p and p.endswith('.pyc')}
            if after.keys() != present - {manifest.MANIFEST}:
                raise ValueError('Builder files do not match the manifest.')
        if installed.exists():
            before = manifest.load(installed, old)
        files = present - {manifest.MANIFEST}
        removes = before.keys() - files if after else set()

    changes = []
    last = -1
    paths = sorted(files | removes)
    for index, name in enumerate(paths):
        percent = 70 * index // len(paths)
        if percent != last:
            progress(percent)
            last = percent
        if not manifest.owned(name):
            raise ValueError('Not a Builder file: ' + name)
        dest = manifest.safe(target, name, checked)
        if dest.is_dir():
            raise ValueError('Invalid Builder destination: ' + name)
        exists = dest.exists()
        if name in removes:
            if not exists:
                continue
            if manifest.fingerprint(dest) != before[name]:
                if delta:
                    raise ValueError('Removed package file was modified: ' + name)
                continue  # Keep local edits to obsolete files.
        else:
            if after and manifest.fingerprint(source / name) != after[name]:
                raise ValueError('Wrong file in Builder update: ' + name)
            if exists:
                if after:
                    actual = manifest.fingerprint(dest)
                    if actual == after[name]:
                        continue
                    if before and actual != before.get(name):
                        # Old Windows game-source updates wrote the target version using
                        # CRLF before the app update arrived. Only this package-owned
                        # stamp may be canonicalized, and only for this exact version.
                        stamp = tag.encode('ascii')
                        if not (name == 'tools/version.txt' and name in before and not delta
                                and actual[0] == len(stamp) + 2 and dest.read_bytes() == stamp + b'\r\n'
                                and (source / name).read_bytes() == stamp + b'\n'):
                            raise ValueError('Keeping a modified or unowned file: ' + name)
                elif filecmp.cmp(source / name, dest, shallow=False):
                    continue
        changes.append((name, exists, name in removes))
    if after:
        changes.append((manifest.MANIFEST, installed.exists(), False))
    return sorted(changes, key=lambda item: item[0] in manifest.STAMPS)


def replace_files(source, target, progress=lambda percent: None, timings=None):
    start = time.perf_counter()
    if timings is None:
        timings = {}
    source, target = Path(source).resolve(), Path(target).resolve()
    if source == target or source in target.parents or target in source.parents:
        raise ValueError('The update and installed Builder folders must be separate.')
    tag, old = wonder.builder_release(str(source)), wonder.builder_release(str(target))
    changes = _plan(source, target, tag, old, progress)
    timings['comparison'] = time.perf_counter() - start
    start = time.perf_counter()
    transaction = Path(tempfile.mkdtemp(prefix='.builder-update-', dir=target))
    changed = []
    try:
        last = -1
        for index, (rel, existed, remove) in enumerate(changes):
            percent = 70 + 30 * index // len(changes)
            if percent != last:
                progress(percent)
                last = percent
            dest = manifest.safe(target, rel, set())
            backup = transaction / 'old' / rel
            if existed:
                backup.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(dest, backup)
            elif dest.exists():
                raise ValueError('New file at update destination: ' + rel)
            if remove:
                dest.unlink()
            else:
                fresh = transaction / 'new' / rel
                fresh.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source / rel, fresh)
                dest.parent.mkdir(parents=True, exist_ok=True)
                replace_with_retry(fresh, dest)
            changed.append((rel, existed))
    except BaseException as original:
        failures = []
        for rel, existed in reversed(changed):
            try:
                if existed:
                    replace_with_retry(transaction / 'old' / rel, target / rel)
                else:
                    (target / rel).unlink()
            except OSError as error:
                failures.append(str(error))
        if failures:
            raise OSError(f'{original}\nRestore failed: {failures[0]}\nBackup: {transaction}') from original
        shutil.rmtree(transaction)
        raise
    timings['replacement'] = time.perf_counter() - start
    start = time.perf_counter()
    shutil.rmtree(transaction)
    timings['cleanup'] = time.perf_counter() - start
    progress(100)
    return target / 'WondershotBuilder.exe'


def replace_with_retry(source, target):
    for attempt in range(6):
        try:
            os.replace(source, target)
            return
        except PermissionError as error:
            if getattr(error, 'winerror', None) not in (5, 32, 33) or attempt == 5:
                raise
            time.sleep(0.2 * (attempt + 1))


def _plain(path, directory=False):
    info = path.lstat()
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    return kind(info.st_mode) and not (getattr(info, "st_file_attributes", 0)
                                      & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def _staged_files(folder):
    """List only ordinary package entries; do not walk junctions or symbolic links."""
    files, dirs = set(), set()
    stack = [folder]
    while stack:
        parent = stack.pop()
        for item in parent.iterdir():
            rel = item.relative_to(folder).as_posix()
            if _plain(item):
                files.add(rel)
            elif _plain(item, directory=True):
                dirs.add(rel)
                stack.append(item)
            else:
                raise ValueError('Unexpected entry in update download.')
    return files, dirs


def _python_cache(name):
    """Bytecode the package's own Python wrote: Builders before v0.1.4-alpha.5 start it without -B."""
    return name.startswith('tools/') and name.endswith('.pyc') and name.split('/')[-2] == '__pycache__'


def _stock(folder, version, current):
    """Whether a leftover download holds only package files. Those are its own manifest's, or without one the current release's."""
    present, dirs = _staged_files(folder)
    required = {'WondershotBuilder.exe', 'WondershotBuilder.dll', *manifest.STAMPS, 'tools/nx2/make_wonder.py'}
    if manifest.BASE not in present:   # (a patch uses the installed Builder's Python)
        required.add('tools/python/python.exe')
    known = current
    if manifest.MANIFEST in present:
        own = manifest.load(folder / manifest.MANIFEST, version)
        if any((folder / name).stat().st_size != own[name][0] for name in present & own.keys()):
            return False
        known = set(own)
    extras = {'builder_update_target.txt', 'builder-update.log', manifest.MANIFEST, manifest.BASE}
    known = known | {name for name in present if _python_cache(name)}
    parents = {parent.as_posix() for name in known for parent in PurePosixPath(name).parents}
    return required <= present <= known | extras and dirs <= parents


def prune_old_downloads(source, target, in_use=lambda folder: False, now=None):
    """Discard only idle stock packages, no newer than this update, in this Builder's staging directory."""
    root = source.parent
    expected_root = target.parent
    if expected_root.name.casefold() != 'wondershotbuilder-updates':
        expected_root /= 'WondershotBuilder-updates'
    if root != expected_root or not _plain(root, directory=True):
        return
    current = wonder.builder_release(str(source))
    if not wonder.BUILDER_TAG.fullmatch(current):
        return
    files, _ = _staged_files(source)
    now = time.time() if now is None else now
    for folder in root.iterdir():
        match = re.fullmatch(r'(.+)-[a-z0-9_]{8}', folder.name)
        if folder in (source, target) or not match:
            continue
        version = match[1]
        if not wonder.BUILDER_TAG.fullmatch(version) or wonder.newer(version, current):
            continue
        try:
            if not _plain(folder, directory=True) or in_use(folder):
                continue
            marker = folder / 'builder_update_target.txt'
            if marker.exists():
                if not _plain(marker) or Path(marker.read_text(encoding='utf-8')).resolve() != target:
                    continue
            elif now - folder.stat().st_mtime < 600:
                # A different old Builder may be between unpacking and starting its installer.
                continue
            if (_stock(folder, version, files) and wonder.builder_release(str(folder)) == version
                    and wonder.installed_version(str(folder / 'tools')) == version):
                shutil.rmtree(folder)
        except (OSError, ValueError):
            pass  # Locked, modified or unfamiliar copies are not safe to clear.


def _builder_processes(root):
    """Use Windows executable paths, not process names, to find any live staged Builder."""
    import json
    shell = Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
    result = subprocess.run([str(shell), '-NoProfile', '-NonInteractive', '-Command',
                            '[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false); '
                            '@(Get-Process -Name WondershotBuilder,python,pythonw,wonder -ErrorAction SilentlyContinue | '
                            'ForEach-Object { $_.Path } | Where-Object { $_ }) | ConvertTo-Json -Compress'],
                            creationflags=subprocess.CREATE_NO_WINDOW, capture_output=True, text=True,
                            encoding='utf-8', errors='strict', check=True, timeout=10)
    values = json.loads(result.stdout) if result.stdout.strip() else []
    return [p for s in (values if isinstance(values, list) else [values])
            if s and root in (p := Path(s).resolve()).parents]


def clear_leftovers(source, target):
    """Earlier downloads that failed or were not removed. A problem here must not turn a finished update into a failed one."""
    try:
        active = _builder_processes(source.parent)
        prune_old_downloads(source, target, lambda folder: any(folder in path.parents for path in active))
    except (OSError, ValueError, subprocess.SubprocessError):
        pass


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--target', required=True)
    parser.add_argument('--wait-pid', type=int, required=True)
    args = parser.parse_args()
    source = Path(__file__).resolve().parents[2]
    target = Path(args.target).resolve()
    plan = os.environ.pop('WONDER_UPDATE_PLAN', None)
    headless = os.environ.get('WONDERSHOT_HEADLESS') == '1'
    try:
        with (contextlib.nullcontext() if headless else
              subprocess.Popen([str(source / 'WondershotBuilder.exe'), '--update-progress'],
                               stdin=subprocess.PIPE, text=True)) as viewer:
            def report(percent):
                if viewer is None:
                    if sys.stdout:
                        print('Installing Builder %d%%' % percent, flush=True)
                    return
                try:
                    viewer.stdin.write(str(percent) + '\n')
                    viewer.stdin.flush()
                except OSError:
                    pass
            try:
                wait_for_exit(args.wait_pid)
                timings = {}
                exe = replace_files(source, target, report, timings)
            finally:
                if viewer is not None:
                    try:
                        viewer.stdin.close()
                    except OSError:
                        pass
                    viewer.stdin = None
        # The reopened Builder removes this temporary download after we exit.
        (source / 'builder_update_target.txt').write_text(str(target), encoding='utf-8')
        env = os.environ.copy()
        env['WONDER_UPDATE_TIMES'] = ' '.join(f'{key}={value:.3f}s' for key, value in timings.items())
        if plan and env.get('RECOMPLAUNCHER') != '1':
            # Only this child receives the random ticket. Normal starts never resume.
            import uuid
            ticket = uuid.uuid4().hex
            with (target / ('.resume-' + ticket)).open('x', encoding='utf-8') as stream:
                stream.write(plan)
            env['WONDER_UPDATE_TICKET'] = ticket
        subprocess.Popen([str(exe), '--cleanup-builder-update', str(source), str(os.getpid())], cwd=target, env=env)
        clear_leftovers(source, target)   # (after the restart, so nobody waits for it; the Builder removes source once this exits)
    except Exception as error:
        log = source / 'builder-update.log'
        log.write_text(traceback.format_exc(), encoding='utf-8')
        if headless:
            if sys.stderr:
                print('Builder update failed:', error, file=sys.stderr)
            return 1
        ctypes.windll.user32.MessageBoxW(None, f'The Builder update could not be completed.\n\n{error}\n\nDetails: {log}',
                                        'Wondershot Builder', 0x10)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
