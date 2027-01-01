# MarkClient

The third choice in Add-ons > Enhancements > Mod Loader, next to LeviLamina and Flarial (what the player sees:
[optional-enhancements.md](optional-enhancements.md#markclient)). Its developer agreed to both things this does:
downloading the setup from MarkClient's site, and running the whole launcher. Blockintosh never loads the client without
that launcher, hosts no copy of it and changes none of its files.

**Not to be released before Blockintosh Wine has
[aaf2tbz/blockintosh-wine#13](https://github.com/aaf2tbz/blockintosh-wine/pull/13)** (copies in
`patches/blockintosh-wine/`):

| On Blockintosh Wine 10.0 | FEX | Rosetta |
|---|---|---|
| Launcher | opens, but the pointer is invisible over it; crashed once in about 30 starts | crashes at start |
| With `0002` (pointer) and `0003` (crash) | opens, with the arrow (from Wine's log) | opens; pointer not checked |

Once Wine has them, test a launch on Rosetta and lift its gate: `launcher_markclient.unavailable` and `kept_out` in
`blood/enhancements.blood`.

## Setup

`https://downloads.markclient.com/launcher/MarkClient-setup.exe`, run silently (`/S`) in the profile's Wine folder. It also
installs Microsoft WebView2 where that is missing: about 280 MB to download. It isn't signed and there is no published
checksum, so HTTPS from that host is the only check. Remove takes the program out of every Wine folder of the profile once
no build uses it; the sign-in and settings stay. `enhancement-remove` is in Blood as well.

## Launching

- Preparing the prefix for a launch stops everything running in it, so MarkClient opens as part of the launch, after
  the preparation. The service decides that (`launcher_markclient.wanted`) and tells `wine-handoff.py` with
  `BOM_MARKCLIENT=1`, which opens it in the game's place (`play()`). Blood's `launch` passes that on.
- Where the program is missing from the Wine folder (another runtime, or a rebuilt one), Play runs its setup first.
- The game's folder on the RAM disk has a new path each time. `play()` links `C:\Minecraft` to it, and removes the link.
- DLL injection and its DirectX 11 mode are left out: MarkClient doesn't work together with other client DLLs.
- The DLSS quality helper waits for the game in the same Wine session. It gets a day instead of 4 minutes, as the player
  presses Launch when they like, and is stopped when MarkClient closes without a game, or the launch would not end.
- MarkClient's window hides while the game runs, returns after it, and has to be closed to end the session.
- For tests: `BOM_MARKCLIENT_WINE` is another Wine of the same build for MarkClient's window only, and
  `BOM_MARKCLIENT_TRACE` a file for Wine's log of it.

What `play()` prepares, so that Launch works there without an import:

| | |
|---|---|
| `add_version()` | the version entry an import makes, for `C:\Minecraft`. An import would copy the whole game out of the RAM disk, whose unlocked files must not reach the disk |
| `list_gaming_services()` | a Gaming Services entry with a display name only, which MarkClient looks for; our `xgameruntime.dll` does that work, and Minecraft reads another key |
| `trim_padding()` | the RAM disk's copy of the game without the zero bytes that round it up to 4 KB |
| `name_backup()` | the backup MarkClient keeps of the game, as a hard link: the RAM disk has no room for another copy |
| `BOM_GAME_HOST_CHAIN`, `BOM_GAME_HOST_TARGET` | Minecraft, started by MarkClient, runs in the verified game host like any launch |

Only the RAM disk's copy is touched. The installed game isn't changed.

## Checked

On FEX with D3DMetal, Minecraft 1.26.71.1 and MarkClient 1.4.2 (31 December 2026): install into a new Wine folder (73
seconds, WebView2 included) and again over an installed one (settings kept), Play to Minecraft's main menu with MarkClient
loaded, closing with and without playing, and Remove.

Known gaps: Xbox presence says Minecraft as soon as MarkClient opens; the game overlay gives up after a minute without a
game window, so it may not show; a second Launch from the same MarkClient session hasn't been tried.

Not tested: a world, MarkClient's menu in the game, speed compared with a normal launch, a launch on Rosetta, other
renderers and other Minecraft builds.
