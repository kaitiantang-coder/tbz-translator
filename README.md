# tbz翻译器 — 外贸微信聊天实时翻译

一个 Windows 桌面悬浮窗工具：监听微信 PC 客户端当前聊天窗口的最后一条消息，自动检测对方语言并切换翻译目标语言；输入中文后调用 **DeepSeek 大模型**（外贸销售专用提示词）翻译，一键填入微信输入框（**仅粘贴，不自动发送**）。最终可通过 PyInstaller 打包为单个 exe，**用户无需安装 Python 环境**。

## 功能特性

- 🪟 **置顶无边框悬浮窗**：始终在最前、可拖动、位置记忆，含关闭按钮
- 🗂️ **左侧聊天对象列表**：自动收录有消息的聊天，点击即可查看该聊天的已保存翻译历史（**不重新读取微信、不重复翻译**）；**微信内切换聊天时应用内自动同步切换**
- 📥 **对方消息自动翻译**：实时获取当前聊天对方文本消息并**批量自动翻译成中文显示**——切换到带有多条未读/新消息的聊天时，一次性翻译并显示这些消息；**每个聊天的消息与译文自动保存**，切换回时直接从缓存显示；非文本消息（图片/语音/视频/文件等）自动跳过
- 🌐 **目标语言自动切换**：每 2 秒轮询微信最后一条消息，对方用中文则切到默认目标语言（默认 `en`），用其他语言则切到该语言；语言下拉框与徽标显示**中文名称**（英语/西班牙语/法语…），也可手动切换
- 📝 **一键翻译并填入**：输入中文 → 点击「翻译并填入微信」→ 外贸销售专用提示词翻译（DeepSeek `deepseek-chat`）→ **自动精确粘贴到微信输入框**（优先 wxauto 元素级聚焦，回退系统级强制前台+点击+SendInput），**不会自动发送**，译文同时显示在窗口；**翻译结合对话上下文**（自动附带当前聊天最近的客户消息），简短回复（如"有必要""可以""不行"）也能正确理解语气与肯定/否定语义
- 🔑 **API Key 引导配置**：首次运行弹出对话框输入 DeepSeek API Key，保存到 `config.ini`；exe 打包后配置文件自动生成在 exe 同目录，可随时编辑
- 📜 **日志**：同时输出到 `translator.log` 和控制台（windowed 打包后仅文件）

## 目录结构

```
tbz翻译器/
├── main.py               # 微信版程序入口
├── main_whatsapp.py      # WhatsApp Web 版程序入口（Selenium + Chrome）
├── config.py             # config.ini 创建与读写（兼容 PyInstaller 路径）
├── logger.py             # 日志模块（文件 + 控制台）
├── language_detector.py  # 语言检测（字符集预判 + 高频词打分 + langdetect）
├── translator.py         # DeepSeek 翻译器 + 外贸销售专用系统提示词（支持上下文）
├── wechat_monitor.py     # wxauto 微信监听（后台线程轮询）
├── whatsapp_monitor.py   # WhatsApp Web 监听（Selenium 驱动 Chrome）
├── floating_window.py    # 置顶悬浮窗 UI（PyQt6 深色圆角主题，可插拔回填）
├── requirements.txt      # 依赖列表（wxauto 除外，见下文说明）
├── config.example.ini    # 示例配置文件（api_key 留空，可复制为 config.ini）
├── wxauto-main.zip       # wxauto 源码压缩包（微信版需要，build.bat 自动安装）
├── wxauto/               # （可选）解压后的 wxauto 源码目录，效果同 wxauto.zip
├── build.bat             # 微信版一键打包脚本
├── build_whatsapp.bat    # WhatsApp 版一键打包脚本
└── README.md             # 本文档
```

## 环境要求

| 项目 | 要求 |
| --- | --- |
| 操作系统 | Windows 10 / 11 |
| 微信版 | 微信 PC 客户端（3.9.x 或 4.x，需已登录、聊天窗口已打开） |
| WhatsApp 版 | **Chrome 浏览器**（Selenium 自动驱动，首次运行自动下载匹配驱动） |
| GUI 框架 | PyQt6（随依赖自动安装，打包后内置，用户无需安装） |
| 开发运行 | Python 3.10+ |
| 最终用户 | 无需 Python（打包为单 exe） |

## 一、源码运行（开发模式）

```bat
:: 1. 安装依赖（wxauto 除外，见目录结构中的说明）
python -m pip install -r requirements.txt

:: 2. 运行
python main.py
```

