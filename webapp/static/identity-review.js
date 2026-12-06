(() => {
  "use strict";

  const els = {
    content: document.querySelector("#review-content"),
    toast: document.querySelector("#review-toast"),
    actor: document.querySelector("#review-actor"),
    key: document.querySelector("#review-key"),
    tabs: document.querySelectorAll(".review-tabs button"),
  };

  const state = { status: "pending" };

  els.actor.value = sessionStorage.getItem("identity-review-actor") || "local-admin";
  els.key.value = sessionStorage.getItem("identity-review-key") || "";
  els.actor.addEventListener("input", () => sessionStorage.setItem("identity-review-actor", els.actor.value));
  els.key.addEventListener("input", () => sessionStorage.setItem("identity-review-key", els.key.value));

  function headers(extra = {}) {
    return {
      "Content-Type": "application/json",
      "X-Admin-Key": els.key.value,
      "X-Admin-Actor": els.actor.value || "local-admin",
      ...extra,
    };
  }

  function toast(message, isError = false) {
    els.toast.textContent = message;
    els.toast.classList.toggle("is-error", isError);
    setTimeout(() => { els.toast.textContent = ""; }, 4000);
  }

  function editionsLabel(editions) {
    if (!editions || !editions.length) return "sem edição associada";
    return editions.map(item => `${item.edition_year}${item.team_name ? ` · ${item.team_name}` : ""}`).join(", ");
  }

  function playerCard(player, side) {
    const card = document.createElement("div");
    card.className = `review-player review-player-${side}`;
    card.innerHTML = `
      <strong>${player.display_name || "(sem nome)"}</strong>
      <span class="review-source">${player.source || "fonte desconhecida"}</span>
      <span class="review-editions">${editionsLabel(player.editions)}</span>
    `;
    return card;
  }

  function candidateCard(item) {
    const card = document.createElement("article");
    card.className = "review-card";
    const pair = document.createElement("div");
    pair.className = "review-pair";
    pair.append(playerCard(item.player_a, "a"), playerCard(item.player_b, "b"));
    card.append(pair);

    const meta = document.createElement("p");
    meta.className = "review-meta";
    meta.textContent = `score ${item.match_score ?? "—"} · motivo: ${item.match_reason || "—"} · sugerido em ${item.created_at ? new Date(item.created_at).toLocaleString("pt-BR") : "—"}`;
    card.append(meta);

    if (item.status === "pending") {
      const actions = document.createElement("div");
      actions.className = "review-actions";
      const confirmButton = document.createElement("button");
      confirmButton.type = "button";
      confirmButton.className = "is-confirm";
      confirmButton.textContent = "Confirmar — é a mesma pessoa";
      confirmButton.addEventListener("click", () => review(item.id, "confirmed"));
      const rejectButton = document.createElement("button");
      rejectButton.type = "button";
      rejectButton.className = "is-reject";
      rejectButton.textContent = "Rejeitar";
      rejectButton.addEventListener("click", () => review(item.id, "rejected"));
      actions.append(confirmButton, rejectButton);
      card.append(actions);
    } else {
      const status = document.createElement("p");
      status.className = "review-status";
      status.textContent = `${item.status} por ${item.reviewed_by || "—"} em ${item.reviewed_at ? new Date(item.reviewed_at).toLocaleString("pt-BR") : "—"}`;
      card.append(status);
    }
    return card;
  }

  async function review(id, decision) {
    try {
      const response = await fetch(`/api/admin/identity-links/${id}`, {
        method: "PUT",
        headers: headers(),
        body: JSON.stringify({ decision }),
      });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      toast(decision === "confirmed" ? "Vínculo confirmado." : "Vínculo rejeitado.");
      load();
    } catch (error) {
      toast(`Falha ao revisar: ${error.message}`, true);
    }
  }

  async function load() {
    els.content.setAttribute("aria-busy", "true");
    try {
      const response = await fetch(`/api/admin/identity-links?status=${encodeURIComponent(state.status)}`, {
        headers: headers(),
      });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const data = await response.json();
      const items = data.items || [];
      els.content.replaceChildren();
      if (!items.length) {
        const empty = document.createElement("p");
        empty.className = "review-empty";
        empty.textContent = "Nenhum candidato neste filtro.";
        els.content.append(empty);
      } else {
        items.forEach(item => els.content.append(candidateCard(item)));
      }
    } catch (error) {
      els.content.replaceChildren();
      const errorNode = document.createElement("p");
      errorNode.className = "review-empty";
      errorNode.textContent = `Não foi possível carregar: ${error.message}. Confira a chave admin.`;
      els.content.append(errorNode);
    } finally {
      els.content.setAttribute("aria-busy", "false");
    }
  }

  els.tabs.forEach(button => {
    button.addEventListener("click", () => {
      state.status = button.dataset.status;
      els.tabs.forEach(candidate => candidate.classList.toggle("is-active", candidate === button));
      load();
    });
  });

  load();
})();
