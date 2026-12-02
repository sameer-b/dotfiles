#!/usr/bin/env python3
"""Capture the running GNOME desktop without changing it (stdlib + system tools)."""
import argparse
import ast
import configparser
import datetime
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import xml.etree.ElementTree as ET

from snapshot import (
    ASSET_CACHE_PATTERNS, Dconf, SNAPSHOT_FILES, SNAPSHOT_VERSION,
    TOKEN,
    archive_filter, archive_size_info, human_size, parse_dconf_dump, path_to_uri,
    portable, render_checksums, run, uri_to_path, verify_snapshot,
    wallpapers_in_settings,
)

ROOT = Path(__file__).resolve().parent
HOME = Path.home()
SENSITIVE_KEY = re.compile(r'(password|passwd|secret|token|credential|private[-_]?key)', re.I)


def gsettings(*args, schemadir=None):
    command = ['gsettings']
    if schemadir:
        command += ['--schemadir', str(schemadir)]
    return run(*command, *args)


def gsettings_get(schema, key, schemadir=None):
    return gsettings('get', schema, key, schemadir=schemadir)


def parse_gsettings_value(value):
    try:
        return ast.literal_eval(value)
    except (ValueError, SyntaxError):
        return None


def schema_directories(extension_dirs):
    directories = []
    gsettings_path = os.environ.get('GSETTINGS_SCHEMA_DIR')
    if gsettings_path:
        directories.extend(Path(p) for p in gsettings_path.split(':'))
    directories.extend([
        HOME / '.local/share/glib-2.0/schemas',
        Path('/usr/local/share/glib-2.0/schemas'),
        Path('/usr/share/glib-2.0/schemas'),
    ])
    directories.extend(path / 'schemas' for path in extension_dirs if (path / 'schemas').is_dir())
    result = []
    for directory in directories:
        if directory.is_dir() and directory not in result:
            result.append(directory)
    return result


def read_schemas(extension_dirs):
    """Return schema records. Extension copies take priority over system copies."""
    schemas = {}
    for directory in schema_directories(extension_dirs):
        for xml in sorted(directory.glob('*.gschema.xml')):
            try:
                tree = ET.parse(xml)
            except ET.ParseError:
                continue
            for schema in tree.getroot().findall('schema'):
                identifier = schema.attrib.get('id')
                if not identifier or identifier in schemas:
                    continue
                keys = {key.attrib['name']: key for key in schema.findall('key') if 'name' in key.attrib}
                children = [
                    {'name': child.attrib['name'], 'schema': child.attrib['schema']}
                    for child in schema.findall('child')
                    if 'name' in child.attrib and 'schema' in child.attrib
                ]
                schemas[identifier] = {
                    'id': identifier,
                    'path': schema.attrib.get('path'),
                    'keys': keys,
                    'children': children,
                    'dir': directory,
                    'xml': xml.name,
                }
    return schemas


def capture_schema_instance(settings, info, path, instances):
    path = '/' + path.strip('/') + '/'
    try:
        output = gsettings('list-recursively', info['id'] + ':' + path, schemadir=info['dir'])
    except subprocess.CalledProcessError:
        return 0
    count = 0
    section = path.strip('/')
    for line in output.splitlines():
        parts = line.split(None, 2)
        if len(parts) != 3 or parts[0].split(':', 1)[0] != info['id']:
            continue
        settings.set(section, parts[1], portable(parts[2], HOME))
        count += 1
    if count:
        instances[(info['id'], path)] = {'schema': info['id'], 'path': path}
    return count


def capture_settings(schemas, extension_dirs):
    settings = Dconf()
    for prefix in ('/org/gnome/', '/org/gtk/'):
        dumped = parse_dconf_dump(run('dconf', 'dump', prefix), prefix)
        for section, values in dumped.sections.items():
            settings.sections.setdefault(section, {}).update(
                {key: portable(value, HOME) for key, value in values.items()})
    explicit_sections = set(settings.sections)

    schema_count = 0
    instances = {}
    visited_children = set()

    def capture_children(info, base_path):
        for child in info['children']:
            child_info = schemas.get(child['schema'])
            if not child_info or (info['id'], child['name']) in visited_children:
                continue
            visited_children.add((info['id'], child['name']))
            if child_info['path']:
                capture_children(child_info, child_info['path'])
                continue
            child_path = base_path + child['name'] + '/'
            capture_schema_instance(settings, child_info, child_path, instances)
            capture_children(child_info, child_path)

    for info in schemas.values():
        if not info['path'] or not info['path'].startswith(('/org/gnome/', '/org/gtk/')):
            continue
        section = info['path'].strip('/')
        try:
            output = gsettings('list-recursively', info['id'], schemadir=info['dir'])
        except subprocess.CalledProcessError:
            continue
        for line in output.splitlines():
            parts = line.split(None, 2)
            if len(parts) != 3 or parts[0].split(':', 1)[0] != info['id']:
                continue
            key = parts[1]
            if key not in info['keys']:
                continue
            settings.set(section, key, portable(parts[2], HOME))
        schema_count += 1
        capture_children(info, info['path'])

    fixed_sections = {
        info['path'].strip('/') for info in schemas.values()
        if info['path'] and info['path'].startswith(('/org/gnome/', '/org/gtk/'))
    }
    relocatable = [info for info in schemas.values() if not info['path']]
    for section, values in list(settings.sections.items()):
        if section in fixed_sections or not section.startswith(('org/gnome/', 'org/gtk/')):
            continue
        keys = set(values)
        if not keys:
            continue
        candidates = [info for info in relocatable if keys <= set(info['keys'])]
        if not candidates:
            continue
        last = section.rsplit('/', 1)[-1]

        def score(info):
            base = info['id'].replace('.', '/')
            return (
                last == info['id'].rsplit('.', 1)[-1],
                section.startswith(base),
                len(keys & set(info['keys'])),
            )

        candidates.sort(key=score, reverse=True)
        if len(candidates) > 1 and score(candidates[0]) == score(candidates[1]):
            continue
        capture_schema_instance(settings, candidates[0], section, instances)

    scrubbed = 0
    for section, values in settings.sections.items():
        for key in list(values):
            if SENSITIVE_KEY.search(key):
                del values[key]
                scrubbed += 1
    return settings, schema_count, sorted(instances.values(), key=lambda i: (i['schema'], i['path'])), scrubbed


