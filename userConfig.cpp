#include "userConfig.h"

#include <string.h>

#include <FlashMemory.h>

static String normalizeTopicSuffix(const String& rawValue, const char* hostName)
{
  String value = rawValue;
  value.trim();
  value.replace('\\', '/');

  while (value.startsWith("/")) {
    value.remove(0, 1);
  }

  String host = hostName == nullptr ? "" : String(hostName);
  host.trim();
  while (host.startsWith("/")) {
    host.remove(0, 1);
  }
  while (host.endsWith("/")) {
    host.remove(host.length() - 1);
  }

  if (host.length() > 0) {
    String hostPrefix = host + "/";
    if (value == host) {
      value = "";
    }
    else if (value.startsWith(hostPrefix)) {
      value.remove(0, hostPrefix.length());
    }
  }

  while (value.startsWith("/")) {
    value.remove(0, 1);
  }

  return value;
}

static String boundedString(const char* source, size_t sourceSize)
{
  if (source == nullptr || sourceSize == 0) {
    return String("");
  }

  char buffer[128];
  size_t copySize = sourceSize;
  if (copySize > (sizeof(buffer) - 1)) {
    copySize = sizeof(buffer) - 1;
  }

  memcpy(buffer, source, copySize);
  buffer[copySize] = '\0';
  return String(buffer);
}

static void enforceStringTerminators(UserConfig& config)
{
  config.network.ssid[sizeof(config.network.ssid) - 1] = '\0';
  config.network.password[sizeof(config.network.password) - 1] = '\0';
  config.network.hostName[sizeof(config.network.hostName) - 1] = '\0';

  config.mqtt.server[sizeof(config.mqtt.server) - 1] = '\0';
  config.mqtt.clientId[sizeof(config.mqtt.clientId) - 1] = '\0';
  config.mqtt.willMessage[sizeof(config.mqtt.willMessage) - 1] = '\0';
  config.mqtt.initWillMessage[sizeof(config.mqtt.initWillMessage) - 1] = '\0';

  config.mqtt.topics.bell[sizeof(config.mqtt.topics.bell) - 1] = '\0';
  config.mqtt.topics.personUnknown[sizeof(config.mqtt.topics.personUnknown) - 1] = '\0';
  config.mqtt.topics.personKnown[sizeof(config.mqtt.topics.personKnown) - 1] = '\0';
  config.mqtt.topics.subPlayRtsp[sizeof(config.mqtt.topics.subPlayRtsp) - 1] = '\0';
  config.mqtt.topics.pubPlayRtspStart[sizeof(config.mqtt.topics.pubPlayRtspStart) - 1] = '\0';
  config.mqtt.topics.subPlayRtspStop[sizeof(config.mqtt.topics.subPlayRtspStop) - 1] = '\0';
  config.mqtt.topics.pubPlayRtspStopAck[sizeof(config.mqtt.topics.pubPlayRtspStopAck) - 1] = '\0';
  config.mqtt.topics.subDoorbellAck[sizeof(config.mqtt.topics.subDoorbellAck) - 1] = '\0';
  config.mqtt.topics.willTopic[sizeof(config.mqtt.topics.willTopic) - 1] = '\0';
}

static bool normalizeTopicField(char* destination, size_t destinationSize, const char* hostName)
{
  String normalized = normalizeTopicSuffix(boundedString(destination, destinationSize), hostName);
  if (normalized.length() >= destinationSize) {
    normalized = normalized.substring(0, destinationSize - 1);
  }

  if (boundedString(destination, destinationSize) == normalized) {
    return false;
  }

  strncpy(destination, normalized.c_str(), destinationSize - 1);
  destination[destinationSize - 1] = '\0';
  return true;
}

struct UserConfigFlashBlob {
  uint32_t magic;
  UserConfig config;
  uint32_t checksum;
};

