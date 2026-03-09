import socket
import tkinter as tk
import re
import os
import tempfile
from datetime import datetime
from pathlib import Path
from tkinter import filedialog
from tkinter import messagebox


DEFAULT_PORT = 4505
SOCKET_TIMEOUT_SECONDS = 5.0
DEFAULT_RETRIES = 2
MAX_RESPONSE_BYTES = 4096

STATUS_COLOR_PASS = "#0f7a2a"
STATUS_COLOR_FAILED = "#b00020"
STATUS_COLOR_DEFAULT = "#2b2b2b"
GUI_BG_COLOR = "#66cdaa"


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
        ("topic.sub_rtsp", "Sub Play RTSP"),
        ("topic.pub_rtsp_start", "Pub RTSP Start"),
        ("topic.sub_rtsp_stop", "Sub RTSP Stop"),
        ("topic.pub_rtsp_stop_ack", "Pub RTSP Stop Ack"),
        ("topic.sub_bell_ack", "Sub Doorbell Ack"),
        ("topic.will", "Will Topic"),
    ],
}

DEFAULT_CONFIG_VALUES = {
    "wifi.ssid": "",
    "wifi.pass": "",
    "wifi.host": "",
    "mqtt.server": "",
    "mqtt.port": "1883",
    "mqtt.client": "",
    "mqtt.willmsg": "offline",
    "mqtt.initmsg": "",
    "topic.bell": "",
    "topic.sub_rtsp": "",
    "topic.pub_rtsp_start": "",
    "topic.sub_rtsp_stop": "",
    "topic.pub_rtsp_stop_ack": "",
    "topic.sub_bell_ack": "",
    "topic.will": "",
}

CONFIG_KEYS = list(DEFAULT_CONFIG_VALUES.keys())

PUB_TOPIC_OPTIONS = [
    ("topic.bell", "Bell"),
    ("topic.pub_rtsp_start", "Pub RTSP Start"),
    ("topic.pub_rtsp_stop_ack", "Pub RTSP Stop Ack"),
    ("topic.will", "Will Topic"),
]

SUB_TOPIC_OPTIONS = [
    ("topic.sub_rtsp", "Sub Play RTSP"),
    ("topic.sub_rtsp_stop", "Sub RTSP Stop"),
    ("topic.sub_bell_ack", "Sub Doorbell Ack"),
]


class Amb82ConfiguratorApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("AMB82 User Configuration Tool (TCP)")
        self.root.geometry("980x740")
        self.root.configure(bg=GUI_BG_COLOR)

        self.board_ip = tk.StringVar(value="192.168.12.103")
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
        self.connected = False

        self._build_ui()

    def _build_ui(self) -> None:
        top = tk.LabelFrame(self.root, text="Client to connect", padx=10, pady=10, bg=GUI_BG_COLOR)
        top.pack(fill=tk.X, padx=10, pady=(10, 0))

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


        config_section = tk.Frame(self.root, padx=10, pady=2, bg=GUI_BG_COLOR)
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

        lower_content_row = tk.Frame(config_section, bg=GUI_BG_COLOR)
        lower_content_row.pack(fill=tk.BOTH, expand=True, pady=(8, 0))
        lower_content_row.grid_columnconfigure(0, weight=1)
        lower_content_row.grid_columnconfigure(1, weight=1)

        sd_container = tk.Frame(lower_content_row, bg=GUI_BG_COLOR)
        sd_container.grid(row=0, column=0, padx=(0, 6), sticky="nsew")
        history_container = tk.Frame(lower_content_row, bg=GUI_BG_COLOR)
        history_container.grid(row=0, column=1, padx=(6, 0), sticky="nsew")

        self._build_sd_explorer(sd_container)
        self._build_status_history(history_container)

        buttons = tk.Frame(self.root, padx=10, pady=6, bg=GUI_BG_COLOR)
        buttons.pack(fill=tk.X)

        self.export_log_button = tk.Button(buttons, text="Export Log", width=12, command=self.on_export_log)
        self.export_log_button.pack(side=tk.LEFT, padx=(0, 8))
        self.close_button = tk.Button(buttons, text="Close", width=12, command=self.on_close)
        self.close_button.pack(side=tk.RIGHT)

        self._set_connected_ui_state(False)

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
        history_frame = tk.LabelFrame(parent, text="Status History (latest 10)", padx=8, pady=8, bg=GUI_BG_COLOR)
        history_frame.pack(fill=tk.BOTH, expand=True)
        self.status_history_list = tk.Listbox(history_frame, height=10)
        self.status_history_list.pack(fill=tk.BOTH, expand=True)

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
        if len(self.status_history) > 10:
            self.status_history = self.status_history[-10:]

        self.status_history_list.delete(0, tk.END)
        for item in self.status_history:
            self.status_history_list.insert(tk.END, item)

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
        self._set_status("Close", "PASS", "application closing")
        self.root.after(80, self.root.destroy)


def main() -> None:
    root = tk.Tk()
    app = Amb82ConfiguratorApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
