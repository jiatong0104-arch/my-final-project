// 留言和發問的「插入數學式」：按按鈕寫分數、根號、次方，看到的就是排好的樣子
// 編輯器是 MathLive（MIT 授權），按了才下載；放進文字的是 \(LaTeX\)
(() => {
  const VERSION = "0.112.1";
  const CDN = `https://cdn.jsdelivr.net/npm/mathlive@${VERSION}`;
  const INTEGRITY = "sha384-4ztWFhcaChC/FEfYKRrXK6UyeL1NgnUeU7V6W5J2QKz1EY1P3scRguOxSYpnv5Lt";

  // [按鈕上的樣子, 放進去的內容, 名稱]；#@ 是游標前面選到的東西，#? 是要填的空格
  const GROUPS = [
    ["常用", [
      ["\\frac{a}{b}", "\\frac{#@}{#?}", "分數"], ["\\sqrt{x}", "\\sqrt{#0}", "根號"], ["\\sqrt[n]{x}", "\\sqrt[#?]{#0}", "n 次方根"],
      ["x^{n}", "#@^{#?}", "次方"], ["x_{n}", "#@_{#?}", "下標"], ["\\times", "\\times", "乘"], ["\\div", "\\div", "除"], ["\\pm", "\\pm", "正負"],
      ["|x|", "\\left|#0\\right|", "絕對值"], ["(\\;)", "\\left(#0\\right)", "括號"], ["\\pi", "\\pi", "圓周率"],
    ]],
    ["比較", [
      ["=", "=", "等於"], ["\\ne", "\\ne", "不等於"], ["<", "<", "小於"], [">", ">", "大於"], ["\\le", "\\le", "小於等於"], ["\\ge", "\\ge", "大於等於"],
      ["\\approx", "\\approx", "約等於"], ["\\infty", "\\infty", "無限大"], ["\\Rightarrow", "\\Rightarrow", "推得"],
    ]],
    ["幾何", [
      ["\\angle", "\\angle", "角"], ["\\triangle", "\\triangle", "三角形"], ["{}^{\\circ}", "^{\\circ}", "度"], ["\\overline{AB}", "\\overline{#0}", "線段"],
      ["\\overrightarrow{AB}", "\\overrightarrow{#0}", "向量"], ["\\perp", "\\perp", "垂直"], ["\\parallel", "\\parallel", "平行"], ["\\sim", "\\sim", "相似"], ["\\cong", "\\cong", "全等"],
    ]],
    ["高中", [
      ["\\sin", "\\sin", "sin"], ["\\cos", "\\cos", "cos"], ["\\tan", "\\tan", "tan"], ["\\theta", "\\theta", "theta"], ["\\alpha", "\\alpha", "alpha"], ["\\beta", "\\beta", "beta"],
      ["\\log_{a}", "\\log_{#?}", "對數"], ["\\sum", "\\sum_{#?}^{#?}", "總和"], ["\\lim", "\\lim_{#?\\to#?}", "極限"], ["\\int", "\\int_{#?}^{#?}", "積分"],
      ["\\begin{bmatrix}a&b\\\\c&d\\end{bmatrix}", "\\begin{bmatrix}#?&#?\\\\#?&#?\\end{bmatrix}", "二階矩陣"], ["C^{n}_{k}", "C^{#?}_{#?}", "組合"],
    ]],
    ["理化", [
      ["\\rightarrow", "\\rightarrow", "反應箭頭"], ["\\rightleftharpoons", "\\rightleftharpoons", "可逆反應"], ["\\Delta", "\\Delta", "變化量"],
      ["\\lambda", "\\lambda", "lambda"], ["\\mu", "\\mu", "mu"], ["\\Omega", "\\Omega", "歐姆"], ["\\cdot", "\\cdot", "點"],
    ]],
  ];

  let loading;
  const loadEditor = () => {
    loading ||= new Promise((resolve, reject) => {
      const script = document.createElement("script");
      script.src = `${CDN}/mathlive.min.js`;
      script.integrity = INTEGRITY;
      script.crossOrigin = "anonymous";
      script.onload = () => {
        const Field = window.MathfieldElement || window.MathLive.MathfieldElement;
        Field.fontsDirectory = `${CDN}/fonts`;
        Field.soundsDirectory = null;
        resolve(Field);
      };
      script.onerror = () => { loading = null; reject(new Error("load")); };
      document.head.append(script);
    });
    return loading;
  };

  const element = (tag, className, text) => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text) node.textContent = text;
    if (tag === "button") node.type = "button";
    return node;
  };

  document.querySelectorAll("textarea[data-math-input]").forEach((textarea) => {
    const open = element("button", "math-open", "＋ 插入數學式");
    const panel = element("div", "math-panel");
    const preview = element("div", "math-preview");
    panel.hidden = preview.hidden = true;
    textarea.after(open, panel, preview);

    // 留言裡有數學式時，下面直接顯示送出後的樣子
    const refresh = () => {
      preview.hidden = !textarea.value.includes("\\(");
      if (preview.hidden) return;
      preview.replaceChildren(element("p", "math-preview-title", "送出後會長這樣"), element("p", "math-preview-text", textarea.value));
      window.renderUserMath?.(preview.lastChild);
    };
    textarea.addEventListener("input", refresh);
    refresh();

    let field;
    const build = async () => {
      const Field = await loadEditor();
      field = new Field();
      field.mathVirtualKeyboardPolicy = "manual";
      field.setAttribute("aria-label", "數學式");
      const keys = element("div", "math-keys");
      GROUPS.forEach(([name, buttons]) => {
        const row = element("div", "math-row");
        row.append(element("span", "math-group", name));
        buttons.forEach(([label, latex, title]) => {
          const key = element("button", "math-key");
          key.title = title;
          key.setAttribute("aria-label", title);
          if (window.katex) window.katex.render(label, key, { throwOnError: false });
          else key.textContent = title;
          key.addEventListener("mousedown", (event) => event.preventDefault()); // 不要搶走編輯器的游標
          key.addEventListener("click", () => {
            field.insert(latex, { focus: true, feedback: false, selectionMode: "placeholder" });
          });
          row.append(key);
        });
        keys.append(row);
      });
      const actions = element("div", "math-actions");
      const add = element("button", "math-add", "放進文字裡");
      const cancel = element("button", "math-cancel", "取消");
      actions.append(add, cancel);
      panel.replaceChildren(field, keys, actions);
      field.menuItems = [];

      const close = () => { panel.hidden = true; open.hidden = false; field.value = ""; textarea.focus(); };
      cancel.addEventListener("click", close);
      add.addEventListener("click", () => {
        const latex = field.getValue("latex-without-placeholders").trim();
        if (latex) {
          const at = textarea.selectionStart ?? textarea.value.length;
          textarea.setRangeText(`\\(${latex}\\)`, at, textarea.selectionEnd ?? at, "end");
          textarea.dispatchEvent(new Event("input", { bubbles: true }));
        }
        close();
      });
      // 按 Enter 直接放進去，不要送出整張表單
      field.addEventListener("keydown", (event) => {
        if (event.key === "Enter") { event.preventDefault(); add.click(); }
        if (event.key === "Escape") { event.preventDefault(); close(); }
      }, true);
    };

    open.addEventListener("click", async () => {
      open.hidden = true;
      panel.hidden = false;
      try {
        if (!field) {
          panel.replaceChildren(element("p", "math-loading", "載入中…"));
          await build();
        }
        field.focus();
      } catch {
        panel.hidden = true;
        open.hidden = false;
        open.textContent = "數學式載入失敗，再按一次試試";
      }
    });
  });
})();
