/**
 * Monaco Editor wrapper with async loader and automatic accessible textarea fallback
 * so code editing works immediately offline or without blocking page navigation.
 */
(function () {
  function mountMonaco(host, textarea) {
    if (typeof window.require === "undefined") return;
    try {
      window.require.config({
        paths: { vs: "https://cdn.jsdelivr.net/npm/monaco-editor@0.52.0/min/vs" }
      });
      window.require(
        ["vs/editor/editor.main"],
        function () {
          textarea.classList.add("hidden");
          host.classList.remove("hidden");
          var editor = window.monaco.editor.create(host, {
            value: textarea.value,
            language: "python",
            theme: document.documentElement.getAttribute("data-theme-mode") === "light"
              ? "vs"
              : "vs-dark",
            minimap: { enabled: false },
            fontSize: 14,
            automaticLayout: true,
            scrollBeyondLastLine: false
          });
          window._thinkcodeMonaco = editor;
          window._thinkcodeDecorations = [];
          editor.onDidChangeModelContent(function () {
            textarea.value = editor.getValue();
            window.dispatchEvent(new CustomEvent("thinkcode:code-edited", { detail: { code: textarea.value } }));
          });
        },
        function () {
          host.classList.add("hidden");
          textarea.classList.remove("hidden");
        }
      );
    } catch (_err) {
      host.classList.add("hidden");
      textarea.classList.remove("hidden");
    }
  }

  function initThinkCodeEditor() {
    var host = document.getElementById("monaco-host");
    var textarea = document.getElementById("code-editor-input");
    if (!host || !textarea) return;

    // Show textarea right away so editor is usable before/without CDN
    host.classList.add("hidden");
    textarea.classList.remove("hidden");
    textarea.addEventListener("input", function () {
      window.dispatchEvent(new CustomEvent("thinkcode:code-edited", { detail: { code: textarea.value } }));
    });

    window.getThinkCodeSource = function () {
      if (window._thinkcodeMonaco) {
        return window._thinkcodeMonaco.getValue();
      }
      return textarea.value;
    };

    window.highlightThinkCodeLine = function (lineNo, mode) {
      var editor = window._thinkcodeMonaco;
      if (editor && window.monaco) {
        if (!lineNo || mode === "clear") {
          window._thinkcodeDecorations = editor.deltaDecorations(
            window._thinkcodeDecorations || [],
            []
          );
          return;
        }
        var cls = mode === "error" ? "thinkcode-line-error" : "thinkcode-line-trace";
        var ln = Math.max(1, Number(lineNo));
        window._thinkcodeDecorations = editor.deltaDecorations(
          window._thinkcodeDecorations || [],
          [
            {
              range: new window.monaco.Range(ln, 1, ln, 1),
              options: { isWholeLine: true, className: cls }
            }
          ]
        );
        editor.revealLineInCenterIfOutsideViewport(ln);
        return;
      }
      // Fallback textarea highlight: scroll & select target line on focus/check
      if (lineNo && mode !== "clear") {
        var lines = textarea.value.split("\n");
        var idx = Math.max(0, Math.min(lines.length - 1, Number(lineNo) - 1));
        textarea.setAttribute("data-active-line", String(idx + 1));
      } else {
        textarea.removeAttribute("data-active-line");
      }
    };

    window.pulseThinkCodeSuccess = function () {
      [host, textarea].forEach(function (node) {
        if (!node) return;
        node.classList.remove("editor-fixed-pulse");
        void node.offsetWidth;
        node.classList.add("editor-fixed-pulse");
      });
    };

    if (typeof window.require !== "undefined") {
      mountMonaco(host, textarea);
      return;
    }

    var loader = document.createElement("script");
    loader.src = "https://cdn.jsdelivr.net/npm/monaco-editor@0.52.0/min/vs/loader.js";
    loader.async = true;
    loader.onload = function () {
      mountMonaco(host, textarea);
    };
    document.head.appendChild(loader);
  }

  document.addEventListener("DOMContentLoaded", initThinkCodeEditor);
})();