static_assert(sizeof(UserConfigFlashBlob) <= USER_CONFIG_FLASH_REGION_SIZE, "USER_CONFIG_FLASH_REGION_SIZE is too small for UserConfigFlashBlob");
static_assert((USER_CONFIG_FLASH_OFFSET + sizeof(UserConfigFlashBlob)) <= USER_CONFIG_FLASH_REGION_SIZE, "USER_CONFIG_FLASH_OFFSET + blob size exceeds USER_CONFIG_FLASH_REGION_SIZE");

UserConfigService::UserConfigService()
{
  memset(&currentConfig, 0, sizeof(currentConfig));
}

UserConfigService& UserConfigService::instance()
{
  static UserConfigService service;
  return service;
}

bool UserConfigService::readBlobFromFlash()
{
  UserConfigFlashBlob blob;
  memset(&blob, 0, sizeof(blob));

  FlashMemory.begin(USER_CONFIG_FLASH_BASE, USER_CONFIG_FLASH_REGION_SIZE);
  FlashMemory.read(USER_CONFIG_FLASH_OFFSET);

  if (FlashMemory.buf == NULL || FlashMemory.buf_size < sizeof(blob)) {
    FlashMemory.end();
    return false;
  }

  memcpy(&blob, FlashMemory.buf, sizeof(blob));
  FlashMemory.end();

  if (blob.magic != USER_CONFIG_MAGIC) {
    return false;
  }
  if (blob.config.version != USER_CONFIG_VERSION) {
    return false;
  }

  uint32_t expectedChecksum = calculateChecksum((const uint8_t*)&blob.config, sizeof(blob.config));
  if (blob.checksum != expectedChecksum) {
    return false;
  }

  currentConfig = blob.config;
  enforceStringTerminators(currentConfig);
  return true;
}

bool UserConfigService::writeBlobToFlash()
{
  UserConfigFlashBlob blob;
  memset(&blob, 0, sizeof(blob));

  blob.magic = USER_CONFIG_MAGIC;
  blob.config = currentConfig;
  blob.config.version = USER_CONFIG_VERSION;
  blob.checksum = calculateChecksum((const uint8_t*)&blob.config, sizeof(blob.config));

  FlashMemory.begin(USER_CONFIG_FLASH_BASE, USER_CONFIG_FLASH_REGION_SIZE);
  FlashMemory.read(USER_CONFIG_FLASH_OFFSET);

  if (FlashMemory.buf == NULL || FlashMemory.buf_size < sizeof(blob)) {
    FlashMemory.end();
    return false;
  }

  memcpy(FlashMemory.buf, &blob, sizeof(blob));
  FlashMemory.write(USER_CONFIG_FLASH_OFFSET);
  FlashMemory.end();
  return true;
}

void UserConfigService::safeCopy(char* dst, size_t dstSize, const char* src)
{
  if (dstSize == 0) {
    return;
  }
  strncpy(dst, src, dstSize - 1);
  dst[dstSize - 1] = '\0';
}

uint32_t UserConfigService::calculateChecksum(const uint8_t* data, size_t len) const
{
  uint32_t checksum = 0;
  for (size_t index = 0; index < len; index++) {
    checksum = (checksum << 5) - checksum + data[index];
  }
  return checksum;
}

