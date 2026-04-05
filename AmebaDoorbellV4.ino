/*
 Example guide:
 https://ameba-doc-arduino-sdk.readthedocs-hosted.com/en/latest/ameba_pro2/amb82-mini/Example_Guides/Multimedia/RTSP%20Streaming.html
*/

#include "WiFi.h"
#include "StreamIO.h"
#include "VideoStream.h"
#include "AudioStream.h"
#include "AudioEncoder.h"
#include "RTSP.h"
#include "WDT.h"
#include "OTA.h"

extern const char *g_otaState;
extern const char *OtaState[];

#define AON_WDT_Enable (0)
#if AON_WDT_Enable == 0
#define RUN_CALLBACK_IF_WATCHDOG_BARKS (0)
#endif


#include "ledManager.h"
#include "buttonManager.h"
#include "mqttManager.h"
#include "setDateNTime.h"
#include "fileManager.h"
#include "consoleNet.h"
#include "userConfig.h"
consoleNet consolenet;
LEDManager ledManager;
ButtonManager buttonManager(BUTTON_PIN);
MQTTManager mqttManager;

String FW_VERSION = "4.1.002";
WDT wdt(AON_WDT_Enable);
#define CHANNEL 0
// Default preset configurations for each video channel:
// Channel 0 : 1920 x 1080 30FPS H264
// Channel 1 : 1280 x 720  30FPS H264
// Channel 2 : 1280 x 720  30FPS MJPEG

// Default audio preset configurations:
// 0 :  8kHz Mono Analog Mic
// 1 : 16kHz Mono Analog Mic
// 2 :  8kHz Mono Digital PDM Mic
// 3 : 16kHz Mono Digital PDM Mic
#define CHANNELJPEG 1    // Channel for taking snapshots
VideoSetting configV(CHANNEL);
VideoSetting configJPEG(VIDEO_FHD, CAM_FPS, VIDEO_JPEG, 1);
AudioSetting configA(0);
Audio audio;
AAC aac;
RTSP rtsp;
StreamIO audioStreamer(1, 1);    // 1 Input Audio -> 1 Output AAC
StreamIO avMixStreamer(2, 1);    // 2 Input Video + Audio -> 1 Output RTSP
kshomeDnT datenTime;
String rstpLink ="";
int status = WL_IDLE_STATUS;
String getRstpLink();
bool skipWdtRefresh =false;

bool isVideoStarted = false;
unsigned long startTimeV =0;
unsigned long endTimeV=60000; // default 1 minutes

unsigned long buttonPressTime = 0; // Tracks the time when the button was pressed
bool isButtonPressed = false;      // Tracks if the button press is being handled
const int ledPatternOffTime = 10000; // 10 seconds
bool isWiFiAvailable = true;
unsigned long wifiDisconnectTime = 0;
unsigned long wifiDisconnectTimeOut_ms = 10000;// 10 sec
#define RINGFAILED "ringFail.txt"
bool isCameraStarted = false;
volatile bool isCameraStartInProgress = false;

bool createTasks();
void ledManagerTask(void *param);
void mqttManagerTask(void *param);
void consoleManagerTask(void *param);
void fwUpdateTask(void *param);
void buttonMangerTask(void *param);
void configManagerTask(void *param);
void idleTask(void *param);
void softAPProvisionTask(void *param);
void monitorProvisionTriggerButton();
void enterSoftAPProvisionMode();
void exitSoftAPProvisionMode();
bool connectWithProvisionedWiFi(unsigned long timeoutMs);
void cameraReleaseFromCaller();

void consoleCommandHandler(String input);
void setUpgradeLedBlinkingRed();
void setUpgradeLedSolidRed();
bool parseOatCommand(const String& triggerCommand, String& serverIp, int& serverPort);

TaskHandle_t ledManagerTaskHandle = NULL;
TaskHandle_t mqttManagerTaskHandle = NULL;
TaskHandle_t consoleManagerTaskHandle = NULL;
TaskHandle_t fwUpdateTaskHandle = NULL;
TaskHandle_t buttonManagerTaskHandle = NULL;
TaskHandle_t configManagerTaskHandle = NULL;
TaskHandle_t idleTaskHandle = NULL;
TaskHandle_t softAPProvisionTaskHandle = NULL;

volatile bool softApProvisionRequested = false;
volatile bool softApProvisionActive = false;
unsigned long provisionButtonHighStartMs = 0;
const unsigned long provisionButtonHoldMs = 5000;

