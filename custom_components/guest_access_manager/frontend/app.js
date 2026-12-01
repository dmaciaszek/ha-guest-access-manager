/* Guest Access Manager – guest page. No external resources, no innerHTML. */
(() => {
  "use strict";

  const TEXTS = {
    pl: {
      title: "Dostęp do domu",
      pinLabel: "Wpisz kod PIN",
      pinSubmit: "Dalej",
      unlock: "Otwórz drzwi",
      lock: "Zamknij drzwi",
      gate: "Otwórz furtkę",
      locked: "Drzwi są zaryglowane",
      unlocked: "Drzwi są odryglowane",
      busy: "Zamek pracuje…",
      unknown: "Brak połączenia z zamkiem",
      doorOpen: "Drzwi otwarte",
      doorClosed: "Drzwi zamknięte",
      working: "Proszę czekać…",
      done_unlock: "Drzwi odryglowane.",
      done_lock: "Drzwi zaryglowane.",
      done_gate: "Furtka zwolniona.",
      failed: "Nie udało się. Spróbuj ponownie za chwilę.",
      wrongPin: "Nieprawidłowy kod.",
      wait: (s) => `Zbyt wiele prób. Spróbuj ponownie za ${s} s.`,
      network: "Brak połączenia. Spróbuj ponownie.",
      sessionEnded: "Sesja wygasła. Wpisz kod ponownie.",
      closed: "Dostęp jest teraz niedostępny.",
      badLink: "Nieprawidłowy link.",
    },
    en: {
      title: "Home access",
      pinLabel: "Enter your PIN",
      pinSubmit: "Continue",
      unlock: "Unlock door",
      lock: "Lock door",
      gate: "Open gate",
      locked: "The door is locked",
      unlocked: "The door is unlocked",
      busy: "The lock is moving…",
      unknown: "Lock not reachable",
      doorOpen: "Door open",
      doorClosed: "Door closed",
      working: "Please wait…",
      done_unlock: "Door unlocked.",
      done_lock: "Door locked.",
      done_gate: "Gate released.",
      failed: "That did not work. Please try again shortly.",
      wrongPin: "Wrong PIN.",
      wait: (s) => `Too many attempts. Try again in ${s} s.`,
      network: "No connection. Please try again.",
      sessionEnded: "Session ended. Enter the PIN again.",
      closed: "Access is not available right now.",
      badLink: "Invalid link.",
    },
  };
  const T = (navigator.language || "pl").toLowerCase().startsWith("pl") ? TEXTS.pl : TEXTS.en;
  const API = "/api/guest_access_manager/";
  const SESSION_KEY = "gam_session";
  const POLL_MS = 15000;

  const $ = (id) => document.getElementById(id);
  const views = ["view-pin", "view-main", "view-closed"];
  let pollTimer = null;

  const token = new URLSearchParams(location.hash.slice(1)).get("t") || "";

  const storage = {
    get() { try { return sessionStorage.getItem(SESSION_KEY); } catch { return null; } },
    set(v) { try { sessionStorage.setItem(SESSION_KEY, v); } catch { /* ignore */ } },
    clear() { try { sessionStorage.removeItem(SESSION_KEY); } catch { /* ignore */ } },
  };

  function show(view) {
    views.forEach((v) => { $(v).hidden = v !== view; });
    if (view !== "view-main") stopPolling();
  }

  function message(text, kind) {
    const el = $("message");
    el.textContent = text || "";
    el.className = kind || "";
  }

  function closed(text) {
    storage.clear();
    $("closed-text").textContent = text;
    show("view-closed");
  }

  async function api(endpoint, body, session) {
    const headers = { "Content-Type": "application/json" };
    if (session) headers["X-Guest-Session"] = session;
    const response = await fetch(API + endpoint, {
      method: "POST",
      headers,
      body: JSON.stringify(body || {}),
      cache: "no-store",
      credentials: "omit",
      referrerPolicy: "no-referrer",
    });
    let data = {};
    try { data = await response.json(); } catch { /* 404 has no JSON */ }
    return { status: response.status, data };
  }

  function render(data) {
    const lockText = { locked: T.locked, unlocked: T.unlocked, open: T.unlocked,
      locking: T.busy, unlocking: T.busy }[data.lock] || T.unknown;
    $("lock-state").textContent = lockText;
    const door = $("door-state");
    door.hidden = !data.door || !["on", "off"].includes(data.door);
    door.textContent = data.door === "on" ? T.doorOpen : T.doorClosed;
    $("btn-gate").hidden = !data.gate;
  }

  function sessionEnded(status) {
    if (status === 404) { closed(T.closed); return true; }
    if (status === 401) {
      storage.clear();
      show("view-pin");
      message(T.sessionEnded, "err");
      return true;
    }
    return false;
  }

  async function refresh() {
    const session = storage.get();
    if (!session) { show("view-pin"); return; }
    try {
      const { status, data } = await api("status", {}, session);
      if (sessionEnded(status)) return;
      if (status === 200) {
        render(data);
        show("view-main");
        startPolling();
      }
    } catch {
      message(T.network, "err");
    }
  }

  function startPolling() {
    if (!pollTimer) pollTimer = setInterval(refresh, POLL_MS);
  }

  function stopPolling() {
    if (pollTimer) { clearInterval(pollTimer); pollTimer = null; }
  }

  async function login(event) {
    event.preventDefault();
    const pinInput = $("pin");
    const pin = pinInput.value.trim();
    if (!/^[0-9]{1,12}$/.test(pin)) { message(T.wrongPin, "err"); return; }
    $("pin-submit").disabled = true;
    message(T.working);
    try {
      const { status, data } = await api("login", { token, pin });
      if (status === 200 && data.session) {
        storage.set(data.session);
        pinInput.value = "";
        message("");
        await refresh();
      } else if (status === 404) {
        closed(T.closed);
      } else if (status === 429) {
        message(T.wait(data.retry_after || 60), "err");
      } else {
        message(data.retry_after ? T.wait(data.retry_after) : T.wrongPin, "err");
      }
    } catch {
      message(T.network, "err");
    } finally {
      $("pin-submit").disabled = false;
    }
  }

  async function action(event) {
    const name = event.currentTarget.dataset.action;
    const buttons = document.querySelectorAll(".actions button");
    buttons.forEach((b) => { b.disabled = true; });
    message(T.working);
    try {
      const { status, data } = await api("action", { action: name }, storage.get());
      if (sessionEnded(status)) return;
      if (status === 200) {
        render(data);
        message(data.ok ? T[`done_${name}`] : T.failed, data.ok ? "ok" : "err");
      } else {
        message(T.failed, "err");
      }
    } catch {
      message(T.network, "err");
    } finally {
      buttons.forEach((b) => { b.disabled = false; });
    }
  }

  function init() {
    document.documentElement.lang = T === TEXTS.pl ? "pl" : "en";
    document.title = T.title;
    $("title").textContent = T.title;
    $("pin-label").textContent = T.pinLabel;
    $("pin-submit").textContent = T.pinSubmit;
    $("btn-unlock").textContent = T.unlock;
    $("btn-lock").textContent = T.lock;
    $("btn-gate").textContent = T.gate;
    $("pin-form").addEventListener("submit", login);
    document.querySelectorAll(".actions button").forEach((b) => b.addEventListener("click", action));
    document.addEventListener("visibilitychange", () => {
      if (document.visibilityState === "visible" && storage.get()) refresh();
    });

    if (!token) { closed(T.badLink); return; }
    refresh();
  }

  init();
})();
