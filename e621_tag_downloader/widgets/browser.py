"""内嵌浏览器：主页预览 + 部分下载（拦截封面链接并记录）。"""
import json
from urllib.parse import quote_plus

from PySide6.QtCore import QUrl, Signal
from PySide6.QtGui import QColor
from PySide6.QtWebEngineCore import QWebEngineProfile, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView

PLACEHOLDER_HTML = """<!DOCTYPE html><html><head><meta charset="utf-8">
<style>
html, body { margin:0; height:100%; background:#1e1e1e; color:#888;
             font-family:sans-serif; overflow:hidden; }
div { display:flex; height:100%; align-items:center; justify-content:center;
      font-size:15px; }
</style></head><body><div>网页加载失败，点击「预览」或「部分下载」重试</div>
</body></html>"""

# 网页内部滚动条由 Chromium 绘制，需注入 CSS 才能与主体同为深色。
DARK_SCROLLBAR_JS = r"""
(function () {
  if (document.getElementById('__e621_dark_scroll')) return;
  var s = document.createElement('style');
  s.id = '__e621_dark_scroll';
  s.textContent =
    '::-webkit-scrollbar{width:12px;height:12px;background:#1e1e1e;}' +
    '::-webkit-scrollbar-track{background:#1e1e1e;}' +
    '::-webkit-scrollbar-thumb{background:#4a4a4a;border-radius:6px;}' +
    '::-webkit-scrollbar-thumb:hover{background:#6a6a6a;}' +
    '::-webkit-scrollbar-corner{background:#1e1e1e;}' +
    '::-webkit-scrollbar-button{background:#2b2b2b;}';
  (document.head || document.documentElement).appendChild(s);
})();
"""

# 以「指向 /posts/<id> 的链接」为准拦截，不依赖站点的具体 DOM 结构。
SELECTION_JS = r"""
(function () {
  if (window.__e621HookInstalled && window.__e621PartialMode) return;
  window.__e621HookInstalled = true;
  window.__e621PartialMode = true;
  window.__e621Selected = window.__e621Selected || {};

  function badge() {
    var b = document.getElementById('__e621_badge');
    if (!b) {
      b = document.createElement('div');
      b.id = '__e621_badge';
      b.style.cssText = 'position:fixed;top:8px;right:8px;z-index:2147483647;' +
        'background:#c0392b;color:#fff;padding:8px 14px;border-radius:6px;' +
        'font:14px sans-serif;box-shadow:0 2px 8px rgba(0,0,0,.5);pointer-events:none';
      (document.body || document.documentElement).appendChild(b);
    }
    return b;
  }
  window.__e621UpdateBadge = function () {
    try {
      badge().textContent = '已选 ' + Object.keys(window.__e621Selected).length + ' 张';
    } catch (e) {}
  };

  function postLink(el) {
    if (!el || !el.closest) return null;
    var a = el.closest('a[href*="/posts/"]');
    if (!a) return null;
    var m = (a.getAttribute('href') || '').match(/\/posts\/(\d+)/);
    return m ? {id: m[1], href: a.href, anchor: a} : null;
  }

  function boxOf(a) {
    return a.closest('article, .post-preview, .thumb, [data-post-id]') || a;
  }

  function markAll() {
    var links = document.querySelectorAll('a[href*="/posts/"]');
    for (var i = 0; i < links.length; i++) {
      var m = (links[i].getAttribute('href') || '').match(/\/posts\/(\d+)/);
      if (!m) continue;
      var box = boxOf(links[i]);
      if (window.__e621Selected[m[1]]) {
        box.style.outline = '3px solid #e74c3c';
        box.style.outlineOffset = '-3px';
      }
    }
  }

  function handle(ev) {
    if (!window.__e621PartialMode) return;
    var info = postLink(ev.target);
    if (!info) return;
    ev.preventDefault();
    ev.stopImmediatePropagation();
    if (window.__e621Selected[info.id]) {
      delete window.__e621Selected[info.id];
      var box = boxOf(info.anchor);
      box.style.outline = '';
      box.style.outlineOffset = '';
    } else {
      window.__e621Selected[info.id] = info.href;
    }
    markAll();
    window.__e621UpdateBadge();
  }

  document.addEventListener('click', handle, true);
  document.addEventListener('auxclick', handle, true);

  // 只刷新高亮，不在此处改徽标，避免徽标自身 DOM 变更触发递归。
  new MutationObserver(function () {
    markAll();
  }).observe(document.documentElement || document.body, {
    childList: true, subtree: true
  });

  // 站点若重建 body，徽标会丢失；定时补回。
  setInterval(function () {
    markAll();
    window.__e621UpdateBadge();
  }, 1500);

  markAll();
  window.__e621UpdateBadge();
})();
"""


