// Bench build only (-DBENCH). Settings arrive over USB serial, so no password is ever in a file.
#pragma once
#include <Arduino.h>
String cfgSsid, cfgPass, cfgHost, cfgUser, cfgPw;
#define WIFI_NAME       cfgSsid.c_str()
#define WIFI_PASSWORD   cfgPass.c_str()
#define BROKER          cfgHost.c_str()
#define BROKER_USER     cfgUser.c_str()
#define BROKER_PASSWORD cfgPw.c_str()
static String readLine() {
  String s;
  while (true) {
    while (!Serial.available()) delay(2);
    char c = Serial.read();
    if (c == '\n') return s;
    if (c != '\r') s += c;
  }
}
static void readConfig() {
  while (Serial.available()) Serial.read();
  Serial.println("BENCH WANT CONFIG");
  cfgSsid = readLine(); cfgPass = readLine(); cfgHost = readLine(); cfgUser = readLine(); cfgPw = readLine();
  Serial.println("BENCH CONFIG OK");
}
