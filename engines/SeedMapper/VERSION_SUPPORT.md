# Minecraft version support gate

The NEXUS native build requires the upstream SeedMapper Cubiomes fork to declare `MC_26_4` in `biomes.h`. The build checks this twice (PowerShell and CMake) and fails if the enum is missing.

This gate proves only that the selected source tree contains a 26.4 version identifier. It does **not** by itself prove exact parity for every biome, structure, ore, loot, or block-level terrain result. Ground-truth tests against Minecraft 26.4 are still required before claiming full accuracy.
