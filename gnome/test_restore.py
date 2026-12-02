#!/usr/bin/env python3
"""Integration tests in disposable HOME directories and private D-Bus sessions."""
import difflib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from snapshot import parse_dconf_dump, verify_snapshot

ROOT = Path(__file__).resolve().parent
VOLATILE_LIVE_KEYS = {('org/gnome/shell/extensions/arcmenu', 'recently-installed-apps')}


FULL_SCRIPT = r'''
set -euo pipefail
mkdir -p "$HOME/.config/gtk-3.0" "$HOME/.run"
chmod 700 "$HOME/.run"
printf 'previous GTK settings\n' > "$HOME/.config/gtk-3.0/settings.ini"
dconf write /org/gnome/desktop/interface/gtk-theme "'pre-existing-theme'"
dconf write /org/gnome/desktop/interface/clock-show-seconds true
dconf write /org/gnome/shell/extensions/obsolete-test/enabled true
"$GNOME_TEST_ROOT/install.sh" --no-packages > "$HOME/install-first.log"
first_payload="$(find "$HOME/.local/share/themes" -maxdepth 1 -name '.gnome-restore-*' -type d | sort | tail -1)"
first_backup="$(find "$HOME" -maxdepth 1 -name '.dotfiles-backup-*' -type d | sort | tail -1)"
[ -n "$first_payload" ] && [ -n "$first_backup" ]
[ "$(cat "$first_backup/.config/gtk-3.0/settings.ini")" = 'previous GTK settings' ]
dconf load /reference/ < "$first_payload/settings.dconf"
dconf load /reference/ < "$first_payload/extension-state.dconf"
for prefix in /org/gnome/ /org/gtk/; do
  diff -u <(dconf dump "/reference$prefix") <(dconf dump "$prefix")
done
[ -z "$(dconf read /org/gnome/shell/extensions/obsolete-test/enabled)" ]
[ "$(gsettings get org.gnome.desktop.interface gtk-theme)" = "'Catppuccin-Macchiato-Mauve-Dark'" ]
[ -f "$HOME/.local/share/themes/Catppuccin-Macchiato-Mauve-Dark/gnome-shell/gnome-shell.css" ]
[ -f "$HOME/.local/share/icons/Papirus-Catppuccin-Macchiato-Mauve/48x48/places/folder.svg" ]
[ -f "$HOME/.config/monitors.xml" ]
[ -f "$HOME/.config/gtk-4.0/assets/checkbox-checked-symbolic.svg" ]
[ -x "$HOME/.local/bin/ghostty-init" ]
[ -x "$HOME/.local/bin/catfetch" ]
[ -L "$HOME/.config/ghostty/config" ]
[ "$(readlink -f "$HOME/.config/ghostty/config")" = "$DOTFILES_REPO/ghostty/config" ]
[ -f "$HOME/.config/fastfetch/config.jsonc" ]
! grep -q 'PLACEHOLDER_LOGO_PATH' "$HOME/.config/fastfetch/config.jsonc"
[ -f "$HOME/.local/share/flatpak/overrides/global" ]
[ -f "$HOME/.var/app/io.github.granafilo.ThemeManager/data/gnome-theme-manager/backups/gtk.css_1796199086353" ]
[ -f "$HOME/.local/share/fonts/gnome-snapshot/NotoSans-Regular.ttf" ]
[ "$(gsettings --schemadir "$HOME/.local/share/gnome-shell/extensions/quake-terminal@diegodario88.github.io/schemas" get org.gnome.shell.extensions.quake-terminal horizontal-size)" = '45' ]
[ "$(GSETTINGS_BACKEND=memory gsettings --schemadir "$HOME/.local/share/gnome-shell/extensions/quake-terminal@diegodario88.github.io/schemas" get org.gnome.shell.extensions.quake-terminal horizontal-size)" = '45' ]
python3 - <<'CHECK'
import json
import os
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET
from urllib.parse import unquote, urlparse
home = Path.home()
uri = subprocess.check_output(
    ['gsettings', 'get', 'org.gnome.desktop.background', 'picture-uri'],
    text=True).strip().strip("'")
path = Path(unquote(urlparse(uri).path))
assert path.is_relative_to(home) and path.is_file(), path
css = home / '.config/gtk-4.0/gtk.css'
assert css.resolve().is_relative_to(home / '.local/share/themes'), css
for schemas in (home / '.local/share/gnome-shell/extensions').glob('*/schemas'):
    for xml in schemas.glob('*.gschema.xml'):
        for schema in ET.parse(xml).getroot().findall('schema'):
            if 'path' not in schema.attrib:
                continue
            command = ['gsettings', '--schemadir', str(schemas),
                       'list-recursively', schema.attrib['id']]
            configured = subprocess.check_output(command, text=True)
            defaults = subprocess.check_output(
                command, text=True,
                env={**os.environ, 'GSETTINGS_BACKEND': 'memory'})
            assert sorted(configured.splitlines()) == sorted(defaults.splitlines()), schema.attrib['id']
source_home = json.loads((Path(os.environ['GNOME_TEST_ROOT']) / 'manifest.json').read_text())['source_home']
for base in (home / '.config', home / '.local/share/applications',
             home / '.local/share/gnome-theme-manager',
             home / '.var/app/io.github.granafilo.ThemeManager'):
    if not base.exists():
        continue
    for path in base.rglob('*'):
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 2 * 1024 * 1024:
            continue
        try:
            value = path.read_text()
        except UnicodeDecodeError:
            continue
        assert source_home not in value, path
CHECK
dconf write /org/gnome/desktop/interface/gtk-theme "'changed-after-install'"
dconf write /org/gnome/desktop/interface/clock-show-seconds false
sleep 1
"$GNOME_TEST_ROOT/install.sh" --no-packages > "$HOME/install-second.log"
second_payload="$(find "$HOME/.local/share/themes" -maxdepth 1 -name '.gnome-restore-*' -type d | sort | tail -1)"
second_backup="$(find "$HOME" -maxdepth 1 -name '.dotfiles-backup-*' -type d | sort | tail -1)"
[ "$second_payload" != "$first_payload" ]
[ "$second_backup" != "$first_backup" ]
[ "$(find "$HOME" -maxdepth 1 -name '.dotfiles-backup-*' -type d | wc -l)" -eq 2 ]
for prefix in /org/gnome/ /org/gtk/; do
  diff -u <(dconf dump "/reference$prefix") <(dconf dump "$prefix")
done
[ "$(gsettings get org.gnome.desktop.interface gtk-theme)" = "'Catppuccin-Macchiato-Mauve-Dark'" ]
"$GNOME_TEST_ROOT/rollback.sh" "$second_backup"
[ ! -e "$second_payload" ]
[ "$(dconf read /org/gnome/desktop/interface/gtk-theme)" = "'changed-after-install'" ]
[ -f "$HOME/.local/share/themes/Catppuccin-Macchiato-Mauve-Dark/gnome-shell/gnome-shell.css" ]
"$GNOME_TEST_ROOT/rollback.sh" "$first_backup"
[ ! -e "$first_payload" ]
[ "$(dconf read /org/gnome/desktop/interface/gtk-theme)" = "'pre-existing-theme'" ]
[ "$(dconf read /org/gnome/desktop/interface/clock-show-seconds)" = 'true' ]
[ "$(dconf read /org/gnome/shell/extensions/obsolete-test/enabled)" = 'true' ]
[ "$(cat "$HOME/.config/gtk-3.0/settings.ini")" = 'previous GTK settings' ]
[ ! -e "$HOME/.config/ghostty/config" ]
[ ! -e "$HOME/Pictures/cats" ]
printf 'PASS: full restore, schema defaults, assets, rollback, repeatability\n'
'''


