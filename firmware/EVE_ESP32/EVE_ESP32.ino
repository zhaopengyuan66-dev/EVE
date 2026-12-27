#include <Wire.h>
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>
#include "Senses.h"
#include "Face.h"

#define SCREEN_WIDTH 128
#define SCREEN_HEIGHT 64
#define OLED_RESET -1
#define OLED_ADDR 0x3C
#define SDA_PIN 21
#define SCL_PIN 22

Adafruit_SSD1306 display(SCREEN_WIDTH, SCREEN_HEIGHT, &Wire, OLED_RESET);

int energy = 80, curiosity = 60, activity = 20;
String mood = "curious";
String actionName = "awakening";
int seedValue = 1234;
unsigned long lastFrame = 0;
int frameNo = 0;
enum View { SHOWCASE, IDLE, TEST_FACE, LIVE_FACE, LEGACY_FACE, CLASSIC };
View view = SHOWCASE;
uint32_t readyAt = 0, diagnosticsAt = 0;
bool eyesVisible = false;

Face::Look expression(const char *reaction) {
  if (reaction) {
    if (!strcmp(reaction, "touch")) return Face::CUDDLE;
    if (!strcmp(reaction, "hold")) return Face::SNUGGLE;
    if (!strcmp(reaction, "play")) return Face::BOUNCE;
    if (!strcmp(reaction, "call")) return Face::LISTEN;
  }
  if (view == IDLE || view == SHOWCASE) return Face::CALM;
  if (mood == "quiet" || mood == "tired" || actionName == "resting") return Face::NAP;
  if (mood == "active") return Face::BOUNCE;
  if (actionName == "listening") return Face::LISTEN;
  if (mood == "curious") return Face::WONDER;
  return Face::CALM;
}

void drawOrganism() {
  if (view != CLASSIC) {
    uint32_t now = millis();
    const char *reaction = now - Senses::noticeTime < 1570 ? Senses::notice : nullptr;
    if (Senses::finger.sustained) reaction = "hold";
    if (view == SHOWCASE && (reaction || now-readyAt >= 8560)) view = IDLE;
    static Face::Look lastLook = Face::CALM;
    static uint32_t since = 0;
    Face::Look look = expression(reaction);
    if (lastLook != look) since = now;
    lastLook = look;
    Face::Pose pose = view == SHOWCASE ? Face::sequence(now-readyAt)
        : Face::animate(look, now-(reaction ? Senses::noticeTime : since), seedValue);
    static Face::Pose lastPose;
    if (eyesVisible && memcmp(&lastPose, &pose, sizeof pose)==0) return;
    lastPose = pose;
    eyesVisible = true;
    display.clearDisplay();
    Face::paint(display, pose);
    display.display();
    return;
  }

  eyesVisible = false;
  display.clearDisplay();
  // Minimal abstract organism: a shifting nucleus and orbiting particles.
  int cx = 64, cy = 29;
  int wobble = (frameNo % 7) - 3;
  int radius = 8 + (curiosity / 25);

  display.drawCircle(cx, cy, radius + 7, SSD1306_WHITE);
  display.drawCircle(cx, cy, radius, SSD1306_WHITE);
  display.fillCircle(cx + wobble, cy - wobble, 3, SSD1306_WHITE);

  for (int i = 0; i < 4; i++) {
    int x = (seedValue / (i + 1) + frameNo * (i + 2) * 3) % 112 + 8;
    int y = (seedValue / (i + 3) + frameNo * (i + 1) * 2) % 42 + 7;
    display.drawPixel(x, y, SSD1306_WHITE);
  }

  display.setTextSize(1);
  display.setTextColor(SSD1306_WHITE);
  display.setCursor(0, 0);
  display.print("E.V.E.  /  ");
  if (Senses::notice && millis() - Senses::noticeTime < 1600) {
    display.print(Senses::notice);
    display.drawCircle(cx, cy, radius + 3, SSD1306_WHITE);
  } else {
    display.print(mood);
  }

  display.drawLine(0, 49, 127, 49, SSD1306_WHITE);
  display.setCursor(0, 53);
  display.print("E:");
  display.print(energy);
  display.print(" C:");
  display.print(curiosity);
  display.print(" A:");
  display.print(activity);

  display.display();
}

void parseLine(String line) {
  line.trim();
  if (line == "EVE_IMU?") {
    Serial.printf("EVE_IMU|0x%02X|0x%02X|%d\n", Senses::imu, Senses::imuId, Senses::speed);
    return;
  }
  if (line == "EVE_DIAG") {
    view = CLASSIC;
    diagnosticsAt = millis();
    return;
  }
  if (line == "EVE_SENSORS?") {
    Senses::lastQuery = millis();
    Senses::reporting = true;
    return;
  }
  if (line == "EVE_FACE|TEST" || line == "EVE_FACE|LIVE") {
    view = line == "EVE_FACE|TEST" ? TEST_FACE : LIVE_FACE;
    Senses::lastQuery = millis();
    return;
  }
  if (line == "EVE_OLED?") {
    // Diagnostic readback of the framebuffer. No input event or engine update.
    static const char digits[] = "0123456789abcdef";
    Serial.print("EVE_PIXELS|");
    for (int i = 0; i < SCREEN_WIDTH * SCREEN_HEIGHT / 8; ++i) {
      uint8_t b = display.getBuffer()[i];
      Serial.write(digits[b >> 4]);
      Serial.write(digits[b & 15]);
    }
    Serial.println();
    return;
  }
  if (!line.startsWith("EVE|")) return;

  const int maxParts = 7;
  String parts[maxParts];
  int start = 0;
  int part = 0;

  while (part < maxParts - 1) {
    int sep = line.indexOf('|', start);
    if (sep < 0) break;
    parts[part++] = line.substring(start, sep);
    start = sep + 1;
  }
  parts[part++] = line.substring(start);
  if (part < 7) return;

  energy = constrain(parts[1].toInt(), 0, 100);
  curiosity = constrain(parts[2].toInt(), 0, 100);
  activity = constrain(parts[3].toInt(), 0, 100);
  mood = parts[4];
  actionName = parts[5];
  seedValue = constrain(parts[6].toInt(), 0, 9999);
  if (view == SHOWCASE || view == IDLE) view = LEGACY_FACE;
  drawOrganism();
}

void setup() {
  Serial.begin(115200);
  Serial.setTimeout(50);
  Wire.begin(SDA_PIN, SCL_PIN);

  if (!display.begin(SSD1306_SWITCHCAPVCC, OLED_ADDR)) {
    Serial.println("OLED_INIT_FAILED: check controller/address/wiring");
    while (true) delay(1000);
  }

  display.clearDisplay();
  display.setTextColor(SSD1306_WHITE);
  display.setTextSize(1);
  readyAt = millis();
  drawOrganism();
  Senses::begin();
  readyAt = millis();
  drawOrganism();
  // Terminate any stray boot-ROM bytes before the first protocol line.
  Serial.println("\nEVE_BODY_READY");
}

void loop() {
  Senses::poll();
  if (((view == TEST_FACE || view == LIVE_FACE) && millis()-Senses::lastQuery >= 10000) ||
      (view == CLASSIC && millis()-diagnosticsAt >= 30000)) {
    view = IDLE;
    seedValue = 1234;
  }
  if (Serial.available()) {
    String line = Serial.readStringUntil('\n');
    parseLine(line);
  }
  if (millis() - lastFrame >= (view == CLASSIC ? 350 : 10)) {
    lastFrame = millis();
    frameNo++;
    drawOrganism();
  }
}
