"""Prepare local GitHub OTA attachments. Never commits, pushes or publishes."""
import argparse
import json
from pathlib import Path
import sys
import zipfile

from package import ROOT, build


def prepare(directory):
    # Only locally installed project code is imported; no downloaded installer.
    sys.path.insert(0, str(ROOT/'src'))
    from ota_update import ASSET, INTEGRATION, validate_archive, version
    tag = (ROOT/'VERSION').read_text(encoding='utf-8').strip()
    version(tag)
    directory.mkdir(parents=True, exist_ok=False)
    archive = directory/ASSET
    digest, count = build(ROOT, archive)
    with zipfile.ZipFile(archive) as z:
        files = json.loads(z.read('manifest.json'))['files']
    baseline = {name: files[name] for name in INTEGRATION}
    validate_archive(archive.read_bytes(), digest, tag, baseline)
    with (directory/(ASSET + '.sha256')).open('x', encoding='ascii', newline='\n') as stream:
        stream.write(f'{digest}  {ASSET}\n')
    print(f'Prepared only; NOT published. Version: {tag}\nFiles: {count}\nDirectory: {directory}\nSHA256: {digest}')
    return digest


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path, required=True, help='New directory; existing directories are refused')
    args = parser.parse_args()
    prepare(args.output_dir.resolve())