APPEARANCE_SCRIPT = r'''
set -euo pipefail
mkdir -p "$HOME/.run"
chmod 700 "$HOME/.run"
dconf write /org/gnome/desktop/interface/gtk-theme "'before-appearance'"
dconf write /org/gnome/desktop/interface/clock-show-seconds true
"$GNOME_TEST_ROOT/install.sh" --appearance-only --no-packages > "$HOME/install.log"
[ "$(gsettings get org.gnome.desktop.interface gtk-theme)" = "'Catppuccin-Macchiato-Mauve-Dark'" ]
[ "$(gsettings get org.gnome.desktop.interface clock-show-seconds)" = 'true' ]
[ -f "$HOME/.local/share/themes/Catppuccin-Macchiato-Mauve-Dark/gnome-shell/gnome-shell.css" ]
[ -f "$HOME/.local/share/icons/Papirus-Catppuccin-Macchiato-Mauve/48x48/places/folder.svg" ]
[ -f "$HOME/.local/share/fonts/gnome-snapshot/NotoSans-Regular.ttf" ]
[ ! -e "$HOME/.config/monitors.xml" ]
[ ! -e "$HOME/.local/share/gnome-shell/extensions" ]
[ ! -e "$HOME/.config/ghostty/config" ]
printf 'PASS: appearance-only preserves unrelated settings\n'
'''


