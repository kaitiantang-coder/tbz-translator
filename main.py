# -*- coding: utf-8 -*-
"""WeChatSalesTranslator 程序入口（PyQt6 GUI）。"""
import logging
import os
import queue
import sys

from PyQt6.QtCore import QTimer
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import QApplication, QInputDialog, QMessageBox

from config import AppConfig, get_app_dir
from floating_window import FloatingWindow
from language_detector import SUPPORTED_TARGETS, detect_language
from logger import setup_logger
from translator import DeepSeekTranslator
from wechat_monitor import WeChatMonitor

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

    # 5. 初始化翻译器与微信监听器
    translator = DeepSeekTranslator(config.api_key, config.base_url, config.model)
    monitor = WeChatMonitor(poll_interval=config.poll_interval)

    # 6. 新消息回调：后台线程只入队，主线程通过 QTimer 消费队列（线程安全）
    msg_queue = queue.Queue()

    def on_new_message(chat, new_msgs):
        """微信监听线程回调：将 (聊天对象, 新消息列表) 放入队列。"""
        msg_queue.put((chat, new_msgs))

    monitor.callback = on_new_message

    def poll_new_messages() -> None:
        """主线程消费消息队列：同步聊天切换并批量翻译对方消息。"""
        try:
            while True:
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

    # 7. 显示悬浮窗
    window = FloatingWindow(translator, config, on_close=monitor.stop, monitor=monitor)
    window.show()
    QTimer.singleShot(200, poll_new_messages)

    # 8. 尝试连接微信并启动监听；失败则状态栏提示
    if monitor.connect():
        monitor.start()
        window.set_status("微信监听已启动")
    else:
        window.set_status("微信连接失败：请确认微信已登录且聊天窗口已打开")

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
