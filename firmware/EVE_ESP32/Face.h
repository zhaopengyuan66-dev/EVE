#pragma once
#include <Adafruit_GFX.h>

namespace Face {
enum Look { CALM, WONDER, NAP, CUDDLE, BOUNCE, LISTEN, SNUGGLE };

struct Pose {
  int8_t x=0, y=0, height=16, smile=0, tilt=0;
};

struct Beat {
  uint16_t duration;
  Pose pose;
};

// The approved 128x64 boot preview. All times are in ms, independent of loop speed.
static const Beat demo[] = {
  {700,{}}, {50,{0,0,10}}, {80,{0,0,2}}, {50,{0,0,10}}, {150,{}},
  {80,{0,0,2}}, {440,{}},
  {60,{4,-1}}, {80,{10,-3,16,0,-2}}, {460,{9,-2,16,0,-2}},
  {190,{8,-2,16,0,-1}}, {60,{4,-1}}, {320,{}},
  {70,{0,2,12}}, {60,{0,-1}}, {100,{0,-4,20}}, {100,{0,-2}}, {50,{0,1,8}},
  {70,{0,0,16,2}}, {140,{0,-4,16,4}}, {130,{0,-1,16,4}}, {160,{0,0,16,4}},
  {100,{0,-2,16,4}}, {160,{0,-3,16,4}}, {100,{0,-1,16,4}}, {400,{0,0,16,4}},
  {90,{0,1,16,2}}, {100,{0,1,4}}, {70,{0,0,12}}, {660,{}},
  {240,{0,2,10}}, {280,{0,1,14}}, {170,{0,3,10}}, {180,{0,4,6}},
  {230,{0,5,4}}, {750,{0,6,2}}, {440,{0,5,2}}, {440,{0,6,2}},
  {110,{0,3,8}}, {90,{0,-1,18}}, {350,{}}
};
static constexpr size_t count = sizeof demo / sizeof *demo;

static Pose sequence(uint32_t t, size_t first=0, size_t end=count) {
  for (size_t i=first; i<end; ++i) {
    if (t < demo[i].duration) return demo[i].pose;
    t -= demo[i].duration;
  }
  return {};
}

static Pose animate(Look look, uint32_t time, int seed) {
  if (look == SNUGGLE) {
    static const int8_t sway[] = {0,1,2,3,3,2,1,0,-1,-2,-3,-3,-2,-1};
    int8_t x = sway[(time/110)%14];
    return {x, int8_t(2-abs(x)/2), 16, 2, int8_t(x/2)};
  }
  if (look == CUDDLE) return sequence(time, 17, 29);
  if (look == LISTEN) return sequence(time % 3600, 7, 13);
  if (look == NAP) {
    if (time < 870) return sequence(time, 30, 38);
    return {0, int8_t(5+(time/950)%2), 2};
  }
  if (look == BOUNCE) return sequence(time % 1650, 13, 17);
  uint32_t cycle = (look == WONDER ? 5200 : 8100) + seed%997;
  uint32_t phase = time % cycle;
  if (phase < 1700) return sequence(phase, 0, 7);
  if (phase > 2700 && phase < 3900) {
    Pose side = sequence(phase-2700, 7, 13);
    if ((time/cycle+seed)%2) {
      side.x = -side.x;
      side.tilt = -side.tilt;
    }
    return side;
  }
  if (phase > 4800 && phase < 5000) return sequence(phase-4800, 1, 4);
  return {};
}

static void paint(Adafruit_GFX &g, Pose p) {
  for (int side : {-1,1}) {
    int cx = 64 + 20*side + p.x;
    int cy = 32 + p.y + p.tilt*side;
    if (p.smile || (p.height <= 4 && p.y >= 4)) {
      // Centre and three mirrored pairs of square-ended steps.
      static const int8_t arc[3][4] = {{2,1,0,-2}, {-3,-2,0,1}, {-5,-3,0,3}};
      static const int dx[] = {0,4,8,10}, w[] = {8,4,2,2}, h[] = {6,6,7,5};
      for (int i=0; i<4; ++i) {
        int height = p.smile ? h[i] : 4;
        int top = cy + arc[p.smile/2][i] - height/2;
        if (!i) g.fillRect(cx-4, top, 8, height, 1);
        else {
          g.fillRect(cx+dx[i], top, w[i], height, 1);
          g.fillRect(cx-dx[i]-w[i], top, w[i], height, 1);
        }
      }
    } else if (p.height <= 4) {
      g.fillRect(cx-7, cy-2, 14, 4, 1);
    } else {
      int height = p.height + 2 + p.tilt*side;
      int top = cy - height/2;
      g.fillRect(cx-3, top, 6, height, 1);
      g.fillRect(cx-5, top+2, 10, height-4, 1);
      if (height>8) g.fillRect(cx-7, top+4, 14, height-8, 1);
    }
  }
}
}  // namespace Face