volatile bool fwUpgradeRequested = false;
volatile bool fwUpgradeActive = false;
String fwUpgradeTriggerCommand = "";

OTA ota;
char oatServerBuffer[64] = "192.168.3.14";
int oatServerPort = 3000;

#define isTimeOut(st,to)  (((millis()-st)>to)?true:false)
void triggeredWD( unsigned long time_ms);


void wdtStart( unsigned long time_ms){
     // setup 5s watchdog
    wdt.init(time_ms);

#if AON_WDT_Enable
    // when WDT always on IRQ is not supported
#else
#if RUN_CALLBACK_IF_WATCHDOG_BARKS
    wdt.init_irq((wdt_irq_handler)my_watchdog_irq_handler, 0);
#else
    // system would restart in default when watchdog barks
#endif
#endif

    // enable watchdog timer
    wdt.start();
}

void triggeredWD( unsigned long time_ms){
    wdtStart(time_ms);
    skipWdtRefresh = true;   
}

void system_recover(){
    while(1); // let watchdog take the action on timer expiration.
}

void cameraReStart() {
  bool shouldStart = false;
  taskENTER_CRITICAL();
  if (!isCameraStarted && !isCameraStartInProgress) {
    isCameraStartInProgress = true;
    shouldStart = true;
  }
  taskEXIT_CRITICAL();

  if (!shouldStart) {
    Serial.println("cameraReStart ignored: already started or start in progress");
    return;
  }

  int cnt = 0;
  bool startedSuccessfully = false;

  // 1) Configure video, then init video module
  Camera.configVideoChannel(CHANNEL, configV);
  Camera.configVideoChannel(CHANNELJPEG, configJPEG);
  Camera.videoInit();            // or Camera.videoInit(CHANNEL);

  // 2) Audio path
  audio.configAudio(configA);
  audio.begin();
  aac.configAudio(configA);
  aac.begin();

  // 3) RTSP + StreamIO (get consumers ready before frames start)
  rtsp.configVideo(configV);
  rtsp.configAudio(configA, CODEC_AAC);

  audioStreamer.registerInput(audio);
  audioStreamer.registerOutput(aac);
  
  do{
      if(audioStreamer.begin() != 0){
          delay(100);
          cnt++;
          Serial.println("audioStreamer begin failed");
      }
      else {
          break;
      }
  }while(  cnt< 5);
  
  cnt =0;

  avMixStreamer.registerInput1(Camera.getStream(CHANNEL));
  avMixStreamer.registerInput2(aac);
  avMixStreamer.registerOutput(rtsp);

  avMixStreamer.resume();

  // Start sink first, then producer
  rtsp.begin();
  Camera.channelBegin(CHANNELJPEG);
  Camera.channelBegin(CHANNEL);

  delay(300);
  printInfo();
  startedSuccessfully = true;

  taskENTER_CRITICAL();
  isCameraStarted = startedSuccessfully;
  isCameraStartInProgress = false;
  taskEXIT_CRITICAL();

  if (!startedSuccessfully) {
    Serial.println("cameraReStart failed");
  }

}

void cameraReleaseFromCaller() {
  taskENTER_CRITICAL();
  isCameraStarted = false;
  isCameraStartInProgress = false;
  taskEXIT_CRITICAL();
}

