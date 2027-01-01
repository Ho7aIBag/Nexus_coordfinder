# Build with python -m PyInstaller --clean NEXUS.spec after prepare_bundle.py
from pathlib import Path
from PyInstaller.utils.hooks import collect_entry_point

root = Path(SPECPATH)
bundle = root / 'bundle_resources'
datas = [
    (str(root / 'LICENSE'), 'licenses'),
    (str(root / 'engines/CloudFinder/LICENSE'), 'licenses/CloudFinder'),
    (str(root / 'engines/CoordsFinder/LICENSE'), 'licenses/CoordsFinder'),
    (str(root / 'engines/SeedMapper/vendor/cubiomes/LICENSE'), 'licenses/Cubiomes'),
    (str(bundle / 'engines/CloudFinder/cf.py'), 'engines/CloudFinder'),
    (str(bundle / 'engines/CloudFinder/clouds.png'), 'engines/CloudFinder'),
    (str(bundle / 'engines/SeedMapper/seedmapper_engine.py'), 'engines/SeedMapper'),
]
keyring_datas, keyring_imports = collect_entry_point('keyring.backends')
datas += keyring_datas
binaries = [
    (str(p), str(p.parent.relative_to(bundle)))
    for directory in ('engines/CoordsFinder/bin', 'engines/SeedMapper/bin')
    for p in (bundle / directory).iterdir() if p.is_file()
]
a = Analysis([str(root / 'NEXUS.py')], pathex=[str(root)], binaries=binaries,
             datas=datas, hiddenimports=keyring_imports, hookspath=[], runtime_hooks=[],
             excludes=[], noarchive=False)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='NEXUS',
          debug=False, bootloader_ignore_signals=False, strip=False, upx=False,
          console=False)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name='NEXUS')