def extension_directories():
    data_home = Path(os.environ.get('XDG_DATA_HOME', HOME / '.local/share'))
    data_dirs = os.environ.get('XDG_DATA_DIRS', '/usr/local/share:/usr/share').split(':')
    candidates = [data_home / 'gnome-shell/extensions']
    candidates += [Path(directory) / 'gnome-shell/extensions' for directory in data_dirs if directory]
    result = []
    seen = set()
    for parent in candidates:
        if not parent.is_dir():
            continue
        for directory in sorted(parent.iterdir()):
            if not directory.is_dir() or not (directory / 'metadata.json').is_file():
                continue
            if directory.name in seen:
                continue
            seen.add(directory.name)
            result.append(directory)
    return result


def capture_extensions(extension_dirs, settings):
    installed = {directory.name for directory in extension_dirs}
    enabled_value = settings.get('org/gnome/shell', 'enabled-extensions', '@as []')
    disabled_value = settings.get('org/gnome/shell', 'disabled-extensions', '@as []')
    enabled = parse_gsettings_value(enabled_value.removeprefix('@as ')) or []
    disabled = parse_gsettings_value(disabled_value.removeprefix('@as ')) or []
    disable_all = settings.get('org/gnome/shell', 'disable-user-extensions', 'false') == 'true'
    extensions = []
    for directory in extension_dirs:
        try:
            metadata = json.loads((directory / 'metadata.json').read_text())
        except (OSError, json.JSONDecodeError):
            metadata = {}
        uuid = directory.name
        schema_ids = []
        schema_dir = directory / 'schemas'
        if schema_dir.is_dir():
            for xml in schema_dir.glob('*.gschema.xml'):
                try:
                    for schema in ET.parse(xml).getroot().findall('schema'):
                        schema_ids.append(schema.attrib.get('id'))
                except ET.ParseError:
                    pass
        state = 'disabled'
        if uuid in enabled and uuid not in disabled and not disable_all:
            state = 'enabled'
        extensions.append({
            'uuid': uuid,
            'name': metadata.get('name', uuid),
            'description': metadata.get('description'),
            'version': metadata.get('version'),
            'shell_versions': metadata.get('shell-version', []),
            'url': metadata.get('url'),
            'settings_schema': metadata.get('settings-schema'),
            'enabled': state == 'enabled',
            'state': state,
            'path': str(directory),
            'user_installed': str(directory).startswith(str(HOME)),
            'schema_ids': sorted(set(filter(None, schema_ids))),
        })
    missing = sorted((set(enabled) | set(disabled)) - installed)
    return {
        'extensions': extensions,
        'enabled_extensions': [uuid for uuid in enabled if uuid in installed],
        'disabled_extensions': [uuid for uuid in disabled if uuid in installed],
        'disable_user_extensions': disable_all,
        'missing_extensions': missing,
    }


def capture_themes(settings):
    sources = []
    for parent in (HOME / '.local/share/themes', HOME / '.themes'):
        if parent.is_dir():
            sources.extend(sorted(p for p in parent.iterdir() if not p.name.startswith('.')))
    user_themes = {}
    for source in sources:
        user_themes.setdefault(source.name, source)

    gtk_theme = settings.get('org/gnome/desktop/interface', 'gtk-theme', "''").strip("'")
    wm_theme = settings.get('org/gnome/desktop/interface', 'window-theme', "''").strip("'")
    shell_theme = settings.get('org/gnome/shell/extensions/user-theme', 'name', "''").strip("'")
    gtk3_ini = HOME / '.config/gtk-3.0/settings.ini'
    ini_theme = None
    if gtk3_ini.is_file():
        parser = configparser.ConfigParser(interpolation=None, strict=False)
        parser.optionxform = str
        parser.read(gtk3_ini)
        ini_theme = parser.get('Settings', 'gtk-theme-name', fallback=None)
    system_names = {'adw-gtk3', 'adw-gtk3-dark', gtk_theme, wm_theme, shell_theme, ini_theme}
    system_themes = {}
    for name in sorted(filter(None, system_names)):
        source = Path('/usr/share/themes') / name
        if source.is_dir() and name not in user_themes:
            system_themes[name] = source
    return user_themes, system_themes, {
        'gtk': gtk_theme, 'window': wm_theme, 'shell': shell_theme,
        'gtk3_settings_ini': ini_theme,
    }


def resolve_icon_parents(themes):
    missing = set()
    for theme, source in themes.items():
        index = source / 'index.theme'
        if not index.is_file():
            continue
        parser = configparser.ConfigParser(interpolation=None, strict=False)
        parser.optionxform = str
        try:
            parser.read(index)
        except configparser.Error:
            continue
        for parent in (parser.get('Icon Theme', 'Inherits', fallback='') or '').split(','):
            parent = parent.strip()
            parent = parent.strip().strip('"').strip("'")
            if parent:
                missing.add(parent)
    return missing


