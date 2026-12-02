#!/usr/bin/env python3
"""Validate, prepare, and verify the bundled GNOME snapshot."""
import argparse
import configparser
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

from snapshot import (
    Dconf, extract_snapshot, human_size, load_manifest, parse_dconf_dump,
    path_to_uri, unportable, uri_to_path, verify_snapshot,
)

ROOT = Path(__file__).resolve().parent
HOME = Path.home()

APPEARANCE_KEYS = {
    'org/gnome/desktop/interface': {
        'gtk-theme', 'icon-theme', 'cursor-theme', 'cursor-size', 'font-name',
        'document-font-name', 'monospace-font-name', 'text-scaling-factor',
        'color-scheme', 'accent-color', 'enable-animations',
    },
    'org/gnome/desktop/background': None,
    'org/gnome/desktop/screensaver': {
        'picture-uri', 'picture-options', 'primary-color', 'secondary-color',
        'color-shading-type',
    },
    'org/gnome/desktop/wm/preferences': {'titlebar-font', 'button-layout'},
    'org/gnome/shell/extensions/user-theme': None,
}
APPEARANCE_PREFIXES = (
    '.local/share/themes/', '.local/share/icons/', '.icons/',
    '.local/share/fonts/', '.local/share/backgrounds/',
    '.local/share/gnome-theme-manager/',
    '.var/app/io.github.granafilo.ThemeManager/',
)
EXTENSION_PREFIX = '.local/share/gnome-shell/extensions/'
REPO_MANAGED = {'.config/ghostty/config', '.config/fastfetch/config.jsonc'}


def gsettings(*args, schemadir=None, env=None):
    command = ['gsettings']
    if schemadir:
        command += ['--schemadir', str(schemadir)]
    return subprocess.check_output(command + list(args), text=True,
                                   env={**os.environ, **(env or {})}).strip()


def current_monitors():
    try:
        output = subprocess.check_output([
            'gdbus', 'call', '--session',
            '--dest', 'org.gnome.Mutter.DisplayConfig',
            '--object-path', '/org/gnome/Mutter/DisplayConfig',
            '--method', 'org.gnome.Mutter.DisplayConfig.GetCurrentState',
        ], text=True, stderr=subprocess.DEVNULL)
        monitors = set(re.findall(
            r"\(\('([^']*)', '([^']*)', '([^']*)', '([^']*)'\)", output))
        if monitors:
            return monitors
    except (FileNotFoundError, subprocess.CalledProcessError):
        pass
    path = HOME / '.config/monitors.xml'
    if not path.is_file():
        return set()
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError:
        return set()
    monitors = set()
    for spec in root.iter('monitorspec'):
        monitors.add((
            spec.findtext('connector') or '',
            spec.findtext('vendor') or '',
            spec.findtext('product') or '',
            spec.findtext('serial') or '',
        ))
    return monitors


def hardware_decision(manifest, skip_monitors):
    source = {
        (monitor.get('connector', ''), monitor.get('vendor', ''),
         monitor.get('product', ''), monitor.get('serial', ''))
        for monitor in manifest.get('monitors', [])
    }
    if skip_monitors:
        return True, 'disabled with --skip-monitors', source
    if os.environ.get('DOTFILES_GNOME_FORCE_MONITORS') == '1':
        return False, 'forced by DOTFILES_GNOME_FORCE_MONITORS', source
    if not source:
        return False, 'no captured monitor configuration', source
    destination = current_monitors()
    if not destination:
        return False, 'no destination monitor configuration detected', source
    if destination != source:
        return True, (
            'destination monitors differ from the captured hardware '
            f'(captured {sorted(source)}, found {sorted(destination)})'), source
    return False, 'destination monitors match the snapshot', source


def relocate_text(destination, manifest):
    source_home = manifest['source_home']
    for parent in (
        destination / '.config',
        destination / '.icons',
        destination / '.local/share/applications',
        destination / '.local/share/desktop-directories',
        destination / '.local/share/gnome-theme-manager',
        destination / '.local/share/flatpak/overrides',
        destination / '.local/share/gnome-background-properties',
        destination / '.var/app/io.github.granafilo.ThemeManager/data/gnome-theme-manager/backups',
    ):
        if not parent.exists():
            continue
        for path in parent.rglob('*'):
            if not path.is_file() or path.is_symlink():
                continue
            if path.stat().st_size > 2 * 1024 * 1024:
                continue
            try:
                text = path.read_text()
            except UnicodeDecodeError:
                continue
            updated = unportable(text, HOME)
            updated = updated.replace(source_home, str(HOME))
            if updated != text:
                path.write_text(updated)
    for path in (destination / '.Xresources', destination / '.gtkrc-2.0'):
        if path.is_file():
            text = path.read_text()
            path.write_text(unportable(text.replace(source_home, str(HOME)), HOME))