void wifiInit()
{
  const UserConfig& config = UserConfigService::instance().getConfig();
  WiFi.setHostname(config.network.hostName);
    // attempt to connect to Wifi network:
    while (status != WL_CONNECTED) {
        Serial.print("Attempting to connect to WPA SSID: ");
    Serial.println(config.network.ssid);
        // Connect to WPA/WPA2 network:
    status = WiFi.begin(const_cast<char*>(config.network.ssid), const_cast<char*>(config.network.password));
        // wait 2 seconds for connection:
        delay(2000);
    }    
    Serial.println("");
    Serial.println("WiFi connected");
    Serial.println("IP address: ");
    Serial.println(WiFi.localIP());
}
void ntpClientBegin(){
   /* Synch RTC with NTP server*/
   //datenTime.begin();   --- problem in opening more than 1 udp port mqtt is breaking
   //datenTime.synchRTCtoNtpServer();   
   Serial.println(datenTime.getDateNTimeStr());
}
LEDinfo ledInfo;
void setup()
{
    wdtStart(20000);
    Serial.begin(115200);

    ledManager.begin();
    ledManager.setNextPatternNone(BLUE);
    ledManager.setNextPatternNone(GREEN);
    ledManager.setNextPatternNone(RED);

    Serial.println(FW_VERSION);
  
    ledInfo.defaultState=true;
    ledInfo.onDuration =1; // any values keeps ON since offDuration is 0
    ledInfo.offDuration =0;
    ledManager.setNextPatternSingle(BLUE, &ledInfo);
       
    Serial.println("BOOT: init config start");
    UserConfigService::instance().init();
    Serial.println("BOOT: init config done");

    Serial.println("BOOT: fsBegin start");
    fsBegin();
    Serial.println("BOOT: fsBegin done");

    Serial.println("BOOT: wifiInit start");
    wifiInit();
    Serial.println("BOOT: wifiInit done");

    buttonManager.begin();
    mqttManager.begin(UserConfigService::instance().getConfig());
    ntpClientBegin();
    Serial.println(" device configured and ready to use");
    wdt.stop();
    wdtStart(5000); // start watch dog for application 

    ledInfo.defaultState=false;
    ledInfo.onDuration =0; // any values keeps OFF since offDuration is 1
    ledInfo.offDuration =1;
    ledManager.setNextPatternSingle(BLUE, &ledInfo); 

    ledInfo.defaultState=true;
    ledInfo.onDuration =1000; // blinking
    ledInfo.offDuration =5000;
    ledManager.setNextPatternSingle(GREEN, &ledInfo); 
    consolenet.setCallback(consoleCommandHandler);
    pinMode(BTN_CNFG, INPUT);
    createTasks();
    if (isFileAvailable(RINGFAILED)){
      textToSpeech("ringfailed.mp3", "Please ring the bell again");
      fileRemove(RINGFAILED);
    }
}

void monitorProvisionTriggerButton() {
  if (softApProvisionActive) {
    return;
  }

  const int pinState = digitalRead(BTN_CNFG);
  if (pinState == HIGH) {
    if (provisionButtonHighStartMs == 0) {
      provisionButtonHighStartMs = millis();
    } else if (!softApProvisionRequested && (millis() - provisionButtonHighStartMs >= provisionButtonHoldMs)) {
      softApProvisionRequested = true;
      Serial.println("Provision trigger: BTN_CNFG held HIGH for 5 seconds.");
    }
  } else {
    provisionButtonHighStartMs = 0;
  }
}

void enterSoftAPProvisionMode() {
  if (softApProvisionActive) {
    return;
  }

  softApProvisionActive = true;

  if (mqttManagerTaskHandle != NULL) {
    vTaskSuspend(mqttManagerTaskHandle);
  }
  if (buttonManagerTaskHandle != NULL) {
    vTaskSuspend(buttonManagerTaskHandle);
  }
  if (configManagerTaskHandle != NULL) {
    vTaskSuspend(configManagerTaskHandle);
  }
  if (fwUpdateTaskHandle != NULL) {
    vTaskSuspend(fwUpdateTaskHandle);
  }
  if (ledManagerTaskHandle != NULL) {
    vTaskSuspend(ledManagerTaskHandle);
  }

  const UserConfig& config = UserConfigService::instance().getConfig();
  uint8_t mac[6] = {0};
  WiFi.macAddress(mac);

  char apSsid[40] = {0};
  snprintf(apSsid, sizeof(apSsid), "Ameba-%02X%02X-%.27s", mac[4], mac[5], config.network.hostName);

  char apPassword[32] = {0};
  snprintf(apPassword, sizeof(apPassword), "doorbell123");

  Serial.println("Entering SoftAP provisioning mode...");
  WiFi.disconnect();
  delay(200);
  

  int apStatus = WiFi.apbegin(apSsid, apPassword, 36);
  if (apStatus == WL_CONNECTED) {
    Serial.print("SoftAP started: ");
    Serial.println(apSsid);
    Serial.print("SoftAP pass  : ");
    Serial.println(apPassword);
    Serial.print("SoftAP IP    : ");
    Serial.println(WiFi.localIP());
    Serial.println("Use configurator over this AP to set SSID/password.");
  } else {
    Serial.println("SoftAP start failed.");
  }
}

