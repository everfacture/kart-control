"""End-to-end test: loads index.html in headless Chromium with a fake kart behind navigator.bluetooth.

Run: /home/linuxbrew/.linuxbrew/bin/python3.14 -I test_app.py   (URL=https://ibby.is-a.dev/kart-control/ to test live)
Checks the exact bytes each button writes against the vendor protocol (PROTOCOL.md), then STOP and time-limit safety.
"""
import functools, http.server, os, pathlib, threading
from playwright.sync_api import sync_playwright

HERE = pathlib.Path(__file__).parent

FAKE_KART = """
(() => {
  // A kart that behaves like PROTOCOL.md says. auto=false: it only speaks when a test calls __notify.
  const K = window.__kart = { auto: false, on: false, left: 0, mode: 1, speed: 0, up: false, reachable: true,
    fault: () => '',      // (frame) => '' ok | 'fail' reject | 'hang' never answer | 'ignore' accept, do nothing | 'slow' 600 ms
    offReport: 1 };       // what C9 @13 says when the kart is off. 1 = the vendor app's meaning
  window.__writes = [];
  const listeners = [], gone = [];
  const frame = (cmd, bytes) => { const f = new Uint8Array(20); f.set([0xaa,0x55]); f.set([cmd,0x14,0,0x5a],16);
    for (const i in bytes) f[2 + +i] = bytes[i]; return new DataView(f.buffer); };
  window.__notify = (cmd, bytes) => listeners.forEach(fn => fn({target: {value: frame(cmd, bytes)}}));
  setInterval(() => { if (!K.auto || !K.up) return;
    __notify(0xc2, {2: K.speed, 8: K.left & 255, 9: K.left >> 8});
    __notify(0xc5, {6: 82, 10: 10, 11: 20, 12: 70, 13: 60});
    __notify(0xc9, {0: K.mode, 2: 1, 13: K.on ? 1 - K.offReport : K.offReport}); }, 200);
  let busy = null;        // like Chrome: a second write while one is in flight is refused
  const write = b => new Promise((ok, no) => {
    if (!K.up) return no(new Error('GATT Server is disconnected'));
    if (busy) return no(new Error('GATT operation already in progress'));
    const f = Array.from(b), how = K.fault(f); busy = no; __writes.push(f);
    const end = (fn, v) => { if (busy === no) { busy = null; fn(v); } };
    if (how === 'hang') return;
    setTimeout(() => {
      if (how === 'fail') return end(no, new Error('GATT operation failed'));
      if (how !== 'ignore') {
        if (f[16] === 0x85) { K.on = !!f[5]; K.mode = f[4]; }
        if (f[16] === 0x87) K.left = f[9] * 60;
        if (f[16] === 0x86 && f[12]) K.left = 0;       // same frame as the vendor's "Not timed" choice
      }
      end(ok); }, how === 'slow' ? 600 : 10);
  });
  K.drop = () => { K.up = false; if (busy) { const no = busy; busy = null; no(new Error('disconnected')); } gone.forEach(fn => fn({})); };
  const nt = { addEventListener: (_, fn) => { listeners.length = 0; listeners.push(fn); }, startNotifications: async () => {} };
  const wr = { properties: {write: true}, writeValueWithResponse: write };
  const device = { id: 'k1', name: 'GO-KART-07', addEventListener: (_, fn) => gone.push(fn),
    gatt: { disconnect: () => K.drop(), connect: async () => { if (!K.reachable) throw new Error('out of range'); K.up = true;
      return { getPrimaryService: async () => ({ getCharacteristic: async u => u === 0xab01 ? wr : nt }) }; } } };
  Object.defineProperty(navigator, 'bluetooth', { value: { requestDevice: async () => device } });
  window.prompt = () => 'Kart 7';
})();
"""

STOP = '(f => f[16] === 0x85 && !f[5])'
TURNS_ON = '(f => f[16] === 0x85 && !!f[5])'
TIMER = '(f => f[16] === 0x87)'

def hexs(w): return ' '.join(f'{b:02x}' for b in w)