EXTENSIONS_SCRIPT = r'''
set -euo pipefail
mkdir -p "$HOME/.run"
chmod 700 "$HOME/.run"
dconf write /org/gnome/desktop/interface/clock-show-seconds true
"$GNOME_TEST_ROOT/install.sh" --extensions-only --no-packages > "$HOME/install.log"
[ -d "$HOME/.local/share/gnome-shell/extensions/arcmenu@arcmenu.com" ]
[ -f "$HOME/.local/share/gnome-shell/extensions/quake-terminal@diegodario88.github.io/metadata.json" ]
[ "$(gsettings get org.gnome.desktop.interface clock-show-seconds)" = 'true' ]
[ "$(gsettings get org.gnome.shell disable-user-extensions)" = 'false' ]
[ "$(gsettings get org.gnome.shell enabled-extensions)" != '@as []' ]
[ "$(gsettings --schemadir "$HOME/.local/share/gnome-shell/extensions/quake-terminal@diegodario88.github.io/schemas" get org.gnome.shell.extensions.quake-terminal vertical-size)" = '70' ]
[ ! -e "$HOME/.config/monitors.xml" ]
[ ! -e "$HOME/.local/share/themes/Catppuccin-Macchiato-Mauve-Dark" ]
[ ! -e "$HOME/.config/ghostty/config" ]
printf 'PASS: extensions-only preserves unrelated settings\n'
'''


SETTINGS_SCRIPT = r'''
set -euo pipefail
mkdir -p "$HOME/.run"
chmod 700 "$HOME/.run"
dconf write /org/gnome/desktop/interface/gtk-theme "'before-settings'"
dconf write /org/gnome/shell/extensions/obsolete-test/enabled true
"$GNOME_TEST_ROOT/install.sh" --settings-only --skip-monitors --no-packages > "$HOME/install.log"
[ "$(gsettings get org.gnome.desktop.interface gtk-theme)" = "'Catppuccin-Macchiato-Mauve-Dark'" ]
[ -z "$(dconf read /org/gnome/shell/extensions/obsolete-test/enabled)" ]
[ ! -e "$HOME/.config/monitors.xml" ]
[ ! -e "$HOME/.local/share/themes/Catppuccin-Macchiato-Mauve-Dark" ]
[ ! -e "$HOME/.local/share/gnome-shell/extensions" ]
[ ! -e "$HOME/.config/ghostty/config" ]
if dconf dump /org/gnome/shell/extensions/dash-to-panel/ | grep -q 'DEL-7364KK3'; then
  echo 'hardware-specific dash-to-panel settings were not filtered' >&2
  exit 1
fi
printf 'PASS: settings-only and monitor filtering\n'
'''


DRY_RUN_SCRIPT = r'''
set -euo pipefail
mkdir -p "$HOME/.run"
chmod 700 "$HOME/.run"
dconf write /org/gnome/desktop/interface/gtk-theme "'before-dry-run'"
before="$(dconf dump /)"
"$GNOME_TEST_ROOT/install.sh" --dry-run --no-packages > "$HOME/dry-run.log"
grep -q 'Mode: full' "$HOME/dry-run.log"
[ "$(dconf dump /)" = "$before" ]
[ "$(find "$HOME" -maxdepth 1 -name '.dotfiles-backup-*' -type d | wc -l)" -eq 0 ]
[ -z "$(find "$HOME/.local/share/themes" -maxdepth 1 -name '.gnome-restore-*' -type d 2>/dev/null)" ]
printf 'PASS: dry run made no changes\n'
'''


