"""Build and stage a local OpenDLP bundle over one SSH connection. Never install."""
import argparse
import re
import subprocess
import sys
import uuid

import package


def stage(target, output_dir=None):
    if not re.fullmatch(r'[a-z_][a-z0-9_-]*@[a-zA-Z0-9][a-zA-Z0-9.-]*', target):
        raise ValueError('Use user@IPv4 or user@hostname, e.g. hao@opendlp.local')
    if output_dir is None:
        output_dir = package.ROOT / '.temp'
    archive = output_dir / f'opendlp-{uuid.uuid4().hex[:12]}.zip'
    digest, count = package.build(package.ROOT, archive)
    print(f'Bundle: {archive}\nFiles: {count}\nSHA256: {digest}', flush=True)

    # The target is an argv element, never part of the remote shell program.
    # No PTY: the archive must reach cat byte-for-byte, including on Windows.
    remote = f"""set -eu
umask 077
test "$(id -u)" -ne 0 && grep -aq 'Raspberry Pi' /proc/device-tree/model || {{
    echo 'Expected a Raspberry Pi and a non-root account.' >&2
    exit 1
}}
stage=$(mktemp -d "$HOME/wise-stage.XXXXXXXX")
printf 'Stage: %s\\n' "$stage"
cd "$stage"
cat > release.zip
printf '%s  release.zip\\n' '{digest}' | sha256sum -c -
test ! -e bundle
python3 -m zipfile -e release.zip bundle
printf 'STAGE OK: %s/bundle\\n' "$stage"
"""
    with archive.open('rb') as stream:
        subprocess.run(['ssh', '-T', '-o', 'StrictHostKeyChecking=yes', target, remote],
                       stdin=stream, check=True)
    print(f'Next: ssh {target}\nNo installation or service changes made.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('target', help='Previously verified SSH destination, e.g. hao@opendlp.local')
    try:
        stage(parser.parse_args().target)
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        reason = f'SSH exited with code {exc.returncode}' if isinstance(exc, subprocess.CalledProcessError) else str(exc)
        sys.exit(f'STAGE FAILED: {reason}. Check destination and transfer. Do not install from an incomplete stage.')
