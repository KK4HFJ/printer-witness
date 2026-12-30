// Witness box 0.2, for an ESP32-S3. It watches a machine and says what it sees. It cannot control anything.
//
//   GY-521 (MPU-6050):  VCC to 3V3, GND to GND, SDA to GPIO 8, SCL to GPIO 9
//   SHTC3 (optional):   + to 3V3, - to GND, SDA to GPIO 8, SCL to GPIO 9, the same two pins as the GY-521
//   DS18B20:            red to 3V3, black to GND, yellow to GPIO 4, and 4.7k from GPIO 4 to 3V3 unless its board has one
//
//   lab/witness/<NAME>/status   online / offline     (kept; the broker says offline if the board dies)
//   lab/witness/<NAME>/about    what this box is and what it measures   (kept)
//   lab/witness/<NAME>/now      once a second. A sensor that isn't working reads null, never zero.
#include <WiFi.h>
#include <Wire.h>
#include <PubSubClient.h>
#include <OneWire.h>
#include "shake.h"
#ifdef BENCH
#include "bench.h"
#else
#include "settings.h"
#endif

const char *NAME = "printer", *WATCHES = "octoprint", *VERSION = "0.2.0";
const int SDA_PIN = 8, SCL_PIN = 9, TEMP_PIN = 4;
const float HOT_C = 60;                  // fixed limit, judged here, whatever the network is doing
const bool NO_DS18B20 = false;           // true if you build it without one: the SHTC3 then gives "temp" and "hot" as well
const int RATE = 200;                    // accelerometer readings a second
const unsigned long RETRY_MS = 5000;

const uint8_t MPU = 0x68;                // AD0 left alone or on GND
const uint8_t SHT = 0x70;                // the only address an SHTC3 has
struct Report { Shake shake; Air air; };
QueueHandle_t seconds;                   // finished seconds, on their way out
OneWire wire1(TEMP_PIN);
WiFiClient net;
PubSubClient mqtt(net);
unsigned long lastTry = 0, count = 0;
bool haveTemp = false;
float celsius = 0;
String base = String("lab/witness/") + NAME;

bool put(uint8_t reg, uint8_t value) {
  Wire.beginTransmission(MPU);
  Wire.write(reg);
  Wire.write(value);
  return Wire.endTransmission() == 0;
}

bool wakeSensor() {
  Wire.end();                            // a wire pulled off mid-reading can leave the bus stuck
  Wire.begin(SDA_PIN, SCL_PIN, 400000);
  Wire.setTimeOut(10);
  return put(0x6B, 0x01)                 // awake, steady clock
      && put(0x1A, 0x03)                 // 44 Hz filter: motor and frame shake, less hiss
      && put(0x1C, 0x08);                // +/-4 g
}

bool readSensor(int16_t raw[3]) {
  Wire.beginTransmission(MPU);
  Wire.write(0x3B);
  if (Wire.endTransmission(false) != 0 || Wire.requestFrom(MPU, (uint8_t)6) != 6) return false;
  for (int i = 0; i < 3; i++) { int hi = Wire.read(); raw[i] = (int16_t)(hi << 8 | Wire.read()); }
  return true;
}

bool tell(uint16_t command) {
  Wire.beginTransmission(SHT);
  Wire.write(command >> 8);
  Wire.write(command & 0xFF);
  return Wire.endTransmission() == 0;
}

// The SHTC3 needs 12 ms to measure. Waiting would cost vibration readings, so it gets one short message at a time.
// Only the sampler touches the bus, so the two sensors never talk at once.
void readSht(int tick, Air &air) {
  static bool asked = false;
  if (tick == 20) asked = tell(0x3517);                              // wake up
  else if (tick == 21 && asked) asked = tell(0x7866);                // measure, and don't hold the bus meanwhile
  else if (tick == 25 && asked) {                                    // 20 ms later
    uint8_t d[6];
    if (Wire.requestFrom(SHT, (uint8_t)6) == 6) { for (uint8_t &b : d) b = Wire.read(); air = readAir(d); }
    tell(0xB098);                                                    // sleep, so it doesn't warm itself
  }
}

void sampler(void *) {                   // its own task, so a slow network never spoils a reading
  bool awake = false;
  int ticks = 0;
  Second now;
  Air air;
  TickType_t clockwork = xTaskGetTickCount();
  while (true) {
    vTaskDelayUntil(&clockwork, pdMS_TO_TICKS(1000 / RATE));
    int16_t raw[3];
    if (awake && readSensor(raw)) now.add(raw);
    else if (awake && ++now.missed > 5) awake = false;
    readSht(ticks, air);
    if (++ticks < RATE) continue;
    Report r = {boilDown(now, RATE), air};
    xQueueSend(seconds, &r, 0);
    if (!r.shake.ok) awake = wakeSensor(); // a blink in its power puts the sensor back to sleep
    now = Second();
    air = Air();
    ticks = 0;
    clockwork = xTaskGetTickCount();
  }
}

