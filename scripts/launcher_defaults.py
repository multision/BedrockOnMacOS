"""Settings a new player starts with, chosen for the Mac: its Apple silicon generation and its macOS.

    macOS 15 to 26   Rosetta, GPTK 3, ray tracing on, DLSS on
    macOS 27         Rosetta, GPTK 4, ray tracing on, DLSS on
    macOS 28 and up  FEX, Mullion, ray tracing on, DLSS at Performance

On Rosetta, DLSS renders at Ultra Performance on M1 to M4 and at Performance on M5 and later. A player who picks FEX
before macOS 28 gets Mullion, ray tracing on and DLSS at Ultra Performance. The Metal performance HUD starts off. The app picks the runtime and the HUD (LauncherModel); everything else is a profile setting, read here.

They are defaults only: a setting the player saved always wins. And they are for new players: a profile follows them
while its launch settings carry AUTOMATIC, which launcher_graphics.save_settings writes into a profile's first
settings file. A profile whose settings file is older than this keeps the defaults it had.
"""
from functools import lru_cache
import platform
import re
import subprocess

from launcher_paths import INTEL

AUTOMATIC = 'automaticDefaults'
# a chip argument left out: this Mac's (None is a chip that is not M-series)
THIS_MAC = object()
FEX_FIRST_MACOS = 28
GPTK4_MACOS = 27
# DLSS at Performance from this generation of Apple silicon; Ultra Performance below it
PERFORMANCE_GENERATION = 5


@lru_cache(maxsize=None)
def brand():
    try:
        return subprocess.run(['/usr/sbin/sysctl', '-n', 'machdep.cpu.brand_string'], capture_output=True, text=True,
                              timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ''


def generation(name=None):
    """The M-series generation ("Apple M4 Pro" is 4), or None for a chip that isn't one."""
    match = re.match(r'Apple M(\d+)\b', brand() if name is None else name)
    return int(match.group(1)) if match else None


def macos():
    major = platform.mac_ver()[0].split('.')[0]
    return int(major) if major.isdigit() else 0


def automatic(settings, exists=True):
    """Whether a profile follows these defaults: one with no settings file yet, or one marked when its file was made."""
    return not INTEL and (not exists or settings.get(AUTOMATIC) is True)


def dlss_quality(chip=THIS_MAC):
    chip = generation() if chip is THIS_MAC else chip
    return 'performance' if chip is not None and chip >= PERFORMANCE_GENERATION else 'ultra_performance'


def fex_first(version=None):
    return (macos() if version is None else version) >= FEX_FIRST_MACOS


def recommended(chip=THIS_MAC, version=None):
    """Every automatic default for a Mac, by profile setting; 'engine' and 'metalHUD' are the app's own."""
    version = macos() if version is None else version
    fex = fex_first(version)
    return {'engine': 'metalsharp-fex' if fex else 'mcsoda-x64', 'metalHUD': False,
            'graphicsBackend': 'd3dmetal' if version >= GPTK4_MACOS else 'd3dmetal-gptk3',
            'gptk3RayTracing': True, 'gptk4RayTracing': True, 'gptkDLSS': True, 'gptkDLSSQuality': dlss_quality(chip),
            'fexGraphicsBackend': 'fex-mullion', 'fexRayTracing': True, 'fexDLSS': True,
            'fexDLSSQuality': 'performance' if fex else 'ultra_performance'}


def value(identifier, key, legacy):
    """A profile's setting: the player's own, else this Mac's automatic default for a profile that follows them, else
    the default it always had."""
    import launcher_graphics as graphics
    settings = graphics.read_settings(identifier)
    if key in settings:
        return settings[key]
    if automatic(settings, graphics.settings_path(identifier).exists()):
        return recommended().get(key, legacy)
    return legacy