def capture_icons():
    sources = []
    for parent in (HOME / '.local/share/icons', HOME / '.icons'):
        if parent.is_dir():
            sources.extend(sorted(p for p in parent.iterdir() if not p.name.startswith('.')))
    user_icons = {}
    for source in sources:
        user_icons.setdefault(source.name, source)
    system_icons = {}
    for parent in sorted(resolve_icon_parents(user_icons)):
        if parent in user_icons:
            continue
        for base in (Path('/usr/share/icons'), Path('/usr/local/share/icons')):
            candidate = base / parent
            if candidate.is_dir():
                system_icons[parent] = candidate
                break
    missing = sorted(resolve_icon_parents(user_icons) - set(user_icons) - set(system_icons))
    return user_icons, system_icons, missing


def parse_font_families(settings):
    families = []
    for section, key in (
        ('org/gnome/desktop/interface', 'font-name'),
        ('org/gnome/desktop/interface', 'document-font-name'),
        ('org/gnome/desktop/interface', 'monospace-font-name'),
        ('org/gnome/desktop/wm/preferences', 'titlebar-font'),
    ):
        value = settings.get(section, key, '')
        family = value.strip("'").rsplit(' ', 1)[0].strip()
        if family and family not in families:
            families.append(family)
    ghostty = HOME / '.config/ghostty/config'
    if ghostty.is_file():
        for line in ghostty.read_text(errors='replace').splitlines():
            line = line.strip()
            if line.startswith('font-family') and '=' in line:
                family = line.split('=', 1)[1].strip().strip('"')
                if family and family not in families:
                    families.append(family)
    return families


def fc_match(pattern):
    try:
        output = run('fc-match', '-f', '%{family}\t%{style}\t%{file}', pattern)
    except subprocess.CalledProcessError:
        return None
    parts = output.split('\t')
    if len(parts) != 3:
        return None
    return {'pattern': pattern, 'family': parts[0], 'style': parts[1], 'file': parts[2]}


def capture_fonts(settings):
    families = parse_font_families(settings)
    patterns = []
    for family in families:
        for style in ('Regular', 'Bold', 'Italic', 'Bold Italic'):
            patterns.append(f'{family}:style={style}')
    patterns.extend(['sans-serif', 'monospace', 'serif', 'emoji'])
    resolved = []
    files = {}
    for pattern in patterns:
        match = fc_match(pattern)
        if not match:
            continue
        resolved.append(match)
        if match['file'] and Path(match['file']).is_file():
            files.setdefault(Path(match['file']).name, Path(match['file']))
    user_fonts = []
    for parent in (HOME / '.local/share/fonts', HOME / '.fonts'):
        if not parent.is_dir():
            continue
        for path in sorted(parent.rglob('*')):
            if not path.is_file() or path.is_symlink():
                continue
            relative = path.relative_to(parent)
            if any(part.startswith('.') for part in relative.parts):
                continue
            if relative.parts and relative.parts[0] == 'gnome-snapshot':
                continue
            user_fonts.append((path, parent, relative))
    return {
        'families': families,
        'resolved': resolved,
        'system_files': files,
        'user_files': user_fonts,
    }


def parse_monitors():
    path = HOME / '.config/monitors.xml'
    if not path.is_file():
        return []
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError:
        return []
    monitors = []
    for configuration in root.findall('configuration'):
        for kind in ('logicalmonitor', 'disabled'):
            for entry in configuration.findall(kind):
                container = entry.find('monitor') if kind == 'logicalmonitor' else entry
                if container is None:
                    continue
                spec = container.find('monitorspec')
                if spec is None:
                    continue
                monitor = {
                    'connector': (spec.findtext('connector') or ''),
                    'vendor': (spec.findtext('vendor') or ''),
                    'product': (spec.findtext('product') or ''),
                    'serial': (spec.findtext('serial') or ''),
                    'disabled': kind == 'disabled',
                }
                mode = container.find('mode')
                if mode is not None:
                    for key in ('width', 'height', 'rate'):
                        value = mode.findtext(key)
                        if value:
                            monitor[key] = float(value) if key == 'rate' else int(value)
                scale = entry.findtext('scale')
                if scale:
                    monitor['scale'] = float(scale)
                if entry.findtext('primary') == 'yes':
                    monitor['primary'] = True
                monitors.append(monitor)
    unique = []
    for monitor in monitors:
        if monitor not in unique:
            unique.append(monitor)
    return unique


def parse_desktop_entries(path):
    entries = []
    if not path.is_dir():
        return entries
    for desktop in sorted(path.glob('*.desktop')):
        parser = configparser.ConfigParser(interpolation=None, strict=False)
        parser.optionxform = str
        try:
            parser.read(desktop)
        except configparser.Error as error:
            entries.append({'path': str(desktop), 'error': str(error)})
            continue
        exec_line = parser.get('Desktop Entry', 'Exec', fallback='')
        try_exec = parser.get('Desktop Entry', 'TryExec', fallback='')
        icon = parser.get('Desktop Entry', 'Icon', fallback='')
        command = None
        if exec_line:
            match = re.search(r'(?:^|[=;]\s*)([^\s;]+)', exec_line)
            if match:
                command = os.path.basename(match.group(1))
        entries.append({
            'path': str(desktop),
            'name': parser.get('Desktop Entry', 'Name', fallback=desktop.stem),
            'exec': exec_line,
            'try_exec': try_exec,
            'icon': icon,
            'missing_exec': bool(try_exec and not shutil.which(try_exec)
                                 and not Path(try_exec).exists()),
            'missing_icon': bool(icon and '/' in icon and not Path(icon).exists()),
        })
    return entries


