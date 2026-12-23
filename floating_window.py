# -*- coding: utf-8 -*-
"""悬浮窗 UI 模块（PyQt6）：置顶、无边框、圆角卡片式，可拖动。

- 左侧：聊天对象列表（点击查看该聊天的已保存翻译历史）；
- 右侧：对方消息历史、中文输入、目标语言、译文、翻译并填入微信；
- 微信内切换聊天时，应用内自动同步切换。
"""
import ctypes
import logging
import queue
import threading
import time
from ctypes import wintypes

from PyQt6.QtCore import Qt, QEvent, QTimer
from PyQt6.QtGui import QColor, QFont
from PyQt6.QtWidgets import (
    QComboBox,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

import pyperclip

from language_detector import SUPPORTED_TARGETS as SUPPORTED_LANGS

logger = logging.getLogger("WeChatSalesTranslator")

# 目标语言：代码 -> 中文显示名
LANG_LABELS = {
    "en": "英语", "es": "西班牙语", "fr": "法语", "de": "德语",
    "ru": "俄语", "pt": "葡萄牙语", "it": "意大利语", "ar": "阿拉伯语",
    "ja": "日语", "ko": "韩语", "zh": "中文",
}
# 中文显示名 -> 代码（下拉框回查用）
_DISPLAY_TO_CODE = {v: k for k, v in LANG_LABELS.items()}

# ---- Windows API（ctypes，不依赖 keyboard/pygetwindow 库） ----
_user32 = ctypes.WinDLL("user32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

_VK_MENU = 0x12            # Alt
_VK_CONTROL = 0x11         # Ctrl
_VK_V = 0x56               # V
_KEYEVENTF_KEYUP = 0x0002
_MOUSEEVENTF_ABSOLUTE = 0x8000
_MOUSEEVENTF_MOVE = 0x0001
_MOUSEEVENTF_LEFTDOWN = 0x0002
_MOUSEEVENTF_LEFTUP = 0x0004
_SM_CXSCREEN = 0
_SM_CYSCREEN = 1

# 深色现代主题样式
STYLE_SHEET = """
QFrame#card {
    background-color: rgba(28, 30, 42, 245);
    border-radius: 14px;
    border: 1px solid rgba(255, 255, 255, 30);
}
QLabel#title {
    color: #f0f2f7;
    font-size: 15px;
    font-weight: bold;
}
QLabel#sub {
    color: #8b93a7;
    font-size: 11px;
}
QLabel#section {
    color: #9aa3b5;
    font-size: 12px;
}
QLabel#badge {
    color: #ffffff;
    background-color: #3b82f6;
    border-radius: 9px;
    padding: 3px 10px;
    font-size: 12px;
    font-weight: bold;
}
QLabel#status {
    color: #8b93a7;
    font-size: 11px;
}
QPushButton#closeBtn {
    color: #9aa3b5;
    background: transparent;
    border: none;
    font-size: 16px;
    font-weight: bold;
    border-radius: 8px;
    min-width: 28px;
    max-width: 28px;
    min-height: 28px;
    max-height: 28px;
}
QPushButton#closeBtn:hover {
    color: #ffffff;
    background-color: #ef4444;
}
QPushButton#translateBtn {
    color: #ffffff;
    background-color: #3b82f6;
    border: none;
    border-radius: 8px;
    padding: 9px 0px;
    font-size: 13px;
    font-weight: bold;
}
QPushButton#translateBtn:hover { background-color: #2563eb; }
QPushButton#translateBtn:disabled {
    background-color: #475069;
    color: #aab2c5;
}
QComboBox {
    color: #e6e9f0;
    background-color: #1f2233;
    border: 1px solid #3a4157;
    border-radius: 8px;
    padding: 4px 10px;
    font-size: 12px;
    min-width: 96px;
}
QComboBox:hover { border-color: #3b82f6; }
QComboBox::drop-down { border: none; width: 22px; }
QComboBox QAbstractItemView {
    color: #e6e9f0;
    background-color: #1f2233;
    border: 1px solid #3a4157;
    selection-background-color: #3b82f6;
    outline: none;
}
QPlainTextEdit {
    color: #e6e9f0;
    background-color: #1c1e2d;
    border: 1px solid #3a4157;
    border-radius: 8px;
    padding: 6px;
    font-size: 13px;
    selection-background-color: #3b82f6;
}
QPlainTextEdit:focus { border-color: #3b82f6; }
QPlainTextEdit#outputText {
    background-color: #171926;
    color: #cfd6e4;
}
QPlainTextEdit#incomingText {
    background-color: #16223a;
    color: #dbe4f3;
}
QListWidget#chatList {
    color: #dbe4f3;
    background-color: #1a1c2b;
    border: 1px solid #3a4157;
    border-radius: 8px;
    padding: 4px;
    font-size: 12px;
    outline: none;
}
QListWidget#chatList::item {
    padding: 6px 8px;
    border-radius: 6px;
}
QListWidget#chatList::item:hover {
    background-color: #232639;
}
QListWidget#chatList::item:selected {
    background-color: #3b82f6;
    color: #ffffff;
}
"""


class FloatingWindow(QWidget):
    """外贸微信翻译悬浮窗（PyQt6 实现）。"""

    def __init__(self, translator, config, on_close=None, monitor=None, paster=None,
                 platform_name: str = "微信"):
        super().__init__()
        self.translator = translator
        self.config = config
        self.on_close = on_close
        self.monitor = monitor            # 平台监听器（微信/WhatsApp）
        self._paster = paster             # 回填函数 paster(text)->提示文本；None 则用内置微信方案
        self._platform_name = platform_name  # 平台名（影响界面文案：微信/WhatsApp）
        self.target_lang = config.default_target_lang
        self._drag_offset = None          # 拖动偏移（None 表示未在拖动）
        self._ui_queue = queue.Queue()    # 后台线程 -> 主线程 UI 更新队列
        self._entry_seq = 0               # 历史条目序号（定位翻译结果）
        self._chat_history = {}           # chat -> [entry, ...]（每个聊天的已保存消息与译文）
        self._current_chat = None         # 当前显示的聊天对象
        self._translate_sem = threading.BoundedSemaphore(3)  # 批量翻译并发上限

        # 无边框 + 置顶 + 圆角半透明背景
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle("tbz翻译器")
        self.setStyleSheet(STYLE_SHEET)
        self.setFont(QFont("Microsoft YaHei UI", 10))

        self._build_ui()
        self._drag_widgets = [
            self, self._card, self._title_label, self._sub_label,
            self._status_label, self._badge,
        ]
        for w in self._drag_widgets:
            w.installEventFilter(self)

        # 初始位置
        self.move(config.window_x, config.window_y)

        # 主线程轮询 UI 更新队列
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._drain_queue)
        self._timer.start(100)

        self.update_target_lang(self.target_lang)

    # ================= UI 构建 =================

    def _build_ui(self) -> None:
        """构建悬浮窗界面控件。"""
        self._card = QFrame(self)
        self._card.setObjectName("card")
        card_layout = QVBoxLayout(self._card)
        card_layout.setContentsMargins(16, 12, 16, 12)
        card_layout.setSpacing(8)

        # 阴影
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(24)
        shadow.setOffset(0, 4)
        shadow.setColor(QColor(0, 0, 0, 140))
        self._card.setGraphicsEffect(shadow)

        # ---- 标题栏（可拖动区域） ----
        title_row = QHBoxLayout()
        title_block = QVBoxLayout()
        title_block.setSpacing(0)
        self._title_label = QLabel("tbz翻译器")
        self._title_label.setObjectName("title")
        self._sub_label = QLabel(f"外贸{self._platform_name}实时翻译")
        self._sub_label.setObjectName("sub")
        title_block.addWidget(self._title_label)
        title_block.addWidget(self._sub_label)
        self.close_btn = QPushButton("✕")
        self.close_btn.setObjectName("closeBtn")
        self.close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_btn.setToolTip("退出程序")
        self.close_btn.clicked.connect(self.close)
        title_row.addLayout(title_block)
        title_row.addStretch(1)
        title_row.addWidget(self.close_btn, 0, Qt.AlignmentFlag.AlignTop)
        card_layout.addLayout(title_row)

        # ---- 主体：左侧聊天列表 + 右侧内容 ----
        body_row = QHBoxLayout()
        body_row.setSpacing(10)

        # 左侧：聊天对象列表（查看已保存的翻译历史）
        left_panel = QVBoxLayout()
        left_panel.setSpacing(4)
        list_label = QLabel("聊天对象")
        list_label.setObjectName("section")
        self._chat_list = QListWidget()
        self._chat_list.setObjectName("chatList")
        self._chat_list.setFixedWidth(148)
        self._chat_list.setToolTip("已保存消息的聊天对象；点击查看历史")
        self._chat_list.itemClicked.connect(self._on_chat_list_clicked)
        left_panel.addWidget(list_label)
        left_panel.addWidget(self._chat_list)
        body_row.addLayout(left_panel)

        # 右侧：翻译相关控件
        right_panel = QVBoxLayout()
        right_panel.setSpacing(8)

        # ---- 对方消息（自动翻译历史） ----
        self._incoming_label = QLabel("对方消息（自动翻译）")
        self._incoming_label.setObjectName("section")
        right_panel.addWidget(self._incoming_label)
        self.incoming_text = QPlainTextEdit()
        self.incoming_text.setObjectName("incomingText")
        self.incoming_text.setReadOnly(True)
        self.incoming_text.setPlaceholderText("对方的最新文本消息将在此自动翻译显示")
        self.incoming_text.setFixedHeight(130)
        right_panel.addWidget(self.incoming_text)

        # ---- 中文输入区 ----
        in_label = QLabel("中文输入")
        in_label.setObjectName("section")
        right_panel.addWidget(in_label)
        self.input_text = QPlainTextEdit()
        self.input_text.setPlaceholderText(f"在此输入中文，点击下方按钮翻译并填入{self._platform_name}...")
        self.input_text.setFixedHeight(84)
        right_panel.addWidget(self.input_text)

        # ---- 目标语言行（自动切换 + 手动下拉） ----
        lang_row = QHBoxLayout()
        lang_row.setSpacing(10)
        lang_block = QVBoxLayout()
        lang_block.setSpacing(2)
        lang_label = QLabel("目标语言")
        lang_label.setObjectName("section")
        self._badge = QLabel("")
        self._badge.setObjectName("badge")
        lang_block.addWidget(lang_label)
        lang_block.addWidget(self._badge)
        lang_row.addLayout(lang_block)

        self.lang_combo = QComboBox()
        self.lang_combo.addItems([LANG_LABELS[c] for c in SUPPORTED_LANGS])
        self.lang_combo.setToolTip("手动切换目标语言")
        self.lang_combo.currentTextChanged.connect(self._on_lang_selected)
        lang_row.addWidget(self.lang_combo)
        lang_row.addStretch(1)
        right_panel.addLayout(lang_row)

        # ---- 译文显示区（只读） ----
        out_label = QLabel("译文")
        out_label.setObjectName("section")
        right_panel.addWidget(out_label)
        self.output_text = QPlainTextEdit()
        self.output_text.setObjectName("outputText")
        self.output_text.setReadOnly(True)
        self.output_text.setPlaceholderText("译文将显示在这里")
        self.output_text.setFixedHeight(90)
        right_panel.addWidget(self.output_text)

        # ---- 合并按钮：翻译并填入（平台名动态） ----
        self.translate_btn = QPushButton(f"翻译并填入{self._platform_name}")
        self.translate_btn.setObjectName("translateBtn")
        self.translate_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.translate_btn.setToolTip(
            f"翻译中文输入并自动粘贴到{self._platform_name}输入框（不自动发送）"
        )
        self.translate_btn.clicked.connect(self.on_translate_fill_click)
        right_panel.addWidget(self.translate_btn)

        # ---- 状态栏 ----
        self._status_label = QLabel("就绪")
        self._status_label.setObjectName("status")
        right_panel.addWidget(self._status_label)

        body_row.addLayout(right_panel)
        card_layout.addLayout(body_row)

        # 窗口整体布局（外层留边以容纳阴影）
        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 10, 10, 10)
        outer.addWidget(self._card)

        self.setFixedWidth(560)

    # ================= 窗口拖动 =================

    def eventFilter(self, obj, event):
        """让标题栏/背景等非交互控件可拖动窗口。"""
        if obj in self._drag_widgets:
            t = event.type()
            if t == QEvent.Type.MouseButtonPress:
                if event.button() == Qt.MouseButton.LeftButton:
                    self._drag_offset = (
                        event.globalPosition().toPoint() - self.frameGeometry().topLeft()
                    )
                    return True
            elif t == QEvent.Type.MouseMove:
                if self._drag_offset is not None and (
                    event.buttons() & Qt.MouseButton.LeftButton
                ):
                    self.move(event.globalPosition().toPoint() - self._drag_offset)
                    return True
            elif t == QEvent.Type.MouseButtonRelease:
                if (
                    event.button() == Qt.MouseButton.LeftButton
                    and self._drag_offset is not None
                ):
                    self._drag_offset = None
                    self._save_position()
                    return True
        return super().eventFilter(obj, event)

    def _save_position(self) -> None:
        """保存窗口位置到配置文件。"""
        try:
            self.config.set("app", "window_x", str(self.x()))
            self.config.set("app", "window_y", str(self.y()))
            self.config.save()
        except Exception as e:
            logger.warning("保存窗口位置失败: %s", e)

    # ================= 线程安全 UI 更新 =================

    def _post(self, func) -> None:
        """将函数放入队列，由主线程执行（供后台线程调用）。"""
        self._ui_queue.put(func)

    def _drain_queue(self) -> None:
        """主线程（QTimer）周期性执行队列中的 UI 更新任务。"""
        try:
            while True:
                func = self._ui_queue.get_nowait()
                try:
                    func()
                except Exception:
                    logger.exception("UI 更新任务执行失败")
        except queue.Empty:
            pass

    # ================= 聊天选择与历史显示 =================

    def select_chat(self, chat: str, from_wechat: bool = False) -> None:
        """切换到指定聊天并显示其已保存的翻译历史。

        from_wechat=True 表示由微信切换触发（同步应用内视图）。
        """
        if not chat:
            return
        if chat == self._current_chat and not from_wechat:
            return
        self._current_chat = chat
        self._ensure_chat_item(chat)
        self._update_incoming_label(chat)
        self._refresh_incoming()
        if from_wechat:
            self.set_status(f"已切换到聊天: {chat}")

    def _ensure_chat_item(self, chat: str) -> None:
        """确保聊天对象出现在左侧列表中并高亮（阻止信号递归）。"""
        items = self._chat_list.findItems(chat, Qt.MatchFlag.MatchExactly)
        item = items[0] if items else None
        if item is None:
            item = QListWidgetItem(chat)
            item.setToolTip(chat)
            self._chat_list.addItem(item)
        self._chat_list.blockSignals(True)
        self._chat_list.setCurrentItem(item)
        self._chat_list.blockSignals(False)

    def _on_chat_list_clicked(self, item) -> None:
        """点击左侧列表：查看该聊天的已保存历史（不切换微信）。"""
        self.select_chat(item.text())

    def _get_context(self, limit: int = 3):
        """取当前聊天最近几条对方消息原文，作为翻译上下文。"""
        history = self._chat_history.get(self._current_chat, [])
        return [e["content"] for e in history][-limit:]

    # ================= 对方消息自动翻译（按聊天保存历史） =================

    def set_incoming_messages(self, chat: str, items) -> None:
        """主线程调用：记录并翻译对方新消息，并同步切换到该聊天。

        items: [(sender, content, lang), ...]（可能为空，表示仅聊天切换）
        """
        self.select_chat(chat, from_wechat=True)
        history = self._chat_history.setdefault(chat, [])
        for sender, content, lang in items:
            self._entry_seq += 1
            history.append({
                "eid": self._entry_seq,
                "sender": sender,
                "content": content,
                "lang": lang or "",
                "translation": None,   # None=翻译中, ""=失败, 其他=译文
            })
        # 每个聊天最多保留 30 条历史
        if len(history) > 30:
            del history[: len(history) - 30]
        self._refresh_incoming()
        # 本条之前的消息作为翻译上下文（结合上下文理解代词/省略/语气）
        prev_context = [e["content"] for e in history[:-len(items)]][-3:]
        # 后台并发翻译（daemon 线程，不阻塞程序退出）
        for sender, content, lang in items:
            self._start_incoming_translation(chat, content, lang, prev_context)

    def _start_incoming_translation(self, chat: str, content: str, lang: str, context=None) -> None:
        """启动单条对方消息的翻译（信号量限制并发为 3）。"""
        def _worker() -> None:
            with self._translate_sem:
                result = self.translator.translate_incoming(content, context=context)
            self._post(lambda c=chat, ct=content, r=result: self._apply_incoming_translation(c, ct, r))

        threading.Thread(target=_worker, daemon=True, name="IncomingTrans").start()

    def _apply_incoming_translation(self, chat: str, content: str, result: str) -> None:
        """主线程：写入单条翻译结果并刷新显示（按内容匹配最近一条未翻译条目）。"""
        history = self._chat_history.get(chat)
        if history is None:
            return
        for entry in reversed(history):
            if entry["content"] == content and entry["translation"] is None:
                entry["translation"] = result
                break
        if chat == self._current_chat:
            self._refresh_incoming()

    def _update_incoming_label(self, chat: str) -> None:
        """在区域标题显示当前聊天对象名（超长省略）。"""
        if not chat:
            self._incoming_label.setText("对方消息（自动翻译）")
            return
        from PyQt6.QtGui import QFontMetrics
        name = QFontMetrics(self._incoming_label.font()).elidedText(
            str(chat), Qt.TextElideMode.ElideMiddle, 220
        )
        self._incoming_label.setText(f"对方消息（自动翻译）· {name}")

    def _refresh_incoming(self) -> None:
        """主线程：重绘当前聊天的翻译历史（来自已保存的缓存，不重新读取微信）。"""
        if self._current_chat is None:
            self.incoming_text.setPlainText("")
            return
        history = self._chat_history.get(self._current_chat, [])
        if not history:
            self.incoming_text.setPlainText("（该聊天暂无已保存的消息）")
            return
        lines = []
        for entry in history:
            lang_name = LANG_LABELS.get(entry.get("lang") or "", entry.get("lang") or "")
            head = f"[{lang_name}] {entry['content']}" if lang_name else entry["content"]
            lines.append(head)
            tr = entry.get("translation")
            if tr is None:
                lines.append("译文：翻译中...")
            elif tr == "":
                lines.append("（翻译失败，请检查 API Key 或网络）")
            else:
                lines.append(f"译文：{tr}")
            lines.append("─" * 30)
        self.incoming_text.setPlainText("\n".join(lines))
        bar = self.incoming_text.verticalScrollBar()
        bar.setValue(bar.maximum())

    # ================= 翻译并填入微信 =================

    def on_translate_fill_click(self) -> None:
        """点击“翻译并填入微信”：后台翻译，成功后自动粘贴到微信输入框（不发送）。"""
        text = self.input_text.toPlainText().strip()
        if not text:
            self.set_status("请输入要翻译的内容")
            return
        # 纯翻译指令（如"翻译"、"帮我翻译一下"）交给模型只会得到"请提供内容"的元回复，直接提示
        from translator import DeepSeekTranslator
        if DeepSeekTranslator.is_bare_request(text):
            self.set_status("输入内容过短，仅为翻译指令，请输入要翻译的中文内容")
            return
        self.translate_btn.setEnabled(False)
        self.set_status("翻译中...")
        # 取当前聊天最近的客户消息作为翻译上下文（正确理解简短回复的语气与语义）
        ctx = self._get_context(limit=3)
        threading.Thread(
            target=self._do_translate_and_fill,
            args=(text, self.target_lang, ctx),
            daemon=True,
        ).start()

    def _do_translate_and_fill(self, text: str, lang: str, context=None) -> None:
        """后台执行：翻译 -> 显示译文 -> 自动回填到目标应用输入框（不发送）。"""
        try:
            result = self.translator.translate(text, lang, context=context)
            if not result:
                self._post(lambda: self._show_translation(""))
                return
            self._post(lambda: self._show_translation(result))
            # 回填：优先使用平台自定义回填（如 WhatsApp），否则内置微信方案
            if self._paster is not None:
                note = self._paster(result)
            else:
                pyperclip.copy(result)
                note = self._paste_to_wechat()
            self._post(lambda: self.set_status(note))
        except Exception as e:
            logger.error("翻译并回填失败: %s", e)
            self._post(lambda: self.set_status(f"回填失败: {e}"))
        finally:
            self._post(lambda: self.translate_btn.setEnabled(True))

    def _show_translation(self, result: str) -> None:
        """主线程：显示译文。"""
        self.output_text.setPlainText(result or "")
        if result:
            self.set_status("翻译完成")
        else:
            self.set_status("翻译失败，请检查 API Key 或网络")

    # ================= 填入微信（粘贴到输入框，不发送） =================

    def _paste_to_wechat(self) -> str:
        """将剪贴板内容粘贴到微信输入框，返回提示文本。

        优先使用 wxauto 输入框元素聚焦（与 wxauto.SendMsg 同路径，最可靠，
        不受 Windows 前台锁限制）；失败则回退系统级方案。
        """
        # 方案1：wxauto 输入框元素
        if self.monitor is not None and self.monitor.wechat is not None:
            try:
                wechat = self.monitor.wechat
                editbox = wechat.ChatBox.EditControl(searchDepth=10)
                if not editbox.HasKeyboardFocus:
                    editbox.Click(simulateMove=False)
                editbox.SendKeys('{Ctrl}v', waitTime=0.1)
                logger.info("已通过 wxauto 输入框完成粘贴")
                return "已粘贴到微信输入框（未发送）"
            except Exception as e:
                logger.warning("wxauto 输入框粘贴失败，改用系统级方案: %s", e)

        # 方案2：系统级（强制前台 + 点击输入区 + Ctrl+V）
        hwnd = self._find_wechat_hwnd()
        if hwnd is None:
            raise RuntimeError("未找到微信窗口，请确认微信已打开")
        self._force_foreground(hwnd)
        time.sleep(0.3)
        self._click_input_area(hwnd)
        time.sleep(0.2)
        self._send_ctrl_v()
        return "已粘贴到微信输入框（未发送）"

    # ================= 系统级窗口操作（ctypes） =================

    @staticmethod
    def _find_wechat_hwnd():
        """查找标题包含“微信”的可见主窗口句柄；找不到返回 None。"""
        import win32gui
        results = []

        def _cb(hwnd, _):
            if win32gui.IsWindowVisible(hwnd) and "微信" in win32gui.GetWindowText(hwnd):
                results.append(hwnd)
            return True

        win32gui.EnumWindows(_cb, None)
        return results[0] if results else None

    @staticmethod
    def _force_foreground(hwnd) -> None:
        """强制将窗口带到前台：Alt 技巧 + 附加线程输入，绕过 Windows 前台锁。"""
        import win32con
        import win32gui
        if win32gui.IsIconic(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            time.sleep(0.1)
        _user32.keybd_event(_VK_MENU, 0, 0, 0)
        _user32.keybd_event(_VK_MENU, 0, _KEYEVENTF_KEYUP, 0)
        fg = _user32.GetForegroundWindow()
        tid_fg = _user32.GetWindowThreadProcessId(fg, None)
        tid_cur = _kernel32.GetCurrentThreadId()
        attached = False
        if tid_fg and tid_fg != tid_cur:
            attached = bool(_user32.AttachThreadInput(tid_cur, tid_fg, True))
        try:
            _user32.SetForegroundWindow(hwnd)
            _user32.BringWindowToTop(hwnd)
        finally:
            if attached:
                _user32.AttachThreadInput(tid_cur, tid_fg, False)

    @staticmethod
    def _click_input_area(hwnd) -> None:
        """点击微信窗口底部输入框区域，确保键盘焦点进入输入框。"""
        rect = wintypes.RECT()
        _user32.GetWindowRect(hwnd, ctypes.byref(rect))
        cx = (rect.left + rect.right) // 2
        cy = max(rect.top + 80, rect.bottom - 60)
        sw = _user32.GetSystemMetrics(_SM_CXSCREEN)
        sh = _user32.GetSystemMetrics(_SM_CYSCREEN)
        nx = int(cx * 65535 / max(sw, 1))
        ny = int(cy * 65535 / max(sh, 1))
        _user32.mouse_event(_MOUSEEVENTF_ABSOLUTE | _MOUSEEVENTF_MOVE, nx, ny, 0, 0)
        _user32.mouse_event(_MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
        _user32.mouse_event(_MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
        time.sleep(0.15)

    @staticmethod
    def _send_ctrl_v() -> None:
        """通过 keybd_event 发送 Ctrl+V 粘贴。"""
        _user32.keybd_event(_VK_CONTROL, 0, 0, 0)
        _user32.keybd_event(_VK_V, 0, 0, 0)
        _user32.keybd_event(_VK_V, 0, _KEYEVENTF_KEYUP, 0)
        _user32.keybd_event(_VK_CONTROL, 0, _KEYEVENTF_KEYUP, 0)

    # ================= 目标语言 =================

    def update_target_lang(self, lang: str) -> None:
        """更新目标语言徽标和下拉框（供外部调用，如微信新消息回调）。"""
        if lang not in SUPPORTED_LANGS:
            lang = self.config.default_target_lang
        self.target_lang = lang
        idx = SUPPORTED_LANGS.index(lang)
        self.lang_combo.setCurrentIndex(idx)
        self._badge.setText(LANG_LABELS.get(lang, lang))

    def _on_lang_selected(self, text: str) -> None:
        """用户手动切换目标语言（下拉框显示的是中文名，回查语言代码）。"""
        code = _DISPLAY_TO_CODE.get(text)
        if code:
            self.update_target_lang(code)
            self.set_status(f"目标语言已手动切换为: {LANG_LABELS.get(code, code)}")

    # ================= 其他 =================

    def set_status(self, msg: str) -> None:
        """更新状态栏文本。"""
        self._status_label.setText(msg)

    def closeEvent(self, event) -> None:
        """关闭：保存位置、执行退出回调。"""
        self._save_position()
        if self.on_close:
            try:
                self.on_close()
            except Exception as e:
                logger.warning("退出回调执行失败: %s", e)
        event.accept()
