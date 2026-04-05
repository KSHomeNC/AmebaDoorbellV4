

#include "fileManager.h"
#include "Arduino.h"
#include"AmebaFatFS.h"

#include "GenAI.h"
#include "fwSignatureValidator.h" // For signature validation

AmebaFatFS fs;
GenAI tts;
String rootPath="";

String Mp3FName = "";
String txtMsg = "";

typedef struct {
  String filename;
	uint32_t filesize;
	File file;
	bool open;
} FWFileTransferState;

FWFileTransferState g_fw_transfer;



void fsBegin(){
  fs.begin();
  delay(1000); // give some time to initialized
  const char* detectedRoot = fs.getRootPath();
  if (fs.status() && detectedRoot != nullptr && detectedRoot[0] != '\0') {
    rootPath = String(detectedRoot);
    g_fw_transfer.open = false;
    g_fw_transfer.filesize = 0;
    g_fw_transfer.filename = "";
    g_fw_transfer.file = 0;
  } else {
    rootPath = "";
    Serial.println("SD not ready. Running without SD root path.");
  }
 }
 
bool fileRemove( String fname){
  if (fs.status()){    
   return fs.remove(rootPath + fname);
  }else{
    return false;
  }


}
int fileRead(String fname, unsigned char* buff, int size){
  int len =0;
  if (fs.status()){    
    File file = fs.open(rootPath + fname);
    if( file){
      len = file.read((void*)buff, size); 
      file.close(); 
    }
  }
  return len;
}
// Write a chunk to a file at a given offset (create or append)
int fileChunkWrite(String fname, uint32_t offset, unsigned char* buff, int size) {
  
  return 0;
}

int fileReadChunk(String fname, uint32_t offset, unsigned char* buff, int size){
  if (!fs.status() || buff == nullptr || size <= 0) {
    return -1;
  }

  File file = fs.open(rootPath + fname);
  if (!file) {
    return -1;
  }

  uint32_t skipped = 0;
  unsigned char skipBuf[64];
  while (skipped < offset) {
    uint32_t remaining = offset - skipped;
    int readSize = (remaining > sizeof(skipBuf)) ? (int)sizeof(skipBuf) : (int)remaining;
    int consumed = file.read((void*)skipBuf, readSize);
    if (consumed <= 0) {
      file.close();
      return 0;
    }
    skipped += (uint32_t)consumed;
  }

  int len = file.read((void*)buff, size);
  file.close();
  if (len < 0) {
    return -1;
  }
  return len;
}

int fileWrite( String fname, unsigned char* buff, int size){
  int len =0;
  if (fs.status()){    
    File file = fs.open(rootPath + fname, FA_CREATE_ALWAYS | FA_WRITE);
    if( file){
      len = file.write((const uint8_t*)buff, size); 
      file.close(); 
    }
  }
  return len;
}



String getRootPath(){  
  const char* detectedRoot = fs.getRootPath();
  if (detectedRoot == nullptr) {
    return String("");
  }
  return String(detectedRoot);
}

static bool isDirectoryEntryPath(const String& parentPath, const String& entryName) {
  if (entryName.endsWith("/") || entryName.endsWith("\\")) {
    return true;
  }

  String cleanName = entryName;
  cleanName.trim();
  if (cleanName.length() == 0) {
    return false;
  }

  int dotIndex = cleanName.lastIndexOf('.');
  unsigned int clen = cleanName.length();
  if (dotIndex <= 0 || (dotIndex >= 0 && static_cast<unsigned int>(dotIndex) == clen - 1)) {
    return true;
  }

  char probeBuf[64];
  memset(probeBuf, 0, sizeof(probeBuf));
  String probePath = parentPath;
  if (!probePath.endsWith("/")) {
    probePath += "/";
  }
  probePath += cleanName;
  fs.readDir((char*)probePath.c_str(), probeBuf, sizeof(probeBuf));
  if (probeBuf[0] != '\0') {
    return true;
  }

  return false;
}

