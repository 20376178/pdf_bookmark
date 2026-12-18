# PDF TOC Bookmarker for Zotero 7

这个 Zotero 插件会在 Zotero 条目右键菜单中增加“给 PDF 添加目录书签...”。

## 用法

1. 在 Zotero 中选择 `book` 类型条目，或选择该书条目下的 PDF 附件。
2. 右键选择“给 PDF 添加目录书签...”。
3. 在弹窗中填写：
   - 目录所在 PDF 页码，例如 `11-20`
   - 页码偏移量，留空时默认使用目录最后一页
   - 目录版式，默认双栏；老书单栏目录选单栏
   - 最大书签层级
   - Python 命令，Windows 通常为 `py`，macOS/Linux 通常为 `python3`
4. 插件会原地覆盖该 PDF，不生成新 PDF。

## Python 依赖

文本版 PDF：

```powershell
py -3 -m pip install pymupdf
```

扫描版 PDF 还需要 OCR：

```powershell
py -3 -m pip install rapidocr-onnxruntime
```

## 注意

写入前请关闭正在打开的 PDF 阅读窗口，包括 Zotero 阅读器、Adobe Acrobat、浏览器预览和同步软件占用。否则 Windows 可能拒绝覆盖原文件。
