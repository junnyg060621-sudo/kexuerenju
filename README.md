<p align="center"><img src="images/icon.png" width="84" alt="科学忍具图标"></p>
<h1 align="center">科学忍具</h1>
<p align="center">替身倒计时 · 秘卷提示 · 赛前忍者预选</p>
<p align="center">Windows x64　·　MuMu 模拟器　·　v1.0.5 正式版</p>

科学忍具是《火影忍者》手游的非官方桌面工具。可以只开计时和秘卷提示，也可以在匹配前按优先级排好想禁用的忍者。

> **记替身功能仅供好友切磋使用。**

## 下载 v1.0.5

[下载 Windows x64 完整离线安装包（约 253 MB）](https://github.com/junnyg060621-sudo/kexuerenju/releases/download/v1.0.5/Kexuerenju-Setup-x64.exe)

运行安装程序，选择安装目录，完成后在 Windows 搜索「科学忍具」。无需另装 Python。完整离线安装包已包含 Python 和运行依赖，安装和首次启动无需联网，请预留 **1.5 GB** 空间。同步官网头像和检查更新仍需联网。安装包未签名。启动时默认向 GitHub 检查正式版更新，可在工具管理中关闭。有新版时左下角显示绿点，点击「有新版本 → 下载更新」选择保存位置。校验完成后退出客户端，运行安装包，选择原安装目录。

[发布说明](https://github.com/junnyg060621-sudo/kexuerenju/releases/tag/v1.0.5) · [SHA-256 校验值](https://github.com/junnyg060621-sudo/kexuerenju/releases/download/v1.0.5/SHA256SUMS.txt) · [对应源码](https://github.com/junnyg060621-sudo/kexuerenju/archive/refs/tags/v1.0.5.zip) · [反馈问题](https://github.com/junnyg060621-sudo/kexuerenju/issues/new?template=bug.yml)

> 本工具与游戏及模拟器厂商无隶属关系。自动 Ban 默认关闭，开启后会移动鼠标并点击前台窗口，可能影响账号安全。请先核对游戏规则。需要接手时按 **F8** 全局停止。

![科学忍具首页](images/home.png)

## v1.0.5 更新说明

- 完整离线安装包内置 Python 和全部运行依赖，安装后首次启动无需再下载约 224 MB 的依赖。同步官网头像和检查更新仍需联网。
- 自动 Ban 取消多个旧选择时，会用下一排头像复核位置，减少反复滚动。调整点击间隔和按住时间，补点前再次核对红圈与剩余名额。
- 改进宇智波带土「漂泊浪客」的头像识别。只剩他一个目标且距离较远时加快翻页，接近目标后恢复正常速度。

自动 Ban 仍可能漏选，请在倒计时结束前核对。需要手动接管时按 F8。

## v1.0.4 更新说明

- 双方独立计时。永恒万花筒佐助掉豆后先显示问号，匹配到替身音效再确认。未确认时最后 3 秒变红、保留问号且不响铃。须佐能乎佐助沿用普通计时。
- 照美冥满能量时显示绿色 0，零豆也能主动替身。主动替身只耗能量，受击特殊替身还扣一豆。特殊替身按 10 秒、普通替身按 15 秒计时。
- 忽略一次消耗四豆的奥义。识别到仙人模式秘卷时，仅将携带方的冷却时间缩短 10%。

识别到永恒万花筒佐助时，工具会在本机短暂读取默认播放设备的混合声音，可能包含其他应用。只在内存保留最近约 2 秒，不使用麦克风，不保存或上传音频。静音、声音重叠或双方同时掉豆时可能保留问号。除魔等其他扣豆效果仍可能误触发。

## 第一次使用

1. 退出旧版，避免占用 F8。将 **MuMu 模拟器分辨率设为 1600 × 900**，无需修改电脑桌面分辨率。
2. 打开游戏，查看客户端右上角的连接状态。计时和秘卷提示可离线使用。
3. 在「计时浮窗」里直接拖动预览数字。对局中按住 **Ctrl**，用**鼠标左键**拖动浮窗，松开保存。点「恢复位置」可以找回拖到屏幕外的浮窗。在客户端按 **F9** 切换倒计时显示。

![计时浮窗位置、字号、透明度与颜色](images/timer.png)

倒计时根据查克拉变化推断替身时机。技能消耗查克拉可能误触发，特殊替身不扣豆时可能漏记。

## 赛前预选与自动 Ban

1. 点击首页「同步官网头像」。确认后客户端会访问腾讯官网，图片仅缓存在本机。请遵守官网使用条款。同步未完成时可按名称搜索，自动 Ban 保持关闭。
2. 点击「编辑预选」，按 **Ctrl + F** 搜索名字、形态或别名。核对形态后预选 1 至 5 人，把最想禁用的放在第一位。
3. 匹配前开启「自动 Ban」，切回 MuMu，保持列表在顶部。客户端会识别本局名额，保留符合预选的旧选择，尝试取消其他选择、滚动查找目标并锁定。

例如预选 5 人、当局有 3 个名额时，只取前 3 人。预选 2 人、本局有 3 个名额时，优先禁用这 2 人，另 1 位按置顶顺序保留游戏原选。已选中的目标不会重复点击。若原选不足且仍有空位，请手动补选并锁定。空名单不操作。切出 MuMu 会暂停操作，切回后重新核对，游戏倒计时仍在继续。

- 两个飞段条目共用同一头像，暂不支持自动点选。
- 2 至 5 位均使用内置计数识别，无需另装 Tesseract OCR 或英文语言包。超影 5 位仅通过合成画面测试，尚未实机验证。请留意游戏实际名额，必要时按 F8 手动接管。
- 按键提示、相似头像和画面遮挡可能导致误判。**自动 Ban 仍可能漏 Ban，请在倒计时结束前核对，必要时手动补选。**

## 本地数据与反馈

默认不录像、不保存诊断截图。设置、预选、头像缓存、日志和对局文字报告保存在程序目录。手动采集或保存的画面可能包含个人信息。

打开「偏好设置 → 搜索入口与数据管理」可管理本版搜索入口、日志、对局记录和手动录像。安装版可在 Windows「已安装的应用」里卸载，卸载后保留个人数据。

<details>
<summary>查看偏好设置与版本记录</summary>

![偏好设置](images/settings.png)
![关于科学忍具](images/about.png)

</details>

[反馈问题](https://github.com/junnyg060621-sudo/kexuerenju/issues/new?template=bug.yml)时请写明版本、分辨率、窗口模式、操作步骤与实际表现。计时问题请注明忍者形态和查克拉变化，Ban 问题请注明名额和目标顺序。请勿上传账号、聊天、完整程序目录、个人路径或未脱敏的日志和录像。

## 开发和验证

项目自行编写的代码采用 GNU GPL v3，见 LICENSE。安装包随附可编辑的源文件、识别参数、构建脚本和依赖锁定清单。未捆绑游戏截图、忍者头像、游戏录像或上游 Git 历史。角色名称和商标归各自权利人所有。识别用亮度统计、几何轮廓与点对比较规则，模型参数见 src/features.json。程序完全在本机推理。资料或授权有疑问请通过项目 Issues 联系维护者。

在 Windows 10/11 x64 使用 Python 3.13。源码目录先运行以下命令，使用独立虚拟环境。

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: --no-deps --require-hashes -r requirements.txt
.\.venv\Scripts\python.exe -B test_release.py
.\.venv\Scripts\python.exe -B run.py
```

打包需要 .NET Framework 4.x 编译器和 Inno Setup 6.7.3。在干净源码目录运行 `py -3.13 -B build.py "ISCC.exe的完整路径"`。可追加第二个参数指定本地 Python 3.13.13 Windows x64 嵌入包，未指定时从 python.org 下载并校验。第三个参数可指定本地 wheel 缓存目录，默认使用 .downloads。构建时会校验并解包全部依赖，缺失项会在构建机上下载，通过启动探测后生成 out 下的完整离线包。安装版用 `runtime\python.exe -B test_release.py` 离线测试。用 `科学忍具.exe --check-startup` 验证启动，生成 check.json 和窗口预览，不操作游戏。

## 第三方组件

- CPython 3.13.13 嵌入版来自 python.org，适用许可见 runtime/LICENSE.txt。Inno Setup 简体中文翻译来自 jrsoftware/issrc 的 is-6_7_3 版本。
- 使用 PyQt6 与 PyQt6-WebEngine 社区版（GPLv3）、Qt 及 Qt WebEngine、NumPy、OpenCV Headless、Pillow、pywin32、mss 等。依赖在打包时从 PyPI 获取并校验，随安装包一同安装，固定地址和 SHA-256 见 wheels.json。许可与声明见 runtime/Lib/site-packages 下对应组件和 dist-info 目录。
