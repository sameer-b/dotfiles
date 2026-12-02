# GNOME desktop snapshot

This folder restores Sam's GNOME desktop captured on December 2, 2026, with **GNOME Shell 51.1** on CachyOS. The active theme is **Catppuccin Macchiato Mauve Dark**, the icon theme is **Papirus Catppuccin Macchiato Mauve**, and the cursor is **Catppuccin Macchiato Lavender**. The snapshot preserves the installed configuration, including GTK configuration that differs from the GNOME theme settings.

The snapshot is self-contained: themes, icons, cursors, wallpapers, extensions, extension schemas, selected system icon parents, and the fonts GNOME actually resolves are bundled as archives. No theme, icon, or extension downloads are required.

## Restore on a fresh CachyOS GNOME installation

Clone the entire dotfiles repository, sign in to **GNOME**, open a terminal, and run as your regular desktop user:

```bash
./gnome/install.sh
```

Log out and back in afterward so GNOME Shell discovers the restored extension files. The installer does not end the current session.

Keep the repository at its chosen location: the Ghostty config symlink and startup wrapper use the repository's assets and fastfetch configuration. The installer verifies the snapshot, checks GNOME and disk space, installs required packages with `sudo pacman`, extracts the payload into `~/.local/share/themes/.gnome-restore-*`, backs up replaced files, applies settings, and verifies the result. If installation fails after changes begin, it attempts an automatic rollback using the backup from that run.

From the repository root, `./configure.sh` detects GNOME and runs this installer plus Neovim instead of the Hyprland/Waybar/Rofi stack. On macOS and non-GNOME Linux it keeps the previous desktop-specific behavior.

## Options

| Option | Effect |
| --- | --- |
| `--check` | Verify checksums and archive member/link paths without changing anything. |
| `--dry-run` | Show mode, monitor decision, target counts, and missing packages; make no changes. |
| `--no-packages` | Do not install packages; assumes GNOME and required dependencies exist. |
| `--with-apps` | Also install `optional-packages.txt` (browsers, games, media and utility apps). |
| `--with-flatpaks` | Install the captured Flatpak applications; skipped by default. |
| `--appearance-only` | Restore themes, icons, cursors, fonts, wallpapers, and appearance settings only. |
| `--extensions-only` | Restore extension files and extension settings/state only. |
| `--settings-only` | Restore settings only; does not provide themes or other files. |
| `--skip-monitors` | Do not install `monitors.xml`; filter hardware-specific Dash to Panel keys. |
| `--system-settings` | Apply captured `/etc` schema overrides, environment.d, GTK, and font config with `sudo`. |
| `--gdm` | Apply a sanitized GDM `custom.conf`; automatic login is never restored. |
| `--allow-version-mismatch` | Bypass the GNOME major-version guard. Extensions may not work. |

Monitor settings are restored automatically only when the destination monitor set matches the captured hardware. Otherwise they are skipped. Use `DOTFILES_GNOME_FORCE_MONITORS=1` to restore `monitors.xml` anyway.

The default mode resets `/org/gnome/` and `/org/gtk/` before loading the snapshot. The partial modes avoid that reset and preserve unrelated settings. `--settings-only` intentionally leaves wallpaper files, themes, and extensions unavailable.

## What is included

- 1,751 captured GSettings keys across 116 schemas: appearance, input, shortcuts, window behavior, workspaces, power, notifications, favorites, application folders, file chooser behavior, and GNOME application preferences.
- 28 relocatable schema instances, including extension child schemas, App Folders, and ArcMenu folders.
- All ten installed extensions with exact-code archives, schemas, translations, assets, and settings. Fixed-path extension preferences are also generated as schema defaults so extension **Reset** returns to the captured values.
- Every user theme and icon/cursor pack, inactive alternatives included, plus inherited system icon parents and the GTK 3 `adw-gtk3` system themes.
- All user wallpapers, the active desktop/lock-screen wallpaper, GTK 3/4 CSS and assets, Qt 5/6 appearance config, XSettings, Flatpak theme access, ThemeManager backups, cursor fallback, and application launchers.
- Monitor layout, MIME/default applications, autostart entries, desktop-related systemd user service definitions, Ghostty and fastfetch config, bundled fallback fonts, and Flatpak override metadata.
- A package/version inventory, extension inventory and URLs in `manifest.json`, a human-readable `INVENTORY.md`, and SHA-256 checksums for the payload.

Current totals: **159 archives, 216.6 MiB compressed, 743.8 MiB of listed file data**. Extraction plus backups can use several GiB of disk because many small icon files consume more space on disk than their content size.

| Extension | Version | Captured state |
| --- | --- | --- |
| ArcMenu | 74 | Enabled |
| Blur my Shell | 78 | Enabled |
| Caffeine | 61 | Enabled |
| Dash to Panel | 74 | Enabled |
| Extension List | 46 | Enabled |
| Just Perfection | 37 | Enabled |
| Quake Terminal | 43 | Enabled |
| Status Tray | 34 | Enabled |
| User Themes | 78 | Enabled |
| Vitals | 86 | Disabled |

