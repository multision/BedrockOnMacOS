"""Blood app packaging resolves Xcode inputs before producing any output."""
import importlib.util
import os
from pathlib import Path
import tempfile
import types
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location('build_blood_app', ROOT / 'scripts/build-blood-app.py')
build = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(build)


class BloodAppTests(unittest.TestCase):
    def test_default_sdk_uses_the_selected_macos_sdk(self):
        self.assertEqual(build.argument_parser().parse_args([]).sdk, 'macosx')

    def test_sdk_is_resolved_without_a_stale_sdkroot(self):
        result = types.SimpleNamespace(stdout='/Xcode/MacOSX27.0.sdk\n')
        with patch.dict(os.environ, {'SDKROOT': '/stale/sdk'}), patch.object(build.subprocess, 'run', return_value=result) as run:
            self.assertEqual(build.resolve_sdk('macosx'), '/Xcode/MacOSX27.0.sdk')
        self.assertNotIn('SDKROOT', run.call_args.kwargs['env'])
        self.assertEqual(run.call_args.args[0], ['/usr/bin/xcrun', '--sdk', 'macosx', '--show-sdk-path'])

    def test_sdk_resolution_failure_happens_before_the_app_is_copied(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            base_app = root / 'Base.app'
            base_app.mkdir()
            backend = root / 'blockintosh-backend'
            backend.write_bytes(b'blood backend')
            output = root / 'Blockintosh.app'
            with patch.object(build, 'resolve_sdk', side_effect=RuntimeError('SDK unavailable')), \
                    patch.object(build, 'run') as run:
                with self.assertRaisesRegex(RuntimeError, 'SDK unavailable'):
                    build.main(['--base-app', str(base_app), '--backend', str(backend), '--output', str(output)])
            run.assert_not_called()
            self.assertFalse(output.exists())

    def test_incomplete_or_mismatched_app_is_not_reported_as_complete(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = root / 'Blockintosh.app'
            bundled = output / 'Contents/Resources/backend/bin/blockintosh-backend'
            bundled.parent.mkdir(parents=True)
            bundled.write_bytes(b'blood backend')
            bundled.chmod(0o755)
            backend = root / 'blockintosh-backend'
            backend.write_bytes(b'blood backend')

            self.assertFalse(build.app_is_complete(output, backend))
            build.write_completion_record(output, backend, '/Xcode/MacOSX27.0.sdk')
            self.assertTrue(build.app_is_complete(output, backend))

            bundled.write_bytes(b'wrong backend')
            self.assertFalse(build.app_is_complete(output, backend))

    def test_check_existing_returns_incomplete_status_without_building(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            output = root / 'Blockintosh.app'
            output.mkdir()
            backend = root / 'blockintosh-backend'
            backend.write_bytes(b'blood backend')
            self.assertEqual(build.main(['--check-existing', '--output', str(output), '--backend', str(backend)]), 1)


if __name__ == '__main__':
    unittest.main()
