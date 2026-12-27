#pragma once
#include <Arduino.h>
#include <Wire.h>
#include "driver/touch_sens.h"
#include "TouchGesture.h"

// Classic ESP32: T0 is GPIO4, accessible on the free side of the breadboard.
namespace Senses {
static TouchGesture finger;
static touch_sensor_handle_t controller = nullptr;
static touch_channel_handle_t pad = nullptr;
static bool touchOK = false, voice = false;
static uint8_t imu = 0, imuId = 0;
static uint32_t raw = 0, baseline = 0;
static int light = 0, speed = 0, windowPeak = 0;
static uint32_t lastSample = 0, lastReport = 0, lastQuery = 0;
static bool reporting = false;
static const char *notice = nullptr;
static uint32_t noticeTime = 0;

static bool beginTouch() {
  static touch_sensor_sample_config_t sample[] = {
    TOUCH_SENSOR_V1_DEFAULT_SAMPLE_CONFIG(5.0, TOUCH_VOLT_LIM_L_0V5, TOUCH_VOLT_LIM_H_1V7)
  };
  touch_sensor_config_t cfg = TOUCH_SENSOR_DEFAULT_BASIC_CONFIG(1, sample);
  touch_channel_config_t channel = {};
  channel.abs_active_thresh[0] = 1000;
  channel.charge_speed = TOUCH_CHARGE_SPEED_7;
  channel.init_charge_volt = TOUCH_INIT_CHARGE_VOLT_DEFAULT;
  channel.group = TOUCH_CHAN_TRIG_GROUP_BOTH;
  touch_sensor_filter_config_t filter = TOUCH_SENSOR_DEFAULT_FILTER_CONFIG();
  return touch_sensor_new_controller(&cfg, &controller) == ESP_OK &&
         touch_sensor_new_channel(controller, 0, &channel, &pad) == ESP_OK &&
         touch_sensor_config_filter(controller, &filter) == ESP_OK &&
         touch_sensor_enable(controller) == ESP_OK &&
         touch_sensor_start_continuous_scanning(controller) == ESP_OK;
}

static bool readReg(uint8_t addr, uint8_t reg, uint8_t *data, size_t size) {
  Wire.beginTransmission(addr);
  Wire.write(reg);
  if (Wire.endTransmission(false) != 0 || Wire.requestFrom(addr, size) != size) return false;
  for (size_t i = 0; i < size; ++i) data[i] = Wire.read();
  return true;
}

static bool writeReg(uint8_t addr, uint8_t reg, uint8_t value) {
  Wire.beginTransmission(addr);
  Wire.write(reg);
  Wire.write(value);
  return Wire.endTransmission() == 0;
}

// WHO_AM_I is not the I2C address. MPU-6050 and MPU-6500 share the gyro
// registers and sensitivity at +/-250 degrees/s.
static constexpr bool supportedImu(uint8_t who) {
  return who == 0x68 || who == 0x70;
}
static_assert(supportedImu(0x68) && supportedImu(0x70));
static_assert(!supportedImu(0) && !supportedImu(0xff) && !supportedImu(0x69));

static void begin() {
  touchOK = beginTouch();
  for (uint8_t addr = 0x68; addr <= 0x69; ++addr) {
    uint8_t who = 0;
    uint8_t range = 0xff;
    if (readReg(addr, 0x75, &who, 1) && supportedImu(who) &&
        writeReg(addr, 0x6B, 1) && writeReg(addr, 0x1B, 0) &&
        readReg(addr, 0x1B, &range, 1) && (range & 0x18) == 0) {
      imu = addr;
      imuId = who;
      break;
    }
  }
  Wire.beginTransmission(0x64);
  voice = Wire.endTransmission() == 0;  // optional DF2301Q, learned wake word only
}

static void event(const char *kind, bool animate=true) {
  if (animate) {
    notice = kind;
    noticeTime = millis();
  }
  Serial.print("EVE_IN|");
  Serial.println(kind);
}

static void scanTouch() {
  if (!touchOK || touch_channel_read_data(pad, TOUCH_CHAN_DATA_TYPE_SMOOTH, &raw) != ESP_OK || !raw) return;
  static int count = 0;
  static uint64_t total = 0;
  if (count < 40) {
    total += raw;
    if (++count == 40) baseline = total / 40;
    return;
  }
  switch (finger.sample(millis(), raw, baseline)) {
    case TouchGesture::PRESS:
      notice = "touch";  // instant local feedback, no training until classified
      noticeTime = millis();
      break;
    case TouchGesture::SHORT_TOUCH: event("touch", false); break;
    case TouchGesture::LONG_TOUCH: event("hold"); break;
    case TouchGesture::RELEASE: notice = nullptr; break;
    default: break;
  }
  if (!finger.down && raw > baseline * 0.92f) baseline = (baseline * 63ULL + raw + 32) / 64;
}

struct MotionGate {
  int quiet=0, moving=0;
  bool armed=false;
  constexpr bool sample(int rate) {
    if (rate < 12) {
      if (quiet < 20) ++quiet;
      if (quiet == 20) armed=true;
    } else quiet=0;
    if (rate < 45) moving=0;
    else if (moving < 2) ++moving;
    if (!armed || moving < 2) return false;
    armed=false;
    return true;
  }
};

static constexpr bool checkMotion() {
  MotionGate gate;
  for (int n=0;n<20;++n) if (gate.sample(80)) return false;
  for (int n=0;n<20;++n) if (gate.sample(11)) return false;
  if (gate.sample(45) || gate.sample(44) || gate.sample(45) || !gate.sample(45)) return false;
  for (int n=0;n<30;++n) if (gate.sample(45)) return false;
  for (int n=0;n<20;++n) if (gate.sample(0)) return false;
  return !gate.sample(46) && gate.sample(46);
}
static_assert(checkMotion(), "motion arming, debounce and rearming");

static void scanMotion() {
  if (!imu) return;
  static MotionGate gate;
  static unsigned errors = 0;
  uint8_t data[6];
  if (!readReg(imu, 0x43, data, sizeof data)) {
    gate = {};
    speed = windowPeak = 0;
    if (++errors >= 3) imu = imuId = 0;
    return;
  }
  errors = 0;
  int peak = 0;
  for (int i = 0; i < 6; i += 2) {
    int rate = int16_t((uint16_t(data[i]) << 8) | data[i+1]);
    if (abs(rate) > peak) peak = abs(rate);
  }
  speed = peak / 131;
  if (speed > windowPeak) windowPeak = speed;
  if (gate.sample(speed)) event("play");
}

static void poll() {
  uint32_t now = millis();
  if (now - lastSample < 50) return;
  lastSample = now;
  scanTouch();
  scanMotion();
  light = analogRead(34);  // raw telemetry only, floating inputs must never train the engine
  if (now - lastReport < 500) return;
  lastReport = now;
  if (voice) {
    uint8_t id = 0;
    static uint32_t lastWake = 0;
    static bool released = false;
    if (readReg(0x64, 0x02, &id, 1)) {
      if (id == 0) released = true;
      if (id == 1 && released && now - lastWake > 3000) {
        event("call");
        lastWake = now;
        released = false;
      }
    }
  }
  if (reporting && now - lastQuery < 10000) {
    Serial.printf("EVE_SENSE|%u|%u|%d|%u|%d|%d\n",raw,baseline,light,imu,windowPeak,voice);
  }
  windowPeak = 0;
}
}  // namespace Senses
