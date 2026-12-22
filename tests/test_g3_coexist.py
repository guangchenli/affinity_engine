"""M5 G3 naming/link coexistence regression.

The G3 plan requires a *link-level* coexistence check, not just an ``nm`` scan:
build a second static library whose global-scope entities share the names
``Engine`` / ``search`` / ``read_file`` with the AffinityEngine SDK, compile one
consumer twice with the two headers in opposite include orders, link
``AffinityEngine::affinity_engine`` and ``libother.a`` together and drive both
libraries.  The consumer is built from the *installed* SDK via
``find_package(AffinityEngine)`` (the install-consumer test of the audit report
§6); the project lives in ``tests/g3_coexist/``.

This needs a configured build + a CMake install, so it is opt-in:

    AE_G3_COEXIST=1 python3 -m unittest tests.test_g3_coexist -v

Set ``AE_BUILD_DIR`` to point at an already configured build (default
``<repo>/build``); the test installs ``--component sdk`` from it and, when the
audit driver is also built, re-checks that ``ae-audit`` links no
``affinity_engine`` symbols (audit §2/§6).
"""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
PROJECT = Path(__file__).resolve().parent / 'g3_coexist'
ENABLED = os.environ.get('AE_G3_COEXIST') == '1'


def _tool(name):
    return shutil.which(name)


@unittest.skipUnless(ENABLED, 'set AE_G3_COEXIST=1 to run the naming/link coexistence check')
class NamingLinkCoexistTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.build = Path(os.environ.get('AE_BUILD_DIR', REPO / 'build'))
        cls.cmake = _tool('cmake')
        cls.cxx = _tool('c++') or _tool('g++') or _tool('clang++')
        cls.nm = _tool('nm')
        if not (cls.cmake and cls.cxx):
            raise unittest.SkipTest('cmake and a C++ compiler are required')
        if not (cls.build / 'CMakeCache.txt').exists():
            raise unittest.SkipTest(f'no configured build at {cls.build}; build first')

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='ae-g3-coexist-'))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, *cmd, cwd=None):
        env = dict(os.environ, AFFINITY_ENGINE_CPUS='1')
        proc = subprocess.run([str(x) for x in cmd], cwd=cwd or REPO, env=env,
                              capture_output=True, text=True, timeout=1800)
        return proc

    def test_two_libraries_coexist_in_both_include_orders(self):
        sdk = self.tmp / 'sdk'
        install = self._run(self.cmake, '--install', self.build,
                            '--prefix', sdk, '--component', 'sdk')
        self.assertEqual(install.returncode, 0, install.stderr[-800:])

        project = self.tmp / 'project'
        shutil.copytree(PROJECT, project)
        configure = self._run(self.cmake, '-S', project, '-B', project / 'build',
                              f'-DCMAKE_PREFIX_PATH={sdk}',
                              f'-DCMAKE_CXX_COMPILER={self.cxx}',
                              '-DCMAKE_BUILD_TYPE=Release')
        self.assertEqual(configure.returncode, 0, configure.stderr[-800:])
        build = self._run(self.cmake, '--build', project / 'build', '-j1')
        self.assertEqual(build.returncode, 0, build.stderr[-800:])

        run = self._run(project / 'build' / 'coexist')
        self.assertEqual(run.returncode, 0,
                         f'coexistence failed: {run.stdout}\n{run.stderr}')
        self.assertIn('coexistence failures: order-a=0 order-b=0', run.stdout)

    def test_audit_driver_links_no_engine_symbols(self):
        ae_audit = self.build / 'audit' / 'ae-audit'
        if not (self.nm and ae_audit.exists()):
            self.skipTest(f'no nm or {ae_audit}; build the audit component first')
        proc = self._run(self.nm, '-C', ae_audit)
        leaked = [line for line in proc.stdout.splitlines() if 'affinity_engine' in line]
        self.assertEqual(leaked, [], f'ae-audit links affinity_engine symbols: {leaked[:5]}')


if __name__ == '__main__':
    unittest.main()
