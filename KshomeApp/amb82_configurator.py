import socket
import tkinter as tk
import threading
import re
import os
import tempfile
import time
import traceback
from datetime import datetime
from pathlib import Path
from tkinter import filedialog
from tkinter import messagebox
from tkinter import ttk

from PIL import Image, ImageTk


DEFAULT_PORT = 4505
SOCKET_TIMEOUT_SECONDS = 5.0
DEFAULT_RETRIES = 2
MAX_RESPONSE_BYTES = 4096

STATUS_COLOR_PASS = "#0f7a2a"
STATUS_COLOR_FAILED = "#b00020"
STATUS_COLOR_DEFAULT = "#2b2b2b"
GUI_BG_COLOR = "#66cdaa"

MQTT_BROKER = os.getenv("MQTT_BROKER", "192.168.1.50")
MQTT_PORT = int(os.getenv("MQTT_PORT", "1883"))
MQTT_TOPIC = os.getenv("MQTT_TOPIC", "doorbell/live")
MONITOR_RINGBELL_DEDUP_SECONDS = 3.0
MONITOR_NO_FRAME_TIMEOUT_SECONDS = 10.0
MONITOR_CAPTURE_OPEN_TIMEOUT_MS = 1200
MONITOR_CAPTURE_READ_TIMEOUT_MS = 700

os.environ["OPENCV_FFMPEG_CAPTURE_OPTIONS"] = (
    "rtsp_transport;tcp|timeout;1000000|stimeout;1000000|rw_timeout;1000000|max_delay;500000|fflags;nobuffer|flags;low_delay"
)


def _normalize_gui_bg_color(color_value: str) -> str:
    default_color = "#dff3ff"
    if not isinstance(color_value, str):
        return default_color
    if not color_value.startswith("#") or len(color_value) != 7:
        return default_color
    try:
        int(color_value[1:], 16)
    except ValueError:
        return default_color
    return color_value


GUI_BG_COLOR = _normalize_gui_bg_color(GUI_BG_COLOR)

CONFIG_GROUPS = {
    "WiFi": [
        ("wifi.ssid", "SSID"),
        ("wifi.pass", "Password"),
        ("wifi.host", "Host Name"),
    ],
    "MQTT": [
        ("mqtt.server", "Server"),
        ("mqtt.port", "Port"),
        ("mqtt.client", "Client ID"),
        ("mqtt.willmsg", "Will Message"),
        ("mqtt.initmsg", "Init Message"),
    ],
    "Pub/Sub Category": [
        ("topic.bell", "Bell"),
        ("topic.sub_rtsp", "Sub RTSP Start"),
        ("topic.pub_rtsp_start", "Pub RTSP Start Ack"),
        ("topic.sub_rtsp_stop", "Sub RTSP Stop"),
        ("topic.pub_rtsp_stop_ack", "Pub RTSP Stop Ack"),
        ("topic.sub_bell_ack", "Sub Doorbell Ack"),
        ("topic.will", "Will Topic"),
    ],
}

DEFAULT_CONFIG_VALUES = {
    "wifi.ssid": "subhSpec",
    "wifi.pass": "pawan@158",
    "wifi.host": "doorbell",
    "mqtt.server": "192.168.1.50",
    "mqtt.port": "1883",
    "mqtt.client": "Advance doorbell_1",
    "mqtt.willmsg": "offline",
    "mqtt.initmsg": "online",
    "topic.bell": "ringbell",
    "topic.sub_rtsp": "rtsp_start",
    "topic.pub_rtsp_start": "rtsp_start_Ack",
    "topic.sub_rtsp_stop": "rtsp_stop",
    "topic.pub_rtsp_stop_ack": "rtsp_stop_Ack",
    "topic.sub_bell_ack": "ringbell_Ack",
    "topic.will": "cnx/status",
}

CONFIG_KEYS = list(DEFAULT_CONFIG_VALUES.keys())

PUB_TOPIC_OPTIONS = [
    ("topic.bell", "Bell"),
    ("topic.pub_rtsp_start", "Pub RTSP Start Ack"),
    ("topic.pub_rtsp_stop_ack", "Pub RTSP Stop Ack"),
    ("topic.will", "Will Topic"),
]

SUB_TOPIC_OPTIONS = [
    ("topic.sub_rtsp", "Sub RTSP Start"),
    ("topic.sub_rtsp_stop", "Sub RTSP Stop"),
    ("topic.sub_bell_ack", "Sub Doorbell Ack"),
]

CONTROL_COMMAND_OPTIONS = [
    "CFGREAD",
    "CFREAD",
    "CFGWRITE=",
    "REG=",
    "DEL=",
    "PLAY",
]

CONTROL_COMMANDS_WITH_PAYLOAD = {"CFGWRITE=", "REG=", "DEL=", "PLAY"}