def filter_shell_state(settings, manifest):
    installed = {extension['uuid'] for extension in manifest['extensions']}
    section = 'org/gnome/shell'
    values = settings.sections.setdefault(section, {})
    for key, default in (('enabled-extensions', '@as []'),
                         ('disabled-extensions', '@as []'),
                         ('disable-user-extensions', 'false')):
        values.setdefault(key, default)
    enabled_items = [uuid for uuid in re.findall(r"'([^']+)'", values['enabled-extensions'])
                     if uuid in installed]
    disabled_items = [uuid for uuid in re.findall(r"'([^']+)'", values['disabled-extensions'])
                      if uuid in installed]
    values['enabled-extensions'] = (
        repr(enabled_items) if enabled_items else '@as []')
    values['disabled-extensions'] = (
        repr(disabled_items) if disabled_items else '@as []')


def filter_monitor_settings(settings, manifest, skipped):
    if not skipped:
        return []
    identifiers = set()
    for monitor in manifest.get('monitors', []):
        if monitor.get('vendor') and monitor.get('serial'):
            identifiers.add(f'{monitor["vendor"]}-{monitor["serial"]}')
    removed = []
    for section in list(settings.sections):
        if section != 'org/gnome/shell/extensions/dash-to-panel':
            continue
        for key, value in list(settings.sections[section].items()):
            if any(identifier in value for identifier in identifiers):
                removed.append(f'{section} {key}')
                del settings.sections[section][key]
    return removed


def extension_override(destination, manifest, settings):
    records = []
    limitations = []
    instances_by_schema = {}
    for instance in manifest.get('schema_instances', []):
        instances_by_schema.setdefault(instance['schema'], []).append(instance['path'])
    extensions_root = destination / '.local/share/gnome-shell/extensions'
    for schema_dir in sorted(extensions_root.glob('*/schemas')):
        definitions = {}
        for xml in sorted(schema_dir.glob('*.gschema.xml')):
            try:
                tree = ET.parse(xml)
            except ET.ParseError:
                continue
            for schema in tree.getroot().findall('schema'):
                identifier = schema.attrib.get('id')
                if not identifier:
                    continue
                definitions[identifier] = {
                    'path': schema.attrib.get('path'),
                    'keys': {key.attrib['name'] for key in schema.findall('key')},
                }
        groups = {}
        for identifier, info in definitions.items():
            if not info['path']:
                if any(settings.has_section(path.strip('/'))
                       for path in instances_by_schema.get(identifier, [])):
                    limitations.append(
                        f'{identifier}: relocatable schema defaults cannot be overridden; '
                        'instance values are preserved in dconf')
                continue
            section = info['path'].strip('/')
            if not settings.has_section(section):
                continue
            values = {key: value for key, value in settings.sections[section].items()
                      if key in info['keys']}
            if values:
                groups[identifier] = {'path': None, 'values': values}
        if not groups:
            continue
        override_path = schema_dir / 'zz-dotfiles-snapshot.gschema.override'
        override_path.write_text(''.join(
            '[' + identifier + ']\n' + ''.join(
                f'{key}={value}\n' for key, value in group['values'].items()) + '\n'
            for identifier, group in groups.items()))
        subprocess.run(['glib-compile-schemas', '--strict', str(schema_dir)], check=True)
        for identifier, group in groups.items():
            query = identifier if not group['path'] else identifier + ':' + group['path']
            actual = gsettings('list-recursively', query, schemadir=schema_dir,
                               env={'GSETTINGS_BACKEND': 'memory'})
            parsed = {}
            for line in actual.splitlines():
                parts = line.split(None, 2)
                if len(parts) == 3 and parts[0].split(':', 1)[0] == identifier:
                    parsed[parts[1]] = parts[2]
            for key, value in group['values'].items():
                if parsed.get(key) != value:
                    raise ValueError(
                        f'Generated default mismatch for {identifier}.{key}: '
                        f'expected {value!r}, got {parsed.get(key)!r}')
        records.append({
            'schema_dir': str(schema_dir),
            'groups': {identifier: group for identifier, group in groups.items()},
        })
    return records, limitations


