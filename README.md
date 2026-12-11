# Kart Control

A one-page web app that replaces the vendor GO-KART Android app (com.li.gokart 1.0.2). Ushers open a link and control karts over Bluetooth. Nothing to install.

- `index.html`: the whole app. Plain HTML/JS, no build step, uses Web Bluetooth.
- `PROTOCOL.md`: the kart's BLE commands, decoded from the vendor APK.
- `test_app.py`: end-to-end test against a fake kart. Run with
  `CHROME=$(ls ~/.cache/ms-playwright/chromium_headless_shell-*/*/chrome-headless-shell | tail -1) /home/linuxbrew/.linuxbrew/bin/python3.14 -I test_app.py`
- Deploy (ships only index.html): `d=$(mktemp -d) && cp index.html $d/ && wrangler pages deploy $d --project-name kart-control --branch main`

## Works on
- Android: Chrome. Must be opened from the https link; a downloaded .html file can't use Bluetooth.
- iPhone: Safari has no Web Bluetooth. Use the free Bluefy browser.

## Not yet verified on a real kart
Static decode only. Check at the track: STOP (0x85 b5=0) halts the kart; the timer counts down; speed modes map Slow=2, Medium=1, Fast=0.
