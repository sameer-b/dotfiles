# AGENTS.md — Dotfiles

## Overview

Cross-platform dotfiles — macOS (AeroSpace/OmniWM/SketchyBar) and Linux (Hyprland/Waybar/Rofi). The aesthetic is **Catppuccin Mocha / Rose Pine + JetBrains Mono Nerd Font + transparency/blur**. Linux configs are managed under `hyprland/`, `waybar/`, `rofi/`, and `gnome/`.

**No shell rc files (`.zshrc`, `.bashrc`), no Git config, no editor configs live here.** This repo only manages the visual/WM layer.

---

## Project Structure

```
dotfiles/
├── configure.sh              # Master installer — sources each install.sh
├── AGENTS.md                 # This file
├── assets/cats/              # 4 cat PNG images (cat2.png, cat4.png–cat6.png)
├── assets/icons/             # SketchyBar widget PNG icons
├── aero space/
│   ├── aerospace.toml        # AeroSpace tiling WM config
│   └── install.sh
├── hyprland/
│   ├── hyprland.conf         # Main Hyprland entry point (bindings, exec-once, input)
│   ├── hypridle.conf         # Idle daemon (lock, dpms, suspend)
│   ├── hyprlock.conf         # Lock screen (blurred wallpaper, clock, input)
│   ├── hyprpaper.conf        # Wallpaper daemon
│   ├── hyprsunset.conf       # Blue light filter
│   ├── colors.conf           # Color variable definitions
│   ├── assets/blank.png      # Blank wallpaper placeholder
│   ├── scripts/              # Helper scripts (screenshot, gamemode, wallpaper, etc.)
│   │   └── lib/notify.sh     # Notification helper library
│   └── install.sh
├── waybar/
│   ├── config.jsonc          # Waybar config (workspaces, volume, wifi, cpu, gpu, clock)
│   ├── style.css             # Rose Pine themed CSS (rounded, transparent)
│   ├── scripts/              # volume.sh, wifi.sh, cpu.sh, gpu.sh
│   └── install.sh
├── rofi/
│   ├── config.rasi           # Main launcher theme (Rose Pine, rounded, 640px)
│   ├── config-cliphist.rasi  # Clipboard history theme
│   ├── config-compact.rasi   # Compact keybinds theme
│   ├── config-screenshot.rasi # Screenshot menu theme
│   ├── config-short.rasi     # Short input theme
│   ├── config-themes.rasi    # Theme switcher theme
│   ├── config-hyprshade.rasi # Hyprsunset toggle theme
│   ├── config-ocr-lang.rasi  # OCR language selector theme
│   ├── colors.rasi           # Material You color definitions
│   └── install.sh
├── scripts/
│   ├── lib.sh                # Shared helpers: link_file(), sed_i()
│   ├── catfetch              # Wrapper: fastfetch + random cat logo
│   └── ghostty-init          # Ghostty launcher: catfetch then login shell
├── fastfetch/
│   ├── config                # Ghostty terminal config
│   └── install.sh
├── jankyborders/
│   ├── bordersrc             # JankyBorders config (width, style, colors)
│   └── install.sh
├── nvim/
│   ├── init.lua              # Minimal Neovim config (lazy.nvim, LSP, Telescope)
│   └── install.sh
├── omniwm/
│   ├── settings.toml         # OmniWM tiling WM config (821 lines)
│   └── install.sh
└── sketchybar/
    ├── install.sh            # macOS: installs sketchybar + Lua dependencies
    ├── sketchybarrc          # Lua entry point
    ├── init.lua              # Main init + omniwmctl watcher
    ├── bar.lua               # Bar appearance (transparent, blur, margin)
    ├── default.lua           # Default item styles (font, colors, padding)
    ├── settings.lua          # Font family + padding constants
    ├── colors.lua            # Active SketchyBar colors
    ├── items/
    │   ├── init.lua          # Assembles left/right brackets
    │   ├── apple.lua         # Apple logo → System Settings
    │   ├── spaces.lua        # 9 workspace indicators with app icons
    │   ├── battery.lua       # Battery percentage + PNG icon (pmset)
    │   ├── cpu.lua           # CPU percentage + PNG icon
    │   ├── memory.lua        # Memory pressure + PNG icon
    │   └── calendar.lua      # Date and time
    └── helpers/
        └── spaces_helper.py  # Python: queries OmniWM for windows/icons
```

