// 整段包在函式裡，變數才不會跟其他程式撞名
(() => {
  // 把題目裡 $...$ 的數學式畫出來；CDN 載入失敗時會保留原本的文字
  if (window.renderMathInElement) {
    document.querySelectorAll("[data-math]").forEach((element) => {
      window.renderMathInElement(element, {
        delimiters: [{ left: "$", right: "$", display: false }],
        throwOnError: false,
        strict: "ignore",
      });
    });
    // 留言和大家的問題：只認「插入數學式」放進去的 \\(...\\)，寫價錢的 $ 不會被當成數學式
    window.renderUserMath = (element) => window.renderMathInElement(element, {
      delimiters: [{ left: "\\(", right: "\\)", display: false }],
      throwOnError: false,
      strict: "ignore",
      macros: { "\\differentialD": "\\mathrm{d}", "\\exponentialE": "e", "\\imaginaryI": "i" },
    });
    document.querySelectorAll("[data-user-math]").forEach(window.renderUserMath);
  }

  // 題庫列表：長文章先收起來
  document.querySelectorAll(".exam-passage[data-long]").forEach((passage) => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "exam-unfold";
    button.textContent = "看完整文章";
    passage.classList.add("is-folded");
    passage.after(button);
    button.addEventListener("click", () => {
      const folded = passage.classList.toggle("is-folded");
      button.textContent = folded ? "看完整文章" : "收起文章";
    });
  });

  // 科目選單：電腦版一直打開；手機上選了篩選或換頁之後先收起來
  const menu = document.querySelector("[data-library-menu]");
  if (menu) {
    const label = menu.querySelector("[data-menu-label]");
    menu.addEventListener("toggle", () => { label.textContent = menu.open ? "收起" : "換科目"; });
    if ("folded" in menu.dataset && window.matchMedia("(max-width: 1023px)").matches) menu.open = false;
  }
})();
