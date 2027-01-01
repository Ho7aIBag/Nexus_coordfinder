from pathlib import Path
import sys
import py_compile

p = Path(sys.argv[1])
s = p.read_text(encoding="utf-8")

old = '''        if result.returncode not in (0, 130):
            raise RuntimeError("CoordsFinder scan failed.")
'''

new = '''        persistent_log = ROOT / "coordsfinder_last.log"

        try:
            persistent_log.write_text(
                scan_log.read_text(
                    encoding="utf-8", errors="replace"
                ),
                encoding="utf-8"
            )
        except Exception:
            pass

        if result.returncode not in (0, 130):
            try:
                log_text = scan_log.read_text(
                    encoding="utf-8", errors="replace"
                )
            except Exception as error:
                log_text = "Could not read scan log: " + str(error)

            tail = "\\\\n".join(log_text.splitlines()[-100:])

            raise RuntimeError(
                f"CoordsFinder scan failed (exit code {result.returncode}).\\\\n"
                f"Diagnostic log: {persistent_log}\\\\n\\\\n{tail}"
            )
'''

if s.count(old) != 1:
    raise RuntimeError("Expected scanner error block not found exactly once.")

s = s.replace(old, new, 1)
p.write_text(s, encoding="utf-8")
py_compile.compile(str(p), doraise=True)
print("Diagnostic patch applied; compilation passed.")
