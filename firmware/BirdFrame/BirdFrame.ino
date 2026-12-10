/*
 * Bird frame: shows the picture drawn by the cloud job on a 7.5" 4-grey e-paper.
 *
 * Hardware: Seeed XIAO ePaper Display Board EE05 (XIAO ESP32-S3 Plus)
 *           + Seeed 7.5" monochrome ePaper 800x480 (UC8179).
 * Libraries: Seeed_GFX2 (github.com/Seeed-Studio/Seeed_GFX2), WiFiManager (tzapu).
 * Arduino:  Board "XIAO_ESP32S3_PLUS", Tools > PSRAM > "OPI PSRAM".
 *
 * Every CHECK_EVERY_MINUTES it wakes, joins Wi-Fi, reads frame.txt and, only if
 * its first line has changed, downloads frame.bin (192,000 bytes, 2 pixels per
 * byte, 0 = black .. 3 = white), shows it and goes back to sleep. E-paper keeps
 * the picture with no power, so a failed check simply leaves the last bird up.
 *
 * Wi-Fi: when plugged in and the saved network isn't there (or after ~2 hours of
 * failed checks) the frame shows setup instructions and opens its own network, SETUP_NETWORK_NAME.
 * Join it from a phone and pick the Wi-Fi to use. Hold the button nearest the
 * USB socket (KEY1) while plugging in to forget the saved Wi-Fi and set up again.
 */
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <HTTPClient.h>
#include <Preferences.h>
#include <WiFiManager.h>
#include <esp_sleep.h>

#include <Seeed_GFX.h>
#include "board/boards/XIAO_ePaper_Boards.h"
#include "panel/configs/Seeed_Panel_Configs.h"
#include "driver/epaper/Driver_UC8179.h"
#include "panel/Panel_EPaper.h"

#include "config.h"

static const int KEY1_PIN = 2;                 // EE05 button, active LOW
static const size_t FRAME_BYTES = 800 * 480 / 2;
static const int SETUP_WAIT_SECONDS = 600;     // how long the setup network stays open
static const int FAILS_BEFORE_SETUP = 8;       // ~2 hours of failed checks

RTC_DATA_ATTR int failedChecks = 0;            // survives deep sleep

Seeed_GFX display;
bool displayReady = false;
Preferences prefs;

// ------------------------------------------------------------------ display

bool startDisplay() {
  if (displayReady) return true;
  if (!display.begin<Board_XIAO_ePaper_EE05, Config_Seeed_ePaper_7inch5_BW_UC8179>()) {
    Serial.printf("Display start failed: %s\n", display.lastResult().message);
    return false;
  }
  displayReady = true;
  return true;
}

void showMessage(const char* title, const char* line1, const char* line2, const char* line3) {
  if (!startDisplay()) return;
  display.fillScreen(TFT_WHITE);
  display.setTextColor(TFT_BLACK);
  display.setTextSize(4);
  display.drawString(title, 50, 90);
  display.setTextSize(2);
  display.drawString(line1, 50, 190);
  display.drawString(line2, 50, 240);
  display.drawString(line3, 50, 290);
  display.update();
  // The bird has been replaced, so make sure the next good check redraws it.
  prefs.putString("shown", "");
}

bool showFrame(const uint8_t* data) {
  if (!startDisplay()) return false;
  GfxResult mode = display.panel().configure(PanelMode::Gray4);
  if (!mode) {
    Serial.printf("Gray4 mode failed: %s\n", mode.message);
    return false;
  }
  if (!display.pushImage4BPP(0, 0, 800, 480, data)) {
    Serial.println("pushImage4BPP failed");
    return false;
  }
  GfxResult r = display.refresh();
  if (!r) {
    Serial.printf("Refresh failed: %s\n", r.message);
    return false;
  }
  return true;
}

// ------------------------------------------------------------------ Wi-Fi

void onSetupStarted(WiFiManager*) {
  showMessage("Bird frame: Wi-Fi setup",
              "1. On your phone, join the Wi-Fi network:",
              "   " SETUP_NETWORK_NAME,
              "2. Pick your Wi-Fi and type its password.");
}