def safety(b, url, check, errors):
    """STOP and time-limit behaviour against a kart that answers, fails, hangs or drops out."""
    def scene(setup=''):
        pg = b.new_context(viewport={'width': 390, 'height': 844}).new_page()
        pg.on('pageerror', lambda e: errors.append(str(e)))
        pg.add_init_script(FAKE_KART + f'__kart.auto = true; {setup}')
        pg.goto(url); pg.click('#add'); pg.wait_for_selector('.go:enabled')
        return pg
    def text(pg, sel): return ' '.join(e.inner_text() for e in pg.query_selector_all(sel) if e.is_visible())
    def sent(pg): return pg.evaluate('__writes.length')
    def count(pg, f, since=0): return pg.evaluate(f'__writes.slice({since}).filter({f}).length')
    def nth(pg, f, i): return pg.evaluate(f'!!__writes[{i}] && {f}(__writes[{i}])')
    def on(pg): return pg.evaluate('__kart.on')
    def tap(pg, sel): pg.evaluate('s => { document.querySelector(s)?.click() }', sel)   # does nothing on a disabled button, like a finger
    def fault(pg, js): pg.evaluate(f'(() => {{ __kart.fault = {js} }})()')
    def ride(pg, speed=0):
        tap(pg, '[data-t="10"]'); pg.wait_for_timeout(500); pg.evaluate(f'__kart.speed = {speed}')
    def until(pg, js, ms=6000):
        try: pg.wait_for_function(js, timeout=ms); return True
        except Exception: return False

    print('-- bug 1: STOP must stay stopped')
    for off in (1, 0):            # whichever way round the kart reports on/off
        pg = scene(f'__kart.offReport = {off};'); ride(pg)
        pg.evaluate('__kart.auto = false'); n = sent(pg)          # the kart hasn't reported back yet
        tap(pg, '.stop'); tap(pg, '[data-m="2"]'); pg.wait_for_timeout(300)
        check(f'STOP then speed before the kart reports: never "on" (off reported as {off})', count(pg, TURNS_ON, n) == 0 and not on(pg))
    pg = scene(); ride(pg); tap(pg, '.stop'); pg.wait_for_timeout(700); n = sent(pg)
    tap(pg, '[data-m="0"]'); pg.wait_for_timeout(300)
    check('STOP confirmed, then speed: never "on"', count(pg, TURNS_ON, n) == 0 and not on(pg))
    ride(pg)
    check('a deliberate Start runs the kart again', on(pg) and 'Riding' in text(pg, '.state'), text(pg, '.state'))
    tap(pg, '[data-m="2"]'); pg.wait_for_timeout(300)
    check('speed change mid-ride keeps the kart running', on(pg))
    pg = scene(); ride(pg); tap(pg, '.stop'); pg.wait_for_timeout(700); pg.evaluate('__kart.on = true')
    check('kart that comes back on after STOP is stopped again', until(pg, '!__kart.on', 3000))

    print('-- bug 2: no ride without a time limit')
    pg = scene(); ride(pg)
    check('normal ride shows no warnings', text(pg, '.danger') == '' and text(pg, '#urgent') == '', text(pg, '#urgent'))
    pg.evaluate('__kart.on = false; __kart.left = 0'); pg.wait_for_timeout(400); n = sent(pg); tap(pg, '[data-m="0"]'); pg.wait_for_timeout(300)
    check('kart locked itself when time ran out: speed button does not restart it', count(pg, TURNS_ON, n) == 0 and not on(pg))
    pg = scene(f'__kart.fault = f => {TIMER}(f) ? "fail" : "";'); ride(pg); pg.wait_for_timeout(500)
    check('timer write fails: kart stopped', not on(pg))
    check('timer write fails: card says so', 'time limit failed' in text(pg, '.danger').lower(), text(pg, '.danger'))
    check('timer write fails: not counted as a ride', text(pg, '#rides') == 'Rides today: 0', text(pg, '#rides'))
    pg = scene(f'__kart.fault = f => {TIMER}(f) ? "ignore" : "";'); ride(pg)
    check('kart never shows a countdown: stopped, and says so', until(pg, '!__kart.on', 8000) and 'time limit failed' in text(pg, '.danger').lower(), text(pg, '.danger'))
    pg = scene(); ride(pg); n = sent(pg); pg.click('summary'); tap(pg, '#apply'); pg.wait_for_timeout(300)
    check('owner settings never wipe a running time limit', pg.evaluate('__kart.left') > 0 and sent(pg) == n)
    check('owner settings say which kart was skipped', 'GO-KART-07' in text(pg, '#skipped'), text(pg, '#skipped'))

    print('-- bug 3: STOP is retried, and a failure is loud')
    pg = scene(); ride(pg)
    pg.evaluate(f'(() => {{ let bad = 2; __kart.fault = f => {STOP}(f) && bad-- > 0 ? "fail" : "" }})()'); tap(pg, '.stop')
    check('STOP write fails twice: retried until off', until(pg, '!__kart.on', 4000))
    pg = scene(); ride(pg, 12); fault(pg, f'f => {STOP}(f) ? "ignore" : ""')
    n = sent(pg); tap(pg, '.stop'); pg.wait_for_timeout(4000)
    check('STOP ignored: keeps retrying', count(pg, STOP, n) >= 4, count(pg, STOP, n))
    check('STOP ignored: warns to stop by hand', 'by hand' in text(pg, '.danger').lower(), text(pg, '.danger'))
    check('STOP ignored: no longer says Riding', 'Riding' not in text(pg, '.state'), text(pg, '.state'))
    check('STOP ignored: Start locked, STOP not', pg.is_disabled('.go') and pg.is_enabled('.stop'))
    pg.screenshot(path=str(HERE / 'screenshot-warning.png'))
    fault(pg, '() => ""'); pg.evaluate('__kart.speed = 0')
    check('warning clears once the kart confirms', until(pg, '!__kart.on && document.querySelector(".danger")?.hidden === true', 3000))
    pg = scene(); ride(pg, 12); tap(pg, '.stop'); pg.wait_for_timeout(4000)
    check('kart says off but is still rolling: still warns', 'by hand' in text(pg, '.danger').lower(), text(pg, '.danger'))
    tap(pg, '.danger button'); pg.wait_for_timeout(400)
    check('usher can clear the warning after stopping it by hand', text(pg, '.danger') == '' and pg.is_enabled('.go') and not on(pg), text(pg, '.danger'))

    pg = scene(); ride(pg); pg.evaluate("(() => { Object.defineProperty(window, 'localStorage', {value: new Proxy({}, {set() { throw new Error('full') }})}) })()")
    tap(pg, '#stopAll'); pg.wait_for_timeout(700)
    check('phone storage full: STOP ALL still stops', not on(pg) and text(pg, '.state') == 'Stopped', text(pg, '.state'))

    print('-- STOP jumps the queue')
    pg = scene(); ride(pg); fault(pg, 'f => f[5] ? "slow" : ""'); n = sent(pg)
    for m in (2, 1, 0): tap(pg, f'[data-m="{m}"]')
    tap(pg, '.stop'); pg.wait_for_timeout(2500)
    check('STOP goes next, queued "on" writes are dropped', nth(pg, STOP, n + 1) and count(pg, TURNS_ON, n) == 1 and not on(pg))
    pg = scene(); ride(pg); fault(pg, 'f => f[4] === 2 ? "hang" : ""')
    tap(pg, '[data-m="2"]'); pg.wait_for_timeout(50); fault(pg, '() => ""'); tap(pg, '.stop')
    check('hung write: link is reset and STOP gets through', until(pg, '!__kart.on', 6000))
    pg = scene(); fault(pg, 'f => f[5] ? "slow" : ""')
    tap(pg, '[data-t="10"]'); pg.wait_for_timeout(100); tap(pg, '.stop'); pg.wait_for_timeout(1500)
    check('STOP while a ride is starting: kart off, timer never sent', not on(pg) and count(pg, TIMER) == 0)

    print('-- dropped connection')
    pg = scene(); ride(pg, 12); pg.evaluate('__kart.reachable = false; __kart.drop()'); pg.wait_for_timeout(200)
    check('lost mid-ride: warns it may still be moving', 'may still be moving' in text(pg, '.danger').lower(), text(pg, '.danger'))
    check('lost mid-ride: named in the header', 'GO-KART-07' in text(pg, '#urgent'), text(pg, '#urgent'))
    check('lost mid-ride: STOP and STOP ALL still work', pg.is_enabled('.stop') and pg.is_enabled('#stopAll'))
    n = sent(pg); tap(pg, '#stopAll'); pg.wait_for_timeout(200); t = text(pg, '.danger').lower()
    check('STOP ALL while disconnected: warns to stop by hand', 'by hand' in t and 'no connection' in t, t)
    pg.evaluate('__kart.speed = 0; __kart.reachable = true')
    check('on reconnect STOP is sent first', until(pg, f'__writes.length > {n}', 7000) and nth(pg, STOP, n) and until(pg, '!__kart.on', 2000))
    pg = scene(); ride(pg); n = sent(pg); pg.evaluate('__kart.drop()'); pg.wait_for_timeout(3000)
    check('short dropout, no STOP pressed: ride carries on', 'Riding' in text(pg, '.state') and on(pg) and sent(pg) == n and text(pg, '.danger') == '', text(pg, '.state'))
    pg = scene(); ride(pg); fault(pg, f'f => {STOP}(f) ? "fail" : ""'); tap(pg, '.stop'); pg.wait_for_timeout(200)
    pg.reload(); pg.evaluate('__kart.on = true; __kart.left = 300'); pg.click('#add'); pg.wait_for_timeout(1000)
    check('page reloaded with STOP unconfirmed: STOP is sent on reconnect', nth(pg, STOP, 0) and not on(pg))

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
        print(('PASS ' if cond else 'FAIL ') + name + (f'  [{got}]' if got != '' and not cond else ''), flush=True)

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

        # Kart reports: C5 (battery 82, faults 0, closeTime 10, max 20, power 70, sens 60), C9 (mode 1, light 1, lock 0, shutdown 0 = running)
        pg.evaluate("__notify(0xc5, {6:82, 8:0, 9:0, 10:10, 11:20, 12:70, 13:60})")
        pg.evaluate("__notify(0xc9, {0:1, 2:1, 5:0, 13:0})")
        check('ready after state', not pg.is_disabled('.go') and pg.inner_text('.state') == 'Ready', pg.inner_text('.state'))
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
        pg.evaluate("__notify(0xc9, {0:2, 2:1, 5:0, 13:0})")
        check('riding countdown 2:05', pg.inner_text('.state') == 'Riding 2:05', pg.inner_text('.state'))
        check('label switches to change time', pg.inner_text('.ride') == 'Change time left')
        pg.click('[data-t="5"]'); pg.wait_for_timeout(100)
        check('changing time is not a new ride', pg.inner_text('#rides') == 'Rides today: 1', pg.inner_text('#rides'))

        # 5. Tap survives a burst of notifications (card is not rebuilt)
        el = pg.query_selector('.stop')
        for i in range(20): pg.evaluate(f"__notify(0xc2, {{8:{120 - i}}})")
        check('card DOM stable across updates', pg.evaluate('(e) => e.isConnected', el))

        # 6. STOP -> 0x85 on=0, mode kept. Kart confirms with shutdown=1
        pg.click('.stop'); pg.wait_for_timeout(100)
        w = pg.evaluate('__writes')[-1]
        check('STOP writes 0x85 on=0', w[16] == 0x85 and w[5] == 0 and w[4] == 2, hexs(w))
        pg.evaluate("__notify(0xc9, {0:2, 2:1, 5:0, 13:1})")
        check('kart confirms: Stopped', pg.inner_text('.state') == 'Stopped', pg.inner_text('.state'))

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

        safety(b, url, check, errors)

        check('no JS errors', not errors, errors)
        b.close()
    srv.shutdown()
    print('ALL PASS' if ok else 'FAILURES')
    raise SystemExit(0 if ok else 1)

if __name__ == '__main__':
    main()
