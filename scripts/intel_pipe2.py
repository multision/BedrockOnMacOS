#!/usr/bin/env python3
"""Blockintosh Wine Intel on a macOS without pipe2(): let ntdll.so use its pipe() fallback.

macOS has pipe2() only since version 27. The pinned Wine Intel was built against that SDK for macOS 10.15, so ntdll.so
links pipe2 weakly, and where it is missing server_pipe() calls address 0: Wine crashes (SIGSEGV, exit 139) while it
sets up Windows. server_pipe() already has a branch to pipe() and fcntl() for kernels whose pipe2() says ENOSYS; this
makes that branch unconditional (one byte, jne to jmp). Found and first patched by Shine Leaf
(multision/blockintosh-releases#10).

sources.lock.json pins the byte and the patched code (metalsharp_blockintosh_intel.pipe2Bypass). A Wine Intel release
with the fix drops that entry, and build-intel-app.py then leaves the runtime as it is.

Run with an exported Blockintosh Intel app to check that its Wine is patched.
"""
import json
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from launcher_metalsharp import code_sha256
from launcher_paths import ROOT

BUNDLE = 'Blockintosh Wine Intel.app'


def pinned():
    return json.loads((ROOT / 'sources.lock.json').read_text())['metalsharp_blockintosh_intel'].get('pipe2Bypass')


def sign(path, *options):
    subprocess.run(['/usr/bin/codesign', '--force', '--sign', '-', *options, str(path)], check=True)


def bypass(engine, pin=None, signer=sign):
    """Patch the runtime in engine (a copy, never the installed one). True when it changed something."""
    pin = pin or pinned()
    if not pin:
        return False
    library = Path(engine) / pin['file']
    if code_sha256(library) == pin['codeSHA256']:
        return False
    data = bytearray(library.read_bytes())
    if data[pin['offset']] != 0x75:
        raise RuntimeError(f"{library} has no jne at {pin['offset']:#x}: pin pipe2Bypass for this Wine Intel release.")
    data[pin['offset']] = 0xeb
    library.write_bytes(data)
    if code_sha256(library) != pin['codeSHA256']:
        raise RuntimeError(f'{library} is not the pinned Wine Intel: pin pipe2Bypass for this release.')
    # The byte is under Wine's Developer ID signature, and ntdll.so under its app's seal. sign_release_app.py replaces
    # these two ad-hoc signatures in a release; everything else in Wine keeps its own.
    signer(library, '--identifier', 'ntdll')
    bundle = next((parent for parent in library.resolve().parents if parent.name == BUNDLE), None)
    if bundle:
        signer(bundle, '--preserve-metadata=entitlements,identifier')
    return True


def main():
    pin = pinned()
    if len(sys.argv) != 2:
        raise SystemExit('usage: intel_pipe2.py "Blockintosh Intel.app"')
    if not pin:
        return
    engine = Path(sys.argv[1]) / 'Contents/Resources/backend/runtime/wine'
    if code_sha256(engine / pin['file']) != pin['codeSHA256']:
        raise SystemExit('Its Wine still calls pipe2(), which crashes before macOS 27. Move the app away and build it again.')
    print('    [OK] Wine Intel uses its pipe() fallback')


if __name__ == '__main__':
    main()
