/* Lightweight local health panel. Kept separate so it survives app.js rebuilds. */
(function () {
  "use strict";
  function mount() {
    if (document.getElementById("hhd-health-button")) return;
    const button = document.createElement("button");
    button.id = "hhd-health-button";
    button.type = "button";
    button.textContent = "🩺 Kiểm tra hệ thống";
    button.style.cssText = "position:fixed;right:16px;bottom:16px;z-index:9999;padding:9px 12px;border:1px solid #475569;border-radius:8px;background:#0f172a;color:#e2e8f0;cursor:pointer";
    button.addEventListener("click", async function () {
      button.disabled = true;
      try {
        const response = await fetch("/api/hhd/diagnostics/system", { cache: "no-store" });
        const data = await response.json();
        const warnings = (data.warnings || []).join("\n") || "Không có cảnh báo dung lượng.";
        const checks = Object.entries(data.checks || {}).map(([key, value]) => {
          const ok = typeof value === "object" ? value.exists !== false : true;
          return `${ok ? "✅" : "❌"} ${key}`;
        }).join("\n");
        const recover = confirm(`HHD Muse v${data.app_version}\n\n${checks}\n\n${warnings}\n\nBấm OK để đưa task treo quá 60 phút về hàng đợi.`);
        if (recover) {
          await fetch("/api/hhd/diagnostics/recover-stale", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ max_age_minutes: 60 }) });
          alert("Đã kiểm tra và phục hồi task treo nếu có.");
        }
      } catch (error) {
        alert(`Không đọc được diagnostics: ${error.message || error}`);
      } finally {
        button.disabled = false;
      }
    });
    document.body.appendChild(button);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", mount);
  else mount();
})();