// return the read buffer size
int getDirList(String path, char *rxList, int size){
  char *p =0;
  String dirPath = String(fs.getRootPath())+path;
  const int rawBufSize = 512;
  char rawBuf[rawBufSize];
  int rawReadSize = size;

  if (rawReadSize > rawBufSize) {
    rawReadSize = rawBufSize;
  }
  if (rawReadSize <= 0) {
    return 0;
  }

  /* list root directory and put results in buf */
  memset(rxList, 0, size);
  memset(rawBuf, 0, rawBufSize);
  fs.readDir((char*)dirPath.c_str(), rawBuf, rawReadSize);

  Serial.print("Files under");
  Serial.print( dirPath);
  Serial.println(":\r\n");  
  /* the filenames are separated with '\0', so we scan one by one */

  p = rawBuf;
  int outLen = 0;
  int usedRaw = 0;
  while (*p != '\0' && usedRaw < rawReadSize) {
    String entryName = String(p);
    entryName.trim();
    if (entryName.length() > 0) {
      bool isDir = isDirectoryEntryPath(dirPath, entryName);
      String cleanName = entryName;
      while (cleanName.endsWith("/") || cleanName.endsWith("\\")) {
        cleanName.remove(cleanName.length() - 1);
      }

      String typedEntry;
      if (isDir) {
        typedEntry = String("D:") + cleanName;
      } else {
        String filePath = dirPath;
        if (!filePath.endsWith("/")) {
          filePath += "/";
        }
        filePath += cleanName;

        uint32_t fileSize = 0;
        File file = fs.open(filePath);
        if (file) {
          fileSize = (uint32_t)file.size();
          file.close();
        }

        typedEntry = String("F:") + cleanName + "|" + String(fileSize);
      }
      int needed = typedEntry.length() + 1;
      if ((outLen + needed) > size) {
        break;
      }

      memcpy(&rxList[outLen], typedEntry.c_str(), typedEntry.length());
      outLen += typedEntry.length();
      rxList[outLen++] = '\0';

      Serial.println(typedEntry);
    }

    int step = strlen(p) + 1;
    p += step;
    usedRaw += step;
  }
  Serial.print("buffer len of dir list =  ");
  Serial.println(outLen);
  return outLen; // return the length of the typed buffer
}
bool isFileAvailable(String filename)
{
  bool isAvailable = false;

  String filepath = rootPath + filename;
  File file = fs.open(filepath);
  if(file){
    if(file.size()>0)
    {
      isAvailable = true;
    }  
    file.close(); 
  }
  return isAvailable;
}
bool isAudioBusy = false;
void textToSpeech(String FName, String tMsg)
{
  String filepath = "voice/" + FName;
  if(!isFileAvailable(filepath)){ 
      if(!isAudioBusy){
        Mp3FName = FName;
        txtMsg = tMsg;
        isAudioBusy = true;
      }
  }
  else{
    Serial.println("File available");
    playMP3(filepath);   
  }    
}

void textToSpeechLoop()
{
  if (isAudioBusy){
    String filepath = "voice/" + Mp3FName;
    if(!isFileAvailable(filepath))
    {
      tts.googletts(filepath, txtMsg , "en-US");
      Serial.println("File Not available");
      delay(500); //wait for .5 sec 
    }
    else{
      Serial.println("File available");
    }
    
    playMP3(Mp3FName); 
    isAudioBusy=false;
  }
}


void playMP3(String filename)
{    
  //String filepath = "voice/" + filename;
  String filepath = filename;
  Serial.println(filepath);
  File file = fs.open(filepath, MP3);
  if(file){
    file.setMp3DigitalVol(0xA0);
    file.playMp3();
    file.close();    
  }

}

//============================ Firmware upgrade protocol section start ==============================

bool startFWFileTransfer(String fname, uint32_t filesize) {
  bool ret = false;
  if (g_fw_transfer.open) {
    g_fw_transfer.file.close();
    g_fw_transfer.open = false;
  }
  g_fw_transfer.filesize = filesize;
  g_fw_transfer.filename = fname;
  g_fw_transfer.file = fs.open(rootPath + fname);
  g_fw_transfer.open = g_fw_transfer.file ? true : false;
  if (g_fw_transfer.open) {
    ret = true;
    Serial.print("Started FW file transfer: ");
    Serial.print(fname);
    Serial.print(", size: ");
    Serial.println(filesize);
  } else {
    Serial.println("Failed to start FW file transfer");
  }
  return ret;
}

int fwFileWrite(const char* data, int dataLen) {
  if (!g_fw_transfer.open || !g_fw_transfer.file) {
    Serial.println("FW file not open for writing");
    return 0;
  }
  int written = g_fw_transfer.file.write((const uint8_t*)data, dataLen);
  Serial.print("written = ");
  Serial.println(written);
  Serial.print("expected dataLen = ");
  Serial.println(dataLen);
  return (written == dataLen) ? dataLen : written;
}

void fwFileCompleted() {
  if (g_fw_transfer.open && g_fw_transfer.file) {
    g_fw_transfer.file.close();
  }
  g_fw_transfer.open = false;
  // Here you can add any post-processing needed after the firmware file is fully received
} 

bool runFirmwareUpgrade() {
  // Validate firmware signature before upgrade
  extern bool validateOTAFirmwareSignature();
  if (!validateOTAFirmwareSignature()) {  
    Serial.println("Firmware signature validation failed. Aborting OTA upgrade.");
    return false;
  }
  Serial.println("Firmware signature validation Passed.");
  #if 0
  Serial.println("Running firmware upgrade with received file...");
  if(fs.status()){
    String fullPath = String(fs.getRootPath()) + g_fw_transfer.filename;
    File file;
    file.sdstartota(fullPath.c_str());  
  }
  #endif
  return true;
}
//============================ Firmware upgrade protocol section End ==============================