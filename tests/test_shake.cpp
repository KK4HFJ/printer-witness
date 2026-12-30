#include "../witness/shake.h"
#include <cstdio>
#include <cstdlib>
#include <cstring>
static int bad = 0;
static void ok(const char *n, bool g, double v = 0) { printf("%s %s (%.2f)\n", g ? "PASS" : "FAIL", n, v); bad += !g; }
static double noise() { return (rand() / (double)RAND_MAX - 0.5) * 2; }
static Shake sec(double ax, double ay, double az, double mg, double hz, double hiss, int n = 200) {
  Second s;
  for (int i = 0; i < n; i++) {
    double w = mg / 1000 * sqrt(2) * sin(2 * M_PI * hz * i / 200);
    int16_t r[3] = {(int16_t)lround((ax + w + hiss * noise()) * 8192), (int16_t)lround((ay + hiss * noise()) * 8192), (int16_t)lround((az + hiss * noise()) * 8192)};
    s.add(r);
  }
  return boilDown(s, 200);
}
int main() {
  Shake a = sec(0, 0, 1, 0, 1, 0.004); ok("still reads small", a.ok && a.mg < 6, a.mg);
  Shake b = sec(0, 0, 1, 50, 30, 0.004); ok("50 mg at 30 Hz reads 50", b.ok && fabs(b.mg - 50) < 1.5, b.mg);
  Shake c = sec(0.577, 0.577, 0.577, 50, 30, 0.004); ok("same at any mounting angle", c.ok && fabs(c.mg - b.mg) < 1.5, c.mg);
  Shake n = sec(0, 0, -1, 0, 1, 0.004); ok("upside down is fine", n.ok);
  Shake z = sec(0, 0, 0, 0, 1, 0); ok("asleep (all zeros) is not 'still'", !z.ok);
  Shake s = sec(0, 0, 1, 0, 1, 0); ok("frozen value is not 'still'", !s.ok && !strcmp(s.why, "stuck"));
  Shake m = sec(0, 0, 1, 0, 1, 0.004, 60); ok("too few readings is not 'still'", !m.ok);
  Shake f = sec(3.99, 3.99, 3.99, 0, 1, 0.0001); ok("bus stuck high rejected", !f.ok);
  float t;
  uint8_t d1[9] = {0x91, 0x01, 0x4B, 0x46, 0x7F, 0xFF, 0x0F, 0x10, 0}; // 25.0625 C
  for (int k = 0; k < 256; k++) { d1[8] = k; if (readScratch(d1, t)) break; }
  ok("25.06 C decoded", readScratch(d1, t) && fabs(t - 25.0625) < 0.001, t);
  d1[0] ^= 1; ok("bad checksum rejected", !readScratch(d1, t));
  uint8_t on[9] = {0x50, 0x05, 0x4B, 0x46, 0x7F, 0xFF, 0x0C, 0x10, 0x1C}; // the datasheet's power-on example
  ok("power-on 85.0 rejected", !readScratch(on, t));
  on[6] = 0x0F; bool any = false; for (int k = 0; k < 256; k++) { on[8] = k; any |= readScratch(on, t); }
  ok("a real 85.0 accepted", any && fabs(t - 85) < 0.001, t);
  uint8_t zero[9] = {0}, ones[9]; memset(ones, 255, 9);
  ok("line shorted low rejected", !readScratch(zero, t)); ok("nothing on the line rejected", !readScratch(ones, t));
  ok("SHTC3 checksum, the datasheet's own example", sensirionCrc(0xBE, 0xEF) == 0x92);
  uint8_t sht[6] = {0x64, 0x8B, 0, 0x2E, 0x14, 0}; sht[2] = sensirionCrc(sht[0], sht[1]); sht[5] = sensirionCrc(sht[3], sht[4]);
  Air air = readAir(sht); ok("SHTC3 23.7 C decoded", air.ok && fabs(air.celsius - 23.73) < 0.01, air.celsius);
  ok("SHTC3 18.0 % decoded", fabs(air.humidity - 18.0) < 0.01, air.humidity);
  int caught = 0; for (int i = 0; i < 48; i++) { sht[i / 8] ^= 1 << i % 8; caught += !readAir(sht).ok; sht[i / 8] ^= 1 << i % 8; }
  ok("any one wrong bit rejects both", caught == 48, caught);
  uint8_t none[6], low[6] = {0}; memset(none, 255, 6);
  ok("SHTC3 not there rejected", !readAir(none).ok); ok("SHTC3 line shorted low rejected", !readAir(low).ok);
  return bad;
}
