#include "mqttManager.h"
#include <stdio.h>
#include <string.h>

extern void cameraReStart();
extern void cameraReleaseFromCaller();
extern void triggeredWD( unsigned long time_ms);
extern String getRstpLink();
MQTTManager *mqttMgr;
void mqttCallback(char* topic, byte* payload, unsigned int length);
static char activeClientId[64] = {0};

static void logMqttTopics(const UserConfig& config)
{
  Serial.println("MQTT Topic Map:");

  Serial.print("  PUB bell           : ");
  Serial.println(config.mqtt.topics.pubBell);
  Serial.print("  PUB rtspStart      : ");
  Serial.println(config.mqtt.topics.pubPlayRtspStart);
  Serial.print("  PUB rtspStopAck    : ");
  Serial.println(config.mqtt.topics.pubPlayRtspStopAck);
  Serial.print("  PUB will/status    : ");
  Serial.println(config.mqtt.topics.willTopic);

  Serial.print("  SUB rtspStartCmd   : ");
  Serial.println(config.mqtt.topics.subPlayRtsp);
  Serial.print("  SUB rtspStopCmd    : ");
  Serial.println(config.mqtt.topics.subPlayRtspStop);
  Serial.print("  SUB doorbellAck    : ");
  Serial.println(config.mqtt.topics.subDoorbellAck);
}

void mqttCallback(char* topic, byte* payload, unsigned int length)
{
   mqttMgr->mqttCB(topic, payload, length); 
}

bool MQTTManager::lockClient(uint32_t timeoutMs) {
  if (clientMutex == nullptr) {
    return true;
  }
  TickType_t ticks = (timeoutMs == 0) ? portMAX_DELAY : pdMS_TO_TICKS(timeoutMs);
  return xSemaphoreTakeRecursive(clientMutex, ticks) == pdTRUE;
}

void MQTTManager::unlockClient() {
  if (clientMutex != nullptr) {
    xSemaphoreGiveRecursive(clientMutex);
  }
}

void MQTTManager :: handleStartMessage(const char* message)
{
  rtspSessionActive = true;
  char buff[96] = {0};

    String link = getRstpLink();
  link.toCharArray(buff, sizeof(buff));
#if MQTT_PUBSUB_LOGS_ENABLE
  Serial.print("Publishing RTSP Start Ack on topic: ");
  Serial.println(runtimeConfig.mqtt.topics.pubPlayRtspStart);
#endif
    if (!lockClient()) {
      Serial.println("RTSP Start Ack publish failed: mqtt lock timeout");
      return;
    }
    bool published = client.publish(runtimeConfig.mqtt.topics.pubPlayRtspStart, buff, false);
    if (!published) {
      Serial.println("RTSP Start Ack publish failed");
    } else {
      Serial.println("RTSP Start Ack publish queued");
    }

    unsigned long flushStart = millis();
    while (millis() - flushStart < 300) {
      client.loop();
      delay(10);
    }
    unlockClient();

    cameraReStart();

  
}
void MQTTManager :: handleRTSPStop(const char* message)
{
    if (!rtspSessionActive) {
      Serial.println("Ignoring RTSP stop: no active RTSP session.");
      return;
    }

    rtspSessionActive = false;
    cameraReleaseFromCaller();
    Serial.print("Vedio Streming Stop: ");    
#if MQTT_PUBSUB_LOGS_ENABLE
  Serial.print("Publishing RTSP stop ACK on topic: ");
  Serial.println(runtimeConfig.mqtt.topics.pubPlayRtspStopAck);
#endif
  if (lockClient()) {
    client.publish(runtimeConfig.mqtt.topics.pubPlayRtspStopAck, "Stoped", false);
    unlockClient();
  } else {
    Serial.println("RTSP stop ACK publish skipped: mqtt lock timeout");
  }
    triggeredWD(5000); // 1 Sec give sometime to delivered the message before reboot.
   
}
void MQTTManager :: handleDoorbellAck(const char* message)
{
    Serial.print("Doorbell ACK received: ");
    Serial.println(message);
    pubMsgStatus = true;
   
}
bool MQTTManager :: isMessagePblished()
{
  return pubMsgStatus;
}
void MQTTManager :: mqttCB(char* topic, byte* payload, unsigned int length)
{
#if MQTT_PUBSUB_LOGS_ENABLE
  Serial.print("Message arrived [");
  Serial.print(topic);
  Serial.print("] ");
#endif

  char msg[128] = {0};
  for (unsigned int i = 0; i < length && i < sizeof(msg)-1; i++) {
    msg[i] = (char)payload[i];
#if MQTT_PUBSUB_LOGS_ENABLE
    Serial.print(msg[i]);
#endif
  }
#if MQTT_PUBSUB_LOGS_ENABLE
  Serial.println();
#endif

  // -------- TOPIC ROUTING --------
  if (strcmp(topic, runtimeConfig.mqtt.topics.subPlayRtsp) == 0)
  {
    handleStartMessage(msg);
  }
  else if (strcmp(topic, runtimeConfig.mqtt.topics.subDoorbellAck) == 0)
  {
    handleDoorbellAck(msg);
  }
  else if(strcmp(topic, runtimeConfig.mqtt.topics.subPlayRtspStop)==0){
    handleRTSPStop(msg);
  }
  else
  {
    Serial.println("Unknown topic received.");
  }
 }
 