class BrowserWidget(QWebEngineView):
    """内嵌浏览器封装。"""

    selectionChanged = Signal(int)

    def __init__(self, cfg: dict):
        super().__init__()
        self.cfg = cfg
        self._partial_mode = False
        self._placeholder_shown = False
        self._selected_ids: list[int] = []

        profile = QWebEngineProfile.defaultProfile()
        profile.setHttpUserAgent(cfg.get("user_agent", "E621TagDownloader/1.0"))

        settings = self.page().settings()
        settings.setAttribute(QWebEngineSettings.JavascriptEnabled, True)
        settings.setAttribute(QWebEngineSettings.LocalStorageEnabled, True)
        settings.setAttribute(QWebEngineSettings.ShowScrollBars, True)

        self.page().setBackgroundColor(QColor("#1e1e1e"))
        self.page().loadFinished.connect(self._on_loaded)
        self.setHtml(PLACEHOLDER_HTML, QUrl("about:blank"))

    # ---------- 导航 ----------
    def load_home(self) -> None:
        """启动时打开网站主页。"""
        self._partial_mode = False
        self.setUrl(QUrl("https://e621.net/"))

    def show_tag_page(self, tags: list[str]) -> None:
        self._partial_mode = False
        self.setUrl(QUrl(
            "https://e621.net/posts?tags=" + quote_plus(" ".join(tags))
        ))

    def start_partial(self, tags: list[str]) -> None:
        """进入部分下载模式：封面点击只记录不跳转。"""
        self._partial_mode = True
        self._selected_ids = []
        self.setUrl(QUrl(
            "https://e621.net/posts?tags=" + quote_plus(" ".join(tags))
        ))

    def stop_partial(self) -> None:
        self._partial_mode = False
        self.page().runJavaScript("window.__e621PartialMode = false;")

    def _on_loaded(self, ok: bool) -> None:
        if not ok and not self._partial_mode:
            if not self._placeholder_shown:
                self._placeholder_shown = True
                self.setHtml(PLACEHOLDER_HTML, QUrl("about:blank"))
            return
        self._placeholder_shown = False
        if ok:
            self.page().runJavaScript(DARK_SCROLLBAR_JS)
        if ok and self._partial_mode:
            self.page().runJavaScript(SELECTION_JS)

    # ---------- 选择结果 ----------
    def get_selected_ids(self, callback) -> None:
        def wrap(result):
            ids = []
            try:
                data = json.loads(result) if result else {}
                for key in data:
                    if str(key).isdigit():
                        ids.append(int(key))
            except Exception:
                pass
            self._selected_ids = ids
            self.selectionChanged.emit(len(ids))
            callback(ids)
        self.page().runJavaScript(
            "JSON.stringify(window.__e621Selected || {})", wrap
        )

    def clear_selection(self) -> None:
        self.page().runJavaScript(
            "window.__e621Selected = {}; "
            "window.__e621UpdateBadge && window.__e621UpdateBadge();"
            "document.querySelectorAll('a[href*=\"/posts/\"]').forEach(function(a){"
            "var b=a.closest('article, .post-preview, .thumb, [data-post-id]')||a;"
            "b.style.outline='';b.style.outlineOffset='';});"
        )
        self._selected_ids = []
        self.selectionChanged.emit(0)
