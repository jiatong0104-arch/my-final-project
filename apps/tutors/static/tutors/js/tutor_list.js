// 老師列表的 Ajax：換頁、排序、套用篩選時，只向後端要「結果區」那一段 HTML 來替換，
// 不重新載入整個頁面。沒有 JavaScript 的瀏覽器照樣能用一般連結和表單（漸進增強）。

const results = document.getElementById("tutor-results");
const filterForm = document.getElementById("tutor-filter");

// 把表單內容變成網址，例如 /tutors/?q=數學&city=taipei
function formUrl(form) {
  const query = new URLSearchParams(new FormData(form)).toString();
  return `${form.action}?${query}`;
}

async function loadResults(url, { push = true } = {}) {
  // 載入中：結果區變淡、暫時不能點，並告訴螢幕閱讀器「正在更新」
  results.setAttribute("aria-busy", "true");
  results.classList.add("opacity-50", "pointer-events-none");
  try {
    const response = await fetch(url, { headers: { "X-Requested-With": "fetch" } });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    results.innerHTML = await response.text();
    if (push) history.pushState({}, "", url); // 網址列跟著更新，可以分享、重新整理
    results.scrollIntoView({ behavior: "smooth", block: "start" });
  } catch (error) {
    // 出錯（例如網路斷線）：退回一般整頁載入，使用者至少看得到結果
    console.error("老師列表載入失敗，改用整頁載入", error);
    window.location.href = url;
  } finally {
    results.setAttribute("aria-busy", "false");
    results.classList.remove("opacity-50", "pointer-events-none");
  }
}

// 換頁：結果區會被替換，所以把事件綁在外層 section 上（事件委派）
results.addEventListener("click", (event) => {
  const link = event.target.closest("a[data-ajax-page]");
  if (!link) return;
  event.preventDefault();
  loadResults(link.href);
});

// 排序
results.addEventListener("change", (event) => {
  const select = event.target.closest("select[data-ajax-sort]");
  if (!select) return;
  // 左邊篩選表單裡也有一個隱藏的排序欄位，一起更新，之後按「套用篩選」才不會跳回舊排序
  const hiddenSort = filterForm.querySelector('input[name="sort"]');
  if (hiddenSort) hiddenSort.value = select.value;
  loadResults(formUrl(select.form));
});

// 套用篩選
filterForm.addEventListener("submit", (event) => {
  event.preventDefault();
  loadResults(formUrl(filterForm));
});

// 按瀏覽器「上一頁／下一頁」時，載入那個網址的結果（不再新增歷史紀錄）
window.addEventListener("popstate", () => loadResults(window.location.href, { push: false }));