void exitSoftAPProvisionMode() {
  if (!softApProvisionActive) {
    return;
  }

  softApProvisionActive = false;
  provisionButtonHighStartMs = 0;

  if (ledManagerTaskHandle != NULL) {
    vTaskResume(ledManagerTaskHandle);
  }
  if (fwUpdateTaskHandle != NULL) {
    vTaskResume(fwUpdateTaskHandle);
  }
  if (configManagerTaskHandle != NULL) {
    vTaskResume(configManagerTaskHandle);
  }
  if (buttonManagerTaskHandle != NULL) {
    vTaskResume(buttonManagerTaskHandle);
  }
  if (mqttManagerTaskHandle != NULL) {
    vTaskResume(mqttManagerTaskHandle);
  }
}

bool connectWithProvisionedWiFi(unsigned long timeoutMs) {
  const UserConfig& config = UserConfigService::instance().getConfig();

  if (strlen(config.network.ssid) == 0 || strlen(config.network.password) == 0) {
    Serial.println("Provision connect skipped: SSID/password is empty.");
    return false;
  }

  Serial.print("Provision connect attempt SSID: ");
  Serial.println(config.network.ssid);

  WiFi.disconnect();
  delay(200);

  int connectState = WiFi.begin(const_cast<char*>(config.network.ssid), const_cast<char*>(config.network.password));
  if (connectState != WL_CONNECTED) {
    unsigned long startAt = millis();
    while (millis() - startAt < timeoutMs) {
      if (WiFi.status() == WL_CONNECTED) {
        break;
      }
      delay(250);
    }
  }

  if (WiFi.status() != WL_CONNECTED) {
    Serial.println("Provision connect failed.");
    return false;
  }

  Serial.println("Provision connect success.");
  Serial.print("Assigned IP: ");
  Serial.println(WiFi.localIP());
  return true;
}

void softAPProvisionTask(void *param){
  (void)param;
  while(true){
    if (!softApProvisionRequested || softApProvisionActive) {
      vTaskDelay(100 / portTICK_PERIOD_MS);
      continue;
    }

    softApProvisionRequested = false;
    enterSoftAPProvisionMode();

    while (softApProvisionActive) {
      vTaskDelay(1000 / portTICK_PERIOD_MS);
    }
  }
}

void checkWiFiStatus()
{
  if (softApProvisionActive) {
    return;
  }
  bool wasWiFiAvailable = isWiFiAvailable;
  switch (WiFi.status())
  {
    case WL_CONNECT_FAILED:
    case WL_CONNECTION_LOST:
    case WL_DISCONNECTED:
        isWiFiAvailable = false;
        if (wasWiFiAvailable) {
          wifiDisconnectTime = millis();
        }
        break;
    default:
        isWiFiAvailable = true;
        break;
  }
  if (isTimeOut(wifiDisconnectTime, wifiDisconnectTimeOut_ms) && !isWiFiAvailable){
      system_recover(); //10mSec
  }
  
}
uint32_t img_addr = 0;
uint32_t img_len = 0;
void captureImageAndStore()
{
    String fName = "capture/" + String(datenTime.getFileName()) + ".jpg";    // Capture snapshot of stranger under name Stranger <No.>
    Camera.getImage(CHANNELJPEG, &img_addr, &img_len);
    fileWrite(fName,(uint8_t *)img_addr, img_len);   
    Serial.print(" picture saved of size: ") ;
    Serial.println(img_len) ;
}

void loop() {
 
   
}
char dirBuff[512];
#define FILE_RD_BUF_SIZE 10 //1024*1024 just before fixing the FREAD function for multiple send
unsigned char fileRedBuf[FILE_RD_BUF_SIZE];
#define FILE_RD_CHUNK_SIZE 1024
unsigned char fileReadChunkBuf[FILE_RD_CHUNK_SIZE];

  static String fw_file_name = "";
  static long fw_file_size = 0;
  static long fw_bytes_written = 0;
  static int fw_expected_chunk = 0;

