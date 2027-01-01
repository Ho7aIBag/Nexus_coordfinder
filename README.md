# NEXUS Coordinate Finder

NEXUS is a desktop application for analyzing Minecraft Java screenshots using
vision providers and the bundled CoordsFinder, CloudFinder and SeedMapper engines.
Results depend on the available evidence and the configured world seed.
Approximate biome leads are not verified coordinates.

## Install

Download the Windows x64 setup executable or Linux amd64 Debian package from
GitHub Releases. On Ubuntu 24.04, install the Debian package with
sudo apt install ./NEXUS-1.0.0-linux-amd64.deb.
The Windows installer installs for the current user. Installers are unsigned.

Configure a vision provider in the application and enter your world seed in
Settings for SeedMapper. For block matching, choose **Import vanilla textures**
and select your own local Minecraft Java client JAR. The installers do not
include Minecraft textures, API keys, screenshots or world settings.
GPU searches need a compatible graphics driver. CPU mode is available in Settings.

## Build from source

Python 3.12, Rust stable, CMake and a C compiler are required. Windows native
SeedMapper builds require MinGW-w64. See .github/workflows/release.yml for the
complete native build, PyInstaller bundling and installer steps. Windows
installers use NSIS and Linux packages use dpkg-deb.

The engines retain their respective licenses in their directories. Minecraft is
the property of its respective owners. NEXUS is an independent project.
