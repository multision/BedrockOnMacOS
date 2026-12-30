"""Flarial Client, the other choice of mod loader beside LeviLamina (Add-ons → Enhancements → Mod Loader).

Blockintosh is not officially partnered with Flarial. It hosts no copy and changes nothing: like Flarial's own
launcher it
- reads cdn.flarial.xyz/launcher/v3/client/release.json: {"sequence", "sha256", "signature"},
- checks the signature with Flarial's release key, pinned here,
- downloads cdn.flarial.xyz/launcher/v3/client/<sha256>.dll and checks it is that SHA-256,
- reads the Minecraft version the client is made for from the DLL's .mcver section, and
- loads the DLL into Minecraft once it runs, with DLL injection's helper (launcher_dll_injection).
A release that isn't signed by the pinned key, or older than one seen before, is refused.

The client is installed per profile and build, like the other enhancements (launcher_enhancements keeps its receipt
and its on or off state). One mod loader is on at a time: both rewrite the running game.
"""
import base64
import binascii
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

import launcher_dll_injection as dll_injection
from launcher_dll_clients import game_triplet
from launcher_paths import DATA

BASE = 'https://cdn.flarial.xyz/launcher/v3/client/'
RELEASE = BASE + 'release.json'
FILE = 'Flarial.dll'
CACHE = 'flarial-release.json'
MAX_AGE = 3600
JSON_BYTES = 64 * 1024
# Flarial's Ed25519 release key (32 bytes, base64): the public key in its own launcher (FlarialLauncher-Setup.exe from
# cdn.flarial.xyz/launcher/v3, December 2026), which its published releases verify with
RELEASE_KEY = 'r2PYJ7QLCIWRGYwxFahftZ2YxeSZiX7vwoTGhDqKtfA='


def signed_message(sequence, sha256):
    """What Flarial signs for a release."""
    return f'flarial-v3-client-release-v1\n{sequence}\n{sha256}\n'.encode()


def allowed(url):
    """Only the client's release file and its DLLs."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return False
    return (parts.scheme == 'https' and parts.hostname == 'cdn.flarial.xyz' and port in (None, 443) and
            not parts.username and not parts.password and not parts.query and
            re.fullmatch(r'/launcher/v3/client/(release\.json|[0-9a-f]{64}\.dll)', parts.path) is not None)


class _Redirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not allowed(newurl):
            raise RuntimeError('Flarial\'s download redirected to another site. Nothing was installed.')
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_open = build_opener(_Redirects()).open


def fetch(url, limit):
    if not allowed(url):
        raise RuntimeError('Blockintosh only downloads Flarial from cdn.flarial.xyz.')
    try:
        with _open(Request(url, headers={'User-Agent': 'Blockintosh'}), timeout=60) as response:
            data = response.read(limit + 1)
    except HTTPError as error:
        raise RuntimeError(f'Could not download Flarial from cdn.flarial.xyz (HTTP {error.code}). Try again later.') from error
    except (OSError, URLError) as error:
        raise RuntimeError('Could not reach cdn.flarial.xyz. Check your connection and retry.') from error
    if len(data) > limit:
        raise RuntimeError('Flarial\'s download is larger than expected. Nothing was installed.')
    return data


# ---- the signed release ----------------------------------------------------------------------------------------------

def verified(data):
    """{sequence, sha256} from release.json, once its signature is Flarial's."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    try:
        manifest = json.loads(data)
        sequence, digest = manifest['sequence'], manifest['sha256']
        signature = base64.b64decode(manifest['signature'], validate=True)
    except (ValueError, KeyError, TypeError, binascii.Error) as error:
        raise RuntimeError('Flarial\'s release file is not readable.') from error
    if type(sequence) is not int or sequence < 0 or not isinstance(digest, str) or not re.fullmatch('[0-9a-f]{64}', digest):
        raise RuntimeError('Flarial\'s release file is not readable.')
    try:
        Ed25519PublicKey.from_public_bytes(base64.b64decode(RELEASE_KEY)).verify(signature, signed_message(sequence, digest))
    except InvalidSignature as error:
        raise RuntimeError('Flarial\'s release file is not signed by Flarial, so nothing was downloaded.') from error
    return {'sequence': sequence, 'sha256': digest}


def _read_cache():
    try:
        data = json.loads((DATA / CACHE).read_text())
    except (OSError, ValueError):
        return {}
    release = data.get('release') if isinstance(data, dict) else None
    if not isinstance(release, dict) or type(release.get('sequence')) is not int or not isinstance(release.get('sha256'), str):
        return {}
    return data