VERSION_GUARD_SCRIPT = r'''
set -euo pipefail
mkdir -p "$HOME/fake-bin"
cat > "$HOME/fake-bin/gnome-shell" <<'SH'
#!/bin/sh
echo 'GNOME Shell 99.0'
SH
chmod +x "$HOME/fake-bin/gnome-shell"
before="$(dconf dump /)"
if PATH="$HOME/fake-bin:$PATH" "$GNOME_TEST_ROOT/install.sh" --no-packages > "$HOME/version.log" 2>&1; then
  echo 'unsupported GNOME version was accepted' >&2
  exit 1
fi
grep -q 'Snapshot requires GNOME 51' "$HOME/version.log"
[ "$(dconf dump /)" = "$before" ]
[ "$(find "$HOME" -maxdepth 1 -name '.dotfiles-backup-*' -type d | wc -l)" -eq 0 ]
printf 'PASS: unsupported GNOME version rejected before changes\n'
'''


FAILED_INSTALL_SCRIPT = r'''
set -euo pipefail
mkdir -p "$HOME/.config/gtk-3.0" "$HOME/.run" "$HOME/fake-bin"
chmod 700 "$HOME/.run"
printf 'original config\n' > "$HOME/.config/gtk-3.0/settings.ini"
dconf write /org/gnome/desktop/interface/gtk-theme "'pre-failure-theme'"
real_dconf="$(command -v dconf)"
cat > "$HOME/fake-bin/dconf" <<SH
#!/bin/bash
if [ "\$1" = load ] && [ "\$2" = / ] && [ ! -e "$HOME/.run/fail-once" ]; then
  touch "$HOME/.run/fail-once"
  exit 73
fi
exec "$real_dconf" "\$@"
SH
chmod +x "$HOME/fake-bin/dconf"
if PATH="$HOME/fake-bin:$PATH" "$GNOME_TEST_ROOT/install.sh" --no-packages > "$HOME/failure.log" 2>&1; then
  echo 'injected installation failure was ignored' >&2
  exit 1
fi
grep -q 'attempting rollback' "$HOME/failure.log"
[ "$(cat "$HOME/.config/gtk-3.0/settings.ini")" = 'original config' ]
[ "$(dconf read /org/gnome/desktop/interface/gtk-theme)" = "'pre-failure-theme'" ]
[ -z "$(find "$HOME/.local/share/themes" -maxdepth 1 -name '.gnome-restore-*' -type d 2>/dev/null)" ]
printf 'PASS: failed installation rolled back files and settings\n'
'''


def live_dconf_state():
    parsed = parse_dconf_dump(
        subprocess.check_output(['dconf', 'dump', '/'], text=True), '')
    state = {}
    for section, values in parsed.sections.items():
        for key, value in values.items():
            if (section, key) not in VOLATILE_LIVE_KEYS:
                state[(section, key)] = value
    return state


def format_dconf_state(state):
    lines = []
    section = None
    for (current_section, key), value in sorted(state.items()):
        if current_section != section:
            lines.append(f'[{current_section}]')
            section = current_section
        lines.append(f'{key}={value}')
    return '\n'.join(lines) + '\n'


def run_session(home, script, repository):
    home.mkdir()
    runtime = home / '.run'
    runtime.mkdir(mode=0o700)
    env = os.environ.copy()
    env.update(
        HOME=str(home),
        XDG_CONFIG_HOME=str(home / '.config'),
        XDG_DATA_HOME=str(home / '.local/share'),
        XDG_CACHE_HOME=str(home / '.cache'),
        XDG_STATE_HOME=str(home / '.local/state'),
        XDG_RUNTIME_DIR=str(runtime),
        XDG_CURRENT_DESKTOP='GNOME',
        GNOME_TEST_ROOT=str(ROOT),
        DOTFILES_REPO=str(ROOT.parent),
        GIO_USE_VFS='local',
    )
    for name in ('DOTFILES', 'DCONF_PROFILE', 'GSETTINGS_BACKEND',
                 'DBUS_SESSION_BUS_ADDRESS'):
        env.pop(name, None)
    live_before = live_dconf_state()
    subprocess.run(['dbus-run-session', '--', 'bash', '-c', script],
                   env=env, check=True)
    live_after = live_dconf_state()
    if live_before != live_after:
        diff = ''.join(difflib.unified_diff(
            format_dconf_state(live_before).splitlines(True),
            format_dconf_state(live_after).splitlines(True),
            fromfile='live-before', tofile='live-after'))
        raise AssertionError('Live dconf changed during isolated session:\n' + diff)


