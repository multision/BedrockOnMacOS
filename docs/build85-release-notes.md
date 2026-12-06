# Blockintosh 0.7.1 Beta · Build 85

0.7.1-beta build 85: Minecraft: Java Edition runs natively beside the other games, Minecraft for iOS runs natively on your Mac (experimental), controllers work in every game and with many more pads, games start sooner, Play turns into Cancel while a game starts and Stop while it's open, Dungeons mods can be uninstalled from their page, and the new look gets a bell, a pixel theme button and smoother tabs.

## What's new since build 84?

- Minecraft: Java Edition, natively on your Mac, first in the sidebar. It runs on Java (Azul Zulu, downloaded for you) without Wine, with OpenGL 4.6 on Metal through WineMetalGL. Make installations of any release, snapshot or old version, vanilla, Fabric or Quilt, with Sodium and Iris, and sign in with the Microsoft account that owns Java Edition. Mods, resource packs and shader packs install from Modrinth or CurseForge, and your Prism Launcher, MultiMC, Modrinth App, CurseForge and Minecraft Launcher instances show up and play in their own folders.

- Java Edition's Play page in the classic look: last played, total playtime, the news with a Discord card, your installations with their own Play buttons, weekly activity and recent servers. Servers show as tiles with their icon, View All Servers lists every one you've saved or joined, and clicking a server starts the selected installation and joins it.

- Java settings. With Java Edition selected, Settings shows the settings Java launchers such as CurseForge, the Modrinth App and Prism Launcher have: memory, your own Java for each version, Java arguments and environment variables, the game window's size or full screen, pre-launch, wrapper and post-exit commands, and what the launcher does while you play. An installation's own settings still win.

