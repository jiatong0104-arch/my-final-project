// 教材：選檔當下就檢查數量和大小，不用等上傳完才知道不行（伺服器會再檢查一次）
document.querySelectorAll("[data-materials]").forEach((input) => {
  const box = input.parentElement.querySelector("[data-materials-error]");
  const maxMb = Number(input.dataset.maxMb);
  const maxFiles = Number(input.dataset.maxFiles);
  input.addEventListener("change", () => {
    const files = [...input.files];
    const big = files.find((file) => file.size > maxMb * 1024 * 1024);
    let error = "";
    if (files.length > maxFiles) error = `一次最多選 ${maxFiles} 份，請分次上傳。`;
    else if (big) error = `「${big.name}」太大了，每份上限是 ${maxMb} MB。`;
    box.textContent = error;
    box.hidden = !error;
    if (error) input.value = "";
  });
});
