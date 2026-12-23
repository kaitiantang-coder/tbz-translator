# -*- coding: utf-8 -*-
"""微信消息监听模块：基于 wxauto 轮询当前聊天窗口的对方文本消息（支持批量与未读）。"""
import logging
import re
import threading

logger = logging.getLogger("WeChatSalesTranslator")

# 非文本消息占位符（微信本地化标记），如 [图片]、[文件]、[语音]、[视频]、[表情] 等
_NON_TEXT_MARKERS = [
    r"^\[图片\]$", r"^\[文件\]$", r"^\[语音\]$", r"^\[视频\]$",
    r"^\[表情\]$", r"^\[动画表情\]$", r"^\[链接\]$", r"^\[音乐\]$",
    r"^\[位置\]$", r"^\[转账\]$", r"^\[红包\]$", r"^\[名片\]$",
    r"^\[聊天记录\]$", r"^\[引用\]$", r"^\[小程序\]$", r"^\[收藏\]$",
]
# 兜底：短括号占位符（如 [Image]、[OK] 长度的系统占位）
_NON_TEXT_FALLBACK = re.compile(r"^\[[^\[\]\s]{1,8}\]$")

# 首次查看某聊天且无未读快照时，批量翻译最近几条消息
_FIRST_BATCH_SIZE = 5
# 单次批量翻译上限（未读特别多时封顶，避免请求过多）
_MAX_BATCH_SIZE = 10


