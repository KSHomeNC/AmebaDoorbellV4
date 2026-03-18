#ifndef _CONSOL_NET_H___
#define _CONSOL_NET_H___

#ifndef CONSOLE_NET_ENABLE_TCP
#define CONSOLE_NET_ENABLE_TCP 1
#endif

#ifndef CONSOLE_NET_ENABLE_UDP
#define CONSOLE_NET_ENABLE_UDP 0
#endif

typedef void (*consoleNetCallback)(String command);

class consoleNet{
  private:
    int udpPort=4505;
    //char rxBuff[256];
    consoleNetCallback callBack;
    bool isStarted= false;

    void consoleNetHandler(void);
    void processConsoleInput(const String& rawInput);
  public:
    consoleNet(){callBack = (consoleNetCallback)0;}
    consoleNet(consoleNetCallback cb);
    consoleNet(consoleNetCallback cb, int udpPort);

    void setCallback (consoleNetCallback cb);
    int sendResponse(char* res, int len);
    int receiveResponse(uint8_t* buf, int len, unsigned long timeoutMs = 2000);
    void consoleNetLoop();
};





#endif //_CONSOL_NET_H___
