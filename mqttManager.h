#ifndef __MQTT_MANAGER__
#define __MQTT_MANAGER__

#include <Arduino.h>
#include <WiFi.h>
#include <PubSubClient.h>
#include <semphr.h>
#include "userConfig.h"

#ifndef MQTT_PUBSUB_LOGS_ENABLE
#define MQTT_PUBSUB_LOGS_ENABLE 0
#endif

typedef enum{
  PUB_TOPIC_BELL,
}PUB_TOPIC_TYPE;

class MQTTManager {
  private:
    WiFiClient espClient;
    PubSubClient client;
    bool pubMsgStatus = false;
    UserConfig runtimeConfig;
    char derivedClientId[20] = {0};
    bool hasDerivedClientId = false;
    bool rtspSessionActive = false;
    SemaphoreHandle_t clientMutex = nullptr;

    unsigned long lastHeartbeatTime = 0;
    const unsigned long heartbeatInterval = 10000; // 10 seconds in milliseconds


    void handleDoorbellAck(const char* message);
    void handleStartMessage(const char* message);
    void handleRTSPStop(const char* message);
    void sendHeartbeat();
    void updateClientIdFromMac();
    void buildPrefixedTopic(char* destination, size_t destinationSize, const char* hostName, const char* topicName);
    void applyHostPrefixToAllTopics();
    bool lockClient(uint32_t timeoutMs = 2000);
    void unlockClient();
  public:
    MQTTManager() : client(espClient) {}

    void begin(const UserConfig& config);

    void setConfig(const UserConfig& config);

    bool reconnect();

    void disconnect();

    const char* getEffectiveClientId() const;

    bool publishMessage(PUB_TOPIC_TYPE topic, const char* message, uint8_t qos);
    
    bool isMessagePblished();
    
    void mqttCB(char* topic, byte* payload, unsigned int length);
    
    void loop();
};

#endif //__MQTT_MANAGER__