void consoleCommandHandler(String input){
  input.trim();
  String upperInput = input;
  upperInput.toUpperCase();
  if (upperInput == "CFGREAD" || upperInput == "CFREAD") {
      String response = UserConfigService::instance().getConfigAsText();
      consolenet.sendResponse((char*)response.c_str(), response.length());
  }
  else if (upperInput == "CFGWRITE") {
      if (softApProvisionActive) {
        if (connectWithProvisionedWiFi(15000)) {
          exitSoftAPProvisionMode();
        } else {
          Serial.println("Provision mode remains active. Update credentials and retry CFGWRITE.");
        }
      }
  }
  else if (upperInput.startsWith(String("CFGWRITE="))) {
      String response;
      if (UserConfigService::instance().processConsoleCommand(input, response)) {
        if (response == "CFGWRITE:OK") {
          response = "CFGWRITE:PERSISTED";
        }
        consolenet.sendResponse((char*)response.c_str(), response.length());
      } else {
        consolenet.sendResponse("CFGWRITE:NOK", 12);
      }
  }
  else if (input.startsWith(String("REG="))) {
      String name = input.substring(4);
      Serial.println("register");
      consolenet.sendResponse("OK", 3);
      //facerecog.registerFace(name);
  } else if (input.startsWith(String("DEL="))) {
      String name = input.substring(4);
      Serial.println("Delete");
      consolenet.sendResponse("OK", 3);
      //facerecog.removeFace(name);
  }
  else if(input.startsWith(String("DIR"))){
    String path = input.substring(4);
    int len= getDirList(path, &dirBuff[0], 512);
    consolenet.sendResponse(&dirBuff[0], len);
  }
  else if (input == "OTA" || input == "OAT" || input.startsWith(String("OTA=")) || input.startsWith(String("OAT="))) {
    if (!fwUpgradeActive) {
      fwUpgradeTriggerCommand = input;
      fwUpgradeRequested = true;
      consolenet.sendResponse("OAT:STARTED", 11);
    } else {
      consolenet.sendResponse("OAT:ACTIVE", 10);
    }
  } // Firmware upgrade protocol:Start
  else if (input.startsWith(String("FWSTART="))) {
    String payload = input.substring(8);
    int sep = payload.indexOf('|');
    if (sep <= 0) {
      consolenet.sendResponse("NOK", 3);
      return;
    }
    fw_file_name = payload.substring(0, sep);
    fw_file_size = payload.substring(sep + 1).toInt();
    fw_bytes_written = 0;
    fw_expected_chunk = 0;
    // Remove any existing file
    fileRemove(fw_file_name);
    if(startFWFileTransfer(fw_file_name, fw_file_size)) {
      setUpgradeLedBlinkingRed();
      consolenet.sendResponse("OK", 2);
    } else {
      consolenet.sendResponse("NOK", 3);
    }
    return;
  } // Firmware upgrade protocol:Write chunk 
  else if(input.startsWith(String("FWRITE="))){
    String payload = input.substring(7);
    int sep1 = payload.indexOf('|');
    int sep2 = payload.indexOf('|', sep1 + 1);
    if (sep1 < 0 || sep2 < 0) {
      consolenet.sendResponse("NOK1", 4); // Malformed command
      return;
    }
    int chunk_id = payload.substring(0, sep1).toInt();
    int dataLen = payload.substring(sep1 + 1, sep2).toInt();
    if (dataLen <= 0 || dataLen > FILE_RD_CHUNK_SIZE) {
      consolenet.sendResponse("NOK2", 4); // Invalid dataLen
      return;
    }
    // Only accept the expected chunk
    if (chunk_id != fw_expected_chunk) {
      consolenet.sendResponse("NOK3", 4); // Unexpected chunk id
      return;
    }
    // At this point, fileReadChunkBuf is already filled with binary data by the TCP handler
    int written = fwFileWrite((const char*)fileReadChunkBuf, dataLen);
    Serial.print("written = ");
    Serial.println(written);
    Serial.print("expected dataLen = ");
    Serial.println(dataLen);
    if ((unsigned int)written != (unsigned int)dataLen) {
      consolenet.sendResponse("NOK5", 4); // Write failed
      return;
    }
    fw_bytes_written += dataLen;
    fw_expected_chunk++;
    // Check if file transfer is completed
    if ((unsigned long)fw_bytes_written >= (unsigned long)fw_file_size) {
      fwFileCompleted();
    }
    consolenet.sendResponse("OK", 2);
  }
  else if(input.startsWith(String("FREADR="))){
    String payload = input.substring(7);
    int sep1 = payload.indexOf('|');
    int sep2 = payload.indexOf('|', sep1 + 1);
    if (sep1 <= 0 || sep2 <= (sep1 + 1)) {
      consolenet.sendResponse("NOK", 3);
      return;
    }

    String fName = payload.substring(0, sep1);
    long offset = payload.substring(sep1 + 1, sep2).toInt();
    long reqSize = payload.substring(sep2 + 1).toInt();

    if (offset < 0 || reqSize <= 0 || reqSize > FILE_RD_CHUNK_SIZE) {
      consolenet.sendResponse("NOK", 3);
      return;
    }

    int chunkLen = fileReadChunk(fName, (uint32_t)offset, fileReadChunkBuf, (int)reqSize);
    if (chunkLen < 0) {
      consolenet.sendResponse("NOK", 3);
      return;
    }
    consolenet.sendResponse((char*)fileReadChunkBuf, chunkLen);
  }
  else if(input.startsWith(String("FREAD"))){
    String fName = input.substring(6);
    Serial.print("File Name = ");
    Serial.println(fName);
    int fileLen = fileRead(fName, fileRedBuf, FILE_RD_BUF_SIZE);
    consolenet.sendResponse((char*)fileRedBuf, fileLen);    
  }
  else if(input.startsWith(String("FREMOVE"))){
    String fName = input.substring(8);
    Serial.print("File Name = ");
    Serial.println(fName);
    if(fileRemove(fName)){
      consolenet.sendResponse("OK", 2);    
    }else{
    consolenet.sendResponse("NOK", 3);    
    }
  } 
  else if(input.startsWith(String("PLAY"))){
    String fName = input.substring(5);
    Serial.print("File Name = ");
    Serial.println(fName);
    playMP3(fName);
  }
  else{
    if(!consolenet.sendResponse("NOK", 3)){
      Serial.println("Faild to send Udp command response");
    }
  }
}


