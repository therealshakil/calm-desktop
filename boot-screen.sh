#!/bin/sh
# calm-desktop: calm's desk light on the boot screen, in place of Mint's logo. Still, on dark ink.
# Run with pkexec; Mint updates leave it alone. To go back: pkexec sh .../boot-screen.sh --mint
# Only the newest kernel's startup files change, so older kernels in the boot menu keep Mint's screen.
set -e
THEMES=${THEMES:-/usr/share/plymouth/themes}  # another folder means a dry run: build the theme, change nothing else
MINT=/usr/share/plymouth/themes/mint-logo
LAMP="$(dirname "$(readlink -f "$0")")/boot/lamp.png"

if [ "$1" = "--mint" ]; then
  update-alternatives --auto default.plymouth
  update-initramfs -u
  echo "Mint's boot screen is back."
  exit 0
fi

# Mint's own theme with the pictures swapped: same parts, so a password or a message still shows as before.
NEW="$THEMES/calm"
rm -rf "$NEW"
mkdir -p "$NEW"
for part in bullet capslock entry keyboard keymap-render lock; do cp "$MINT/$part.png" "$NEW/"; done
# Every frame is the same picture, so nothing moves.
for frame in "$MINT"/animation-*.png "$MINT"/throbber-*.png; do cp "$LAMP" "$NEW/$(basename "$frame")"; done
sed -e 's/^Name=.*/Name=calm/' -e "s/^Description=.*/Description=calm's desk light, still/" \
    -e 's|^ImageDir=.*|ImageDir=/usr/share/plymouth/themes/calm|' \
    -e 's/^\(Background\(Start\|End\)Color\)=.*/\1=0x1B1814/' "$MINT/mint-logo.plymouth" > "$NEW/calm.plymouth"
chmod -R a+rX "$NEW"
grep -q '^ImageDir=/usr/share/plymouth/themes/calm$' "$NEW/calm.plymouth"
grep -q '^BackgroundStartColor=0x1B1814$' "$NEW/calm.plymouth"
[ "$THEMES" = /usr/share/plymouth/themes ] || { echo "dry run: built $NEW"; exit 0; }

update-alternatives --install "$THEMES/default.plymouth" default.plymouth "$NEW/calm.plymouth" 100
update-alternatives --set default.plymouth "$NEW/calm.plymouth"
update-initramfs -u
echo "The boot screen is calm. You'll see it the next time the laptop starts."
