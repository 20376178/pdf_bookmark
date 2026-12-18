# PDF TOC Bookmarker for Zotero 9

适用于 Zotero 9.0.4 至 9.x。插件在本机调用 Python，直接为所选 PDF 添加书签。写入前请备份原文件。

## 安装与更新

在 [GitHub Releases](https://github.com/PengJunjie20376178/pdf_bookmark/releases) 找到最新的 `xpi-v` 版本，下载附件中的 `.xpi`。在 Zotero 的“工具 → 插件”中点击齿轮，选择“从文件安装插件”。已有 0.3.8 及更早版本的用户也需要手动安装一次。

从 0.3.9 起，Zotero 通过 [插件更新清单](https://raw.githubusercontent.com/PengJunjie20376178/pdf_bookmark/master/updates/zotero.json) 检查版本、兼容性和下载地址。可在插件管理器中手动检查更新。保留原插件 ID 即可就地升级。

## 用法

1. 选择 PDF 附件。选择父条目时只处理其第一个 PDF。
2. 右键选择“给 PDF 添加目录书签...”。
3. 在弹窗中填写：
   - 目录所在 PDF 页码，例如 `11-20`
   - 页码偏移量，留空时默认使用目录最后一页
   - 目录版式，默认双栏；老书单栏目录选单栏
4. 确认后插件会原地写入书签，最多保留 6 级。

## Python 依赖

Windows 需要可用的 `C:\Windows\py.exe` 和 Python 3。macOS / Linux 使用 `python3`，将以下命令中的 `py -3` 换为 `python3`。处理带文字层的 PDF 需安装 PyMuPDF。

```powershell
py -3 -m pip install pymupdf
```

处理扫描件还需安装 OCR 依赖。

```powershell
py -3 -m pip install rapidocr-onnxruntime
```

## 注意

写入前请关闭正在打开的 PDF 阅读窗口，包括 Zotero 阅读器、Adobe Acrobat、浏览器预览和同步软件占用。否则 Windows 可能拒绝覆盖原文件。

## 在 Windows 上打包

在插件源码目录修改 `manifest.json` 中的 `version`，再运行以下命令。

```powershell
powershell.exe -NoProfile -ExecutionPolicy RemoteSigned -File .\build_xpi.ps1
```

脚本在上一级目录生成 XPI，从包内的 `manifest.json` 读取版本、插件 ID 和兼容范围，计算实际文件的 SHA256 并写入仓库根目录下的 `updates/zotero.json`。先发布标签为 `xpi-v<版本号>` 的 Release 并上传同名附件，再推送这份清单。
