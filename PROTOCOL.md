# E.V.E. serial protocol v0.3 preview

Baud rate: 115200, newline terminated UTF-8.

Host -> ESP32:
`EVE|energy|curiosity|activity|mood|action|seed`

Example:
`EVE|78|65|24|curious|scanning|4182`

Fields:
- energy, curiosity, activity: integer 0..100
- mood, action: short text tokens
- seed: integer used to vary the visual organism

The engine owns identity and persistence. The ESP32 samples sensors and renders
eyes locally. Boot plays the expression preview once. It emits no sample events.

## Diagnostic and sensor messages

- ESP32 sends `EVE_BODY_READY` on startup. CRLF is accepted.
- Host sends `EVE_SENSORS?` every 3 seconds to enable reports for 10 seconds.
  Every 500 ms the board sends `EVE_SENSE|touch|baseline|light|imu|speed|voice`.
  All fields are decimal. Touch is a raw count, baseline 0 means calibrating,
  light is raw ADC 0..4095, imu is 0/104/105, speed is peak absolute gyro
  rate in degrees/s across samples in the last report interval, voice is a
  presence flag for address 0x64 only.
- Host can send `EVE_IMU?` to read `EVE_IMU|address|who_am_i|speed`. The first
  two fields are hexadecimal, e.g. `0x68|0x70` for an MPU-6500-compatible part
  at address 0x68. Speed is the most recent sample, without the peak window.
  When unavailable both address and ID are 0x00. After 3 failed reads, reset
  the board after checking wiring to perform detection again.
- The board can emit `EVE_IN|touch`, `EVE_IN|hold`, `EVE_IN|play` or `EVE_IN|call`.
  GPIO4 / T0 responds locally on debounced contact. A short contact is sent
  on release. A contact lasting at least 1200 ms emits hold once, with no
  second event on release. The host journal distinguishes both gestures,
  while the exploration bias shares their touch memory and habituation.
  The v3 habits table learns from the order of all eligible events in the
  session, including multiple gestures between ticks. No raw audio is used.
  The host drops events before calibration, ignores motion and call without
  the expected peripheral and consumes the last eligible input per tick.
  First valid reading must arrive within 10 seconds, then gaps of 2 seconds
  or board restarts terminate the session. No automatic retry or catch-up.
- Host sends `EVE_FACE|TEST` or `EVE_FACE|LIVE` once before the first state.
  Only the host determines whether a session can write. Both modes show eyes
  and return to idle after 10 seconds without a query. Legacy state senders
  also show eyes.
- Host sends `EVE_DIAG` for 30 seconds of numeric and ring diagnostics.
- Host sends `EVE_OLED?` to inspect the last framebuffer. The response is
  `EVE_PIXELS|` and 2048 hex characters encoding 1024 SSD1306 page bytes.
  This does not acknowledge delivery to the panel. Use separately from sensing.