void UserConfigService::setDefaultUserConfig()
{
  memset(&currentConfig, 0, sizeof(currentConfig));

  currentConfig.version = USER_CONFIG_VERSION;

  safeCopy(currentConfig.network.ssid, sizeof(currentConfig.network.ssid), "subhSpec");
  safeCopy(currentConfig.network.password, sizeof(currentConfig.network.password), "pawan@158");
  safeCopy(currentConfig.network.hostName, sizeof(currentConfig.network.hostName), "Ameba_doorbellTest");

  safeCopy(currentConfig.mqtt.server, sizeof(currentConfig.mqtt.server), "192.168.12.198");
  currentConfig.mqtt.port = 1883;
  safeCopy(currentConfig.mqtt.clientId, sizeof(currentConfig.mqtt.clientId), "Advance doorbell_1");
  safeCopy(currentConfig.mqtt.willMessage, sizeof(currentConfig.mqtt.willMessage), "offline");
  safeCopy(currentConfig.mqtt.initWillMessage, sizeof(currentConfig.mqtt.initWillMessage), "");

  safeCopy(currentConfig.mqtt.topics.bell, sizeof(currentConfig.mqtt.topics.bell), "pcbtest/live");
  safeCopy(currentConfig.mqtt.topics.personUnknown, sizeof(currentConfig.mqtt.topics.personUnknown), "pcbtest/unknown");
  safeCopy(currentConfig.mqtt.topics.personKnown, sizeof(currentConfig.mqtt.topics.personKnown), "pcbtest/known");
  safeCopy(currentConfig.mqtt.topics.subPlayRtsp, sizeof(currentConfig.mqtt.topics.subPlayRtsp), "pcbtest/rtsp");
  safeCopy(currentConfig.mqtt.topics.pubPlayRtspStart, sizeof(currentConfig.mqtt.topics.pubPlayRtspStart), "pcbtest/start");
  safeCopy(currentConfig.mqtt.topics.subPlayRtspStop, sizeof(currentConfig.mqtt.topics.subPlayRtspStop), "pcbtest/stop");
  safeCopy(currentConfig.mqtt.topics.pubPlayRtspStopAck, sizeof(currentConfig.mqtt.topics.pubPlayRtspStopAck), "pcbtest/stop_Ack");
  safeCopy(currentConfig.mqtt.topics.subDoorbellAck, sizeof(currentConfig.mqtt.topics.subDoorbellAck), "pcbtest/doorbell_Ack");
  safeCopy(currentConfig.mqtt.topics.willTopic, sizeof(currentConfig.mqtt.topics.willTopic), "pcbtest/cnx/status");
}

