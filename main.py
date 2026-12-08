
import sys
import os
import zipfile
import subprocess
import csv
import re
import time
import ctypes
from ctypes import wintypes
from pathlib import Path

from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout,
    QHBoxLayout, QLabel, QPushButton, QFileDialog,
    QListWidget, QFrame, QMessageBox, QTabWidget
)
from PySide6.QtCore import Qt, QThread, Signal, QTimer
from PySide6.QtGui import QFont


SDK = Path(r"C:\Users\Home\AppData\Local\Android\Sdk")
ADB = SDK / "platform-tools" / "adb.exe"
AVD_NAME = "DimaDroid"


# Встраивание окна Android Emulator в область Qt.
user32 = ctypes.windll.user32
GWL_STYLE = -16
WS_CHILD = 0x40000000
WS_VISIBLE = 0x10000000
WS_POPUP = 0x80000000
WS_CAPTION = 0x00C00000
WS_THICKFRAME = 0x00040000
WS_MINIMIZEBOX = 0x00020000
WS_MAXIMIZEBOX = 0x00010000
WS_SYSMENU = 0x00080000
SWP_NOZORDER = 0x0004
SWP_FRAMECHANGED = 0x0020

# Явно задаём типы WinAPI, чтобы HWND не обрезался в 64-битной Windows.
user32.IsWindow.argtypes = [wintypes.HWND]
user32.IsWindow.restype = wintypes.BOOL
user32.IsWindowVisible.argtypes = [wintypes.HWND]
user32.IsWindowVisible.restype = wintypes.BOOL
user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowTextW.restype = ctypes.c_int
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.GetWindowThreadProcessId.restype = wintypes.DWORD
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.ShowWindow.restype = wintypes.BOOL
SW_RESTORE = 9
user32.SetParent.argtypes = [wintypes.HWND, wintypes.HWND]
user32.SetParent.restype = wintypes.HWND
user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowPos.argtypes = [
    wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
    ctypes.c_int, ctypes.c_int, wintypes.UINT
]
user32.SetWindowPos.restype = wintypes.BOOL


def find_emulator_window(app_hwnd=None):
    # Ищем окно по PID настоящих процессов Android Emulator/QEMU,
    # а не по заголовку: он зависит от версии эмулятора.
    process_ids = set()
    try:
        result = subprocess.run(
            ["tasklist", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            timeout=10,
            creationflags=subprocess.CREATE_NO_WINDOW
        )
        for row in csv.reader(result.stdout.splitlines()):
            if len(row) >= 2 and row[0].lower() in (
                "emulator.exe",
                "qemu-system-x86_64.exe"
            ):
                try:
                    process_ids.add(int(row[1].replace(",", "")))
                except ValueError:
                    pass
    except Exception:
        return None

    if not process_ids:
        return None

    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def callback(hwnd, _):
        if app_hwnd and int(hwnd) == app_hwnd:
            return True
        if not user32.IsWindowVisible(hwnd):
            return True

        owner_pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner_pid))
        if owner_pid.value not in process_ids:
            return True

        length = user32.GetWindowTextLengthW(hwnd)
        title = ctypes.create_unicode_buffer(max(1, length + 1))
        if length:
            user32.GetWindowTextW(hwnd, title, length + 1)

        # Предпочитаем окно с заголовком, но принимаем и пустой заголовок:
        # некоторые версии Android Emulator именно так создают окно QEMU.
        priority = 0 if title.value.strip() else 1
        found.append((priority, int(hwnd)))
        return True

    user32.EnumWindows(callback, 0)
    if not found:
        return None
    found.sort(key=lambda item: item[0])
    return found[0][1]

def find_aapt():
    build_tools = SDK / "build-tools"

    if not build_tools.exists():
        return None

    versions = sorted(
        build_tools.iterdir(),
        reverse=True
    )

    for version in versions:
        aapt = version / "aapt.exe"

        if aapt.exists():
            return aapt

    return None


def find_emulator():
    candidates = [
        SDK / "emulator" / "emulator.exe",
        SDK / "tools" / "emulator.exe"
    ]

    for candidate in candidates:
        if candidate.exists():
            return candidate

    return None