def prepare(destination, manifest, mode, skip_monitors):
    destination = Path(destination)
    extract_snapshot(ROOT, destination, manifest)
    relocate_text(destination, manifest)
    settings = Dconf.parse((ROOT / 'settings.dconf').read_text())
    for section, values in settings.sections.items():
        for key, value in values.items():
            values[key] = unportable(value, HOME)
    filter_shell_state(settings, manifest)
    monitors_skipped, monitor_reason, source_monitors = hardware_decision(manifest, skip_monitors)
    monitor_keys_removed = filter_monitor_settings(settings, manifest, monitors_skipped)

    full_settings = settings
    full_settings.write(destination / 'settings.dconf')

    appearance = Dconf()
    for section, values in settings.sections.items():
        if section in APPEARANCE_KEYS:
            allowed = APPEARANCE_KEYS[section]
            for key, value in values.items():
                if allowed is None or key in allowed:
                    appearance.set(section, key, value)
    appearance.write(destination / 'settings.appearance.dconf')

    extension_settings = settings.select(
        lambda section: section.startswith('org/gnome/shell/extensions/'))
    extension_settings.write(destination / 'settings.extensions.dconf')

    shell = Dconf()
    shell_values = settings.sections.get('org/gnome/shell', {})
    for key in ('enabled-extensions', 'disabled-extensions', 'disable-user-extensions'):
        if key in shell_values:
            shell.set('org/gnome/shell', key, shell_values[key])
    shell.write(destination / 'extension-state.dconf')

    if mode in ('full', 'extensions'):
        extension_defaults, default_limitations = extension_override(
            destination, manifest, settings)
    else:
        extension_defaults, default_limitations = [], []

    targets = list(manifest['targets'])
    if mode == 'appearance':
        targets = [target for target in targets
                   if target.startswith(APPEARANCE_PREFIXES)]
    elif mode == 'extensions':
        targets = [target for target in targets if target.startswith(EXTENSION_PREFIX)]
    elif mode == 'settings':
        targets = []
    if monitors_skipped:
        targets = [target for target in targets if target != '.config/monitors.xml']

    launcher = destination / '.local/bin/ghostty-init'
    launcher.parent.mkdir(parents=True, exist_ok=True)
    if not launcher.exists():
        launcher.write_text(
            '#!/bin/bash\nset -e\nexport DOTFILES=' + shlex.quote(str(ROOT.parent))
            + '\nexec "$DOTFILES/scripts/ghostty-init" "$@"\n')
        launcher.chmod(0o755)
    if mode == 'full' and '.local/bin/ghostty-init' not in targets:
        targets.append('.local/bin/ghostty-init')

    plan = {
        'mode': mode,
        'monitors_skipped': monitors_skipped,
        'monitor_reason': monitor_reason,
        'source_monitors': [list(monitor) for monitor in source_monitors],
        'monitor_keys_removed': monitor_keys_removed,
        'targets': targets,
        'settings_file': 'settings.dconf',
        'settings_subset': {
            'appearance': 'settings.appearance.dconf',
            'extensions': 'settings.extensions.dconf',
            'shell_state': 'extension-state.dconf',
        },
        'extension_defaults': extension_defaults,
        'limitations': default_limitations + manifest.get('extension_default_limitations', []),
        'repo_managed_refs': sorted(REPO_MANAGED),
        'payload': str(destination),
    }
    (destination / 'targets.txt').write_text('\n'.join(dict.fromkeys(targets)) + '\n')
    (destination / 'plan.json').write_text(json.dumps(plan, indent=2) + '\n')
    if monitors_skipped:
        print(f'Monitor configuration skipped: {monitor_reason}', file=sys.stderr)
    if monitor_keys_removed:
        print('Removed hardware-specific Dash to Panel keys: '
              + ', '.join(monitor_keys_removed), file=sys.stderr)
    print(f'Prepared {mode} snapshot in {destination}')
    return plan


def target_status(targets):
    replace = []
    create = []
    for target in targets:
        path = HOME / target
        if os.path.lexists(path):
            replace.append(target)
        else:
            create.append(target)
    return replace, create


def plan_report(manifest, mode, skip_monitors):
    monitors_skipped, reason, _ = hardware_decision(manifest, skip_monitors)
    targets = list(manifest['targets'])
    if mode == 'appearance':
        targets = [target for target in targets if target.startswith(APPEARANCE_PREFIXES)]
    elif mode == 'extensions':
        targets = [target for target in targets if target.startswith(EXTENSION_PREFIX)]
    elif mode == 'settings':
        targets = []
    if monitors_skipped:
        targets = [target for target in targets if target != '.config/monitors.xml']
    replace, create = target_status(targets)
    print(f'Snapshot: GNOME {manifest["gnome_shell"]}, {len(manifest["archives"])} archives, '
          f'{human_size(manifest["sizes"]["compressed"])} compressed, '
          f'~{human_size(manifest["sizes"]["extracted"])} extracted')
    print(f'Mode: {mode}; {len(targets)} targets ({len(create)} new, {len(replace)} replaced)')
    print(f'Monitors: {"skip" if monitors_skipped else "restore"} ({reason})')
    print(f'Settings: {manifest["settings_keys"]} keys, {manifest["schemas"]} schemas, '
          f'{len(manifest["extensions"])} extensions')
    packages = []
    if shutil.which('pacman'):
        for package, _ in manifest.get('packages', []):
            if subprocess.run(['pacman', '-Q', package], stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL).returncode != 0:
                packages.append(package)
    print('Missing required packages: ' + (', '.join(packages) if packages else 'none'))
    return 0


