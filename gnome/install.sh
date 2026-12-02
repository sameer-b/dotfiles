#!/bin/bash
set -e

install_gnome() (
  set -e
  local gnome_dir snapshot_version current_version mode=full
  local check_only=false dry_run=false no_packages=false skip_monitors=false
  local with_apps=false with_flatpaks=false system_settings=false gdm=false
  local allow_version_mismatch=false payload="" backup_ready=false
  local python="${PYTHON:-python3}"
  gnome_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
  if ! type link_file &>/dev/null; then
    source "$gnome_dir/../scripts/lib.sh"
  fi
  if [ "$(uname -s)" != "Linux" ]; then
    echo "GNOME: skipping (Linux only)."
    return 0
  fi
  while [ "$#" -gt 0 ]; do
    case "$1" in
      --check) check_only=true ;;
      --dry-run) dry_run=true ;;
      --no-packages) no_packages=true ;;
      --appearance-only) mode=appearance ;;
      --extensions-only) mode=extensions ;;
      --settings-only) mode=settings ;;
      --skip-monitors) skip_monitors=true ;;
      --with-apps) with_apps=true ;;
      --with-flatpaks) with_flatpaks=true ;;
      --system-settings) system_settings=true ;;
      --gdm) gdm=true ;;
      --allow-version-mismatch) allow_version_mismatch=true ;;
      *)
        echo "Usage: ./gnome/install.sh [--check] [--dry-run] [--no-packages]" >&2
        echo "       [--appearance-only|--extensions-only|--settings-only]" >&2
        echo "       [--skip-monitors] [--with-apps] [--with-flatpaks]" >&2
        echo "       [--system-settings] [--gdm] [--allow-version-mismatch]" >&2
        return 1
        ;;
    esac
    shift
  done
  if [ "$check_only" = true ]; then
    "$python" "$gnome_dir/restore.py" --check
    return 0
  fi
  if [ "$dry_run" = true ]; then
    "$python" "$gnome_dir/restore.py" --plan --mode "$mode" \
      $( [ "$skip_monitors" = true ] && printf -- '--skip-monitors' )
    if [ "$with_apps" = true ]; then
      echo "Optional applications would be installed from optional-packages.txt."
    fi
    if [ "$with_flatpaks" = true ]; then
      echo "Captured Flatpak applications would be installed."
    fi
    if [ "$system_settings" = true ] || [ "$gdm" = true ]; then
      echo "System-level changes were requested; --dry-run does not modify them."
    fi
    return 0
  fi
  if [ "$EUID" -eq 0 ]; then
    echo "Run as your desktop user, without sudo; only pacman and system restoration use sudo." >&2
    return 1
  fi
  if [ -z "${DBUS_SESSION_BUS_ADDRESS:-}" ] || [ -z "${XDG_CURRENT_DESKTOP:-}" ]; then
    echo "Run from a terminal inside your GNOME desktop session." >&2
    return 1
  fi
  case "${XDG_CURRENT_DESKTOP^^}" in
    *GNOME*) ;;
    *) echo "Run from your GNOME desktop session." >&2; return 1 ;;
  esac
  local tool
  for tool in "$python" gnome-shell dconf gsettings glib-compile-schemas fc-cache tar; do
    if ! command -v "$tool" >/dev/null 2>&1; then
      echo "Missing required command: $tool" >&2
      return 1
    fi
  done
  snapshot_version="$("$python" -c 'import json,sys; print(json.load(open(sys.argv[1]))["gnome_shell"])' "$gnome_dir/manifest.json")"
  current_version="$(gnome-shell --version)"
  current_version="${current_version##* }"
  if [ "${current_version%%.*}" != "${snapshot_version%%.*}" ] && [ "$allow_version_mismatch" = false ]; then
    echo "Snapshot requires GNOME ${snapshot_version%%.*}; installed GNOME is $current_version." >&2
    echo "Install matching GNOME, or explicitly use --allow-version-mismatch (extensions may fail)." >&2
    return 1
  fi

  local -a required_packages=() optional_packages=()
  mapfile -t required_packages < <(sed '/^[[:space:]]*#/d; /^[[:space:]]*$/d' "$gnome_dir/packages.txt")
  mapfile -t optional_packages < <(sed '/^[[:space:]]*#/d; /^[[:space:]]*$/d' "$gnome_dir/optional-packages.txt")
  if [ "$no_packages" = false ] && [ "$mode" = full ]; then
    if ! command -v pacman >/dev/null; then
      echo "This installer requires CachyOS/Arch Linux with pacman." >&2
      return 1
    fi
    local -a to_install=("${required_packages[@]}")
    if [ "$with_apps" = true ]; then
      to_install+=("${optional_packages[@]}")
    fi
    local package missing=()
    for package in "${to_install[@]}"; do
      if ! pacman -Si "$package" >/dev/null 2>&1; then
        missing+=("$package")
      fi
    done
    if [ "${#missing[@]}" -gt 0 ]; then
      echo "Required packages are unavailable: ${missing[*]}" >&2
      echo "Configure the expected CachyOS repositories and multilib; see README.md." >&2
      return 1
    fi
    sudo pacman -S --needed --noconfirm "${to_install[@]}"
    current_version="$(gnome-shell --version)"
    current_version="${current_version##* }"
    if [ "${current_version%%.*}" != "${snapshot_version%%.*}" ] && [ "$allow_version_mismatch" = false ]; then
      echo "Package installation changed GNOME to $current_version; settings have not been applied." >&2
      return 1
    fi
  fi
  if [ "$current_version" != "$snapshot_version" ]; then
    echo "Note: captured on GNOME $snapshot_version; restoring on $current_version."
  fi

  local free_bytes needed_bytes
  needed_bytes="$("$python" - "$gnome_dir/manifest.json" <<'PY'
