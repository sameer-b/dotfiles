#!/bin/bash
set -e

rollback() {
  local backup_dir="${1:-}"
  if [ -z "$backup_dir" ]; then
    backup_dir="$(find "$HOME/.dotfiles-backup-"* -maxdepth 0 -type d 2>/dev/null | sort | tail -n 1 || true)"
  fi
  if [ -z "$backup_dir" ] || [ ! -d "$backup_dir/gnome" ]; then
    echo "Usage: ./gnome/rollback.sh ~/.dotfiles-backup-<timestamp>" >&2
    return 1
  fi
  local home="$HOME"
  local payload=""
  if [ -f "$backup_dir/gnome/installed-snapshot" ]; then
    payload="$(cat "$backup_dir/gnome/installed-snapshot")"
  fi
  local rel
  if [ -f "$backup_dir/gnome/created-paths" ]; then
    while IFS= read -r rel; do
      [ -n "$rel" ] || continue
      rm -rf -- "$home/$rel"
    done < "$backup_dir/gnome/created-paths"
  fi
  if [ -f "$backup_dir/gnome/modified-paths" ]; then
    while IFS= read -r rel; do
      [ -n "$rel" ] || continue
      if [ -e "$backup_dir/$rel" ] || [ -L "$backup_dir/$rel" ]; then
        rm -rf -- "$home/$rel"
        mkdir -p "$(dirname "$home/$rel")"
        mv "$backup_dir/$rel" "$home/$rel"
      fi
    done < "$backup_dir/gnome/modified-paths"
  fi
  if [ -f "$backup_dir/gnome/org-gnome.dconf" ]; then
    dconf reset -f /org/gnome/
    dconf load /org/gnome/ < "$backup_dir/gnome/org-gnome.dconf"
  fi
  if [ -f "$backup_dir/gnome/org-gtk.dconf" ]; then
    dconf reset -f /org/gtk/
    dconf load /org/gtk/ < "$backup_dir/gnome/org-gtk.dconf"
  fi

  local system_changed=false
  local target saved
  if [ -f "$backup_dir/gnome/system-created-paths" ]; then
    while IFS= read -r target; do
      [ -n "$target" ] || continue
      sudo rm -rf -- "$target"
      system_changed=true
    done < "$backup_dir/gnome/system-created-paths"
  fi
  if [ -f "$backup_dir/gnome/system-modified-paths" ]; then
    while IFS=$'\t' read -r target saved; do
      [ -n "$target" ] && [ -n "$saved" ] || continue
      if [ -e "$backup_dir/system/$saved" ] || [ -L "$backup_dir/system/$saved" ]; then
        sudo rm -rf -- "$target"
        sudo mkdir -p "$(dirname "$target")"
        sudo cp -a "$backup_dir/system/$saved" "$target"
        system_changed=true
      fi
    done < "$backup_dir/gnome/system-modified-paths"
  fi
  if [ "$system_changed" = true ]; then
    sudo glib-compile-schemas /usr/share/glib-2.0/schemas >/dev/null 2>&1 || true
    sudo dconf update >/dev/null 2>&1 || true
  fi

  if [ -n "$payload" ] && [ -d "$payload" ]; then
    case "$payload" in
      "$HOME"/.local/share/themes/.gnome-restore-*) rm -rf -- "$payload" ;;
      *) echo "Leaving unexpected payload path untouched: $payload" >&2 ;;
    esac
  fi
  echo "Rollback complete."
  echo "Backup retained at $backup_dir"
  echo "Log out and back in for extension and shell changes to take effect."
}

if [ "${BASH_SOURCE[0]}" = "$0" ]; then
  rollback "$@"
fi
