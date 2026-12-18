# PDF书签自动生成助手 Desktop

本地桌面版，不上传 PDF。支持中文和 English 两种界面。

## 识别与校验

选择 PDF 后启动识别。目录页留空可自动查找，填写 `9-10` 可只识别阅读器显示的第 9、10 页。版式可选自动、单栏或双栏。校验窗口可以查看目录原页和目标页，增删、移动或修改条目。确认写入时才生成或覆盖 PDF。

从 `1.1.1` 起，每张选中的目录页都会从 PDF 文字层读取一次，再用整页 OCR 核对一次。程序按目录顺序匹配标题和印刷页码，补入只在图像中读到的条目。同名同页的两行按出现次数分别保留。它也会检查页码列附近的图像，寻找两次识别都可能漏读的行。

点击 **查看待核对页** 可以看到该页文字解析、整页 OCR 和补入的条数。比如原页有 10 行，文字层读到 4 条、OCR 补入 6 条，可以在右侧原页预览逐行核对。若提示疑似漏行、标题或页码冲突，可在书签列表补行或改字。扫描件太模糊时两次识别仍可能一起遗漏，原页和书签目标页都可以手动翻看。

目录开头的 `1.1`、`1.2` 通常是同级小节，`1.2.1` 通常是下一层。点线右端的数字是印刷页码。实际 PDF 页等于印刷页加偏移量。前言常用 `i`、`ii` 编页，正文又从 `1` 开始，遇到这种重新编号的情况，可给例外条目指定实际 PDF 页。当前程序结合链接、文字坐标和 OCR 读取混合排版的目录，仍要对照原页核对容易混淆的数字、字母和型号。

## 检查更新

从 1.1.2 起，程序启动后约 1.5 秒在后台读取 GitHub 上的清单，也可手动点击“检查更新”。1.1.1 及更早版本的用户请先从 [Releases](https://github.com/PengJunjie20376178/pdf_bookmark/releases) 下载 `win-v` 标签下的 EXE，关闭程序并替换原文件。通过安装脚本创建快捷方式的用户应替换 `%LOCALAPPDATA%\PDFBookmarkAssistant\PDFBookmarkAssistant.exe`。

```text
https://raw.githubusercontent.com/PengJunjie20376178/pdf_bookmark/master/updates/desktop.json
```

## 直接运行

```powershell
Set-Location 'D:\PDF书签自动生成助手\桌面版软件\pdf-bookmark-desktop'
py -3 -m pip install -r requirements-desktop.txt
py -3 pdf_bookmark_desktop.py
```

## 打包成 Windows exe

```powershell
Set-Location 'D:\PDF书签自动生成助手\桌面版软件\pdf-bookmark-desktop'
py -3 --version
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\build_windows.ps1 -ReleaseNotes '本版更新说明'
```

`py -3 --version` 显示打包脚本实际使用的 Python 3 版本。`RemoteSigned` 只在本次 PowerShell 进程中生效。脚本默认会安装所需依赖，已装好时可在命令末尾加 `-SkipInstall`。

打包使用本目录的 `add_pdf_bookmarks_from_toc.py`，同时生成 EXE 和仓库根目录下的 `updates/desktop.json`。

```text
dist\PDFBookmarkAssistant.exe
```

## 安装到本机

```powershell
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\install_windows.ps1
```

安装后会复制 exe 到 `%LOCALAPPDATA%\PDFBookmarkAssistant`，并创建桌面和开始菜单快捷方式。

## 输出方式

- 创建新的带书签 PDF：保留原 PDF，生成一个新文件。
- 直接给原 PDF 创建新书签：覆盖原 PDF 的书签，建议先备份。

## 发布文件

先在 `pdf_bookmark_desktop.py` 中递增 `APP_VERSION`，再打包。按[手动发布步骤](../../README.md#维护者手动发布)上传 EXE 到 `win-v<版本号>` 的 Release 后推送清单。程序会检查版本、对应的 GitHub 附件 URL 和 SHA256。运行打包版时，校验通过后程序退出并由 PowerShell 替换 EXE、重新启动。直接运行 Python 源码时仅下载文件，不替换解释器。
