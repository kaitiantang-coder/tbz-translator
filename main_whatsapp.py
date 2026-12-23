# -*- coding: utf-8 -*-
"""tbz翻译器 - WhatsApp Web 版程序入口（PyQt6 GUI + Selenium）。

复用微信版的翻译/悬浮窗/语言检测核心，仅替换消息监控（Selenium + Chrome
操作 web.whatsapp.com）与回填方式（点击输入框 + Ctrl+V，不发送）。
"""
import logging
import os
import queue
import sys
import threading

from PyQt6.QtCore import QTimer
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import QApplication, QInputDialog, QMessageBox

from config import AppConfig, get_app_dir
from floating_window import FloatingWindow
from language_detector import SUPPORTED_TARGETS, detect_language
from logger import setup_logger
from translator import DeepSeekTranslator
from whatsapp_monitor import WhatsAppMonitor

logger = logging.getLogger("WeChatSalesTranslator")


def get_target_lang_from_message(message: str, config: AppConfig):
    """根据对方消息语言确定目标语言。

    对方为中文 -> 使用配置的默认目标语言（默认 en）；
    对方为其他受支持语言 -> 使用该语言；
    无法检测/不可靠（如人名、单个单词）-> 返回 None，调用方保持当前目标语言；
    其他不受支持语言 -> 使用默认目标语言。
    """
    lang = detect_language(message)
    if lang is None:
        return None
    if lang == "zh":
        return config.default_target_lang
    if lang in SUPPORTED_TARGETS:
        return lang
    return config.default_target_lang


def main() -> None:
    """程序主流程。"""
    # 1. 日志
    setup_logger(os.path.join(get_app_dir(), "translator.log"))

    # 2. 加载配置（不存在则自动创建默认 config.ini）
    config = AppConfig()
    logger.info("配置文件: %s", config.config_path)

    # 3. 创建 Qt 应用
    app = QApplication(sys.argv)
    app.setFont(QFont("Microsoft YaHei UI", 10))

    # 4. API Key 检查：为空则引导输入并保存到 config.ini
    if not config.api_key:
        QMessageBox.information(
            None,
            "首次使用",
            "请先配置 DeepSeek API Key。\n可在 https://platform.deepseek.com 注册获取。",
        )
        key, ok = QInputDialog.getText(None, "配置 API Key", "请输入 DeepSeek API Key：")
        if not ok or not key.strip():
            QMessageBox.warning(None, "未配置 API Key", "未输入 API Key，程序将退出。")
            return
        config.set("deepseek", "api_key", key.strip())
        config.save()
        logger.info("已保存 API Key 到配置文件")

    # 5. 初始化翻译器与 WhatsApp 监听器
    translator = DeepSeekTranslator(config.api_key, config.base_url, config.model)
    cdp_port = int(config.get("app", "whatsapp_cdp_port", "0") or 0)
    if cdp_port > 0:
        # 直连模式：连接已运行的 Edge/Chrome（复用现有登录会话）
        monitor = WhatsAppMonitor(poll_interval=config.poll_interval, cdp_port=cdp_port)
        logger.info("WhatsApp 连接模式：直连已有浏览器（CDP 端口 %s）", cdp_port)
    else:
        # 配置模式：whatsapp_use_system_profile=1 复用系统 Edge/Chrome 登录；0 用独立配置目录（首次扫码）
        if config.get("app", "whatsapp_use_system_profile", "0").strip() == "1":
            profile_dir = "system"
            logger.info("WhatsApp 配置模式：复用系统浏览器配置（请确保浏览器已关闭）")
        else:
            profile_dir = os.path.join(get_app_dir(), "whatsapp_profile")
            logger.info("WhatsApp 配置模式：独立配置目录 %s（首次需扫码登录）", profile_dir)
        monitor = WhatsAppMonitor(poll_interval=config.poll_interval, profile_dir=profile_dir)

    # 6. 新消息回调：后台线程只入队，主线程通过 QTimer 消费队列（线程安全）
    msg_queue = queue.Queue()
    status_queue = queue.Queue()

    def on_new_message(chat, new_msgs):
        """WhatsApp 监听线程回调：将 (聊天对象, 新消息列表) 放入队列。"""
        msg_queue.put((chat, new_msgs))

    monitor.callback = on_new_message

    def poll_new_messages() -> None:
        """主线程消费队列：同步聊天切换、批量翻译对方消息、刷新连接状态。"""
        try:
            while True:
                # 连接状态更新
                try:
                    kind, msg = status_queue.get_nowait()
                    window.set_status(msg)
                    if kind == "err":
                        logger.error("连接失败: %s", msg)
                except queue.Empty:
                    pass
                # 新消息
                chat, new_msgs = msg_queue.get_nowait()
                if new_msgs:
                    # 目标语言：以最后一条新消息的语言为准（不可靠时保持当前）
                    last_content = new_msgs[-1][1]
                    lang = get_target_lang_from_message(last_content, config)
                    if lang:
                        window.update_target_lang(lang)
                    # 逐条附带检测出的语言代码
                    enriched = [(s, c, detect_language(c) or "") for s, c in new_msgs]
                    window.set_incoming_messages(chat, enriched)
                    if lang:
                        window.set_status(f"检测到新消息 {len(new_msgs)} 条，目标语言: {lang}")
                    else:
                        window.set_status(f"检测到新消息 {len(new_msgs)} 条（语言无法判断，目标语言不变）")
                    logger.info("聊天 [%s] 新消息 %d 条，目标语言: %s", chat, len(new_msgs), lang)
                else:
                    # 仅聊天切换：应用内同步视图（显示已保存历史）
                    window.set_incoming_messages(chat, [])
        except queue.Empty:
            pass
        QTimer.singleShot(200, poll_new_messages)

    # 7. 显示悬浮窗（回填使用 WhatsApp 的粘贴实现，不发送；界面文案按平台切换）
    window = FloatingWindow(
        translator,
        config,
        on_close=monitor.stop,
        monitor=monitor,
        paster=monitor.paste_text,
        platform_name="WhatsApp",
    )
    window.show()
    QTimer.singleShot(200, poll_new_messages)

    # 8. 后台连接 WhatsApp Web（扫码登录等，避免阻塞界面）
    def connect_worker() -> None:
        if monitor.connect(timeout=300):
            monitor.start()
            status_queue.put(("ok", "WhatsApp Web 监听已启动"))
        else:
            status_queue.put(("err", "WhatsApp 连接失败：请确认网络正常、浏览器可用并扫码登录后重启"))

    window.set_status("正在打开 WhatsApp Web，请在浏览器中扫码登录...")
    threading.Thread(target=connect_worker, daemon=True, name="WhatsAppConnect").start()

    # 9. 主循环（关闭按钮触发 closeEvent 退出）
    exit_code = app.exec()

    # 10. 退出清理
    monitor.stop()
    logger.info("程序已退出，退出码 %s", exit_code)


if __name__ == "__main__":
    try:
        main()
    except Exception:
        logging.getLogger("WeChatSalesTranslator").exception("程序异常退出")
