# NEXUS SeedMapper Native Engine

This folder turns the **native generation library used by SeedMapper** into a standalone NEXUS utility. It does not launch Minecraft, Fabric Loader, or the SeedMapper Fabric mod at runtime.

## Important architecture note

SeedMapper itself is a Fabric mod. Its README documents that it uses a fork of Cubiomes (`https://github.com/xpple/cubiomes`) and that the Windows native library is built with CMake and MinGW; MSVC is not supported by its documented build. NEXUS therefore compiles that upstream C generation source directly into `nexus_seedmapper.dll` and exposes a small C ABI for Python `ctypes`.

This is a **native-library extraction/integration**, not a conversion of the complete Fabric mod. Only the functions listed below are exposed by this initial engine.

## Current exposed capabilities

- Minecraft 26.4 biome lookup at block coordinates.
- Structure generation-attempt position from structure type and region coordinates.
- Structure biome viability check.

Not yet exposed: block-level surface height, exact block-state terrain, ore-vein queries, loot queries, cloud-mask extraction. Do not treat biome checks as exact terrain or block verification.

## Build on Windows

The build script expects:
- Git
- CMake
- MinGW-w64 GCC
- `mingw32-make`

MSVC is deliberately rejected because SeedMapper's native build documentation says it cannot compile this native library.

From PowerShell:

```powershell
Set-ExecutionPolicy -Scope Process Bypass
.\build_seedmapper.ps1
```

The script clones the SeedMapper Cubiomes fork into `vendor/cubiomes`, checks that `MC_26_4` exists, and refuses to silently build an older version. It then compiles only the C generation library plus the NEXUS wrapper. It does not build the Fabric mod or jextract/Java bindings.

## Python usage

```python
from seedmapper_engine import SeedMapperEngine, DEFAULT_SEED

with SeedMapperEngine(seed=DEFAULT_SEED) as engine:
    result = engine.biome_at(x=1200, y=64, z=-800)
    print(result)
```

Structure API:

```python
with SeedMapperEngine() as engine:
    attempt = engine.structure_attempt(
        structure_type= /* cubiomes structure enum integer */,
        region_x=0,
        region_z=0,
    )
```

Supply a structure enum integer from the matching SeedMapper/Cubiomes `finders.h`. Do not guess IDs.

## CLI

```powershell
python .\seedmapper_engine.py --status
python .\seedmapper_engine.py --biome 1200 64 -800
```

## Tests

```powershell
python -m unittest discover -s .\tests -v
```

These adapter tests validate status and error handling. They do not substitute for native DLL build tests or Minecraft 26.4 ground-truth tests.

## Licensing

SeedMapper is distributed under LGPL-3.0 and its native Cubiomes fork has its own license notices. The build script fetches the upstream source and preserves its license files in `vendor/cubiomes`. Review those notices before redistributing a compiled bundle.
