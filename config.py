# -*- coding: utf-8 -*-
"""配置文件管理模块：负责 config.ini 的创建与读写。

路径兼容 PyInstaller 打包：打包后使用 exe 所在目录，否则使用脚本目录。
"""
import configparser
import os
import sys

# 默认配置：首次运行或缺失选项时写入
DEFAULT_CONFIG = {
    "deepseek": {
        "api_key": "",
        "base_url": "https://api.deepseek.com",
        "model": "deepseek-chat",
    },
    "app": {
        "default_target_lang": "en",
        "poll_interval": "2",
        "window_x": "1000",
        "window_y": "500",
        "whatsapp_use_system_profile": "0",
        "whatsapp_cdp_port": "0",
    },
}


def get_app_dir() -> str:
    """返回程序所在目录：打包后为 exe 所在目录，否则为脚本目录。"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def get_config_path() -> str:
    """返回 config.ini 的完整路径。"""
    return os.path.join(get_app_dir(), "config.ini")


class AppConfig:
    """封装 config.ini 的读取与写入。"""

    def __init__(self, config_path: str = None):
        self.config_path = config_path or get_config_path()
        self.parser = configparser.ConfigParser()
        self._ensure_config()

    # ---------- 内部方法 ----------

    def _ensure_config(self) -> None:
        """配置文件不存在则创建默认配置；缺失的节/选项自动补齐。"""
        if not os.path.exists(self.config_path):
            self._write_default()
        self.parser.read(self.config_path, encoding="utf-8")
        changed = False
        for section, options in DEFAULT_CONFIG.items():
            if not self.parser.has_section(section):
                self.parser.add_section(section)
                changed = True
            for key, value in options.items():
                if not self.parser.has_option(section, key):
                    self.parser.set(section, key, value)
                    changed = True
        if changed:
            self.save()

    def _write_default(self) -> None:
        """写入默认配置内容。"""
        for section, options in DEFAULT_CONFIG.items():
            self.parser[section] = options
        self.save()

    # ---------- 读写接口 ----------

    def get(self, section: str, key: str, fallback=None):
        """读取配置项，节或选项不存在时返回 fallback。"""
        return self.parser.get(section, key, fallback=fallback)

    def set(self, section: str, key: str, value) -> None:
        """设置配置项（内存中），需调用 save() 落盘。"""
        if not self.parser.has_section(section):
            self.parser.add_section(section)
        self.parser.set(section, key, str(value))

    def save(self) -> None:
        """将配置写回 config.ini（UTF-8 编码）。"""
        try:
            with open(self.config_path, "w", encoding="utf-8") as f:
                self.parser.write(f)
        except (OSError, PermissionError) as e:
            print(f"[警告] 无法写入配置文件 {self.config_path}: {e}")

    # ---------- 常用属性 ----------

    @property
    def api_key(self) -> str:
        """DeepSeek API Key（默认空）。"""
        return self.get("deepseek", "api_key", "").strip()

    @property
    def base_url(self) -> str:
        """DeepSeek OpenAI 兼容接口地址。"""
        return self.get("deepseek", "base_url", "https://api.deepseek.com").strip()

    @property
    def model(self) -> str:
        """翻译使用的模型名。"""
        return self.get("deepseek", "model", "deepseek-chat").strip()

    @property
    def default_target_lang(self) -> str:
        """对方为中文时的默认目标语言。"""
        return self.get("app", "default_target_lang", "en").strip()

    @property
    def poll_interval(self) -> float:
        """微信消息轮询间隔（秒），最小 1 秒。"""
        try:
            return max(1.0, float(self.get("app", "poll_interval", "2")))
        except (TypeError, ValueError):
            return 2.0

    @property
    def window_x(self) -> int:
        """悬浮窗初始 X 坐标。"""
        try:
            return int(self.get("app", "window_x", "1000"))
        except (TypeError, ValueError):
            return 1000

    @property
    def window_y(self) -> int:
        """悬浮窗初始 Y 坐标。"""
        try:
            return int(self.get("app", "window_y", "500"))
        except (TypeError, ValueError):
            return 500