String getRstpLink()
{
    IPAddress ip = WiFi.localIP();

  String ipText = String(ip[0]) + "." + String(ip[1]) + "." + String(ip[2]) + "." + String(ip[3]);
  rstpLink = "rtsp://" + ipText + ":554";
    Serial.println(rstpLink);
    return rstpLink;
}

void printInfo(void)
{
    Serial.println("------------------------------");
    Serial.println("- Summary of Streaming -");
    Serial.println("------------------------------");
    Camera.printInfo();

    IPAddress ip = WiFi.localIP();

    
    Serial.println("- RTSP -");
    Serial.print("rtsp://");
    Serial.print(ip);
    Serial.print(":");
    rtsp.printInfo();
    String ipText = String(ip[0]) + "." + String(ip[1]) + "." + String(ip[2]) + "." + String(ip[3]);
    rstpLink = "rtsp://" + ipText + ":554";
    Serial.println("- Audio -");
    audio.printInfo();

    Serial.print(" RSTP link = ");
    Serial.println(rstpLink);
}
bool createTasks(){
  bool retVal = true;

    if (xTaskCreate(ledManagerTask, (const char *)"ledManagerTask", 1024, NULL, tskIDLE_PRIORITY + 1, &ledManagerTaskHandle) != pdPASS) {
      printf("\n\r[%s] Create ledManagerTask  failed", __FUNCTION__);
      retVal = false;
  };

    if (xTaskCreate(consoleManagerTask, (const char *)"consoleManagerTask", 2048, NULL, tskIDLE_PRIORITY + 1, &consoleManagerTaskHandle) != pdPASS) {
      printf("\n\r[%s] Create consoleManagerTask failed", __FUNCTION__);
      retVal = false;
  };

    if (xTaskCreate(mqttManagerTask, (const char *)"mqttManagerTask", 2048, NULL, tskIDLE_PRIORITY + 5, &mqttManagerTaskHandle) != pdPASS) { // highest priority
      printf("\n\r[%s] Create mqttManagerTask failed", __FUNCTION__);
      retVal = false;
  };

    if (xTaskCreate(fwUpdateTask, (const char *)"fwUpdateTask", 1024, NULL, tskIDLE_PRIORITY + 1, &fwUpdateTaskHandle) != pdPASS) {
      printf("\n\r[%s] Create fwUpdateTask failed", __FUNCTION__);
      retVal = false;
  };

    if (xTaskCreate(configManagerTask, (const char *)"configManagerTask", 2048, NULL, tskIDLE_PRIORITY + 1, &configManagerTaskHandle) != pdPASS) {
      printf("\n\r[%s] Create configManagerTask failed", __FUNCTION__);
      retVal = false;
  };

    if (xTaskCreate(buttonMangerTask, (const char *)"buttonManger", 2048, NULL, tskIDLE_PRIORITY + 1, &buttonManagerTaskHandle) != pdPASS) {
      printf("\n\r[%s] Create buttonMangerTask failed", __FUNCTION__);
      retVal = false;
  };
    if (xTaskCreate(idleTask, (const char *)"idleTask", 2048, NULL, tskIDLE_PRIORITY + 1, &idleTaskHandle) != pdPASS) {
    printf("\n\r[%s] Create idleTask failed", __FUNCTION__);
    retVal = false;
  };

    if (xTaskCreate(softAPProvisionTask, (const char *)"softAPProvisionTask", 2048, NULL, tskIDLE_PRIORITY + 2, &softAPProvisionTaskHandle) != pdPASS) {
    printf("\n\r[%s] Create softAPProvisionTask failed", __FUNCTION__);
    retVal = false;
  };

  return retVal;
}