void MQTTManager::setConfig(const UserConfig& config) {
  runtimeConfig = config;
  applyHostPrefixToAllTopics();
}

void MQTTManager::buildPrefixedTopic(char* destination, size_t destinationSize, const char* hostName, const char* topicName) {
  if (destinationSize == 0) {
    return;
  }

  const char* host = hostName;
  if (host == nullptr || host[0] == '\0') {
    host = "doorbell";
  }

  char hostClean[32] = {0};
  strncpy(hostClean, host, sizeof(hostClean) - 1);
  while (hostClean[0] == '/') {
    memmove(hostClean, hostClean + 1, strlen(hostClean));
  }
  size_t hostLen = strlen(hostClean);
  while (hostLen > 0 && hostClean[hostLen - 1] == '/') {
    hostClean[hostLen - 1] = '\0';
    hostLen--;
  }
  if (hostLen == 0) {
    strncpy(hostClean, "doorbell", sizeof(hostClean) - 1);
  }

  char topicClean[64] = {0};
  if (topicName != nullptr) {
    strncpy(topicClean, topicName, sizeof(topicClean) - 1);
  }
  while (topicClean[0] == '/') {
    memmove(topicClean, topicClean + 1, strlen(topicClean));
  }

  char hostPrefix[40] = {0};
  snprintf(hostPrefix, sizeof(hostPrefix), "%s/", hostClean);
  size_t hostPrefixLen = strlen(hostPrefix);
  if (strncmp(topicClean, hostPrefix, hostPrefixLen) == 0) {
    memmove(topicClean, topicClean + hostPrefixLen, strlen(topicClean + hostPrefixLen) + 1);
  } else if (strcmp(topicClean, hostClean) == 0) {
    topicClean[0] = '\0';
  }

  if (topicClean[0] == '\0') {
    snprintf(destination, destinationSize, "/%s", hostClean);
  } else {
    snprintf(destination, destinationSize, "/%s/%s", hostClean, topicClean);
  }
}

void MQTTManager::applyHostPrefixToAllTopics() {
  const char* hostName = runtimeConfig.network.hostName;

  buildPrefixedTopic(runtimeConfig.mqtt.topics.pubBell, sizeof(runtimeConfig.mqtt.topics.pubBell), hostName, runtimeConfig.mqtt.topics.pubBell);
  buildPrefixedTopic(runtimeConfig.mqtt.topics.subPlayRtsp, sizeof(runtimeConfig.mqtt.topics.subPlayRtsp), hostName, runtimeConfig.mqtt.topics.subPlayRtsp);
  buildPrefixedTopic(runtimeConfig.mqtt.topics.pubPlayRtspStart, sizeof(runtimeConfig.mqtt.topics.pubPlayRtspStart), hostName, runtimeConfig.mqtt.topics.pubPlayRtspStart);
  buildPrefixedTopic(runtimeConfig.mqtt.topics.subPlayRtspStop, sizeof(runtimeConfig.mqtt.topics.subPlayRtspStop), hostName, runtimeConfig.mqtt.topics.subPlayRtspStop);
  buildPrefixedTopic(runtimeConfig.mqtt.topics.pubPlayRtspStopAck, sizeof(runtimeConfig.mqtt.topics.pubPlayRtspStopAck), hostName, runtimeConfig.mqtt.topics.pubPlayRtspStopAck);
  buildPrefixedTopic(runtimeConfig.mqtt.topics.subDoorbellAck, sizeof(runtimeConfig.mqtt.topics.subDoorbellAck), hostName, runtimeConfig.mqtt.topics.subDoorbellAck);
  buildPrefixedTopic(runtimeConfig.mqtt.topics.willTopic, sizeof(runtimeConfig.mqtt.topics.willTopic), hostName, runtimeConfig.mqtt.topics.willTopic);
}

void MQTTManager::updateClientIdFromMac() {
  uint8_t mac[6] = {0};
  WiFi.macAddress(mac);

  bool hasMacValue = false;
  for (int index = 0; index < 6; index++) {
    if (mac[index] != 0) {
      hasMacValue = true;
      break;
    }
  }

  if (!hasMacValue) {
    hasDerivedClientId = false;
    memset(derivedClientId, 0, sizeof(derivedClientId));
    return;
  }

  snprintf(derivedClientId, sizeof(derivedClientId), "doorbell_%02X%02X", mac[4], mac[5]);
  hasDerivedClientId = true;
  Serial.print("MQTT Client ID: ");
  Serial.println(derivedClientId);
}