The enabled-extension setting contains a stale `apps-menu@gnome-shell-extensions.gcampax.github.com` entry. That extension is absent from this machine, so it is recorded but excluded from the restored enabled list. This prevents a fresh installation from enabling a system copy that was not running here.

## Packages and Flatpak

`packages.txt` contains the GNOME session, schema tools, core desktop, and terminal appearance dependencies. `optional-packages.txt` contains browsers, Steam, Discord, Dolphin, VLC, GNOME utility applications, Qt configuration tools, and Flatpak; install those with `--with-apps`.

The installer fails if a required package is unavailable rather than leaving out an application. CachyOS repositories must provide `helium-browser-bin`, and Steam requires multilib. Packages are installed at repository versions, not pinned to the captured versions.

Flatpak applications are never installed by default. `--with-flatpaks` reads `flatpaks.txt` and installs missing applications; captured origin remotes are used when configured, otherwise the installer falls back to `flathub`. Sandbox access is validated from host-visible paths only when a real Flatpak sandbox test is unavailable.

## Matching the original desktop

For the closest match, use GNOME Shell 51 and the same display hardware. The installer requires **GNOME major version 51** by default because extension compatibility depends on GNOME's version. Repository updates can change patch versions and behavior even with identical settings and assets.

`monitors.xml` and Dash to Panel's per-monitor keys preserve the Dell S3422DWG, monitor ID `DEL-7364KK3`, at 3440x1440 and approximately 100 Hz, including the disabled DP output. Different displays receive their own layout or skip the monitor configuration automatically.

This snapshot captures the user's visual desktop, not the operating system, drivers, user accounts, browser profiles, application data, games, shell startup files, or editor configuration. Credentials, keyrings, SSH/GPG keys, Wi-Fi/VPN secrets, shell history, and documents are not captured. Settings whose key names match password, secret, token, credential, or private-key patterns are scrubbed during capture.

Symlinks that point outside the home directory are not bundled because they cannot be represented portably; a service enablement symlink may need to be recreated after restoring its unit. The configured `Hack Nerd Font Mono` is not installed on this machine, so no Hack font files exist to bundle. GNOME and the terminal currently resolve to the bundled Noto/Adwaita fallback fonts; install Hack Nerd Font separately if the original typing/terminal appearance is required.

## System-level settings

The default installer does not modify system files. `--system-settings` can restore captured GSettings schema overrides, `/etc/environment.d`, `/etc/gtk-3.0`, `/etc/gtk-4.0`, `/etc/fonts/local.conf`, and non-empty `/etc/environment`. `--gdm` can restore a sanitized GDM `custom.conf`. Existing files are backed up under the run's backup directory.

GDM automatic login and authentication policy are deliberately never restored. GDM changes take effect at the next login or reboot; the installer does not restart GDM.

## Check, refresh, and test

Validate checksums and archive safety without packages or desktop changes:

```bash
./gnome/install.sh --check
```

On a compatible system with packages already installed:

```bash
./gnome/install.sh --no-packages
```

To refresh the snapshot from the current GNOME session:

```bash
./gnome/capture.py --preview
./gnome/capture.py
./gnome/install.sh --check
```

Capture is read-only with respect to the desktop and replaces `manifest.json`, `settings.dconf`, `INVENTORY.md`, `optional-packages.txt`, `flatpaks.txt`, `SHA256SUMS`, and `assets/` atomically after verification. Review the diff before committing.

The integration test uses disposable home directories with spaces in their names, private D-Bus sessions, and isolated dconf databases. It checks full restore, extension defaults, themes/icons/wallpapers, path relocation, Flatpak overrides, rollback, repeat restoration, appearance-only, extensions-only, settings-only, monitor filtering, dry runs, and confirms that live desktop settings do not change:

```bash
./gnome/test_restore.py
```

The test suite also checks corrupted archive rejection, incompatible GNOME-version rejection, rollback after an injected mid-install failure, and two consecutive captures into a temporary snapshot. These are filesystem and settings-backend tests. The restored extensions and appearance have **not** been validated in a fresh GNOME graphical session or a disposable VM; no fresh install or nested desktop was available for this work. The current desktop was not used as a restore target, and dconf remained unchanged during the isolated tests. Flatpak theme access was checked from host configuration, not from inside a Flatpak sandbox. Treat these as the remaining UI and sandbox validation steps; dconf equality alone does not establish pixel-identical behavior.

## Backups and undo

Existing managed files, directories, and symlinks are moved to `~/.dotfiles-backup-<timestamp>/`. GNOME/GTK settings are backed up as `gnome/org-gnome.dconf` and `gnome/org-gtk.dconf`. Each run writes `gnome/rollback.json` and sidecar path lists.

Undo the most recent GNOME install with:

```bash
./gnome/rollback.sh ~/.dotfiles-backup-YYYYMMDD-HHMMSS
```

Rollback restores files and settings, removes the run's payload when it is no longer referenced, and keeps the backup directory for manual recovery. System-level changes require `sudo`; if the backup contains them, rollback restores them too.

Each run extracts a payload into `~/.local/share/themes/.gnome-restore-*`. Installed links and backups can reference those directories. Keep a payload while any link or backup references it. Old payloads and backup directories can be removed once they are no longer needed.
