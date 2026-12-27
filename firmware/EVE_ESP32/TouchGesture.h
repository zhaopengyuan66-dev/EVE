#pragma once
#include <stdint.h>

// Timing starts at the first qualifying sample, not the end of debounce.
struct TouchGesture {
  enum Change { NONE, PRESS, SHORT_TOUCH, LONG_TOUCH, RELEASE };
  static constexpr uint32_t longMs = 1200;
  bool down = false, sustained = false;
  uint8_t stable = 0;
  uint32_t first = 0, releaseAt = 0;

  constexpr Change sample(uint32_t now, uint32_t raw, uint32_t base) {
    if (!down) {
      if (raw*100 >= base*80) {
        stable = 0;
        return NONE;
      }
      if (!stable) first = now;
      if (++stable < 3) return NONE;
      stable = 0;
      down = true;
      return PRESS;
    }
    if (raw*100 > base*92) {
      if (!stable) releaseAt = now;
      if (++stable < 3) return NONE;
      stable = 0;
      down = false;
      if (sustained) {
        sustained = false;
        return RELEASE;
      }
      return releaseAt-first >= longMs ? LONG_TOUCH : SHORT_TOUCH;
    }
    stable = 0;
    if (!sustained && now-first >= longMs) {
      sustained = true;
      return LONG_TOUCH;
    }
    return NONE;
  }
};

// Exercise the real classifier at compile time, including the timer rollover.
constexpr bool gestureCheck(uint32_t start, uint32_t duration, int taps, int holds) {
  TouchGesture g;
  for (uint32_t t=0; t<=duration+200; t+=50) {
    auto event = g.sample(start+t, t<duration ? 500 : 1000, 1000);
    if (event==TouchGesture::SHORT_TOUCH) --taps;
    if (event==TouchGesture::LONG_TOUCH) --holds;
  }
  return taps==0 && holds==0 && !g.down && !g.sustained;
}
static_assert(gestureCheck(0,100,0,0), "noise");
static_assert(gestureCheck(0,1150,1,0), "release debounce must not extend short touch");
static_assert(gestureCheck(0,1200,0,1), "exact threshold");
static_assert(gestureCheck(0xfffffe00U,5000,0,1), "no repeat or duplicate on release");
