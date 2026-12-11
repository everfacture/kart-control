"""End-to-end test: loads index.html in headless Chromium with a fake kart behind navigator.bluetooth.

Run: /home/linuxbrew/.linuxbrew/bin/python3.14 -I test_app.py   (URL=https://ibby.is-a.dev/kart-control/ to test live)
Checks the exact bytes each button writes against the vendor protocol (PROTOCOL.md).
"""
import functools, http.server, os, pathlib, threading
from playwright.sync_api import sync_playwright

HERE = pathlib.Path(__file__).parent

FAKE_KART = """
(() => {
  window.__writes = [];
  const listeners = [];
  const frame = (cmd, bytes) => { const f = new Uint8Array(20); f.set([0xaa,0x55]); f.set([cmd,0x14,0,0x5a],16);
    for (const i in bytes) f[2 + +i] = bytes[i]; return new DataView(f.buffer); };
  window.__notify = (cmd, bytes) => listeners.forEach(fn => fn({target: {value: frame(cmd, bytes)}}));
  const nt = { addEventListener: (_, fn) => listeners.push(fn), startNotifications: async () => {} };
  const wr = { properties: {write: true}, writeValueWithResponse: async b => { window.__writes.push(Array.from(b)); } };
  const device = { id: 'k1', name: 'GO-KART-07', addEventListener() {},
    gatt: { connect: async () => ({ getPrimaryService: async () => ({ getCharacteristic: async u => u === 0xab01 ? wr : nt }) }) } };
  Object.defineProperty(navigator, 'bluetooth', { value: { requestDevice: async () => device } });
  window.prompt = () => 'Kart 7';
})();
"""

def hexs(w): return ' '.join(f'{b:02x}' for b in w)

def main():
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=HERE)
    http.server.SimpleHTTPRequestHandler.log_message = lambda *a: None
    srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = os.environ.get('URL') or f'http://127.0.0.1:{srv.server_port}/index.html'   # URL= tests the live site
    ok = True
    def check(name, cond, got=''):
        nonlocal ok
        ok &= bool(cond)
        print(('PASS ' if cond else 'FAIL ') + name + (f'  [{got}]' if got and not cond else ''))

    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=os.environ.get('CHROME'))   # CHROME= overrides a mismatched playwright build
        errors = []

        # 1. Browser without Bluetooth shows the help note
        pg = b.new_page(); pg.on('pageerror', lambda e: errors.append(str(e)))
        pg.goto(url)
        check('no-bluetooth note shown', pg.is_visible('#nobt') and pg.is_disabled('#add'))

        pg = b.new_page(viewport={'width': 390, 'height': 844}); pg.on('pageerror', lambda e: errors.append(str(e)))
        pg.add_init_script(FAKE_KART)
        pg.goto(url)
        pg.click('#add')
        pg.wait_for_selector('.card')
        check('buttons locked until kart reports state', pg.is_disabled('.go') and pg.inner_text('.state') == 'Connecting…')

        # Kart reports: C5 (battery 82, faults 0, closeTime 10, max 20, power 70, sens 60), C9 (mode 1, light 1, lock 0, on 1)
        pg.evaluate("__notify(0xc5, {6:82, 8:0, 9:0, 10:10, 11:20, 12:70, 13:60})")
        pg.evaluate("__notify(0xc9, {0:1, 2:1, 5:0, 13:1})")
        check('ready after state', not pg.is_disabled('.go') and pg.inner_text('.state') == 'Ready')
        check('battery shown', '82%' in pg.inner_text('.bat'), pg.inner_text('.bat'))
        check('current mode highlighted (Medium)', pg.inner_text('.speed.on') == 'Medium')

        # 2. Slow -> 0x85 mode 2, on stays 1, light carried
        pg.click('[data-m="2"]'); pg.wait_for_timeout(100)
        w = pg.evaluate('__writes')[-1]
        check('Slow writes 0x85 mode=2 on=1 light=1', w == [0xaa,0x55,0,0,2,1,0,0,0,0,0,0,1,0,0,0,0x85,0x14,0,0x5a], hexs(w))

        # 3. 10 min -> 0x85 on + 0x87 minutes=10, ride counted
        n = len(pg.evaluate('__writes'))
        pg.click('[data-t="10"]'); pg.wait_for_timeout(100)
        ws = pg.evaluate('__writes')[n:]
        check('Start 10 min writes power-on then timer', len(ws) == 2 and ws[0][16] == 0x85 and ws[0][5] == 1
              and ws[1] == [0xaa,0x55,0,0,0,0,0,0,0,10,0,0,0,0,0,0,0x87,0x14,0,0x5a], ' | '.join(map(hexs, ws)))
        check('ride counted', pg.inner_text('#rides') == 'Rides today: 1', pg.inner_text('#rides'))

        # 4. Countdown from C2 remaining seconds (125 = 0x7d at payload 8)
        pg.evaluate("__notify(0xc2, {0:0x10, 1:0x0e, 8:125, 9:0})")
        check('riding countdown 2:05', pg.inner_text('.state') == 'Riding 2:05', pg.inner_text('.state'))
        check('label switches to change time', pg.inner_text('.ride') == 'Change time left')
        pg.click('[data-t="5"]'); pg.wait_for_timeout(100)
        check('changing time is not a new ride', pg.inner_text('#rides') == 'Rides today: 1', pg.inner_text('#rides'))

        # 5. Tap survives a burst of notifications (card is not rebuilt)
        el = pg.query_selector('.stop')
        for i in range(20): pg.evaluate(f"__notify(0xc2, {{8:{120 - i}}})")
        check('card DOM stable across updates', pg.evaluate('(e) => e.isConnected', el))

        # 6. STOP -> 0x85 on=0, mode kept
        pg.click('.stop'); pg.wait_for_timeout(100)
        w = pg.evaluate('__writes')[-1]
        check('STOP writes 0x85 on=0', w[16] == 0x85 and w[5] == 0 and w[4] == 2, hexs(w))

        # 7. Faults decode
        pg.evaluate("__notify(0xc5, {6:15, 8:8, 9:16, 10:10, 11:20, 12:70, 13:60})")   # 0x1008 = 8 | 4096
        a = pg.inner_text('.alert')
        check('faults shown', 'Left motor overcurrent' in a and 'Right motor too hot' in a, a)
        check('low battery flagged', 'low' in pg.get_attribute('.bat', 'class'))

        # 8. Owner settings -> 0x86 with current closeTime/remaining/lock carried
        pg.click('summary')
        pg.fill('#sMax', '12'); pg.fill('#sPow', '80'); pg.fill('#sSen', '55')
        pg.click('#apply'); pg.wait_for_timeout(100)
        w = pg.evaluate('__writes')[-1]
        check('settings write 0x86', w[16] == 0x86 and w[2:5] == [12, 80, 55] and w[6] == 10 and w[11] == 0 and w[12] == 1, hexs(w))

        # 9. STOP ALL and rename
        n = len(pg.evaluate('__writes'))
        pg.click('#stopAll'); pg.wait_for_timeout(100)
        check('STOP ALL sends stop', len(pg.evaluate('__writes')) == n + 1)
        pg.click('.name')
        check('rename', pg.inner_text('.name') == 'Kart 7')
        pg.screenshot(path=str(HERE / 'screenshot.png'), full_page=True)

        check('no JS errors', not errors, errors)
        b.close()
    srv.shutdown()
    print('ALL PASS' if ok else 'FAILURES')
    raise SystemExit(0 if ok else 1)

if __name__ == '__main__':
    main()
