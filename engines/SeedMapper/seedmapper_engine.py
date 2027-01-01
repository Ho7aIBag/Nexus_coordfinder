"""Standalone NEXUS adapter for SeedMapper's native generation library.

No Minecraft client, Fabric Loader, or Java runtime is needed at query time.
The native library is built from the Cubiomes fork used by SeedMapper.
"""
from __future__ import annotations
import ctypes
import json
import os
from pathlib import Path
from typing import Optional

HERE = Path(__file__).resolve().parent
DEFAULT_SEED = 0
ABI_VERSION = 1

class EngineUnavailableError(RuntimeError):
    pass

class EngineCallError(RuntimeError):
    pass

def _candidate_libraries():
    names = ("nexus_seedmapper.dll", "libnexus_seedmapper.dll",
             "nexus_seedmapper.so", "libnexus_seedmapper.so",
             "nexus_seedmapper.dylib", "libnexus_seedmapper.dylib")
    dirs = (
        HERE / "native" / "build",
        HERE / "native" / "build" / "Release",
        HERE / "native" / "build" / "bin",
        HERE / "bin",
    )
    for directory in dirs:
        for name in names:
            p = directory / name
            if p.is_file():
                yield p

def get_engine_status() -> dict:
    lib = next(_candidate_libraries(), None)
    vendor = HERE / "vendor" / "cubiomes"
    return {
        "engine": "NEXUS SeedMapper Native Engine",
        "available": bool(lib),
        "library": str(lib) if lib else None,
        "source_present": (vendor / "biomes.h").is_file(),
        "target_minecraft": "26.4",
        "runtime_requires_minecraft": False,
        "runtime_requires_fabric": False,
        "capabilities": [
            "biome_at_block_position",
            "structure_generation_attempt",
            "structure_biome_viability",
        ],
        "not_implemented": [
            "block_level_surface_height",
            "exact_block_state_terrain",
            "ore_vein_queries",
            "loot_queries",
            "cloud_pattern_extraction",
        ],
    }

class SeedMapperEngine:
    def __init__(self, seed: int = DEFAULT_SEED, dimension: int = 0,
                 library_path: Optional[str] = None):
        path = Path(library_path) if library_path else next(_candidate_libraries(), None)
        if path is None or not path.is_file():
            raise EngineUnavailableError(
                "Native engine DLL not found. Run build_seedmapper.ps1 first."
            )
        try:
            runtime_dirs = [
                Path(os.environ.get("NSM_RUNTIME", r"C:\msys64\ucrt64\bin")),
                Path(r"C:\msys64\usr\bin"),
            ]
            self._dll_directories = []
            for runtime_dir in runtime_dirs:
                if runtime_dir.is_dir():
                    self._dll_directories.append(
                        os.add_dll_directory(str(runtime_dir))
                    )
            self.lib = ctypes.CDLL(str(path))
        except OSError as exc:
            raise EngineUnavailableError(f"Cannot load native engine: {exc}") from exc
        self._bind()
        if self.lib.nsm_abi_version() != ABI_VERSION:
            raise EngineUnavailableError("Native engine ABI version mismatch.")
        self.seed = int(seed)
        self.dimension = int(dimension)
        self._ctx = self.lib.nsm_create(ctypes.c_uint64(self.seed & ((1 << 64)-1)),
                                        ctypes.c_int(self.dimension))
        if not self._ctx:
            raise EngineCallError("Native generator initialization failed.")

    def _bind(self):
        lib = self.lib
        lib.nsm_abi_version.restype = ctypes.c_int
        lib.nsm_version.restype = ctypes.c_char_p
        lib.nsm_create.argtypes = [ctypes.c_uint64, ctypes.c_int]
        lib.nsm_create.restype = ctypes.c_void_p
        lib.nsm_destroy.argtypes = [ctypes.c_void_p]
        lib.nsm_biome_at.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int]
        lib.nsm_biome_at.restype = ctypes.c_int
        lib.nsm_biome_name.argtypes = [ctypes.c_int]
        lib.nsm_biome_name.restype = ctypes.c_char_p
        lib.nsm_structure_pos.argtypes = [
            ctypes.c_uint64, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            ctypes.POINTER(ctypes.c_int), ctypes.POINTER(ctypes.c_int)
        ]
        lib.nsm_structure_pos.restype = ctypes.c_int
        lib.nsm_structure_viable.argtypes = [
            ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int
        ]
        lib.nsm_structure_viable.restype = ctypes.c_int

    @property
    def backend_version(self) -> str:
        return self.lib.nsm_version().decode("utf-8", "replace")

    def biome_at(self, x: int, y: int = 64, z: int = 0) -> dict:
        biome_id = self.lib.nsm_biome_at(self._ctx, int(x), int(y), int(z))
        if biome_id < 0:
            raise EngineCallError(f"Biome query failed at ({x}, {y}, {z}).")
        raw = self.lib.nsm_biome_name(int(biome_id))
        name = raw.decode("utf-8", "replace") if raw else f"unknown:{biome_id}"
        return {"x": int(x), "y": int(y), "z": int(z),
                "biome_id": int(biome_id), "biome": name,
                "minecraft_version": "26.4", "seed": str(self.seed)}

    def structure_attempt(self, structure_type: int, region_x: int, region_z: int) -> Optional[dict]:
        x, z = ctypes.c_int(), ctypes.c_int()
        ok = self.lib.nsm_structure_pos(
            ctypes.c_uint64(self.seed & ((1 << 64)-1)), int(structure_type),
            int(region_x), int(region_z), ctypes.byref(x), ctypes.byref(z))
        if not ok:
            return None
        return {"structure_type": int(structure_type), "region_x": int(region_x),
                "region_z": int(region_z), "x": x.value, "z": z.value,
                "seed": str(self.seed), "minecraft_version": "26.4"}

    def structure_biome_viable(self, structure_type: int, x: int, z: int) -> bool:
        return bool(self.lib.nsm_structure_viable(
            self._ctx, int(structure_type), int(x), int(z)))

    def close(self):
        if getattr(self, "_ctx", None):
            self.lib.nsm_destroy(self._ctx)
            self._ctx = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

def main():
    import argparse
    parser = argparse.ArgumentParser(description="NEXUS standalone SeedMapper engine")
    parser.add_argument("--status", action="store_true")
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--biome", nargs=3, type=int, metavar=("X","Y","Z"))
    args = parser.parse_args()
    if args.status:
        print(json.dumps(get_engine_status(), indent=2))
        return 0
    if args.biome:
        with SeedMapperEngine(args.seed) as engine:
            print(json.dumps(engine.biome_at(*args.biome), indent=2))
        return 0
    parser.print_help()
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
