// Acompanha o progresso das etapas sem recarregar a página enquanto houver alguma rodando.
(function () {
  const list = document.querySelector(".steps");
  if (!list) return;

  const jobId = list.dataset.job;
  const LABELS = {
    pending: "pendente",
    running: "rodando",
    done: "feito",
    error: "erro",
    interrupted: "interrompido",
  };

  // Devolve quantas etapas ainda estão rodando. Recarrega a página quando uma etapa termina
  // (os botões e as mensagens mudam).
  function update(steps) {
    let running = 0;
    let ended = false;
    for (const li of list.querySelectorAll(".step")) {
      if (li.dataset.runnable !== "1") continue; // etapas "em breve" não mudam
      const name = li.dataset.step;
      const state = name ? steps[name] : null;
      if (!state) continue;

      if (li.dataset.status === "running" && state.status !== "running") ended = true;
      li.dataset.status = state.status;

      const percent = Math.round(state.progress * 100);
      const chip = li.querySelector(".chip");
      chip.className = "chip chip-" + state.status;
      chip.textContent = LABELS[state.status] + (state.status === "running" ? " " + percent + "%" : "");

      const bar = li.querySelector("progress");
      if (bar) bar.value = percent;

      let message = li.querySelector(".step-message");
      if (state.message) {
        if (!message) {
          message = document.createElement("span");
          message.className = "step-message";
          li.appendChild(message);
        }
        message.textContent = state.message;
      } else if (message) {
        message.remove();
      }

      if (state.status === "running") running += 1;
    }
    if (ended) location.reload();
    return running;
  }

  async function tick() {
    try {
      const response = await fetch("/api/jobs/" + encodeURIComponent(jobId), { cache: "no-store" });
      if (response.ok) {
        const data = await response.json();
        if (update(data.steps) === 0) return;
      }
    } catch (error) {
      // o app pode ter sido fechado: tenta de novo
    }
    setTimeout(tick, 1500);
  }

  if (list.querySelector('.step[data-status="running"]')) tick();
})();
