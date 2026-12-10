/*
 * Bird frame: shows the picture drawn by the cloud job on a 7.5" 4-grey e-paper.
 *
 * Hardware: Seeed XIAO ePaper Display Board EE05 (XIAO ESP32-S3 Plus)
 *           + Seeed 7.5" monochrome ePaper 800x480 (UC8179).
 * Libraries: Seeed_GFX2 (github.com/Seeed-Studio/Seeed_GFX2), WiFiManager (tzapu).
 * Arduino:  esp32 boards 3.3.x (not 4.x yet), board "XIAO_ESP32S3_PLUS",
 *           Tools > PSRAM > "OPI PSRAM", Tools > USB CDC On Boot > "Enabled".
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
 *
 * Updates: every FIRMWARE_CHECK_EVERY_HOURS (and when plugged in) it reads
 * firmware.txt from FIRMWARE_BASE_URL. If GitHub has built a newer version it
 * downloads it into the spare half of the flash, checks it and restarts into it.
 * The new version runs "on trial": it must reach GitHub and read the picture
 * before it is kept. If it crashes or can't get online, the board goes back to
 * the previous version by itself and won't try that build again.
 */
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <HTTPClient.h>
#include <Preferences.h>
#include <WiFiManager.h>
#include <Update.h>
#include <esp_ota_ops.h>
#include <esp_sleep.h>
#include <esp_log.h>

#include <Seeed_GFX.h>
#include "board/boards/XIAO_ePaper_Boards.h"
#include "panel/configs/Seeed_Panel_Configs.h"
#include "driver/epaper/Driver_UC8179.h"
#include "panel/Panel_EPaper.h"

#include "config.h"
#include "build_info.h"

static const int KEY1_PIN = 2;                 // EE05 button, active LOW
static const size_t FRAME_BYTES = 800 * 480 / 2;
static const int SETUP_WAIT_SECONDS = 600;     // how long the setup network stays open
static const int FAILS_BEFORE_SETUP = 8;       // ~2 hours of failed checks
static const int WAKES_PER_FIRMWARE_CHECK = FIRMWARE_CHECK_EVERY_HOURS * 60 / CHECK_EVERY_MINUTES;

RTC_DATA_ATTR int failedChecks = 0;            // survives deep sleep
RTC_DATA_ATTR int wakesSinceFirmwareCheck = 0;

Seeed_GFX display;
bool displayReady = false;
Preferences prefs;
bool onTrial = false;                          // running a freshly installed update

// Tell the Arduino core not to accept a new update automatically at start-up;
// this sketch decides once it has proved it can get online (see keepThisVersion).
extern "C" bool verifyRollbackLater() { return true; }

// ------------------------------------------------------------------ display

static const int EPD_BUSY_PIN = 4;             // from Seeed_GFX2's EE05 pin map, for logging only

void logDisplay(const char* step, unsigned long since) {
  Serial.printf("  display: %s (%lu ms, busy pin %d)\n", step, millis() - since, digitalRead(EPD_BUSY_PIN));
}

bool startDisplay() {
  if (displayReady) return true;
  unsigned long t = millis();
  if (!display.begin<Board_XIAO_ePaper_EE05, Config_Seeed_ePaper_7inch5_BW_UC8179>()) {
    Serial.printf("Display start failed: %s\n", display.lastResult().message);
    return false;
  }
  logDisplay("started", t);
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
  unsigned long t = millis();
  GfxResult r = display.refresh();
  if (!r) Serial.printf("Message refresh failed: %s\n", r.message);
  logDisplay("message drawn", t);
  // The bird has been replaced, so make sure the next good check redraws it.
  prefs.putString("shown", "");
}