void ledManagerTask(void *param){
  (void)param;
  while(true){
    ledManager.loop();
    vTaskDelay(100 / portTICK_PERIOD_MS);    
  }
}
void mqttManagerTask(void *param){
  (void)param;
  mqttManager.reconnect();
  while(true){
    mqttManager.loop();
    vTaskDelay(10/portTICK_PERIOD_MS);
    }
}
void consoleManagerTask(void *param){
  (void)param;
  while(true){
    consolenet.consoleNetLoop();
    vTaskDelay(50/portTICK_PERIOD_MS);
  }
}
void fwUpdateTask(void *param){
  (void)param;
  while(true){
    if (!fwUpgradeRequested) {
      vTaskDelay(100/portTICK_PERIOD_MS);
      continue;
    }

    fwUpgradeRequested = false;
    fwUpgradeActive = true;

    Serial.println("FW update requested from console. Entering OAT mode.");
    setUpgradeLedBlinkingRed();

    if (mqttManagerTaskHandle != NULL) {
      vTaskSuspend(mqttManagerTaskHandle);
    }
    if (consoleManagerTaskHandle != NULL) {
      vTaskSuspend(consoleManagerTaskHandle);
    }
    if (buttonManagerTaskHandle != NULL) {
      vTaskSuspend(buttonManagerTaskHandle);
    }
    if (configManagerTaskHandle != NULL) {
      vTaskSuspend(configManagerTaskHandle);
    }
    if (idleTaskHandle != NULL) {
      vTaskSuspend(idleTaskHandle);
    }

    Serial.println("OAT mode active. LED blinks red during upgrade.");

    //const String triggerCommand = fwUpgradeTriggerCommand;
    //bool upgradeCompleted = runFirmwareUpgrade(triggerCommand);
      bool upgradeCompleted = runFirmwareUpgrade();

    if (upgradeCompleted) {
      setUpgradeLedSolidRed();
      Serial.println("OAT completed. LED is solid red. Waiting for power cycle.");
    } else {
      Serial.println("OAT failed. Device remains in OAT mode until power cycle.");
    }

    while (true) {
      vTaskDelay(1000/portTICK_PERIOD_MS);
    }
  }
}

void setUpgradeLedBlinkingRed(){
  LEDinfo ledOff;
  ledOff.defaultState = false;
  ledOff.onDuration = 0;
  ledOff.offDuration = 1;

  LEDinfo redBlink;
  redBlink.defaultState = true;
  redBlink.onDuration = 300;
  redBlink.offDuration = 300;

  ledManager.setNextPatternSingle(BLUE, &ledOff);
  ledManager.setNextPatternSingle(GREEN, &ledOff);
  ledManager.setNextPatternSingle(RED, &redBlink);
}

void setUpgradeLedSolidRed(){
  LEDinfo ledOff;
  ledOff.defaultState = false;
  ledOff.onDuration = 0;
  ledOff.offDuration = 1;

  LEDinfo redOn;
  redOn.defaultState = true;
  redOn.onDuration = 1;
  redOn.offDuration = 0;

  ledManager.setNextPatternSingle(BLUE, &ledOff);
  ledManager.setNextPatternSingle(GREEN, &ledOff);
  ledManager.setNextPatternSingle(RED, &redOn);
}