void readTemp() {                        // once a second: collect the last reading, ask for the next
  uint8_t d[9];
  haveTemp = false;
  if (wire1.reset()) {
    wire1.skip();
    wire1.write(0xBE);
    for (int i = 0; i < 9; i++) d[i] = wire1.read();
    haveTemp = readScratch(d, celsius);
    wire1.reset();
    wire1.skip();
    wire1.write(0x44);
  }
}

void introduce() {
  char text[700];
  snprintf(text, sizeof text,
    "{\"kind\":\"witness\",\"name\":\"%s\",\"version\":\"%s\",\"watches\":\"%s\",\"chip\":\"%s\",\"every_s\":1,"
    "\"measures\":[{\"name\":\"shake\",\"unit\":\"mg\",\"what\":\"vibration, RMS over one second\"},"
    "{\"name\":\"temp\",\"unit\":\"C\",\"what\":\"temperature at the sensor\"},"
    "{\"name\":\"air\",\"unit\":\"C\",\"what\":\"air temperature, SHTC3\"},"
    "{\"name\":\"humidity\",\"unit\":\"%%\",\"what\":\"relative humidity, SHTC3\"}],"
    "\"limits\":{\"hot_c\":%.0f},\"controls\":[]}", NAME, VERSION, WATCHES, ESP.getChipModel(), HOT_C);
  mqtt.publish((base + "/about").c_str(), text, true);
}

void keepConnected() {
  if (mqtt.connected()) { mqtt.loop(); return; }
  if (WiFi.status() != WL_CONNECTED || millis() - lastTry < RETRY_MS) return;
  lastTry = millis();
  String status = base + "/status";
  if (!mqtt.connect((String("witness-") + NAME).c_str(), BROKER_USER, BROKER_PASSWORD,
                    status.c_str(), 1, true, "offline")) return;
  introduce();
  mqtt.publish(status.c_str(), "online", true);
}

void report(const Shake &s, const Air &a) {
  char shake[16] = "null", temp[16] = "null", air[16] = "null", humidity[16] = "null", text[260];
  if (s.ok) snprintf(shake, sizeof shake, "%.1f", s.mg);
  if (NO_DS18B20) { haveTemp = a.ok; celsius = a.celsius; }
  if (haveTemp) snprintf(temp, sizeof temp, "%.2f", celsius);
  if (a.ok) { snprintf(air, sizeof air, "%.2f", a.celsius); snprintf(humidity, sizeof humidity, "%.1f", a.humidity); }
  snprintf(text, sizeof text, "{\"n\":%lu,\"shake\":%s,\"sensor\":\"%s\",\"samples\":%d,\"temp\":%s,\"hot\":%s,"
           "\"air\":%s,\"humidity\":%s,\"up\":%lu}",
           ++count, shake, s.why, s.samples, temp, haveTemp && celsius >= HOT_C ? "true" : "false",
           air, humidity, millis() / 1000);
  if (mqtt.connected()) mqtt.publish((base + "/now").c_str(), text);
}

void begin() {
  seconds = xQueueCreate(4, sizeof(Report));
  WiFi.begin(WIFI_NAME, WIFI_PASSWORD);
  net.setConnectionTimeout(300);
  mqtt.setSocketTimeout(1);
  mqtt.setBufferSize(768);
  mqtt.setServer(BROKER, 1883);
  xTaskCreatePinnedToCore(sampler, "sampler", 4096, NULL, 3, NULL, 1);
  enableLoopWDT();                       // if the program locks up, restart the board
}

void work() {
  keepConnected();
  Report r;
  if (xQueueReceive(seconds, &r, 0)) { if (!NO_DS18B20) readTemp(); report(r.shake, r.air); }
  delay(2);
}

#ifndef BENCH
void setup() { Serial.begin(115200); begin(); }
void loop() { work(); }
#else
void run(unsigned long ms) { unsigned long t = millis(); while (millis() - t < ms) { work(); feedLoopWDT(); } }

void setup() {
  Serial.begin(115200);
  delay(300);
  readConfig();
  begin();
  unsigned long t = millis();
  while (!mqtt.connected() && millis() - t < 40000) run(200);
  Serial.printf("BENCH %s connected to the broker\n", mqtt.connected() ? "PASS" : "FAIL");
  Serial.println("BENCH READY");
}

void loop() {
  run(20);
  if (!Serial.available()) return;
  String c = readLine();
  if (c == "HANG") { Serial.println("BENCH HANGING"); Serial.flush(); while (true) { } }
  if (c == "DIE") { Serial.println("BENCH DYING"); Serial.flush(); esp_deep_sleep_start(); }
  Serial.println("BENCH OK " + c);
}
#endif
