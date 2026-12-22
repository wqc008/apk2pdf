# apk2pdf — 把 APK / XAPK 装进 PDF，点击触发 Android 安装程序

> **AI 辅助声明**：本仓库的代码、文档与 PDF 版式由 AI 助手（WorkBuddy AI）在人类用户的需求、决策与验收下生成，属于 **AI 辅助编写** 代码（详见文末「AI 辅助声明」一节）。使用或二次分发前请自行审阅。

**一个 PDF，里面真的装着 Android 安装包。** 把 `.apk` / `.xapk` 的每个 APK 以标准 PDF 附件（`/Names /EmbeddedFiles`）内嵌，点击页面按钮会调用 Acrobat 的 `exportDataObject({cName, nLaunch:2})` 或 `Launch` 动作，把 APK 释放到系统临时目录并交给注册的 `.apk` 处理程序。**全程离线：没有 `/URI`、没有 `/GoToR`、没有 `launchURL`，不会跳转浏览器；没有 `/OpenAction`、没有 `/AA`、没有文档级脚本，不点就不会发生任何事。**

> **English TL;DR** — `apk2pdf` embeds every APK of an `.apk` / `.xapk` bundle into a PDF as standard embedded files, then wires four user-initiated triggers: a `Link` annotation running `this.exportDataObject({cName, nLaunch:2})`, a `Link` annotation with a `/Launch` action pointing at the embedded FileSpec, `FileAttachment` paperclip annotations with a vector appearance stream, and the plain `/EmbeddedFiles` attachment panel. It is fully offline (zero `/URI` or external actions), never auto-executes, detects `requiredSplitTypes` in split APKs, and verifies byte-exact round-trips with four independent PDF parsers (pikepdf, pypdf, MuPDF, PDFium). AI-assisted code; review before use. Tested on Windows with Chrome 159.0.8154.109 (APKPure XAPK) and an Android 15 emulator.
>
> **Known limitations** — it only works in real PDF readers that honour annotations/embedded files: note-taking apps such as Huawei Notes flatten the page and ignore every attachment, Android readers do not run `exportDataObject`/`Launch`, split APKs (e.g. Chrome) can never be installed from a single tap (`INSTALL_FAILED_MISSING_SPLIT`), 32-bit-only APKs fail on 64-bit-only devices, and managed/kiosk devices block installs by policy. See [§0 局限条件](#0-局限条件known-limitations先读) before trying it.

---

## 0. 局限条件（Known Limitations，先读）

> 这一节记录**实际使用中会直接导致「点了没反应 / 装不上」的条件**，以及本项目**明确不做**的事。很多失败不是 PDF 写错了，而是下面这些前置条件不满足——再改多少版 PDF 也不会变。

| # | 局限条件 | 实际表现 | 说明 / 出路 |
|---|---|---|---|
| 1 | **笔记类应用**（华为笔记、OneNote 等）导入 PDF | 页面变成静态底图或图片，回形针、按钮全部点不了 | 笔记 App 不解析 PDF 注解与附件层；**任何 PDF 特性（附件、Portfolio、JS、Launch）都绕不过**。请改用真正的 PDF 阅读器 |
| 2 | **受管控设备**：学校 / 单位 MDM、应用白名单、单应用 kiosk、家长控制、纯净模式 | 阅读器 / 安装器装不上，或安装被策略拦截 | 本项目**不提供任何绕过管控的方法**；合规做法是找管理员加白名单或由后台推送安装 |
| 3 | **Android 端 PDF 阅读器**（Acrobat Android、WPS、Foxit…） | 基本不执行 `exportDataObject` / `Launch`，只能通过附件面板保存文件 | 手机 / 平板上 PDF 只是「附件容器」：先导出 APK，再用 SAI / APKPure 安装；「点按钮直接启动」只在桌面 Acrobat 成立 |
| 4 | **Split APK**（Chrome 及大多数 App Bundle 应用） | 单装 base 报 `INSTALL_FAILED_MISSING_SPLIT` | 必须把全部 APK 一起交给 XAPK 安装器（SAI / APKPure）或 `adb install-multiple`；**只有单 APK 才可能「点一下进安装器」** |
| 5 | **纯 64 位设备 + 32 位 APK** | `INSTALL_FAILED_NO_MATCHING_ABIS` | 本例 Chrome 包仅含 `armeabi-v7a`；需换 arm64 包或换设备（`adb shell getprop ro.product.cpu.abilist` 可查） |
| 6 | **桌面端不是 Adobe Acrobat**（Chrome / Edge / Firefox / macOS 预览） | 不执行 JS 与 Launch；Chrome / Edge 仅能在工具栏回形针里下载附件 | 完整「点击启动」需 Acrobat Reader，并在 首选项 → 信任管理器 勾选「允许打开非 PDF 文件附件」 |
| 7 | **同包名应用已存在**（不同签名或更高版本） | `INSTALL_FAILED_UPDATE_INCOMPATIBLE` 或 `INSTALL_FAILED_VERSION_DOWNGRADE` | 先卸载旧版；系统预装或被管控的应用可能无法卸载 |
| 8 | **文件体积** | 精简版 83 MB、完整版 166 MB | 低内存设备或老旧阅读器可能打开缓慢；仓库不存放生成物，APK 需自备 |
| 9 | **字体** | 非 Windows 环境找不到中文字体时脚本直接报错退出 | 安装思源黑体 / 文泉驿等，或改 `register_fonts()` 的候选路径 |

### 验证范围（诚实声明）

- **已验证**：附件与源文件逐字节一致（pikepdf / pypdf / MuPDF / PDFium 四个独立解析器回读 SHA-256，qpdf 语法检查 0 警告）；PDF 内无 `/URI`、`/GoToR`、外部 `Launch`、`/OpenAction`、`/AA`；Android 15 模拟器上 base 单装 → `INSTALL_FAILED_MISSING_SPLIT`，四包 `install-multiple` → 通过拆分校验后因 x86_64 模拟器无 32 位 ARM 报 `NO_MATCHING_ABIS`；三页版式经 120 DPI 渲染逐页检查。
- **未验证（环境所限）**：没有在真机 Adobe Acrobat（Windows / macOS）上实际点完「安全确认 → 释放临时文件 → 启动 `.apk` 处理程序」全流程，该行为依据 Adobe 官方 JS API 文档（`exportDataObject` 的 `nLaunch:2` 语义）与 PDF 规范；也没有在真机 Android 阅读器上完成「保存附件 → 调起安装器」的端到端点击测试。欢迎在 Issue 里反馈各阅读器的实测结果。
- **明确不做**：绕过阅读器安全确认、绕过设备管控 / 应用白名单、伪装文件名或图标、自动执行、利用阅读器漏洞、任何外部链接。

---

## 1. 它能做什么

- **把安装包真正放进 PDF**：支持 `.apk`、`.xapk`（APKPure 的 Split APK 包）、`.apks`；XAPK 会被拆成 `base` + 各 `split` + `manifest.json` 逐个内嵌，并按规范写入 `/Params /Size` 与 MD5 `/CheckSum`。
- **识别 Split APK 陷阱**：解析 base APK 的二进制 `AndroidManifest.xml` 字符串池，读出 `requiredSplitTypes`（本例为 `chrome__module,on_demand__module`），在 PDF 第 1 页与终端里直接告警——只装 base 会被 `PackageInstaller` 以 `INSTALL_FAILED_MISSING_SPLIT` 拒绝。
- **四条点击通道**：JS 启动（`exportDataObject`）、`Launch` 动作、回形针 `FileAttachment` 注解、附件面板（`/PageMode /UseAttachments` + `/AF`）。
- **3 页矢量排版**：封面（信息 chips + 一键启动按钮 + 风险提示 + 四通道卡片）、内嵌文件表（可点的回形针与「启动」按钮 + 兼容性矩阵 + 触发链路图）、安装指南（Android / 桌面 Acrobat / adb 命令）+ SHA-256 表 + 结构说明。
- **四解析器回读校验**：`--verify` 用 **pikepdf（qpdf）、pypdf、PyMuPDF、PDFium（Chrome 内核）** 四个独立解析器把附件读回来比对 SHA-256，并跑 qpdf 语法检查。
- **零浏览器跳转**：不包含任何 `/URI`、`/GoToR`、`launchURL`、外部 `Launch` 路径；断网可用。

## 2. 快速开始

```bash
git clone https://github.com/wqc008/apk2pdf.git
cd apk2pdf
pip install -r requirements.txt

# 单个 APK
python apk2pdf.py app.apk

# XAPK → 精简版：内嵌 base + 各 split + manifest.json
python apk2pdf.py "Google+Chrome_159.0.8154.109_APKPure.xapk" -o output/Chrome_159.0.8154.109_PDF_Installer.pdf

# 完整版：再把原始 .xapk 也作为附件塞进去（体积约 +83 MB）
python apk2pdf.py "Google+Chrome_159.0.8154.109_APKPure.xapk" \
    -o output/Chrome_159.0.8154.109_PDF_Installer_Full.pdf --include-xapk

# 只校验已有 PDF（对照源 APK 的 SHA-256）
python apk2pdf.py "Google+Chrome_159.0.8154.109_APKPure.xapk" \
    -o output/Chrome_159.0.8154.109_PDF_Installer.pdf --verify-only
```

依赖：Python 3.10+；生成只需 `reportlab` + `pikepdf`，校验另外用到 `pypdf` / `pymupdf` / `pypdfium2`。
字体：默认使用 Windows 的微软雅黑（`msyh.ttc` / `msyhbd.ttc`）与 Consolas；Linux / macOS 会自动尝试思源黑体、文泉驿、STHeiti 等。

选项：`-o/--output`、`--include-xapk`、`--title`（覆盖应用名）、`--workdir`、`--report <json>`、`--no-verify`、`--verify-only`。

**仓库不包含任何 APK 或生成的 PDF**（见 `.gitignore`，成品 80~170 MB）。请用你自己的合法安装包运行脚本；`docs/sample-report.json` 是一次真实构建的校验报告示例。

## 3. 仓库结构

```
apk2pdf/
├─ apk2pdf.py              # 全部实现（单文件，约 1560 行）
├─ requirements.txt
├─ LICENSE                 # MIT
├─ docs/
│  └─ sample-report.json   # Chrome 159.0.8154.109 精简版构建的四解析器校验报告
├─ .gitignore
└─ README.md
```

## 4. 先例调研：GitHub 上已有类似项目吗？

有，但都是红队 / 恶意投递导向，没有一个面向「透明可用、支持 XAPK、可校验」：

| 项目 | ★ | 做法 | 不足 / 不采用原因 |
|---|---|---|---|
| [e-m3din4/booby-trap-pdf](https://github.com/e-m3din4/booby-trap-pdf) | 119 | PyPDF4 `addAttachment()` + `addJS()`；源码注释里写明 `this.exportDataObject({cName:'binary', nLaunch: 2})`（实际被注释掉），另用 `print()` 弹窗做「JS 执行测试」 | 定位是「innocent-looking PDF + 社工话术」；不支持 XAPK / Split APK；无界面、无校验；依赖已废弃的 PyPDF4 + fpdf |
| [0xbitx/DEDSEC_M2PDF](https://github.com/0xbitx/DEDSEC_M2PDF) | 16 | 把二进制 / ELF 藏进 PDF，另生成 `extract.py` 提取 | 只做隐藏与提取，不负责「点击启动」；同样面向恶意载荷 |
| [0x6rss/WhatsApp-extension-manipulation-PoC](https://github.com/0x6rss/WhatsApp-extension-manipulation-PoC)、[Da7rkx0/…APK-IN-PDF](https://github.com/Da7rkx0/WhatsApp-File-Extension-Exploitation-APK-IN-PDF) | 194 / 11 | 篡改文件扩展名显示，让 APK 看起来像 PDF | 文件名欺骗，不是把 APK 真正嵌入 PDF；不采用 |
| [InfoSecREDD/PolyZip](https://github.com/InfoSecREDD/PolyZip)、[ansemjo/truepolyglot](https://github.com/ansemjo/truepolyglot) | 104 / 80 | PDF + ZIP 多态文件 | APK 是带 v2/v3 整文件签名的 ZIP；在前面拼接 PDF 会破坏签名，Android 11+ 直接拒装，不采用 |

**结论**：核心机制（`/EmbeddedFiles` + `exportDataObject(nLaunch:2)`）在 booby-trap-pdf 里已出现，但它是半成品且带恶意用途。本项目把它重写成透明、可审计、可验证、真正支持 XAPK Split 的工具。

### 相对先例的改进

| 维度 | booby-trap-pdf | apk2pdf |
|---|---|---|
| 透明度 | 伪装成正常 PDF，诱导点击 | 封面明示「PDF 里装了 APK」，每个按钮都标注触发机制与后果 |
| 自动执行 | 试图用 `addJS` 在打开时执行 JS / 打印 | 无 `/OpenAction`、无 `/AA`、无文档级 JS；**只有点击才触发** |
| 外部依赖 | 点击后依赖网络/链接（其二号功能是植入恶意链接） | **零外部链接**：无 `/URI`、无 `/GoToR`、无 `launchURL`，断网可用 |
| 输入格式 | 任意单个二进制，不理解 APK | 解析 `.apk` / `.xapk` / `.apks`：读 `manifest.json`、拆出 base + 各 split、生成 SHA-256 |
| Split APK | 完全忽略（单装 base 必失败） | 解析二进制 `AndroidManifest.xml` 字符串池，识别 `requiredSplitTypes` 并在 PDF 与终端告警 |
| 触发通道 | 只有注释掉的 1 条 | 4 条：JS `exportDataObject`、`Launch`、`FileAttachment` 回形针、`/Names/EmbeddedFiles` 附件面板 |
| 校验 | 无 | 写入 `/Params /Size` + MD5 `/CheckSum`；页面列出 SHA-256；`--verify` 四解析器回读比对 |
| 技术栈 | PyPDF4 + fpdf（均已停止维护） | reportlab + pikepdf（qpdf），PDF 1.7，CJK 字体子集嵌入，XMP 元数据 |
| 交互 | 无 | 3 页矢量排版：封面、文件表、安装指南与校验表 |

## 5. 四条点击通道（同一份 FileSpec，四条路径触发）

| # | 机制 | PDF 里的实现 | 谁支持 |
|---|---|---|---|
| 1 | **JS 启动** | `Link` 注解 → `/A << /S /JavaScript /JS (this.exportDataObject({cName:"…", nLaunch:2})) >>` | Acrobat Reader / Pro（Windows、macOS）。按 Adobe 官方文档：`nLaunch:2` 表示释放到**临时路径**并启动；非 PDF 文件会先弹安全确认；临时文件在 Acrobat 退出时删除 |
| 2 | **Launch 动作** | `Link` 注解 → `/A << /S /Launch /F <间接引用的 FileSpec，含 /EF 流> >>` | Acrobat 桌面版（备选通道；不依赖 JS 引擎） |
| 3 | **回形针注解** | `/Subtype /FileAttachment`，`/FS` 指向同一 FileSpec，`/AP /N` 是自绘的矢量回形针外观流，`/Name /Paperclip` | Acrobat 桌面 / 移动端、WPS、Foxit 等带附件面板的阅读器：双击图标打开或另存 |
| 4 | **附件面板** | `/Names /EmbeddedFiles` 名称树（按键字节序排序）+ `/PageMode /UseAttachments`（Acrobat 打开即显示附件面板）+ `/AF` 关联文件数组 | Chrome / Edge 内置阅读器（工具栏回形针可下载全部附件）；各类提取工具 |

> 通道 3/4 是「保存附件」，是否把 `.apk` 交给系统安装器取决于阅读器与系统；通道 1/2 才是「释放并启动」。PDF 标准本身不允许绕过阅读器的安全确认——这是设计而非缺陷。

## 6. PDF 结构（可自行审计）

```
Catalog
 ├─ /PageMode /UseAttachments          Acrobat 打开即显示附件面板
 ├─ /Lang (zh-CN)  /ViewerPreferences << /DisplayDocTitle true >>
 ├─ /AF [filespec × N]                 关联文件数组（PDF 2.0 阅读器）
 ├─ /Names /EmbeddedFiles /Names [k1 fs1 k2 fs2 …]   （键按字节序升序）
 │     └─ FileSpec: /Type /Filespec /F /UF /Desc /AFRelationship /EF
 │           └─ /EF /F → /Type /EmbeddedFile
 │                /Subtype /application#2Fvnd.android.package-archive
 │                /Filter /FlateDecode
 │                /Params << /Size 原始字节数 /CheckSum <16 字节 MD5> >>
 └─ /Pages
       ├─ 第 1 页  Link(/JavaScript exportDataObject) ×1
       │           Link(/Launch → 内嵌 FileSpec) ×1
       │           Link(/GoTo 第 2 页) ×1
       ├─ 第 2 页  FileAttachment(/Paperclip, /FS, /AP 矢量外观) ×N
       │           Link(/JavaScript exportDataObject) ×N-1
       └─ 第 3 页  安装指南 + SHA-256 表（纯内容）
（没有 /OpenAction，没有 /AA，没有 /AcroForm，没有 /URI、/GoToR、/Launch 外部路径）
```

审计命令：

```bash
qpdf --list-attachments  output/Chrome_159.0.8154.109_PDF_Installer.pdf
qpdf --show-attachment=com.android.chrome.apk output/Chrome_159.0.8154.109_PDF_Installer.pdf > base.apk
python apk2pdf.py "Google+Chrome_159.0.8154.109_APKPure.xapk" -o output/Chrome_159.0.8154.109_PDF_Installer.pdf --verify-only
```

## 7. 实测记录（Chrome 159.0.8154.109 · APKPure XAPK）

输入：`Google+Chrome_159.0.8154.109_APKPure.xapk`（142,679,155 字节；所有 APK 均由 **Google Inc. 原签名**签发，证书 SHA-256 `f0fd6c5b…db83`）

| 内嵌文件 | 大小（字节） | SHA-256 | 角色 |
|---|---:|---|---|
| `com.android.chrome.apk` | 126,916,954 | `0c84dbb9df2199d073232d8f8217bde5f14c5bfcd13671d442a510ca8edb474b` | base（主模块，ABI 仅 `armeabi-v7a`） |
| `chrome.apk` | 8,462,543 | `7e10c6bb27c60c68c0e5f0c6c38cd8119c48c1a846cce5998269662927725c42` | split `chrome`（requiredSplitTypes 要求） |
| `on_demand.apk` | 6,988,263 | `dc0dd298a8b2c04eada4555b9b8e1fd8e42e59f4aa69933ed8f67c5861213110` | split `on_demand`（requiredSplitTypes 要求） |
| `config.en.apk` | 308,008 | `a96fbce9d363e295148f4104bb8ea18eea39496d9d76b97304aa86c2a7bad055` | split `config.en`（英语资源） |
| `manifest.json` | 2,708 | `a7ea445c55e76c3c1ec2da4aafd6d2a575f517cbe23ae9233874bb5efe33fafd` | XAPK 元数据 |

- **自动检测**：从 base APK 的二进制清单字符串池里读到 `requiredSplitTypes = chrome__module,on_demand__module`（minSdk 29，targetSdk 37，versionCode 815410900）。
- **产物**：精简版 83.0 MB（5 附件，12 注解；比 142.7 MB 的 XAPK 还小——APK 里为 16 KB 页对齐而「存储不压缩」的原生库被 FlateDecode 二次压缩）；完整版 165.8 MB（6 附件，14 注解）。
- **四解析器回读**（`--verify`，节选；完整内容见 `docs/sample-report.json`）：

```
附件名                               大小    pikepdf  pypdf  mupdf  pdfium
chrome.apk                       8,462,543      OK     OK     OK      OK
com.android.chrome.apk        126,916,954      OK     OK     OK      OK
config.en.apk                      308,008      OK     OK     OK      OK
manifest.json                        2,708      OK     OK     OK      OK
on_demand.apk                    6,988,263      OK     OK     OK      OK
qpdf 语法检查 ok（警告 0 条）；/OpenAction 存在: False
注解：page1 Link×3；page2 FileAttachment×5 + Link×4
```

`/Params /CheckSum`（MD5）与 `/Params /Size` 逐项核对通过；`/URI`、`/GoToR`、外部 `Launch` 均为 0。

**Android 15（API 35）模拟器实测**（x86_64 + arm64-v8a 镜像，预装 `com.android.chrome` 124.x）：

| 操作 | 真实输出 | 说明 |
|---|---|---|
| `adb install com.android.chrome.apk`（只装 base） | `Failure [INSTALL_FAILED_MISSING_SPLIT: Missing split for com.android.chrome]` | 与 PDF 第 1 页的警告一致：Split 应用只装 base 必被拒 |
| `adb install-multiple com.android.chrome.apk on_demand.apk chrome.apk config.en.apk` | `Failure [INSTALL_FAILED_NO_MATCHING_ABIS: Failed to extract native libraries, res=-113]` | 4 包会话通过了拆分完整性校验，只卡在 ABI：该 APK 仅含 32 位 `armeabi-v7a`，模拟器没有 32 位 ARM 支持。真机若有 32 位 ARM 支持即可正常安装；纯 64 位机型会报同一错误 |

另：单 APK 演示（`1.21.0_..._earphone.apk`，arm64-v8a）在模拟器 `adb install` 成功，并用同一脚本生成了 19.4 MB 的演示 PDF，验证了非 Split 路径的排版与校验。

## 8. 兼容性与限制（重要，请先读）

> 完整的「局限条件」清单见 [§0](#0-局限条件known-limitations先读)。这里补充各端的实际行为细节。

**先排除两类「一定不行」的场景**

- **笔记类应用（实测反馈：华为笔记 / HarmonyOS 3.0）**：导入 PDF 后页面被当作底图 / 图片，回形针与按钮都不响应，也不会被识别为文件。笔记 App 不实现 PDF 注解与附件层，换任何 PDF 写法都无效；请改用 PDF 阅读器，或直接在电脑上处理。
- **受限设备（学校 / 单位管控、应用白名单、单应用模式、家长控制、纯净模式）**：阅读器与安装器无法安装，或安装被策略拦截。请找管理员加白名单 / 后台推送；本项目不提供绕过方法。

**桌面 Acrobat（Windows / macOS）——唯一完整支持点击启动的阅读器**

1. 用 Adobe Acrobat Reader 打开（**不是** Chrome / Edge 内置阅读器）。
2. 首选项 → 信任管理器 → 勾选「允许打开非 PDF 文件附件」；若顶部出现增强安全性提示，选择信任本文档。
3. 点击第 1 页蓝色按钮 → 安全警告选「打开 / 允许」→ Acrobat 把 APK 释放到临时目录并调用系统 `.apk` 处理程序（WSA、Android 模拟器、手机助手等）。系统没有 `.apk` 关联程序时会弹出「打开方式」。
4. 也可双击第 2 页的回形针把 APK 另存出来。

**Chrome / Edge 内置阅读器**：不执行 JS 与 Launch，但工具栏的回形针按钮能列出并下载全部附件（PDFium 已实测能读出全部附件且哈希一致）。**Firefox（PDF.js）、macOS 预览**：不执行，附件入口有限。

**Android 端**

- 阅读器必须先支持附件并愿意把 `.apk` 交给系统安装器（Acrobat Android、WPS 等）；不同版本行为不同；安卓阅读器基本不执行 PDF 里的 `exportDataObject`。
- **Split APK（如 Chrome）**：即使阅读器把某个 APK 交给 PackageInstaller，单独装 base 也会 `INSTALL_FAILED_MISSING_SPLIT`。手机上的正确姿势：把全部 APK 保存出来 → 用 APKPure 客户端 / SAI 等 XAPK 安装器一次装完；或电脑执行 `adb install-multiple …`。
- 只有**单 APK** 才可能「点一下直接进安装器」。
- 32 位 `armeabi-v7a` 的 Chrome 在纯 64 位设备上装不上（`INSTALL_FAILED_NO_MATCHING_ABIS`），与 PDF 无关；可查 `adb shell getprop ro.product.cpu.abilist` 是否包含 `armeabi-v7a`。

**不做什么**：不绕过 Acrobat 的安全确认，不伪装文件名/图标，不利用阅读器漏洞，不自动执行，不含任何外部链接。

## 9. 安全与合规

- 本工具只面向**你自己拥有或有权分发的 APK**。仓库不附带任何 APK；README 中的 Chrome 数据来自公开下载的 APKPure 包，仅用于技术验证。
- PDF 里没有任何隐藏或社工设计：第 1 页就写明里面是 APK、点击后会发生什么；第 2 页列出每个附件的信息；第 3 页给出完整审计方法。
- 不实现、也不建议把该技术用于欺骗他人安装未知应用；在多数司法辖区，未经同意诱导安装应用可能违法。

## 10. AI 辅助声明

- **生成方式**：代码（`apk2pdf.py`）、PDF 矢量排版、本 README 与示例报告由 AI 助手 **WorkBuddy AI** 根据人类用户的需求、评审与验收意见生成和迭代；人类用户负责提出目标、决策与最终验收。
- **可验证性**：所有关键行为（附件逐字节一致、无 `/URI` / 无自动执行动作、Split 检测、模拟器实测结果）均可用 `--verify` 与第 6 节的命令复现，不依赖对 AI 的信任。
- **使用建议**：在把本项目用于生产或分发前，请自行审阅源码；`apk2pdf.py` 顶部也带有同样的 AI 辅助标注。

## 11. 依赖与致谢

- [reportlab](https://www.reportlab.com/)（页面矢量排版）、[pikepdf](https://pikepdf.readthedocs.io/)（qpdf 的 Python 绑定：附件、注解、XMP）
- 校验：[pypdf](https://pypdf.readthedocs.io/)、[PyMuPDF](https://pymupdf.readthedocs.io/)、[pypdfium2](https://github.com/pypdfium2-team/pypdfium2)（PDFium，Chrome 内核）
- 回形针图标：Feather Icons `paperclip`（MIT），路径已转为三次贝塞尔并内联进脚本
- 字体：微软雅黑 / Consolas（仅以子集形式嵌入 PDF，不随仓库分发）

## 12. 许可

[MIT](LICENSE) © 2026 Qiancheng.Wang (wqc008)