---

## Key Conventions

### Shell & Scripting
- **All install scripts are `#!/bin/bash`** with `set -e`
- **Scripts/helpers** installed to `~/.local/bin/`
- **Cross-platform helpers** in `scripts/lib.sh`:
  - `link_file src dst` — symlinks, backs up existing regular files to `~/.dotfiles-backup-<timestamp>/`
  - `sed_i` — wraps `sed -i` for macOS (`sed -i ''`) vs Linux compatibility
- **Bash nullglob** is used before globbing (set via `shopt -s nullglob` and reset after with `shopt -u nullglob`)

### Color Scheme: Catppuccin Mocha
SketchyBar keeps only the active colors it currently references in `sketchybar/colors.lua`:

| Name      | Hex       | Usage                    |
|-----------|-----------|--------------------------|
| subtle    | `#9399b2` | Subtle text              |
| text      | `#cdd6f4` | Primary text             |
| love      | `#f38ba8` | Pink (active underline)  |
| red       | `#ed8796` | Low battery warning      |
| green     | `#a6da95` |                          |
| blue      | `#8aadf4` |                          |
| yellow    | `#eed49f` |                          |
| orange    | `#f5a97f` | Medium battery warning   |
| transparent | `0x00000000` | Transparent backgrounds |
| bg1       | `0x00000000` | Bracket background (transparent) |
| popup     | `0xf0181926` | Popup background       |

In Lua: colors use `0xAARRGGBB` format.  
In Ghostty config: standard theme name `Catppuccin Mocha`.  
In OmniWM `settings.toml`: RGB floats (e.g., accent border = `1.0, 0.37, 0.99` ~ iris).

### Fonts
- **Primary**: `Hack Nerd Font Mono`
- **sketchybar-app-font** (TTF) for workspace app icons — installed via GitHub release
- **SF Symbols** (brew cask) — available but not directly referenced in current config
- Nerd Font icons are still used in fastfetch. SketchyBar uses PNG assets for Apple, CPU, memory, battery, and extracted app icons for workspaces.

### Transparency & Blur
- Ghostty: `background-opacity = 0.5`, `background-blur-radius = 30`, `unfocused-split-opacity = 0.7`
- SketchyBar bar: `blur_radius = 30`, `color = colors.transparent`
- OmniWM quake terminal: `opacity = 0.8`

---

## Component Details

### Ghostty (`ghostty/config`, 41 lines)
- Theme: Catppuccin Mocha
- Font: Hack Nerd Font Mono 15px with calt/liga/clig/dlig features
- Cursor: bar style with blink
- macOS: transparent titlebar, non-native fullscreen, window shadows, `macos-option-as-alt = true`
- `command = ~/.local/bin/ghostty-init` — runs fastfetch + cat on terminal start
- Selection colors: `#585b70` bg, `#cdd6f4` fg
- Cell adjustment: +2 height, -1 width
- Padding: 12x8 balanced

