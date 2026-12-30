// 把題目裡 $...$ 的數學式畫出來；CDN 載入失敗時會保留原本的文字
if (window.renderMathInElement) {
  document.querySelectorAll("[data-math]").forEach((element) => {
    window.renderMathInElement(element, {
      delimiters: [{ left: "$", right: "$", display: false }],
      throwOnError: false,
      strict: "ignore",
    });
  });
}