void MQTTManager::begin(const UserConfig& config) {
  setConfig(config);
  updateClientIdFromMac();
  mqttMgr = this;
  if (clientMutex == nullptr) {
    clientMutex = xSemaphoreCreateRecursiveMutex();
  }
  espClient.setNonBlockingMode();
  client.setServer(runtimeConfig.mqtt.server, runtimeConfig.mqtt.port);
  client.setSocketTimeout(10); // 10 sec
  client.setKeepAlive(30);    // 30 sec
  client.setCallback(mqttCallback);
  client.setPublishQos(1);
  Serial.print("mqtt QoS level");
  Serial.println(client.setPublishQos(1));
  //reconnect();
}


bool MQTTManager::reconnect() {
  if (!lockClient()) {
    Serial.println("MQTT reconnect skipped: mqtt lock timeout");
    return false;
  }
  // Try ONLY ONCE per call to this function
  Serial.print("Attempting MQTT connection...");

  const char* mqttClientId = runtimeConfig.mqtt.clientId;
  if ((mqttClientId == nullptr || mqttClientId[0] == '\0') && hasDerivedClientId) {
    mqttClientId = derivedClientId;
  }
  strncpy(activeClientId, mqttClientId, sizeof(activeClientId) - 1);
  activeClientId[sizeof(activeClientId) - 1] = '\0';
  
  // Attempt to connect (this will block for 'SocketTimeout' if broker is down)
  if (client.connect(mqttClientId, runtimeConfig.mqtt.topics.willTopic, 1, false, runtimeConfig.mqtt.willMessage)) {
    Serial.println("connected");

    logMqttTopics(runtimeConfig);

    client.subscribe(runtimeConfig.mqtt.topics.subPlayRtsp);
    client.subscribe(runtimeConfig.mqtt.topics.subPlayRtspStop);
    client.subscribe(runtimeConfig.mqtt.topics.subDoorbellAck);
    client.publish(runtimeConfig.mqtt.topics.willTopic, runtimeConfig.mqtt.initWillMessage, false);
    unlockClient();
    return true;
  } 
  
  Serial.print("failed, rc=");
  Serial.println(client.state());
  unlockClient();
  return false;
}

const char* MQTTManager::getEffectiveClientId() const {
  if (activeClientId[0] != '\0') {
    return activeClientId;
  }
  if (runtimeConfig.mqtt.clientId[0] != '\0') {
    return runtimeConfig.mqtt.clientId;
  }
  if (hasDerivedClientId) {
    return derivedClientId;
  }
  return runtimeConfig.mqtt.clientId;
}

bool MQTTManager::publishMessage(PUB_TOPIC_TYPE topic, const char* message, uint8_t qos) {
  pubMsgStatus = false;
  if (!lockClient()) {
    Serial.println("Failed to publish message: mqtt lock timeout");
    return false;
  }
  if (!client.connected()) {
    unlockClient();
    if (!reconnect()) {
      Serial.println("Failed to publish message: MQTT not connected");
      return false;
    }
    if (!lockClient()) {
      Serial.println("Failed to publish message: mqtt lock timeout");
      return false;
    }
  }
  Serial.print("mqtt QoS level");
  Serial.println(client.setPublishQos(qos));
  const char* pubTopic = runtimeConfig.mqtt.topics.pubBell;

#if MQTT_PUBSUB_LOGS_ENABLE
  Serial.print("Publishing message on topic: ");
  Serial.println(pubTopic);
#endif

  if (!client.publish(pubTopic, message,false)) {
    Serial.println("Failed to publish message: Publish error");
    Serial.print("publish state=");
    Serial.print(client.state());
    Serial.print(", connected=");
    Serial.println(client.connected() ? "true" : "false");
    unlockClient();
    return false;
  }

  client.loop();
  unlockClient();

  return true;
}

void MQTTManager::sendHeartbeat() {
    if (client.connected()) {
#if MQTT_PUBSUB_LOGS_ENABLE
        Serial.println("Sending heartbeat to prevent disconnect...");
  Serial.print("Publishing heartbeat on topic: ");
  Serial.println(runtimeConfig.mqtt.topics.willTopic);
#endif
    client.publish(runtimeConfig.mqtt.topics.willTopic, "alive");
    }
}


void MQTTManager::disconnect(){
  if (lockClient()) {
    client.disconnect();
    unlockClient();
  }
}

void MQTTManager::loop() {
  if (lockClient()) {
    if (client.connected()) {
      client.loop();

      // Heartbeat logic
      unsigned long currentTime = millis();
      if (currentTime - lastHeartbeatTime >= heartbeatInterval) {
          lastHeartbeatTime = currentTime;
          sendHeartbeat();
      }
      unlockClient();
      return;
    }
    unlockClient();
  }

  // Only attempt reconnect every 5 seconds to prevent task starvation
  static unsigned long lastRetry = 0;
  if (millis() - lastRetry > 5000) {
      lastRetry = millis();
      reconnect();
  }
}
