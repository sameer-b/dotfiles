#!/bin/bash
set -e

lib="$(cd "$(dirname "$0")" && pwd)/scripts/lib.sh"
[ -f "$lib" ] || { echo "Missing $lib" >&2; exit 1; }
source "$lib"

echo "Dotfiles: $DOTFILES"
echo "Backup:   $BACKUP_DIR"
echo ""

if [ "$os" = "Darwin" ]; then
  source "$DOTFILES/ghostty/install.sh"
  source "$DOTFILES/fastfetch/install.sh"
  source "$DOTFILES/omniwm/install.sh"
  source "$DOTFILES/sketchybar/install.sh"
  source "$DOTFILES/jankyborders/install.sh"
  source "$DOTFILES/nvim/install.sh"
  source "$DOTFILES/aero space/install.sh"
elif [ "$os" = "Linux" ] && [[ "${XDG_CURRENT_DESKTOP:-}" == *GNOME* ]]; then
  source "$DOTFILES/gnome/install.sh"
  source "$DOTFILES/nvim/install.sh"
else
  source "$DOTFILES/ghostty/install.sh"
  source "$DOTFILES/fastfetch/install.sh"
  source "$DOTFILES/hyprland/install.sh"
  source "$DOTFILES/waybar/install.sh"
  source "$DOTFILES/rofi/install.sh"
  source "$DOTFILES/nvim/install.sh"
fi

echo ""
echo "Done. Backups saved to $BACKUP_DIR"
