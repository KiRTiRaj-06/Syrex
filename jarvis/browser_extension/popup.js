const api = typeof browser !== "undefined" ? browser : chrome;
async function refresh(action = "status") {
  try {
    const result = await api.runtime.sendMessage({action, label: document.getElementById("label").value});
    document.getElementById("status").textContent = result.connected ? "Connected to SYREX on this computer." : "Not connected. " + (result.error || "Start the SYREX desktop app.");
    document.getElementById("tab").textContent = result.tab?.title || "No active tab";
    if (action === "status") document.getElementById("label").value = result.label || "Browser";
  } catch (error) { document.getElementById("status").textContent = error.message; }
}
document.getElementById("select").addEventListener("click", () => refresh("select"));
refresh();
