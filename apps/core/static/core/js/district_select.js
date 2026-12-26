// 「縣市 → 鄉鎮市區」連動選單：選了縣市，行政區只留下那個縣市的。
// 行政區選單原本就有全部選項（依縣市分組），所以沒有 JavaScript 也能用。
document.querySelectorAll("select[data-district-for]").forEach((select) => {
  const city = select.form.querySelector(`[name="${select.dataset.districtFor}"]`);
  const empty = select.querySelector('option[value=""]');
  const groups = new Map([...select.querySelectorAll("optgroup")].map((group) => [group.label, [...group.children]]));

  const sync = () => {
    const chosen = select.value;
    const options = groups.get(city.selectedOptions[0]?.text) || [];
    select.replaceChildren(empty, ...options);
    select.value = options.some((option) => option.value === chosen) ? chosen : "";
    select.disabled = !options.length; // 還沒選縣市時不能選區，也不會送出
  };
  city.addEventListener("change", sync);
  sync();
});
