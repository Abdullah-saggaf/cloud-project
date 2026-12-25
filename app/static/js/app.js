// Small extras. Every page also works without this file.

// Ask before a form that is hard to undo. Forms opt in with data-confirm="Question?"
function askFirst(form) {
  const dialog = document.createElement("dialog");
  const button = form.querySelector("button");
  dialog.className = "confirm";
  dialog.setAttribute("aria-labelledby", "confirm-question");

  const question = document.createElement("p");
  question.id = "confirm-question";
  question.textContent = form.dataset.confirm;

  const go = document.createElement("button");
  go.className = button.classList.contains("secondary") ? "" : "danger-solid";
  go.textContent = button.firstChild.textContent.trim();
  go.addEventListener("click", () => form.submit());

  const stay = document.createElement("button");
  stay.className = "secondary";
  stay.textContent = "Go back";
  stay.addEventListener("click", () => dialog.close());

  const actions = document.createElement("div");
  actions.className = "actions";
  actions.append(stay, go);
  dialog.append(question, actions);
  dialog.addEventListener("close", () => dialog.remove());
  document.body.append(dialog);
  dialog.showModal();
}

// Forms that opt in with data-unsaved ask before the page closes on typed text,
// such as a note, when another button on the page is pressed first.
const unsaved = new Set();
document.addEventListener("input", (event) => {
  const form = event.target.closest("form[data-unsaved]");
  if (form) unsaved.add(form);
});
document.addEventListener("saved", (event) => unsaved.delete(event.target));
window.addEventListener("beforeunload", (event) => {
  if (unsaved.size) event.preventDefault();
});

const lastSent = new WeakMap();

document.addEventListener("submit", (event) => {
  const form = event.target;
  if (event.defaultPrevented) return; // call.js saves this one
  if (form.dataset.confirm) {
    event.preventDefault();
    askFirst(form);
    return;
  }
  // A double click must not send the form twice.
  if (Date.now() - lastSent.get(form) < 3000) {
    event.preventDefault();
    return;
  }
  lastSent.set(form, Date.now());
  unsaved.delete(form);
  // Show that a slow request, such as the AI summary, is running.
  const slow = form.querySelector("button[data-busy]");
  if (slow) {
    slow.textContent = slow.dataset.busy;
    slow.setAttribute("aria-disabled", "true");
    slow.addEventListener("click", (click) => click.preventDefault());
  }
});

// Let people check the password they typed.
for (const input of document.querySelectorAll('input[type="password"]')) {
  const toggle = document.createElement("button");
  toggle.type = "button";
  toggle.className = "show-password";
  toggle.textContent = "Show";
  toggle.setAttribute("aria-label", "Show password");
  toggle.setAttribute("aria-pressed", "false");
  toggle.addEventListener("click", () => {
    const show = input.type === "password";
    input.type = show ? "text" : "password";
    toggle.textContent = show ? "Hide" : "Show";
    toggle.setAttribute("aria-pressed", String(show));
  });
  const box = document.createElement("div");
  box.className = "password-box";
  input.replaceWith(box);
  box.append(input, toggle);
}
