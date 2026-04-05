#ifndef __BUTTON_MANAGER__
#define __BUTTON_MANAGER__

#include"hwConf.h"

#ifndef KSHOME_OLD_HW_BOARD
  #define BUTTON_PIN 19 //Doorbell button
#else
  #define BUTTON_PIN 22 // Doorbel button
#endif 
#define BTN_CNFG    18 // Start Configuration
#define BTN_FW      5  // FW update
#define PIR_IN      3 // PIR sensor input

class ButtonManager {
  private:
    bool buttonPressed;
    unsigned long buttonPressTime;
    int buttonPin;
    bool isDbouce;

    void setButtonStatus(bool state);
    void readButtonStatus_dboubce();
  public:
    ButtonManager(int pin) : buttonPin(pin) {
      buttonPressed = false;
      buttonPressTime = 0;
      isDbouce=false;
    }

    void begin();

    bool isButtonPressed() ;
 
    void handleButtonPressedEvent();
};

#endif //__BUTTON_MANAGER__