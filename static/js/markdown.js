/**
 * Markdown, code-highlighting, sanitization, and KaTeX math rendering.
 */
window.BuddyMarkdown = (() => {
  const escapeHtml = (str) =>
    str
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");

  function protectMath(text) {
    const mathBlocks = [];
    const codeTokens = [];

    // 1. Temporarily mask fenced and inline code so $ inside code isn't treated as math.
    let masked = text.replace(/```[\s\S]*?```|`[^`\n]+`/g, (match) => {
      const idx = codeTokens.length;
      codeTokens.push(match);
      return `@@CODE_TOKEN_${idx}@@`;
    });

    const stash = (expr, display) => {
      const idx = mathBlocks.length;
      mathBlocks.push({ expr, display });
      return `@@MATH_BLOCK_${idx}@@`;
    };

    // 2. Display math: $$...$$ and \[...\]
    masked = masked.replace(/\$\$([\s\S]+?)\$\$/g, (_, expr) => stash(expr, true));
    masked = masked.replace(/\\\[([\s\S]+?)\\\]/g, (_, expr) => stash(expr, true));

    // 3. Inline math: \(...\) and single $...$ (avoid currency like $100 or $50 $60).
    masked = masked.replace(/\\\((.+?)\\\)/g, (_, expr) => stash(expr, false));
    masked = masked.replace(
      /(^|[^\\$])\$(?!\s)([^\n$]+?)(?<!\s)\$(?!\d)/g,
      (_, prefix, expr) => `${prefix}${stash(expr, false)}`
    );

    // 4. Restore masked code tokens.
    masked = masked.replace(/@@CODE_TOKEN_(\d+)@@/g, (_, i) => codeTokens[Number(i)]);
    return { masked, mathBlocks };
  }

  function renderMathExpression(expr, display) {
    if (window.katex && typeof window.katex.renderToString === "function") {
      try {
        return window.katex.renderToString(expr.trim(), {
          displayMode: display,
          throwOnError: false,
          strict: false,
        });
      } catch (_) {
        // Fallback below
      }
    }
    return display ? `<pre>${escapeHtml(expr)}</pre>` : `<code>${escapeHtml(expr)}</code>`;
  }

  function restoreMath(html, mathBlocks) {
    return html.replace(/@@MATH_BLOCK_(\d+)@@/g, (_, i) => {
      const item = mathBlocks[Number(i)];
      if (!item) return "";
      return renderMathExpression(item.expr, item.display);
    });
  }

  function decorateContainer(container) {
    // Add dir="auto" on prose blocks for RTL Urdu/Arabic support.
    container.querySelectorAll("p, h1, h2, h3, h4, h5, h6, ul, ol, blockquote").forEach((el) => {
      el.setAttribute("dir", "auto");
    });

    // Safe external links.
    container.querySelectorAll("a").forEach((a) => {
      a.setAttribute("target", "_blank");
      a.setAttribute("rel", "noopener noreferrer");
    });

    // Wrap tables for horizontal scroll on narrow screens.
    container.querySelectorAll("table").forEach((table) => {
      if (table.parentElement && table.parentElement.classList.contains("table-scroll")) return;
      const wrapper = document.createElement("div");
      wrapper.className = "table-scroll";
      table.parentNode.insertBefore(wrapper, table);
      wrapper.appendChild(table);
    });

    // Enhance code blocks with syntax highlighting + copy button.
    container.querySelectorAll("pre").forEach((pre) => {
      if (pre.parentElement && pre.parentElement.classList.contains("code-block-wrap")) return;

      const codeEl = pre.querySelector("code");
      let lang = "text";
      if (codeEl) {
        const match = codeEl.className.match(/language-([a-zA-Z0-9_+-]+)/);
        if (match) lang = match[1];
        if (window.hljs && typeof window.hljs.highlightElement === "function") {
          try {
            window.hljs.highlightElement(codeEl);
          } catch (_) {
            // Keep unhighlighted code if language isn't supported.
          }
        }
      }

      const wrap = document.createElement("div");
      wrap.className = "code-block-wrap";

      const header = document.createElement("div");
      header.className = "code-block-header";

      const langLabel = document.createElement("span");
      langLabel.textContent = lang;

      const copyBtn = document.createElement("button");
      copyBtn.type = "button";
      copyBtn.className = "code-copy-btn";
      copyBtn.textContent = "Copy";
      copyBtn.addEventListener("click", async () => {
        const raw = codeEl ? codeEl.textContent : pre.textContent;
        try {
          await navigator.clipboard.writeText(raw || "");
          copyBtn.textContent = "Copied!";
          setTimeout(() => {
            copyBtn.textContent = "Copy";
          }, 1500);
        } catch (_) {
          copyBtn.textContent = "Failed";
        }
      });

      header.append(langLabel, copyBtn);
      pre.parentNode.insertBefore(wrap, pre);
      wrap.append(header, pre);
    });
  }

  function renderInto(element, markdownText) {
    const raw = markdownText || "";
    if (!window.marked || !window.DOMPurify) {
      element.textContent = raw;
      element.style.whiteSpace = "pre-wrap";
      return;
    }

    element.style.whiteSpace = "";
    const { masked, mathBlocks } = protectMath(raw);
    const parsedHtml = window.marked.parse(masked, {
      gfm: true,
      breaks: true,
    });
    const cleanHtml = window.DOMPurify.sanitize(parsedHtml, {
      USE_PROFILES: { html: true },
    });
    element.innerHTML = restoreMath(cleanHtml, mathBlocks);
    decorateContainer(element);
  }

  return { renderInto };
})();