def capture_flatpaks():
    try:
        listing = run('flatpak', 'list', '--app', '--columns=application,version,branch,origin,installation')
    except subprocess.CalledProcessError:
        listing = ''
    apps = []
    for line in listing.splitlines():
        if not line.strip():
            continue
        parts = line.split('\t')
        while len(parts) < 5:
            parts.append('')
        apps.append({
            'application': parts[0], 'version': parts[1], 'branch': parts[2],
            'origin': parts[3], 'installation': parts[4],
        })
    try:
        remotes = run('flatpak', 'remotes', '--columns=name,url')
    except subprocess.CalledProcessError:
        remotes = ''
    try:
        overrides = run('flatpak', 'override', '--user', '--show')
    except subprocess.CalledProcessError:
        overrides = ''
    return apps, remotes.splitlines(), overrides


def capture_services():
    try:
        listing = run('systemctl', '--user', 'list-unit-files', '--no-legend', '--no-pager')
    except subprocess.CalledProcessError:
        listing = ''
    units = []
    custom_root = HOME / '.config/systemd/user'
    for line in listing.splitlines():
        parts = line.split()
        if len(parts) < 2:
            continue
        name, state = parts[0], parts[1]
        candidate = custom_root / name
        path = candidate if candidate.exists() or candidate.is_symlink() else None
        units.append({'name': name, 'state': state, 'path': str(path) if path else None})
    custom = []
    if custom_root.is_dir():
        for path in sorted(custom_root.rglob('*')):
            if path.is_file() or path.is_symlink():
                custom.append({
                    'path': str(path),
                    'unit': path.name,
                    'target': os.readlink(path) if path.is_symlink() else None,
                })
    return units, custom


SYSTEM_ARCHIVE_PATHS = [
    (Path('/usr/share/glib-2.0/schemas'), 'etc/glib-2.0/schemas', '*.gschema.override'),
    (Path('/etc/glib-2.0/schemas'), 'etc/glib-2.0/schemas', '*.gschema.override'),
    (Path('/etc/environment.d'), 'etc/environment.d', '*'),
    (Path('/etc/dconf/db/gdm.d'), 'etc/dconf/db/gdm.d', '*'),
    (Path('/etc/gtk-3.0'), 'etc/gtk-3.0', '*'),
    (Path('/etc/gtk-4.0'), 'etc/gtk-4.0', '*'),
    (Path('/etc/fonts'), 'etc/fonts', 'local.conf'),
]
SYSTEM_ARCHIVE_FILES = [
    (Path('/etc/gdm/custom.conf'), 'etc/gdm/custom.conf'),
    (Path('/etc/environment'), 'etc/environment'),
    (Path('/etc/dconf/profile/gdm'), 'etc/dconf/profile/gdm'),
]


def sanitized_gdm(text):
    return re.sub(r'(?m)^\s*(AutomaticLoginEnable|AutomaticLogin)\s*=.*$',
                  r'# \1 not restored automatically', text)


def capture_system():
    overrides = []
    for directory, _, pattern in SYSTEM_ARCHIVE_PATHS[:2]:
        if directory.is_dir():
            for path in sorted(directory.glob(pattern)):
                overrides.append({'path': str(path), 'content': path.read_text(errors='replace')})
    gdm = Path('/etc/gdm/custom.conf')
    autostart = []
    for directory in (Path('/etc/xdg/autostart'), Path('/usr/share/applications')):
        if directory.is_dir():
            autostart.extend(sorted(path.name for path in directory.glob('*.desktop')))
    timezone = None
    try:
        timezone = run('timedatectl', 'show', '-p', 'Timezone', '--value')
    except subprocess.CalledProcessError:
        localtime = Path('/etc/localtime')
        if localtime.is_symlink():
            timezone = os.readlink(localtime).split('zoneinfo/', 1)[-1]
    power_profile = None
    try:
        power_profile = run('powerprofilesctl', 'get')
    except (FileNotFoundError, subprocess.CalledProcessError):
        pass
    foreign = set()
    try:
        foreign = set(run('pacman', '-Qqm').splitlines())
    except subprocess.CalledProcessError:
        pass
    return {
        'os_release': dict(
            line.split('=', 1) for line in Path('/etc/os-release').read_text().splitlines()
            if '=' in line and not line.startswith('#')),
        'kernel': platform.release(),
        'session_type': os.environ.get('XDG_SESSION_TYPE'),
        'desktop': os.environ.get('XDG_CURRENT_DESKTOP'),
        'timezone': timezone,
        'power_profile': power_profile,
        'gdm_custom_conf': sanitized_gdm(gdm.read_text(errors='replace')) if gdm.is_file() else None,
        'gschema_overrides': overrides,
        'xdg_autostart': autostart,
        'foreign_packages': sorted(foreign),
        'system_archive_paths': [
            {'source': str(path), 'target': target, 'pattern': pattern}
            for path, target, pattern in SYSTEM_ARCHIVE_PATHS
        ] + [{'source': str(path), 'target': target, 'pattern': None}
             for path, target in SYSTEM_ARCHIVE_FILES],
    }


def bundle(archive, source, arcname, stats, targets, dereference=False):
    archive.dereference = dereference
    if source.is_symlink():
        source = source.resolve()
    archive.add(source, arcname=arcname,
                filter=lambda member: archive_filter(member, HOME))
    targets.append(arcname)


def write_archive(staging_assets, name, entries, stats, targets):
    filename = name + '.tar.gz'
    path = staging_assets / filename
    with tarfile.open(path, 'w:gz', compresslevel=6) as archive:
        for source, arcname, dereference in entries:
            if source.exists() or source.is_symlink():
                bundle(archive, source, arcname, stats, targets, dereference)
    compressed, extracted = archive_size_info(path)
    stats[filename] = {'compressed': compressed, 'extracted': extracted}
    print('Captured', filename, human_size(compressed), flush=True)
    return filename