def _write_cache(cache):
    path = DATA / CACHE
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.' + str(os.getpid()) + '.tmp')
    temporary.write_text(json.dumps(cache, indent=1) + '\n')
    os.replace(temporary, path)


def latest(now=None):
    """The newest release, from Flarial now. An older one than was seen before is refused: a signature stays valid, so
    a replayed release file could otherwise bring back a replaced client."""
    release = verified(fetch(RELEASE, JSON_BYTES))
    known = _read_cache().get('release')
    if known and release['sequence'] < known['sequence']:
        raise RuntimeError('Flarial\'s site offered an older release than before, so nothing was changed. Try again later.')
    _write_cache({'fetched': time.time() if now is None else now, 'release': release})
    return release


def check(refresh='auto', now=None):
    """(newest known release or None, why it couldn't be checked or None). auto: asks again after an hour."""
    cache = _read_cache()
    now = time.time() if now is None else now
    if refresh == 'never' or (refresh == 'auto' and cache and 0 <= now - (cache.get('fetched') or 0) <= MAX_AGE):
        return cache.get('release'), None
    try:
        return latest(now), None
    except RuntimeError as error:
        return cache.get('release'), str(error)


# ---- the Minecraft version it is made for ----------------------------------------------------------------------------

def client_version(data):
    """The DLL's .mcver section: four 16-bit numbers, the first three major, minor and patch in tens (1, 26, 7 is
    Minecraft 1.26.70 to 1.26.79). None when it has none."""
    try:
        pe = struct.unpack_from('<I', data, 0x3c)[0]
        count, = struct.unpack_from('<H', data, pe + 6)
        optional, = struct.unpack_from('<H', data, pe + 20)
        for index in range(count):
            at = pe + 24 + optional + 40 * index
            if data[at:at + 8].rstrip(b'\0') == b'.mcver':
                size, offset = struct.unpack_from('<II', data, at + 16)
                version = struct.unpack_from('<4H', data, offset) if size >= 8 else (0,)
                return list(version) if version[0] else None
    except struct.error:
        pass
    return None


def version_label(version):
    """[1, 26, 7, 1] as 1.26.7x."""
    return '.'.join(map(str, version[:3])) + 'x'


def fits(version, package_version):
    """Whether a client made for this version runs on this build; None when either is unknown."""
    game = game_triplet(package_version)
    if not version or game is None:
        return None
    return list(version[:3]) == [game[0], game[1], game[2] // 10]


def display_version(package_version):
    game = game_triplet(package_version)
    return '.'.join(map(str, game)) if game else str(package_version)


# ---- installing and launching ----------------------------------------------------------------------------------------

def download(destination, package_version):
    """The newest client in destination, checked; returns what its receipt records."""
    print('Checking Flarial\'s newest release…', flush=True)
    release = latest()
    print('Flarial\'s signature is valid. Downloading release ' + str(release['sequence']) + '…', flush=True)
    data = fetch(BASE + release['sha256'] + '.dll', dll_injection.MAX_BYTES)
    if hashlib.sha256(data).hexdigest() != release['sha256']:
        raise RuntimeError('The downloaded Flarial client does not match its signed SHA-256, so it was not installed. Try again.')
    dll_injection.check_dll(data)
    version = client_version(data)
    if version is None:
        raise RuntimeError('This Flarial release doesn\'t say which Minecraft version it is for, so it was not installed.')
    if not fits(version, package_version):
        raise RuntimeError('Flarial\'s newest release is made for Minecraft ' + version_label(version) + ', not ' +
                           display_version(package_version) + '. Nothing was installed. Choose a ' + version_label(version) +
                           ' build in Play to use it.')
    destination.mkdir(parents=True, exist_ok=True)
    (destination / FILE).write_bytes(data)
    return {'sequence': release['sequence'], 'sha256': release['sha256'], 'madeFor': version_label(version)}


def launch_dll(root, record):
    """The installed client's DLL, for this launch; an error says why it can't load."""
    path = root / 'payload' / FILE
    if path.is_symlink() or not path.is_file():
        raise RuntimeError('its file is missing. Update Flarial in Add-ons → Enhancements')
    with path.open('rb') as source:
        if hashlib.file_digest(source, 'sha256').hexdigest() != record.get('sha256'):
            raise RuntimeError('its file was changed. Remove Flarial in Add-ons → Enhancements and install it again')
    return path
