const element = (id) => document.getElementById(id);
const statusBox = element("login-message");
let checkingCode = false;

function announce(text, error = false) {
  statusBox.hidden = !text;
  statusBox.textContent = text;
  statusBox.dataset.error = error;
}

function stageCode(next) {
  checkingCode = next;
  element("email-address").readOnly = next;
  element("code-field").hidden = !next;
  element("email-code").required = next;
  element("reset-code").hidden = !next;
  element("send-code").textContent = next ? "Verify and sign in" : "Send sign-in code";
  if (!next) element("email-code").value = "";
  element(next ? "email-code" : "email-address").focus();
}

element("reset-code").addEventListener("click", () => { announce(""); stageCode(false); });
element("email-login").addEventListener("submit", async (event) => {
  event.preventDefault();
  const submit = element("send-code");
  submit.disabled = true;
  const payload = {email: element("email-address").value.trim()};
  if (checkingCode) payload.code = element("email-code").value.trim();
  try {
    const reply = await fetch(checkingCode ? "/api/auth/verify" : "/api/auth/email", {
      method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(payload),
    });
    const result = await reply.json();
    if (!reply.ok) throw new Error(typeof result.detail === "string" ? result.detail : "Check the email and code and try again.");
    if (checkingCode) window.location.replace("/");
    else { announce("Check your inbox for a one-time code."); stageCode(true); }
  } catch (error) { announce(error.message, true); }
  finally { submit.disabled = false; }
});

fetch("/api/config").then((response) => response.json()).then((config) => {
  if (!config.google_sign_in) {
    const google = element("google-login");
    google.setAttribute("aria-disabled", "true");
    google.removeAttribute("href");
  }
  if (!config.email_sign_in) element("send-code").disabled = true;
  const error = new URLSearchParams(location.search).get("error");
  if (error === "google_failed") announce("Google sign-in did not finish. Try again.", true);
  else if (!config.google_sign_in && !config.email_sign_in) announce("Public sign-in is awaiting provider setup.");
  else if (!config.google_sign_in) announce("Google sign-in is awaiting setup. You can sign in by email.");
  else if (!config.email_sign_in) announce("Email sign-in is awaiting setup. You can continue with Google.");
}).catch(() => announce("Could not check sign-in availability.", true));
