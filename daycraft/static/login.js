import { byId, write, showError } from "./ui.js";
const form = byId("access");
const code = form.elements.code;
const submit = form.querySelector('[type="submit"]');
function toggle() {
  code.required = !code.required;
  byId("code-field").hidden = !code.required;
  byId("use-code").textContent = code.required ? "Back to sign in" : "Use an invitation";
  form.querySelector("h1").textContent = code.required ? "Join Daycraft" : "Welcome back";
  form.elements.password.autocomplete = code.required ? "new-password" : "current-password";
  submit.textContent = code.required ? "Create account" : "Sign in";
  showError("access-error");
}
byId("use-code")?.addEventListener("click", toggle);
if (location.hash.startsWith("#invite=") && form.dataset.first === "no") {
  toggle();
  code.value = location.hash.slice(8);
  history.replaceState(null, "", "/");
}
form.addEventListener("submit", async (event) => {
  event.preventDefault();
  submit.disabled = true;
  try {
    await write(code.required ? "/api/signup" : "/api/login", "POST", Object.fromEntries(new FormData(form)));
    location.replace("/");
  } catch (error) {
    showError("access-error", error.message);
    submit.disabled = false;
  }
});
