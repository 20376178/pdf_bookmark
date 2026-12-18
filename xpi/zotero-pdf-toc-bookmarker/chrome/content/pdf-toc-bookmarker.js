var PDFTOCBookmarker = {
  id: null,
  version: null,
  rootURI: null,
  chromeURI: null,
  initialized: false,
  menuIDsByWindow: new WeakMap(),
  popupHandlersByWindow: new WeakMap(),
  prefPrefix: "extensions.pdf-toc-bookmarker.",

  init({ id, version, rootURI, chromeURI }) {
    if (this.initialized) return;
    this.id = id;
    this.version = version;
    this.rootURI = rootURI;
    this.chromeURI = chromeURI;
    this.initialized = true;
  },

  log(message) {
    Zotero.debug("PDF TOC Bookmarker: " + message);
  },

  addToAllWindows() {
    for (let win of Zotero.getMainWindows()) {
      if (win.ZoteroPane) {
        this.addToWindow(win);
      }
    }
  },

  addToWindow(win) {
    const doc = win.document;
    const popup = doc.getElementById("zotero-itemmenu");
    if (!popup || doc.getElementById("pdf-toc-bookmarker-menuitem")) {
      return;
    }

    const separator = doc.createXULElement("menuseparator");
    separator.id = "pdf-toc-bookmarker-separator";

    const menuitem = doc.createXULElement("menuitem");
    menuitem.id = "pdf-toc-bookmarker-menuitem";
    menuitem.setAttribute("label", "给 PDF 添加目录书签...");
    menuitem.addEventListener("command", () => {
      this.runForSelection(win).catch((e) => this.handleError(win, e));
    });

    const updateHandler = () => {
      const selected = win.ZoteroPane?.getSelectedItems?.() || [];
      const hasCandidate = selected.some((item) => this.couldHavePDFTarget(item));
      menuitem.hidden = !hasCandidate;
      separator.hidden = !hasCandidate;
    };

    popup.appendChild(separator);
    popup.appendChild(menuitem);
    popup.addEventListener("popupshowing", updateHandler);

    this.menuIDsByWindow.set(win, [separator.id, menuitem.id]);
    this.popupHandlersByWindow.set(win, updateHandler);
  },

  removeFromWindow(win) {
    const doc = win.document;
    const ids = this.menuIDsByWindow.get(win) || [];
    for (let id of ids) {
      doc.getElementById(id)?.remove();
    }
    const popup = doc.getElementById("zotero-itemmenu");
    const handler = this.popupHandlersByWindow.get(win);
    if (popup && handler) {
      popup.removeEventListener("popupshowing", handler);
    }
    this.menuIDsByWindow.delete(win);
    this.popupHandlersByWindow.delete(win);
  },

  removeFromAllWindows() {
    for (let win of Zotero.getMainWindows()) {
      if (win.ZoteroPane) {
        this.removeFromWindow(win);
      }
    }
  },

  couldHavePDFTarget(item) {
    if (!item) return false;
    if (this.isPDFAttachment(item)) return true;
    if (!item.isRegularItem?.() || !item.getAttachments) return false;
    return item.getAttachments()
      .map((id) => Zotero.Items.get(id))
      .some((attachment) => this.isPDFAttachment(attachment));
  },

  isPDFAttachment(item) {
    if (!item?.isAttachment?.()) return false;
    const contentType = item.attachmentContentType || "";
    if (contentType === "application/pdf") return true;
    const filename = item.attachmentFilename || item.getField?.("title") || "";
    return /\.pdf$/i.test(filename);
  },

  async runForSelection(win) {
    const selected = win.ZoteroPane?.getSelectedItems?.() || [];
    if (!selected.length) {
      this.alert(win, "请先选择 Zotero 条目。");
      return;
    }

    const targets = await this.resolveTargets(selected);
    if (!targets.length) {
      this.alert(win, "没有找到可处理的 PDF。请选择 PDF 附件，或选择带 PDF 附件的 Zotero 条目。");
      return;
    }

    const results = [];
    for (let target of targets) {
      const options = await this.openOptionsDialog(win, target);
      if (!options) {
        continue;
      }
      const progress = this.showProcessingProgress(win, target);
      try {
        const result = await this.processTarget(win, target, options);
        progress.item.setText(`处理完成：写入 ${result.inserted} 条书签`);
        progress.item.setProgress(100);
        progress.window.startCloseTimer(5000);
        results.push(result);
      }
      catch (e) {
        progress.item.setText("处理失败");
        progress.item.setError();
        progress.window.startCloseTimer(8000);
        throw e;
      }
    }

    if (results.length) {
      this.alert(win, this.formatSuccessMessage(results));
    }
  },

  async resolveTargets(items) {
    const targets = [];
    const seenAttachmentIDs = new Set();

    for (let item of items) {
      if (this.isPDFAttachment(item)) {
        const parent = item.parentItemID ? Zotero.Items.get(item.parentItemID) : null;
        const target = await this.targetFromAttachment(item, parent);
        if (target && !seenAttachmentIDs.has(item.id)) {
          targets.push(target);
          seenAttachmentIDs.add(item.id);
        }
        continue;
      }

      if (!item.isRegularItem?.() || !item.getAttachments) {
        continue;
      }

      const attachmentIDs = item.getAttachments();
      const pdfAttachments = attachmentIDs
        .map((id) => Zotero.Items.get(id))
        .filter((attachment) => this.isPDFAttachment(attachment));

      if (!pdfAttachments.length) {
        continue;
      }

      const attachment = pdfAttachments[0];
      const target = await this.targetFromAttachment(attachment, item);
      if (target && !seenAttachmentIDs.has(attachment.id)) {
        target.morePDFCount = Math.max(0, pdfAttachments.length - 1);
        targets.push(target);
        seenAttachmentIDs.add(attachment.id);
      }
    }

    return targets;
  },

  showProcessingProgress(win, target) {
    const progressWin = new Zotero.ProgressWindow({
      window: win,
      closeOnClick: false,
    });
    progressWin.changeHeadline("正在处理 PDF");
    const itemProgress = new progressWin.ItemProgress(
      "attachmentPDF",
      target.title
    );
    itemProgress.setProgress(25);
    progressWin.addDescription("正在生成目录书签，请不要关闭或打开正在处理的 PDF。");
    progressWin.show();
    return { window: progressWin, item: itemProgress };
  },

  async targetFromAttachment(attachment, parent) {
    const path = await attachment.getFilePathAsync();
    if (!path) {
      return null;
    }
    return {
      attachment,
      parent,
      path,
      title: parent?.getField("title") || attachment.getField("title") || attachment.attachmentFilename || "PDF",
      attachmentTitle: attachment.getField("title") || attachment.attachmentFilename || "PDF",
    };
  },

  async openOptionsDialog(win, target) {
    const defaults = {
      tocPages: this.getPref("tocPages", ""),
      pageOffset: this.getPref("pageOffset", ""),
      tocLayout: this.getPref("tocLayout", "double"),
    };

    const io = {
      ok: false,
      title: target.morePDFCount
        ? `${target.title}（检测到多个 PDF，将处理：${target.attachmentTitle}）`
        : target.title,
      path: target.path,
      defaults,
      options: null,
    };

    win.openDialog(
      this.chromeURI + "options.xhtml",
      "pdf-toc-bookmarker-options",
      "chrome,centerscreen,modal,resizable=no",
      io
    );

    if (!io.ok || !io.options) {
      return null;
    }

    this.setPref("tocPages", io.options.tocPages);
    this.setPref("pageOffset", io.options.pageOffset);
    this.setPref("tocLayout", io.options.tocLayout);
    return io.options;
  },

  async processTarget(win, target, options) {
    const { scriptPath, runnerPath } = await this.ensurePythonFiles();
    const pythonCommand = this.defaultPythonCommand();
    const maxLevel = "6";
    const args = [];

    args.push(
      scriptPath,
      target.path,
      "--in-place",
      "--toc-pages",
      options.tocPages,
      "--toc-layout",
      options.tocLayout,
      "--max-level",
      maxLevel
    );

    if (options.pageOffset) {
      args.push("--page-offset", String(options.pageOffset));
    }

    this.log(`Running ${pythonCommand} ${args.join(" ")}`);
    const output = await this.runPythonScript(pythonCommand, runnerPath, args, target);
    const inserted = this.extractInsertedCount(output);
    if (inserted === null) {
      throw new Error(
        `处理失败：${target.title}\n\n` +
        `脚本没有返回“完成：写入 N 条书签”的结果，已停止报告完成。\n\n` +
        this.formatScriptOutput(output)
      );
    }
    if (inserted <= 0) {
      throw new Error(
        `处理失败：${target.title}\n\n` +
        `脚本显示写入 0 条书签，PDF 没有被有效修改。\n\n` +
        this.formatScriptOutput(output)
      );
    }
    return { target, inserted, output };
  },

  async runPythonScript(pythonCommand, runnerPath, scriptArgs, target) {
    const resultPath = PathUtils.join(
      PathUtils.profileDir,
      "pdf-toc-bookmarker",
      `result-${Date.now()}-${Math.floor(Math.random() * 1000000)}.json`
    );
    const args = [];
    if (this.isWindowsPyLauncher(pythonCommand)) {
      args.push("-3");
    }
    args.push(runnerPath, resultPath, ...scriptArgs);

    let launchError = null;
    let runnerOutput = "";
    try {
      runnerOutput = await Zotero.Utilities.Internal.subprocess(pythonCommand, args);
    }
    catch (e) {
      launchError = e;
    }

    let result = null;
    try {
      result = await this.waitForResultJSON(resultPath, 45 * 60 * 1000);
    }
    catch (e) {
      if (launchError) {
        throw new Error(
          `处理失败：${target.title}\n\n` +
          `无法启动 Python。\n\n` +
          `请确认 Windows 上存在 C:\\Windows\\py.exe，macOS/Linux 上可执行 python3。\n\n` +
          `原始错误：${launchError.message || launchError}`
        );
      }
      throw new Error(
        `处理失败：${target.title}\n\n` +
        `Python 脚本没有在等待时间内返回结果文件。\n\n` +
        this.formatScriptOutput(runnerOutput)
      );
    }
    finally {
      try {
        await IOUtils.remove(resultPath, { ignoreAbsent: true });
      }
      catch (e) {
        this.log(`Cannot remove result file: ${e.message || e}`);
      }
    }

    const exitCode = Number(result.returncode);
    const cleaned = this.combineResultOutput(result);
    if (exitCode !== 0) {
      throw new Error(
        `处理失败：${target.title}\n\n` +
        this.formatScriptOutput(cleaned) +
        `\n\n文件：${target.path}\n\n` +
        `如果提示无法覆盖输出文件，请关闭 Zotero 阅读器、Adobe 或同步程序中打开的这个 PDF 后重试。`
      );
    }
    return cleaned;
  },

  async waitForResultJSON(path, timeoutMS) {
    const started = Date.now();
    let lastError = null;
    while (Date.now() - started < timeoutMS) {
      try {
        if (await IOUtils.exists(path)) {
          return await this.readResultJSON(path);
        }
      }
      catch (e) {
        lastError = e;
      }
      await this.sleep(500);
    }
    throw lastError || new Error("Timed out waiting for Python result");
  },

  async readResultJSON(path) {
    const bytes = await IOUtils.read(path);
    const text = new TextDecoder().decode(bytes);
    return JSON.parse(text);
  },

  sleep(ms) {
    return new Promise((resolve) => setTimeout(resolve, ms));
  },

  combineResultOutput(result) {
    const parts = [];
    if (result.stdout) {
      parts.push(result.stdout);
    }
    if (result.stderr) {
      parts.push(`[stderr]\n${result.stderr}`);
    }
    if (result.error) {
      parts.push(`[runner]\n${result.error}`);
    }
    return parts.join("\n").trim();
  },

  extractInsertedCount(output) {
    const match = output.match(/PDF_TOC_INSERTED=(\d+)/) || output.match(/写入\s+(\d+)\s+条书签/);
    return match ? Number(match[1]) : null;
  },

  formatSuccessMessage(results) {
    const lines = [`完成：已为 ${results.length} 个 PDF 原地写入书签。`, ""];
    for (let result of results) {
      lines.push(`- ${result.target.title}：${result.inserted} 条`);
      lines.push(`  ${result.target.path}`);
    }
    lines.push("");
    lines.push("如果该 PDF 已在 Zotero 阅读器中打开，请关闭阅读器标签页后重新打开它查看最新书签。");
    return lines.join("\n");
  },

  formatScriptOutput(output) {
    const text = String(output || "").trim();
    if (!text) {
      return "脚本没有输出更多信息。";
    }
    const lines = text.split(/\r?\n/);
    if (lines.length <= 28) {
      return text;
    }
    return [
      ...lines.slice(0, 8),
      "...",
      ...lines.slice(-18),
    ].join("\n");
  },

  defaultPythonCommand() {
    return Zotero.isWin ? "C:\\Windows\\py.exe" : "python3";
  },

  async ensurePythonFiles() {
    const dir = PathUtils.join(PathUtils.profileDir, "pdf-toc-bookmarker");
    await IOUtils.makeDirectory(dir, { ignoreExisting: true, createAncestors: true });
    const scriptPath = PathUtils.join(dir, "add_pdf_bookmarks_from_toc.py");
    const response = await fetch(this.rootURI + "python/add_pdf_bookmarks_from_toc.py");
    const scriptText = await response.text();
    await IOUtils.write(scriptPath, new TextEncoder().encode(scriptText));
    const runnerPath = PathUtils.join(dir, "run_pdf_toc_bookmarker.py");
    await IOUtils.write(runnerPath, new TextEncoder().encode(this.pythonRunnerCode()));
    return { scriptPath, runnerPath };
  },

  pythonRunnerCode() {
    return [
      "import json",
      "import os",
      "import subprocess",
      "import sys",
      "import traceback",
      "",
      "def main():",
      "    result_path = sys.argv[1]",
      "    payload = {'returncode': 99, 'stdout': '', 'stderr': '', 'error': ''}",
      "    try:",
      "        cmd = [sys.executable] + sys.argv[2:]",
      "        env = os.environ.copy()",
      "        env['PYTHONIOENCODING'] = 'utf-8'",
      "        proc = subprocess.run(",
      "            cmd,",
      "            env=env,",
      "            stdout=subprocess.PIPE,",
      "            stderr=subprocess.PIPE,",
      "            text=True,",
      "            encoding='utf-8',",
      "            errors='replace',",
      "        )",
      "        payload.update({",
      "            'returncode': proc.returncode,",
      "            'stdout': proc.stdout or '',",
      "            'stderr': proc.stderr or '',",
      "        })",
      "    except BaseException:",
      "        payload.update({'returncode': 98, 'error': traceback.format_exc()})",
      "    finally:",
      "        with open(result_path, 'w', encoding='utf-8') as f:",
      "            json.dump(payload, f, ensure_ascii=False)",
      "",
      "if __name__ == '__main__':",
      "    main()",
      "",
    ].join("\n");
  },

  isWindowsPyLauncher(command) {
    return /(^|[\\\/])py(?:\.exe)?$/i.test(command.trim());
  },

  getPref(name, fallback) {
    const value = Zotero.Prefs.get(this.prefPrefix + name, true);
    return value === undefined || value === null ? fallback : value;
  },

  setPref(name, value) {
    Zotero.Prefs.set(this.prefPrefix + name, value, true);
  },

  handleError(win, error) {
    Zotero.logError(error);
    this.alert(win, error.message || String(error));
  },

  alert(win, message) {
    Services.prompt.alert(win, "PDF TOC Bookmarker", message);
  },
};