### OmniWM (`omniwm/settings.toml`, 821 lines)
- **Default layout**: Dwindle
- **5 workspaces**: 1-3 Dwindle, 4 Niri (3 columns), 5 Dwindle
- **Gaps**: inner 10px, outer top 50px (for menubar), other sides 5px
- **Borders**: 5px, accent (iris) color `RGB(1.0, 0.37, 0.99)`
- **Quake terminal**: Option+`, 50% width/height, 80% opacity, centered
- **Routing mode**: macOS
- **13 appRules** with min window sizes (Chrome, Safari, Zen, Firefox, Dia, Spotify, Discord, Ghostty, Outlook, Messages, Codex, Command Terminal, Zed)
- **Hotkeys**: Workspace switching (Option+1-9), move windows (Option+Shift+1-9), focus arrows (Option+arrows), focus previous (Option+Tab), monitor cycling (Control+Command+Tab), layout toggle (Option+Shift+L), overview (Option+Shift+O), column width (Option+Period/Comma), balance sizes (Option+Shift+B), command palette (Control+Option+Space), menu (Control+Option+M), toggle fullscreen (Option+Return)
- Gestures: 4-finger trackpad, Option+Shift scroll modifier
- StatusBar: shows app names + workspace names
- WorkspaceBar: **disabled** (`xOffset = -3000`), but configured with accent color

### SketchyBar (Lua configs)
- **Top bar**: transparent, blur 30, y-offset 8, margin 128 (notch aware)
- **Left bracket**: Apple PNG logo → 9 workspace indicators with app icons (pink underline on active) → spacer
- **Center**: 200px hidden spacer (notch filler)
- **Right brackets**: CPU → memory → battery → date/time
- **Brackets**: `bg1` (`0x00000000`, transparent), corner radius 16, height 28, border 0
- **Items**: Hack Nerd Font Mono, Bold 12-13pt
- **Event-driven**: `omniwmctl watch active-workspace,windows-changed` triggers `space_update` event
- **Battery**: updates every 120s, on power source change, on system wake; colors: red ≤15%, orange ≤25%
- **Calendar**: updates every minute on routine/forced/system_woke events
- **sketchybar-toggle** runs in background for hide/show

### spaces_helper.py (Python helper)
- Queries `omniwmctl query workspaces --current --format json` for active workspace
- Queries `omniwmctl query windows --fields app,workspace --format json` for all windows
- Extracts `.icns` icons using `sips` (macOS), caches as PNG to `~/.config/sketchybar/app-icons/`
- Outputs: `active:<n>` on line 1, then `workspace_number:app1|path1,app2|path2,...` per line
- Uses `mdfind` to locate `.app` bundles by bundle ID

### JankyBorders (`jankyborders/bordersrc`, 9 lines)
- **Style**: round, width 6px, order above
- **Active color**: glow pink (`#ff63ff`)
- **Inactive color**: gradient (top-left green, bottom-right pink)
- **Background**: semi-transparent dark (`#2c2e34` at 19% alpha)
- **Installed via**: `felixkratz/formulae/borders` brew tap, started as brew service

### AeroSpace (`aero space/aerospace.toml`)
- **Gaps**: inner 8px, outer top 50px (for menubar), other sides 5px
- **Borders**: 5px, active `#cba6f7` (mauve), inactive `#585b70` (surface2)
- **9 workspaces** with Option+1-9 switching, Option+Shift+1-9 to move windows
- **Focus/move**: vim-style (Option+h/j/k/l, Option+Shift+h/j/k/l)
- **SketchyBar integration**: triggers `aerospace_workspace_change` event on workspace switch
- **Autostart**: `start-at-login = true`

### fastfetch (`fastfetch/config.jsonc`, 172 lines)
- **Logo**: random cat PNG (Kitty protocol), width 27, positioned left
- **Separator**: `` in gray
- **Color**: keys white, title/output bright, separator dark gray
- **Modules**: title, separator, OS, host, kernel, uptime, packages (combined), shell, terminal, separator, CPU (temp + P-core count), GPU (temp), memory, disk (/), separator, battery, local IP, locale, color palette

---

## Installer Flow (`configure.sh`)

1. Sources `scripts/lib.sh` (sets `DOTFILES` and `BACKUP_DIR` variables)
2. Runs a desktop-specific branch:
   - **macOS**: Ghostty, fastfetch, OmniWM, SketchyBar, JankyBorders, Neovim, AeroSpace.
   - **Linux + GNOME**: `gnome/install.sh` (which also runs the repo Ghostty/fastfetch installers in full mode), then Neovim. Does not install Hyprland/Waybar/Rofi.
   - **Other Linux**: Ghostty, fastfetch, Hyprland, Waybar, Rofi, Neovim.
3. Each sub-install.sh is idempotent (uses `link_file` with backup, `--force` installs)

---

## Important Paths

| Config | Destination |
|--------|-------------|
| Hyprland | `~/.config/hypr/` |
| AeroSpace | `~/.config/aerospace/aerospace.toml` |
| Ghostty (macOS) | `~/Library/Application Support/com.mitchellh.ghostty/config` |
| Ghostty (Linux) | `~/.config/ghostty/config` |
| JankyBorders | `~/.config/borders/bordersrc` |
| Neovim | `~/.config/nvim/init.lua` |
| OmniWM | `~/.config/omniwm/settings.toml` |
| Waybar | `~/.config/waybar/` |
| Rofi | `~/.config/rofi/` |
| GNOME snapshot payload | `~/.local/share/themes/.gnome-restore-*` |
| GNOME backups | `~/.dotfiles-backup-<timestamp>/gnome/` |
| SketchyBar | `~/.config/sketchybar/` |
| fastfetch | `~/.config/fastfetch/config.jsonc` |
| Cat images | `~/.config/fastfetch/cats/` + `~/Pictures/cats/` (symlink) |
| Scripts | `~/.local/bin/catfetch`, `~/.local/bin/ghostty-init` |
| Backups | `~/.dotfiles-backup-<timestamp>/` |