bool UserConfigService::setKeyValue(const String& key, const String& value)
{
  if (key == "wifi.ssid") {
    safeCopy(currentConfig.network.ssid, sizeof(currentConfig.network.ssid), value.c_str());
    return true;
  }
  if (key == "wifi.pass") {
    safeCopy(currentConfig.network.password, sizeof(currentConfig.network.password), value.c_str());
    return true;
  }
  if (key == "wifi.host") {
    safeCopy(currentConfig.network.hostName, sizeof(currentConfig.network.hostName), value.c_str());
    return true;
  }
  if (key == "mqtt.server") {
    safeCopy(currentConfig.mqtt.server, sizeof(currentConfig.mqtt.server), value.c_str());
    return true;
  }
  if (key == "mqtt.port") {
    long parsedPort = value.toInt();
    if (parsedPort <= 0 || parsedPort > 65535) {
      return false;
    }
    currentConfig.mqtt.port = (uint16_t)parsedPort;
    return true;
  }
  if (key == "mqtt.client") {
    safeCopy(currentConfig.mqtt.clientId, sizeof(currentConfig.mqtt.clientId), value.c_str());
    return true;
  }
  if (key == "mqtt.willmsg") {
    safeCopy(currentConfig.mqtt.willMessage, sizeof(currentConfig.mqtt.willMessage), value.c_str());
    return true;
  }
  if (key == "mqtt.initmsg") {
    safeCopy(currentConfig.mqtt.initWillMessage, sizeof(currentConfig.mqtt.initWillMessage), value.c_str());
    return true;
  }
  if (key == "topic.bell") {
    String normalized = normalizeTopicSuffix(value, currentConfig.network.hostName);
    safeCopy(currentConfig.mqtt.topics.bell, sizeof(currentConfig.mqtt.topics.bell), normalized.c_str());
    return true;
  }
  if (key == "topic.unknown") {
    String normalized = normalizeTopicSuffix(value, currentConfig.network.hostName);
    safeCopy(currentConfig.mqtt.topics.personUnknown, sizeof(currentConfig.mqtt.topics.personUnknown), normalized.c_str());
    return true;
  }
  if (key == "topic.known") {
    String normalized = normalizeTopicSuffix(value, currentConfig.network.hostName);
    safeCopy(currentConfig.mqtt.topics.personKnown, sizeof(currentConfig.mqtt.topics.personKnown), normalized.c_str());
    return true;
  }
  if (key == "topic.sub_rtsp") {
    String normalized = normalizeTopicSuffix(value, currentConfig.network.hostName);
    safeCopy(currentConfig.mqtt.topics.subPlayRtsp, sizeof(currentConfig.mqtt.topics.subPlayRtsp), normalized.c_str());
    return true;
  }
  if (key == "topic.pub_rtsp_start") {
    String normalized = normalizeTopicSuffix(value, currentConfig.network.hostName);
    safeCopy(currentConfig.mqtt.topics.pubPlayRtspStart, sizeof(currentConfig.mqtt.topics.pubPlayRtspStart), normalized.c_str());
    return true;
  }
  if (key == "topic.sub_rtsp_stop") {
    String normalized = normalizeTopicSuffix(value, currentConfig.network.hostName);
    safeCopy(currentConfig.mqtt.topics.subPlayRtspStop, sizeof(currentConfig.mqtt.topics.subPlayRtspStop), normalized.c_str());
    return true;
  }
  if (key == "topic.pub_rtsp_stop_ack") {
    String normalized = normalizeTopicSuffix(value, currentConfig.network.hostName);
    safeCopy(currentConfig.mqtt.topics.pubPlayRtspStopAck, sizeof(currentConfig.mqtt.topics.pubPlayRtspStopAck), normalized.c_str());
    return true;
  }
  if (key == "topic.sub_bell_ack") {
    String normalized = normalizeTopicSuffix(value, currentConfig.network.hostName);
    safeCopy(currentConfig.mqtt.topics.subDoorbellAck, sizeof(currentConfig.mqtt.topics.subDoorbellAck), normalized.c_str());
    return true;
  }
  if (key == "topic.will") {
    String normalized = normalizeTopicSuffix(value, currentConfig.network.hostName);
    safeCopy(currentConfig.mqtt.topics.willTopic, sizeof(currentConfig.mqtt.topics.willTopic), normalized.c_str());
    return true;
  }
  return false;
}

void UserConfigService::init()
{
  Serial.println("CFG: defaults start");
  setDefaultUserConfig();
  Serial.println("CFG: defaults done");

  Serial.println("CFG: loadFromFlash start");
  if (!loadFromFlash()) {
    Serial.println("CFG: loadFromFlash failed, save defaults");
    saveToFlash();
    Serial.println("CFG: save defaults done");
  } else {
    Serial.println("CFG: loadFromFlash done");
  }
}

bool UserConfigService::loadFromFlash()
{
  return readBlobFromFlash();
}

bool UserConfigService::saveToFlash()
{
  return writeBlobToFlash();
}

const UserConfig& UserConfigService::getConfig() const
{
  return currentConfig;
}

String UserConfigService::getWifiConfigAsText() const
{
  String text;
  text.reserve(220);

  text += "wifi.ssid=" + boundedString(currentConfig.network.ssid, sizeof(currentConfig.network.ssid)) + ";";
  text += "wifi.pass=" + boundedString(currentConfig.network.password, sizeof(currentConfig.network.password)) + ";";
  text += "wifi.host=" + boundedString(currentConfig.network.hostName, sizeof(currentConfig.network.hostName));

  return text;
}