bool connectWiFi(bool forceSetup) {
  WiFi.mode(WIFI_STA);
  WiFiManager wm;
  wm.setAPCallback(onSetupStarted);
  wm.setConfigPortalTimeout(SETUP_WAIT_SECONDS);
  wm.setConnectTimeout(30);
  wm.setTitle("Bird frame");
  if (forceSetup) {
    wm.resetSettings();
    return wm.startConfigPortal(SETUP_NETWORK_NAME);
  }
  if (failedChecks >= FAILS_BEFORE_SETUP) {
    // Saved network keeps failing (new office, new router...): offer setup again.
    return wm.autoConnect(SETUP_NETWORK_NAME);
  }
  if (!wm.getWiFiIsSaved()) return wm.autoConnect(SETUP_NETWORK_NAME);  // never set up
  // Try the saved network quietly first.
  WiFi.begin();
  for (int i = 0; i < 60 && WiFi.status() != WL_CONNECTED; i++) delay(500);
  if (WiFi.status() == WL_CONNECTED) return true;
  // Just plugged in somewhere new (not a routine wake-up)? Offer setup straight away.
  if (esp_sleep_get_wakeup_cause() != ESP_SLEEP_WAKEUP_TIMER) return wm.autoConnect(SETUP_NETWORK_NAME);
  return false;
}

// ------------------------------------------------------------------ download

bool httpGet(const String& url, uint8_t* buf, size_t cap, size_t& got) {
  WiFiClientSecure client;
  client.setInsecure();  // the picture isn't secret; skips certificate upkeep on a device abroad
  HTTPClient http;
  http.setFollowRedirects(HTTPC_STRICT_FOLLOW_REDIRECTS);
  http.setTimeout(20000);
  if (!http.begin(client, url)) return false;
  if (strlen(GITHUB_TOKEN) > 0) http.addHeader("Authorization", String("token ") + GITHUB_TOKEN);
  http.addHeader("Cache-Control", "no-cache");
  int code = http.GET();
  if (code != 200) {
    Serial.printf("GET %s -> %d\n", url.c_str(), code);
    http.end();
    return false;
  }
  auto* stream = http.getStreamPtr();
  got = 0;
  unsigned long last = millis();
  while (got < cap && (http.connected() || stream->available()) && millis() - last < 20000) {
    size_t n = stream->available();
    if (n) {
      got += stream->readBytes(buf + got, min(n, cap - got));
      last = millis();
    } else {
      delay(5);
    }
  }
  http.end();
  return true;
}

// ------------------------------------------------------------------ main

void sleepNow() {
  WiFi.disconnect(true);
  WiFi.mode(WIFI_OFF);
  Serial.printf("Sleeping %d minutes\n", CHECK_EVERY_MINUTES);
  Serial.flush();
  esp_sleep_enable_timer_wakeup((uint64_t)CHECK_EVERY_MINUTES * 60ULL * 1000000ULL);
  esp_deep_sleep_start();
}

void setup() {
  Serial.begin(115200);
  delay(300);
  pinMode(KEY1_PIN, INPUT_PULLUP);
  prefs.begin("birdframe", false);

  bool forceSetup = (digitalRead(KEY1_PIN) == LOW);
  if (!connectWiFi(forceSetup)) {
    failedChecks++;
    Serial.printf("No Wi-Fi (%d failed checks)\n", failedChecks);
    sleepNow();
  }

  // 1. Has the picture changed?
  static char idBuf[200];
  size_t got = 0;
  if (!httpGet(String(FRAME_BASE_URL) + "frame.txt", (uint8_t*)idBuf, sizeof(idBuf) - 1, got) || got < 6) {
    failedChecks++;
    sleepNow();
  }
  idBuf[got] = 0;
  String id = String(idBuf);
  id = id.substring(0, id.indexOf('\n'));
  id.trim();
  failedChecks = 0;
  if (id == prefs.getString("shown", "")) {
    Serial.printf("Same picture (%s)\n", id.c_str());
    sleepNow();
  }

  // 2. Download and show it.
  uint8_t* frame = (uint8_t*)ps_malloc(FRAME_BYTES);
  if (!frame) {
    Serial.println("Out of PSRAM - is Tools > PSRAM set to OPI PSRAM?");
    sleepNow();
  }
  if (httpGet(String(FRAME_BASE_URL) + "frame.bin", frame, FRAME_BYTES, got) && got == FRAME_BYTES) {
    Serial.printf("New picture %s, drawing...\n", id.c_str());
    if (showFrame(frame)) prefs.putString("shown", id);
  } else {
    Serial.printf("Download incomplete (%u bytes)\n", (unsigned)got);
  }
  free(frame);
  sleepNow();
}

void loop() {}
