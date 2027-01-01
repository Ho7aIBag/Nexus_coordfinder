# NEXUS Coordinate Finder

Launch `START_NEXUS.bat` or run `python NEXUS.py` after installing `requirements.txt`.
Use the AI vision providers panel to enable or configure Gemini, Groq and OpenRouter.
Each provider has its own API key and vision model ID. Enabled, configured providers
receive the screenshot. Keys remain in `nexus_config.json` in plaintext. Use Settings
for seed, bounds and engine options.
Upload or paste a screenshot, then select Analyze coordinates. Expand Evidence or
Diagnostic log for details. Each run has its own directory under `projects`; the
latest report is also written to `last_evidence.json`.

## References and evidence

The included `assets/vanilla` textures were imported from the locally installed
client JAR whose `version.json` identifies Minecraft 26.4. Use Import vanilla textures
to select another local client JAR. Match the game version and texture pack to the
screenshot. Animated or unavailable textures are excluded.

Providers identify visible block faces and a shared grid. NEXUS checks the projected
grid, compares face pixels to local reference textures, and rejects conflicting or
ambiguous rotations. Top faces and selected stone, deepslate and bedrock side faces
are supported. Vertical positions require a visible calibrated origin side. Texture
correlation and provider agreement remain fallible. Obstructed faces, uncertain
grids and unsupported textures are excluded. No result is produced when evidence
is insufficient. Biome IDs inferred from screenshots remain uncertain.

CoordsFinder generates candidates with explicit GPU or CPU execution. GPU uses the
bundled wgpu backend; inspect the log for the actual adapter. GPU failures are
reported. The GPU tile size is configurable. Block-offset searches require the
CPU backend. Selecting GPU omits measured offsets and records a note. Bounds are
half-open. A scan timeout and log limit stop runaway processes. At most 5,000
candidates are retained for ranking, and truncation is reported.

CloudFinder runs only for a corroborated cloud mask or a user-measured mask. Its
bundled matcher searches the local cloud atlas. Without calibrated alignment,
cloud hits remain separate evidence. SeedMapper samples biomes at known Y and nearby
positions, and checks structure generation attempts and biome viability. Structure
attempts do not prove structures exist. The best candidate is always unverified;
ties and truncated searches are explicitly labeled.

## Optional measurements

After analyzing a screenshot, use Calibration > Export calibration template. Fill in
`source` with the measurement provenance. The template binds measurements to the
loaded image and observed origin. Load the completed JSON using Calibration > Load.
Do not fill missing values with guesses.

`offsets` accepts entries with integer relative `x`, `y`, `z`, `nibbles` containing
three values from 0–15 or null for an unknown axis, and a `measurement` description.
Set `dripstone` to true only for clipped dripstone offsets. These are CoordsFinder
seed nibbles, not displacement in blocks. Select CPU explicitly to use them.

An optional `cloud_mask` contains `rows` of 0/1/? strings, `view` set to `top` or
`bottom`, and `measurement` describing the observed mask. A usable mask needs at
least three cloud and three clear cells. Optional `cloud_alignment` needs `source`,
`world_z_offsets` keyed by scanner direction (0, 90, 180, 270), and `fast` if the
observed cloud scale is eight blocks per atlas pixel instead of twelve. Each offset
is the measured world-Z displacement from the candidate origin to the north-aligned
atlas match's top-left pixel for that direction. Compare only when this relationship
is independently known. The comparison checks Z periodicity within the configured
spawn range. No X agreement is claimed.

## Tests

Run `python -m unittest discover -s tests -v` and
`python -m unittest discover -s engines/SeedMapper/tests -v`.
CoordsFinder tests use `cargo test --offline --manifest-path engines/CoordsFinder/Cargo.toml`
when Rust dependencies are cached. A GPU test may fail on a driver or adapter with
an out-of-memory error. Use the executable's `--help` and `--validate` to inspect
its supported interface. Native 26.4 support is gated by the bundled Cubiomes version
identifier and has not been independently verified against Minecraft ground truth.

Completed scans are cached under `projects/scan_cache` using the engine executable
hash and search configuration. Cached results are identified in the report and do
not perform a new GPU dispatch. Delete the cache manually if a fresh scan is needed.
CloudFinder also supports `--pattern-file`, `--json-output`, `--view` and
`--spawn-range`; its original no-argument interface remains available.
Supported structure context includes villages, desert pyramids, jungle temples,
swamp huts, igloos and pillager outposts. All structure results remain attempts.

## Automatic workflow

Analyze automatically after upload or paste is enabled by default. Disable it to
review the screenshot before pressing Analyze coordinates. Providers are tried
concurrently, and failures or unusable grids are recorded. CoordsFinder searches
block constraints using an automatically generated configuration. CloudFinder runs
when a corroborated cloud mask is available. SeedMapper samples the candidates
using the configured seed and checks possible structures and biomes. No manual
CoordsFinder configuration is needed.

The default Auto backend uses GPU for texture searches, CPU for measured offsets,
and retries a failed GPU scan on CPU with a visible diagnostic. Select GPU or CPU
in Settings to require a specific backend. A grid-aligned cloud mask can support
orientation automatically. Absolute cloud Z comparison still requires an
independently measured alignment. A single best candidate is displayed when
possible. Ambiguity and missing evidence remain visible.

## Startup and automatic saving

START ANALYSIS and Configure AI providers are pinned to the top toolbar.
Settings and provider edits are saved automatically after valid changes.
Uploaded and pasted screenshots are saved locally under `projects/session/screenshots`.
The last screenshot is restored on startup without sending it to providers until
analysis is started. Earlier saved screenshots remain in that folder.

## Integrated vision workspace

The legacy NEXUS WebCoordsFinder OneClick launcher now opens this bundled build.
Keep `NEXUS_COMPLETE_FEATURE_BUILD` beside that legacy folder if using its launcher.
The direct launcher is `source/START_NEXUS.bat`.

Vision providers propose visible block regions and faces. OpenCV refines face
quadrilaterals and measures rotations against local vanilla textures. For an
aligned overhead view, local matching can fit a block lattice. For oblique views,
NEXUS also searches suggested regions for image edges and matches rectified
faces against the reference textures. Projective recovery requires enough
clearly resolved coplanar faces. NEXUS
builds the CoordsFinder config internally. CloudFinder and SeedMapper run within
the same workspace when usable cloud evidence or coordinate candidates exist.

NEXUS can extract a Minecraft viewport from an application screenshot when
providers locate it. The extracted image is saved in the run folder. Vision
providers may disagree or fail to locate the viewport. Calibration is skipped
for cropped viewports. Original full-resolution game images retain more detail.
Distant terrain with unresolved block textures, shaders, and occlusions can
prevent reliable extraction. A unique coordinate is not guaranteed.

## Biome and cloud searches

When block matching produces no candidates, NEXUS can ask the configured
vision providers to recheck an enlarged terrain crop for neighboring biome
hypotheses. This may make an additional API request per enabled provider.
If a provider fails during the zoom, a high-confidence single-provider
hypothesis can be used and is labeled as such.
SeedMapper samples the configured X/Z bounds using the configured world seed.
The search is bounded to 16,384 initial samples and refines a limited number
of transitions. Results are approximate leads and may miss boundaries.
The Evidence panel shows the sampling spacing and available leads.

CloudFinder can search a calibrated rectangular cloud mask. When providers
agree on a calibrated grid, differing cells are marked unknown. Clouds seen
along the horizon in an oblique screenshot do not establish a cloud-plane
mask or world Z alignment. Enlarging the image cannot recover missing geometry.
