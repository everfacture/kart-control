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

## What STOP does
- STOP goes ahead of anything queued and is resent every 0.7 s until the kart reports it is locked and not rolling. After 3 s without that, or at once if there is no connection, the card tells the usher to stop the kart by hand.
- After STOP only a time button (Start ride) can turn the kart on. A kart that comes back on by itself is stopped again.
- An unconfirmed STOP survives a dropped connection and a page reload, and is sent first on reconnect.
- If the time limit can't be sent, or the kart shows no countdown within 6 s, the app stops the kart and says so.
- Use one phone per kart. A phone that stopped a kart will stop it again if it reconnects, even if another phone started a new ride.

## Not yet verified on a real kart
Static decode only. Check at the track: STOP (0x85 b5=0) halts the kart; the timer counts down; speed modes map Slow=2, Medium=1, Fast=0.

### Track checklist (no child on the kart, an adult ready to grab it, wheels off the ground first)
STOP
- [ ] Riding, press STOP: the kart stops and the card says Stopped with no red warning. If the kart stops but the warning stays, the on/off or speed reading is decoded wrong.
- [ ] Press STOP twice more: the kart stays off.
- [ ] After STOP tap Slow, Medium, Fast: the kart stays off. Start ride: it runs again.
- [ ] Note how it stops: brakes, or just rolls to a halt.

Dropped connection
- [ ] Turn the phone's Bluetooth off mid-ride: does the kart carry on or stop? The card says Lost contact.
- [ ] Press STOP while disconnected, then turn Bluetooth on: the kart stops when it reconnects.
- [ ] Switch the kart off and on: does it start up able to drive?

Timer
- [ ] Start 5 min: the card counts down from about 5:00 and the kart stops itself at 0:00. Then tap a speed: the kart stays off.
- [ ] Change the time mid-ride: the countdown changes.
- [ ] Owner settings Apply before a ride, then Start: the countdown still runs.
