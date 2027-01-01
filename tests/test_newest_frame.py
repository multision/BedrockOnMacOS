"""Newest-frame presentation is on only for the launches it is made for (native/metal_newest_frame.m)."""
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
HARNESS = '''#import <Foundation/Foundation.h>
#import <QuartzCore/QuartzCore.h>
#include <stdio.h>
BOOL bom_newest_frame_enabled(void);
BOOL bom_is_wine_layer(CAMetalLayer *layer) { (void)layer; return NO; }
int main(void) { puts(bom_newest_frame_enabled() ? "on" : "off"); return 0; }
'''
LAUNCH = {'BOM_GRAPHICS_BACKEND': 'fex-d3dmetal', 'BOM_METAL_VSYNC': '0', 'BOM_METAL_MAX_FPS': '0'}


@unittest.skipUnless(sys.platform == 'darwin', 'needs the Metal SDK')
class NewestFrameTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temporary = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temporary.cleanup)
        cls.folder = Path(temporary.name)
        source, cls.plain = cls.folder / 'harness.m', cls.folder / 'harness'
        source.write_text(HARNESS)
        subprocess.run(['xcrun', 'clang', '-fobjc-arc', '-mmacosx-version-min=14.0', '-Wall', '-Wextra', '-Werror', source,
                        ROOT / 'native/metal_newest_frame.m', '-framework', 'Foundation', '-framework', 'QuartzCore',
                        '-framework', 'Metal', '-o', cls.plain], check=True)
        cls.binary = cls.inside('Blockintosh', 'dev.bedrockonmacos.launcher')

    @classmethod
    def inside(cls, name, identifier):
        """The harness where the helper is in an app with this ID."""
        contents = cls.folder / (name + '.app') / 'Contents'
        binary = contents / 'Resources/backend/artifacts/harness'
        binary.parent.mkdir(parents=True)
        shutil.copy2(cls.plain, binary)
        if identifier is not None:
            (contents / 'Info.plist').write_bytes(plistlib.dumps({'CFBundleIdentifier': identifier}))
        return binary

    def state(self, binary=None, **changes):
        env = {key: value for key, value in os.environ.items() if not key.startswith('BOM_')}
        env.update(LAUNCH, **changes)
        return subprocess.run([binary or self.binary], env={k: v for k, v in env.items() if v is not None}, check=True,
                              capture_output=True, text=True).stdout.strip()

    def test_on_for_d3dmetal_without_vsync_or_limit(self):
        self.assertEqual(self.state(), 'on')
        self.assertEqual(self.state(BOM_GRAPHICS_BACKEND='d3dmetal'), 'on')

    def test_off_with_vsync_a_limit_or_no_saved_choice(self):
        self.assertEqual(self.state(BOM_METAL_VSYNC='1'), 'off')
        self.assertEqual(self.state(BOM_METAL_MAX_FPS='144'), 'off')
        self.assertEqual(self.state(BOM_METAL_VSYNC=None, BOM_METAL_MAX_FPS=None), 'off')

    def test_off_on_other_renderers_and_when_the_helper_scales_or_sharpens(self):
        for backend in ('mullion', 'fex-mullion', 'vkd3d', None):
            self.assertEqual(self.state(BOM_GRAPHICS_BACKEND=backend), 'off')
        self.assertEqual(self.state(BOM_METALFX_SPATIAL_FACTOR='1.5'), 'off')
        self.assertEqual(self.state(BOM_METALFX_SHARPEN_ONLY='1'), 'off')

    def test_on_only_inside_blockintosh(self):
        for name, identifier, expected in (
                ('Development', 'dev.bedrockonmacos.launcher.development', 'on'), ('Debug', 'dev.bedrockonmacos.launcher.debug', 'on'),
                ('Other', 'com.example.launcher', 'off'), ('Lookalike', 'dev.bedrockonmacos.launcherother', 'off'),
                ('Number', 7, 'off'), ('No plist', None, 'off')):
            with self.subTest(name):
                self.assertEqual(self.state(self.inside(name, identifier)), expected)
        self.assertEqual(self.state(self.plain), 'off')

    def test_the_environment_cannot_stand_in_for_the_app(self):
        other = self.inside('Claims', 'com.example.launcher')
        self.assertEqual(self.state(other, __CFBundleIdentifier='dev.bedrockonmacos.launcher', BOM_METAL_NEWEST_FRAME='1'), 'off')

    def test_can_be_turned_off(self):
        self.assertEqual(self.state(BOM_METAL_NEWEST_FRAME='0'), 'off')


if __name__ == '__main__':
    unittest.main()