---

## Patterns & Rules for Editing

1. **Catppuccin Mocha colors must be consistent** across all files. If adding a new SketchyBar color, add it to `colors.lua` only when it is actually referenced.
2. **Icons** — SketchyBar widget icons live in `assets/icons/` and are copied to `~/.config/sketchybar/app-icons/`; workspace app icons are extracted by `spaces_helper.py`. Fastfetch may use Nerd Font v3 glyphs.
3. **Transparency** — stick to the 0.5 bg / 30 blur pattern for terminals, and `0x60XXXXXX` / `0x90XXXXXX` alpha patterns for sketchybar backgrounds.
4. **Hack Nerd Font Mono** is the single font family used everywhere. Don't add other font families without a strong reason.
5. **No shell rc files** should be added to this repo — it's strictly WM/visual layer.
6. **Installer scripts** must be idempotent, use `link_file()` from `lib.sh`, handle macOS/Linux differences via `uname -s`, and support both standalone execution and sourcing from `configure.sh`.
7. **Sketchybar Lua** uses the `sbar` global from SbarLua. Follow the existing pattern: `require()` for modules, `sbar.add()` for items, event subscriptions via `sbar.subscribe()`.
8. **OmniWM hotkeys** — `Unassigned` bindings are reserved for future use. Don't remove them; add new hotkeys by changing `Unassigned` to a real binding.
9. **Python helpers** — use only stdlib + `subprocess` (no pip dependencies). macOS-specific tools (`sips`, `mdfind`, `omniwmctl`) are expected.
10. **Lua style**: 2-space indentation, no trailing semicolons, `snake_case` for locals, `require("module")` at top. Align table keys with spaces.
11. **Bash style**: `set -e` at top, `snake_case` for local variables, `"$var"` quoting, `/dev/null` redirection for noisy commands with `|| true`.

## Hyprland-Specific Patterns

### Hyprland Config (`hyprland/hyprland.conf`)
- Main entry point uses plain Hyprland syntax (non-Lua) for simplicity
- **Key bindings**: SUPER+T for terminal, SUPER+Q kill active, SUPER+M exit, SUPER+E file manager, SUPER+V toggle float, SUPER+SPACE rofi launcher
- **Workspaces**: SUPER+1-10 switch, SUPER+SHIFT+1-10 move windows
- **Focus**: SUPER+arrow keys to move focus, SUPER+SHIFT+arrow keys to move windows
- **Resize**: SUPER+= and SUPER+- to resize active window horizontally
- **Scroll**: SUPER+mouse wheel to switch workspaces
- **Input**: sensitivity 0.5, natural scroll enabled
- **General**: gaps_out 10, border_size 4, rainbow active border, inactive border gray
- **Animations**: borderangle animation with loop for rainbow border effect
- **Autostart**: waybar (with SUPER+SHIFT+W to restart waybar)

### Hyprland Config (`hyprland.conf`)
- Single plain config file — no Lua dependency. Sources `colors.conf` for color variables.
- Covers all settings: environment, monitor, input, gestures, general, decoration, animations, layout, misc, window rules, keybindings, autostart
- **Key bindings**: SUPER+RETURN for terminal, SUPER+Q kill active, SUPER+Space launcher, SUPER+1-10 workspaces, SUPER+SHIFT+1-10 move windows, SUPER+arrows focus, SUPER+SHIFT+arrows resize, multimedia keys
- **Workspaces**: 10 workspaces with SUPER+1-10, SUPER+SHIFT+1-10 to move windows
- **Focus**: SUPER+arrow keys, SUPER+mouse drag to move/resize
- **Resize**: SUPER+SHIFT+arrows to resize active window
- **Scroll**: SUPER+mouse wheel to switch workspaces
- **Input**: us layout, alt_shift_toggle group switch, natural scroll on touchpad
- **Decorations**: rounding 10, active_opacity 1.0, inactive_opacity 0.9, blur enabled (4 passes, xray), shadow enabled
- **Animations**: 14 bezier curves, popin for windows, slide for layers/workspaces, 10 speed for border
- **Environment**: Wayland env vars (OZONE_PLATFORM, XDG_SESSION_TYPE, QT_QPA_PLATFORM, etc.), Bibata cursor, xwayland force_zero_scaling
- **Window rules**: float and center for pavucontrol, blueman-manager, gnome-calculator, nm-connection-editor, screenshare picker, picture-in-picture

