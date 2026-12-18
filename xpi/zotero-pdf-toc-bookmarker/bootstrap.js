var PDFTOCBookmarker;
var chromeHandle;

function log(msg) {
  Zotero.debug("PDF TOC Bookmarker: " + msg);
}

function install(data, reason) {
  log("Installed");
}

async function startup({ id, version, resourceURI, rootURI }, reason) {
  log("Starting");
  await Zotero.initializationPromise;

  if (!rootURI) {
    rootURI = resourceURI.spec;
  }

  const aomStartup = Components.classes[
    "@mozilla.org/addons/addon-manager-startup;1"
  ].getService(Components.interfaces.amIAddonManagerStartup);
  const manifestURI = Services.io.newURI(rootURI + "manifest.json");
  chromeHandle = aomStartup.registerChrome(manifestURI, [
    ["content", "pdftocbookmarker", rootURI + "chrome/content/"],
  ]);

  const chromeURI = "chrome://pdftocbookmarker/content/";
  const ctx = {
    id,
    version,
    rootURI,
    chromeURI,
    Zotero,
    Services,
    Components,
    PathUtils: globalThis.PathUtils,
    IOUtils: globalThis.IOUtils,
    TextEncoder: globalThis.TextEncoder,
    TextDecoder: globalThis.TextDecoder,
    fetch: globalThis.fetch?.bind(globalThis),
  };
  ctx._globalThis = ctx;

  Services.scriptloader.loadSubScript(
    rootURI + "chrome/content/pdf-toc-bookmarker.js",
    ctx,
    "UTF-8"
  );
  PDFTOCBookmarker = ctx.PDFTOCBookmarker;
  PDFTOCBookmarker.init({ id, version, rootURI, chromeURI });
  PDFTOCBookmarker.addToAllWindows();
}

function onMainWindowLoad({ window }) {
  PDFTOCBookmarker?.addToWindow(window);
}

function onMainWindowUnload({ window }) {
  PDFTOCBookmarker?.removeFromWindow(window);
}

function shutdown(data, reason) {
  log("Shutting down");
  PDFTOCBookmarker?.removeFromAllWindows();
  PDFTOCBookmarker = undefined;
  chromeHandle?.destruct();
  chromeHandle = undefined;
}

function uninstall(data, reason) {
  log("Uninstalled");
}