def capture_wallpapers(settings):
    backgrounds = HOME / '.local/share/backgrounds'
    entries = []
    if backgrounds.is_dir():
        for entry in sorted(backgrounds.iterdir()):
            if entry.name.startswith('.'):
                continue
            entries.append((entry, '.local/share/backgrounds/' + entry.name, False))
    remapped = {}
    extras = []
    referenced = set()
    for uri in sorted(wallpapers_in_settings(settings)):
        path = uri_to_path(uri)
        if path is None or not path.is_file():
            continue
        referenced.add(str(path))
        if path.is_relative_to(backgrounds):
            continue
        name = path.name
        destination = backgrounds / name
        if destination.exists():
            digest = hashlib_prefix(path)
            name = f'external-{digest}-{name}'
        destination_rel = '.local/share/backgrounds/' + name
        extras.append((path, destination_rel, False))
        remapped[uri] = path_to_uri(HOME / destination_rel)
    if remapped:
        for values in settings.sections.values():
            for key, value in values.items():
                for old, new in remapped.items():
                    value = value.replace(old, new)
                values[key] = value
    return entries, extras, referenced, remapped


def hashlib_prefix(path):
    import hashlib
    with open(path, 'rb') as source:
        return hashlib.file_digest(source, 'sha256').hexdigest()[:8]


def theme_manager_files():
    config = HOME / '.config/gnome-theme-manager'
    entries = []
    targets = []
    if config.is_dir():
        entries.append((config, '.config/gnome-theme-manager', False))
        targets.append('.config/gnome-theme-manager')
    manifest_path = config / 'gtk4_manifest.json'
    backups = []
    if manifest_path.is_file():
        try:
            manifest = json.loads(manifest_path.read_text())
        except json.JSONDecodeError:
            manifest = {}
        for entry in manifest.get('entries', {}).values():
            backup = entry.get('backup')
            if not backup:
                continue
            source = Path(backup)
            if source.is_file():
                backups.append(source)
    if backups:
        for source in backups:
            entries.append((source, '.var/app/io.github.granafilo.ThemeManager/data/'
                            'gnome-theme-manager/backups/' + source.name, True))
    return entries, targets


def build_inventory(root, manifest, settings, archive_stats):
    lines = []
    add = lines.append
    add('# GNOME snapshot inventory')
    add('')
    add(f'- Captured: {manifest["captured_at"]}')
    add(f'- Source OS: {manifest["system"]["os_release"].get("PRETTY_NAME", "unknown")} '
        f'({manifest["system"]["os_release"].get("ID", "unknown")})')
    add(f'- GNOME Shell: {manifest["gnome_shell"]}')
    add(f'- Session: {manifest["system"].get("session_type") or "unknown"}')
    add(f'- Archives: {len(manifest["archives"])}')
    add(f'- Compressed size: {human_size(manifest["sizes"]["compressed"])}')
    add(f'- Estimated extracted size: {human_size(manifest["sizes"]["extracted"])}')
    add(f'- Captured settings keys: {manifest["settings_keys"]}')
    add(f'- Captured schemas: {manifest["schemas"]}')
    add(f'- Schema instances: {len(manifest["schema_instances"])}')
    add('')
    add('## Extensions')
    add('')
    add('| Extension | Version | State | Shell versions |')
    add('| --- | ---: | --- | --- |')
    for extension in manifest['extensions']:
        add(f'| {extension["name"]} (`{extension["uuid"]}`) | {extension.get("version") or "?"} | '
            f'{extension["state"]} | {", ".join(map(str, extension.get("shell_versions", []))) or "?"} |')
    if manifest['missing_extensions']:
        add('')
        add('Recorded but not installed: ' + ', '.join(manifest['missing_extensions']))
    add('')
    add('## Appearance')
    add('')
    add(f'- GTK theme: `{manifest["active_themes"]["gtk"]}`')
    add(f'- Shell theme: `{manifest["active_themes"]["shell"]}`')
    add(f'- Icon theme: `{manifest["active"]["icon_theme"]}`')
    add(f'- Cursor theme: `{manifest["active"]["cursor_theme"]}` at {manifest["active"]["cursor_size"]}px')
    add(f'- Wallpaper: `{manifest["active"]["wallpaper"]}`')
    add('')
    add('### GTK themes')
    add('')
    for name in sorted(manifest['themes']):
        add(f'- `{name}`')
    add('')
    add('### Icon and cursor themes')
    add('')
    for name in sorted(manifest['icons']):
        add(f'- `{name}`')
    if manifest['system_icons']:
        add('')
        add('Bundled inherited system icon themes: ' + ', '.join(f'`{name}`' for name in manifest['system_icons']))
    add('')
    add('### Wallpapers')
    add('')
    for name in sorted(manifest['wallpapers']):
        add(f'- `{name}`')
    add('')
    add('## Fonts')
    add('')
    add(f'- Configured families: {", ".join(f"`{family}`" for family in manifest["fonts"]["families"])}')
    for match in manifest['fonts']['resolved']:
        add(f'- `{match["pattern"]}` -> {match["family"]} ({match["style"]}) `{match["file"]}`')
    add('')
    add('## Monitor configuration')
    add('')
    for monitor in manifest['monitors']:
        if monitor.get('disabled'):
            add(f'- Disabled: {monitor["connector"]} {monitor["vendor"]} {monitor["product"]} {monitor["serial"]}')
        else:
            add(f'- {monitor["connector"]} {monitor["vendor"]} {monitor["product"]} '
                f'{monitor.get("width", "?")}x{monitor.get("height", "?")} '
                f'@ {monitor.get("rate", "?")} Hz, scale {monitor.get("scale", "?")}'
                + (', primary' if monitor.get('primary') else ''))
    add('')
    add('## Captured configuration paths')
    add('')
    for target in manifest['targets']:
        add(f'- `~/{target}`')
    add('')
    add('## Packages')
    add('')
    add('Required:')
    add('')
    for package, version in manifest['packages']:
        add(f'- `{package}` {version}')
    if manifest['optional_packages']:
        add('')
        add('Optional (installed with `--with-apps`):')
        add('')
        for package, version in manifest['optional_packages']:
            add(f'- `{package}` {version}')
    add('')
    add('## Flatpak applications')
    add('')
    if not manifest['flatpaks']:
        add('None captured.')
    for app in manifest['flatpaks']:
        add(f'- `{app["application"]}` {app["version"]} ({app["branch"]}, {app["origin"]}, {app["installation"]})')
    add('')
    add('## User services')
    add('')
    custom_services = [unit for unit in manifest['user_services']['custom']]
    if not custom_services:
        add('No custom desktop-related user services were captured for restoration.')
    for service in custom_services:
        add(f'- `{service["path"]}`')
    add('')
    add('## System-level customization')
    add('')
    add(f'- Timezone: {manifest["system"].get("timezone") or "unknown"}')
    add(f'- Power profile: {manifest["system"].get("power_profile") or "unknown"}')
    add('- Captured for optional `--system-settings` restoration:')
    for item in manifest['system']['system_archive_paths']:
        add(f'  - `{item["source"]}`')
    add('')
    add('## Storage and portability')
    add('')
    add('- Assets are bundled in this repository; no theme, icon, extension, or font downloads are required.')
    add('- Settings are stored in `settings.dconf` with the source home replaced by `@GNOME_HOME@`.')
    add('- Archives use HOME-relative paths and internal relative symlinks.')
    add('- Extension preferences are restored into dconf and generated as schema defaults where GSettings supports it.')
    add('- Relocatable GSettings schemas cannot carry per-instance defaults; their values remain in dconf.')
    add('')
    add('## Known omissions and limitations')
    add('')
    for item in manifest['known_omissions']:
        add(f'- {item}')
    add('')
    return '\n'.join(lines)


