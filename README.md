# NEXUS Coordinate Finder

A desktop tool for exploring possible Minecraft Java world coordinates from
screenshots. NEXUS combines AI vision, local block-texture matching, and three
analysis engines in one interface.

[Download the latest release](https://github.com/Ho7aIBag/Nexus_coordfinder/releases/latest)

## What it does

| Component | Role |
| --- | --- |
| Vision providers | Gemini, Groq or OpenRouter suggest visible block and biome evidence. |
| CoordsFinder | Searches configured bounds using verified block-texture observations. |
| CloudFinder | Matches calibrated cloud patterns against its cloud atlas to provide Z-related evidence. |
| SeedMapper | Checks candidate biomes and structure attempts against the configured world seed, and can search for approximate biome boundaries. |

NEXUS ranks supported candidates when evidence is available. A screenshot alone
may be insufficient to identify a unique location. Biome labels and boundary
leads are inferred, structure attempts do not prove a structure exists, and
cloud comparisons require alignment. Enlarging an image cannot recover missing
detail.

## Install

- **Windows x64:** download and run the setup executable from Releases. It
  installs for the current user.
- **Linux amd64:** download the Debian package. It was built on Ubuntu 24.04.
  On a compatible Debian-based system, install it with:

~~~bash
sudo apt install ./NEXUS-1.1.0-linux-amd64.deb
~~~

The installers include Python and the native engines. They are unsigned, so
your operating system may display a publisher warning. GPU searches need a
compatible graphics driver. CPU mode is available in Settings.

## Getting started

1. Open NEXUS and configure at least one vision provider with your own API key.
2. In **Settings**, enter your Minecraft world seed and search bounds. SeedMapper
   needs the correct seed to check biomes and structures.
3. Choose **Import vanilla textures** and select your own local Minecraft Java
   client JAR matching the screenshot version. Texture references are not
   distributed with NEXUS.
4. Upload or paste a screenshot. Automatic analysis is enabled by default.
   You can also select **Start analysis**.
5. Review the result, engine status and **Evidence** panel. If no coordinate is
   supported, inspect the diagnostics and try a closer view of adjacent block
   tops or an aligned overhead view.

## Privacy

Configured vision providers receive screenshots when analysis runs. A second
request may be made for an enlarged terrain crop. Disable automatic analysis
in Settings if you want to review an image before sending it.

Settings and saved screenshots are stored locally. API keys are stored in the
OS credential manager on Windows or a supported system credential service on
Linux. If the service is unavailable, new keys are kept for the current session
only. Existing plaintext keys are migrated after the vault write is verified.
If migration fails, the old config remains until migration succeeds. Older
config backups may still contain plaintext keys; review and remove them
securely when no longer needed. Do not share unredacted reports.

The installers contain no API keys, saved screenshots, world settings or
Minecraft textures.

## Build and develop

Requirements include Python 3.12, Rust stable, CMake and a C compiler.
Windows SeedMapper builds require MinGW-w64. Linux packaging uses dpkg-deb;
Windows packaging uses NSIS.

Install Python dependencies and run the application after building the native
engines:

~~~bash
python -m pip install -r requirements.txt
python NEXUS.py
~~~

The [release workflow](.github/workflows/release.yml) contains the complete
native build, test, PyInstaller and installer commands for both platforms.
For development, import your local texture references before running the
texture tests. Run the test suite with:

~~~bash
python -m unittest discover -s tests -v
python -m unittest discover -s engines/SeedMapper/tests -v
~~~

## Project layout

- `NEXUS.py` — desktop entry point
- `nexus_ui.py` — interface and settings
- `nexus_core.py` — analysis and engine coordination
- `nexus_vision.py` and `nexus_biomes.py` — local image and biome analysis
- `engines/` — CoordsFinder, CloudFinder and SeedMapper
- `packaging/` — installer and bundle scripts
- `tests/` — application tests

## License and attribution

NEXUS is distributed under the [MIT License](LICENSE). Bundled engines retain
their respective licenses in their directories.
Minecraft is the property of its respective owners. NEXUS is an independent
project.