String UserConfigService::getConfigAsText(const char* mqttClientOverride) const
{
  String text;
  text.reserve(900);
  String clientId = boundedString(currentConfig.mqtt.clientId, sizeof(currentConfig.mqtt.clientId));
  if (mqttClientOverride != nullptr && strlen(mqttClientOverride) > 0) {
    clientId = String(mqttClientOverride);
  }

  text += "wifi.ssid=" + boundedString(currentConfig.network.ssid, sizeof(currentConfig.network.ssid)) + ";";
  text += "wifi.pass=" + boundedString(currentConfig.network.password, sizeof(currentConfig.network.password)) + ";";
  text += "wifi.host=" + boundedString(currentConfig.network.hostName, sizeof(currentConfig.network.hostName)) + ";";
  text += "mqtt.server=" + boundedString(currentConfig.mqtt.server, sizeof(currentConfig.mqtt.server)) + ";";
  text += "mqtt.port=" + String(currentConfig.mqtt.port) + ";";
  text += "mqtt.client=" + clientId + ";";
  text += "mqtt.willmsg=" + boundedString(currentConfig.mqtt.willMessage, sizeof(currentConfig.mqtt.willMessage)) + ";";
  text += "mqtt.initmsg=" + boundedString(currentConfig.mqtt.initWillMessage, sizeof(currentConfig.mqtt.initWillMessage)) + ";";
  text += "topic.bell=" + boundedString(currentConfig.mqtt.topics.bell, sizeof(currentConfig.mqtt.topics.bell)) + ";";
  text += "topic.unknown=" + boundedString(currentConfig.mqtt.topics.personUnknown, sizeof(currentConfig.mqtt.topics.personUnknown)) + ";";
  text += "topic.known=" + boundedString(currentConfig.mqtt.topics.personKnown, sizeof(currentConfig.mqtt.topics.personKnown)) + ";";
  text += "topic.sub_rtsp=" + boundedString(currentConfig.mqtt.topics.subPlayRtsp, sizeof(currentConfig.mqtt.topics.subPlayRtsp)) + ";";
  text += "topic.pub_rtsp_start=" + boundedString(currentConfig.mqtt.topics.pubPlayRtspStart, sizeof(currentConfig.mqtt.topics.pubPlayRtspStart)) + ";";
  text += "topic.sub_rtsp_stop=" + boundedString(currentConfig.mqtt.topics.subPlayRtspStop, sizeof(currentConfig.mqtt.topics.subPlayRtspStop)) + ";";
  text += "topic.pub_rtsp_stop_ack=" + boundedString(currentConfig.mqtt.topics.pubPlayRtspStopAck, sizeof(currentConfig.mqtt.topics.pubPlayRtspStopAck)) + ";";
  text += "topic.sub_bell_ack=" + boundedString(currentConfig.mqtt.topics.subDoorbellAck, sizeof(currentConfig.mqtt.topics.subDoorbellAck)) + ";";
  text += "topic.will=" + boundedString(currentConfig.mqtt.topics.willTopic, sizeof(currentConfig.mqtt.topics.willTopic));

  return text;
}

bool UserConfigService::updateFromKvText(const String& keyValueText)
{
  String source = keyValueText;
  int start = 0;
  bool hasUpdates = false;

  while (start < source.length()) {
    int end = source.indexOf(';', start);
    if (end < 0) {
      end = source.length();
    }

    String token = source.substring(start, end);
    token.trim();
    if (token.length() > 0) {
      int separator = token.indexOf('=');
      if (separator <= 0 || separator >= (token.length() - 1)) {
        return false;
      }

      String key = token.substring(0, separator);
      String value = token.substring(separator + 1);
      key.trim();
      value.trim();

      if (!setKeyValue(key, value)) {
        return false;
      }
      hasUpdates = true;
    }

    start = end + 1;
  }

  return hasUpdates;
}

bool UserConfigService::processConsoleCommand(const String& input, String& response)
{
  if (input == "CFGREAD") {
    response = getConfigAsText();
    return true;
  }

  if (input.startsWith("CFGWRITE=")) {
    String payload = input.substring(9);
    if (!updateFromKvText(payload)) {
      response = "CFGWRITE:NOK";
      return true;
    }

    if (!saveToFlash()) {
      response = "CFGWRITE:NOK";
      return true;
    }

    response = "CFGWRITE:OK";
    return true;
  }

  return false;
}
