"""Build an allowlisted, LF-normalized deployment bundle; never include runtime data."""
import argparse
import hashlib
import json
from pathlib import Path
import zipfile


ROOT = Path(__file__).resolve().parent.parent
TOP = {'README.md', 'CHANGELOG.md', 'LICENSE', 'VERSION'}
TYPES = {'src': {'.py', '.html', '.sh', '.service'},
         'deploy': {'.py', '.md', '.service'}, 'docs': {'.md'}}
EXCLUDED = {'__pycache__', 'control_data', 'simulation_data', '.venv', 'venv'}


def payload(root):
    result = {}
    for path in sorted(root.rglob('*')):
        relative = path.relative_to(root)
        if any(part in EXCLUDED or part.startswith('.') for part in relative.parts):
            continue
        # Keep regression tests in Git, not on the deployed Raspberry Pi.
        if relative.parts[0] in {'src', 'deploy'} and path.name.startswith('test_'):
            continue
        included = (len(relative.parts) == 1 and path.name in TOP) or (
            relative.parts[0] in TYPES and path.suffix in TYPES[relative.parts[0]])
        if not included or not path.is_file():
            continue
        if path.is_symlink() or any(p.is_symlink() for p in path.parents if p != root.parent):
            raise ValueError(f'Symlink not allowed: {relative}')
        data = path.read_bytes().replace(b'\r\n', b'\n')
        result[relative.as_posix()] = data
    for name in ['src/web_control.py', 'src/control.html', 'src/calibration_workflow.py',
                 'deploy/wise_deploy.py', 'deploy/dlp-control.service', 'VERSION', 'LICENSE']:
        if name not in result:
            raise ValueError(f'Missing required file: {name}')
    return result


def build(root, destination):
    files = payload(root)
    # Wire-format identifier: existing v0.2 updaters require this legacy value.
    # The display name is OpenDLP; changing this field would break upgrades.
    manifest = {'schema': 1, 'software': 'WISE DLP',
                'files': {name: hashlib.sha256(data).hexdigest() for name, data in files.items()}}
    destination.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive creation prevents accidentally overwriting a previous release.
    with zipfile.ZipFile(destination, 'x', zipfile.ZIP_DEFLATED) as archive:
        for name, data in files.items():
            archive.writestr(name, data)
        archive.writestr('manifest.json', json.dumps(manifest, indent=2) + '\n')
    return hashlib.sha256(destination.read_bytes()).hexdigest(), len(files)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    digest, count = build(ROOT, args.output.resolve())
    print(f'Bundle: {args.output.resolve()}\nFiles: {count}\nSHA256: {digest}')