class WeChatMonitor:
    """监听微信当前聊天窗口对方文本消息，变化时回调 callback(chat, [(sender, content), ...])。"""

    def __init__(self, poll_interval: float = 2.0, callback=None):
        self.poll_interval = poll_interval    # 轮询间隔（秒）
        self.callback = callback              # 新消息回调 callback(chat, new_msgs)
        self.wechat = None                    # wxauto.WeChat 实例
        self._stop_event = threading.Event()  # 停止信号
        self._thread = None                   # 后台轮询线程
        self._seen = {}                       # chat -> 最后处理的消息 id（已读位置）
        self._last_chat = None                # 上次轮询的聊天对象（用于识别切换）
        self._unread_cache = {}               # chat -> 未读条数快照（切换前一刻的值）
        self._last_unread_refresh = 0.0       # 未读快照上次刷新时间（限频用）

    def connect(self) -> bool:
        """连接微信 PC 客户端；失败返回 False。"""
        try:
            from wxauto import WeChat
            self.wechat = WeChat()
            logger.info("微信连接成功")
            return True
        except Exception as e:
            logger.error("微信连接失败: %s", e)
            self.wechat = None
            return False

    def _get_messages(self):
        """返回当前聊天窗口的全部消息对象（每次重新定位消息列表控件，避免缓存失效）。"""
        wechat = self.wechat
        try:
            if hasattr(wechat, "ChatBox") and hasattr(wechat, "_lang"):
                msg_list = wechat.ChatBox.ListControl(Name=wechat._lang("消息"))
                if msg_list is not None and msg_list.Exists(0.2):
                    items = msg_list.GetChildren()
                    if hasattr(wechat, "_getmsgs"):
                        return wechat._getmsgs(items)
        except Exception as e:
            logger.warning("重新定位消息列表失败: %s", e)
        # 回退：wxauto 自带接口（可能因缓存失效返回空）
        try:
            if hasattr(wechat, "GetAllMessage"):
                return wechat.GetAllMessage()
        except Exception as e:
            logger.warning("GetAllMessage 失败: %s", e)
        return []

    @staticmethod
    def _is_non_text(content: str) -> bool:
        """判断消息内容是否为非文本占位符（图片/语音/视频/文件等）。"""
        c = content.strip()
        if not c:
            return True
        for pat in _NON_TEXT_MARKERS:
            if re.match(pat, c):
                return True
        if _NON_TEXT_FALLBACK.match(c):
            return True
        return False

    @staticmethod
    def _extract_message(msg):
        """兼容多种消息对象形态：wxauto Message 对象 / dict / tuple。"""
        if isinstance(msg, dict):
            sender = msg.get("sender") or msg.get("id") or ""
            content = msg.get("content") or ""
        elif isinstance(msg, (tuple, list)):
            sender = str(msg[0]) if len(msg) > 0 else ""
            content = str(msg[1]) if len(msg) > 1 else ""
        else:
            sender = getattr(msg, "sender", "") or getattr(msg, "id", "") or ""
            content = getattr(msg, "content", "") or ""
        return sender, content

    @classmethod
    def _filter_text(cls, msgs):
        """从消息对象列表中过滤出对方文本消息 [(sender, content), ...]。"""
        new_text = []
        for m in msgs:
            if getattr(m, "type", "") in ("sys", "time", "recall", "self"):
                continue
            sender, content = cls._extract_message(m)
            if content and not cls._is_non_text(content):
                new_text.append((sender, content))
        return new_text

    @classmethod
    def _collect_last_text(cls, msgs, limit: int):
        """从末尾向前扫描，收集最近 limit 条对方文本消息（时间正序）。

        跳过自己发送/系统/时间/非文本消息——即使最后几条是自发言或图片，
        也能找到之前客户发送的文本消息。
        """
        collected = []
        for m in reversed(msgs):
            if getattr(m, "type", "") in ("sys", "time", "recall", "self"):
                continue
            sender, content = cls._extract_message(m)
            if content and not cls._is_non_text(content):
                collected.append((sender, content))
                if len(collected) >= limit:
                    break
        collected.reverse()
        return collected

    def _refresh_unread(self) -> None:
        """刷新各聊天未读条数快照（限频，wxauto 的 GetSessionList 自身不稳定）。

        切换聊天前一刻的快照最准确；仅在切换检测需要时使用缓存值。
        """
        import time as _time
        now = _time.time()
        if now - self._last_unread_refresh < 15.0:
            return
        self._last_unread_refresh = now
        try:
            sessions = self.wechat.GetSessionList()
            if isinstance(sessions, dict):
                self._unread_cache = {k: int(v or 0) for k, v in sessions.items()}
        except Exception as e:
            logger.warning("获取未读快照失败（忽略）: %s", e)

    def start(self) -> None:
        """启动后台轮询线程。"""
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="WeChatMonitorThread")
        self._thread.start()
        logger.info("消息监听线程已启动，轮询间隔 %.1f 秒", self.poll_interval)

    def _loop(self) -> None:
        """轮询循环：识别聊天切换与新消息，批量回调对方文本消息。"""
        while not self._stop_event.is_set():
            try:
                chat = None
                if self.wechat is not None:
                    try:
                        chat = self.wechat.CurrentChat()
                    except Exception:
                        chat = None

                # 切换前一刻的未读快照（本次刷新会覆盖，先保存）
                prev_unread = self._unread_cache
                self._refresh_unread()

                if chat is None:
                    # 无法确定当前聊天对象，跳过本轮
                    self._stop_event.wait(self.poll_interval)
                    continue

                is_switch = (chat != self._last_chat)
                msgs = self._get_messages()
                if not msgs:
                    # 无消息（如空聊天）也要同步聊天切换，供应用内视图跟随
                    self._last_chat = chat
                    if is_switch and self.callback:
                        try:
                            self.callback(chat, [])
                        except Exception as e:
                            logger.error("聊天切换回调执行失败: %s", e)
                    self._stop_event.wait(self.poll_interval)
                    continue

                last_id = getattr(msgs[-1], "id", None)
                seen = self._seen.get(chat)

                if seen is None:
                    # 首次处理该聊天：从末尾向前扫描，收集最近 n 条对方文本消息
                    # （跳过自己发送/系统/时间/非文本消息——即使最后几条是自己发的，
                    #   也能找到之前客户发送的消息）
                    if is_switch:
                        n = prev_unread.get(chat, 0) or _FIRST_BATCH_SIZE
                        n = min(max(n, 1), _MAX_BATCH_SIZE)
                    else:
                        n = 1
                    new_text = self._collect_last_text(msgs, n)
                else:
                    # 已处理过：取已读位置之后的消息并过滤
                    idx = None
                    for i, m in enumerate(msgs):
                        if getattr(m, "id", None) == seen:
                            idx = i
                            break
                    slice_msgs = msgs[idx + 1:] if idx is not None else msgs[-1:]
                    new_text = self._filter_text(slice_msgs)

                # 更新已读位置
                if last_id is not None:
                    self._seen[chat] = last_id
                self._last_chat = chat

                # 有新消息或发生了聊天切换 -> 都触发回调（切换时供 UI 同步，新消息列表可能为空）
                if (new_text or is_switch) and self.callback:
                    try:
                        self.callback(chat, new_text)
                    except Exception as e:
                        logger.error("新消息回调执行失败: %s", e)
            except Exception as e:
                logger.error("消息轮询异常: %s", e)
            self._stop_event.wait(self.poll_interval)

    def stop(self) -> None:
        """停止轮询线程（幂等，可重复调用）。"""
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        logger.info("消息监听线程已停止")
