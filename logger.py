# -*- coding: utf-8 -*-
"""日志模块：同时输出到 translator.log 文件和控制台。

打包为 --windowed 的 exe 后没有控制台，会自动跳过控制台输出。
"""
import logging
import os
import sys

LOG_NAME = "WeChatSalesTranslator"


def get_log_dir() -> str:
    """返回日志所在目录：打包后为 exe 所在目录，否则为脚本目录。"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def setup_logger(log_file: str = None) -> logging.Logger:
    """配置全局日志：文件 + 控制台（若存在），格式含时间/级别/消息。

    重复调用幂等，不会重复添加 handler。
    """
    if log_file is None:
        log_file = os.path.join(get_log_dir(), "translator.log")

    logger = logging.getLogger(LOG_NAME)
    if logger.handlers:
        return logger

    logger.setLevel(logging.INFO)
    logger.propagate = False

    fmt = logging.Formatter(
        "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # 文件输出（UTF-8，追加模式）
    try:
        file_handler = logging.FileHandler(log_file, encoding="utf-8")
        file_handler.setFormatter(fmt)
        logger.addHandler(file_handler)
    except OSError as e:
        print(f"[警告] 无法创建日志文件 {log_file}: {e}")

    # 控制台输出（windowed 模式下 sys.stderr 为 None，跳过）
    if sys.stderr is not None:
        console_handler = logging.StreamHandler()
        console_handler.setFormatter(fmt)
        logger.addHandler(console_handler)

    # 让第三方库（openai、httpx 等）的告警/错误也写入同一日志文件
    root = logging.getLogger()
    root.setLevel(logging.WARNING)
    for handler in list(logger.handlers):
        root.addHandler(handler)

    return logger