class EmulatorWorker(QThread):
    status = Signal(str, str)
    finished_ok = Signal(str)
    failed = Signal(str)

    def run(self):
        try:
            if not ADB.exists():
                raise FileNotFoundError(
                    f"Не найден adb.exe:\n{ADB}"
                )

            emulator = find_emulator()

            if not emulator:
                raise FileNotFoundError(
                    "Не найден emulator.exe.\n"
                    "Проверь установку Android Emulator в SDK Manager."
                )

            self.status.emit(
                "Проверка эмулятора...",
                "Проверяем запущенные устройства"
            )

            subprocess.run(
                [str(ADB), "start-server"],
                capture_output=True,
                text=True,
                timeout=30,
                creationflags=subprocess.CREATE_NO_WINDOW
            )

            devices_result = subprocess.run(
                [str(ADB), "devices"],
                capture_output=True,
                text=True,
                timeout=30,
                creationflags=subprocess.CREATE_NO_WINDOW
            )

            serial = None

            for line in devices_result.stdout.splitlines():
                parts = line.split()

                if (
                    len(parts) >= 2
                    and parts[1] == "device"
                    and parts[0].startswith("emulator-")
                ):
                    serial = parts[0]
                    break

            if serial is None:
                self.status.emit(
                    "Запуск Android...",
                    f"Открываем виртуальный телефон {AVD_NAME}"
                )

                subprocess.Popen(
                    [
                        str(emulator),
                        "-avd",
                        AVD_NAME
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=subprocess.CREATE_NO_WINDOW
                )

                self.status.emit(
                    "Загрузка Android...",
                    "Первый запуск может занять несколько минут"
                )

            else:
                self.status.emit(
                    "Эмулятор уже открыт",
                    f"Устройство: {serial}"
                )

            deadline = time.time() + 300
            serial = None

            while time.time() < deadline:
                devices_result = subprocess.run(
                    [str(ADB), "devices"],
                    capture_output=True,
                    text=True,
                    timeout=15,
                    creationflags=subprocess.CREATE_NO_WINDOW
                )

                for line in devices_result.stdout.splitlines():
                    parts = line.split()

                    if (
                        len(parts) >= 2
                        and parts[1] == "device"
                        and parts[0].startswith("emulator-")
                    ):
                        serial = parts[0]
                        break

                if serial:
                    boot_result = subprocess.run(
                        [
                            str(ADB), "-s", serial,
                            "shell", "getprop", "sys.boot_completed"
                        ],
                        capture_output=True,
                        text=True,
                        timeout=15,
                        creationflags=subprocess.CREATE_NO_WINDOW
                    )

                    if boot_result.stdout.strip() == "1":
                        self.finished_ok.emit(serial)
                        return

                time.sleep(3)

            raise TimeoutError(
                "Android не загрузился за 5 минут.\n"
                "Проверь окно эмулятора."
            )

        except Exception as error:
            self.failed.emit(str(error))


class DimaDroid(QMainWindow):

    def __init__(self):
        super().__init__()

        self.setWindowTitle("DimaDroid")
        self.resize(1100, 700)
        self.setMinimumSize(850, 550)

        self.apk_files = []
        self.device_serial = None
        self.worker = None
        self.pending_apk_path = None
        self.emulator_hwnd = None
        self.embed_attempts = 0
        self.embed_timer = QTimer(self)
        self.embed_timer.setInterval(500)
        self.embed_timer.timeout.connect(self.try_embed_emulator)

        self.setStyleSheet("""
            QMainWindow, QWidget {
                background: #101319;
                color: #eeeeee;
                font-family: Segoe UI;
            }

            QFrame#sidebar {
                background: #171c24;
                border-right: 1px solid #292f3a;
            }

            QPushButton {
                background: #252d39;
                border: none;
                border-radius: 8px;
                padding: 12px;
                color: white;
                font-size: 14px;
            }

            QPushButton:hover {
                background: #354354;
            }

            QPushButton#primary {
                background: #38b879;
                color: #071c12;
                font-weight: bold;
            }

            QPushButton#primary:hover {
                background: #50d28e;
            }

            QListWidget {
                background: #171c24;
                border: 1px solid #303846;
                border-radius: 8px;
                padding: 8px;
            }
        """)

        self.build_ui()

    def build_ui(self):
        central = QWidget()
        self.setCentralWidget(central)

        main = QHBoxLayout(central)
        main.setContentsMargins(0, 0, 0, 0)
        main.setSpacing(0)

        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(230)

        side = QVBoxLayout(sidebar)
        side.setContentsMargins(18, 25, 18, 20)

        logo = QLabel("📱 DimaDroid")
        logo.setFont(QFont("Segoe UI", 19, QFont.Bold))
        side.addWidget(logo)
        side.addSpacing(35)

        self.home_btn = QPushButton("⌂   Главная")
        self.apps_btn = QPushButton("▣   Приложения")
        self.settings_btn = QPushButton("⚙   Настройки")
        side.addWidget(self.home_btn)
        side.addWidget(self.apps_btn)
        side.addWidget(self.settings_btn)
        side.addStretch()

        version = QLabel("DimaDroid v0.3.0")
        version.setStyleSheet("color: #778394;")
        side.addWidget(version)
        main.addWidget(sidebar)

        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True)
        self.tabs.setStyleSheet("""
            QTabWidget::pane {
                border: 0;
                background: #101319;
            }
            QTabBar::tab {
                background: #171c24;
                color: #aeb8c6;
                padding: 11px 22px;
                margin-right: 5px;
                border-top-left-radius: 8px;
                border-top-right-radius: 8px;
            }
            QTabBar::tab:selected {
                background: #252d39;
                color: white;
            }
        """)
        main.addWidget(self.tabs, 1)

        # Вкладка с управлением APK.
        home_tab = QWidget()
        layout = QVBoxLayout(home_tab)
        layout.setContentsMargins(30, 25, 30, 25)
        layout.setSpacing(18)

        title = QLabel("DimaDroid")
        title.setFont(QFont("Segoe UI", 25, QFont.Bold))
        layout.addWidget(title)

        subtitle = QLabel("Локальный запуск Android-приложений")
        subtitle.setStyleSheet("color: #8995a5;")
        layout.addWidget(subtitle)

        self.connect_btn = QPushButton("↻   Запустить / подключить Android")
        self.connect_btn.clicked.connect(self.check_adb)
        layout.addWidget(self.connect_btn)

        apk_title = QLabel("Мои APK")
        apk_title.setFont(QFont("Segoe UI", 17, QFont.Bold))
        layout.addWidget(apk_title)

        self.apk_list = QListWidget()
        self.apk_list.setMaximumHeight(180)
        self.apk_list.currentRowChanged.connect(self.update_launch_button)
        layout.addWidget(self.apk_list)

        buttons = QHBoxLayout()
        upload = QPushButton("+   Добавить APK")
        upload.setObjectName("primary")
        upload.clicked.connect(self.add_apk)

        self.launch = QPushButton("▶   Установить и запустить")
        self.launch.setEnabled(False)
        self.launch.clicked.connect(self.install_and_launch)
        buttons.addWidget(upload)
        buttons.addWidget(self.launch)
        layout.addLayout(buttons)
        layout.addStretch()

        self.tabs.addTab(home_tab, "Главная")

        # Отдельная вкладка для полноценного окна эмулятора.
        android_tab = QWidget()
        android_layout = QVBoxLayout(android_tab)
        android_layout.setContentsMargins(18, 18, 18, 18)
        android_layout.setSpacing(10)

        android_header = QLabel("Android — эмулятор")
        android_header.setFont(QFont("Segoe UI", 20, QFont.Bold))
        android_layout.addWidget(android_header)

        self.screen_status = QLabel("Эмулятор не запущен")
        self.screen_status.setFont(QFont("Segoe UI", 12, QFont.Bold))
        self.connection_info = QLabel("Нажми «Запустить / подключить Android» на вкладке «Главная»")
        self.connection_info.setStyleSheet("color: #8490a0;")
        android_layout.addWidget(self.screen_status)
        android_layout.addWidget(self.connection_info)

        self.screen_container = QFrame()
        self.screen_container.setObjectName("emulatorHost")
        self.screen_container.setStyleSheet("""
            QFrame#emulatorHost {
                background: #090c11;
                border: 1px solid #303846;
                border-radius: 10px;
            }
        """)
        self.screen_container.setMinimumSize(500, 350)
        self.screen_container.setAttribute(Qt.WA_NativeWindow, True)
        host_layout = QVBoxLayout(self.screen_container)
        host_layout.setContentsMargins(0, 0, 0, 0)

        phone = QLabel("📱")
        phone.setFont(QFont("Segoe UI", 48))
        phone.setAlignment(Qt.AlignCenter)
        host_layout.addWidget(phone)
        self.placeholder_widgets = [phone]

        android_layout.addWidget(self.screen_container, 1)
        self.tabs.addTab(android_tab, "Android")

        self.home_btn.clicked.connect(lambda: self.tabs.setCurrentIndex(0))
        self.apps_btn.clicked.connect(lambda: self.tabs.setCurrentIndex(0))
        self.settings_btn.clicked.connect(lambda: self.tabs.setCurrentIndex(1))

    def run_adb(self, arguments, timeout=30):
        if not ADB.exists():
            raise FileNotFoundError(
                f"Не найден adb.exe:\n{ADB}"
            )

        result = subprocess.run(
            [str(ADB)] + arguments,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            creationflags=subprocess.CREATE_NO_WINDOW
        )

        if result.returncode != 0:
            raise RuntimeError(
                result.stderr.strip()
                or result.stdout.strip()
                or "ADB вернул ошибку."
            )

        return result.stdout.strip()

    def check_adb(self):
        if self.worker and self.worker.isRunning():
            return

        self.connect_btn.setEnabled(False)
        self.launch.setEnabled(False)

        self.screen_status.setStyleSheet("color: white;")
        self.screen_status.setText("Подготовка Android...")
        self.connection_info.setText(
            "Проверяем и запускаем эмулятор автоматически"
        )

        self.worker = EmulatorWorker()
        self.worker.status.connect(self.on_worker_status)
        self.worker.finished_ok.connect(self.on_worker_success)
        self.worker.failed.connect(self.on_worker_error)
        self.worker.start()

    def on_worker_status(self, title, info):
        self.screen_status.setText(title)
        self.connection_info.setText(info)

    def on_worker_success(self, serial):
        self.device_serial = serial

        self.screen_status.setText("Android подключён!")
        self.screen_status.setStyleSheet(
            "color: #50d28e;"
        )
        self.connection_info.setText(
            f"Устройство: {serial}"
        )

        self.connect_btn.setEnabled(True)
        self.update_launch_button()
        self.tabs.setCurrentIndex(1)
        self.start_embedding()

        if self.pending_apk_path:
            apk_path = self.pending_apk_path
            self.pending_apk_path = None
            QTimer.singleShot(300, lambda p=apk_path: self.install_apk(p))

    def start_embedding(self):
        self.emulator_hwnd = None
        self.embed_attempts = 0
        self.screen_status.setText("Подключаем экран Android...")
        self.connection_info.setText("Ищем окно эмулятора")
        self.embed_timer.start()

    def try_embed_emulator(self):
        if self.emulator_hwnd and user32.IsWindow(self.emulator_hwnd):
            self.resize_embedded_window()
            self.embed_timer.stop()
            return

        # Исключаем собственное окно приложения из поиска эмулятора.
        hwnd = find_emulator_window(int(self.winId()))
        self.embed_attempts += 1

        if hwnd:
            try:
                parent_hwnd = int(self.screen_container.winId())

                user32.SetParent(hwnd, parent_hwnd)
                user32.ShowWindow(hwnd, SW_RESTORE)

                get_style = user32.GetWindowLongPtrW
                set_style = user32.SetWindowLongPtrW
                style = get_style(hwnd, GWL_STYLE)

                style = (style | WS_CHILD | WS_VISIBLE) & ~(
                    WS_POPUP | WS_CAPTION | WS_THICKFRAME
                    | WS_MINIMIZEBOX | WS_MAXIMIZEBOX | WS_SYSMENU
                )
                set_style(hwnd, GWL_STYLE, style)

                self.emulator_hwnd = hwnd

                for widget in self.placeholder_widgets:
                    widget.hide()

                self.resize_embedded_window()
                self.embed_timer.stop()
                self.screen_status.setText("Android встроен")
                self.connection_info.setText("Эмулятор работает внутри DimaDroid")
            except Exception as error:
                self.embed_timer.stop()
                self.screen_status.setText("Не удалось встроить Android")
                self.connection_info.setText(str(error))
            return

        if self.embed_attempts >= 40:
            self.embed_timer.stop()
            self.screen_status.setText("Окно эмулятора не найдено")
            self.connection_info.setText(
                "Android работает, но его окно не удалось встроить."
            )

    def resize_embedded_window(self):
        if not self.emulator_hwnd or not user32.IsWindow(self.emulator_hwnd):
            return

        rect = self.screen_container.rect()
        user32.SetWindowPos(
            self.emulator_hwnd,
            0,
            1,
            1,
            max(1, rect.width() - 2),
            max(1, rect.height() - 2),
            SWP_NOZORDER | SWP_FRAMECHANGED
        )

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.resize_embedded_window()

    def on_worker_error(self, error):
        self.device_serial = None

        self.screen_status.setText("Ошибка запуска Android")
        self.screen_status.setStyleSheet(
            "color: #ff7777;"
        )
        self.connection_info.setText(error)

        self.connect_btn.setEnabled(True)
        self.launch.setEnabled(False)

        QMessageBox.critical(
            self,
            "DimaDroid",
            error
        )

    def open_apk_from_explorer(self, path):
        path = os.path.abspath(path)

        if not os.path.isfile(path):
            QMessageBox.warning(
                self,
                "DimaDroid",
                f"Файл не найден:\n{path}"
            )
            return

        if not path.lower().endswith(".apk"):
            QMessageBox.warning(
                self,
                "DimaDroid",
                "DimaDroid принимает APK-файлы."
            )
            return

        try:
            with zipfile.ZipFile(path, "r") as apk:
                names = apk.namelist()

                if "AndroidManifest.xml" not in names:
                    raise ValueError("Не найден AndroidManifest.xml")

                if not any(
                    name == "classes.dex"
                    or re.fullmatch(r"classes\d+\.dex", name)
                    for name in names
                ):
                    raise ValueError("Не найден classes.dex")

        except (zipfile.BadZipFile, ValueError, OSError) as error:
            QMessageBox.warning(
                self,
                "Ошибка APK",
                f"Не удалось проверить APK:\n{error}"
            )
            return

        if path not in self.apk_files:
            self.apk_files.append(path)
            name = os.path.basename(path)
            size = os.path.getsize(path) / (1024 * 1024)
            self.apk_list.addItem(
                f"📦 {name} ({size:.1f} MB)"
            )

        self.apk_list.setCurrentRow(self.apk_files.index(path))
        self.pending_apk_path = path
        self.screen_status.setText("Подготовка APK...")
        self.connection_info.setText(
            f"Получен файл из Проводника: {os.path.basename(path)}"
        )

        if self.device_serial:
            self.pending_apk_path = None
            self.install_apk(path)
        else:
            self.check_adb()

    def add_apk(self):
        dialog = QFileDialog(
            self,
            "Выбрать Android-приложение"
        )
        dialog.setFileMode(QFileDialog.ExistingFile)
        dialog.setNameFilter("Android APK (*.apk)")
        dialog.setLabelText(
            QFileDialog.Accept,
            "Открыть APK"
        )

        if dialog.exec() != QFileDialog.Accepted:
            return

        selected = dialog.selectedFiles()
        if not selected:
            return

        path = selected[0]

        try:
            with zipfile.ZipFile(path, "r") as apk:
                names = apk.namelist()

                if "AndroidManifest.xml" not in names:
                    raise ValueError(
                        "Не найден AndroidManifest.xml"
                    )

                if not any(
                    name == "classes.dex"
                    or re.fullmatch(r"classes\d+\.dex", name)
                    for name in names
                ):
                    raise ValueError(
                        "Не найден classes.dex"
                    )

        except (
            zipfile.BadZipFile,
            ValueError,
            OSError
        ) as error:
            QMessageBox.warning(
                self,
                "Ошибка APK",
                f"Не удалось проверить APK:\n{error}"
            )
            return

        if path not in self.apk_files:
            self.apk_files.append(path)

            name = os.path.basename(path)
            size = os.path.getsize(path) / (1024 * 1024)

            self.apk_list.addItem(
                f"📦 {name} ({size:.1f} MB)"
            )

        self.pending_apk_path = path

        if self.device_serial:
            self.pending_apk_path = None
            self.install_apk(path)
        else:
            self.check_adb()

    def update_launch_button(self, *args):
        selected = (
            0 <= self.apk_list.currentRow() < len(self.apk_files)
        )

        self.launch.setEnabled(
            selected and self.device_serial is not None
        )

    def get_package_name(self, apk_path):
        aapt = find_aapt()

        if not aapt:
            raise FileNotFoundError(
                "Не найден aapt.exe.\n"
                "Установи Android SDK Build-Tools "
                "через SDK Manager → SDK Tools."
            )

        result = subprocess.run(
            [
                str(aapt),
                "dump",
                "badging",
                apk_path
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            creationflags=subprocess.CREATE_NO_WINDOW
        )

        match = re.search(
            r"^package: name='([^']+)'",
            result.stdout,
            re.MULTILINE
        )

        if not match:
            raise RuntimeError(
                "Не удалось определить пакет APK:\n"
                + result.stderr
            )

        return match.group(1)

    def install_and_launch(self):
        row = self.apk_list.currentRow()

        if row < 0 or row >= len(self.apk_files):
            return

        if not self.device_serial:
            QMessageBox.warning(
                self,
                "DimaDroid",
                "Сначала подключи Android."
            )
            return

        self.install_apk(self.apk_files[row])

    def install_apk(self, apk_path):
        if not self.device_serial:
            self.pending_apk_path = apk_path
            self.check_adb()
            return

        self.launch.setEnabled(False)
        self.screen_status.setStyleSheet("color: white;")
        self.screen_status.setText("Установка приложения...")
        self.connection_info.setText(
            f"Устанавливаем: {os.path.basename(apk_path)}"
        )

        QApplication.processEvents()

        try:
            self.run_adb(
                [
                    "-s",
                    self.device_serial,
                    "install",
                    "-r",
                    apk_path
                ],
                timeout=180
            )

            package = self.get_package_name(apk_path)

            self.run_adb(
                [
                    "-s",
                    self.device_serial,
                    "shell",
                    "monkey",
                    "-p",
                    package,
                    "-c",
                    "android.intent.category.LAUNCHER",
                    "1"
                ],
                timeout=60
            )

            self.screen_status.setText(
                "Приложение запущено!"
            )
            self.screen_status.setStyleSheet(
                "color: #50d28e;"
            )
            self.connection_info.setText(
                f"Пакет: {package}"
            )

            QMessageBox.information(
                self,
                "DimaDroid",
                "APK успешно установлено и запущено!"
            )

        except Exception as error:
            self.screen_status.setText(
                "Не удалось запустить APK"
            )
            self.screen_status.setStyleSheet(
                "color: #ff7777;"
            )
            self.connection_info.setText(
                "Смотри подробности ошибки"
            )

            QMessageBox.critical(
                self,
                "Ошибка DimaDroid",
                str(error)
            )

        finally:
            self.update_launch_button()


if __name__ == "__main__":
    app = QApplication(sys.argv)

    window = DimaDroid()
    window.show()

    # Путь к APK передаётся Windows через аргумент командной строки.
    if len(sys.argv) > 1:
        apk_argument = sys.argv[1]
        QTimer.singleShot(
            0,
            lambda p=apk_argument: window.open_apk_from_explorer(p)
        )

    sys.exit(app.exec())
