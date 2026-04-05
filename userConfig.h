#ifndef __USER_CONFIG_H__
#define __USER_CONFIG_H__

#include <Arduino.h>

#define USER_CONFIG_MAGIC 0xA4DB2026UL
#define USER_CONFIG_VERSION 3

// AMB82 common flash map (16MB default):
// - USER_DATA_BASE ............... 0xF00000
// - Reserved system/user-data .... 0xF00000 ~ 0xF0DFFF
// - Free user-data sectors ....... 0xF0E000 ~ 0xF0FFFF
// - TUNING_IQ_FW starts .......... 0xF10000
// Keep config in 0xF0E000 (4KB) to avoid overlap with FW/FS regions.

#ifndef USER_CONFIG_FLASH_BASE
#define USER_CONFIG_FLASH_BASE 0xF0E000
#endif

#ifndef USER_CONFIG_FLASH_REGION_SIZE
#define USER_CONFIG_FLASH_REGION_SIZE 0x1000
#endif

#ifndef USER_CONFIG_FLASH_OFFSET
#define USER_CONFIG_FLASH_OFFSET 0
#endif

// Previous location used by older builds (in NOR FS area).
// Kept for one-time migration read only.
#ifndef USER_CONFIG_LEGACY_FLASH_BASE
#define USER_CONFIG_LEGACY_FLASH_BASE 0xFDF000
#endif

struct NetworkUserConfig {
  char ssid[32];
  char password[64];
  char hostName[32];
};

struct MqttTopicUserConfig {
  char pubBell[64];
  char subPlayRtsp[64];
  char pubPlayRtspStart[64];
  char subPlayRtspStop[64];
  char pubPlayRtspStopAck[64];
  char subDoorbellAck[64];
  char willTopic[64];
};

struct MqttUserConfig {
  char server[64];
  uint16_t port;
  char clientId[64];
  char willMessage[32];
  char initWillMessage[32];
  MqttTopicUserConfig topics;
};

struct UserConfig {
  uint16_t version;
  NetworkUserConfig network;
  MqttUserConfig mqtt;
};

class UserConfigService {
  public:
    static UserConfigService& instance();

    void init();
    bool loadFromFlash();
    bool saveToFlash();
    const UserConfig& getConfig() const;
    String getWifiConfigAsText() const;
    String getConfigAsText(const char* mqttClientOverride = nullptr) const;
    bool updateFromKvText(const String& keyValueText);
    bool processConsoleCommand(const String& input, String& response);

  private:
    UserConfig currentConfig;

    UserConfigService();

    bool readBlobFromFlash();
    bool writeBlobToFlash();
    void safeCopy(char* dst, size_t dstSize, const char* src);
    uint32_t calculateChecksum(const uint8_t* data, size_t len) const;
    void setDefaultUserConfig();
    bool setKeyValue(const String& key, const String& value);
};

#endif // __USER_CONFIG_H__
