#!/usr/bin/env python3
"""Shared helpers for the self-contained GNOME snapshot (Python stdlib only)."""
import hashlib
import json
import os
from pathlib import Path
import posixpath
import subprocess
import tarfile
from urllib.parse import quote, unquote, urlparse

TOKEN = '@GNOME_HOME@'
SNAPSHOT_VERSION = 2
USER_PREFIXES = ('.config/', '.local/', '.icons/',
                 '.var/app/io.github.granafilo.ThemeManager/')
SYSTEM_PREFIX = 'etc/'
REQUIRED_FILES = (
    'manifest.json',
    'settings.dconf',
    'packages.txt',
    'optional-packages.txt',
    'flatpaks.txt',
    'SHA256SUMS',
)
SNAPSHOT_FILES = REQUIRED_FILES + ('INVENTORY.md',)
CHECKSUMMED_FILES = tuple(name for name in SNAPSHOT_FILES if name != 'SHA256SUMS')
ASSET_CACHE_PATTERNS = (
    '/mimeinfo.cache',
    '/intent.cache',
    '/.cache/',
    '/__pycache__/',
    '/.gnome-restore-',
    '/.dotfiles-backup-',
)
EXCLUDED_SUFFIXES = ('.pyc', '.pyo', '.tmp', '.swp')


def run(*args, **kwargs):
    return subprocess.check_output(args, text=True, **kwargs).strip()


def human_size(value):
    value = float(value)
    for unit in ('B', 'KiB', 'MiB', 'GiB', 'TiB'):
        if value < 1024 or unit == 'TiB':
            return f'{value:.1f} {unit}' if unit != 'B' else f'{int(value)} B'
        value /= 1024
    return f'{value:.1f} TiB'


def sha256_file(path):
    with open(path, 'rb') as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()


def load_manifest(root):
    return json.loads((Path(root) / 'manifest.json').read_text())


class Dconf:
    """Ordered dconf text representation that never rewrites GVariant values."""

    def __init__(self):
        self.sections = {}

    @classmethod
    def parse(cls, text):
        result = cls()
        section = None
        for raw in text.splitlines():
            line = raw.strip()
            if not line or line.startswith('#'):
                continue
            if line.startswith('[') and line.endswith(']'):
                section = line[1:-1].strip('/')
                result.sections.setdefault(section, {})
            elif '=' in line and section is not None:
                key, value = line.split('=', 1)
                result.sections[section][key.strip()] = value.strip()
        return result

    def copy(self):
        other = Dconf()
        other.sections = {section: dict(values) for section, values in self.sections.items()}
        return other

    def has_section(self, section):
        return section.strip('/') in self.sections

    def set(self, section, key, value):
        self.sections.setdefault(section.strip('/'), {})[key] = value

    def get(self, section, key, default=None):
        return self.sections.get(section.strip('/'), {}).get(key, default)

    def key_count(self):
        return sum(len(values) for values in self.sections.values())

    def select(self, predicate):
        result = Dconf()
        for section, values in self.sections.items():
            if predicate(section):
                result.sections[section] = dict(values)
        return result

    def erase(self, predicate):
        self.sections = {
            section: values for section, values in self.sections.items()
            if not predicate(section)
        }

    def text(self):
        chunks = []
        for section, values in self.sections.items():
            chunks.append('[' + section + ']')
            for key, value in values.items():
                chunks.append(key + '=' + value)
            chunks.append('')
        return '\n'.join(chunks)

    def write(self, path):
        Path(path).write_text(self.text())


def portable(text, home):
    uri_home = 'file://' + quote(str(home))
    text = text.replace(uri_home, 'file://' + TOKEN)
    return text.replace(str(home), TOKEN)


def unportable(text, home):
    token_uri = 'file://' + TOKEN
    token_uri_quoted = 'file://' + quote(TOKEN)
    uri_home = 'file://' + quote(str(home))
    text = text.replace(token_uri_quoted, uri_home)
    text = text.replace(token_uri, uri_home)
    escaped = str(home).replace('\\', '\\\\').replace("'", "\\'")
    return text.replace(TOKEN, escaped)


def parse_dconf_dump(text, prefix):
    """Turn `dconf dump PREFIX` output into fully qualified sections."""
    base = prefix.strip('/')
    result = Dconf()
    section = None
    for raw in text.splitlines():
        if raw.startswith('[') and raw.endswith(']'):
            relative = raw[1:-1].strip('/')
            section = base if relative in ('',) else (
                base + '/' + relative if base else relative)
            result.sections.setdefault(section, {})
        elif '=' in raw and section is not None:
            key, value = raw.split('=', 1)
            result.sections[section][key] = value
    return result


def safe_archive_prefix(archive_name):
    return SYSTEM_PREFIX if archive_name == 'system.tar.gz' else USER_PREFIXES


