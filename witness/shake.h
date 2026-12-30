// The arithmetic, with no Arduino in it, so it can be tested on a PC.
#pragma once
#include <math.h>
#include <stdint.h>

// One second of accelerometer readings, boiled down to one number: how far the readings spread around
// their average. Gravity is the average, so it drops out and the box can be mounted at any angle.
struct Second {
  double sum[3] = {0, 0, 0}, squares[3] = {0, 0, 0};
  int samples = 0, missed = 0;

  void add(const int16_t raw[3]) {
    for (int i = 0; i < 3; i++) { sum[i] += raw[i]; squares[i] += (double)raw[i] * raw[i]; }
    samples++;
  }
};

struct Shake {
  bool ok;              // false: the sensor is missing, asleep or stuck. Never report that as "still".
  float mg;             // thousandths of a g, RMS, all three axes together
  int samples;
  const char *why;
};

const double COUNTS_PER_G = 8192;       // the MPU-6050 at +/-4 g

inline Shake boilDown(const Second &s, int wanted) {
  if (s.samples < wanted / 2) return {false, 0, s.samples, "no answer"};
  double spread = 0, gravity = 0;
  for (int i = 0; i < 3; i++) {
    double mean = s.sum[i] / s.samples;
    spread += s.squares[i] / s.samples - mean * mean;
    gravity += mean * mean;
  }
  double g = sqrt(gravity) / COUNTS_PER_G, mg = 1000 * sqrt(spread > 0 ? spread : 0) / COUNTS_PER_G;
  if (spread <= 0) return {false, 0, s.samples, "stuck"};            // a live sensor always has some noise
  if (g < 0.5 || g > 1.5) return {false, 0, s.samples, "no gravity"};
  return {true, (float)mg, s.samples, "ok"};
}

// An SHTC3's six bytes: temperature, its checksum, humidity, its checksum. Either checksum wrong and neither is used.
struct Air { bool ok = false; float celsius = 0, humidity = 0; };

inline uint8_t sensirionCrc(uint8_t a, uint8_t b) {
  uint8_t crc = 0xFF;
  const uint8_t both[2] = {a, b};
  for (uint8_t d : both) { crc ^= d; for (int k = 0; k < 8; k++) crc = crc & 0x80 ? crc << 1 ^ 0x31 : crc << 1; }
  return crc;
}

inline Air readAir(const uint8_t d[6]) {
  Air a;
  if (sensirionCrc(d[0], d[1]) != d[2] || sensirionCrc(d[3], d[4]) != d[5]) return a;
  a.celsius = -45 + 175 * (d[0] << 8 | d[1]) / 65536.0f;
  a.humidity = 100 * (d[3] << 8 | d[4]) / 65536.0f;
  a.ok = true;
  return a;
}

// A DS18B20's nine bytes. False if the checksum is wrong or it is the 85.0 it shows before its first reading.
inline bool readScratch(const uint8_t d[9], float &celsius) {
  uint8_t crc = 0, any = 0;
  for (int i = 0; i < 8; i++) {
    uint8_t b = d[i];
    any |= b;
    for (int k = 0; k < 8; k++) { uint8_t mix = (crc ^ b) & 1; crc >>= 1; if (mix) crc ^= 0x8C; b >>= 1; }
  }
  if (!any || crc != d[8]) return false;
  int16_t raw = (int16_t)(d[1] << 8 | d[0]);
  if (raw == 0x0550 && d[6] == 0x0C) return false;                   // power-on value, not a reading
  celsius = raw / 16.0f;
  return celsius >= -55 && celsius <= 125;
}