bool showFrame(const uint8_t* data) {
  if (!startDisplay()) return false;
  unsigned long t = millis();
  GfxResult mode = display.panel().configure(PanelMode::Gray4);
  logDisplay("4-grey mode set", t);
  if (!mode) {
    Serial.printf("Gray4 mode failed: %s\n", mode.message);
    return false;
  }
  t = millis();
  if (!display.pushImage4BPP(0, 0, 800, 480, data)) {
    Serial.println("pushImage4BPP failed");
    return false;
  }
  logDisplay("picture sent", t);
  t = millis();
  GfxResult r = display.refresh();
  logDisplay("refresh finished", t);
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
  if (onTrial) {
    // A new version on trial never opens setup: if it can't use the Wi-Fi the
    // old version could, it is the new version that's wrong.
    WiFi.begin();
    for (int i = 0; i < 90 && WiFi.status() != WL_CONNECTED; i++) delay(500);
    return WiFi.status() == WL_CONNECTED;
  }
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

// Starts a GET; on success the caller reads http.getStreamPtr() and calls http.end().
bool httpOpen(HTTPClient& http, WiFiClientSecure& client, const String& url) {
  client.setInsecure();  // the picture isn't secret; skips certificate upkeep on a device abroad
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
  return true;
}

bool httpGet(const String& url, uint8_t* buf, size_t cap, size_t& got) {
  WiFiClientSecure client;
  HTTPClient http;
  got = 0;
  if (!httpOpen(http, client, url)) return false;
  auto* stream = http.getStreamPtr();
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

// ------------------------------------------------------------------ updates

bool runningOnTrial() {
  esp_ota_img_states_t state;
  return esp_ota_get_state_partition(esp_ota_get_running_partition(), &state) == ESP_OK &&
         state == ESP_OTA_IMG_PENDING_VERIFY;
}

// Notes what happened to the last update attempt, so a build that failed its
// trial is never downloaded again.
void reviewLastUpdate() {
  uint32_t trying = prefs.getULong("trying", 0);
  if (!trying) return;
  if (trying != FIRMWARE_BUILD) {
    Serial.printf("Update to build %lu didn't work; back on build %lu\n",
                  (unsigned long)trying, (unsigned long)FIRMWARE_BUILD);
    prefs.putULong("bad", trying);
    prefs.remove("trying");
  } else if (!onTrial) {
    prefs.remove("trying");  // installed fine (or rollback isn't available)
  }
}

// Called once the new version has reached GitHub and read the picture.
void keepThisVersion() {
  if (!onTrial) return;
  esp_ota_mark_app_valid_cancel_rollback();
  prefs.remove("trying");
  onTrial = false;
  Serial.printf("Build %lu works - keeping it\n", (unsigned long)FIRMWARE_BUILD);
}

// The new version can't do its job: go back to the previous one now.
void rejectThisVersion(const char* why) {
  Serial.printf("Build %lu failed its trial (%s) - going back\n", (unsigned long)FIRMWARE_BUILD, why);
  Serial.flush();
  esp_ota_mark_app_invalid_rollback_and_reboot();  // restarts; returns only if there's nothing to go back to
}

void checkForUpdate() {
  if (!AUTO_UPDATE) return;
  char info[160];
  size_t got = 0;
  if (!httpGet(String(FIRMWARE_BASE_URL) + "firmware.txt", (uint8_t*)info, sizeof(info) - 1, got) || got < 10) return;
  info[got] = 0;
  unsigned long build = 0, size = 0;
  char md5[33] = {0};
  if (sscanf(info, "%lu %lu %32s", &build, &size, md5) != 3 || strlen(md5) != 32) {
    Serial.println("firmware.txt not understood");
    return;
  }
  if (build <= FIRMWARE_BUILD) {
    Serial.printf("Firmware up to date (build %lu)\n", (unsigned long)FIRMWARE_BUILD);
    return;
  }
  if (build == prefs.getULong("bad", 0)) {
    Serial.printf("Skipping build %lu, it failed before\n", build);
    return;
  }

  Serial.printf("Installing update: build %lu -> %lu (%lu bytes)\n", (unsigned long)FIRMWARE_BUILD, build, size);
  WiFiClientSecure client;
  HTTPClient http;
  if (!httpOpen(http, client, String(FIRMWARE_BASE_URL) + "firmware.bin")) return;
  if (!Update.begin(size)) {
    Serial.printf("Update can't start: %s\n", Update.errorString());
    http.end();
    return;
  }
  Update.setMD5(md5);
  size_t written = Update.writeStream(*http.getStreamPtr());
  http.end();
  if (written != size || !Update.end()) {  // end() also checks the MD5
    Serial.printf("Update failed after %u bytes: %s\n", (unsigned)written, Update.errorString());
    Update.abort();
    return;
  }
  prefs.putULong("trying", build);
  Serial.println("Update installed, restarting into it");
  Serial.flush();
  WiFi.disconnect(true);
  delay(200);
  ESP.restart();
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

// Returns true if GitHub was reached and the picture is up to date.
bool updatePicture() {
  static char idBuf[200];
  size_t got = 0;

  // 1. Has the picture changed?
  if (!httpGet(String(FRAME_BASE_URL) + "frame.txt", (uint8_t*)idBuf, sizeof(idBuf) - 1, got) || got < 6) {
    return false;
  }
  idBuf[got] = 0;
  String id = String(idBuf);
  id = id.substring(0, id.indexOf('\n'));
  id.trim();
  failedChecks = 0;
  keepThisVersion();  // reached GitHub and read the picture: this version works
  if (id == prefs.getString("shown", "")) {
    Serial.printf("Same picture (%s)\n", id.c_str());
    return true;
  }

  // 2. Download and show it.
  uint8_t* frame = (uint8_t*)ps_malloc(FRAME_BYTES);
  if (!frame) {
    Serial.println("Out of PSRAM - is Tools > PSRAM set to OPI PSRAM?");
    return true;
  }
  if (httpGet(String(FRAME_BASE_URL) + "frame.bin", frame, FRAME_BYTES, got) && got == FRAME_BYTES) {
    Serial.printf("New picture %s, drawing...\n", id.c_str());
    if (showFrame(frame)) prefs.putString("shown", id);
  } else {
    Serial.printf("Download incomplete (%u bytes)\n", (unsigned)got);
  }
  free(frame);
  return true;
}

void setup() {
  Serial.begin(115200);
  delay(300);
  // The screen's control lines share GPIO 43/44 with the chip's UART console;
  // keep system log chatter off it so it can't disturb the display.
  esp_log_level_set("*", ESP_LOG_NONE);
  pinMode(KEY1_PIN, INPUT_PULLUP);
  prefs.begin("birdframe", false);

  onTrial = runningOnTrial();
  Serial.printf("\nBird frame, firmware build %lu%s\n", (unsigned long)FIRMWARE_BUILD,
                onTrial ? " (new, on trial)" : "");
#ifndef CONFIG_APP_ROLLBACK_ENABLE
  Serial.println("Note: this ESP32 core has no automatic rollback");
#endif
  reviewLastUpdate();
  startDisplay();  // start the screen before Wi-Fi, as Seeed's examples do

  bool pluggedIn = esp_sleep_get_wakeup_cause() != ESP_SLEEP_WAKEUP_TIMER;
  bool forceSetup = (digitalRead(KEY1_PIN) == LOW);
  if (!connectWiFi(forceSetup)) {
    if (onTrial) rejectThisVersion("no Wi-Fi");
    failedChecks++;
    Serial.printf("No Wi-Fi (%d failed checks)\n", failedChecks);
    sleepNow();
  }

  if (!updatePicture()) {
    if (onTrial) rejectThisVersion("couldn't read the picture");
    failedChecks++;
    sleepNow();
  }

  // Look for new firmware when plugged in and every few hours after that.
  if (pluggedIn || ++wakesSinceFirmwareCheck >= WAKES_PER_FIRMWARE_CHECK) {
    wakesSinceFirmwareCheck = 0;
    checkForUpdate();  // restarts into the new version if there is one
  }
  sleepNow();
}

void loop() {}