def main():
    before = live_dconf_state()
    subprocess.run([ROOT / 'install.sh', '--check'], check=True)
    manifest = json.loads((ROOT / 'manifest.json').read_text())
    assert manifest['snapshot_version'] == 2
    assert manifest['flatpaks']
    assert (ROOT / 'INVENTORY.md').is_file()
    assert (ROOT / 'optional-packages.txt').is_file()
    assert (ROOT / 'flatpaks.txt').is_file()
    package_names = {
        line.strip() for line in (ROOT / 'packages.txt').read_text().splitlines()
        if line.strip() and not line.lstrip().startswith('#')
    }
    optional_names = {
        line.strip() for line in (ROOT / 'optional-packages.txt').read_text().splitlines()
        if line.strip() and not line.lstrip().startswith('#')
    }
    assert not package_names & optional_names

    with tempfile.TemporaryDirectory(prefix='gnome-corrupt-test-') as temporary:
        snapshot = Path(temporary) / 'snapshot'
        snapshot.mkdir()
        for name in ('manifest.json', 'settings.dconf', 'packages.txt',
                     'optional-packages.txt', 'flatpaks.txt', 'SHA256SUMS',
                     'INVENTORY.md'):
            shutil.copy2(ROOT / name, snapshot / name)
        shutil.copytree(ROOT / 'assets', snapshot / 'assets')
        destination = Path(temporary) / 'destination'
        destination.mkdir()
        marker = destination / 'existing-config'
        marker.write_text('leave untouched')
        archive = snapshot / 'assets' / manifest['archives'][0]
        with archive.open('ab') as output:
            output.write(b'corruption')
        result = subprocess.run(
            [ROOT / 'restore.py', '--check', '--root', snapshot],
            text=True, capture_output=True)
        assert result.returncode != 0 and 'Checksum mismatch' in result.stderr
        assert marker.read_text() == 'leave untouched'
        print('PASS: corrupted snapshot rejected before destination changes')

    with tempfile.TemporaryDirectory(prefix='gnome-full-test-') as temporary:
        run_session(Path(temporary) / 'different user', FULL_SCRIPT, ROOT)
    with tempfile.TemporaryDirectory(prefix='gnome-appearance-test-') as temporary:
        run_session(Path(temporary) / 'different user', APPEARANCE_SCRIPT, ROOT)
    with tempfile.TemporaryDirectory(prefix='gnome-extensions-test-') as temporary:
        run_session(Path(temporary) / 'different user', EXTENSIONS_SCRIPT, ROOT)
    with tempfile.TemporaryDirectory(prefix='gnome-settings-test-') as temporary:
        run_session(Path(temporary) / 'different user', SETTINGS_SCRIPT, ROOT)
    with tempfile.TemporaryDirectory(prefix='gnome-dry-run-test-') as temporary:
        run_session(Path(temporary) / 'different user', DRY_RUN_SCRIPT, ROOT)
    with tempfile.TemporaryDirectory(prefix='gnome-version-test-') as temporary:
        run_session(Path(temporary) / 'different user', VERSION_GUARD_SCRIPT, ROOT)
    with tempfile.TemporaryDirectory(prefix='gnome-failure-test-') as temporary:
        run_session(Path(temporary) / 'different user', FAILED_INSTALL_SCRIPT, ROOT)

    with tempfile.TemporaryDirectory(prefix='gnome-capture-repeat-test-') as temporary:
        snapshot = Path(temporary) / 'snapshot'
        snapshot.mkdir()
        for _ in range(2):
            subprocess.run([ROOT / 'capture.py', '--root', snapshot], check=True)
            verify_snapshot(snapshot)
        capture_manifest = json.loads((snapshot / 'manifest.json').read_text())
        for archive_name in capture_manifest['archives']:
            archive = snapshot / 'assets' / archive_name
            assert '.gnome-restore-' not in archive_name
            assert '.dotfiles-backup-' not in archive_name
        print('PASS: repeat capture replaces its snapshot without old payloads or backups')

    after = live_dconf_state()
    if before != after:
        diff = ''.join(difflib.unified_diff(
            format_dconf_state(before).splitlines(True),
            format_dconf_state(after).splitlines(True),
            fromfile='live-before', tofile='live-after'))
        raise AssertionError('Live desktop settings changed during isolated tests:\n' + diff)
    print('PASS: live desktop settings unchanged')


if __name__ == '__main__':
    main()
