# -*- coding: utf-8 -*-
"""WhatsApp Web 消息监听模块（Selenium + Chrome）。

通过 Selenium 驱动 Chrome 打开 web.whatsapp.com：
- 持久化用户目录（whatsapp_profile）保持登录状态；
- 轮询当前聊天标题与消息 DOM（data-testid 稳定选择器）；
- 只取对方（message-in）文本消息，跳过自己发送/非文本（无文本的图片/语音等）；
- 按消息 data-id 记录每个聊天的已读位置：切换聊天时批量取最近几条，
  同聊天新消息实时增量；
- 回填：复制到剪贴板 -> 点击输入框 -> Ctrl+V（不发送），读回校验，失败用 JS 兜底。
"""
import logging
import threading
import time

import pyperclip
from selenium import webdriver
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys

logger = logging.getLogger("WeChatSalesTranslator")

# 首次进入某聊天且无未读信息时，批量取最近几条对方消息
_FIRST_BATCH_SIZE = 5
# 单次批量上限
_MAX_BATCH_SIZE = 10

# ---- WhatsApp Web DOM 提取脚本（2026 新版结构，data-testid 稳定） ----
# 注意：必须使用显式 return 形式！本机 msedgedriver 对 IIFE 表达式脚本
# （(() => {...})()）一律返回 None，导致读取失效。
# 结构要点（实测）：
#   - 消息行：div[data-testid^="conv-msg-"]（每消息唯一）
#   - 收发：气泡尾巴 tail-in/tail-out 只出现在连续消息组的最后一条，
#     其余消息按气泡水平位置判定（左=对方，右=自己）
#   - 文本：span[data-testid="selectable-text"]
#   - 发送者：div.copyable-text[data-pre-plain-text]（注意是 div 不是 span）

# 提取当前聊天全部消息行：id、in/out、发送者、文本内容
_JS_ROWS = """
const panel = document.querySelector('div[data-testid="conversation-panel-messages"]');
if (!panel) return [];
const panelRect = panel.getBoundingClientRect();
const centerX = panelRect.left + panelRect.width / 2;
const rows = panel.querySelectorAll('div[data-testid^="conv-msg-"]');
const out = [];
for (const r of rows) {
  const id = r.getAttribute('data-testid');
  let isOut = null;
  if (r.querySelector('[data-testid="tail-out"]')) isOut = true;
  else if (r.querySelector('[data-testid="tail-in"]')) isOut = false;
  if (isOut === null) {
    const bubble = r.querySelector('div.copyable-text, span[data-testid="selectable-text"]');
    if (bubble) {
      const brect = bubble.getBoundingClientRect();
      isOut = (brect.left + brect.width / 2) > centerX;
    } else {
      const rrect = r.getBoundingClientRect();
      isOut = (rrect.left + rrect.width / 2) > centerX;
    }
  }
  const texts = r.querySelectorAll('span[data-testid="selectable-text"]');
  let content = '';
  if (texts.length) {
    content = Array.from(texts).map(t => t.innerText).join('\\n');
  }
  let sender = '';
  const pre = r.querySelector('div.copyable-text[data-pre-plain-text]');
  if (pre) {
    const attr = pre.getAttribute('data-pre-plain-text') || '';
    const m = attr.match(/\\]\\s*(.*?):\\s*$/);
    if (m) sender = m[1].trim();
  }
  out.push({id: id, cls: isOut ? 'out' : 'in', sender: sender, content: content});
}
return out;
"""

# 当前聊天标题（conversation-info-header-chat-title 优先，回退 header 文本；标签无关）
_JS_TITLE = """
const h = document.querySelector('[data-testid="conversation-header"]');
if (!h) return '';
const t = h.querySelector('[data-testid="conversation-info-header-chat-title"]');
if (t && t.innerText.trim()) return t.innerText.trim();
return h.innerText.trim();
"""

# 是否已登录（侧边栏存在）
_JS_LOGGED_IN = "return !!document.querySelector('#side');"

# 输入框存在性（用于回填）
_JS_INPUT_EXISTS = "return !!document.querySelector('div[data-testid=\"conversation-compose-box-input\"]');"

# JS 兜底：直接写入输入框并触发输入事件（用于 Ctrl+V 读回校验失败时）
_JS_SET_INPUT = """
const el = document.querySelector('div[data-testid="conversation-compose-box-input"]');
if (!el) return false;
el.focus();
el.innerText = arguments[0];
el.dispatchEvent(new InputEvent('input', {bubbles: true, data: arguments[0], inputType: 'insertText'}));
return true;
"""


