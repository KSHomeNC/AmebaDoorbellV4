#include <WiFi.h>
#include <WiFiUdp.h>
#include <Arduino.h>
#include "WDT.h"
#include "consoleNet.h"
#include "userConfig.h"

char rxBuff[256];

#if CONSOLE_NET_ENABLE_TCP
WiFiServer* TcpServer = nullptr;
WiFiClient TcpClient;
#endif

#if CONSOLE_NET_ENABLE_UDP
WiFiUDP Udp;
IPAddress remoteIp;
int remotePort;
#endif

bool lastRequestWasTcp = false;

consoleNet::consoleNet(consoleNetCallback cb)
{
  callBack = cb;
#if CONSOLE_NET_ENABLE_TCP
  if (TcpServer == nullptr) {
    TcpServer = new WiFiServer(udpPort);
    TcpServer->begin();
    Serial.print("TCP console server started on port ");
    Serial.println(udpPort);
  }
#endif
#if CONSOLE_NET_ENABLE_UDP
  Udp.begin(udpPort);
#endif
  isStarted = true;
}

consoleNet::consoleNet(consoleNetCallback cb, int uPort)
{
  callBack = cb;
  udpPort = uPort;
#if CONSOLE_NET_ENABLE_TCP
  if (TcpServer == nullptr) {
    TcpServer = new WiFiServer(udpPort);
    TcpServer->begin();
    Serial.print("TCP console server started on port ");
    Serial.println(udpPort);
  }
#endif
#if CONSOLE_NET_ENABLE_UDP
  Udp.begin(udpPort);
#endif
  isStarted = true;
}

void consoleNet::setCallback(consoleNetCallback cb)
{
  callBack = cb;
#if CONSOLE_NET_ENABLE_TCP
  if (TcpServer == nullptr) {
    TcpServer = new WiFiServer(udpPort);
    TcpServer->begin();
    Serial.print("TCP console server started on port ");
    Serial.println(udpPort);
  }
#endif
#if CONSOLE_NET_ENABLE_UDP
  Udp.begin(udpPort);
#endif
  isStarted = true;
}

void consoleNet::processConsoleInput(const String& rawInputInput)
{
  String rawInput = rawInputInput;
  rawInput.trim();
  String rawUpper = rawInput;
  rawUpper.toUpperCase();

  Serial.print("Console raw input: [");
  Serial.print(rawInput);
  Serial.println("]");

  int separatorIndex = rawInput.indexOf('=');
  if (separatorIndex < 0) {
    separatorIndex = rawInput.indexOf(' ');
  }

  String command;
  String inputParam;
  if (separatorIndex >= 0) {
    command = rawInput.substring(0, separatorIndex);
    inputParam = rawInput.substring(separatorIndex + 1);
  } else {
    command = rawInput;
    inputParam = "";
  }

  command.trim();
  inputParam.trim();
  command.toUpperCase();

  Serial.print("Console parsed command: [");
  Serial.print(command);
  Serial.println("]");

  if (command == "CFGREADWIFI" || rawUpper == "CFGREADWIFI") {
    String response = UserConfigService::instance().getWifiConfigAsText();
    if (response.length() == 0) {
      response = "CFGREADWIFI:NOK";
    }
    sendResponse((char*)response.c_str(), response.length());
  }
  else if (command == "CFGREAD" || command == "CFREAD" || rawUpper == "CFGREAD" || rawUpper == "CFREAD") {
    String response = UserConfigService::instance().getConfigAsText();
    if (response.length() == 0) {
      response = "CFGREAD:NOK";
    }
    sendResponse((char*)response.c_str(), response.length());
  }
  else if (command == "CFGWRITE" || command == "CFWRITE" || rawUpper.startsWith("CFGWRITE=") || rawUpper.startsWith("CFWRITE=")) {
    String cfgInput = "CFGWRITE=" + inputParam;
    String configResponse;
    if (UserConfigService::instance().processConsoleCommand(cfgInput, configResponse)) {
      if (configResponse == "CFGWRITE:OK") {
        configResponse = "CFGWRITE:PERSISTED";
      }
      sendResponse((char*)configResponse.c_str(), configResponse.length());
      if (callBack) {
        callBack("CFGWRITE");
      }
    } else {
      sendResponse((char*)"CFGWRITE:NOK", 12);
    }
  }
  else {
    if (callBack) {
      if (inputParam.length() > 0) {
        callBack(command + "=" + inputParam);
      } else {
        callBack(command);
      }
    } else {
      sendResponse((char*)"CMD:NOK", 7);
    }
  }

  Serial.println("Contents:");
  Serial.println(rawInput);
}

void consoleNet::consoleNetHandler(void)
{
  if (!isStarted) {
    return;
  }

#if CONSOLE_NET_ENABLE_TCP
  WiFiClient client = (TcpServer != nullptr) ? TcpServer->available() : WiFiClient();
  if (client && client.connected()) {
    Serial.println("[TCP] client accepted");
    while (client.connected()) {
      memset(rxBuff, 0, sizeof(rxBuff));
      int n = client.read((uint8_t*)rxBuff, sizeof(rxBuff) - 1);
      if (n > 0) {
        rxBuff[n] = '\0';
        Serial.print("[TCP] bytes read: ");
        Serial.println(n);
        TcpClient = client;
        lastRequestWasTcp = true;
        processConsoleInput(String(rxBuff));
        break;
      }
      delay(2);
    }
    client.stop();
    TcpClient = WiFiClient();
    Serial.println("[TCP] client closed");
  }
#endif

#if CONSOLE_NET_ENABLE_UDP
  int packetSize = Udp.parsePacket();
  if (packetSize) {
    remoteIp = Udp.remoteIP();
    remotePort = Udp.remotePort();
    int len = Udp.read(rxBuff, sizeof(rxBuff) - 1);
    if (len > 0) {
      rxBuff[len] = '\0';
      lastRequestWasTcp = false;
      processConsoleInput(String(rxBuff));
    }
  }
#endif
}

void consoleNet::consoleNetLoop()
{
  consoleNetHandler();
}

int consoleNet::sendResponse(char* res, int len)
{
  if (!isStarted || len <= 0) {
    return -1;
  }

#if CONSOLE_NET_ENABLE_TCP
  if (lastRequestWasTcp && TcpClient && TcpClient.connected()) {
    size_t written = TcpClient.write((const uint8_t*)res, len);
    Serial.print("[TCP] RESP bytes written: ");
    Serial.println((int)written);
    return ((int)written == len) ? 0 : -1;
  }
#endif

#if CONSOLE_NET_ENABLE_UDP
  Udp.beginPacket(remoteIp, remotePort);
  int written = Udp.write((const uint8_t*)res, len);
  int endStatus = Udp.endPacket();
  if (written == len && endStatus == 1) {
    return 0;
  }
#endif

  return -1;
}
