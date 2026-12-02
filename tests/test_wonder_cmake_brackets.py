"""CMake in a bracketed folder must identify Clang and emit MinGW archives.

Set WONDER_TEST_CMAKE, WONDER_TEST_CMAKE_ZIP, WONDER_TEST_NINJA and WONDER_TEST_CLANG
for the real Windows integration test.
"""
import importlib.util
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('wonder_online', Path(__file__).resolve().parents[1] / 'nx2/wonder_online.py')
online = importlib.util.module_from_spec(spec)
spec.loader.exec_module(online)

@unittest.skipUnless(all(os.environ.get(k) for k in ('WONDER_TEST_CMAKE', 'WONDER_TEST_CMAKE_ZIP', 'WONDER_TEST_NINJA', 'WONDER_TEST_CLANG')), 'real tool paths not supplied')
class BracketTests(unittest.TestCase):
    def test_cmake_recovers_unknown_compilers(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / '[Recomps] – test'
            root.mkdir()
            source, build = root / 'source', root / 'build'
            source.mkdir()
            (source / 'CMakeLists.txt').write_text('cmake_minimum_required(VERSION 3.20)\nproject(probe C CXX)\nadd_library(probe STATIC probe.c)\n')
            (source / 'probe.c').write_text('int probe(void) { return 1; }\n')
            original = Path(os.environ['WONDER_TEST_CMAKE'])
            cmake_root = root / 'cmake'
            shutil.copytree(original.parent.parent, cmake_root)
            cmake = cmake_root / 'bin/cmake.exe'
            compiler = Path(os.environ['WONDER_TEST_CLANG'])
            toolchain = root / 'toolchain.cmake'
            toolchain.write_text('set(CMAKE_SYSTEM_NAME Windows)\n' +
                'set(CMAKE_C_COMPILER ' + online.cmake_literal(compiler.as_posix()) + ')\n' +
                'set(CMAKE_CXX_COMPILER ' + online.cmake_literal(compiler.with_name('clang++.exe').as_posix()) + ')\n' +
                'set(CMAKE_C_COMPILER_TARGET x86_64-w64-mingw32)\n' +
                'set(CMAKE_CXX_COMPILER_TARGET x86_64-w64-mingw32)\n', encoding='utf-8')
            env = dict(os.environ)
            env['PATH'] = str(compiler.parent) + os.pathsep + env.get('PATH', '')
            args = [str(cmake), '-S', str(source), '-B', str(build), '-G', 'Ninja',
                    '-DCMAKE_TOOLCHAIN_FILE=' + str(toolchain), '-DCMAKE_MAKE_PROGRAM=' + os.environ['WONDER_TEST_NINJA']]
            result = subprocess.run(args, env=env, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr.decode(errors='replace'))
            self.assertFalse(online.compiler_ids_known(build), 'expected to reproduce the broken CMake glob')
            online.prepare_cmake_glob_fix(cmake, os.environ['WONDER_TEST_CMAKE_ZIP'])
            result = subprocess.run(args[:1] + online.cmake_source_args(build, source, True) + args[1:], env=env, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr.decode(errors='replace'))
            self.assertTrue(online.compiler_ids_known(build))
            result = subprocess.run([str(cmake), '--build', str(build)], env=env, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr.decode(errors='replace'))
            self.assertTrue((build / 'libprobe.a').is_file())
            self.assertEqual(online.cmake_source_args(build, source, True), [])
            online.prepare_cmake_glob_fix(cmake, os.environ['WONDER_TEST_CMAKE_ZIP'])

if __name__ == '__main__':
    unittest.main()