def package_versions(names):
    result = []
    for name in names:
        try:
            output = subprocess.check_output(
                ['pacman', '-Q', name], text=True, stderr=subprocess.DEVNULL).strip()
            result.append(tuple(output.rsplit(' ', 1)))
        except subprocess.CalledProcessError:
            result.append((name, 'not installed'))
    return result


def read_package_file(path):
    if not path.is_file():
        return []
    return [line.strip() for line in path.read_text().splitlines()
            if line.strip() and not line.lstrip().startswith('#')]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--preview', action='store_true',
                        help='validate and show changes without replacing the snapshot')
    parser.add_argument('--root', type=Path, default=ROOT,
                        help='snapshot directory to write (default: this directory)')
    args = parser.parse_args()
    root = args.root.resolve()
    if run('uname', '-s') != 'Linux' or 'GNOME' not in os.environ.get('XDG_CURRENT_DESKTOP', '').upper():
        raise SystemExit('Capture must run as the desktop user in GNOME on Linux.')

    staging = Path(tempfile.mkdtemp(prefix='.capture-staging-', dir=root))
    assets = staging / 'assets'
    assets.mkdir()
    archive_stats = {}
    archives = []
    targets = []
    repo_managed = ['.config/ghostty/config', '.config/fastfetch',
                    '.local/bin/ghostty-init', '.local/bin/catfetch']

    extension_dirs = extension_directories()
    schemas = read_schemas(extension_dirs)
    settings, schema_count, instances, scrubbed = capture_settings(schemas, extension_dirs)
    extension_info = capture_extensions(extension_dirs, settings)

    user_themes, system_themes, active_themes = capture_themes(settings)
    for index, (name, source) in enumerate(sorted(user_themes.items())):
        archives.append(write_archive(assets, f'themes-{index:03d}',
                                      [(source, f'.local/share/themes/{name}', False)],
                                      archive_stats, targets))
    if system_themes:
        system_entries = [(source, f'.local/share/themes/{name}', False)
                          for name, source in sorted(system_themes.items())]
        archives.append(write_archive(assets, 'system-themes', system_entries,
                                      archive_stats, targets))

    user_icons, system_icons, missing_icon_parents = capture_icons()
    for index, (name, source) in enumerate(sorted(user_icons.items())):
        archives.append(write_archive(assets, f'icons-{index:03d}',
                                      [(source, f'.local/share/icons/{name}', False)],
                                      archive_stats, targets))
    if system_icons:
        system_icon_entries = [(source, f'.local/share/icons/{name}', False)
                               for name, source in sorted(system_icons.items())]
        archives.append(write_archive(assets, 'system-icons', system_icon_entries,
                                      archive_stats, targets))

    extension_entries = [(directory, '.local/share/gnome-shell/extensions/' + directory.name, False)
                         for directory in extension_dirs]
    if extension_entries:
        archives.append(write_archive(assets, 'extensions', extension_entries,
                                      archive_stats, targets))

    config_entries = []
    config_paths = [
        '.config/gtk-2.0', '.config/gtk-3.0', '.config/gtk-4.0', '.gtkrc-2.0',
        '.config/qt5ct', '.config/qt6ct', '.config/Kvantum', '.config/xsettingsd',
        '.config/fontconfig', '.config/environment.d',
        '.config/gnome-theme-manager', '.config/gnome-background-properties',
        '.local/share/applications', '.local/share/desktop-directories',
        '.local/share/gnome-background-properties', '.local/share/icons/hicolor',
        '.config/mimeapps.list', '.config/monitors.xml', '.icons/default',
        '.config/autostart', '.config/systemd/user', '.local/share/flatpak/overrides',
        '.config/ghostty', '.config/fastfetch',
    ]
    if (HOME / '.Xresources').is_file():
        config_paths.append('.Xresources')
    for relative in config_paths:
        path = HOME / relative
        if not path.exists():
            continue
        if relative == '.config/ghostty':
            for entry in sorted(path.iterdir()):
                config_entries.append((entry.resolve(), relative + '/' + entry.name, True))
        elif relative == '.config/gnome-theme-manager':
            entries, extra_targets = theme_manager_files()
            config_entries.extend(entries)
            targets.extend(extra_targets)
        else:
            config_entries.append((path, relative, False))
    if config_entries:
        archives.append(write_archive(assets, 'config', config_entries,
                                      archive_stats, targets))

    background_entries, background_extras, referenced_wallpapers, remapped = capture_wallpapers(settings)
    for index, (source, destination, dereference) in enumerate(background_entries):
        archives.append(write_archive(assets, f'background-{index:03d}',
                                      [(source, destination, dereference)],
                                      archive_stats, targets))
    if background_extras:
        archives.append(write_archive(assets, 'background-extra', background_extras,
                                      archive_stats, targets))

    font_info = capture_fonts(settings)
    font_entries = [(Path(source), '.local/share/fonts/gnome-snapshot/' + name, True)
                    for name, source in sorted(font_info['system_files'].items())]
    if font_entries:
        archives.append(write_archive(assets, 'fonts', font_entries,
                                      archive_stats, targets))
    user_font_entries = [(path, '.local/share/fonts/' + relative.as_posix(), True)
                         for path, parent, relative in font_info['user_files']]
    if user_font_entries:
        archives.append(write_archive(assets, 'fonts-user', user_font_entries,
                                      archive_stats, targets))

    system_entries = []
    for directory, target, pattern in SYSTEM_ARCHIVE_PATHS:
        if not directory.is_dir():
            continue
        for path in sorted(directory.glob(pattern)):
            if path.is_file():
                system_entries.append((path, target + '/' + path.name, False))
    for path, target in SYSTEM_ARCHIVE_FILES:
        if path.is_file():
            system_entries.append((path, target, False))
    if system_entries:
        archives.append(write_archive(assets, 'system', system_entries,
                                      archive_stats, []))

    flatpaks, remotes, flatpak_overrides = capture_flatpaks()
    user_services, custom_services = capture_services()
    system = capture_system()
    monitors = parse_monitors()
    applications = parse_desktop_entries(HOME / '.local/share/applications')
    autostart_entries = parse_desktop_entries(HOME / '.config/autostart')

    required_packages = read_package_file(root / 'packages.txt')
    optional_packages = read_package_file(root / 'optional-packages.txt')
    package_records = package_versions(required_packages)
    optional_records = package_versions(optional_packages)

    generated_targets = list(dict.fromkeys(targets))
    settings_path = staging / 'settings.dconf'
    settings.write(settings_path)
    (staging / 'packages.txt').write_text((root / 'packages.txt').read_text() if (root / 'packages.txt').exists()
                                          else '\n'.join(required_packages) + '\n')
    (staging / 'optional-packages.txt').write_text(
        (root / 'optional-packages.txt').read_text() if (root / 'optional-packages.txt').exists()
        else '\n'.join(optional_packages) + '\n')
    flatpak_lines = ['# application\tversion\tbranch\torigin\tinstallation']
    flatpak_lines += ['\t'.join(app[key] for key in ('application', 'version', 'branch', 'origin', 'installation'))
                      for app in flatpaks]
    (staging / 'flatpaks.txt').write_text('\n'.join(flatpak_lines) + '\n')

    total_compressed = sum(info['compressed'] for info in archive_stats.values())
    total_extracted = sum(info['extracted'] for info in archive_stats.values())
    font_manifest = {
        'families': font_info['families'],
        'resolved': font_info['resolved'],
        'system_files': {name: str(path) for name, path in font_info['system_files'].items()},
        'user_files': [[str(path), str(parent), relative.as_posix()]
                       for path, parent, relative in font_info['user_files']],
    }
    manifest = {
        'snapshot_version': SNAPSHOT_VERSION,
        'captured_at': datetime.datetime.now(datetime.timezone.utc).isoformat(),
        'gnome_shell': run('gnome-shell', '--version').split()[-1],
        'mutter': run('mutter', '--version').split()[-1] if shutil.which('mutter') else None,
        'source_home': str(HOME),
        'home_token': TOKEN,
        'desktop': os.environ.get('XDG_CURRENT_DESKTOP'),
        'schemas': schema_count,
        'settings_keys': settings.key_count(),
        'schema_instances': instances,
        'scrubbed_sensitive_keys': scrubbed,
        'extensions': extension_info['extensions'],
        'enabled_extensions': extension_info['enabled_extensions'],
        'disabled_extensions': extension_info['disabled_extensions'],
        'disable_user_extensions': extension_info['disable_user_extensions'],
        'missing_extensions': extension_info['missing_extensions'],
        'active_themes': active_themes,
        'themes': sorted(user_themes),
        'system_themes': sorted(system_themes),
        'icons': sorted(user_icons),
        'system_icons': sorted(system_icons),
        'missing_icon_parents': missing_icon_parents,
        'wallpapers': [destination.rsplit('/', 1)[-1] for _, destination, _ in background_entries]
                      + [destination.rsplit('/', 1)[-1] for _, destination, _ in background_extras],
        'referenced_wallpapers': sorted(referenced_wallpapers),
        'wallpaper_remap': remapped,
        'fonts': font_manifest,
        'monitors': monitors,
        'active': {
            'gtk_theme': settings.get('org/gnome/desktop/interface', 'gtk-theme', '').strip("'"),
            'icon_theme': settings.get('org/gnome/desktop/interface', 'icon-theme', '').strip("'"),
            'cursor_theme': settings.get('org/gnome/desktop/interface', 'cursor-theme', '').strip("'"),
            'cursor_size': settings.get('org/gnome/desktop/interface', 'cursor-size', ''),
            'wallpaper': settings.get('org/gnome/desktop/background', 'picture-uri', '').strip("'"),
            'color_scheme': settings.get('org/gnome/desktop/interface', 'color-scheme', '').strip("'"),
            'accent_color': settings.get('org/gnome/desktop/interface', 'accent-color', '').strip("'"),
        },
        'targets': generated_targets,
        'repo_managed_targets': repo_managed,
        'archives': archives,
        'archive_stats': archive_stats,
        'sizes': {'compressed': total_compressed, 'extracted': total_extracted},
        'packages': package_records,
        'optional_packages': optional_records,
        'flatpaks': flatpaks,
        'flatpak_remotes': remotes,
        'flatpak_overrides': flatpak_overrides,
        'user_services': {'units': user_services, 'custom': custom_services},
        'system': system,
        'desktop_entries': applications,
        'autostart_entries': autostart_entries,
        'known_omissions': [
            'Browser cookies, passwords, tokens, keyrings, SSH/GPG keys, Wi-Fi/VPN credentials, shell history, and application data are not captured.',
            'Installed games and personal documents/photographs are not captured; Steam launcher metadata is included.',
            'System packages are installed from configured repositories at current versions; exact source package versions may not be reproducible.',
            'GDM automatic login and authentication policy are not re-enabled by restoration.',
            'Extension updates may replace generated schema-default overrides; rerun the installer after updating extensions.',
            'Relocatable GSettings schemas cannot have per-instance schema defaults; their values are preserved in dconf only.',
            'Flatpak sandbox access is validated from host-visible paths only when a real Flatpak sandbox test is unavailable.',
            'Symlinks pointing outside the home directory are not bundled; service enablement links may need recreation.',
        ],
        'extension_default_limitations': [
            'GSettings schema overrides apply schema-wide defaults, not per-instance defaults for relocatable schemas.',
            'Extensions that implement a custom reset action instead of GSettings reset may not honor the generated defaults.',
        ],
    }
    (staging / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    inventory = build_inventory(staging, manifest, settings, archive_stats)
    (staging / 'INVENTORY.md').write_text(inventory + '\n')
    (staging / 'SHA256SUMS').write_text(render_checksums(staging))

    verify_snapshot(staging)
    if args.preview:
        old_settings = Dconf.parse((root / 'settings.dconf').read_text()) if (root / 'settings.dconf').is_file() else Dconf()
        old_keys = {(s, k) for s, v in old_settings.sections.items() for k in v}
        new_keys = {(s, k) for s, v in settings.sections.items() for k in v}
        print()
        print('Preview (snapshot unchanged):')
        print(f'  settings keys: {len(old_keys)} -> {len(new_keys)} '
              f'(+{len(new_keys - old_keys)}, -{len(old_keys - new_keys)})')
        old_manifest = json.loads((root / 'manifest.json').read_text()) if (root / 'manifest.json').is_file() else {}
        old_extensions = {e['uuid']: e.get('version') for e in old_manifest.get('extensions', [])}
        new_extensions = {e['uuid']: e.get('version') for e in extension_info['extensions']}
        print(f'  extensions: {len(old_extensions)} -> {len(new_extensions)}')
        print(f'  archives: {len(old_manifest.get("archives", []))} -> {len(archives)}')
        print(f'  compressed size: {human_size(total_compressed)}')
        shutil.rmtree(staging)
        return

    old_assets = root / f'.assets-old-{os.getpid()}'
    old_meta = root / f'.meta-old-{os.getpid()}'
    old_meta.mkdir()
    try:
        for name in SNAPSHOT_FILES:
            if (root / name).exists():
                shutil.copy2(root / name, old_meta / name)
        if (root / 'assets').exists():
            (root / 'assets').rename(old_assets)
        (staging / 'assets').rename(root / 'assets')
        for name in SNAPSHOT_FILES:
            (staging / name).replace(root / name)
        verify_snapshot(root)
    except BaseException:
        if old_assets.exists():
            shutil.rmtree(root / 'assets', ignore_errors=True)
            old_assets.rename(root / 'assets')
        for name in SNAPSHOT_FILES:
            if (old_meta / name).exists():
                shutil.copy2(old_meta / name, root / name)
        raise
    finally:
        shutil.rmtree(staging, ignore_errors=True)
        shutil.rmtree(old_meta, ignore_errors=True)
        if old_assets.exists():
            shutil.rmtree(old_assets, ignore_errors=True)

    print(f'Captured {schema_count} schemas, {settings.key_count()} settings, '
          f'{len(extension_info["extensions"])} extensions, {len(archives)} archives '
          f'({human_size(total_compressed)} compressed, ~{human_size(total_extracted)} extracted).')
    print(f'Known omissions: {len(manifest["known_omissions"])}; '
          f'sensitive keys skipped: {scrubbed}.')


if __name__ == '__main__':
    main()
