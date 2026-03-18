
#include <WiFi.h>
#include <WiFiUdp.h>
#include <Arduino.h>
#include "WDT.h"
#include "consoleNet.h"
#include "userConfig.h"

char rxBuff[1200];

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
        // Binary-safe FWRITE handler
        if (n > 7 && strncmp(rxBuff, "FWRITE=", 7) == 0) {
          // Find the first and second '|' in ASCII header
          int sep1 = -1, sep2 = -1;
          for (int i = 7; i < n; ++i) {
            if (rxBuff[i] == '|') {
              if (sep1 < 0) sep1 = i;
              else { sep2 = i; break; }
            }
          }
          if (sep1 > 0 && sep2 > sep1) {
            // Parse chunk_id and dataLen
            String chunkIdStr = String(rxBuff + 7).substring(0, sep1 - 7);
            String dataLenStr = String(rxBuff + sep1 + 1).substring(0, sep2 - sep1 - 1);
            int chunk_id = chunkIdStr.toInt();
            int dataLen = dataLenStr.toInt();
            int dataStart = sep2 + 1;
            if (dataLen > 0 && (dataStart + dataLen) <= n) {
              // Call the firmware handler directly (simulate input string)
              String fakeInput = String("FWRITE=") + chunkIdStr + "|" + dataLenStr + "|";
              // Copy binary data to global buffer if needed
              extern char fileReadChunkBuf[];
              memcpy(fileReadChunkBuf, rxBuff + dataStart, dataLen);
              // Call the handler (simulate as if input string was parsed)
              if (callBack) {
                callBack(fakeInput); // The handler will use fileReadChunkBuf for binary data
              }
              break;
            } else {
              sendResponse((char*)"NOK4", 4);
              break;
            }
          } else {
            sendResponse((char*)"NOK1", 4);
            break;
          }
        } else {
          // Non-binary commands: treat as text
          processConsoleInput(String(rxBuff));
        }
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

// Receives binary data from the client (TCP/UDP), up to len bytes, with a timeout
int consoleNet::receiveResponse(uint8_t* buf, int len, unsigned long timeoutMs) {
  if (!isStarted || len <= 0) {
    return -1;
  }
  int received = 0;
  unsigned long start = millis();
#if CONSOLE_NET_ENABLE_TCP
  if (lastRequestWasTcp && TcpClient && TcpClient.connected()) {
    while (received < len && (millis() - start) < timeoutMs) {
      int n = TcpClient.read(buf + received, len - received);
      if (n > 0) {
        received += n;
      } else {
        delay(2);
      }
    }
    return received;
  }
#endif
#if CONSOLE_NET_ENABLE_UDP
  // Not implemented for UDP (not used for file upload)
#endif
  return -1;
}