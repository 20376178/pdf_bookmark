(function () {
  function $(id) {
    return document.getElementById(id);
  }

  function alertError(message) {
    Services.prompt.alert(window, "PDF TOC Bookmarker", message);
  }

  window.addEventListener("DOMContentLoaded", () => {
    const io = window.arguments?.[0] || {};
    const defaults = io.defaults || {};

    $("item-title").textContent = io.title || "PDF";
    $("file-path").textContent = io.path || "";
    $("toc-pages").value = defaults.tocPages || "";
    $("page-offset").value = defaults.pageOffset || "";
    const layoutValue = defaults.tocLayout === "single" ? "single" : "double";
    document.querySelector(`input[name="toc-layout"][value="${layoutValue}"]`).checked = true;

    $("cancel").addEventListener("click", () => {
      io.ok = false;
      window.close();
    });

    $("ok").addEventListener("click", () => {
      const tocPages = $("toc-pages").value.trim();
      const pageOffset = $("page-offset").value.trim();

      if (!tocPages) {
        alertError("请填写目录所在 PDF 页码，例如 11-20。");
        return;
      }
      if (pageOffset && !/^-?\d+$/.test(pageOffset)) {
        alertError("页码偏移量必须是整数；也可以留空。");
        return;
      }
      io.ok = true;
      io.options = {
        tocPages,
        pageOffset,
        tocLayout: document.querySelector('input[name="toc-layout"]:checked')?.value || "double",
      };
      window.close();
    });
  });
})();