### Autostart
- `exec-once` entries in `hyprland.conf`:
  - Exports WAYLAND_DISPLAY and XDG_CURRENT_DESKTOP via dbus
  - Restarts xdg-desktop-portal services
  - Starts: awww-daemon, waybar, polkit-gnome, swaync, hypridle, cliphist store
  - Sets cursor: Bibata-Modern-Ice 24
  - Restores wallpaper, loads GTK settings

### Waybar (`waybar/config.jsonc`)
- Top bar, height 36, margin 3/50/50
- Left: workspace indicators (all outputs, persistent 10 workspaces, window icons)
- Right: custom/volume (scroll for volume, click for pavucontrol), custom/wifi (click for network menu), custom/cpu (temp + usage), custom/gpu (temp + utilization), clock#date, clock#time
- Scripts use JSON return format with icons and classes
- **Style**: Rose Pine inspired, JetBrains Mono Nerd Font, rounded transparent backgrounds, border radius 16px

### Rofi (`rofi/config.rasi`)
- Rose Pine color scheme (#1a1a2e bg, #c4a7e7 accent, #e0def4 fg)
- 640px width, rounded 20px, 14px font
- 8 lines, vertical layout, 28px icons
- Multiple theme variants for different use cases (cliphist, compact, screenshot, short, themes, hyprshade, ocr-lang)

## Installing on a New System

1. Clone this repo: `git clone <url> ~/.dotfiles`
2. Run `./configure.sh` from the repo root
3. Or run individual install.sh scripts: `./hyprland/install.sh`, `./waybar/install.sh`, `./rofi/install.sh`

Each script is idempotent and backs up existing configs.

## GNOME Snapshot (`gnome/`)

- `install.sh` restores the captured CachyOS GNOME 51.1 desktop, standalone or sourced by `configure.sh` inside GNOME on Linux. Run it as the desktop user, then log out/in. Full mode runs the repo Ghostty/fastfetch installers, so those configs stay repo-managed; the snapshot copy is fallback.
- Modes: full, `--appearance-only`, `--extensions-only`, `--settings-only`. Other flags: `--check`, `--dry-run`, `--no-packages`, `--skip-monitors`, `--with-apps`, `--with-flatpaks`, `--system-settings`, `--gdm`, `--allow-version-mismatch`.
- `capture.py` is read-only and writes atomically to `manifest.json`, `settings.dconf`, `INVENTORY.md`, `optional-packages.txt`, `flatpaks.txt`, `SHA256SUMS`, and `assets/`. Use `--preview` first.
- `snapshot.py` is shared stdlib-only code for dconf parsing, HOME tokens, checksums, archive validation/extraction, and inventory. `restore.py` validates, plans, prepares, and verifies; `rollback.sh` restores a run from its backup.
- Preserve the actual captured Catppuccin Macchiato/Mauve appearance, even where it differs from other components. Do not replace it with the repo's Mocha defaults.
- Keep archives portable: HOME-relative members and relative symlinks. Snapshot targets cover `.config/`, `.local/`, `.icons/`, and the ThemeManager `.var/app/io.github.granafilo.ThemeManager/` backup path only. Do not capture credentials, app data, browser profiles, or keyrings.
- Settings use `@GNOME_HOME@`; restore rewrites it to the destination HOME. Fixed-schema extension defaults are generated. Relocatable schemas cannot have per-instance schema defaults, so their values live only in dconf.
- Monitor hardware is detected from Mutter/monitors.xml. On mismatch or `--skip-monitors`, `monitors.xml` is skipped and Dash to Panel keys containing the captured `VENDOR-SERIAL` are filtered.
- `install.sh --check` is read-only. `test_restore.py` must run full, appearance, extensions, settings, dry-run, rollback, and repeat tests in isolated HOMEs with private D-Bus/dconf; set all isolated env vars before launching `dbus-run-session` so activated services cannot touch the live desktop. Never run a live restore just to test a change.
- Snapshot code/assets target GNOME 51.1; do not bypass version checks automatically. Flatpaks and optional apps are opt-in. GDM auto-login is never restored. See `gnome/README.md` for dependencies and hardware notes.
