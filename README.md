# AmebaDoorbellV3
watch dog, video only during the doorbell button pressed for 1 minutes. in future this time can be configurable

## User configuration persistence

Firmware now keeps user settings in onboard flash memory (Amb82 `FlashMemory` library) as a nested configuration structure.
On power-up, firmware reads config from flash and initializes Wi-Fi and MQTT services from it.

Flash region can be customized in [userConfig.h](userConfig.h):

- USER_CONFIG_FLASH_BASE
- USER_CONFIG_FLASH_REGION_SIZE
- USER_CONFIG_FLASH_OFFSET

### Console commands

- `CFGREAD`
	- Returns all persisted configuration in `key=value;` format.

- `CFGWRITE=<key=value;key=value;...>`
	- Updates values and writes them to flash.
	- Returns `CFGWRITE:OK` on success, `CFGWRITE:NOK` on parse/write failure.

Supported keys:

- `wifi.ssid`
- `wifi.pass`
- `wifi.host`
- `mqtt.server`
- `mqtt.port`
- `mqtt.client`
- `mqtt.willmsg`
- `mqtt.initmsg`
- `topic.bell`
- `topic.sub_rtsp`
- `topic.pub_rtsp_start`
- `topic.sub_rtsp_stop`
- `topic.pub_rtsp_stop_ack`
- `topic.sub_bell_ack`
- `topic.will`

## OAT/OTA firmware update (AMB82)

Firmware supports console-triggered OTA/OAT mode using the AMB82 `OTA.h` library.

### Console commands

- `OAT` or `OTA`
	- Starts OTA mode with default server: `192.168.3.14:3000`

- `OAT=<server_ip>`
	- Starts OTA mode with custom server IP and default port `3000`

- `OAT=<server_ip>:<port>`
- `OAT=<server_ip>,<port>`
	- Starts OTA mode with custom server IP and port

Examples:

- `OAT`
- `OAT=192.168.12.50`
- `OAT=192.168.12.50:3000`

### Runtime behavior after OAT starts

- Upgrade mode starts only after console command.
- All other application tasks are suspended.
- LED task stays active to show update state:
	- **Blinking RED** while OTA is in progress.
	- **Solid RED** when OTA reaches completed state.
- Device remains in upgrade-only state until reboot/power cycle.

### AMB82 tool requirements

Before compiling/uploading firmware that uses OTA:

- Arduino Tools -> **NN Model Load From** -> **SD Card**
- Arduino Tools -> **OTA Mode** -> **Enable**

## PC Configuration Tool (Python)

A desktop utility is available at [amb82_configurator.py](amb82_configurator.py) to configure user settings from a PC.

### Features

- Grouped configuration fields for WiFi, MQTT, and `Pub/Sub Category`.
- Topic fields are suffix-only; firmware auto-prefixes as `/<HostName>/<topic>` using `wifi.host`.
- Fixed TCP client settings in tool (constants): port `4505`, timeout `5s`, retries `2`.
- Connect-gated actions: only `Connect`, `Export Log`, `Close` enabled initially.
- `Pub List` and `Sub List` are independent multi-select checkboxes.
- SD explorer shows file sizes next to file names.
- Double-click on SD file previews image/video (OpenCV; Windows default app fallback if OpenCV GUI backend is unavailable).

### Run

From this folder, run:

```powershell
python amb82_configurator.py
```

Or use full path for Python if needed:

```powershell
C:/Users/sesa58149/AppData/Local/Microsoft/WindowsApps/python3.13.exe amb82_configurator.py
```

Windows double-click launcher:

```powershell
run_configurator.bat
```

### Usage

1. Enter board IP.
2. Click `Connect` to read existing configuration and enable dependent actions.
3. Edit configuration in WiFi/MQTT fields.
4. Select desired topics from `Pub List` and `Sub List` checkboxes.
5. Click `Read Config` to refresh or `Update` to write and persist settings.
6. Use SD Explorer to browse files; double-click a file to preview.

### SD preview notes

- Firmware supports chunked file reads via `FREADR=<path>|<offset>|<size>`.
- Python preview dependencies:

```powershell
pip install opencv-python numpy
```
