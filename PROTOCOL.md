# Go-kart BLE protocol (from GO-KART 1.0.2 APK, com.li.gokart)

Source: vendor APK decompiled with androguard (2026-12-12). Static analysis only; nothing below has been tested on a real kart yet.
Code lives in `com.wx.bluetooth.parse.BTPackage` (writes) and `BTOTOParseImpl` (reads).

## Transport
- BLE GATT. Candidate service/char sets in the app: `AB00/AB01/AB02`, `AD00/AD01/AD02`, `FF12/FF01/FF02` (16-bit UUIDs on the base `-0000-1000-8000-00805f9b34fb`). CCCD is `2902`.
  The app picks whichever service the kart exposes. Confirm which is write and which is notify on a real kart.
- No pairing, PIN or encryption. Anyone with the app in range can command the kart.
- Scanning needs Location permission on old Android versions.

## Frame (20 bytes, both directions)
`AA 55 | d2..d15 (payload) | CMD | 14 | 00 | 5A`, with CMD at byte 16.

### Writes
Each write sends the full parameter set: current values with one field changed.
- **0x85 mode/power**: b4 = Mode, b5 = Shutdown flag (default 1), b12 = LightActivate. b5: 1 = can drive, 0 = locked (STOP), the opposite of what the kart reports in 0xC9 @13
- **0x86 params**: b2 MaxSpeed (slider+6), b3 Strength/power (slider+50), b4 Sensitivity (slider+50), b6 CloseTime (auto-off, min),
  b7 RemainingTime, b8 RunningHeartbeat, b9 CorneringSwitch, b10 CorneringHeartbeat, b11 Lock, b12 NoTime.
  The vendor's "Not timed" menu choice sends this frame with b12=1, and so does every settings slider. So a settings change may cancel a running time limit.
- **0x87 ride timer**: b9 = RemainingTime (minutes)

The vendor app has no "start ride" sequence: lock, mode and timer are separate buttons, each sending one frame. So there is no vendor order for
power-on and timer, and nothing shows whether a locked kart accepts a timer. We send power-on, then timer, and stop the kart if the timer doesn't take.

### Reads (notifications, CMD at len-4). Payload = bytes 2..15
- **0xC2 live**: u16 voltage @0, s16 speed @2, total mileage @4..7, s16 remaining time @8, s16 system temp @10, u8 usage time @12
- **0xC5 status**: s16 open time @4, u8 battery % @6, u16 fault bitmask @8, u8 CloseTime @10, MaxSpeed @11, Strength @12, Sensitivity @13
  Fault bits: 1, 2, 8, 16, 256, 512, 2048, 4096, 32768. The text labels are in the `arr_diagnostics_item` string array.
- **0xC9 state**: Mode @0, Gyro @1, LightActivate @2, SpeedLimit @3, TurnLight @4, Lock @5, Cycling @6, RGB @7-9, light state/brightness/model @10-12, Shutdown @13
  Shutdown @13: 1 = locked, 0 = can drive. The vendor app (`MainActivity.onUpdateInfo`) shows the closed padlock for 1 and the open one otherwise,
  and its lock button (`onDeBounceClick`) sends b5=1 when this reads 1 and b5=0 when it doesn't, which only toggles if the two are opposites.

Modes in the UI: Beginner/Novice, Intermediate, Advanced/Racing.
