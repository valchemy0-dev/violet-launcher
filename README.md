# Violet Launcher

A small Minecraft: Java Edition launcher written in Python. It uses only the standard library, so there's nothing to `pip install`.

**What it does**
- Installs and launches any vanilla version, including snapshots and old versions
- Fabric, Quilt, Forge and NeoForge, with the loader version picked from a list
- Multiple instances, each with its own folder for worlds, mods, resource packs and settings
- Microsoft account sign-in, with silent token refresh and several accounts
- Downloads the right Java automatically (the same runtimes Mojang's launcher uses)
- Parallel, checksum-verified downloads; shared libraries and assets are stored once
- Game log shown live in the window

## Run it

1. Install **Python 3.9+** from <https://www.python.org/downloads/>. Tick *Add python.exe to PATH*. The python.org installer includes Tkinter.
2. Double-click **`Violet Launcher.bat`**, or run `python main.py`.

The launcher keeps its data in `%APPDATA%\.violetlauncher`. To keep it somewhere else, set the `VIOLET_LAUNCHER_HOME` environment variable.

## One-time setup: Microsoft sign-in

Microsoft requires every launcher to have its own app registration. Here's how to set one up:

1. Go to <https://portal.azure.com> → **App registrations** → **New registration**.
   - Name: anything, e.g. `Violet Launcher`
   - Supported account types: **Personal Microsoft accounts only**
   - Redirect URI: leave empty
2. Open the new app → **Authentication** → set **Allow public client flows** to **Yes** → Save.
3. Copy the **Application (client) ID** from the Overview page. In Violet Launcher, open **Settings** and paste it into *Azure client ID*.
4. **Get Mojang's approval.** New app IDs can't reach the Minecraft API until Mojang approves them. Apply at <https://aka.ms/mce-reviewappid>. Until it's approved, sign-in will stop with a message saying Minecraft refused the app.

After that, click **Sign in**. The launcher shows a short code. Press *Copy code & open browser*, paste the code, and sign in. The window finishes by itself.

Your sign-in tokens are saved in `accounts.json` inside the data folder. Don't share that file.

## Using it

- **New**: pick a name, Minecraft version, loader and loader version, and how much memory to give the game.
- **PLAY** (or double-click an instance): downloads anything missing, then starts the game. The first launch of a version takes a while; later launches are quick.
- **Folder**: opens the instance's game folder. Put mods in `mods/`.
- **Edit**: changing the version or loader reinstalls it on the next launch. Worlds and mods stay.

## Project layout

```
main.py                 entry point
Violet Launcher.bat     double-click launcher for Windows
craftlaunch/
  gui.py                Tkinter window and dialogs
  art.py                draws the violet flowers (plain canvas shapes)
  auth.py               Microsoft → Xbox Live → Minecraft sign-in, account storage
  versions.py           version manifest, rules, inheritance, libraries, assets
  loaders.py            Fabric / Quilt (meta APIs), Forge / NeoForge (runs their installers)
  java.py               Mojang Java runtime downloads
  launch.py             builds the java command line, extracts natives, parses the log
  instances.py          instance folders and settings
  net.py                HTTP + parallel downloader
  paths.py              data folder layout and config
```

## Known limits

- Forge before 1.13 uses an older installer that may not run headless. Fabric works fine on those versions.
- NeoForge for 1.20.1 was published under the old `forge` name and isn't listed. NeoForge from 1.20.2 onwards works.
- There's no built-in mod browser yet. Modrinth's API would be a natural next step.