- Minecraft for iOS, running natively, as an experiment. Turn on "iOS edition (Blockintosh Native)" in Settings → Experimental, then choose iOS under Install a build. The launcher walks you through getting your own copy with your Apple Account: it installs ipsw (blacktop's tool, from Homebrew) and sets it up, then downloads the newest Minecraft for iOS your account owns, decrypts it on this Mac, checks every part and adds it to your library as a build. Already have a decrypted copy? Add it instead. Your administrator password goes only to macOS, and your Apple Account sign-in only to ipsw. Minecraft for iOS isn't included: you need your own copy on your Apple Account.

- The iOS edition runs on Apple silicon with Metal, without Wine, through PearRuntime. It's the mobile edition: its worlds are kept apart from your Windows builds, and the Windows enhancements (LeviLamina, BetterRTX, DLL injection) don't apply to it. It renders at your Mac's real resolution instead of iPad scaling, and follows window resizes and full screen in every graphics mode, filling the window under the title bar. Keyboard and mouse work like a Mac game: no beep on every key press, Esc stays in the game, and the cursor hides and locks while you play and moves freely in menus. VSync and the frame limit in Settings → Display & performance apply to it (VSync off runs uncapped), and quitting closes it cleanly.

- Controllers work in every game, with many more pads. Minecraft Dungeons, Dungeons II, Legends (Steam copies included) and Windows 10 Edition builds now get the same controller setup as Bedrock, so the game finds your controller. Pads macOS sees but games never did, such as some 8BitDo models, now show up: Blockintosh works around an SDL bug that hid them. It also ships the community controller database, so about 200 more pads work as Xbox controllers, picks up OpenJoystickDriver's virtual pads, and reads your own mappings from controllers/gamecontrollerdb.txt in its data folder. Wine's crash dialog no longer pops up over the Dungeons games and Legends either.

- Games start sooner. Minecraft's Windows builds reach their window in about 8 seconds instead of 14, Dungeons in 13.5 instead of 19, Dungeons II in 11 and Legends in 10 (on our test Mac, from the second launch on). Blockintosh signs in to Xbox while it checks the installation (and, for Steam copies, while Steam starts), checks the installation once instead of twice, sets up the licensed game's RAM disk in a tenth of the time and remembers what Wine says about your user. Steam copies start as soon as Steam has signed in: Blockintosh reads Steam's own log instead of asking Wine every few seconds, a question that once kept Dungeons II waiting 45 seconds after Steam was ready.

- While a game is open, its Play button turns into a red Stop button, in both looks and whatever theme you pick. Stop closes the game the way Cmd+Opt+Q does, for Bedrock (Windows and iOS builds), Dungeons, Dungeons II and Legends.

- While a game starts, its Play button turns into a red Cancel button, in both looks. Cancel stops the launch wherever it is (checks, downloads, Wine starting up) for Bedrock, Java Edition, Dungeons, Dungeons II and Legends, and once the game is open, the button is Stop as before.

- Uninstall Dungeons and Dungeons II mods from their page. An installed file's "Installed" label is now a red Uninstall button. It asks first, and the mod's files are kept in Blockintosh's removed-mods folder in case you want them back; your game folder isn't touched. Mods in the game folder's own ~mods are still removed there, in Finder.

- Dungeons II mods made for an earlier version of the game no longer crash it. Game version 1.2.2 removed functions that mods built for 1.2.1 still call, and the game closed at its main menu with them installed (Item Stats and Dungeon Metrics, made with NeoRune, did this on Windows too). Blockintosh now checks each mod against your installation before you play, leaves out any that would crash it and marks them NEEDS UPDATE on the Installed tab, with the reason. They load again once their authors update them.

- Client DLLs such as Vesper work with DLL injection (#37). They hung Minecraft on a black window, or on its loading screen, as they started: a client makes a hidden window to find the game's renderer and closes it, and Blockintosh Wine closed it while the game was drawing in a way that left both waiting on each other. That's fixed in Blockintosh Wine. On GPTK a client's menu now also draws on DirectX 12, with shader packs on: clients draw with DirectX 11 through D3D11On12, which GPTK doesn't have, so Blockintosh supplies it while DLLs load. Latite works too, on the Minecraft version it supports (1.26.4x) and on DirectX 12: it also crashed Minecraft as it started, because it found a second copy of GameInput in the game and because Blockintosh Wine had no web client for it to make. Its plugin market and scripting stay unavailable. DLL injection also has a new DirectX 11 setting for a client that still doesn't show: it starts Minecraft with DirectX 11 while DLLs load, and DLSS, MetalFX, ray tracing and shader packs stay off while it's on.

## smaller updates

- Minecraft starts again on a Mac whose home folder name ends in a period or a space. Those launches stopped at "Minecraft data recovery must stay inside the selected profile." The same profiles now also share worlds and add-ons between FEX and Rosetta, as every other profile does; the first launch combines them and keeps the originals in the profile's content-backups folder.

- Nintendo Switch controllers (Pro Controller, Joy-Con, Switch Online controllers) now work as an Xbox pad by button position, so the bottom face button is A, as the games' prompts show it. Before, each face button did the job of the one beside it. See docs/controllers.md to keep the printed letters instead.

- Shader packs on Java Edition get their full features with WineMetalGL. Iris told every pack it was on a Mac, and packs take that to mean Apple's OpenGL 4.1 and turn features off: Complementary's colored lighting stopped with "Colored Lighting is not supported on Apple devices". While WineMetalGL renders, packs are now told Windows. Nothing else about the game changes, and with Apple's OpenGL packs are still told macOS.

- The new look: the pointing-hand cursor over buttons and tabs, an underline that slides to the tab you pick, tabs that stay clickable above the hero, and tab names that no longer wrap in a narrow window.

- The notifications button is a bell (a pixel bell in the new look, a system one in the classic look) instead of your Xbox picture.

- The theme button matches the bell, with Streamline's pixel paint palette, and the new look's header no longer shows status text beside it.

- The launcher no longer redraws itself on every frame while it's open, so it uses less CPU and power.

- iOS builds show an "iOS EDITION" banner on the Play page, like Windows 10 Edition builds.

- A new Experimental card in Settings, between Minecraft Startup and App & Storage, gathers the experiments in one place, whichever game or runtime is selected: Windows 10 Edition builds, the iOS edition and Xbox achievements (which was in Accounts).

## requirements

Requirements haven't changed. Apple silicon and macOS 15+ are required for the launcher and FEX. GPTK 4 needs macOS 27+, GPTK 3 needs macOS 15.4+, and Mullion supports macOS 15+. Rosetta gameplay needs Rosetta installed. You need your own Minecraft for Windows license; Minecraft isn't included. Dungeons, Dungeons II and Legends need your own copy too, from the Microsoft Store, Xbox Game Pass or Steam. The iOS edition needs Homebrew (to install ipsw) and your own Minecraft for iOS on your Apple Account.

## how it plays

Minecraft Bedrock plays stably across supported Macs on both Rosetta and FEX: singleplayer, Vibrant Visuals, Xbox sign-in, servers, Realms and joining friends all work. The iOS edition is new: it has been played with Minecraft 1.26.62, in worlds and menus, windowed and in full screen, in Fancy and Vibrant Visuals.

## known issues

- Marketplace only lets you get free content. Purchases aren't available.

- Xbox achievements are still a work in progress.

- Some Windows 10 Edition builds only start on Rosetta with GPTK. If one won't launch on FEX or Mullion, switch the profile's runtime.

- Windows 10 Edition 0.16 through 1.0.0.16 have no mouse support. That's in the game itself, and there's no fix yet; use a controller or the keyboard.

- After a resize or a full screen change, the iOS edition rebuilds its graphics, so the picture can pause for a moment. With VSync off it runs at your display's rate for a few seconds after leaving full screen.

## beta notes

Still a beta. The iOS edition is new here, so expect rough edges and send us the launch log in Discord. Back up important worlds before changing builds, runtimes or client mods.
