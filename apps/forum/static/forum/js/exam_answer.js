// 作答：送到伺服器對答案，不用換頁。沒有 JavaScript 時會照一般表單送出
// data-answer：choice 單選（點了就對答案）、multi 多選、fill 選填（填好再按「對答案」）
(() => {
  document.querySelectorAll("form[data-answer]").forEach((form) => {
    const kind = form.dataset.answer;
    const result = form.querySelector(".exam-result");
    const options = [...form.querySelectorAll("[name=choice]")];
    const submit = form.querySelector(".exam-submit");
    let again = false; // 同一次裡答錯再答，不另外記一筆
    let busy = false;

    const show = (state, text) => {
      result.className = `exam-result ${state}`;
      result.textContent = text;
      result.hidden = false;
    };

    const clearMarks = () => {
      options.forEach((item) => item.classList.remove("is-right", "is-wrong"));
      form.classList.remove("is-right", "is-wrong");
      result.hidden = true;
    };

    const restart = () => {
      again = false;
      clearMarks();
      [...options, ...form.querySelectorAll(".exam-keys button")].forEach((item) => { item.disabled = false; });
      if (submit) submit.hidden = false;
      options.forEach((item) => {
        if (item.type === "checkbox") item.checked = false;
        else if (item.type === "text") item.value = "";
      });
      options[0].focus();
    };

    if (kind === "multi") form.addEventListener("change", clearMarks);

    if (kind === "fill") {
      const pad = form.querySelector(".exam-keys");
      let active = options[0];
      pad.hidden = false;
      const put = (value) => {
        clearMarks();
        active.value = value;
        const next = options[options.indexOf(active) + 1];
        if (value && next) next.focus();
        else active.focus();
      };
      options.forEach((item) => {
        item.addEventListener("focus", () => {
          active = item;
          options.forEach((other) => other.classList.toggle("is-active", other === item));
        });
        item.addEventListener("keydown", (event) => {
          if (event.ctrlKey || event.metaKey || event.altKey) return;
          if (/^[0-9]$/.test(event.key)) { event.preventDefault(); put(event.key); }
          else if (event.key === "-") { event.preventDefault(); put("−"); }
          else if (event.key === "Backspace") {
            event.preventDefault();
            if (!item.value && options.indexOf(item) > 0) options[options.indexOf(item) - 1].focus();
            active.value = "";
            clearMarks();
          } else if (event.key.length === 1) event.preventDefault();
        });
      });
      pad.addEventListener("click", (event) => {
        const key = event.target.closest("button");
        if (key) put(key.dataset.key);
      });
    }

    form.addEventListener("submit", async (event) => {
      const button = event.submitter;
      event.preventDefault();
      if (busy) return;
      const data = new FormData(form);
      if (kind === "choice") {
        if (!button || button.name !== "choice") return;
        data.set("choice", button.value);
      } else if (kind === "multi" && !data.has("choice")) {
        show("is-wrong", "先勾選你覺得正確的選項。");
        return;
      }
      busy = true;
      if (again) data.set("again", "1");
      try {
        const response = await fetch(form.action, { method: "POST", body: data, headers: { Accept: "application/json" } });
        if (response.status === 401) {
          window.location.href = (await response.json()).login;
          return;
        }
        if (!response.ok) throw new Error(response.status);
        const answer = await response.json();
        again = true;
        const state = answer.correct ? "is-right" : "is-wrong";
        if (kind === "choice") {
          button.classList.add(state);
          button.disabled = true;
        } else form.classList.add(state);
        show(state, answer.message);
        if (answer.correct) {
          [...options, ...form.querySelectorAll(".exam-keys button")].forEach((item) => { item.disabled = true; });
          if (submit) submit.hidden = true;
          const retry = document.createElement("button");
          retry.type = "button";
          retry.textContent = "再做一次";
          retry.addEventListener("click", restart);
          result.append(retry);
        }
      } catch {
        show("is-wrong", "沒有送出去，請檢查網路後再試一次。");
      } finally {
        busy = false;
      }
    });
  });
})();