> 源码运行时需保证 `wxauto` 可被 import：把下载的 wxauto 源码解压后的 `wxauto` 文件夹放到项目根目录即可（与 `main.py` 同级）。

首次运行会弹出对话框要求输入 DeepSeek API Key（到 [platform.deepseek.com](https://platform.deepseek.com) 注册获取），输入后自动写入 `config.ini`。

## 二、打包为单文件 exe

### 方式一：一键脚本（推荐）

双击 `build.bat`。脚本会自动：清理 build/dist → 安装依赖 → **自动安装 `wxauto.zip`（或检测内置 `wxauto/` 目录）** → PyInstaller 打包 → 复制示例 `config.ini` 到 dist。

产物位置：`dist\tbz翻译器.exe`

### 方式二：手动命令

```bat
python -m pip install -r requirements.txt
pyinstaller --noconfirm --onefile --windowed --name "WeChatTranslator" ^
  --collect-data langdetect ^
  --hidden-import langdetect ^
  --hidden-import wxauto ^
  --hidden-import keyboard ^
  --hidden-import pyperclip ^
  --hidden-import pygetwindow ^
  main.py
```

> 注意：`--collect-data langdetect` 必须保留，否则打包后的 exe 会因缺少语言模型数据而无法检测语言。

### 打包后使用

- 将 `dist\tbz翻译器.exe` 发给客户或复制到任意目录，双击即可运行
- 首次运行在 **exe 所在目录**自动生成 `config.ini`（也可提前编辑 `dist\config.ini` 填入 API Key 再分发）
- 说明：exe 体积约 60–80 MB 属正常（内置 PyQt6 界面运行时与全部依赖）

## 三、使用说明

1. 打开微信 PC 客户端并登录，**选中**要翻译的客户聊天窗口（监听的是当前选中窗口）
2. 启动 `tbz翻译器.exe`
3. **左侧「聊天对象」列表**自动收录有消息的聊天，当前聊天下拉高亮；**在微信里切换聊天时，应用内会自动同步切换**；也可以点击左侧列表查看任意已保存聊天的翻译历史
4. **顶部「对方消息」区自动显示**当前聊天对象的翻译历史：对方发来新消息或**切换到该聊天**时，批量翻译并显示对方的最新文本消息（最多 10 条/批，非文本消息自动跳过）；**消息与译文按聊天缓存保存**，切换回时直接显示，不重复读取/翻译
5. 悬浮窗显示当前目标语言（根据对方消息语言**自动切换**，下拉框显示中文名，如 英语/西班牙语）；也可以手动切换
6. 在「中文输入」框输入内容 → 点击「**翻译并填入微信**」→ 译文显示在「译文」区并**自动粘贴到微信输入框**（**不会发送**），人工核对后按回车发送
7. 拖动悬浮窗标题栏/空白区域可移动，位置自动记忆；点击「✕」退出程序

## 附：WhatsApp Web 版本说明

微信版通过 wxauto 操作 PC 客户端；WhatsApp 没有同等稳定的自动化库，因此 WhatsApp 版改用 **Selenium 驱动 Chrome 操作 web.whatsapp.com**，翻译/悬浮窗/语言检测等核心逻辑完全复用，仅替换消息监控与回填方式。

**运行**
```bat
python main_whatsapp.py        :: 源码运行
```
或打包后双击 `tbz翻译器-WhatsApp.exe`。首次运行会自动打开浏览器访问 WhatsApp Web：
- **登录模式（config.ini 的 `whatsapp_use_system_profile`）**：
  - `0`（默认）：使用独立配置目录 `whatsapp_profile`，首次**扫码登录**一次，之后保持登录；
  - `1`：**复用系统 Edge/Chrome 配置**，直接用浏览器里已有的 WhatsApp Web 登录会话（**需先关闭 Edge/Chrome**，否则提示占用）；
- 浏览器选择：自动模式优先 Chrome，未安装则用 Edge；系统配置模式自动检测已安装的浏览器（优先 Edge）；
- 登录成功后自动开始监听**当前聊天**的对方文本消息（自动翻译为中文显示、切换聊天同步、左侧历史列表等与微信版一致）；
- 「翻译并填入」按钮将译文粘贴到 WhatsApp 输入框（**不发送**），人工核对后按回车发送。

**打包**
```bat
build_whatsapp.bat
```
产物：`dist\tbz翻译器-WhatsApp.exe`（首次运行需联网让 Selenium Manager 自动下载匹配的 chromedriver）。

**注意事项**
- 需安装 **Chrome**（未安装时自动回退使用 **Microsoft Edge**）；
- 监听的是浏览器中**当前打开的聊天窗口**；保持 WhatsApp Web 页面在打开状态；
- WhatsApp 页面只保留可视消息，若长时间未打开某聊天，历史消息需重新加载（应用按"已读位置"增量处理，已翻译过的消息不会重复翻译）；
- 网页版界面结构可能随 WhatsApp 更新变化，若失效请反馈以更新选择器。

## 四、配置文件说明（config.ini）

```ini
[deepseek]
api_key =                  ; DeepSeek API Key（留空时首次启动会引导输入）
base_url = https://api.deepseek.com   ; OpenAI 兼容接口地址
model = deepseek-chat      ; 模型名

[app]
default_target_lang = en   ; 对方为中文时的默认目标语言
poll_interval = 2          ; 消息轮询间隔（秒，最小 1）
window_x = 1000            ; 悬浮窗初始 X 坐标
window_y = 500             ; 悬浮窗初始 Y 坐标
; WhatsApp 版登录模式：1=复用系统 Edge/Chrome 配置（直接用已登录会话，需先关闭浏览器）；0=独立配置目录（首次扫码一次）
whatsapp_use_system_profile = 0
```

修改后保存即可，无需重启前删除文件；程序每次启动都会读取。

## 五、常见问题（FAQ）

**1. 状态栏提示「微信连接失败」？**
- 确认微信已登录、已打开某个聊天窗口；
- 确认 `wxauto` 已正确安装（见第 8 条）；
- 微信更新后自动化接口可能变化，等待 wxauto 发布新版本。

**2. 点击「填入微信」没有反应？**
- 确认当前微信窗口已打开一个聊天（程序通过 wxauto 定位输入框，需要聊天窗口存在）；
- 若微信以**管理员身份**运行，请同样以管理员身份运行本程序（否则系统禁止注入按键）；
- 若状态栏提示「未找到微信窗口」，确认微信主窗口标题包含「微信」二字（企业微信/多开需自行调整）；
- 检查是否被输入法、安全软件拦截 `Ctrl+V`；程序内置回退方案（强制前台 + 点击输入区 + 系统级 Ctrl+V）。

**3. 翻译失败 / 报错？**
- API Key 错误、过期或余额不足；
- 网络无法访问 `api.deepseek.com`（代理、防火墙）；
- 输入仅为翻译指令（如"翻译"、"帮我翻译"）时会被提示输入内容过短——请直接输入要翻译的中文；
- 若译文返回 "Here is the translation..." 之类模板文字，程序已内置元回复检测与自动重试，通常重试一次即可得到正常译文；
- 查看 exe 同目录的 `translator.log` 获取详细错误。

**4. 打包后报错找不到 langdetect 数据？**
- 打包命令缺少 `--collect-data langdetect`，请使用 `build.bat` 或补上该参数重新打包。

**5. 杀毒软件报毒/误报？**
- PyInstaller 单文件 exe 常见误报，添加信任或使用代码签名证书。

**6. 目标语言没有自动切换？**
- 消息过短（如 "ok"）时语言检测可能失败，可手动下拉选择；
- 确认微信焦点窗口就是目标客户聊天窗口（监听的是当前选中窗口）。

**7. 日志在哪里？**
- 源码运行：项目目录 `translator.log`；exe 运行：exe 同目录 `translator.log`。

**8. `pip install` 报 "No matching distribution found for wxauto"？**
- 这是正常的：wxauto 已从 PyPI 下架，无法通过 pip 直接安装；
- 解决办法：浏览器打开 [github.com/cluic/wxauto](https://github.com/cluic/wxauto) → 绿色 **Code** → **Download ZIP** → 重命名为 `wxauto.zip` 放到项目目录 → 重新运行 `build.bat`（会自动安装）；
- 或把解压后的 `wxauto` 文件夹放到项目根目录（源码运行时直接用）。

## 六、注意事项与免责声明

- 本工具**只负责粘贴，绝不自动发送**，发送前请务必人工核对译文；
- 微信 PC 客户端自动化（wxauto）可能违反微信用户协议，**请仅用于个人外贸业务场景，风险自负**；
- 本工具不保存任何聊天记录，仅将你输入的中文文本发送给 DeepSeek API 用于翻译；
- GUI 使用 PyQt6（GPLv3/商业双许可）：个人内部使用无限制；如需对外商业分发，请评估 PyQt6 许可要求（或改用 PySide6/LGPL 版本，接口基本兼容）。
