## Install NEXUS

- **Windows x64:** download the setup executable and run it. Installation is per-user.
- **Linux amd64:** download the Debian package and install with
  sudo apt install ./NEXUS-1.1.0-linux-amd64.deb. Built on Ubuntu 24.04.

No Python installation is required. Configure your own vision-provider API keys
in the application. For block matching, use **Import vanilla textures** to
select your own local Minecraft Java client JAR matching the screenshot.
Minecraft textures and private configuration are not included.

GPU searches require a compatible graphics driver. CPU mode is available in
Settings. Biome leads are approximate and coordinates are not guaranteed.
Installers are unsigned.

## Security and licensing

- API keys use the OS credential manager when available.
- Existing plaintext keys migrate after a verified vault write. If the vault
  is unavailable, new keys are session-only and legacy keys remain in the
  config until migration succeeds.
- Added a root MIT license for NEXUS. Bundled engines retain their own licenses.