def check_report(manifest):
    print(f"Verified {len(manifest['archives'])} archives; GNOME {manifest['gnome_shell']}; "
          f"{len(manifest['extensions'])} extensions; "
          f"{manifest['settings_keys']} settings; "
          f"{human_size(manifest['sizes']['compressed'])} compressed, "
          f"~{human_size(manifest['sizes']['extracted'])} extracted.")
    return 0


def verify_installed(prepared):
    prepared = Path(prepared)
    plan = json.loads((prepared / 'plan.json').read_text())
    mode = plan['mode']
    if mode in ('full', 'settings'):
        settings_files = ['settings.dconf']
    elif mode == 'appearance':
        settings_files = ['settings.appearance.dconf']
    else:
        settings_files = ['settings.extensions.dconf', 'extension-state.dconf']
    expected = Dconf()
    for name in settings_files:
        parsed = Dconf.parse((prepared / name).read_text())
        for section, values in parsed.sections.items():
            expected.sections.setdefault(section, {}).update(values)
    dconf = Dconf()
    for prefix in ('/org/gnome/', '/org/gtk/'):
        dconf.sections.update(parse_dconf_dump(
            subprocess.check_output(['dconf', 'dump', prefix], text=True), prefix).sections)
    missing_sections = [section for section in expected.sections if section not in dconf.sections]
    if missing_sections:
        raise AssertionError('Missing dconf sections: ' + ', '.join(missing_sections[:5]))
    for section, values in expected.sections.items():
        for key, value in values.items():
            actual = dconf.sections[section].get(key)
            if actual != value:
                raise AssertionError(
                    f'Installed setting mismatch for {section} {key}: '
                    f'expected {value!r}, got {actual!r}')
    missing_targets = [target for target in plan['targets']
                       if not os.path.lexists(HOME / target)]
    if missing_targets:
        raise AssertionError('Missing restored targets: ' + ', '.join(missing_targets[:5]))
    if mode in ('full', 'appearance'):
        wallpaper_uri = expected.get('org/gnome/desktop/background', 'picture-uri', '').strip("'")
        wallpaper = uri_to_path(wallpaper_uri)
        if wallpaper and not wallpaper.is_file():
            raise AssertionError(f'Wallpaper does not exist: {wallpaper}')
    for record in plan.get('extension_defaults', []):
        schema_dir = Path(record['schema_dir'])
        for identifier, group in record['groups'].items():
            query = identifier if not group['path'] else identifier + ':' + group['path']
            actual = gsettings('list-recursively', query, schemadir=schema_dir,
                               env={'GSETTINGS_BACKEND': 'memory'})
            parsed = {}
            for line in actual.splitlines():
                parts = line.split(None, 2)
                if len(parts) == 3 and parts[0].split(':', 1)[0] == identifier:
                    parsed[parts[1]] = parts[2]
            for key, value in group['values'].items():
                if parsed.get(key) != value:
                    raise AssertionError(
                        f'Extension default mismatch for {identifier}.{key}')
    print(f'Verified installed settings and {len(plan["targets"])} targets.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true',
                        help='verify checksums and archive members only')
    parser.add_argument('--root', type=Path, default=ROOT,
                        help='snapshot directory to verify (default: this directory)')
    parser.add_argument('--plan', action='store_true',
                        help='show what an installation would change')
    parser.add_argument('--prepare', type=Path,
                        help='extract and prepare the snapshot in this directory')
    parser.add_argument('--verify-installed', type=Path,
                        help='verify an installed PAYLOAD against the prepared snapshot')
    parser.add_argument('--mode', choices=('full', 'appearance', 'extensions', 'settings'),
                        default='full')
    parser.add_argument('--skip-monitors', action='store_true')
    args = parser.parse_args()

    manifest = verify_snapshot(args.root)
    if args.verify_installed:
        verify_installed(args.verify_installed)
        return
    if args.prepare:
        prepare(args.prepare, manifest, args.mode, args.skip_monitors)
        return
    if args.plan:
        plan_report(manifest, args.mode, args.skip_monitors)
        return
    check_report(manifest)


if __name__ == '__main__':
    main()
