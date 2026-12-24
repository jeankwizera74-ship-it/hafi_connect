// Small enhancements only: every page still works with JavaScript switched off.
document.documentElement.classList.add("js");

const menuButton = document.querySelector(".menu-btn");
const menu = document.getElementById("menu");
menuButton?.addEventListener("click", () => {
  const open = menu.classList.toggle("open");
  menuButton.setAttribute("aria-expanded", String(open));
});

document.querySelectorAll("[data-show-password]").forEach((box) => {
  box.addEventListener("change", () => {
    box.dataset.showPassword.split(" ").forEach((id) => {
      document.getElementById(id).type = box.checked ? "text" : "password";
    });
  });
});

document.querySelectorAll("form").forEach((form) => {
  form.addEventListener("submit", (event) => {
    if (form.dataset.confirm && !window.confirm(form.dataset.confirm)) {
      event.preventDefault();
      return;
    }
    // Stops double bookings or applications on slow connections.
    if ("download" in form.dataset) return;
    event.submitter?.classList.add("busy");
    document.body.classList.add("loading");
    form.querySelectorAll("button").forEach((button) => setTimeout(() => (button.disabled = true), 0));
  });
});

// Re-enable buttons when the user comes back with the Back button.
window.addEventListener("pageshow", () => {
  document.body.classList.remove("loading");
  document.querySelectorAll("button.busy").forEach((button) => button.classList.remove("busy"));
  document.querySelectorAll("button:disabled").forEach((button) => (button.disabled = false));
});

// Registration: only job seekers are asked for a CV. The server checks this too.
const cvBox = document.querySelector("[data-cv]");
const roles = document.querySelectorAll("input[name=role]");
if (cvBox && roles.length) {
  const update = () => {
    const needed = document.querySelector("input[name=role]:checked")?.value === "worker";
    cvBox.hidden = !needed;
    cvBox.querySelector("input").required = needed;
  };
  roles.forEach((radio) => radio.addEventListener("change", update));
  update();
}

// Progress bar while the next page loads (useful on slow mobile data).
document.addEventListener("click", (event) => {
  const link = event.target.closest("a[href]");
  if (!link || event.defaultPrevented || event.button || event.ctrlKey || event.metaKey || event.shiftKey) return;
  if (link.target || link.hasAttribute("download") || link.origin !== location.origin) return;
  if (link.getAttribute("href").startsWith("#") || /\/(export|file)\b/.test(link.pathname)) return;
  document.body.classList.add("loading");
});

// Notifications can be closed.
document.querySelectorAll("main > .flash[role=status]").forEach((box) => {
  const close = document.createElement("button");
  close.type = "button";
  close.className = "close";
  close.textContent = "×";
  close.setAttribute("aria-label", "Close");
  close.addEventListener("click", () => box.remove());
  box.append(close);
});
