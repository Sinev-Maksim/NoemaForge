"""Offline environment allowlist regressions; no Win32 calls or provider access."""
import importlib.util
from pathlib import Path, PureWindowsPath
import unittest

spec = importlib.util.spec_from_file_location('nw_ac_probe',
    Path(__file__).resolve().parents[1] / 'tools' / 'nw_windows_appcontainer_probe.py')
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


class EnvironmentTests(unittest.TestCase):
    def setUp(self):
        self.system = PureWindowsPath(r'C:\Windows\System32')
        self.allowed = PureWindowsPath(r'C:\scratch\allowed')
        self.host = {'LOCALAPPDATA': r'C:\Users\Synthetic\AppData\Local',
                     'APPDATA': r'C:\Users\Synthetic\AppData\Roaming',
                     'USERPROFILE': r'C:\Users\Synthetic',
                     'ANTHROPIC_API_KEY': 'synthetic', 'OPENAI_API_KEY': 'synthetic',
                     'HTTP_PROXY': 'synthetic', 'PATH': 'unsafe'}

    def test_explicit_allowlist(self):
        env = probe.build_child_env(self.system, self.allowed, self.host)
        self.assertEqual(set(env), {'SystemRoot', 'WINDIR', 'SystemDrive', 'PATH',
                                    'TEMP', 'TMP', 'LOCALAPPDATA', 'APPDATA', 'USERPROFILE'})
        self.assertEqual(env['LOCALAPPDATA'], self.host['LOCALAPPDATA'])
        self.assertEqual(env['PATH'], str(self.system))
        self.assertEqual(env['SystemDrive'], 'C:')
        self.assertEqual(env['TEMP'], str(self.allowed))

    def test_invalid_profile_paths_fail_closed(self):
        for key in ('LOCALAPPDATA', 'APPDATA', 'USERPROFILE'):
            for bad in (None, '', 'relative', 'C:relative', 'C:\\bad\0path'):
                with self.subTest(key=key, bad=bad):
                    host = dict(self.host)
                    host[key] = bad
                    with self.assertRaisesRegex(probe.ProbeError,
                            'REQUIRED_WINDOWS_ENV_MISSING_OR_INVALID_' + key):
                        probe.build_child_env(self.system, self.allowed, host)


if __name__ == '__main__':
    unittest.main()
