
import sys
import os
import zipfile
import subprocess
import re
from pathlib import Path

from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout,
    QHBoxLayout, QLabel, QPushButton, QFileDialog,
    QListWidget, QFrame, QMessageBox
)
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont


SDK = Path(
    r"C:\Users\Home\AppData\Local\Android\Sdk"
)

ADB = SDK / "platform-tools" / "adb.exe"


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


class DimaDroid(QMainWindow):

    def __init__(self):
        super().__init__()

        self.setWindowTitle("DimaDroid")
        self.resize(1100, 700)
        self.setMinimumSize(850, 550)

        self.apk_files = []
        self.device_serial = None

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

        self.check_adb()

    def build_ui(self):

        central = QWidget()
        self.setCentralWidget(central)

        main = QHBoxLayout(central)
        main.setContentsMargins(0, 0, 0, 0)
        main.setSpacing(0)

        # SIDEBAR

        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(230)

        side = QVBoxLayout(sidebar)
        side.setContentsMargins(18, 25, 18, 20)

        logo = QLabel("📱 DimaDroid")
        logo.setFont(
            QFont("Segoe UI", 19, QFont.Bold)
        )

        side.addWidget(logo)
        side.addSpacing(35)

        self.home_btn = QPushButton("⌂   Главная")
        self.apps_btn = QPushButton("▣   Приложения")
        self.settings_btn = QPushButton("⚙   Настройки")

        side.addWidget(self.home_btn)
        side.addWidget(self.apps_btn)
        side.addWidget(self.settings_btn)

        side.addStretch()

        version = QLabel("DimaDroid v0.2.0")
        version.setStyleSheet("color: #778394;")

        side.addWidget(version)

        main.addWidget(sidebar)

        # CONTENT

        content = QWidget()

        layout = QVBoxLayout(content)
        layout.setContentsMargins(30, 25, 30, 25)
        layout.setSpacing(18)

        title = QLabel("Android Emulator")
        title.setFont(
            QFont("Segoe UI", 25, QFont.Bold)
        )

        layout.addWidget(title)

        subtitle = QLabel(
            "Локальный запуск Android-приложений"
        )

        subtitle.setStyleSheet("color: #8995a5;")
        layout.addWidget(subtitle)

        # EMULATOR SCREEN

        screen = QFrame()

        screen.setStyleSheet("""
            QFrame {
                background: #090c11;
                border: 1px solid #303846;
                border-radius: 15px;
            }
        """)

        screen.setMinimumHeight(330)

        screen_layout = QVBoxLayout(screen)
        screen_layout.setAlignment(Qt.AlignCenter)

        phone = QLabel("📱")
        phone.setFont(QFont("Segoe UI", 55))
        phone.setAlignment(Qt.AlignCenter)

        self.screen_status = QLabel(
            "Проверка Android..."
        )

        self.screen_status.setFont(
            QFont("Segoe UI", 16, QFont.Bold)
        )

        self.screen_status.setAlignment(
            Qt.AlignCenter
        )

        self.connection_info = QLabel(
            "Ожидание подключения"
        )

        self.connection_info.setStyleSheet(
            "color: #8490a0;"
        )

        self.connection_info.setAlignment(
            Qt.AlignCenter
        )

        screen_layout.addWidget(phone)
        screen_layout.addWidget(self.screen_status)
        screen_layout.addWidget(self.connection_info)

        layout.addWidget(screen, 1)

        # CONNECTION

        connection_buttons = QHBoxLayout()

        self.connect_btn = QPushButton(
            "↻   Подключить Android"
        )

        self.connect_btn.clicked.connect(
            self.check_adb
        )

        connection_buttons.addWidget(
            self.connect_btn
        )

        layout.addLayout(connection_buttons)

        # APK SECTION

        apk_title = QLabel("Мои APK")
        apk_title.setFont(
            QFont("Segoe UI", 17, QFont.Bold)
        )

        layout.addWidget(apk_title)

        self.apk_list = QListWidget()
        self.apk_list.setMaximumHeight(115)

        self.apk_list.currentRowChanged.connect(
            self.update_launch_button
        )

        layout.addWidget(self.apk_list)

        buttons = QHBoxLayout()

        upload = QPushButton("+   Добавить APK")
        upload.setObjectName("primary")

        upload.clicked.connect(self.add_apk)

        self.launch = QPushButton(
            "▶   Установить и запустить"
        )

        self.launch.setEnabled(False)

        self.launch.clicked.connect(
            self.install_and_launch
        )

        buttons.addWidget(upload)
        buttons.addWidget(self.launch)

        layout.addLayout(buttons)

        main.addWidget(content)

    # ADB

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

        self.connect_btn.setEnabled(False)
        self.screen_status.setText(
            "Подключение..."
        )

        self.connection_info.setText(
            "Проверяем Android Emulator"
        )

        QApplication.processEvents()

        try:

            self.run_adb(
                ["start-server"],
                timeout=30
            )

            output = self.run_adb(
                ["devices"],
                timeout=30
            )

            devices = []

            for line in output.splitlines():

                parts = line.split()

                if (
                    len(parts) >= 2
                    and parts[1] == "device"
                    and parts[0].startswith("emulator-")
                ):
                    devices.append(parts[0])

            if not devices:

                self.device_serial = None

                self.screen_status.setText(
                    "Android не подключён"
                )

                self.connection_info.setText(
                    "Запусти виртуальный телефон в Android Studio"
                )

                self.launch.setEnabled(False)

                return

            self.device_serial = devices[0]

            self.screen_status.setText(
                "Android подключён!"
            )

            self.screen_status.setStyleSheet(
                "color: #50d28e;"
            )

            self.connection_info.setText(
                f"Устройство: {self.device_serial}"
            )

            self.update_launch_button()

        except Exception as error:

            self.device_serial = None

            self.screen_status.setText(
                "Ошибка подключения"
            )

            self.connection_info.setText(
                str(error)
            )

            self.launch.setEnabled(False)

        finally:

            self.connect_btn.setEnabled(True)

    # APK

    def add_apk(self):

        path, _ = QFileDialog.getOpenFileName(
            self,
            "Выбрать Android-приложение",
            "",
            "Android APK (*.apk)"
        )

        if not path:
            return

        if path in self.apk_files:

            QMessageBox.information(
                self,
                "DimaDroid",
                "Это приложение уже добавлено."
            )

            return

        try:

            with zipfile.ZipFile(path, "r") as apk:

                if "AndroidManifest.xml" not in apk.namelist():
                    raise ValueError(
                        "Не найден AndroidManifest.xml"
                    )

                if "classes.dex" not in apk.namelist():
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

        self.apk_files.append(path)

        name = os.path.basename(path)
        size = os.path.getsize(path) / (
            1024 * 1024
        )

        self.apk_list.addItem(
            f"📦 {name} ({size:.1f} MB)"
        )

        self.update_launch_button()

    def update_launch_button(self, *args):

        selected = (
            self.apk_list.currentRow() >= 0
            and self.apk_list.currentRow() < len(self.apk_files)
        )

        self.launch.setEnabled(
            selected and self.device_serial is not None
        )

    def get_package_name(self, apk_path):

        aapt = find_aapt()

        if not aapt:

            raise FileNotFoundError(
                "Не найден aapt.exe.\n"
                "Нужно установить Android SDK Build-Tools "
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

        apk_path = self.apk_files[row]

        self.launch.setEnabled(False)

        self.screen_status.setText(
            "Установка приложения..."
        )

        self.connection_info.setText(
            "Пожалуйста, подожди"
        )

        QApplication.processEvents()

        try:

            # INSTALL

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

            # PACKAGE NAME

            package = self.get_package_name(
                apk_path
            )

            # LAUNCH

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

            self.connection_info.setText(
                "Смотри подробности ошибки"
            )

            QMessageBox.critical(
                self,
                "Ошибка DimaDroid",
                str(error)
            )

        finally:

            self.launch.setEnabled(
                self.apk_list.currentRow() >= 0
                and self.device_serial is not None
            )


if __name__ == "__main__":

    app = QApplication(sys.argv)

    window = DimaDroid()
    window.show()

    sys.exit(app.exec())