import json, sys
manifest = json.load(open(sys.argv[1]))
print(int(manifest["sizes"]["extracted"] * 2) + 268435456)
PY
)"
  free_bytes="$(df --output=avail -B1 "$HOME" | tail -n 1)"
  if [ "$free_bytes" -lt "$needed_bytes" ]; then
    echo "Not enough free space in $HOME: need $needed_bytes bytes, have $free_bytes." >&2
    return 1
  fi

  local backup_dir="$BACKUP_DIR"
  mkdir -p "$backup_dir/gnome"
  payload="$HOME/.local/share/themes/.gnome-restore-$(date +%Y%m%d-%H%M%S)-$$"
  mkdir -p "$(dirname "$payload")"
  if ! "$python" "$gnome_dir/restore.py" --prepare "$payload" --mode "$mode" \
    $( [ "$skip_monitors" = true ] && printf -- '--skip-monitors' ); then
    rm -rf "$payload"
    return 1
  fi

  local created_file="$backup_dir/gnome/created-paths"
  local modified_file="$backup_dir/gnome/modified-paths"
  : > "$created_file"
  : > "$modified_file"
  local system_created_file="$backup_dir/gnome/system-created-paths"
  local system_modified_file="$backup_dir/gnome/system-modified-paths"
  : > "$system_created_file"
  : > "$system_modified_file"

  backup_path() {
    local rel="$1"
    local src="$HOME/$rel"
    if [ -e "$src" ] || [ -L "$src" ]; then
      mkdir -p "$backup_dir/$(dirname "$rel")"
      mv "$src" "$backup_dir/$rel"
      printf '%s\n' "$rel" >> "$modified_file"
    else
      printf '%s\n' "$rel" >> "$created_file"
    fi
  }

  rollback_on_error() {
    local status=$?
    if [ "$backup_ready" = true ]; then
      echo "GNOME installation failed; attempting rollback..." >&2
      DOTFILES_GNOME_NO_AUTO_ROLLBACK=1 "$gnome_dir/rollback.sh" "$backup_dir" || true
    elif [ -n "$payload" ] && [ -d "$payload" ]; then
      rm -rf "$payload"
    fi
    exit "$status"
  }
  trap rollback_on_error ERR

  dconf read /org/gnome/shell/disable-user-extensions >/dev/null
  dconf dump /org/gnome/ > "$backup_dir/gnome/org-gnome.dconf"
  dconf dump /org/gtk/ > "$backup_dir/gnome/org-gtk.dconf"
  printf '%s\n' "$payload" > "$backup_dir/gnome/installed-snapshot"
  printf '{"version":1,"backup_dir":"%s","payload":"%s","mode":"%s"}\n' \
    "$backup_dir" "$payload" "$mode" > "$backup_dir/gnome/rollback.json"
  backup_ready=true

  local repo_managed_targets=()
  if [ "$mode" = full ] && [ -x "$gnome_dir/../ghostty/install.sh" ]; then
    repo_managed_targets+=(.config/ghostty/config .local/bin/ghostty-init)
  fi
  if [ "$mode" = full ] && [ -x "$gnome_dir/../fastfetch/install.sh" ]; then
    repo_managed_targets+=(.config/fastfetch .local/bin/catfetch)
    backup_path Pictures/cats
  fi
  local rel target_skip
  local -a link_targets=()
  while IFS= read -r rel; do
    [ -n "$rel" ] || continue
    target_skip=false
    for managed in "${repo_managed_targets[@]}"; do
      if [ "$rel" = "$managed" ]; then
        target_skip=true
        break
      fi
    done
    if [ "$target_skip" = true ]; then
      backup_path "$rel"
      continue
    fi
    backup_path "$rel"
    link_targets+=("$rel")
  done < "$payload/targets.txt"

  # Disable user extensions before replacing extension files or settings.
  if [ "$mode" = full ] || [ "$mode" = extensions ] || [ "$mode" = settings ]; then
    dconf write /org/gnome/shell/disable-user-extensions true
  fi

  if [ "$mode" = full ] || [ "$mode" = appearance ] || [ "$mode" = extensions ]; then
    for rel in "${link_targets[@]}"; do
      mkdir -p "$(dirname "$HOME/$rel")"
      ln -sfn "$payload/$rel" "$HOME/$rel"
    done
  fi

  if [ "$mode" = full ]; then
    if [ -x "$gnome_dir/../ghostty/install.sh" ]; then
      source "$gnome_dir/../ghostty/install.sh"
    fi
    if [ -x "$gnome_dir/../fastfetch/install.sh" ]; then
      source "$gnome_dir/../fastfetch/install.sh"
    fi
  fi

  if [ "$mode" = full ] || [ "$mode" = settings ]; then
    dconf reset -f /org/gnome/
    dconf reset -f /org/gtk/
    dconf write /org/gnome/shell/disable-user-extensions true
    dconf load / < "$payload/settings.dconf"
  elif [ "$mode" = appearance ]; then
    dconf load / < "$payload/settings.appearance.dconf"
  elif [ "$mode" = extensions ]; then
    dconf reset -f /org/gnome/shell/extensions/
    dconf load / < "$payload/settings.extensions.dconf"
    dconf load / < "$payload/extension-state.dconf"
  fi

  if [ "$with_flatpaks" = true ]; then
    if ! command -v flatpak >/dev/null; then
      echo "flatpak is not installed; cannot restore captured Flatpak applications." >&2
      false
    fi
    local remote_app remote_name branch origin
    while IFS=$'\t' read -r remote_app _ branch origin _; do
      case "$remote_app" in ''|'#'*) continue ;; esac
      if flatpak info "$remote_app" >/dev/null 2>&1; then
        continue
      fi
      remote_name="$origin"
      if ! flatpak remotes --columns=name | grep -qx "$remote_name"; then
        remote_name=flathub
      fi
      sudo flatpak install --noninteractive "$remote_name" "$remote_app//$branch"
    done < "$gnome_dir/flatpaks.txt"
  fi

  apply_system_file() {
    local source="$1" target="$2" backup_name="$3"
    local backup_path="$backup_dir/system/$backup_name"
    if [ -e "$target" ]; then
      mkdir -p "$(dirname "$backup_path")"
      sudo cp -a "$target" "$backup_path"
      printf '%s\t%s\n' "$target" "$backup_name" >> "$system_modified_file"
    else
      printf '%s\n' "$target" >> "$system_created_file"
    fi
    sudo install -D -m 0644 "$source" "$target"
  }

  if [ "$system_settings" = true ]; then
    if [ -d "$payload/etc/glib-2.0/schemas" ]; then
      for source in "$payload"/etc/glib-2.0/schemas/*.gschema.override; do
        [ -e "$source" ] || continue
        apply_system_file "$source" "/usr/share/glib-2.0/schemas/$(basename "$source")" \
          "glib-2.0/schemas/$(basename "$source")"
      done
      sudo glib-compile-schemas /usr/share/glib-2.0/schemas
    fi
    if [ -d "$payload/etc/environment.d" ]; then
      for source in "$payload"/etc/environment.d/*; do
        [ -f "$source" ] || continue
        apply_system_file "$source" "/etc/environment.d/$(basename "$source")" \
          "environment.d/$(basename "$source")"
      done
    fi
    for source in "$payload"/etc/gtk-3.0/* "$payload"/etc/gtk-4.0/*; do
      [ -f "$source" ] || continue
      relative="${source#"$payload"/}"
      apply_system_file "$source" "/$relative" "$relative"
    done
    if [ -f "$payload/etc/environment" ] && [ -s "$payload/etc/environment" ]; then
      apply_system_file "$payload/etc/environment" "/etc/environment" "environment"
    fi
    if [ -f "$payload/etc/fonts/local.conf" ]; then
      apply_system_file "$payload/etc/fonts/local.conf" "/etc/fonts/local.conf" "fonts/local.conf"
    fi
    local dconf_changed=false
    if [ -d "$payload/etc/dconf/db/gdm.d" ]; then
      for source in "$payload"/etc/dconf/db/gdm.d/*; do
        [ -f "$source" ] || continue
        apply_system_file "$source" "/etc/dconf/db/gdm.d/$(basename "$source")" \
          "dconf/db/gdm.d/$(basename "$source")"
        dconf_changed=true
      done
    fi
    if [ -f "$payload/etc/dconf/profile/gdm" ]; then
      apply_system_file "$payload/etc/dconf/profile/gdm" "/etc/dconf/profile/gdm" \
        "dconf/profile/gdm"
      dconf_changed=true
    fi
    if [ "$dconf_changed" = true ]; then
      sudo dconf update
    fi
  fi
  if [ "$gdm" = true ]; then
    if [ -f "$payload/etc/gdm/custom.conf" ]; then
      local sanitized
      sanitized="$(mktemp)"
      "$python" - "$payload/etc/gdm/custom.conf" "$sanitized" <<'PY'
import re, sys
source, destination = sys.argv[1], sys.argv[2]
text = open(source).read()
text = re.sub(r'(?m)^\s*AutomaticLoginEnable\s*=.*$',
              '# AutomaticLoginEnable not restored automatically', text)
text = re.sub(r'(?m)^\s*AutomaticLogin\s*=.*$',
              '# AutomaticLogin not restored automatically', text)
open(destination, 'w').write(text)
PY
      apply_system_file "$sanitized" "/etc/gdm/custom.conf" "gdm/custom.conf"
      rm -f "$sanitized"
      echo "GDM configuration applied without automatic login; it takes effect at the next login."
    fi
  fi

  if [ -d "$payload/.local/share/icons" ]; then
    local icon_dir
    for icon_dir in "$payload"/.local/share/icons/*; do
      if [ -f "$icon_dir/index.theme" ] && command -v gtk-update-icon-cache >/dev/null; then
        gtk-update-icon-cache -f -t "$icon_dir" >/dev/null 2>&1 || true
      fi
    done
  fi
  fc-cache -f >/dev/null 2>&1 || true
  if command -v update-desktop-database >/dev/null; then
    update-desktop-database "$HOME/.local/share/applications" >/dev/null 2>&1 || true
  fi

  "$python" - "$gnome_dir" "$backup_dir" "$payload" "$mode" <<'PY'
import json, sys
from datetime import datetime, timezone
from pathlib import Path
gnome_dir, backup_dir, payload, mode = sys.argv[1:]
def lines(path):
    path = Path(path)
    if not path.is_file():
        return []
    return [line for line in path.read_text().splitlines() if line]
backup = Path(backup_dir)
manifest = {
    'version': 1,
    'created_at': datetime.now(timezone.utc).isoformat(),
    'backup_dir': str(backup),
    'payload': payload,
    'mode': mode,
    'created': lines(backup / 'gnome/created-paths'),
    'modified': lines(backup / 'gnome/modified-paths'),
    'system_created': lines(backup / 'gnome/system-created-paths'),
    'system_modified': [],
    'dconf': {
        'org_gnome': 'gnome/org-gnome.dconf',
        'org_gtk': 'gnome/org-gtk.dconf',
    },
}
system_modified = backup / 'gnome/system-modified-paths'
if system_modified.is_file():
    for line in system_modified.read_text().splitlines():
        target, _, saved = line.partition('\t')
        if target and saved:
            manifest['system_modified'].append({'target': target, 'backup': 'system/' + saved})
(backup / 'gnome/rollback.json').write_text(json.dumps(manifest, indent=2) + '\n')
PY

  "$python" "$gnome_dir/restore.py" --verify-installed "$payload"

  local lock_enabled
  lock_enabled="$(dconf read /org/gnome/desktop/screensaver/lock-enabled || true)"
  if [ "$lock_enabled" = "false" ]; then
    echo "Warning: the captured desktop disables automatic screen locking."
  fi
  echo "GNOME snapshot restored (mode: $mode)."
  echo "Payload:  $payload"
  echo "Backups:  $backup_dir"
  echo "Log out and back in to load the bundled extensions."
)
# When sourced, do not interpret configure.sh's arguments as GNOME options.
if [ "${BASH_SOURCE[0]}" = "$0" ]; then
  install_gnome "$@"
else
  install_gnome
fi