class WhatsAppMonitor:
    """监听 WhatsApp Web 当前聊天的对方文本消息，变化时回调 callback(chat, [(sender, content), ...])。"""

    def __init__(self, poll_interval: float = 2.0, callback=None, profile_dir: str = None,
                 cdp_port: int = 0):
        self.poll_interval = poll_interval    # 轮询间隔（秒）
        self.callback = callback              # 新消息回调 callback(chat, new_msgs)
        self.driver = None                    # Selenium driver
        self.profile_dir = profile_dir        # 浏览器配置目录（保持登录）
        self._cdp_port = int(cdp_port or 0)   # >0 表示直连已有浏览器（CDP 调试端口）
        self._attach_mode = False             # 是否直连模式（不关闭用户浏览器）
        self._driver_lock = threading.Lock()  # 保护 driver 的并发访问（Selenium 非线程安全）
        self._poll_count = 0                  # 轮询计数（用于定期状态日志）
        self._stop_event = threading.Event()  # 停止信号
        self._thread = None                   # 后台轮询线程
        self._seen = {}                       # chat -> 最后处理的消息 data-id（已读位置）
        self._last_chat = None                # 上次轮询的聊天对象（识别切换）

    # ================= 连接与登录 =================

    def connect(self, timeout: float = 300.0) -> bool:
        """连接 WhatsApp Web。

        模式：
        - cdp_port > 0：直连已运行的 Edge/Chrome（复用现有登录会话，不关闭浏览器）；
        - profile_dir == "system"：复用系统浏览器配置（需先关闭浏览器）；
        - 其他：独立配置目录（首次扫码登录一次）。
        """
        try:
            # 直连模式：连接已有浏览器（浏览器负责联网，本地走 CDP 端口）
            if self._cdp_port > 0:
                return self._connect_attach(timeout)

            system_mode = (self.profile_dir == "system")
            browser = None       # 指定浏览器：None=自动检测
            common_args = ["--disable-blink-features=AutomationControlled", "--no-first-run"]

            if system_mode:
                browser, user_data = self._pick_system_browser()
                if self._is_browser_running(browser):
                    logger.error("检测到 %s 正在运行，请先关闭浏览器再启动（系统配置模式）", browser)
                    return False
                common_args.append(f"--user-data-dir={user_data}")
            elif self.profile_dir:
                common_args.append(f"--user-data-dir={self.profile_dir}")

            if browser == "edge":
                from selenium.webdriver.edge.options import Options as EdgeOptions
                opts = EdgeOptions()
                for arg in common_args:
                    opts.add_argument(arg)
                self.driver = webdriver.Edge(options=opts)
                logger.info("已使用 Edge（系统配置）打开 WhatsApp Web")
            elif browser == "chrome":
                from selenium.webdriver.chrome.options import Options as ChromeOptions
                opts = ChromeOptions()
                for arg in common_args:
                    opts.add_argument(arg)
                self.driver = webdriver.Chrome(options=opts)
                logger.info("已使用 Chrome（系统配置）打开 WhatsApp Web")
            else:
                # 自动模式：先检测已安装的浏览器再启动，
                # 避免 Selenium Manager 尝试下载缺失浏览器（无 Chrome 时挂起）
                chrome_exe = WhatsAppMonitor._find_browser_exe("chrome")
                if chrome_exe:
                    from selenium.webdriver.chrome.options import Options as ChromeOptions
                    opts = ChromeOptions()
                    for arg in common_args:
                        opts.add_argument(arg)
                    self.driver = webdriver.Chrome(options=opts)
                    logger.info("已使用 Chrome 打开 WhatsApp Web")
                else:
                    from selenium.webdriver.edge.options import Options as EdgeOptions
                    opts = EdgeOptions()
                    for arg in common_args:
                        opts.add_argument(arg)
                    self.driver = webdriver.Edge(options=opts)
                    logger.info("已使用 Edge 打开 WhatsApp Web")

            # 打开 WhatsApp Web（网络偶发失败时重试几次）
            last_err = None
            for _attempt in range(3):
                try:
                    self.driver.get("https://web.whatsapp.com")
                    last_err = None
                    break
                except Exception as e:
                    last_err = e
                    logger.warning("打开 WhatsApp Web 失败（第 %d 次，重试）: %s", _attempt + 1, e)
                    time.sleep(3)
            if last_err is not None:
                raise last_err
            logger.info("等待登录（超时 %.0f 秒）", timeout)
            deadline = time.time() + timeout
            while time.time() < deadline and not self._stop_event.is_set():
                try:
                    if self._logged_in():
                        logger.info("WhatsApp Web 登录成功")
                        return True
                except Exception as e:
                    logger.warning("检测登录状态异常（忽略）: %s", e)
                time.sleep(2)
            logger.warning("等待 WhatsApp Web 登录超时")
            return False
        except Exception as e:
            logger.error("启动浏览器失败（请确认已安装 Chrome 或 Edge）: %s", e)
            self.driver = None
            return False

    def _connect_attach(self, timeout: float = 300.0) -> bool:
        """直连已运行的浏览器（CDP 调试端口），复用现有 WhatsApp Web 登录会话。"""
        self._attach_mode = True
        port = self._cdp_port
        try:
            from selenium.webdriver.edge.options import Options as EdgeOptions
            opts = EdgeOptions()
            opts.add_experimental_option("debuggerAddress", f"127.0.0.1:{port}")
            try:
                self.driver = webdriver.Edge(options=opts)
            except Exception as e:
                logger.warning("Edge 直连失败，尝试 Chrome 直连: %s", e)
                from selenium.webdriver.chrome.options import Options as ChromeOptions
                opts2 = ChromeOptions()
                opts2.add_experimental_option("debuggerAddress", f"127.0.0.1:{port}")
                self.driver = webdriver.Chrome(options=opts2)
            logger.info("已直连浏览器（CDP 端口 %s），复用现有 WhatsApp 会话", port)

            # 确保停留在 WhatsApp Web（浏览器已在该页则刷新复用，偶发失败重试）
            for _attempt in range(3):
                try:
                    self.driver.get("https://web.whatsapp.com")
                    break
                except Exception as e:
                    logger.warning("跳转 WhatsApp Web 失败（第 %d 次）: %s", _attempt + 1, e)
                    time.sleep(3)

            deadline = time.time() + timeout
            while time.time() < deadline and not self._stop_event.is_set():
                try:
                    if self._logged_in():
                        logger.info("WhatsApp Web 会话可用（直连）")
                        return True
                except Exception as e:
                    logger.warning("检测登录状态异常（忽略）: %s", e)
                time.sleep(2)
            logger.warning("直连模式下未检测到 WhatsApp Web 登录状态")
            return False
        except Exception as e:
            logger.error("直连浏览器失败（请先运行 启动Edge调试模式.bat 并确认端口 %s）: %s", port, e)
            self.driver = None
            self._attach_mode = False
            return False

    @staticmethod
    def _find_browser_exe(browser: str) -> str:
        """查找 Chrome 或 Edge 的可执行文件路径；未安装返回空字符串。"""
        import os
        if browser == "chrome":
            candidates = [
                os.path.join(os.environ.get("LOCALAPPDATA", ""), "Google", "Chrome",
                             "Application", "chrome.exe"),
                os.path.join(os.environ.get("ProgramFiles", ""), "Google", "Chrome",
                             "Application", "chrome.exe"),
                os.path.join(os.environ.get("ProgramFiles(x86)", ""), "Google", "Chrome",
                             "Application", "chrome.exe"),
            ]
        else:
            candidates = [
                os.path.join(os.environ.get("ProgramFiles(x86)", ""), "Microsoft", "Edge",
                             "Application", "msedge.exe"),
                os.path.join(os.environ.get("ProgramFiles", ""), "Microsoft", "Edge",
                             "Application", "msedge.exe"),
            ]
        for path in candidates:
            if os.path.exists(path):
                return path
        return ""

    @staticmethod
    def _pick_system_browser():
        """选择系统已安装的浏览器并返回其用户配置目录（优先 Edge，其次 Chrome）。"""
        import os
        if WhatsAppMonitor._find_browser_exe("edge"):
            ud = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "Edge", "User Data")
            return "edge", ud
        if WhatsAppMonitor._find_browser_exe("chrome"):
            ud = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Google", "Chrome", "User Data")
            return "chrome", ud
        raise RuntimeError("未检测到系统 Edge 或 Chrome 浏览器")

    @staticmethod
    def _is_browser_running(browser: str) -> bool:
        """检查指定浏览器是否正在运行（系统配置模式下会锁定用户目录）。"""
        import subprocess
        try:
            proc = subprocess.run(
                ["tasklist", "/FI", f"IMAGENAME eq msedge.exe" if browser == "edge" else "IMAGENAME eq chrome.exe"],
                capture_output=True, text=True, timeout=5,
            )
            return (browser + ".exe") in proc.stdout.lower()
        except Exception:
            return False

    def _logged_in(self) -> bool:
        with self._driver_lock:
            return bool(self.driver.execute_script(_JS_LOGGED_IN))

    # ================= DOM 读取 =================

    def _get_chat_title(self):
        """返回当前聊天标题；未打开聊天或未登录返回空字符串。"""
        try:
            with self._driver_lock:
                val = self.driver.execute_script(_JS_TITLE)
            if val is None:
                logger.warning("标题脚本返回 None（可能驱动并发或页面状态问题）")
                return ""
            return (val or "").strip()
        except Exception as e:
            logger.warning("读取聊天标题失败: %s", e)
            return ""

    def _get_rows(self):
        """返回当前聊天全部消息行 [{id, cls, sender, content}, ...]（时间正序）。"""
        try:
            with self._driver_lock:
                rows = self.driver.execute_script(_JS_ROWS)
            if rows is None:
                logger.warning("消息脚本返回 None（可能驱动并发或页面状态问题）")
                return []
            return rows or []
        except Exception as e:
            logger.warning("读取消息列表失败: %s", e)
            return []

    # ================= 轮询 =================

    def start(self) -> None:
        """启动后台轮询线程。"""
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="WhatsAppMonitorThread")
        self._thread.start()
        logger.info("WhatsApp 消息监听线程已启动，轮询间隔 %.1f 秒", self.poll_interval)

    def _loop(self) -> None:
        """轮询循环：识别聊天切换与新消息，批量回调对方文本消息。"""
        while not self._stop_event.is_set():
            try:
                self._poll_count += 1
                chat = self._get_chat_title()
                rows = self._get_rows()
                # 定期输出轮询状态（每 15 轮约 30 秒），便于排查
                if self._poll_count % 15 == 1:
                    logger.info(
                        "轮询状态: 聊天=%r, 消息行数=%d", chat, len(rows) if rows else 0
                    )
                if not chat:
                    # 未登录或未打开聊天
                    self._stop_event.wait(self.poll_interval)
                    continue

                new_text, is_switch = self._compute(chat, rows)

                if (new_text or is_switch) and self.callback:
                    try:
                        self.callback(chat, new_text)
                    except Exception as e:
                        logger.error("新消息回调执行失败: %s", e)
            except Exception as e:
                logger.error("WhatsApp 轮询异常: %s", e)
            self._stop_event.wait(self.poll_interval)

    def _compute(self, chat: str, rows: list):
        """计算新消息与切换状态（独立出来便于测试）。返回 (new_text, is_switch)。"""
        is_switch = (chat != self._last_chat)
        last_id = rows[-1]["id"] if rows else None
        seen = self._seen.get(chat)

        if seen is None:
            # 首次处理该聊天：从末尾向前收集最近几条对方文本消息（跳过自己发送/非文本）
            received = [
                r for r in reversed(rows) if r["cls"] == "in" and r["content"]
            ][:_FIRST_BATCH_SIZE]
            new_text = [(r["sender"] or chat, r["content"]) for r in reversed(received)]
        else:
            idx = None
            for i, r in enumerate(rows):
                if r["id"] == seen:
                    idx = i
                    break
            new_rows = rows[idx + 1:] if idx is not None else rows[-1:]
            new_text = [
                (r["sender"] or chat, r["content"])
                for r in new_rows
                if r["cls"] == "in" and r["content"]
            ]

        if last_id:
            self._seen[chat] = last_id
        self._last_chat = chat
        return new_text, is_switch

    # ================= 回填（粘贴到输入框，不发送） =================

    def paste_text(self, text: str) -> str:
        """将译文复制到剪贴板并粘贴到当前聊天输入框（不发送），返回提示文本。"""
        if self.driver is None:
            raise RuntimeError("WhatsApp 未连接")
        pyperclip.copy(text)
        try:
            with self._driver_lock:
                el = self.driver.find_element(
                    By.CSS_SELECTOR, 'div[data-testid="conversation-compose-box-input"]'
                )
        except Exception as e:
            raise RuntimeError("未找到 WhatsApp 输入框，请确认已打开聊天窗口") from e
        try:
            with self._driver_lock:
                el.click()
                time.sleep(0.2)
                ActionChains(self.driver).key_down(Keys.CONTROL).send_keys("v").key_up(Keys.CONTROL).perform()
                time.sleep(0.3)
                # 读回校验：输入框内容应包含译文
                val = self.driver.execute_script("return arguments[0].innerText;", el) or ""
                if text.strip() not in val:
                    logger.warning("Ctrl+V 读回不符，使用 JS 写入兜底")
                    ok = bool(self.driver.execute_script(_JS_SET_INPUT, text))
                    if not ok:
                        raise RuntimeError("JS 写入输入框失败")
            logger.info("已粘贴到 WhatsApp 输入框（未发送）")
            return "已粘贴到 WhatsApp 输入框（未发送）"
        except Exception as e:
            logger.error("粘贴到 WhatsApp 失败: %s", e)
            raise

    def stop(self) -> None:
        """停止轮询线程并释放浏览器（幂等；直连模式不关闭用户浏览器）。"""
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        if self.driver is not None:
            if self._attach_mode:
                # 直连模式：仅断开驱动连接，保留用户浏览器窗口
                logger.info("直连模式：断开驱动连接，保留浏览器")
            else:
                try:
                    self.driver.quit()
                except Exception as e:
                    logger.warning("关闭浏览器失败: %s", e)
            self.driver = None
        logger.info("WhatsApp 监听已停止")
