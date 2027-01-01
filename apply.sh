#!/bin/sh
# calm-desktop: apply the calm desktop to this Mint Cinnamon laptop.
# Safe to run again (after a Mint upgrade or a reinstall). Every line is one plain setting.
# To undo everything: dconf load /org/cinnamon/ < docs/cinnamon-before-2026-11-25.dconf

# 1. Themes: rebuild calm-paper and calm-ink from this Mint's own Mint-Y.
python3 -I /home/shakil/Projects/calm-desktop/build-themes.py

# 2. Look: calm-ink by default; calm-paper is there for bright days.
gsettings set org.cinnamon.desktop.interface gtk-theme 'calm-ink'
gsettings set org.gnome.desktop.interface gtk-theme 'calm-ink'
gsettings set org.cinnamon.theme name 'calm-ink'
python3 -I /home/shakil/Projects/calm-desktop/calm-icons.py
python3 -I /home/shakil/Projects/calm-desktop/build-icons.py
gsettings set org.cinnamon.desktop.interface icon-theme 'calm-mono-dark'
gsettings set org.gnome.desktop.interface icon-theme 'calm-mono-dark'
# The wallpaper lives in calm-wallpapers, its own repo; fetch it if it isn't here, else bring it up to date.
if [ -d /home/shakil/Projects/calm-wallpapers/.git ]; then
  git -C /home/shakil/Projects/calm-wallpapers pull --ff-only
else
  git clone https://github.com/therealshakil/calm-wallpapers.git /home/shakil/Projects/calm-wallpapers
fi
gsettings set org.cinnamon.desktop.background picture-uri 'file:///home/shakil/Projects/calm-wallpapers/wallpapers/dark/lamp-in-plaster-16x9.png'
gsettings set org.cinnamon.desktop.background picture-options 'zoom'

# 3. Type: Atkinson Hyperlegible (user font, ~/.local/share/fonts/atkinson-hyperlegible).
gsettings set org.cinnamon.desktop.interface font-name 'Atkinson Hyperlegible 10'
gsettings set org.gnome.desktop.interface font-name 'Atkinson Hyperlegible 10'
gsettings set org.gnome.desktop.interface document-font-name 'Atkinson Hyperlegible 10'
gsettings set org.cinnamon.desktop.wm.preferences titlebar-font 'Atkinson Hyperlegible Bold 10'
gsettings set org.nemo.desktop font 'Atkinson Hyperlegible 10'

# 4. Stillness: no effects, no animations.
gsettings set org.cinnamon desktop-effects false
gsettings set org.cinnamon desktop-effects-workspace false
gsettings set org.cinnamon desktop-effects-on-menus false
gsettings set org.cinnamon desktop-effects-on-dialogs false
gsettings set org.cinnamon desktop-effects-change-size false
gsettings set org.cinnamon startup-animation false
gsettings set org.cinnamon.desktop.interface enable-animations false
gsettings set org.gnome.desktop.interface enable-animations false

# 5. Quiet: small calm notification popups (styled in build-themes.py); nothing on the desktop; a trimmed panel.
gsettings set org.cinnamon.desktop.notifications display-notifications true
gsettings set org.nemo.desktop show-desktop-icons false
python3 -I /home/shakil/Projects/calm-desktop/quiet-applets.py

# 5b. macOS-like layout: slim top bar and a centred Plank Reloaded dock.
# Needs Plank Reloaded installed once: sudo sh /home/shakil/Projects/calm-desktop/install-plank.sh
python3 -I /home/shakil/Projects/calm-desktop/calm-dock.py

# 5c. Lock screen: the clock stays still, in calm's face; no notification count, no album art.
gsettings set org.cinnamon.desktop.screensaver floating-widgets false
gsettings set org.cinnamon.desktop.screensaver show-info-panel false
gsettings set org.cinnamon.desktop.screensaver show-album-art false
gsettings set org.cinnamon.desktop.screensaver font-time 'Atkinson Hyperlegible 56'
gsettings set org.cinnamon.desktop.screensaver font-date 'Atkinson Hyperlegible 18'
gsettings set org.cinnamon.desktop.screensaver font-message 'Atkinson Hyperlegible 12'
gsettings set org.cinnamon.desktop.screensaver date-format '%A %-e %B'

