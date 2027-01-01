import importlib.util
from pathlib import Path
import unittest

MODULE = Path(__file__).resolve().parents[1] / "seedmapper_engine.py"
spec = importlib.util.spec_from_file_location("seedmapper_engine", MODULE)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

class AdapterTests(unittest.TestCase):
    def test_status_is_explicit_about_missing_binary(self):
        status = mod.get_engine_status()
        self.assertEqual(status["target_minecraft"], "26.4")
        self.assertFalse(status["runtime_requires_minecraft"])
        self.assertFalse(status["runtime_requires_fabric"])
        self.assertIn("block_level_surface_height", status["not_implemented"])

    def test_missing_native_library_fails_honestly(self):
        with self.assertRaises(mod.EngineUnavailableError):
            mod.SeedMapperEngine(library_path=str(MODULE.parent / "missing.dll"))

    def test_seed_constant_is_signed_world_seed(self):
        self.assertEqual(mod.DEFAULT_SEED, -4783920156847361029)

if __name__ == "__main__":
    unittest.main()
