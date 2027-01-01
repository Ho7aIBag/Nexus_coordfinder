from pathlib import Path
import sys
import py_compile

file = Path(sys.argv[1])
source = file.read_text(encoding="utf-8")

original = source

start_marker = "def run_seedmapper(matches, seed):"
end_marker = "class AnalysisWorker(QThread):"

if start_marker not in source or end_marker not in source:
    raise RuntimeError("Could not locate SeedMapper function boundaries.")

start = source.index(start_marker)
end = source.index(end_marker, start)

new_function = '''def run_seedmapper(matches, seed):
    adapter = ENGINES / "SeedMapper" / "seedmapper_engine.py"

    if not adapter.is_file():
        return {
            "status": "SeedMapper adapter missing.",
            "results": []
        }

    spec = importlib.util.spec_from_file_location(
        "nexus_seedmapper", adapter
    )

    if spec is None or spec.loader is None:
        return {
            "status": "SeedMapper adapter could not be loaded.",
            "results": []
        }

    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod

    try:
        spec.loader.exec_module(mod)
        output = []

        with mod.SeedMapperEngine(seed=int(seed)) as engine:
            for match in matches[:300]:
                row = dict(match)
                y = match.get("y")

                if y is None:
                    row["biome_result"] = None
                    row["biome_status"] = (
                        "unknown: candidate has no Y coordinate"
                    )
                else:
                    try:
                        row["biome_result"] = engine.biome_at(
                            int(match["x"]), int(y), int(match["z"])
                        )
                        row["biome_status"] = "sampled_not_verified"
                    except Exception as error:
                        row["biome_result"] = None
                        row["biome_error"] = str(error)
                        row["biome_status"] = "sampling_error"

                rx = (int(match["x"]) // 16) // 34
                rz = (int(match["z"]) // 16) // 34
                attempts = []

                for dx in (-1, 0, 1):
                    for dz in (-1, 0, 1):
                        attempt = engine.structure_attempt(
                            5, rx + dx, rz + dz
                        )

                        if attempt:
                            attempt["biome_viable"] = (
                                engine.structure_biome_viable(
                                    5,
                                    attempt["x"],
                                    attempt["z"]
                                )
                            )
                            attempts.append(attempt)

                row["nearby_village_attempts"] = attempts
                output.append(row)

            version = engine.backend_version

        return {
            "status": "Executed",
            "backend_version": version,
            "results": output,
            "verification_note": (
                "Biome samples are not verified against screenshot "
                "evidence. Village attempts are supporting context only."
            )
        }

    except Exception as error:
        return {
            "status": "Unavailable: " + str(error),
            "results": []
        }


'''

source = source[:start] + new_function + source[end:]

worker_old = '''            seed_result = run_seedmapper(
                cf_result.get("matches", []),
                int(self.cfg["seed"])
            )

            report = {
'''

worker_new = '''            seed_result = run_seedmapper(
                cf_result.get("matches", []),
                int(self.cfg["seed"])
            )

            # Join SeedMapper information to the original CoordsFinder
            # candidates without changing the scanner's own results.
            seed_rows = {}
            for seed_row in seed_result.get("results", []):
                key = (
                    seed_row.get("x"),
                    seed_row.get("y"),
                    seed_row.get("z")
                )
                seed_rows[key] = seed_row

            candidate_analysis = []
            for original_index, candidate in enumerate(
                cf_result.get("matches", [])[:300]
            ):
                row = dict(candidate)
                key = (
                    candidate.get("x"),
                    candidate.get("y"),
                    candidate.get("z")
                )
                seed_row = seed_rows.get(key)

                if seed_row is not None:
                    row["biome_result"] = seed_row.get("biome_result")
                    row["biome_status"] = seed_row.get(
                        "biome_status", "unknown"
                    )
                    row["nearby_village_attempts"] = seed_row.get(
                        "nearby_village_attempts", []
                    )
                else:
                    row["biome_result"] = None
                    row["biome_status"] = "not sampled"

                row["_original_index"] = original_index
                candidate_analysis.append(row)

            # This is only an ordering by the scanner's mismatch count.
            # It is not a probability, confidence score, or verification.
            candidate_analysis.sort(
                key=lambda row: (
                    row.get("mismatches")
                    if isinstance(row.get("mismatches"), (int, float))
                    else float("inf"),
                    row["_original_index"]
                )
            )

            for rank, row in enumerate(candidate_analysis, start=1):
                row["search_rank"] = rank
                row.pop("_original_index", None)

            report = {
                "candidate_analysis": candidate_analysis,
'''

if worker_old not in source:
    raise RuntimeError(
        "Could not find the expected AnalysisWorker SeedMapper section. "
        "No further changes were written."
    )

source = source.replace(worker_old, worker_new, 1)

ui_start_marker = '        for match in cf.get("matches", [])[:300]:'
ui_end_marker = '        if not cf.get("matches"):'

if ui_start_marker not in source or ui_end_marker not in source:
    raise RuntimeError(
        "Could not find the expected candidate display section."
    )

ui_start = source.index(ui_start_marker)
ui_end = source.index(ui_end_marker, ui_start)

new_ui = '''        candidates = report.get(
            "candidate_analysis",
            cf.get("matches", [])[:300]
        )

        for match in candidates[:300]:
            bio = match.get("biome_result") or {}
            biome_name = (
                bio.get("biome", "not sampled")
                if isinstance(bio, dict)
                else "not sampled"
            )
            biome_status = match.get(
                "biome_status", "not sampled"
            )
            y_value = match.get("y")
            y_text = str(y_value) if y_value is not None else "unknown"

            lines.append(
                f"Rank={match.get('search_rank', '?')} "
                f"X={match.get('x')} "
                f"Y={y_text} "
                f"Z={match.get('z')} "
                f"| mismatches={match.get('mismatches', 'unknown')} "
                f"| direction={match.get('direction', 'unknown')} "
                f"| biome={biome_name} "
                f"| biome_status={biome_status}"
            )

'''

source = source[:ui_start] + new_ui + source[ui_end:]

if "sampled_not_verified" not in source:
    raise RuntimeError("Patch validation failed: biome status marker missing.")

if '"candidate_analysis": candidate_analysis' not in source:
    raise RuntimeError("Patch validation failed: candidate analysis missing.")

if "row[\"y\"] if row[\"y\"] is not None else 64" in source:
    raise RuntimeError("Unsafe Y=64 fallback still exists.")

file.write_text(source, encoding="utf-8")

try:
    py_compile.compile(str(file), doraise=True)
except Exception:
    file.write_text(original, encoding="utf-8")
    raise

print("PATCH SUCCESS")
print("Python compilation: PASSED")
print("SeedMapper missing-Y fallback: REMOVED")
print("Biome status: explicitly unverified")
print("Candidate ordering: mismatch count only")
print("Original CoordsFinder matches: preserved")
