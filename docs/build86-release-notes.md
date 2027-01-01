# Blockintosh 0.7.1 Beta · Build 86

0.7.1-beta build 86: choose LeviLamina, Flarial or MarkClient as your mod loader, join a server straight from the launcher, updates install by themselves, the launcher speaks more than 30 languages, Dungeons II signs in on Steam, and the iOS edition and Java Edition get a long list of fixes.

## What's new since build 85?

- Mod loaders. Add-ons → Enhancements has one Mod Loader choice now: LeviLamina, Flarial or MarkClient.

- Join a server from the launcher, in Bedrock Edition and Java Edition.

- Blockintosh updates itself when no game is running. You can turn that off.

- The launcher is available in more than 30 languages. Thanks to ZexonFeng, who inspired it and translated it into Simplified Chinese.

- Blockintosh Wine 10.0 on both FEX and Rosetta, and new players start on Apple's GPTK.

- Microsoft sign-in and cross-save sync work in Dungeons II from Steam.

## Mod loaders

- One mod loader runs at a time on each build. Turning one on turns the others off, and they stay installed, so you can switch back without downloading anything.

- Flarial installs from flarial.xyz in one click. Each download is checked against Flarial's own signature, and it only installs on the Minecraft version it was made for. Blockintosh is not officially partnered with Flarial. Get Flarial under DLL Injection is gone, unless you already have that older client.

- MarkClient installs from markclient.com and opens when you press Play. Sign in there and press its Launch button: your Blockintosh build is already in its list, so there is nothing to import. It needs MarkClient Plus and, for now, the FEX runtime on macOS 27.

- MarkClient and DLL injection don't mix, so your own DLLs are left out of a launch with MarkClient.

- LeviLamina 26.60.13 and 26.60.14 are in its version list.

## Bedrock Edition

- Join Server starts Minecraft and joins a server. It lists the servers you played lately, the ones you added in Minecraft and the featured ones.

- The Marketplace page opens Minecraft's official store inside Blockintosh. The official site handles sign-in and payment.

- If your account doesn't own Minecraft, installing a build says so and offers Sign In Again and Get Minecraft, instead of a list of missing files.

- An expired device session is renewed instead of stopping a download or a launch.

- If Microsoft says your entitlement was revoked, the launcher tells you to sign in to the Store separately, which got the download going for the player who reported it. Dungeons downloads say so too.

- When a proxy or content filter cuts off a download, the launcher says that, and keeps your sign-in.

- On Rosetta, Minecraft stays in its Game Mode host, so Game Mode, the overlay and the quit shortcuts work.

## Java Edition

- Jump in, beside the news, has your recent servers and singleplayer worlds. Play starts the game and goes straight in; worlds open directly on 1.20 and later.

- Direct Connect joins any server by its address with the installation you pick.

- Create Shortcut saves an installation, or a server, as a file you double-click to start playing. There is also a blockintosh://launch link and a Terminal command.

- Local profiles play singleplayer and LAN without signing in, with a username and skin of your own. Servers that check accounts turn them away.

- Installed mods are recognized by their own information, project pages open inside the launcher with the releases that fit, and removing files is safer.

- NeoForge 1.21.10 and 1.21.11 install, and mods with libraries made only for other systems no longer stop an install.

- Distant Horizons renders on a Mac, without blocks of sky in the terrain. WineMetalGL is now 4.10.0.

- Voice chat mods such as Simple Voice Chat can ask for your microphone. macOS asks you the first time.

## Minecraft for iOS (experimental)

- The scroll wheel works. Chat opens ready to type, remembers sent messages with Up and Down, and Left and Right move the caret.

- Resizing the window works again in Minecraft 1.26.71, the pointer is no longer off after macOS restores a window, and tall windows aren't drawn sideways.

- Quitting no longer takes 35 seconds, Cmd+Q works from inside a world, and the launcher notices right away when the game closes.

- The cursor locks faster, and the camera turns on Macs where the mouse stayed silent.

- A Crash logging switch in Settings → Runtime, with a button to open the game's logs.

## Dungeons, Dungeons II and Legends

- Dungeons II from Steam links your Microsoft account and syncs cross-saves, instead of error 0073.

- Dungeons II is told that you're signed in and online. That message used to get lost before it reached the game.

- Dungeons II from the Microsoft Store starts the game directly, as its own starter can't open the protected files.

- DualSense controllers can rumble over Bluetooth in Dungeons and Dungeons II. If Steam gets in the way, turn off Steam Input for the game.

- When Dungeons, Dungeons II or Legends shows a Direct3D 12 error or reports a fatal error, the launcher says so and what to try, instead of a normal exit.

- The fix for Dungeons' looping Microsoft sign-in now covers FEX and Intel Macs too.

## Launcher and settings

- Updates download in the background and install when no game or task is running, or when you quit. A five-second countdown comes first, and Later puts it off. Turn off Install updates automatically in General settings to choose for yourself. When there is a new version, the sidebar has a button for it too.

- Setup starts by asking for your language, and App language in General settings changes it. The separate Game language setting is gone: Minecraft has its own.

- New players start on Rosetta with GPTK 4 on macOS 27 and later, or GPTK 3 before that. If you already play, your profiles keep their runtime and renderer.

- The Xbox Elite Series 2 controller works without extra steps, and the controller database is newer.

- Blockintosh Intel's Wine no longer fails where macOS lacks a system call it used (pipe2). Thanks to Shine Leaf, who found the fix.

## Requirements

The launcher needs macOS 15 or later. On Apple silicon, FEX and GPTK 4 need macOS 27 and GPTK 3 needs macOS 15.4. Intel Macs use Blockintosh Intel. You need your own copy of each game; Minecraft isn't included.

## Known issues

- Things you buy in the Marketplace may not be usable in this build of Minecraft. Free content works.

- MarkClient doesn't run on Rosetta yet. Over its window the pointer is always the arrow.

- Some servers don't allow client mods. Check a server's rules before you join with a mod loader on.

- Xbox achievements are still a work in progress.

- Some Windows 10 Edition builds only start on Rosetta with GPTK. If one won't launch, switch to Rosetta and pick GPTK 4 or GPTK 3 in Bedrock Edition's Settings tab.

- Java Edition 1.12.2 and older always play with Apple's OpenGL, and mods that draw with OpenGL can fail on Vulkan.

## Beta notes

Still a beta. Back up important worlds before changing builds, runtimes or mod loaders, and send us the launch log in Discord if something goes wrong.