class Amb82ConfiguratorApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("AMB82 User Configuration Tool (TCP)")
        self.root.geometry("980x740")
        self.root.configure(bg=GUI_BG_COLOR)

        self.board_ip = tk.StringVar(value="192.168.1.153")
        self.sd_path = tk.StringVar(value="/")
        self.status_text = tk.StringVar(value="Status: Not connected")
        self.status_history: list[str] = []
        self.config_vars: dict[str, tk.StringVar] = {
            key: tk.StringVar(value=value) for key, value in DEFAULT_CONFIG_VALUES.items()
        }
        self.config_entries: dict[str, tk.Entry] = {}
        self.pub_topic_checks: dict[str, tk.BooleanVar] = {
            key: tk.BooleanVar(value=True) for key, _ in PUB_TOPIC_OPTIONS
        }
        self.sub_topic_checks: dict[str, tk.BooleanVar] = {
            key: tk.BooleanVar(value=True) for key, _ in SUB_TOPIC_OPTIONS
        }
        self.sd_entries: list[tuple[str, bool, int]] = []
        self.monitor_stream_url = ""
        self.monitor_mqtt_broker = tk.StringVar(value=MQTT_BROKER)
        self.monitor_mqtt_port = tk.StringVar(value=str(MQTT_PORT))
        self.monitor_expected_ack_text = tk.StringVar(value="-")
        self.monitor_last_rx_text = tk.StringVar(value="-")
        self.oat_server_ip = tk.StringVar(value="192.168.3.14")
        self.oat_server_port = tk.StringVar(value="3000")
        self.control_command = tk.StringVar(value=CONTROL_COMMAND_OPTIONS[0])
        self.control_payload = tk.StringVar(value="")
        self.control_hint_text = tk.StringVar(value="No payload needed")
        self.control_last_response_text = tk.StringVar(value="Last response: -")

        self.monitor_video_thread: threading.Thread | None = None
        self.monitor_video_stop_event = threading.Event()
        self.monitor_video_lock = threading.RLock()
        self.monitor_video_running = False
        self.monitor_video_paused = False
        self.monitor_video_reopen = False
        self.monitor_video_capture = None
        self.monitor_last_autostart_url = ""
        self.monitor_last_autostart_ts = 0.0
        self.monitor_waiting_for_ack = False
        self.monitor_expected_ack_topic = ""
        self.monitor_expected_ack_suffix = ""
        self.monitor_preview_photo: ImageTk.PhotoImage | None = None
        self.monitor_frame_update_pending = False

        self.mqtt_client = None
        self.mqtt_connected = False
        self.mqtt_worker_thread: threading.Thread | None = None
        self.monitor_subscribed_topics_normalized: set[str] = set()
        self.connected = False

        self._build_ui()

    def _build_ui(self) -> None:
        self._configure_tab_style()

        tab_container = tk.Frame(self.root, padx=10, pady=3, bg=GUI_BG_COLOR)
        tab_container.pack(fill=tk.BOTH, expand=True)

        self.tabs = ttk.Notebook(tab_container, style="Custom.TNotebook")
        self.configuration_root_tab = tk.Frame(self.tabs, bg=GUI_BG_COLOR)
        self.monitoring_tab = tk.Frame(self.tabs, bg=GUI_BG_COLOR)

        self.tabs.add(self.monitoring_tab, text="Monitoring")
        self.tabs.add(self.configuration_root_tab, text="Configuration")
        self.tabs.pack(fill=tk.BOTH, expand=True)

        self._build_shared_client_connect(self.configuration_root_tab)

        config_tabs_container = tk.Frame(self.configuration_root_tab, padx=10, pady=3, bg=GUI_BG_COLOR)
        config_tabs_container.pack(fill=tk.BOTH, expand=True)

        self.configuration_tabs = ttk.Notebook(config_tabs_container, style="Custom.TNotebook")
        self.configuration_tab = tk.Frame(self.configuration_tabs, bg=GUI_BG_COLOR)
        self.control_tab = tk.Frame(self.configuration_tabs, bg=GUI_BG_COLOR)
        self.maintanance_tab = tk.Frame(self.configuration_tabs, bg=GUI_BG_COLOR)
        self.diagnostic_tab = tk.Frame(self.configuration_tabs, bg=GUI_BG_COLOR)

        self.configuration_tabs.add(self.configuration_tab, text="Device Config")
        self.configuration_tabs.add(self.control_tab, text="Control")
        self.configuration_tabs.add(self.maintanance_tab, text="Maintanance")
        self.configuration_tabs.add(self.diagnostic_tab, text="Diagnostic")
        self.configuration_tabs.pack(fill=tk.BOTH, expand=True)

        self._build_configuration_tab()
        self._build_diagnostic_tab()
        self._build_monitoring_tab()
        self._build_control_tab()
        self._build_maintanance_tab()

        common_section = tk.Frame(self.root, padx=10, pady=0, bg=GUI_BG_COLOR)
        common_section.pack(fill=tk.BOTH, expand=False, pady=(0, 2))

        self._build_status_history(common_section)

        buttons = tk.Frame(self.root, padx=10, pady=2, bg=GUI_BG_COLOR)
        buttons.pack(fill=tk.X)

        self.export_log_button = tk.Button(buttons, text="Export Log", width=12, command=self.on_export_log)
        self.export_log_button.pack(side=tk.LEFT, padx=(0, 8))
        self.close_button = tk.Button(buttons, text="Close", width=12, command=self.on_close)
        self.close_button.pack(side=tk.RIGHT)

        self.tabs.select(self.monitoring_tab)

        self._set_connected_ui_state(False)

    def _configure_tab_style(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        style.configure(
            "Custom.TNotebook",
            background=GUI_BG_COLOR,
            borderwidth=0,
            tabmargins=(2, 4, 2, 0),
        )
        style.configure(
            "Custom.TNotebook.Tab",
            background="#3f7fdb",
            foreground="white",
            padding=(16, 8),
            borderwidth=0,
        )
        style.map(
            "Custom.TNotebook.Tab",
            background=[("selected", "#1f5fbf"), ("active", "#5f97ea")],
            foreground=[("selected", "white"), ("active", "white")],
        )

    def _build_shared_client_connect(self, parent: tk.Widget) -> None:
        top = tk.LabelFrame(parent, text="Client to connect", padx=10, pady=10, bg=GUI_BG_COLOR)
        top.pack(fill=tk.X, padx=10, pady=(8, 2))

        tk.Label(top, text="Board IP:", bg=GUI_BG_COLOR).grid(row=0, column=0, sticky="w")
        tk.Entry(top, textvariable=self.board_ip, width=22).grid(row=0, column=1, padx=(6, 14), sticky="w")

        self.connect_button = tk.Button(top, text="Connect", width=12, command=self.on_connect)
        self.connect_button.grid(row=0, column=2, sticky="w")
        self.disconnect_button = tk.Button(top, text="Disconnect", width=12, command=self.on_disconnect)
        self.disconnect_button.grid(row=0, column=3, padx=(6, 0), sticky="w")

        top.grid_columnconfigure(4, weight=1)

        self.status_label = tk.Label(
            top,
            textvariable=self.status_text,
            anchor="w",
            fg=STATUS_COLOR_DEFAULT,
            bg=GUI_BG_COLOR,
        )
        self.status_label.grid(row=0, column=4, sticky="e", padx=(20, 0))

    def _build_configuration_tab(self) -> None:
        config_section = tk.Frame(self.configuration_tab, padx=10, pady=8, bg=GUI_BG_COLOR)
        config_section.pack(fill=tk.BOTH, expand=True)

        device_config_group = tk.LabelFrame(
            config_section,
            text="Device Configuration",
            padx=8,
            pady=8,
            bg=GUI_BG_COLOR,
        )
        device_config_group.pack(fill=tk.X, expand=False, pady=(0, 6))

        self._build_config_groups(device_config_group)

        config_actions = tk.Frame(device_config_group, padx=0, pady=2, bg=GUI_BG_COLOR)
        config_actions.pack(fill=tk.X)

        self.clear_button = tk.Button(config_actions, text="Clear", width=12, command=self.on_clear)
        self.clear_button.pack(side=tk.RIGHT, padx=(8, 0))
        self.update_button = tk.Button(config_actions, text="Update", width=12, command=self.on_update)
        self.update_button.pack(side=tk.RIGHT, padx=(8, 0))
        self.read_config_button = tk.Button(config_actions, text="Read Config", width=12, command=self.on_read_config)
        self.read_config_button.pack(side=tk.RIGHT)

    def _build_diagnostic_tab(self) -> None:
        container = tk.Frame(self.diagnostic_tab, padx=10, pady=10, bg=GUI_BG_COLOR)
        container.pack(fill=tk.BOTH, expand=True)
        self._build_sd_explorer(container)

    def _build_monitoring_tab(self) -> None:
        container = tk.Frame(self.monitoring_tab, padx=10, pady=10, bg=GUI_BG_COLOR)
        container.pack(fill=tk.BOTH, expand=True)

        monitor_row = tk.Frame(container, bg=GUI_BG_COLOR)
        monitor_row.pack(fill=tk.BOTH, expand=True)
        monitor_row.grid_rowconfigure(0, weight=1)
        monitor_row.grid_columnconfigure(0, weight=0)
        monitor_row.grid_columnconfigure(1, weight=1)

        mqtt_group = tk.LabelFrame(monitor_row, text="MQTT Stream Source", padx=8, pady=8, bg=GUI_BG_COLOR)
        mqtt_group.grid(row=0, column=0, sticky="nsw", padx=(0, 4))

        broker_group = tk.LabelFrame(mqtt_group, text="Address", padx=8, pady=8, bg=GUI_BG_COLOR)
        broker_group.grid(row=0, column=0, sticky="ew")

        topics_group = tk.LabelFrame(mqtt_group, text="Sub Topics", padx=8, pady=8, bg=GUI_BG_COLOR)
        topics_group.grid(row=1, column=0, sticky="ew", pady=(8, 0))

        log_group = tk.LabelFrame(mqtt_group, text="MQTT Log", padx=8, pady=8, bg=GUI_BG_COLOR)
        log_group.grid(row=3, column=0, sticky="sew", pady=(8, 0))

        tk.Label(broker_group, text="IP Address:", bg=GUI_BG_COLOR).grid(row=0, column=0, sticky="w")
        tk.Entry(broker_group, textvariable=self.monitor_mqtt_broker, width=28).grid(row=0, column=1, padx=(8, 0), sticky="w")

        tk.Label(broker_group, text="Port:", bg=GUI_BG_COLOR).grid(row=1, column=0, sticky="w", pady=(6, 0))
        tk.Entry(broker_group, textvariable=self.monitor_mqtt_port, width=10).grid(row=1, column=1, padx=(8, 0), pady=(6, 0), sticky="w")

        self.monitor_mqtt_connect_button = tk.Button(broker_group, text="MQTT Connect", width=16, command=self.on_monitor_mqtt_connect)
        self.monitor_mqtt_connect_button.grid(row=2, column=0, columnspan=2, pady=(10, 0), sticky="e")

        self.monitor_mqtt_disconnect_button = tk.Button(broker_group, text="MQTT Disconnect", width=16, command=self.on_monitor_mqtt_disconnect)
        self.monitor_mqtt_disconnect_button.grid(row=3, column=0, columnspan=2, pady=(6, 0), sticky="e")

        tk.Label(topics_group, text="Sub Topics:", bg=GUI_BG_COLOR).grid(row=0, column=0, sticky="w")

        for index, (key, label) in enumerate(PUB_TOPIC_OPTIONS):
            self.pub_topic_checks[key].set(True)
            display_label = label
            if key == "topic.bell":
                display_label = "Ringbell"
            elif display_label.startswith("Pub "):
                display_label = display_label[4:]

            tk.Checkbutton(
                topics_group,
                text=display_label,
                variable=self.pub_topic_checks[key],
                anchor="w",
                bg=GUI_BG_COLOR,
            ).grid(row=1 + index, column=0, sticky="w", padx=(16, 0), pady=(3 if index == 0 else 2, 0))

        tk.Label(log_group, text="Expected ack:", anchor="w", bg=GUI_BG_COLOR).grid(
            row=0,
            column=0,
            sticky="w",
        )

        tk.Label(
            log_group,
            textvariable=self.monitor_expected_ack_text,
            anchor="w",
            bg=GUI_BG_COLOR,
            justify=tk.LEFT,
            wraplength=360,
        ).grid(
            row=1,
            column=0,
            sticky="ew",
            pady=(4, 0),
        )

        tk.Label(log_group, text="Last rx:", anchor="w", bg=GUI_BG_COLOR).grid(
            row=2,
            column=0,
            sticky="w",
            pady=(8, 0),
        )

        tk.Label(
            log_group,
            textvariable=self.monitor_last_rx_text,
            anchor="w",
            bg=GUI_BG_COLOR,
            justify=tk.LEFT,
            wraplength=360,
        ).grid(
            row=3,
            column=0,
            sticky="ew",
            pady=(4, 0),
        )

        mqtt_group.grid_columnconfigure(0, weight=1)
        mqtt_group.grid_rowconfigure(2, weight=1)
        broker_group.grid_columnconfigure(1, weight=1)
        topics_group.grid_columnconfigure(0, weight=1)
        log_group.grid_columnconfigure(0, weight=1)

        video_group = tk.LabelFrame(monitor_row, text="Video Control (RTSP / H.264)", padx=8, pady=8, bg=GUI_BG_COLOR)
        video_group.grid(row=0, column=1, sticky="nsew")

        preview_frame = tk.LabelFrame(video_group, text="Live Preview", padx=6, pady=6, bg=GUI_BG_COLOR)
        preview_frame.grid(row=0, column=0, sticky="nsew")
        self.monitor_preview_label = tk.Label(
            preview_frame,
            text="No video",
            width=88,
            height=22,
            anchor="center",
            bg="#1f1f1f",
            fg="white",
        )
        self.monitor_preview_label.pack(fill=tk.BOTH, expand=True)

        controls_row = tk.Frame(video_group, bg=GUI_BG_COLOR)
        controls_row.grid(row=1, column=0, sticky="e", pady=(8, 0))
        self.monitor_play_button = tk.Button(controls_row, text="Play", width=10, command=self.on_monitor_play)
        self.monitor_play_button.pack(side=tk.LEFT, padx=(0, 6))
        self.monitor_pause_button = tk.Button(controls_row, text="Pause", width=10, command=self.on_monitor_pause)
        self.monitor_pause_button.pack(side=tk.LEFT, padx=(0, 6))
        self.monitor_stop_button = tk.Button(controls_row, text="Stop/Close", width=12, command=self.on_monitor_stop)
        self.monitor_stop_button.pack(side=tk.LEFT)

        video_group.grid_rowconfigure(0, weight=1)
        video_group.grid_columnconfigure(0, weight=1)

        self.monitor_pause_button.config(state=tk.DISABLED)
        self.monitor_stop_button.config(state=tk.DISABLED)
        self.monitor_mqtt_disconnect_button.config(state=tk.DISABLED)

    def _build_control_tab(self) -> None:
        container = tk.Frame(self.control_tab, padx=10, pady=10, bg=GUI_BG_COLOR)
        container.pack(fill=tk.BOTH, expand=True)

        control_group = tk.LabelFrame(container, text="Console Command Control", padx=8, pady=8, bg=GUI_BG_COLOR)
        control_group.pack(fill=tk.X, pady=(0, 8))

        tk.Label(control_group, text="Command:", bg=GUI_BG_COLOR).grid(row=0, column=0, sticky="w")
        self.control_command_combo = ttk.Combobox(
            control_group,
            textvariable=self.control_command,
            values=CONTROL_COMMAND_OPTIONS,
            state="readonly",
            width=18,
        )
        self.control_command_combo.grid(row=0, column=1, padx=(8, 14), sticky="w")
        self.control_command_combo.bind("<<ComboboxSelected>>", self.on_control_command_changed)

        tk.Label(control_group, text="Payload:", bg=GUI_BG_COLOR).grid(row=0, column=2, sticky="w")
        self.control_payload_entry = tk.Entry(control_group, textvariable=self.control_payload, width=52)
        self.control_payload_entry.grid(row=0, column=3, padx=(8, 8), sticky="ew")

        self.control_send_button = tk.Button(control_group, text="Send", width=12, command=self.on_send_control_command)
        self.control_send_button.grid(row=0, column=4, sticky="w")

        tk.Label(control_group, textvariable=self.control_hint_text, anchor="w", bg=GUI_BG_COLOR).grid(
            row=1,
            column=0,
            columnspan=5,
            sticky="ew",
            pady=(6, 0),
        )

        tk.Label(control_group, textvariable=self.control_last_response_text, anchor="w", bg=GUI_BG_COLOR, wraplength=900).grid(
            row=2,
            column=0,
            columnspan=5,
            sticky="ew",
            pady=(4, 0),
        )

        control_group.grid_columnconfigure(3, weight=1)

        self._update_control_payload_state()

    def _build_maintanance_tab(self) -> None:
        container = tk.Frame(self.maintanance_tab, padx=10, pady=10, bg=GUI_BG_COLOR)
        container.pack(fill=tk.BOTH, expand=True)


        # Firmware File Transfer UI

        fw_transfer_group = tk.LabelFrame(
            container,
            text="Firmware File Transfer",
            padx=8,
            pady=8,
            bg=GUI_BG_COLOR,
        )
        fw_transfer_group.pack(fill=tk.X, expand=False, pady=(16, 0))

        self.fw_file_path = tk.StringVar()
        tk.Label(fw_transfer_group, text="Select FW file:", bg=GUI_BG_COLOR).grid(row=0, column=0, sticky="w")
        fw_entry = tk.Entry(fw_transfer_group, textvariable=self.fw_file_path, width=40, state="readonly")
        fw_entry.grid(row=0, column=1, padx=(8, 0), sticky="w")
        fw_browse_btn = tk.Button(fw_transfer_group, text="Browse", command=self.on_fw_browse)
        fw_browse_btn.grid(row=0, column=2, padx=(8, 0), sticky="w")

        fw_upload_btn = tk.Button(fw_transfer_group, text="Upload", command=self._start_fw_upload_thread)
        fw_upload_btn.grid(row=0, column=3, padx=(8, 0), sticky="w")


        # Progress bar for firmware upload (always present)
        self.fw_progress = tk.DoubleVar(value=0.0)
        self.fw_progress_bar = ttk.Progressbar(fw_transfer_group, variable=self.fw_progress, maximum=100, length=320)
        self.fw_progress_bar.grid(row=2, column=0, columnspan=4, sticky="ew", pady=(8, 0), padx=(0, 8))

        # Upgrade button to send OTA command after upload
        self.fw_upgrade_btn = tk.Button(fw_transfer_group, text="Upgrade", command=self._on_fw_upgrade)
        self.fw_upgrade_btn.grid(row=0, column=4, padx=(8, 0), sticky="w")

    def _start_fw_upload_thread(self):
        import threading
        threading.Thread(target=self._fw_upload_worker, daemon=True).start()

    def _fw_upload_worker(self):
        # All GUI updates must be done via self.root.after
        def set_status(text):
            self.root.after(0, lambda: self.status_text.set(text))
        def set_progress(val):
            self.root.after(0, lambda: self.fw_progress.set(val))
            self.root.after(0, self.fw_progress_bar.update_idletasks)
        fw_path = self.fw_file_path.get()
        if not fw_path:
            set_status("Status: No firmware file selected.")
            return
        try:
            with open(fw_path, "rb") as f:
                fw_data = f.read()
            board_fname = "/" + Path(fw_path).name
            total_size = len(fw_data)
            # Send FWSTART command first
            fwstart_cmd = f"FWSTART={board_fname}|{total_size}"
            fwstart_resp = self._send_binary_command_with_data_wait(fwstart_cmd, b"", "FW Start")
            if fwstart_resp != b"OK":
                set_status(f"Status: Board rejected FWSTART: {fwstart_resp}")
                return
            # Send FWRITE chunks
            chunk_size = 1024
            offset = 0
            chunk_id = 0
            set_progress(0)
            while offset < total_size:
                chunk = fw_data[offset:offset+chunk_size]
                cmd = f"FWRITE={chunk_id}|{len(chunk)}|"
                resp = self._send_binary_command_with_data(cmd, chunk, f"FW Write chunk {chunk_id}")
              #  if resp != b"OK":
               #     set_status(f"Status: Board rejected FWRITE at chunk {chunk_id}: {resp}")
                #    set_progress(0)
                #    return
                offset += len(chunk)
                chunk_id += 1
                progress = (offset / total_size) * 100
                set_progress(progress)
                time.sleep(0.05)  # Small delay to avoid overwhelming the board
            set_progress(100)
            set_status(f"Status: Firmware file '{fw_path}' uploaded to board root folder '/' (OK).")
        except Exception as e:
            set_status(f"Status: Upload failed: {e}")
        finally:
            # Set progress bar to 100% and color to green when finished
            self.root.after(0, lambda: self.fw_progress.set(100))
            self.root.after(0, lambda: self.fw_progress_bar.config(style="green.Horizontal.TProgressbar"))
            # Create a green style for the progress bar if not already present
            def ensure_green_progressbar_style():
                style = ttk.Style(self.root)
                if "green.Horizontal.TProgressbar" not in style.element_names():
                    style.theme_use("default")
                    style.configure("green.Horizontal.TProgressbar", troughcolor="#e0e0e0", background="#0f7a2a")
            self.root.after(0, ensure_green_progressbar_style)
            #set_progress(0)
        

    def _on_fw_upgrade(self):
        fw_path = self.fw_file_path.get()
        if not fw_path:
            self.status_text.set("Status: No firmware file selected.")
            return
        board_fname = "/" + Path(fw_path).name
        ota_cmd = f"OAT={board_fname}"
        try:
            ota_resp = self._send_command(ota_cmd, "OTA Trigger")
            if ota_resp.strip() == b"OAT:STARTED":
                self.status_text.set(f"Status: OTA started (OAT:STARTED).")
            else:
                self.status_text.set(f"Status: OTA trigger failed: {ota_resp}")
        except Exception as e:
            self.status_text.set(f"Status: OTA trigger failed: {e}")

        # (Progress bar and label are now created in _build_maintanance_tab)

    def on_fw_browse(self):
        import tkinter.filedialog
        file_path = tkinter.filedialog.askopenfilename(
            title="Select Firmware File",
            filetypes=[("Firmware Files", "*.bin;*.fw;*.hex"), ("All Files", "*.*")],
        )
        if file_path:
            self.fw_file_path.set(file_path)

    def on_fw_upload(self):
        fw_path = self.fw_file_path.get()
        if not fw_path:
            self.status_text.set("Status: No firmware file selected.")
            return
        try:
            with open(fw_path, "rb") as f:
                fw_data = f.read()
            board_fname = "/" + Path(fw_path).name
            total_size = len(fw_data)
            # Send FWSTART command first
            fwstart_cmd = f"FWSTART={board_fname}|{total_size}"
            fwstart_resp = self._send_binary_command_with_data_wait(fwstart_cmd, b"", "FW Start")
            print(f"FWSTART response: {fwstart_resp}"   )
            if fwstart_resp != b"OK":
                raise ValueError(f"Board rejected FWSTART: {fwstart_resp}")
            # Send FWRITE chunks
            chunk_size = 1024
            offset = 0
            chunk_id = 0
            self.fw_progress.set(0)
            self.fw_progress_bar.update_idletasks()
            while offset < total_size:
                chunk = fw_data[offset:offset+chunk_size]
                cmd = f"FWRITE={chunk_id}|{len(chunk)}|"
                resp = self._send_binary_command_with_data(cmd, chunk, f"FW Write chunk {chunk_id}")
                #if resp != b"OK":
                #    raise ValueError(f"Board rejected FWRITE at chunk {chunk_id}: {resp}")
                time.sleep(0.05)  # Small delay to avoid overwhelming the board
                offset += len(chunk)
                chunk_id += 1
                progress = (offset / total_size) * 100
                self.fw_progress.set(progress)
                self.fw_progress_bar.update_idletasks()
            self.fw_progress.set(100)
            self.fw_progress_bar.update_idletasks()
            # After successful upload, send OTA command to board to trigger upgrade from SD
            ota_cmd = f"OAT={board_fname}"
            ota_resp = self._send_command(ota_cmd, "OTA Trigger")
            if ota_resp.strip() == b"OAT:STARTED":
                self.status_text.set(f"Status: Firmware uploaded and OTA started (OAT:STARTED).")
            else:
                self.status_text.set(f"Status: Firmware uploaded, but OTA trigger failed: {ota_resp}")
        except Exception as e:
            self.status_text.set(f"Status: Upload failed: {e}")
        finally:
            self.fw_progress.set(0)
            self.fw_progress_bar.update_idletasks()

    def _send_binary_command_with_data_wait(self, command: str, data: bytes, action_label: str) -> bytes:
        ip, port, timeout_seconds, retries = self._get_network_settings()
        payload = command.encode("utf-8") + data
        last_timeout = None
        total_attempts = retries + 1
        for attempt in range(1, total_attempts + 1):
            self._set_status(action_label, "IN PROGRESS", f"attempt {attempt}/{total_attempts} (tcp)")
            try:
                with socket.create_connection((ip, port), timeout=timeout_seconds) as sock:
                    sock.settimeout(timeout_seconds)
                    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    sock.sendall(payload)
                    try:
                        sock.shutdown(socket.SHUT_WR)
                    except OSError:
                        pass
                    response_bytes = bytearray()
                    while True:
                        try:
                            chunk = sock.recv(MAX_RESPONSE_BYTES)
                            if not chunk:
                                break
                            response_bytes.extend(chunk)
                            if len(chunk) < MAX_RESPONSE_BYTES:
                                break
                        except OSError as exc:
                            if getattr(exc, "winerror", None) == 10054:
                                if response_bytes:
                                    break
                                raise socket.timeout("Connection reset before response data") from exc
                            raise
                    print(f"Received response bytes: {response_bytes}")    
                    return bytes(response_bytes)
            except socket.timeout as exc:
                last_timeout = exc
        if last_timeout is not None:
            raise last_timeout
        raise socket.timeout("No response from board")

    def _send_binary_command_with_data(self, command: str, data: bytes, action_label: str) -> bytes:
        ip, port, timeout_seconds, retries = self._get_network_settings()
        payload = command.encode("utf-8") + data
        last_timeout = None
        total_attempts = retries + 1
        for attempt in range(1, total_attempts + 1):
            self._set_status(action_label, "IN PROGRESS", f"attempt {attempt}/{total_attempts} (tcp)")
            try:
                with socket.create_connection((ip, port), timeout=timeout_seconds) as sock:
                    sock.settimeout(timeout_seconds)
                    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    sock.sendall(payload)
                    try:
                        sock.shutdown(socket.SHUT_WR)
                    except OSError:
                        pass
                    response_bytes = bytearray()
                    """ while True:
                        try:
                            chunk = sock.recv(MAX_RESPONSE_BYTES)
                            if not chunk:
                                break
                            response_bytes.extend(chunk)
                            if len(chunk) < MAX_RESPONSE_BYTES:
                                break
                        except OSError as exc:
                            if getattr(exc, "winerror", None) == 10054:
                                if response_bytes:
                                    break
                                raise socket.timeout("Connection reset before response data") from exc
                            raise """
                    return bytes(response_bytes)
            except socket.timeout as exc:
                last_timeout = exc
        if last_timeout is not None:
            raise last_timeout
        raise socket.timeout("No response from board")

    def _build_config_groups(self, parent: tk.Widget) -> None:
        groups_row = tk.Frame(parent, bg=GUI_BG_COLOR)
        groups_row.pack(fill=tk.X, expand=False)

        pub_topic_keys = {key for key, _ in PUB_TOPIC_OPTIONS}
        sub_topic_keys = {key for key, _ in SUB_TOPIC_OPTIONS}
        topic_radio_keys = pub_topic_keys.union(sub_topic_keys)

        for col_index, (group_name, fields) in enumerate(CONFIG_GROUPS.items()):
            group_frame = tk.LabelFrame(groups_row, text=group_name, padx=8, pady=8, bg=GUI_BG_COLOR)
            group_frame.grid(row=0, column=col_index, padx=(0, 8) if col_index < 2 else 0, sticky="nsew")
            groups_row.grid_columnconfigure(col_index, weight=1)

            display_row_index = 0

            for row_index, (key, label_text) in enumerate(fields):
                if group_name == "Pub/Sub Category" and key in topic_radio_keys:
                    continue

                tk.Label(group_frame, text=f"{label_text}:", anchor="w", bg=GUI_BG_COLOR).grid(
                    row=display_row_index,
                    column=0,
                    sticky="w",
                    pady=2,
                )
                entry_widget = tk.Entry(group_frame, textvariable=self.config_vars[key], width=34)
                entry_widget.grid(
                    row=display_row_index,
                    column=1,
                    padx=(8, 0),
                    pady=2,
                    sticky="ew",
                )
                self.config_entries[key] = entry_widget
                group_frame.grid_columnconfigure(1, weight=1)
                display_row_index += 1

            if group_name == "Pub/Sub Category":
                topic_row_base = display_row_index
                category_row = tk.Frame(group_frame, bg=GUI_BG_COLOR)
                category_row.grid(row=topic_row_base, column=0, columnspan=2, sticky="ew")
                category_row.grid_columnconfigure(0, weight=1)
                category_row.grid_columnconfigure(1, weight=1)

                pub_frame = tk.LabelFrame(category_row, text="Pub List", padx=6, pady=6, bg=GUI_BG_COLOR)
                pub_frame.grid(row=0, column=0, padx=(0, 6), sticky="nsew")
                sub_frame = tk.LabelFrame(category_row, text="Sub List", padx=6, pady=6, bg=GUI_BG_COLOR)
                sub_frame.grid(row=0, column=1, padx=(6, 0), sticky="nsew")

                for index, (key, label) in enumerate(PUB_TOPIC_OPTIONS):
                    display_label = label
                    if key == "topic.bell":
                        display_label = "Ringbell"
                    elif display_label.startswith("Pub "):
                        display_label = display_label[4:]

                    tk.Checkbutton(
                        pub_frame,
                        text=display_label,
                        variable=self.pub_topic_checks[key],
                        command=lambda selected_key=key: self._on_topic_checkbox_changed(selected_key),
                        anchor="w",
                        bg=GUI_BG_COLOR,
                    ).grid(row=index, column=0, sticky="w", pady=1)

                for index, (key, label) in enumerate(SUB_TOPIC_OPTIONS):
                    display_label = label
                    if key == "topic.sub_bell_ack":
                        display_label = "Ringbell Ack"
                    elif display_label.startswith("Sub "):
                        display_label = display_label[4:]

                    tk.Checkbutton(
                        sub_frame,
                        text=display_label,
                        variable=self.sub_topic_checks[key],
                        command=lambda selected_key=key: self._on_topic_checkbox_changed(selected_key),
                        anchor="w",
                        bg=GUI_BG_COLOR,
                    ).grid(row=index, column=0, sticky="w", pady=1)

    def _on_topic_checkbox_changed(self, key: str) -> None:
        if key in self.config_entries:
            entry_widget = self.config_entries[key]
            entry_widget.focus_set()
            entry_widget.selection_range(0, tk.END)

    def _build_sd_explorer(self, parent: tk.Widget) -> None:
        explorer_frame = tk.LabelFrame(parent, text="SD Card Explorer", padx=8, pady=8, bg=GUI_BG_COLOR)
        explorer_frame.pack(fill=tk.BOTH, expand=True)

        path_row = tk.Frame(explorer_frame, bg=GUI_BG_COLOR)
        path_row.pack(fill=tk.X, pady=(0, 6))

        tk.Label(path_row, text="Path:", bg=GUI_BG_COLOR).pack(side=tk.LEFT)
        tk.Entry(path_row, textvariable=self.sd_path, width=50).pack(side=tk.LEFT, padx=(6, 8), fill=tk.X, expand=True)
        self.sd_browse_button = tk.Button(path_row, text="Browse", width=10, command=self.on_sd_browse)
        self.sd_browse_button.pack(side=tk.LEFT, padx=(0, 6))
        self.sd_up_button = tk.Button(path_row, text="Up", width=8, command=self.on_sd_up)
        self.sd_up_button.pack(side=tk.LEFT)

        self.sd_listbox = tk.Listbox(explorer_frame, height=10)
        self.sd_listbox.pack(fill=tk.BOTH, expand=True)
        self.sd_listbox.bind("<Double-Button-1>", self.on_sd_item_open)

    def _build_status_history(self, parent: tk.Widget) -> None:
        history_frame = tk.LabelFrame(parent, text="Status History (latest 200)", padx=8, pady=8, bg=GUI_BG_COLOR)
        history_frame.pack(fill=tk.BOTH, expand=True)

        history_actions = tk.Frame(history_frame, bg=GUI_BG_COLOR)
        history_actions.pack(fill=tk.X, pady=(0, 6))

        self.status_copy_all_button = tk.Button(history_actions, text="Copy All", width=12, command=self.on_copy_all_status_history)
        self.status_copy_all_button.pack(side=tk.RIGHT)
        self.status_clear_all_button = tk.Button(history_actions, text="Clear All", width=12, command=self.on_clear_status_history)
        self.status_clear_all_button.pack(side=tk.RIGHT, padx=(0, 8))

        history_list_container = tk.Frame(history_frame, bg=GUI_BG_COLOR)
        history_list_container.pack(fill=tk.BOTH, expand=True)

        self.status_history_list = tk.Listbox(history_list_container, height=10)
        self.status_history_list.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.status_history_list.bind("<Control-c>", self.on_copy_status_history)
        self.status_history_list.bind("<Control-C>", self.on_copy_status_history)

        self.status_history_scrollbar = tk.Scrollbar(history_list_container, orient=tk.VERTICAL, command=self.status_history_list.yview)
        self.status_history_scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.status_history_list.configure(yscrollcommand=self.status_history_scrollbar.set)

    def on_copy_status_history(self, _event=None) -> str:
        selected_indices = self.status_history_list.curselection()
        if not selected_indices:
            return "break"

        selected_lines = [self.status_history_list.get(index) for index in selected_indices]
        self.root.clipboard_clear()
        self.root.clipboard_append("\n".join(selected_lines))
        self.root.update_idletasks()
        return "break"

    def on_copy_all_status_history(self) -> None:
        if not self.status_history:
            return
        self.root.clipboard_clear()
        self.root.clipboard_append("\n".join(self.status_history))
        self.root.update_idletasks()

    def on_clear_status_history(self) -> None:
        self.status_history.clear()
        self._refresh_status_history_list()

    def _refresh_status_history_list(self) -> None:
        self.status_history_list.delete(0, tk.END)
        for item in self.status_history:
            self.status_history_list.insert(tk.END, item)
        self.status_history_list.selection_clear(0, tk.END)
        if self.status_history:
            self.status_history_list.activate(0)
        self.status_history_list.yview_moveto(0.0)

    def _set_monitor_status(self, text: str) -> None:
        self._set_status("Monitoring", "IN PROGRESS", text)

    def _set_monitor_expected_ack(self, topic: str) -> None:
        if topic.strip() == "":
            self.monitor_expected_ack_text.set("-")
        else:
            self.monitor_expected_ack_text.set(topic)

    def _set_monitor_last_rx(self, topic: str, payload: str) -> None:
        text_payload = payload.strip().replace("\n", " ").replace("\r", " ")
        if len(text_payload) > 90:
            text_payload = text_payload[:90] + "..."
        self.monitor_last_rx_text.set(f"{topic} | {text_payload}")

    def _clear_monitor_preview(self) -> None:
        self.monitor_preview_photo = None
        self.monitor_preview_label.configure(image="", text="No video")

    def _render_monitor_frame(self, frame_bgr) -> None:
        try:
            import cv2  # type: ignore
        except ImportError:
            self.monitor_frame_update_pending = False
            return

        try:
            frame_rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
            image = Image.fromarray(frame_rgb)

            preview_width = self.monitor_preview_label.winfo_width()
            preview_height = self.monitor_preview_label.winfo_height()
            if preview_width < 2 or preview_height < 2:
                preview_width, preview_height = 960, 540

            image.thumbnail((preview_width, preview_height), Image.Resampling.LANCZOS)
            photo = ImageTk.PhotoImage(image=image)
            self.monitor_preview_photo = photo
            self.monitor_preview_label.configure(image=photo, text="")
        finally:
            self.monitor_frame_update_pending = False

    def _schedule_monitor_frame(self, frame_bgr) -> None:
        if self.monitor_frame_update_pending:
            return
        self.monitor_frame_update_pending = True
        self.root.after(0, lambda frame=frame_bgr.copy(): self._render_monitor_frame(frame))

    def _release_monitor_capture(self) -> None:
        capture = None
        with self.monitor_video_lock:
            capture = self.monitor_video_capture
            self.monitor_video_capture = None
        if capture is not None:
            try:
                capture.release()
            except Exception:
                pass

    def _on_monitor_stream_timeout(self) -> None:
        with self.monitor_video_lock:
            self.monitor_video_running = False
            self.monitor_video_paused = False
            self.monitor_video_reopen = False
            self.monitor_stream_url = ""

        self.monitor_video_stop_event.set()
        self._release_monitor_capture()
        self._clear_monitor_preview()
        self.monitor_play_button.config(state=tk.NORMAL)
        self.monitor_pause_button.config(state=tk.DISABLED)
        self.monitor_stop_button.config(state=tk.DISABLED)
        self._set_monitor_status("No video frame for 10 seconds; stream closed. Click Play to retry.")

    def _open_monitor_capture(self, rtsp_url: str):
        try:
            import cv2  # type: ignore
        except ImportError:
            self.root.after(0, lambda: messagebox.showerror("RTSP", "OpenCV is not installed. Please install: pip install opencv-python"))
            return None

        capture = cv2.VideoCapture()

        open_timeout_prop = getattr(cv2, "CAP_PROP_OPEN_TIMEOUT_MSEC", None)
        if open_timeout_prop is not None:
            capture.set(open_timeout_prop, float(MONITOR_CAPTURE_OPEN_TIMEOUT_MS))

        read_timeout_prop = getattr(cv2, "CAP_PROP_READ_TIMEOUT_MSEC", None)
        if read_timeout_prop is not None:
            capture.set(read_timeout_prop, float(MONITOR_CAPTURE_READ_TIMEOUT_MS))

        opened = capture.open(rtsp_url, cv2.CAP_FFMPEG)
        if not opened or not capture.isOpened():
            try:
                capture.release()
            except Exception:
                pass
            return None

        if open_timeout_prop is not None:
            capture.set(open_timeout_prop, float(MONITOR_CAPTURE_OPEN_TIMEOUT_MS))

        if read_timeout_prop is not None:
            capture.set(read_timeout_prop, float(MONITOR_CAPTURE_READ_TIMEOUT_MS))

        capture.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        return capture

    def _monitor_video_loop(self) -> None:
        try:
            import cv2  # type: ignore
        except ImportError:
            self.root.after(0, lambda: self._set_monitor_status("OpenCV missing"))
            self.root.after(0, self.on_monitor_stop)
            return

        last_error_time = 0.0
        last_frame_time = time.time()
        stream_timeout_reported = False

        while not self.monitor_video_stop_event.is_set():
            with self.monitor_video_lock:
                paused = self.monitor_video_paused
                should_reopen = self.monitor_video_reopen
                stream_url = self.monitor_stream_url.strip()
                capture = self.monitor_video_capture

            if not stream_url:
                time.sleep(0.2)
                continue

            if capture is None or should_reopen:
                self._release_monitor_capture()
                self.root.after(0, lambda: self._set_monitor_status(f"Opening stream: {stream_url}"))
                opened_capture = self._open_monitor_capture(stream_url)
                if opened_capture is None:
                    if (time.time() - last_frame_time) >= MONITOR_NO_FRAME_TIMEOUT_SECONDS:
                        if not stream_timeout_reported:
                            stream_timeout_reported = True
                            self.root.after(0, self._on_monitor_stream_timeout)
                        break
                    now = time.time()
                    if now - last_error_time > 1.0:
                        last_error_time = now
                        self.root.after(0, lambda: self._set_monitor_status("Failed to open stream; retrying..."))
                    time.sleep(0.4)
                    continue
                with self.monitor_video_lock:
                    self.monitor_video_capture = opened_capture
                    self.monitor_video_reopen = False
                    capture = opened_capture

            if paused:
                time.sleep(0.05)
                continue

            ok, frame = capture.read()
            if not ok or frame is None:
                if (time.time() - last_frame_time) >= MONITOR_NO_FRAME_TIMEOUT_SECONDS:
                    if not stream_timeout_reported:
                        stream_timeout_reported = True
                        self.root.after(0, self._on_monitor_stream_timeout)
                    break
                now = time.time()
                if now - last_error_time > 1.0:
                    last_error_time = now
                    self.root.after(0, lambda: self._set_monitor_status("Stream read failed; reconnecting..."))
                self._release_monitor_capture()
                time.sleep(0.3)
                continue

            last_frame_time = time.time()
            self._schedule_monitor_frame(frame)
            time.sleep(0.01)

        self._release_monitor_capture()
        self.root.after(0, self._clear_monitor_preview)

    def _ensure_monitor_video_thread(self) -> None:
        if self.monitor_video_thread is not None and self.monitor_video_thread.is_alive():
            return
        self.monitor_video_stop_event.clear()
        self.monitor_video_thread = threading.Thread(target=self._monitor_video_loop, daemon=True)
        self.monitor_video_thread.start()

    def _build_host_topic(self, suffix: str) -> str:
        topic_suffix = suffix.strip().replace("\\", "/")
        while topic_suffix.startswith("/"):
            topic_suffix = topic_suffix[1:]

        host_name = self.config_vars["wifi.host"].get().strip().strip("/")

        if host_name != "":
            host_prefix = f"{host_name}/"
            if topic_suffix == host_name:
                topic_suffix = ""
            elif topic_suffix.startswith(host_prefix):
                topic_suffix = topic_suffix[len(host_prefix):]

        if topic_suffix == "":
            return f"/{host_name}" if host_name else "/"
        if host_name == "":
            return f"/{topic_suffix}"
        return f"/{host_name}/{topic_suffix}"

    def _normalize_topic_for_match(self, topic: str) -> str:
        normalized = topic.strip().replace("\\", "/")
        while normalized.startswith("/"):
            normalized = normalized[1:]
        while "//" in normalized:
            normalized = normalized.replace("//", "/")
        return normalized.lower()

    def _topic_suffix_for_match(self, topic: str) -> str:
        normalized = self._normalize_topic_for_match(topic)
        if "/" not in normalized:
            return normalized
        return normalized.split("/")[-1]

    def _build_subscribe_variants(self, topic: str) -> list[str]:
        normalized = topic.strip().replace("\\", "/")
        while "//" in normalized:
            normalized = normalized.replace("//", "/")
        if normalized == "":
            return []
        if normalized.startswith("/"):
            base_variants = [normalized, normalized.lstrip("/")]
        else:
            base_variants = [f"/{normalized}", normalized]

        expanded: list[str] = []
        seen: set[str] = set()
        for variant in base_variants:
            lowered = variant.lower()
            for candidate in (variant, lowered):
                if candidate and candidate not in seen:
                    expanded.append(candidate)
                    seen.add(candidate)
        return expanded

    def _extract_rtsp_url_from_payload(self, payload: str) -> str:
        text = payload.strip().strip("\"").strip("'")
        if text.lower().startswith("rtsp://"):
            return text
        match = re.search(r"(rtsp://\S+)", text)
        if match is None:
            return ""
        return match.group(1).strip().strip("\"").strip("'")

    def _start_monitor_playback_from_url(self, rtsp_url: str) -> None:
        self.monitor_stream_url = rtsp_url
        with self.monitor_video_lock:
            self.monitor_video_running = True
            self.monitor_video_paused = False
            self.monitor_video_reopen = True
            self.monitor_last_autostart_url = rtsp_url
            self.monitor_last_autostart_ts = time.time()
        self._ensure_monitor_video_thread()
        self.monitor_play_button.config(state=tk.DISABLED)
        self.monitor_pause_button.config(state=tk.NORMAL)
        self.monitor_stop_button.config(state=tk.NORMAL)
        self._set_monitor_status(f"Playing stream: {rtsp_url}")

    def _is_ringbell_topic(self, topic: str) -> bool:
        ringbell_suffix = self.config_vars["topic.bell"].get().strip()
        if ringbell_suffix == "":
            return False

        expected_ringbell_topic = self._build_host_topic(ringbell_suffix)
        is_full_topic_match = (
            self._normalize_topic_for_match(topic)
            == self._normalize_topic_for_match(expected_ringbell_topic)
        )
        is_suffix_match = (
            self._topic_suffix_for_match(topic)
            == self._topic_suffix_for_match(ringbell_suffix)
        )
        return is_full_topic_match or is_suffix_match

    def _publish_ringbell_ack(self) -> tuple[list[str], list[str]]:
        publish_sent_topics: list[str] = []
        publish_failed_topics: list[str] = []

        if not self.mqtt_connected or self.mqtt_client is None:
            return publish_sent_topics, publish_failed_topics

        ack_suffix = self.config_vars["topic.sub_bell_ack"].get().strip()
        ack_topic_variants: list[str] = []

        candidate_topics: list[str] = [self._build_host_topic("ringbell_Ack")]
        if ack_suffix:
            candidate_topics.insert(0, self._build_host_topic(ack_suffix))

        seen_topics: set[str] = set()
        for topic_name in candidate_topics:
            variants = self._build_subscribe_variants(topic_name)
            if not variants:
                variants = [topic_name]
            for variant_name in variants:
                if variant_name not in seen_topics:
                    seen_topics.add(variant_name)
                    ack_topic_variants.append(variant_name)

        for topic_name in ack_topic_variants:
            publish_result = self.mqtt_client.publish(topic_name, "ack", qos=1)
            if getattr(publish_result, "rc", 1) == 0:
                publish_sent_topics.append(topic_name)
            else:
                publish_failed_topics.append(topic_name)

        return publish_sent_topics, publish_failed_topics

    def on_monitor_play(self) -> None:
        if not self.mqtt_connected or self.mqtt_client is None:
            messagebox.showwarning("Monitoring", "Connect MQTT first.")
            return

        host_name = self.config_vars["wifi.host"].get().strip()
        if host_name == "":
            messagebox.showwarning("Monitoring", "wifi.host is empty. Set host name in Configuration tab.")
            return

        start_suffix = self.config_vars["topic.sub_rtsp"].get().strip()
        ack_suffix = self.config_vars["topic.pub_rtsp_start"].get().strip()
        if start_suffix == "" or ack_suffix == "":
            messagebox.showwarning("Monitoring", "topic.sub_rtsp and topic.pub_rtsp_start must not be empty.")
            return

        start_topic = self._build_host_topic(start_suffix)
        ack_topic = self._build_host_topic(ack_suffix)
        start_topic_variants = self._build_subscribe_variants(start_topic)
        if not start_topic_variants:
            start_topic_variants = [start_topic]

        normalized_expected_ack = self._normalize_topic_for_match(ack_topic)
        if normalized_expected_ack not in self.monitor_subscribed_topics_normalized:
            messagebox.showwarning(
                "Monitoring",
                (
                    "Ack topic is not subscribed.\n\n"
                    f"Expected: {ack_topic}\n"
                    "Please ensure RTSP Start Ack topic is checked in Sub Topics and reconnect MQTT."
                ),
            )
            self._set_monitor_status(f"Ack topic not subscribed: {ack_topic}")
            return

        self.monitor_expected_ack_topic = ack_topic
        self.monitor_expected_ack_suffix = self._topic_suffix_for_match(ack_suffix)
        self.monitor_waiting_for_ack = True
        self._set_monitor_expected_ack(ack_topic)

        publish_failed_topics: list[str] = []
        publish_sent_topics: list[str] = []
        for topic_name in start_topic_variants:
            publish_result = self.mqtt_client.publish(topic_name, "play", qos=1)
            if getattr(publish_result, "rc", 1) == 0:
                publish_sent_topics.append(topic_name)
            else:
                publish_failed_topics.append(topic_name)

        if not publish_sent_topics:
            self.monitor_waiting_for_ack = False
            self.monitor_expected_ack_topic = ""
            self.monitor_expected_ack_suffix = ""
            self._set_monitor_expected_ack("")
            messagebox.showerror(
                "Monitoring MQTT",
                (
                    "Failed to publish RTSP start command.\n\n"
                    f"Tried topics: {', '.join(start_topic_variants)}"
                ),
            )
            return

        if publish_failed_topics:
            self._set_monitor_status(
                (
                    f"Published {', '.join(publish_sent_topics)}; waiting ack on {ack_topic} "
                    f"(failed: {', '.join(publish_failed_topics)})"
                )
            )
        else:
            self._set_monitor_status(f"Published {', '.join(publish_sent_topics)}; waiting ack on {ack_topic}")

    def on_monitor_pause(self) -> None:
        with self.monitor_video_lock:
            self.monitor_video_paused = True
        self.monitor_play_button.config(state=tk.NORMAL)
        self.monitor_pause_button.config(state=tk.DISABLED)
        self.monitor_stop_button.config(state=tk.NORMAL)
        self._set_monitor_status("Paused")

    def on_monitor_stop(self) -> None:
        stop_publish_sent: list[str] = []
        stop_publish_failed: list[str] = []

        if self.mqtt_connected and self.mqtt_client is not None:
            stop_suffix = self.config_vars["topic.sub_rtsp_stop"].get().strip()
            if stop_suffix:
                stop_topic = self._build_host_topic(stop_suffix)
                stop_topic_variants = self._build_subscribe_variants(stop_topic)
                if not stop_topic_variants:
                    stop_topic_variants = [stop_topic]

                for topic_name in stop_topic_variants:
                    publish_result = self.mqtt_client.publish(topic_name, "stop", qos=1)
                    if getattr(publish_result, "rc", 1) == 0:
                        stop_publish_sent.append(topic_name)
                    else:
                        stop_publish_failed.append(topic_name)

        with self.monitor_video_lock:
            self.monitor_video_running = False
            self.monitor_video_paused = False
            self.monitor_video_reopen = False
            self.monitor_stream_url = ""
            self.monitor_last_autostart_url = ""
            self.monitor_last_autostart_ts = 0.0
        self.monitor_waiting_for_ack = False
        self.monitor_expected_ack_topic = ""
        self.monitor_expected_ack_suffix = ""
        self._set_monitor_expected_ack("")
        self.monitor_video_stop_event.set()
        self._release_monitor_capture()
        self._clear_monitor_preview()
        self.monitor_play_button.config(state=tk.NORMAL)
        self.monitor_pause_button.config(state=tk.DISABLED)
        self.monitor_stop_button.config(state=tk.DISABLED)
        if stop_publish_sent and stop_publish_failed:
            self._set_monitor_status(
                f"Stopped; sent rtsp_stop on {', '.join(stop_publish_sent)} (failed: {', '.join(stop_publish_failed)})"
            )
        elif stop_publish_sent:
            self._set_monitor_status(f"Stopped; sent rtsp_stop on {', '.join(stop_publish_sent)}")
        elif stop_publish_failed:
            self._set_monitor_status(f"Stopped; failed to send rtsp_stop on {', '.join(stop_publish_failed)}")
        else:
            self._set_monitor_status("Stopped")

    def on_monitor_mqtt_connect(self) -> None:
        if self.mqtt_connected:
            self._set_monitor_status("MQTT already connected")
            return

        broker = self.monitor_mqtt_broker.get().strip()
        port_text = self.monitor_mqtt_port.get().strip()
        selected_topics = self._get_selected_monitor_sub_topics()

        if not broker:
            messagebox.showwarning("Monitoring", "MQTT broker is required.")
            return
        if not port_text.isdigit():
            messagebox.showwarning("Monitoring", "MQTT port must be numeric.")
            return
        if not selected_topics:
            messagebox.showwarning(
                "Monitoring",
                "Select at least one Sub Topic and ensure its value is set in Configuration tab.",
            )
            return

        self.monitor_subscribed_topics_normalized = set()

        try:
            import paho.mqtt.client as mqtt  # type: ignore
        except ImportError:
            messagebox.showerror("Monitoring", "Missing package: paho-mqtt. Install with: pip install paho-mqtt")
            return

        def mqtt_worker() -> None:
            try:
                client = mqtt.Client(protocol=mqtt.MQTTv311)
                self.mqtt_client = client

                def on_connect(_client, _userdata, _flags, reason_code, _properties=None):
                    if reason_code == 0:
                        self.mqtt_connected = True
                        self.root.after(0, lambda: self._subscribe_selected_monitor_topics(_client, broker, port_text))
                        self.root.after(0, lambda: self.monitor_mqtt_connect_button.config(state=tk.DISABLED))
                        self.root.after(0, lambda: self.monitor_mqtt_disconnect_button.config(state=tk.NORMAL))
                    else:
                        self.root.after(0, lambda: self._set_monitor_status(f"MQTT connect failed: rc={reason_code}"))
                        self.root.after(
                            0,
                            lambda: messagebox.showerror(
                                "Monitoring MQTT",
                                (
                                    f"Failed to connect MQTT (rc={reason_code}).\n\n"
                                    f"Broker: {broker}\nPort: {port_text}\nTopics: {', '.join(selected_topics)}\n\n"
                                    "Please verify Server IP/Port and try again."
                                ),
                            ),
                        )

                def on_message(_client, _userdata, msg):
                    payload = msg.payload.decode(errors="replace").strip()
                    self.root.after(0, lambda: self._set_monitor_last_rx(msg.topic, payload))
                    rtsp_url = self._extract_rtsp_url_from_payload(payload)
                    if rtsp_url:
                        self.root.after(
                            0,
                            lambda: self._set_status("Monitoring", "IN PROGRESS", f"RTSP URL received on {msg.topic}: {rtsp_url}"),
                        )
                    else:
                        self.root.after(0, lambda: self._set_monitor_status(f"MQTT rx: {msg.topic}"))

                    if self._is_ringbell_topic(msg.topic):
                        if rtsp_url == "":
                            self.root.after(0, lambda: self._set_monitor_status(f"Ringbell received on {msg.topic} without RTSP URL"))
                            return

                        ack_sent_topics, ack_failed_topics = self._publish_ringbell_ack()
                        with self.monitor_video_lock:
                            is_duplicate_restart = (
                                self.monitor_video_running
                                and self.monitor_stream_url.strip() == rtsp_url
                                and self.monitor_last_autostart_url == rtsp_url
                                and (time.time() - self.monitor_last_autostart_ts) < MONITOR_RINGBELL_DEDUP_SECONDS
                            )

                        if is_duplicate_restart:
                            self.root.after(
                                0,
                                lambda: self._set_monitor_status(
                                    f"Ringbell received; duplicate RTSP URL within {MONITOR_RINGBELL_DEDUP_SECONDS:.0f}s, skipping restart"
                                ),
                            )
                            return

                        if ack_sent_topics and ack_failed_topics:
                            self.root.after(
                                0,
                                lambda: self._set_monitor_status(
                                    (
                                        f"Ringbell received; sent ack on {', '.join(ack_sent_topics)} "
                                        f"(failed: {', '.join(ack_failed_topics)}); starting stream {rtsp_url}"
                                    )
                                ),
                            )
                        elif ack_sent_topics:
                            self.root.after(
                                0,
                                lambda: self._set_monitor_status(
                                    f"Ringbell received; sent ack on {', '.join(ack_sent_topics)}; starting stream {rtsp_url}"
                                ),
                            )
                        elif ack_failed_topics:
                            self.root.after(
                                0,
                                lambda: self._set_monitor_status(
                                    f"Ringbell received; failed ack on {', '.join(ack_failed_topics)}; starting stream {rtsp_url}"
                                ),
                            )
                        else:
                            self.root.after(0, lambda: self._set_monitor_status(f"Ringbell received; starting stream {rtsp_url}"))
                        self.root.after(0, lambda: self._start_monitor_playback_from_url(rtsp_url))
                        return

                    is_full_topic_match = (
                        self._normalize_topic_for_match(msg.topic)
                        == self._normalize_topic_for_match(self.monitor_expected_ack_topic)
                    )
                    is_suffix_match = (
                        self.monitor_expected_ack_suffix != ""
                        and self._topic_suffix_for_match(msg.topic) == self.monitor_expected_ack_suffix
                    )
                    if (
                        self.monitor_waiting_for_ack
                        and (is_full_topic_match or is_suffix_match)
                    ):
                        if rtsp_url == "":
                            self.root.after(0, lambda: self._set_monitor_status(f"Ack received on {msg.topic} without RTSP URL"))
                            return
                        self.monitor_waiting_for_ack = False
                        self.root.after(0, lambda: self._set_monitor_status(f"Ack received on {msg.topic}; starting stream {rtsp_url}"))
                        self.root.after(0, lambda: self._start_monitor_playback_from_url(rtsp_url))
                        return

                def on_disconnect(_client, _userdata, reason_code, _properties=None):
                    self.mqtt_connected = False
                    self.root.after(0, lambda: self._set_monitor_status(f"MQTT disconnected rc={reason_code}"))
                    self.root.after(0, lambda: self.monitor_mqtt_connect_button.config(state=tk.NORMAL))
                    self.root.after(0, lambda: self.monitor_mqtt_disconnect_button.config(state=tk.DISABLED))
                    if reason_code != 0:
                        self.root.after(
                            0,
                            lambda: messagebox.showwarning(
                                "Monitoring MQTT",
                                (
                                    f"MQTT disconnected unexpectedly (rc={reason_code}).\n\n"
                                    f"Broker: {broker}\nPort: {port_text}\nTopics: {', '.join(selected_topics)}\n\n"
                                    "You can enter a different Server IP/Port and reconnect."
                                ),
                            ),
                        )

                client.on_connect = on_connect
                client.on_message = on_message
                client.on_disconnect = on_disconnect
                client.connect(broker, int(port_text), keepalive=60)
                client.loop_forever()
            except Exception as exc:
                self.mqtt_connected = False
                self.root.after(0, lambda: self._set_monitor_status(f"MQTT error: {exc}"))
                self.root.after(
                    0,
                    lambda: messagebox.showerror(
                        "Monitoring MQTT",
                        (
                            f"Unable to connect to MQTT broker.\n\n"
                            f"Broker: {broker}\nPort: {port_text}\nTopics: {', '.join(selected_topics)}\n\n"
                            f"Error: {exc}\n\n"
                            "Please enter a valid Server IP/Port and retry."
                        ),
                    ),
                )
                self.root.after(0, lambda: self.monitor_mqtt_connect_button.config(state=tk.NORMAL))
                self.root.after(0, lambda: self.monitor_mqtt_disconnect_button.config(state=tk.DISABLED))
                traceback.print_exc()

        self._set_monitor_status("Starting MQTT...")
        self.mqtt_worker_thread = threading.Thread(target=mqtt_worker, daemon=True)
        self.mqtt_worker_thread.start()

    def _get_selected_monitor_sub_topics(self) -> list[str]:
        selected_topics: list[str] = []
        for key, _ in PUB_TOPIC_OPTIONS:
            if self.pub_topic_checks[key].get():
                topic_value = self.config_vars[key].get().strip()
                if topic_value:
                    selected_topics.extend(self._build_subscribe_variants(self._build_host_topic(topic_value)))
        deduplicated_topics: list[str] = []
        seen_topics: set[str] = set()
        for topic_name in selected_topics:
            if topic_name not in seen_topics:
                deduplicated_topics.append(topic_name)
                seen_topics.add(topic_name)
        return deduplicated_topics

    def _subscribe_selected_monitor_topics(self, client, broker: str, port_text: str) -> None:
        selected_topics = self._get_selected_monitor_sub_topics()
        if not selected_topics:
            self._set_monitor_status("No checked Sub Topics to subscribe")
            messagebox.showwarning(
                "Monitoring",
                "MQTT connected, but no checked Sub Topics are configured. Please select topics and reconnect.",
            )
            return

        subscribed: list[str] = []
        subscribed_normalized: set[str] = set()
        for topic_name in selected_topics:
            result = client.subscribe(topic_name, qos=1)
            if isinstance(result, tuple) and len(result) > 0 and result[0] == 0:
                subscribed.append(topic_name)
            subscribed_normalized.add(self._normalize_topic_for_match(topic_name))

        if not subscribed:
            self.monitor_subscribed_topics_normalized = set()
            self._set_monitor_status("Connected, but topic subscribe failed")
            messagebox.showerror(
                "Monitoring MQTT",
                (
                    f"Connected to MQTT {broker}:{port_text}, but failed to subscribe selected Sub Topics.\n\n"
                    f"Selected: {', '.join(selected_topics)}"
                ),
            )
            return

        self.monitor_subscribed_topics_normalized = subscribed_normalized

        topic_list = ", ".join(subscribed)
        self._set_monitor_status(f"Connected MQTT {broker}:{port_text}, subscribed {topic_list}")

    def on_monitor_mqtt_disconnect(self) -> None:
        if self.mqtt_client is not None:
            try:
                self.mqtt_client.disconnect()
                self.mqtt_client.loop_stop()
            except Exception:
                pass
        self.mqtt_client = None
        self.mqtt_connected = False
        self.monitor_subscribed_topics_normalized = set()
        self.monitor_mqtt_connect_button.config(state=tk.NORMAL)
        self.monitor_mqtt_disconnect_button.config(state=tk.DISABLED)
        self._set_monitor_status("MQTT disconnected")

    def _normalize_sd_path(self, path: str) -> str:
        cleaned = path.strip()
        if cleaned in ("", "/"):
            return "/"
        if not cleaned.startswith("/"):
            cleaned = "/" + cleaned
        while "//" in cleaned:
            cleaned = cleaned.replace("//", "/")
        return cleaned

    def _parse_dir_entries(self, response_text: str) -> list[tuple[str, bool, int]]:
        if "\x00" in response_text:
            items = [item.strip() for item in response_text.split("\x00") if item.strip()]
        else:
            items = [line.strip() for line in response_text.splitlines() if line.strip()]
        parsed_items: list[tuple[str, bool, int]] = []
        for item in items:
            if item.startswith("D:"):
                parsed_items.append((item[2:].strip().rstrip("/\\"), True, -1))
            elif item.startswith("F:"):
                file_payload = item[2:].strip().rstrip("/\\")
                file_name = file_payload
                file_size = -1
                separator = file_payload.rfind("|")
                if separator > 0:
                    file_name = file_payload[:separator].strip().rstrip("/\\")
                    file_size_text = file_payload[separator + 1:].strip()
                    if file_size_text.isdigit():
                        file_size = int(file_size_text)
                parsed_items.append((file_name, False, file_size))
            else:
                clean_item = item.strip().rstrip("/\\")
                parsed_items.append((clean_item, self._looks_like_directory_entry(item), -1))
        return parsed_items

    def _format_file_size(self, file_size: int) -> str:
        if file_size < 0:
            return ""
        if file_size < 1024:
            return f" ({file_size} B)"
        if file_size < (1024 * 1024):
            return f" ({file_size / 1024:.1f} KB)"
        return f" ({file_size / (1024 * 1024):.1f} MB)"

    def _is_directory_entry(self, name: str) -> bool:
        return name.endswith("/") or name.endswith("\\")

    def _looks_like_directory_entry(self, name: str) -> bool:
        stripped = name.strip().rstrip("/\\")
        if stripped == "":
            return False
        if self._is_directory_entry(name):
            return True
        return "." not in stripped

    def _join_sd_path(self, base: str, child: str) -> str:
        normalized_base = self._normalize_sd_path(base)
        clean_child = child.strip().strip("/\\")
        if clean_child == "":
            return normalized_base
        if normalized_base == "/":
            return "/" + clean_child
        return normalized_base + "/" + clean_child

    def _refresh_sd_listbox(self) -> None:
        self.sd_listbox.delete(0, tk.END)
        for name, is_directory, file_size in self.sd_entries:
            if is_directory:
                display = "[DIR] " + name
            else:
                display = "[FILE] " + name + self._format_file_size(file_size)
            self.sd_listbox.insert(tk.END, display)

    def _parse_config_response(self, response_text: str) -> dict[str, str]:
        sanitized = response_text.replace("\x00", "")
        sanitized = re.sub(r"[\x01-\x08\x0b\x0c\x0e-\x1f]", "", sanitized)

        parsed: dict[str, str] = {}
        for token in sanitized.split(";"):
            pair = token.strip()
            if not pair or "=" not in pair:
                continue
            key, value = pair.split("=", 1)
            key = key.strip()
            if key in self.config_vars:
                parsed[key] = value.strip()
        return parsed

    def _load_config_into_fields(self, response_text: str) -> int:
        parsed = self._parse_config_response(response_text)
        for key in CONFIG_KEYS:
            self.config_vars[key].set(parsed.get(key, ""))
        return len(parsed)

    def _build_cfgwrite_payload(self) -> str:
        entries: list[str] = []
        for key in CONFIG_KEYS:
            value = self.config_vars[key].get().strip()
            if value != "":
                entries.append(f"{key}={value}")

        if not entries:
            raise ValueError("Please enter at least one non-empty configuration value")
        return ";".join(entries)

    def _set_status(self, action: str, result: str, message: str) -> None:
        display_result = result
        if result == "PASS":
            display_result = "Success"
        elif result == "FAILED":
            display_result = "Fail"

        if result == "PASS" or result == "FAILED":
            self.status_text.set(f"Status: {display_result}")
        else:
            self.status_text.set("Status: ")
        if result == "PASS":
            self.status_label.config(fg=STATUS_COLOR_PASS)
        elif result == "FAILED":
            self.status_label.config(fg=STATUS_COLOR_FAILED)
        else:
            self.status_label.config(fg=STATUS_COLOR_DEFAULT)

        timestamp = datetime.now().strftime("%H:%M:%S")
        entry = f"[{timestamp}] {action} {display_result} - {message}"
        self.status_history.append(entry)
        if len(self.status_history) > 200:
            self.status_history = self.status_history[-200:]

        self._refresh_status_history_list()

    def _set_connected_ui_state(self, is_connected: bool) -> None:
        self.connected = is_connected

        self.connect_button.config(state=tk.DISABLED if is_connected else tk.NORMAL)
        self.disconnect_button.config(state=tk.NORMAL if is_connected else tk.DISABLED)

        dependent_state = tk.NORMAL if is_connected else tk.DISABLED
        self.read_config_button.config(state=dependent_state)
        self.update_button.config(state=dependent_state)
        self.clear_button.config(state=dependent_state)
        self.sd_browse_button.config(state=dependent_state)
        self.sd_up_button.config(state=dependent_state)
        # self.oat_start_button.config(state=dependent_state)  # Removed: OAT UI no longer present
        self.control_send_button.config(state=dependent_state)

        # OAT UI and status handling removed

    def _update_control_payload_state(self) -> None:
        selected_command = self.control_command.get().strip()
        needs_payload = selected_command in CONTROL_COMMANDS_WITH_PAYLOAD
        if needs_payload:
            self.control_payload_entry.config(state=tk.NORMAL)
            if selected_command == "CFGWRITE=":
                self.control_hint_text.set("Payload required. Example: wifi.ssid=MyWiFi;wifi.pass=12345678")
            elif selected_command == "PLAY":
                self.control_hint_text.set("Payload required. Example: doorBell.mp3")
            else:
                self.control_hint_text.set("Payload required")
        else:
            self.control_payload.set("")
            self.control_payload_entry.config(state=tk.DISABLED)
            self.control_hint_text.set("No payload needed")

    def on_control_command_changed(self, _event=None) -> None:
        self._update_control_payload_state()

    def on_send_control_command(self) -> None:
        self._set_status("Control", "IN PROGRESS", "validating command")
        if not self.connected:
            self._set_status("Control", "FAILED", "connect first")
            messagebox.showwarning("Control", "Click Connect first.")
            return

        selected_command = self.control_command.get().strip()
        payload = self.control_payload.get().strip()

        if selected_command == "":
            self._set_status("Control", "FAILED", "command is empty")
            messagebox.showwarning("Control", "Select a command.")
            return

        if selected_command in CONTROL_COMMANDS_WITH_PAYLOAD and payload == "":
            self._set_status("Control", "FAILED", "payload is empty")
            messagebox.showwarning("Control", "Payload is required for selected command.")
            return

        if selected_command == "PLAY":
            command = f"PLAY={payload}"
        elif selected_command.endswith("="):
            command = f"{selected_command}{payload}"
        else:
            command = selected_command

        self._set_status("Control", "IN PROGRESS", f"sending {command}")
        try:
            response = self._send_command(command, "Control")
        except socket.timeout:
            self._set_status("Control", "FAILED", "timeout while waiting for board")
            messagebox.showerror("Control", "No TCP response from board.")
            return
        except OSError as exc:
            self._set_status("Control", "FAILED", f"network error: {exc}")
            messagebox.showerror("Control", f"Network error: {exc}")
            return
        except ValueError as exc:
            self._set_status("Control", "FAILED", str(exc))
            messagebox.showwarning("Control", str(exc))
            return

        display_response = response if len(response) <= 200 else (response[:200] + "...")
        self.control_last_response_text.set(f"Last response: {display_response}")
        if response.strip().upper() == "NOK":
            self._set_status("Control", "FAILED", f"board response: {display_response}")
            messagebox.showwarning("Control", f"Board response: {response}")
        else:
            self._set_status("Control", "PASS", f"board response: {display_response}")


    def _get_network_settings(self) -> tuple[str, int, float, int]:
        ip = self.board_ip.get().strip()
        if not ip:
            raise ValueError("Please enter Board IP")

        return ip, DEFAULT_PORT, SOCKET_TIMEOUT_SECONDS, DEFAULT_RETRIES

    def _send_command(self, command: str, action_label: str) -> str:
        ip, port, timeout_seconds, retries = self._get_network_settings()

        payload = (command + "\n").encode("utf-8")
        last_timeout = None
        total_attempts = retries + 1

        for attempt in range(1, total_attempts + 1):
            self._set_status(action_label, "IN PROGRESS", f"attempt {attempt}/{total_attempts} (tcp)")
            try:
                with socket.create_connection((ip, port), timeout=timeout_seconds) as sock:
                    sock.settimeout(timeout_seconds)
                    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    sock.sendall(payload)
                    try:
                        sock.shutdown(socket.SHUT_WR)
                    except OSError:
                        pass
                    response_bytes = bytearray()
                    while True:
                        try:
                            chunk = sock.recv(MAX_RESPONSE_BYTES)
                            if not chunk:
                                break
                            response_bytes.extend(chunk)
                            if len(chunk) < MAX_RESPONSE_BYTES:
                                break
                        except OSError as exc:
                            if getattr(exc, "winerror", None) == 10054:
                                if response_bytes:
                                    break
                                raise socket.timeout("Connection reset before response data") from exc
                            raise

                    if len(response_bytes) == 0:
                        raise socket.timeout("Empty response from board")

                    return response_bytes.decode("utf-8", errors="replace").strip()
            except socket.timeout as exc:
                last_timeout = exc

        if last_timeout is not None:
            raise last_timeout
        raise socket.timeout("No response from board")

    def _send_binary_command(self, command: str, action_label: str) -> bytes:
        ip, port, timeout_seconds, retries = self._get_network_settings()

        payload = (command + "\n").encode("utf-8")
        last_timeout = None
        total_attempts = retries + 1

        for attempt in range(1, total_attempts + 1):
            self._set_status(action_label, "IN PROGRESS", f"attempt {attempt}/{total_attempts} (tcp)")
            try:
                with socket.create_connection((ip, port), timeout=timeout_seconds) as sock:
                    sock.settimeout(timeout_seconds)
                    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                    sock.sendall(payload)
                    try:
                        sock.shutdown(socket.SHUT_WR)
                    except OSError:
                        pass

                    response_bytes = bytearray()
                    while True:
                        try:
                            chunk = sock.recv(MAX_RESPONSE_BYTES)
                            if not chunk:
                                break
                            response_bytes.extend(chunk)
                            if len(chunk) < MAX_RESPONSE_BYTES:
                                break
                        except OSError as exc:
                            if getattr(exc, "winerror", None) == 10054:
                                if response_bytes:
                                    break
                                raise socket.timeout("Connection reset before response data") from exc
                            raise

                    return bytes(response_bytes)
            except socket.timeout as exc:
                last_timeout = exc

        if last_timeout is not None:
            raise last_timeout
        raise socket.timeout("No response from board")

    def _download_sd_file(self, sd_file_path: str) -> bytes:
        chunk_size = 1024
        offset = 0
        file_data = bytearray()

        while True:
            command = f"FREADR={sd_file_path}|{offset}|{chunk_size}"
            chunk = self._send_binary_command(command, "SD Read")

            if offset == 0 and chunk == b"NOK":
                raise ValueError("Board rejected file read command")

            if len(chunk) == 0:
                break

            file_data.extend(chunk)
            offset += len(chunk)

            if len(chunk) < chunk_size:
                break

        return bytes(file_data)

    def _preview_sd_file_with_opencv(self, sd_file_path: str) -> None:
        try:
            import cv2  # type: ignore
            import numpy as np  # type: ignore
        except ImportError:
            messagebox.showerror("OpenCV", "OpenCV is not installed. Please install: pip install opencv-python numpy")
            return

        file_data = self._download_sd_file(sd_file_path)
        if len(file_data) == 0:
            messagebox.showwarning("SD Preview", "Selected file is empty or could not be read.")
            return

        suffix = Path(sd_file_path).suffix.lower()
        image_exts = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
        video_exts = {".mp4", ".avi", ".mov", ".mkv", ".mjpg"}

        def try_imshow(window_title: str, frame_data) -> bool:
            try:
                cv2.imshow(window_title, frame_data)
                return True
            except cv2.error:
                return False

        if suffix in image_exts:
            frame = np.frombuffer(file_data, dtype=np.uint8)
            image = cv2.imdecode(frame, cv2.IMREAD_COLOR)
            if image is None:
                messagebox.showerror("SD Preview", "Failed to decode image.")
                return
            if not try_imshow(f"SD Preview: {Path(sd_file_path).name}", image):
                messagebox.showwarning("SD Preview", "OpenCV GUI backend is unavailable. Opening with default Windows app.")
                with tempfile.NamedTemporaryFile(delete=False, suffix=suffix if suffix else ".bin") as temp_file:
                    temp_file.write(file_data)
                    os.startfile(temp_file.name)
                return
            cv2.waitKey(0)
            cv2.destroyAllWindows()
            return

        temp_path = None
        keep_temp_file = False
        try:
            with tempfile.NamedTemporaryFile(delete=False, suffix=suffix if suffix else ".bin") as temp_file:
                temp_file.write(file_data)
                temp_path = temp_file.name

            if suffix in video_exts:
                capture = cv2.VideoCapture(temp_path)
                if not capture.isOpened():
                    messagebox.showerror("SD Preview", "Failed to open video stream.")
                    return

                window_title = f"SD Preview: {Path(sd_file_path).name}"
                while True:
                    ok, frame = capture.read()
                    if not ok:
                        break
                    if not try_imshow(window_title, frame):
                        capture.release()
                        cv2.destroyAllWindows()
                        messagebox.showwarning("SD Preview", "OpenCV GUI backend is unavailable. Opening with default Windows app.")
                        os.startfile(temp_path)
                        keep_temp_file = True
                        return
                    key = cv2.waitKey(30) & 0xFF
                    if key == 27 or key == ord('q'):
                        break

                capture.release()
                cv2.destroyAllWindows()
                return

            frame = np.frombuffer(file_data, dtype=np.uint8)
            image = cv2.imdecode(frame, cv2.IMREAD_COLOR)
            if image is not None:
                if not try_imshow(f"SD Preview: {Path(sd_file_path).name}", image):
                    messagebox.showwarning("SD Preview", "OpenCV GUI backend is unavailable. Opening with default Windows app.")
                    os.startfile(temp_path)
                    keep_temp_file = True
                    return
                cv2.waitKey(0)
                cv2.destroyAllWindows()
                return

            messagebox.showwarning("SD Preview", "Unsupported file type for preview.")
        finally:
            if temp_path is not None and not keep_temp_file:
                try:
                    Path(temp_path).unlink(missing_ok=True)
                except OSError:
                    pass

    def on_connect(self) -> None:
        self._set_status("Connect", "IN PROGRESS", "sending CFGREADWIFI")
        try:
            response = self._send_command("CFGREADWIFI", "Connect")
        except socket.timeout:
            self._set_connected_ui_state(False)
            self._set_status("Connect", "FAILED", "timeout while waiting for board")
            messagebox.showerror("Connect Error", "No TCP response from board. Check IP/Server Port and network.")
            return
        except OSError as exc:
            self._set_connected_ui_state(False)
            self._set_status("Connect", "FAILED", f"network error: {exc}")
            messagebox.showerror("Connect Error", f"Network error: {exc}")
            return
        except ValueError as exc:
            self._set_connected_ui_state(False)
            self._set_status("Connect", "FAILED", str(exc))
            messagebox.showwarning("Input Error", str(exc))
            return

        parsed = self._parse_config_response(response)
        for key in ("wifi.ssid", "wifi.pass", "wifi.host"):
            if key in parsed:
                self.config_vars[key].set(parsed[key])

        parsed_count = sum(1 for key in ("wifi.ssid", "wifi.pass", "wifi.host") if key in parsed)
        response_len = len(response)
        snippet = response[:120] if response else "<empty>"
        if parsed_count == 0:
            self._set_connected_ui_state(False)
            self._set_status("Connect", "FAILED", f"CFGREADWIFI bytes={response_len}, parsed=0, raw={snippet}")
            messagebox.showwarning("Connect", f"Board replied, but response format was not WiFi KV data.\nBytes: {response_len}\nRaw: {snippet}")
            return

        self._set_connected_ui_state(True)
        self._set_status("Connect", "PASS", f"WiFi loaded ({parsed_count} fields, {response_len} bytes)")

    def on_disconnect(self) -> None:
        self._set_connected_ui_state(False)
        self._set_status("Disconnect", "PASS", "disconnected")

    def on_read_config(self) -> None:
        self._set_status("Read Config", "IN PROGRESS", "sending CFGREAD")
        if not self.connected:
            self._set_status("Read Config", "FAILED", "connect first")
            messagebox.showwarning("Read Config", "Click Connect first.")
            return

        try:
            response = self._send_command("CFGREAD", "Read Config")
        except socket.timeout:
            self._set_status("Read Config", "FAILED", "timeout while waiting for board")
            messagebox.showerror("Read Config", "No TCP response from board during full config read.")
            return
        except OSError as exc:
            self._set_status("Read Config", "FAILED", f"network error: {exc}")
            messagebox.showerror("Read Config", f"Network error: {exc}")
            return
        except ValueError as exc:
            self._set_status("Read Config", "FAILED", str(exc))
            messagebox.showwarning("Read Config", str(exc))
            return

        parsed_count = self._load_config_into_fields(response)
        response_len = len(response)
        snippet = response[:120] if response else "<empty>"
        if parsed_count == 0:
            self._set_status("Read Config", "FAILED", f"CFGREAD bytes={response_len}, parsed=0, raw={snippet}")
            messagebox.showwarning("Read Config", f"Board replied, but response format was not config KV data.\nBytes: {response_len}\nRaw: {snippet}")
            return

        self._set_status("Read Config", "PASS", f"configuration loaded ({parsed_count} fields, {response_len} bytes)")

    def on_update(self) -> None:
        self._set_status("Update", "IN PROGRESS", "validating configuration")
        if not self.connected:
            self._set_status("Update", "FAILED", "connect first")
            messagebox.showwarning("Not Connected", "Click Connect first to load board configuration.")
            return

        try:
            payload = self._build_cfgwrite_payload()
            command = f"CFGWRITE={payload}"
            response = self._send_command(command, "Update")
        except socket.timeout:
            self._set_status("Update", "FAILED", "timeout while waiting for board")
            messagebox.showerror("Update Error", "No TCP response from board during update.")
            return
        except OSError as exc:
            self._set_status("Update", "FAILED", f"network error: {exc}")
            messagebox.showerror("Update Error", f"Network error: {exc}")
            return
        except ValueError as exc:
            self._set_status("Update", "FAILED", str(exc))
            messagebox.showwarning("Input Error", str(exc))
            return

        if response == "CFGWRITE:OK":
            self._set_status("Update", "PASS", "configuration updated on board")
            messagebox.showinfo("Update", "Configuration updated on board.")
        else:
            self._set_status("Update", "FAILED", f"board response: {response}")
            messagebox.showerror("Update", f"Board response: {response}")

    def on_clear(self) -> None:
        for key in CONFIG_KEYS:
            self.config_vars[key].set("")
        self._set_status("Clear", "PASS", "all configuration fields cleared")

    def on_sd_browse(self) -> None:
        self._browse_sd_path("SD Browse")

    def _browse_sd_path(self, action_name: str) -> None:
        self._set_status(action_name, "IN PROGRESS", "reading directory")
        path = self._normalize_sd_path(self.sd_path.get())
        self.sd_path.set(path)

        if not self.connected:
            self._set_status(action_name, "FAILED", "connect first")
            messagebox.showwarning("SD Explorer", "Click Connect first to browse SD card.")
            return

        command = "DIR" if path == "/" else f"DIR{path}"
        self._set_status(action_name, "IN PROGRESS", f"sending {command}")
        try:
            response = self._send_command(command, action_name)
        except socket.timeout:
            self._set_status(action_name, "FAILED", "timeout while reading directory")
            messagebox.showerror("SD Explorer", "Directory read timeout.")
            return
        except OSError as exc:
            self._set_status(action_name, "FAILED", f"network error: {exc}")
            messagebox.showerror("SD Explorer", f"Network error: {exc}")
            return
        except ValueError as exc:
            self._set_status(action_name, "FAILED", str(exc))
            messagebox.showwarning("SD Explorer", str(exc))
            return

        self.sd_entries = self._parse_dir_entries(response)
        self._refresh_sd_listbox()
        self._set_status(action_name, "PASS", f"{len(self.sd_entries)} item(s) at {path}")

    def on_sd_up(self) -> None:
        current = self._normalize_sd_path(self.sd_path.get())
        if current == "/":
            self._set_status("SD Up", "PASS", "already at root")
            return

        parts = [part for part in current.strip("/").split("/") if part]
        if len(parts) <= 1:
            new_path = "/"
        else:
            new_path = "/" + "/".join(parts[:-1])
        self.sd_path.set(new_path)
        self.on_sd_browse()

    def on_sd_item_open(self, event: tk.Event) -> None:
        index = self.sd_listbox.nearest(event.y)
        self.sd_listbox.selection_clear(0, tk.END)
        self.sd_listbox.selection_set(index)

        if index < 0 or index >= len(self.sd_entries):
            self._set_status("SD Open", "FAILED", "invalid selection")
            return

        selected_name, is_directory, _ = self.sd_entries[index]
        if not is_directory:
            full_path = self._join_sd_path(self.sd_path.get(), selected_name)
            self._set_status("SD Open", "IN PROGRESS", f"previewing: {full_path}")
            try:
                self._preview_sd_file_with_opencv(full_path)
                self._set_status("SD Open", "PASS", f"previewed: {selected_name}")
            except socket.timeout:
                self._set_status("SD Open", "FAILED", "timeout while reading file")
                messagebox.showerror("SD Preview", "Timeout while reading SD file from board.")
            except OSError as exc:
                self._set_status("SD Open", "FAILED", f"network error: {exc}")
                messagebox.showerror("SD Preview", f"Network error: {exc}")
            except ValueError as exc:
                self._set_status("SD Open", "FAILED", str(exc))
                messagebox.showerror("SD Preview", str(exc))
            return

        folder_name = selected_name.strip().rstrip("/\\")
        if folder_name.startswith("/"):
            folder_name = folder_name.lstrip("/")

        next_path = self._join_sd_path(self.sd_path.get(), folder_name)
        self.sd_path.set(self._normalize_sd_path(next_path))

        self.sd_entries = []
        self._refresh_sd_listbox()

        self._set_status("SD Open", "IN PROGRESS", f"Opened: {self.sd_path.get()}")
        self._browse_sd_path("SD Open")

    def on_export_log(self) -> None:
        self._set_status("Export Log", "IN PROGRESS", "preparing log file")
        if not self.status_history:
            self._set_status("Export Log", "FAILED", "no history entries to export")
            messagebox.showwarning("Export Log", "No status history available to export.")
            return

        default_name = f"amb82_status_log_{datetime.now().strftime('%Y%m%d_%H%M%S')}.txt"
        save_path = filedialog.asksaveasfilename(
            title="Save Status Log",
            defaultextension=".txt",
            initialfile=default_name,
            filetypes=[("Text Files", "*.txt"), ("All Files", "*.*")],
        )

        if not save_path:
            self._set_status("Export Log", "FAILED", "export cancelled")
            return

        try:
            output_path = Path(save_path)
            output_path.write_text("\n".join(self.status_history) + "\n", encoding="utf-8")
        except OSError as exc:
            self._set_status("Export Log", "FAILED", f"file write error: {exc}")
            messagebox.showerror("Export Log", f"Failed to save log: {exc}")
            return

        self._set_status("Export Log", "PASS", f"saved to {output_path.name}")
        messagebox.showinfo("Export Log", f"Status history saved to:\n{output_path}")

    def on_close(self) -> None:
        self.on_monitor_stop()
        self.on_monitor_mqtt_disconnect()
        self._set_status("Close", "PASS", "application closing")
        self.root.after(80, self.root.destroy)


def main() -> None:
    root = tk.Tk()
    app = Amb82ConfiguratorApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