#if 0
bool __attribute__((weak)) runFirmwareUpgrade(const String& triggerCommand){
  String serverIp;
  int serverPort = 0;

  if (!parseOatCommand(triggerCommand, serverIp, serverPort)) {
    Serial.println("OAT command parse failed. Use: OAT=<server_ip>:<port> or OAT=<server_ip>");
    return false;
  }

  if (serverIp.length() >= (sizeof(oatServerBuffer) - 1)) {
    Serial.println("OAT server IP/host is too long.");
    return false;
  }

  serverIp.toCharArray(oatServerBuffer, sizeof(oatServerBuffer));
  oatServerPort = serverPort;

  Serial.print("Starting OAT threads -> server: ");
  Serial.print(oatServerBuffer);
  Serial.print(", port: ");
  Serial.println(oatServerPort);

  ota.start_OTA_threads(oatServerPort, oatServerBuffer);

  unsigned long statusLogAt = 0;
  bool completed = false;

  while (true) {
    const char *currentState = g_otaState;

    if (currentState == OtaState[3] || currentState == OtaState[4]) {
      completed = true;
      break;
    }

    if ((millis() - statusLogAt) > 3000) {
      statusLogAt = millis();
      Serial.print("[OAT] state: ");
      Serial.println(currentState);
    }

    vTaskDelay(100 / portTICK_PERIOD_MS);
  }

  return completed;
}
#endif 
bool parseOatCommand(const String& triggerCommand, String& serverIp, int& serverPort){
  serverIp = "192.168.3.14";
  serverPort = 3000;

  String commandText = triggerCommand;
  commandText.trim();

  int sep = commandText.indexOf('=');
  if (sep < 0) {
    return true;
  }

  String payload = commandText.substring(sep + 1);
  payload.trim();
  if (payload.length() == 0) {
    return true;
  }

  int colon = payload.lastIndexOf(':');
  int comma = payload.lastIndexOf(',');
  int splitPos = (colon > comma) ? colon : comma;

  if (splitPos < 0) {
    serverIp = payload;
    return serverIp.length() > 0;
  }

  String hostPart = payload.substring(0, splitPos);
  String portPart = payload.substring(splitPos + 1);
  hostPart.trim();
  portPart.trim();

  if (hostPart.length() == 0 || portPart.length() == 0) {
    return false;
  }

  int parsedPort = portPart.toInt();
  if (parsedPort <= 0 || parsedPort > 65535) {
    return false;
  }

  serverIp = hostPart;
  serverPort = parsedPort;
  return true;
}
void buttonMangerTask(void *param){
  (void)param;  
  while(true){
   if (buttonManager.isButtonPressed()) {      
      ledManager.setNextPatternMultiple(30000); // for 30 sec
      cameraReStart();             
      char tmpBuf[96] = {0};
      rstpLink.toCharArray(tmpBuf, sizeof(tmpBuf));
      // Publish MQTT message
      mqttManager.publishMessage( PUB_TOPIC_BELL,tmpBuf,1);
      textToSpeech("doorBell.mp3", " Welcome at 3580, please wait for some time");
      captureImageAndStore();
      Serial.println("Button pressed. Setting LED pattern for 10 seconds.");
      int rTry =0;
      while( rTry < 2){
        rTry++;
        if(mqttManager.isMessagePblished()){
          mqttManager.disconnect();          
          break;
        }
        else{
          mqttManager.publishMessage( PUB_TOPIC_BELL,tmpBuf,1);
          vTaskDelay(2000/portTICK_PERIOD_MS); // 2 sec before mqtt close
        }
       
      }
      if(rTry == 2){
        fileWrite(RINGFAILED, (unsigned char *)"ring Again", strlen("ring Again"));
        wdtStart(100); // reboot after 100 mSec
      }
      else{
        wdtStart(60000); // reboot after 1 minute
        
      }
      skipWdtRefresh = true;     
      break; // exit from loop
    }
    else{
        vTaskDelay(100/portTICK_PERIOD_MS);
    }
  }
}
void configManagerTask(void *param){
  (void)param;
  while(true){
    vTaskDelay(1000/portTICK_PERIOD_MS);
  }
}
void idleTask(void *param)
{
    (void)param;
    while(true){
    monitorProvisionTriggerButton();
        checkWiFiStatus();
        textToSpeechLoop();
        if(!skipWdtRefresh){ // skip if set by botton pressed handler
            wdt.refresh(); // refresh the watchdog
        }
    vTaskDelay(100/portTICK_PERIOD_MS);
    }
}