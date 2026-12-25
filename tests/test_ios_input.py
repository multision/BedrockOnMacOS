"""The iOS edition's input, window resize and quit modules (native/ios_runtime) against stand-ins for the game."""
from pathlib import Path
import platform
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import ios_native_poc as native


@unittest.skipUnless(sys.platform == 'darwin' and platform.machine() == 'arm64', 'Mac Catalyst on Apple silicon')
class IOSInputTests(unittest.TestCase):
    def test_keys_options_scrolling_and_self_checks(self):
        self.run_probe('ios_input_probe.mm')

    def test_the_size_setters_are_found_in_each_versions_code(self):
        self.run_probe('ios_engine_resize_probe.mm')

    def test_a_stuck_quit_ends_only_after_the_game_saved(self):
        self.run_probe('ios_stuck_quit_probe.mm')

    def run_probe(self, source):
        try:
            sdk = native.xcrun('--sdk', 'macosx', '--show-sdk-path')
        except (OSError, subprocess.CalledProcessError):
            self.skipTest('no macOS SDK')
        frameworks = sdk + native.IOS_SUPPORT + '/System/Library/Frameworks'
        if not Path(frameworks, 'UIKit.framework').is_dir():
            self.skipTest('no Mac Catalyst SDK')
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / 'PearRuntime.h').write_text(
                '#import <Foundation/Foundation.h>\nextern "C" void PearLog(NSString *format, ...);\n')
            probe = Path(folder) / 'probe'
            built = subprocess.run(
                ['xcrun', 'clang++', '-target', native.CATALYST_TARGET, '-isysroot', sdk, '-iframework', frameworks,
                 '-I', folder, '-std=c++17', '-fobjc-arc', '-w', '-framework', 'Foundation', '-framework', 'UIKit',
                 '-framework', 'GameController', '-framework', 'CoreGraphics', str(ROOT / 'tests' / source),
                 '-o', str(probe)], capture_output=True, text=True, env=native.tool_env())
            self.assertEqual(built.returncode, 0, built.stderr)
            ran = subprocess.run([str(probe)], capture_output=True, text=True, timeout=60)
            self.assertEqual(ran.returncode, 0, ran.stdout[-2000:] + ran.stderr[-2000:])


if __name__ == '__main__':
    unittest.main()
