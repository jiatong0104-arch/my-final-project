// 頭貼裁切：選好照片後跳出視窗，拖曳、縮放決定要留哪一塊。
// 裁好的 512×512 圖片會放回原本的檔案欄位，跟著表單一起送出；伺服器照樣會檢查格式。
(() => {
  const input = document.getElementById("id_avatar");
  const box = document.querySelector("[data-avatar-preview]");
  const again = document.querySelector("[data-avatar-again]");
  const dialog = document.getElementById("avatar-crop");
  if (!input || !box || !dialog || !dialog.showModal) return;

  const stage = dialog.querySelector("[data-stage]");
  const photo = dialog.querySelector("[data-photo]");
  const zoom = dialog.querySelector("[data-zoom]");
  const OUTPUT = 512;
  const MAX_ZOOM = 4;
  const original = box.innerHTML;

  let source = null;      // 目前視窗裡的原始照片
  let saved = null;       // 上次按「使用這張」的結果：{ source, file, view }
  let previewUrl = null;
  let photoUrl = null;
  let view = { x: 0.5, y: 0.5, zoom: 1 };  // x、y 是框框中心在照片上的位置（0～1）

  const setFile = (file) => {
    const transfer = new DataTransfer();
    if (file) transfer.items.add(file);
    input.files = transfer.files;
  };

  // 照片至少要填滿框框，所以拖曳和縮放都不能露出空白
  const layout = () => {
    const side = stage.clientWidth;
    const scale = (side / Math.min(photo.naturalWidth, photo.naturalHeight)) * view.zoom;
    const width = photo.naturalWidth * scale;
    const height = photo.naturalHeight * scale;
    const limit = (value, half) => Math.min(1 - half, Math.max(half, value));
    view.x = limit(view.x, side / 2 / width);
    view.y = limit(view.y, side / 2 / height);
    return { side, scale, width, height };
  };

  const draw = () => {
    const { side, width, height } = layout();
    photo.style.width = `${width}px`;
    photo.style.height = `${height}px`;
    photo.style.transform = `translate(${side / 2 - view.x * width}px, ${side / 2 - view.y * height}px)`;
    zoom.value = view.zoom;
  };

  const move = (dx, dy) => {
    const { width, height } = layout();
    view.x -= dx / width;
    view.y -= dy / height;
    draw();
  };

  const setZoom = (value) => {
    view.zoom = Math.min(MAX_ZOOM, Math.max(1, value));
    draw();
  };

  const open = (file, startView) => {
    if (photoUrl) URL.revokeObjectURL(photoUrl);
    photoUrl = URL.createObjectURL(file);
    source = file;
    photo.onload = () => {
      view = { ...(startView || { x: 0.5, y: 0.5, zoom: 1 }) };
      dialog.showModal();
      draw();
    };
    // 瀏覽器讀不了的檔案：不裁切，直接交給伺服器檢查並顯示錯誤
    photo.onerror = () => { saved = null; box.innerHTML = original; again.hidden = true; };
    photo.src = photoUrl;
  };

  // 取消：回到上一次裁好的照片；沒有的話就當作沒選
  const cancel = () => {
    setFile(saved ? saved.file : null);
    dialog.close();
  };

  const confirm = () => {
    const { side, scale } = layout();
    const size = side / scale;
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = OUTPUT;
    const context = canvas.getContext("2d");
    context.fillStyle = "#fff";  // 去背 PNG 的透明處補白色
    context.fillRect(0, 0, OUTPUT, OUTPUT);
    context.imageSmoothingQuality = "high";
    context.drawImage(
      photo,
      view.x * photo.naturalWidth - size / 2, view.y * photo.naturalHeight - size / 2, size, size,
      0, 0, OUTPUT, OUTPUT,
    );
    canvas.toBlob((blob) => {
      if (!blob) { cancel(); return; }
      const file = new File([blob], "avatar.jpg", { type: "image/jpeg" });
      saved = { source, file, view: { ...view } };
      setFile(file);
      if (previewUrl) URL.revokeObjectURL(previewUrl);
      previewUrl = URL.createObjectURL(blob);
      const image = document.createElement("img");
      image.src = previewUrl;
      image.alt = "頭貼預覽";
      image.className = "h-20 w-20 rounded-full object-cover";
      box.replaceChildren(image);
      again.hidden = false;
      dialog.close();
    }, "image/jpeg", 0.92);
  };

  input.addEventListener("change", () => {
    if (input.files[0]) open(input.files[0]);
    else if (saved) setFile(saved.file);  // 開了選檔視窗又取消
  });
  again.addEventListener("click", () => { if (saved) open(saved.source, saved.view); });
  dialog.querySelector("[data-cancel]").addEventListener("click", cancel);
  dialog.querySelector("[data-confirm-crop]").addEventListener("click", confirm);
  dialog.addEventListener("cancel", (event) => { event.preventDefault(); cancel(); });  // 按 Esc
  zoom.addEventListener("input", () => setZoom(Number(zoom.value)));
  window.addEventListener("resize", () => { if (dialog.open) draw(); });

  // 拖曳（滑鼠、手指都適用）；兩根手指可以縮放
  const pointers = new Map();
  const spread = () => {
    const [a, b] = [...pointers.values()];
    return Math.hypot(a.x - b.x, a.y - b.y);
  };
  stage.addEventListener("pointerdown", (event) => {
    stage.setPointerCapture(event.pointerId);
    pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
  });
  stage.addEventListener("pointermove", (event) => {
    const last = pointers.get(event.pointerId);
    if (!last) return;
    const before = pointers.size === 2 ? spread() : 0;
    pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
    if (before) setZoom(view.zoom * (spread() / before));
    else if (pointers.size === 1) move(event.clientX - last.x, event.clientY - last.y);
  });
  ["pointerup", "pointercancel"].forEach((name) => {
    stage.addEventListener(name, (event) => pointers.delete(event.pointerId));
  });
  stage.addEventListener("wheel", (event) => {
    event.preventDefault();
    setZoom(view.zoom * (event.deltaY < 0 ? 1.08 : 1 / 1.08));
  }, { passive: false });
  stage.addEventListener("keydown", (event) => {
    const step = { ArrowLeft: [10, 0], ArrowRight: [-10, 0], ArrowUp: [0, 10], ArrowDown: [0, -10] }[event.key];
    if (!step) return;
    event.preventDefault();
    move(...step);
  });
})();
