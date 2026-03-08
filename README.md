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
- `topic.unknown`
- `topic.known`
- `topic.sub_rtsp`
- `topic.pub_rtsp_start`
- `topic.sub_rtsp_stop`
- `topic.pub_rtsp_stop_ack`
- `topic.sub_bell_ack`
- `topic.will`

## PC Configuration Tool (Python)

A desktop utility is available at [amb82_configurator.py](amb82_configurator.py) to configure user settings from a PC.

### Features

- Grouped configuration fields for WiFi, MQTT, and Topics.
- Topic fields are suffix-only; firmware auto-prefixes as `/<HostName>/<topic>` using `wifi.host`.
- Configurable network timeout and retry count for unstable Wi-Fi links.
- `Connect` button sends `CFGREAD` and loads current board config.
- `Update` button sends `CFGWRITE=<...>` to save config to flash.
- `Clear` button clears the textbox.
- `Close` button exits the tool.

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

1. Enter board IP and keep UDP port `4505` (default from `consoleNet`).
2. Set `Timeout (s)` and `Retries` if needed.
3. Click `Connect` to read existing configuration.
4. Edit configuration in the grouped fields.
	- For topic fields, enter only suffix names (no hostname prefix).
5. Click `Update` to write and persist settings.
