# The launcher backend in Blood

An experiment: `scripts/launcher_service.py`, one command at a time, in
[Blood](https://github.com/anomalyco/blood). Release builds don't include it. The
launcher uses it in an app that carries it, which `scripts/build-blood-app.py`
makes from an installed Blockintosh for testing. This goes back to Python alone:

```sh
defaults write dev.bedrockonmacos.launcher pythonBackend -bool YES
```

| Command | Where |
|---|---|
| `profile-list` | `profiles.blood` |
| `cache-status` | `caches.blood` |
| `content-status` | `content.blood`, `shared.blood`, `session.blood` |
| `transition-list` | `transition.blood` |
| `status` | `status.blood`, `settings.blood`, `renderers.blood`, `games.blood`, `options.blood` |
| `worlds` | `content.blood` |
| the settings commands (`display-setting` to `uwp-setting`), `graphics-backend`, `profile-create`, `profile-rename`, `profile-recover` | `changes.blood`, `arguments.blood` |
| `graphics` | `pacing.blood` |
| `dungeons-status`, `dungeons-locate`, `dungeons-steam`, `dungeons-forget` | `dungeons.blood` |
| `dungeons-mods-installed`, `dungeons-mods-remove` | `dungeonmods.blood` |
| `global-skins-list`, `global-skins-setting`, `global-skins-remove` | `skins.blood` |
| `enhancement-folder`, `enhancement-enable`, `enhancement-remove` (not `vanillartx-tuner`; `markclient` also leaves the profile's Wine folders), `enhancement-mod-remove`, `enhancement-dll-add`, `enhancement-dll-setting`, `enhancement-dll-remove` | `enhancements.blood` |
| `enhancements-status` | `enhancements.blood`, `levilamina.blood`, `levimods.blood`, `raytracing.blood` |
| `arke-prepare`, `arke-detected`, `arke-settings-ack`, `arke-settings-warning` | `arke.blood` |
| `profile-remove`, `profile-delete`, `delete-build` | `lifecycle.blood` |
| `stop-game`, `dungeons-stop`, `steam-status` | `wine.blood` |
| `runtime-check` (Rosetta) | `renderers.blood` |
| `cache-clear` (not `shaders`), `clear-treatment-cache`, `remove-pack` | `removal.blood` |

Two more stand in for a whole script, with that script's arguments:

| Command | Script | Where |
|---|---|---|
| `launch` | `launch-experiment.py` | `launch.blood`, `steps.blood`, `stacks.blood`, `controllers.blood`, `userpaths.blood`, `environment.blood` |
| `install-runtime` | `install-metalsharp.py` | `runtimes.blood` |

When Blood hands a command to the Python service, it names itself in
`BOM_BLOOD_BACKEND`, and the service then uses these two. So signing in stays in
Python, and preparing Wine and starting Minecraft is Blood's.

- `launch` checks each step before it changes anything, so until the game starts
  it can still hand over to `launch-experiment.py`. Moving worlds and add-ons, and
  unpacking GameInput, are Python's own code, through
  `scripts/launcher_launch_step.py`.
- `install-runtime` installs a downloaded archive (`--archive`). Downloading one
  stays in Python.

Every other command, and any case these don't cover, runs the Python service in
this process's place with the same arguments. That includes errors, a build's
first run with a data folder, and a prefix still under the former engine name,
so those stay exactly as Python does them.

Sign-in, tokens and HTTPS stay out of this backend: Blood's cryptography and TLS
are unaudited. Its SHA-256 names files, recognizes builds, records an added DLL's
checksum, and compares the Wine runtime with the checksums in `sources.lock.json`,
where macOS checks the code signatures as well.
`status` asks `scripts/launcher_account_status.py` for its account part, so no
saved sign-in is read here. For the same reason, removing a profile whose Wine
prefix has been used is left to Python, which also clears a sign-in left in that
prefix's registry.

One answer differs on purpose: `status` lists installed builds by folder name,
where Python keeps the disk's own order.

## Build and test

Blood is pre-alpha and changes with every release, so `package.blood` pins
0.0.27. Its archive and checksums are on the
[release page](https://github.com/anomalyco/blood/releases/tag/v0.0.27). When
`--blood-build` is selected, preparation automatically downloads the pinned
macOS arm64 compiler on first use, verifies its size and SHA-256, caches the
archive in `artifacts/blood/cache`, and installs it in `artifacts/blood/toolchain`.
The first install needs an internet connection and an Apple silicon Mac.

Then `scripts/prepare_source.sh --blood-build` builds the normal app and an
experimental Blood-backed copy at `artifacts/blood/app/Blockintosh.app`. The
option requires the packaged (non-development) app; it runs Blood's tests and
builds the backend before packaging the copy. Blood's working cache stays outside
the checkout, by default in `~/Library/Caches/Blockintosh/Blood` (override with
`BLOOD_CACHE_DIR`).


```sh
export BLOOD_CACHE_DIR=/path/outside/the/checkout
cd blood
../artifacts/blood/toolchain/blood test
../artifacts/blood/toolchain/blood build blockintosh.main -o ../artifacts/blood/bin/blockintosh-backend
cd ..
python3 tests/test_blood_backend.py
python3 tests/test_blood_launch.py
```

The last two need Python 3.11 or later. They run both backends on the same data
and compare their output and the files they leave behind. The launch tests use a
stand-in Wine, and also compare every program started, with its whole environment.

## Environment

| Variable | Meaning |
|---|---|
| `BOM_BACKEND_ROOT` | The folder that holds `scripts/`. Required |
| `BOM_PYTHON` | The Python to hand off to. Default: the first `python3` in `PATH` |
| `BOM_BLOOD_BACKEND` | Set by Blood for the Python it starts: this program |
| `BOM_BLOOD_ONLY=1` | Exit with status 3 and the reason instead of handing off |