# 5d. Login screen: slick-greeter can't read /home, so it needs the calm pieces copied out once.
# Run with sudo, and again after rebuilding the themes: sudo sh /home/shakil/Projects/calm-desktop/login-screen.sh

# 5d2. Boot screen: calm's desk light, still. Needs your password, so it's run by hand, once:
# pkexec sh /home/shakil/Projects/calm-desktop/boot-screen.sh   (add --mint to go back)

# 5e. Tiling: gTile, with an even-thirds layout and an 8 px gap kept in place across gTile updates.
# Super+G opens the grid; 2 picks Thirds; 5 tiles open windows into 1/3 and 2/3, 6 into three columns. Spec: docs/specs/002-tiling.md
python3 -I /home/shakil/Projects/calm-desktop/tiling.py
mkdir -p /home/shakil/.config/systemd/user
ln -sf /home/shakil/Projects/calm-desktop/systemd/gtile-gap-patch.path /home/shakil/.config/systemd/user/gtile-gap-patch.path
ln -sf /home/shakil/Projects/calm-desktop/systemd/gtile-gap-patch.service /home/shakil/.config/systemd/user/gtile-gap-patch.service
systemctl --user daemon-reload
systemctl --user enable --now gtile-gap-patch.path gtile-gap-patch.service
# A grid button on the top bar does the same as Super+G. Needs xdotool once: pkexec apt install -y xdotool
python3 -I /home/shakil/Projects/calm-desktop/calm-applet.py calm-tile@calm-desktop

# 5f. Workspaces: One, Two, Three and more when wanted, a switcher by the menu, Super+number to go there.
python3 -I /home/shakil/Projects/calm-desktop/workspaces.py

# 5f2. Menu button: calm's desk light in place of Mint's ring. To go back: calm-menu.py --mint
python3 -I /home/shakil/Projects/calm-desktop/calm-menu.py

# 5g. AI status: quiet Still Vessel icon on the top bar showing Claude Code, Antigravity
# and Codex limits, confirmed public outages, and active local sessions. Spec: docs/specs/004-calm-ai.md
ln -sf /home/shakil/Projects/calm-desktop/systemd/calm-ai-status.service /home/shakil/.config/systemd/user/calm-ai-status.service
ln -sf /home/shakil/Projects/calm-desktop/systemd/calm-ai-status.timer /home/shakil/.config/systemd/user/calm-ai-status.timer
systemctl --user daemon-reload
systemctl --user enable --now calm-ai-status.timer
python3 -I /home/shakil/Projects/calm-desktop/calm-ai-setup.py

# 5g2. Codex: its hooks (AI status and the two guards), the skills, and a quiet terminal.
python3 -I /home/shakil/Projects/calm-desktop/codex-setup.py
python3 -I /home/shakil/Projects/calm-desktop/calm-applet.py calm-ai@calm-desktop

# 5g3. Claude Code: where-we-were, a quiet reminder of the last session when a new one opens.
# It lives in claude-mods, a private repo; without it this step is skipped. To switch it off, delete the alias in ~/.bashrc.
if [ -d /home/shakil/Projects/claude-mods/.git ]; then
  git -C /home/shakil/Projects/claude-mods pull --ff-only
else
  GIT_TERMINAL_PROMPT=0 git clone https://github.com/therealshakil/claude-mods.git /home/shakil/Projects/claude-mods
fi
if [ -d /home/shakil/Projects/claude-mods/where-we-were ] && ! grep -q 'claude-mods/where-we-were' /home/shakil/.bashrc; then
  printf '%s\n' '' '# where-we-were: shows the last Claude session when a new one opens. Delete this line to switch it off.' "alias claude='claude --plugin-dir ~/Projects/claude-mods/where-we-were'" >> /home/shakil/.bashrc
fi

# 5h. Live stats: CPU, memory, network and battery in one applet, in the place of Mint's battery applet,
# whose controls it keeps. To go back: calm-stats-bar.py --mint. Spec: docs/specs/006-live-stats.md
python3 -I /home/shakil/Projects/calm-desktop/calm-stats-bar.py

# 6. Files: Nemo in list view, with less chrome.
gsettings set org.nemo.preferences default-folder-viewer 'list-view'
gsettings set org.nemo.window-state start-with-menu-bar false
gsettings set org.nemo.window-state start-with-status-bar false
gsettings set org.nemo.window-state network-expanded false
gsettings set org.nemo.preferences show-compact-view-icon-toolbar false
gsettings set org.nemo.preferences show-icon-view-icon-toolbar false
gsettings set org.nemo.preferences show-list-view-icon-toolbar false
gsettings set org.nemo.preferences show-edit-icon-toolbar false

