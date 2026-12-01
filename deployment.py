"""Install the pinned demo assets once per cloud container."""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import tempfile
from urllib.parse import urlparse
from urllib.request import Request, urlopen
import zipfile

from filelock import FileLock


def sha256(path):
    with Path(path).open('rb') as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()


def install_archive(archive, root, config):
    """Verify the complete archive before installing any file."""
    root = Path(root).resolve()
    if sha256(archive) != config['sha256']:
        raise ValueError('Deployment asset checksum mismatch')
    with zipfile.ZipFile(archive) as bundle:
        members = bundle.infolist()
        if len({m.filename for m in members}) != len(members):
            raise ValueError('Duplicate archive members')
        if {m.filename for m in members} != set(config['files']):
            raise ValueError('Unexpected deployment archive contents')
        for member in members:
            path = PurePosixPath(member.filename)
            if (path.is_absolute() or '..' in path.parts or '\\' in member.filename
                    or ':' in member.filename or path.parts[0] not in ('data', 'models', 'assets')
                    or member.is_dir() or (member.external_attr >> 16) & 0o170000 == 0o120000):
                raise ValueError('Unsafe deployment archive path')
            if member.file_size != config['files'][member.filename]['size']:
                raise ValueError('Unexpected deployment file size')
        with tempfile.TemporaryDirectory(prefix='.asset-install-', dir=root) as temp:
            staging = Path(temp)
            for member in members:
                staged = staging / member.filename
                staged.parent.mkdir(parents=True, exist_ok=True)
                with bundle.open(member) as source, staged.open('wb') as target:
                    shutil.copyfileobj(source, target, 1024 * 1024)
                if sha256(staged) != config['files'][member.filename]['sha256']:
                    raise ValueError('Deployment file checksum mismatch')
            for member in members:
                target = root / member.filename
                if not target.resolve().is_relative_to(root):
                    raise ValueError('Unsafe deployment destination')
                target.parent.mkdir(parents=True, exist_ok=True)
                os.replace(staging / member.filename, target)
    marker = root / '.assets-ready'
    marker.write_text(config['sha256'], encoding='ascii')


def ensure_assets(root):
    root = Path(root).resolve()
    config = json.loads((root / 'deployment.json').read_text(encoding='utf-8'))
    with FileLock(str(root / '.deployment.lock'), timeout=600):
        marker = root / '.assets-ready'
        if (marker.exists() and marker.read_text(encoding='ascii') == config['sha256']
                and all((root / name).is_file() and (root / name).stat().st_size == meta['size']
                        for name, meta in config['files'].items())):
            return
        with tempfile.TemporaryDirectory(prefix='.asset-download-', dir=root) as temp:
            archive = Path(temp) / 'assets.zip'
            with archive.open('wb') as target:
                for part in config.get('parts', [config]):
                    url = urlparse(part['url'])
                    if url.scheme != 'https' or url.hostname != 'github.com' or '/releases/download/' not in url.path:
                        raise ValueError('Expected a pinned GitHub release asset URL')
                    request = Request(part['url'], headers={'User-Agent': 'EwhaBankDemo/1.0'})
                    received, digest = 0, hashlib.sha256()
                    with urlopen(request, timeout=120) as response:
                        if urlparse(response.url).scheme != 'https':
                            raise ValueError('Insecure asset redirect')
                        while chunk := response.read(1024 * 1024):
                            received += len(chunk)
                            if received > part['size']:
                                raise ValueError('Unexpected deployment segment size')
                            digest.update(chunk)
                            target.write(chunk)
                    if received != part['size'] or digest.hexdigest() != part['sha256']:
                        raise ValueError('Deployment segment checksum mismatch')
            if archive.stat().st_size != config['size']:
                raise ValueError('Incomplete deployment download')
            install_archive(archive, root, config)
