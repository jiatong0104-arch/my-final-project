// 上課十分鐘影片：
// 1. 選好檔案就先檢查大小和長度，不用等上傳完才知道不行（伺服器還會再檢查一次）
// 2. 有設定 R2 時，按下送出會先把影片直接傳到 R2（顯示進度），傳完才送出表單
(() => {
  const form = document.querySelector("[data-trial-form]");
  if (!form) return;
  const input = form.querySelector('input[type="file"]');
  const tokenInput = form.querySelector('[name="upload_token"]');
  const csrf = form.querySelector("[name=csrfmiddlewaretoken]").value;
  const errorBox = form.querySelector("[data-trial-error]");
  const button = form.querySelector('button[type="submit"]');
  const buttonText = button.textContent;
  const maxMb = Number(form.dataset.maxMb);
  const maxMinutes = Number(form.dataset.maxMinutes);
  const presignUrl = form.dataset.presignUrl;
  const sizeText = (mb) => (mb >= 1024 ? `${(mb / 1024).toFixed(1)} GB` : `${Math.ceil(mb)} MB`);
  let uploading = false;

  const setBusy = (busy, text = buttonText) => {
    button.disabled = busy;
    button.classList.toggle("opacity-60", busy);
    button.textContent = text;
  };
  const showError = (text) => {
    errorBox.textContent = text;
    errorBox.hidden = !text;
  };

  // 傳到一半要離開頁面時，瀏覽器會先問一次
  window.addEventListener("beforeunload", (event) => {
    if (uploading) event.preventDefault();
  });

  input.addEventListener("change", () => {
    showError("");
    setBusy(false);
    tokenInput.value = "";
    const file = input.files[0];
    if (!file) return;
    if (file.size > maxMb * 1024 * 1024) {
      showError(`這部影片有 ${sizeText(file.size / 1024 / 1024)}，上限是 ${sizeText(maxMb)}。`);
      setBusy(true);
      return;
    }
    // 讓瀏覽器只讀影片資訊；讀不到長度就交給伺服器檢查
    const video = document.createElement("video");
    const url = URL.createObjectURL(file);
    video.preload = "metadata";
    video.onloadedmetadata = () => {
      URL.revokeObjectURL(url);
      if (input.files[0] !== file || uploading || !Number.isFinite(video.duration)) return;
      if (video.duration > maxMinutes * 60 + 10) {
        showError(`影片最長 ${maxMinutes} 分鐘，這部大約 ${(video.duration / 60).toFixed(1)} 分鐘，請剪短後再上傳。`);
        setBusy(true);
      }
    };
    video.onerror = () => URL.revokeObjectURL(url);
    video.src = url;
  });

  const askForUrl = async (file) => {
    const body = new FormData();
    body.append("filename", file.name);
    body.append("size", file.size);
    const response = await fetch(presignUrl, { method: "POST", headers: { "X-CSRFToken": csrf }, body });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.error || "無法開始上傳，請重新整理頁面再試一次。");
    return data;
  };

  const send = (file, target) => new Promise((resolve, reject) => {
    const failed = () => reject(new Error("上傳中斷了，請檢查網路後再按一次上傳。"));
    const xhr = new XMLHttpRequest(); // fetch 看不到上傳進度，所以用 XMLHttpRequest
    xhr.open("PUT", target.url);
    xhr.setRequestHeader("Content-Type", target.content_type);
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable) setBusy(true, `上傳中 ${Math.floor((event.loaded / event.total) * 100)}%，請不要關閉頁面`);
    };
    xhr.onload = () => (xhr.status >= 200 && xhr.status < 300 ? resolve() : failed());
    xhr.onerror = failed;
    xhr.send(file);
  });

  form.addEventListener("submit", async (event) => {
    const file = input.files[0];
    if (!file) return;
    if (!presignUrl) {
      setBusy(true, "上傳中，請不要關閉頁面…");
      return;
    }
    event.preventDefault();
    if (uploading) return;
    uploading = true;
    showError("");
    setBusy(true, "準備上傳…");
    input.disabled = true; // 停用後，送出表單時就不會再帶一次檔案
    try {
      const target = await askForUrl(file);
      await send(file, target);
      tokenInput.value = target.token;
      uploading = false;
      form.submit();
    } catch (error) {
      uploading = false;
      input.disabled = false;
      setBusy(false);
      showError(error.message);
    }
  });
})();