# 6b. Previews: space in Nemo opens calm-preview. Spec: docs/specs/005-calm-preview.md
# Uses what Mint already has, plus Nemo's Python support (python-nemo). Restart Nemo after: nemo -q
mkdir -p /home/shakil/.local/share/dbus-1/services /home/shakil/.local/share/nemo-python/extensions /home/shakil/.config/autostart
ln -sf /home/shakil/Projects/calm-desktop/preview/org.nemo.Preview.service /home/shakil/.local/share/dbus-1/services/org.nemo.Preview.service
ln -sf /home/shakil/Projects/calm-desktop/preview/calm-preview-nemo.py /home/shakil/.local/share/nemo-python/extensions/calm-preview-nemo.py
ln -sf /home/shakil/Projects/calm-desktop/autostart/calm-preview.desktop /home/shakil/.config/autostart/calm-preview.desktop

# 7. Light and dark: calm-mode follows the theme (wallpaper, icons, panel, apps) from login onward.
mkdir -p /home/shakil/.config/autostart
ln -sf /home/shakil/Projects/calm-desktop/autostart/calm-mode.desktop /home/shakil/.config/autostart/calm-mode.desktop
python3 -I /home/shakil/Projects/calm-desktop/calm-applet.py

# 8. Browser: Firefox, linked to calm-firefox's prefs and stylesheets (restart Firefox after).
# calm-firefox is its own repo (it serves any Firefox); fetch it if it isn't here, else bring it up to date.
if [ -d /home/shakil/Projects/calm-firefox/.git ]; then
  git -C /home/shakil/Projects/calm-firefox pull --ff-only
else
  git clone https://github.com/therealshakil/calm-firefox.git /home/shakil/Projects/calm-firefox
fi
xdg-settings set default-web-browser firefox.desktop
mkdir -p /home/shakil/.mozilla/firefox/snmwf616.default-release/chrome
ln -sf /home/shakil/Projects/calm-firefox/user.js /home/shakil/.mozilla/firefox/snmwf616.default-release/user.js
ln -sf /home/shakil/Projects/calm-firefox/chrome/userChrome.css /home/shakil/.mozilla/firefox/snmwf616.default-release/chrome/userChrome.css
# Content sheets: Firefox only follows @import inside the profile's chrome folder (not through a symlinked
# userContent.css, not by absolute path), so each sheet is linked in and a real userContent.css imports them.
# A missing sheet is skipped.
if [ -d /home/shakil/Projects/calm-hackernews/.git ]; then
  git -C /home/shakil/Projects/calm-hackernews pull --ff-only
else
  git clone https://github.com/therealshakil/calm-hackernews.git /home/shakil/Projects/calm-hackernews
fi
if [ -d /home/shakil/Projects/calm-github/.git ]; then
  git -C /home/shakil/Projects/calm-github pull --ff-only
else
  git clone https://github.com/therealshakil/calm-github.git /home/shakil/Projects/calm-github
fi
ln -sf /home/shakil/Projects/calm-firefox/chrome/userContent.css /home/shakil/.mozilla/firefox/snmwf616.default-release/chrome/calm-firefox-content.css
ln -sf /home/shakil/Projects/calm-hackernews/calm-hackernews.css /home/shakil/.mozilla/firefox/snmwf616.default-release/chrome/calm-hackernews.css
ln -sf /home/shakil/Projects/calm-github/calm-github.css /home/shakil/.mozilla/firefox/snmwf616.default-release/chrome/calm-github.css
rm -f /home/shakil/.mozilla/firefox/snmwf616.default-release/chrome/userContent.css
printf '%s\n' "/* Written by calm-desktop's apply.sh. Firefox only follows imports inside this folder, so each sheet is a link here. */" '@import url("calm-firefox-content.css");' '@import url("calm-hackernews.css");' '@import url("calm-github.css");' > /home/shakil/.mozilla/firefox/snmwf616.default-release/chrome/userContent.css

# 8b. Ladybird, if it's here: its own settings, calmed. Close Ladybird first; it's skipped while open.
python3 -I /home/shakil/Projects/calm-desktop/calm-ladybird.py
