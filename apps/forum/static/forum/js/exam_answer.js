// 點選項作答：送到伺服器對答案，不用換頁。沒有 JavaScript 時會照一般表單送出
(() => {
  document.querySelectorAll("form[data-answer]").forEach((form) => {
    const buttons = [...form.querySelectorAll("button[name=choice]")];
    const result = form.querySelector(".exam-result");
    let again = false; // 同一次裡答錯再選，不另外記一筆
    let busy = false;

    const restart = () => {
      again = false;
      buttons.forEach((button) => {
        button.disabled = false;
        button.classList.remove("is-right", "is-wrong");
      });
      result.hidden = true;
      buttons[0].focus();
    };

    form.addEventListener("submit", async (event) => {
      const button = event.submitter;
      if (!button || button.name !== "choice") return;
      event.preventDefault();
      if (busy) return;
      busy = true;
      const data = new FormData(form);
      data.set("choice", button.value);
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
        button.classList.add(state);
        button.disabled = true;
        result.className = `exam-result ${state}`;
        result.textContent = answer.message;
        result.hidden = false;
        if (answer.correct) {
          buttons.forEach((item) => { item.disabled = true; });
          const retry = document.createElement("button");
          retry.type = "button";
          retry.textContent = "再做一次";
          retry.addEventListener("click", restart);
          result.append(retry);
        }
      } catch {
        result.className = "exam-result is-wrong";
        result.textContent = "沒有送出去，請檢查網路後再點一次。";
        result.hidden = false;
      } finally {
        busy = false;
      }
    });
  });
})();
