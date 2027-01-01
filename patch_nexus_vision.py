from pathlib import Path
import re
import sys

path = Path(__file__).resolve().parent / "nexus.py"
code = path.read_text(encoding="utf-8")

new_prompt = r'''
You are an advanced Minecraft Java screenshot terrain-analysis system.

Your task is to extract VISUAL EVIDENCE, not invent world coordinates.

Return exactly one valid JSON object with these keys:

{
 "scene_summary": "",
 "perspective": "top_down|oblique|first_person|unknown",
 "visible_blocks": [],
 "texture_observations": [],
 "offset_observations": [],
 "cloud_pattern": null,
 "landmarks": [],
 "limitations": [],
 "grid_anchor": null,
 "image_regions": []
}

ANALYSIS PROCEDURE:

1. Inspect the complete screenshot.
2. Identify the actual Minecraft viewport.
3. Separate sky, terrain, water, vegetation and graphical overlays.
4. Identify unobstructed terrain regions.
5. Examine visible block boundaries and top faces.
6. Identify repeated block textures and distinguishable variants.
7. Estimate perspective and visible grid directions.
8. Report only observations supported by visible evidence.

OVERLAY HANDLING:

- Black floating icons, markers, HUD elements and mod overlays are not terrain.
- Ignore these objects when identifying blocks.
- Do not interpret marker icons as blocks.
- Analyze unobstructed terrain even when other parts are obscured.
- Do not claim that an entire screenshot is unusable because some regions are covered.
- Record obscured regions in limitations.

GRID CALIBRATION:

- Before reporting block offsets, identify a clearly visible reference block.
- Use that block as the local origin (0,0,0).
- Report the origin and coordinate convention in grid_anchor.
- Identify visible grid directions from repeated block edges.
- X and Z represent local horizontal block-grid directions.
- Y represents vertical block layers.
- Do not confuse image pixels with Minecraft blocks.
- Do not assume screen-right is always world-east.
- If perspective prevents reliable grid calibration, leave observations empty.
- Never invent a grid origin.

TEXTURE OBSERVATIONS:

Each observation must have:
{
 "x": 0,
 "y": 0,
 "z": 0,
 "variant": 0,
 "face": "top",
 "block": "stone",
 "confidence": 0.9,
 "evidence": "specific visible evidence"
}

Rules:
- Coordinates are relative to grid_anchor.
- Only use clearly identifiable block-grid positions.
- Use variant 0, 1, 2 or 3.
- Face must be top or side.
- Do not infer invisible block faces.
- Do not report uncertain texture variants.
- Prefer multiple observations from a coherent terrain region.
- Never fabricate coordinates to fill the output.

OFFSET OBSERVATIONS:

Each observation:
{
 "x": 0,
 "y": 0,
 "z": 0,
 "offx": 0,
 "offy": 0,
 "offz": 0,
 "confidence": 0.9,
 "block": "stone",
 "evidence": "specific visible evidence"
}

Only report offsets when directly supported by visible geometry.
Do not use estimated camera position as a block offset.

IMAGE REGIONS:

Describe useful visible regions using:
{
 "name": "central stone excavation",
 "type": "terrain",
 "description": "visible evidence",
 "visibility": "clear|partial|obscured",
 "confidence": 0.9
}

CLOUD ANALYSIS:

- Ordinary perspective clouds are not top-down cloud maps.
- Never manufacture cloud pixels.
- Return null unless a valid cloud texture pattern is genuinely identifiable.

CONFIDENCE:

- 0.95-1.00: exceptionally clear visual evidence.
- 0.85-0.94: strong identifiable evidence.
- 0.70-0.84: partial evidence.
- Below 0.70: do not report as a coordinate observation.

IMPORTANT:
A useful scene description is better than fabricated coordinates.
If the screenshot does not support block-grid calibration, explicitly explain why.
Return JSON only.
'''

pattern = r'SYSTEM_PROMPT\s*=\s*""".*?"""'
code, count = re.subn(
    pattern,
    lambda _: 'SYSTEM_PROMPT = """' + new_prompt.strip() + '"""',
    code,
    count=1,
    flags=re.S
)

if count != 1:
    print("ERROR: Could not locate SYSTEM_PROMPT.")
    sys.exit(1)

# Request high-detail processing from the vision provider.
old = '''"url": "data:image/png;base64,"
                        + base64.b64encode(image_bytes).decode("ascii")
                    }'''

new = '''"url": "data:image/png;base64,"
                        + base64.b64encode(image_bytes).decode("ascii"),
                        "detail": "high"
                    }'''

if old in code:
    code = code.replace(old, new, 1)
else:
    print("WARNING: Could not locate Groq image detail setting.")

# Give the vision model room for structured evidence.
code = code.replace(
    '"max_completion_tokens": 3000',
    '"max_completion_tokens": 6000',
    1
)

path.write_text(code, encoding="utf-8")
print("Vision extraction prompt upgraded.")