def archive_filter(member, source_root=None):
    name = member.name.replace(os.sep, '/')
    if any(pattern in '/' + name for pattern in ASSET_CACHE_PATTERNS):
        return None
    if name.startswith('/') or '..' in Path(name).parts:
        raise ValueError(f'Unsafe archive member: {name}')
    if any(name.endswith(suffix) for suffix in EXCLUDED_SUFFIXES):
        return None
    member.uid = member.gid = 0
    member.uname = member.gname = ''
    if member.issym() and source_root is not None:
        home = str(Path(source_root))
        if member.linkname == home:
            member.linkname = os.path.relpath('.', posixpath.dirname(name))
        elif member.linkname.startswith(home + '/'):
            destination = member.linkname[len(home) + 1:]
            member.linkname = os.path.relpath(destination, posixpath.dirname(name))
    if member.issym() or member.islnk():
        try:
            _validate_link(name, member.linkname, member.islnk())
        except ValueError:
            return None
    return member


def _validate_link(name, linkname, is_hardlink):
    base = posixpath.dirname(name) if not is_hardlink else ''
    target = posixpath.normpath(posixpath.join(base, linkname))
    if posixpath.isabs(linkname):
        raise ValueError(f'Archive link is absolute: {name} -> {linkname}')
    if target == '..' or target.startswith('../'):
        raise ValueError(f'Archive link escapes snapshot: {name} -> {linkname}')


def verify_snapshot(root, verify_checksums=True):
    root = Path(root)
    for relative in REQUIRED_FILES:
        if not (root / relative).is_file():
            raise ValueError(f'Missing snapshot file: {relative}')
    manifest = load_manifest(root)
    if manifest.get('snapshot_version') != SNAPSHOT_VERSION:
        raise ValueError('Unsupported snapshot manifest version')
    if verify_checksums:
        checksums = {}
        for line in (root / 'SHA256SUMS').read_text().splitlines():
            if not line.strip():
                continue
            expected, relative = line.split('  ', 1)
            if relative.startswith('/') or '..' in Path(relative).parts:
                raise ValueError(f'Invalid checksum path: {relative}')
            checksums[relative] = expected
        for relative in CHECKSUMMED_FILES:
            if relative in checksums or not (root / relative).exists():
                continue
            raise ValueError(f'Unchecksummed snapshot file: {relative}')
        for relative, expected in checksums.items():
            path = root / relative
            if not path.resolve().is_relative_to(root.resolve()):
                raise ValueError(f'Checksum path escapes snapshot: {relative}')
            if not path.is_file():
                raise ValueError(f'Checksummed file missing: {relative}')
            if sha256_file(path) != expected:
                raise ValueError(f'Checksum mismatch: {relative}')
    archives = manifest.get('archives', [])
    if len(set(archives)) != len(archives):
        raise ValueError('Duplicate archives in manifest')
    for name in archives:
        path = root / 'assets' / name
        if not path.is_file():
            raise ValueError(f'Missing archive: {name}')
        prefixes = safe_archive_prefix(name)
        seen = set()
        with tarfile.open(path) as archive:
            for member in archive:
                member_name = member.name
                if member_name.startswith('/') or '..' in Path(member_name).parts:
                    raise ValueError(f'Unsafe archive path: {member_name}')
                if not member_name.startswith(prefixes):
                    raise ValueError(f'Unexpected archive path: {member_name}')
                if not (member.isfile() or member.isdir() or member.issym() or member.islnk()):
                    raise ValueError(f'Unsupported archive entry: {member_name}')
                if member_name in seen:
                    raise ValueError(f'Duplicate archive entry: {member_name}')
                seen.add(member_name)
                if member.issym() or member.islnk():
                    _validate_link(member_name, member.linkname, member.islnk())
        if not manifest.get('archive_stats', {}).get(name):
            raise ValueError(f'Missing archive statistics: {name}')
    targets = manifest.get('targets', [])
    if len(set(targets)) != len(targets):
        raise ValueError('Duplicate restore targets')
    for target in targets:
        if target.startswith('/') or '..' in Path(target).parts:
            raise ValueError(f'Unsafe restore target: {target}')
        if not target.startswith(USER_PREFIXES):
            raise ValueError(f'Restore target outside home: {target}')
    return manifest


def extract_snapshot(root, destination, manifest):
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=False)
    for name in manifest['archives']:
        with tarfile.open(Path(root) / 'assets' / name) as archive:
            archive.extractall(destination, filter='data')
    return destination


def archive_size_info(path):
    compressed = path.stat().st_size
    extracted = 0
    with tarfile.open(path) as archive:
        for member in archive:
            extracted += max(member.size, 0)
    return compressed, extracted


def render_checksums(root):
    lines = []
    for relative in CHECKSUMMED_FILES:
        path = Path(root) / relative
        if path.exists():
            lines.append(sha256_file(path) + '  ' + relative)
    for path in sorted((Path(root) / 'assets').glob('*.tar.gz')):
        lines.append(sha256_file(path) + '  assets/' + path.name)
    return ''.join(line + '\n' for line in lines)


def wallpapers_in_settings(settings):
    uris = set()
    for values in settings.sections.values():
        for key, value in values.items():
            if 'picture-uri' not in key and 'background-image' not in key:
                continue
            for token in value.split("'")[1::2]:
                if token.startswith('file://'):
                    uris.add(token)
    return uris


def uri_to_path(uri):
    parsed = urlparse(uri)
    if parsed.scheme != 'file':
        return None
    return Path(unquote(parsed.path))


def path_to_uri(path):
    return 'file://' + quote(str(path))
