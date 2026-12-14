import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import launcher as app

class LauncherTests(unittest.TestCase):
    def test_catalog_cache_round_trip_and_roots(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(app, 'CONFIG', Path(tmp)):
            self.assertIsNone(app.load_catalog())
            data = dict(tools=[], packages={}, warnings=[], created='test')
            app.save_catalog(data, ['/opt/radio'])
            self.assertEqual(app.load_catalog(['/opt/radio']), data)
            self.assertIsNone(app.load_catalog(['/opt/different']))

    def test_invalid_catalog_triggers_fresh_scan(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(app, 'CONFIG', Path(tmp)):
            path = Path(tmp)/'catalog.json'
            for invalid in ('{bad', '[]', '{"version": 999}',
                            '{"version": 1, "roots": [], "inventory": {"tools": [{}], "packages": {}, "warnings": []}}'):
                path.write_text(invalid)
                self.assertIsNone(app.load_catalog())

    def test_desktop_codes_and_literal_percent(self):
        self.assertEqual(app.desktop_argv('tool --title %c %i %U --percent=50%%', 'A B', 'radio', '/x'),
                         ['tool','--title','A B','--icon','radio','--percent=50%'])
        with self.assertRaises(ValueError):
            app.desktop_argv('tool --file=%f', '', '', '')

    def test_arguments_are_never_shell_programs(self):
        t = {'argv':['/usr/bin/cgps']}
        args = app.launch_argv(t, '"a b" ; touch /tmp/should-not-exist', False)
        self.assertEqual(args, ['/usr/bin/cgps','a b',';','touch','/tmp/should-not-exist'])
        cmd = app.launch_argv(t, '"a b"', True, lambda name:'/bin/xterm' if name=='xterm' else None)
        self.assertEqual(cmd[-2:], ['/usr/bin/cgps','a b'])
        with self.assertRaises(ValueError):
            app.launch_argv(t, '', True, lambda name:None)
        with self.assertRaises(ValueError):
            app.launch_argv({'argv':['sudo','cgps']}, '', False)

    def test_local_compiled_python_and_scan_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            binary = root/'radio'
            binary.write_bytes(b'fake binary')
            binary.chmod(0o755)
            script = root/'client.py'
            script.write_text('print(1)')
            (root/'notes.txt').write_text('notes')
            warnings = []
            with patch.object(app, 'executable', side_effect=lambda p:p.name=='radio'):
                found = set(app.scan_paths([root], warnings))
                self.assertEqual(found, {binary, script})
                list(app.scan_paths([root], warnings, limit=1))
                self.assertTrue(warnings)

    def test_preferences_round_trip_and_bad_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)/'state.json'
            app.save_json(p, {'favorites':['/usr/bin/cgps']})
            self.assertEqual(app.read_json(p, {}), {'favorites':['/usr/bin/cgps']})
            p.write_text('{bad')
            self.assertEqual(app.read_json(p, {}), {})

    def test_inventory_does_not_treat_manual_as_image_origin(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)/'cgps'
            p.write_text('fake')
            p.chmod(0o755)
            packages = {'gpsd-clients':{'description':'GPS tools'}}
            with patch.object(app, 'package_data', return_value=(packages,set(),{str(p):'gpsd-clients'})), \
                 patch.dict(os.environ, {'PATH':tmp,'XDG_DATA_DIRS':tmp,'XDG_DATA_HOME':tmp}), \
                 patch.object(app, 'scan_paths', return_value=iter([p])), \
                 patch.object(app, 'CONFIG', Path(tmp)/'config'):
                result = app.inventory()
                tool = next(t for t in result['tools'] if t['id']==str(p))
                self.assertEqual(tool['category'], 'GPS / GNSS')
                self.assertTrue(tool['terminal'])
                self.assertEqual(tool['apt_state'], 'manual')
                self.assertIn('Unknown', tool['provenance'])

if __name__ == '__main__':
    unittest.main()
