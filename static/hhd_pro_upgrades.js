/* -*- coding: utf-8 -*-
 * HHD Muse AI Studio Pro - Frontend Module Cho Nâng Cấp 2, 3, 4
 * Công ty truyền thông K94 · Hotline / Zalo: 0983 339 397
 * [2] Auto-Movie 1-Click · [3] Gemini Multi-Key Pool & 9Router · [4] Anti-Ban Jitter, Auto-Failover & Telegram/Webhook
 */
(function () {
  "use strict";

  function $id(id) {
    return document.getElementById(id);
  }

  function esc(s) {
    return String(s || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  async function triggerSaveFileAs(filePath, suggestedName, btnEl = null) {
    if (!filePath) return;
    const oldHtml = btnEl ? btnEl.innerHTML : "";
    try {
      if (btnEl) {
        btnEl.disabled = true;
        btnEl.textContent = "⏳ Chọn nơi lưu trên máy tính...";
      }
      const r = await reqJson("/api/hhd/save-file-as", "POST", {
        path: filePath,
        suggested_name: suggestedName || "",
        reveal: true,
      });
      if (r && !r.cancelled && r.saved_path) {
        toast(`✅ Đã lưu thành công về máy: ${r.saved_path}`);
      }
    } catch (e) {
      toast(e.message, true);
    } finally {
      if (btnEl) {
        btnEl.disabled = false;
        btnEl.innerHTML = oldHtml;
      }
    }
  }

  function toast(msg, isErr) {
    const t = $id("toast");
    if (t) {
      t.textContent = msg;
      t.classList.remove("hidden");
      t.style.borderColor = isErr ? "#ef4444" : "#10b981";
      clearTimeout(window.__hhdToastTimer);
      window.__hhdToastTimer = setTimeout(() => t.classList.add("hidden"), 4500);
    }
  }

  async function reqJson(url, method = "GET", body = null) {
    const opts = { method, headers: {} };
    if (body !== null) {
      opts.headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(body);
    }
    const r = await fetch(url, opts);
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.detail || d.error || d.message || `HTTP ${r.status}`);
    return d;
  }

  let amProjects = [];
  let bankChars = [];

  // ===========================================================================
  // MỤC 3 & 4: QUẢN LÝ POOL KEY / 9ROUTER / ANTI-BAN / FAILOVER / TELEGRAM
  // ===========================================================================

  function toggleGatewayFields() {
    const modeSel = $id("hhd-adv-gw-mode");
    if (!modeSel) return;
    const isCustom = modeSel.value === "custom_openai";
    const boxPool = $id("hhd-box-gemini-pool");
    const boxCustom = $id("hhd-box-custom-gw");
    if (boxPool) boxPool.classList.toggle("hidden", isCustom);
    if (boxCustom) boxCustom.classList.toggle("hidden", !isCustom);
  }

  function updatePoolKeyCounter() {
    const ta = $id("hhd-adv-gemini-keys");
    const badge = $id("hhd-pool-key-count");
    if (!ta || !badge) return;
    const cnt = ta.value
      .split(/\r?\n/)
      .map((x) => x.trim())
      .filter((x) => x && !x.startsWith("#")).length;
    badge.textContent = `${cnt} Key trong Pool`;
  }

  function collectAdvConfigFromDom() {
    return {
      ai_pool_enabled: Boolean($id("hhd-adv-pool-enabled")?.checked),
      ai_gateway_mode: $id("hhd-adv-gw-mode")?.value || "gemini_pool",
      gemini_key_pool: ($id("hhd-adv-gemini-keys")?.value || "")
        .split(/\r?\n/)
        .map((x) => x.trim())
        .filter((x) => x && !x.startsWith("#")),
      gemini_pool_model: ($id("hhd-adv-gemini-model")?.value || "gemini-2.5-flash").trim(),
      custom_base_url: ($id("hhd-adv-custom-url")?.value || "").trim(),
      custom_api_keys: ($id("hhd-adv-custom-keys")?.value || "")
        .split(/\r?\n/)
        .map((x) => x.trim())
        .filter(Boolean),
      custom_model: ($id("hhd-adv-custom-model")?.value || "gemini-2.5-flash").trim(),

      antiban_enabled: Boolean($id("hhd-adv-antiban")?.checked),
      jitter_min_sec: parseFloat($id("hhd-adv-jitter-min")?.value || "8"),
      jitter_max_sec: parseFloat($id("hhd-adv-jitter-max")?.value || "20"),
      failover_enabled: Boolean($id("hhd-adv-failover")?.checked),
      failover_max_hops: parseInt($id("hhd-adv-hops")?.value || "2", 10),
      account_cooldown_minutes: parseInt($id("hhd-adv-cooldown-min")?.value || "15", 10),

      telegram_enabled: Boolean($id("hhd-adv-tg-enabled")?.checked),
      telegram_bot_token: ($id("hhd-adv-tg-token")?.value || "").trim(),
      telegram_chat_id: ($id("hhd-adv-tg-chat")?.value || "").trim(),
      webhook_url: ($id("hhd-adv-webhook")?.value || "").trim(),
      notify_on_batch_done: Boolean($id("hhd-adv-notify-done")?.checked),
      notify_on_account_error: Boolean($id("hhd-adv-notify-err")?.checked),
    };
  }

  async function loadAdvancedConfig() {
    try {
      const res = await reqJson("/api/hhd/advanced-config");
      const c = res.config || {};
      const rt = res.runtime || {};

      if ($id("hhd-adv-pool-enabled")) $id("hhd-adv-pool-enabled").checked = c.ai_pool_enabled !== false;
      if ($id("hhd-adv-gw-mode")) $id("hhd-adv-gw-mode").value = c.ai_gateway_mode || "gemini_pool";
      if ($id("hhd-adv-gemini-keys")) $id("hhd-adv-gemini-keys").value = (c.gemini_key_pool || []).join("\n");
      if ($id("hhd-adv-gemini-model")) $id("hhd-adv-gemini-model").value = c.gemini_pool_model || "gemini-2.5-flash";
      if ($id("hhd-adv-custom-url")) $id("hhd-adv-custom-url").value = c.custom_base_url || "http://127.0.0.1:20128/v1";
      if ($id("hhd-adv-custom-keys")) $id("hhd-adv-custom-keys").value = (c.custom_api_keys || []).join("\n");
      if ($id("hhd-adv-custom-model")) $id("hhd-adv-custom-model").value = c.custom_model || "gemini-2.5-flash";

      if ($id("hhd-adv-antiban")) $id("hhd-adv-antiban").checked = c.antiban_enabled !== false;
      if ($id("hhd-adv-jitter-min")) $id("hhd-adv-jitter-min").value = c.jitter_min_sec ?? 8;
      if ($id("hhd-adv-jitter-max")) $id("hhd-adv-jitter-max").value = c.jitter_max_sec ?? 20;
      if ($id("hhd-adv-failover")) $id("hhd-adv-failover").checked = c.failover_enabled !== false;
      if ($id("hhd-adv-hops")) $id("hhd-adv-hops").value = c.failover_max_hops ?? 2;
      if ($id("hhd-adv-cooldown-min")) $id("hhd-adv-cooldown-min").value = c.account_cooldown_minutes ?? 15;

      if ($id("hhd-adv-tg-enabled")) $id("hhd-adv-tg-enabled").checked = Boolean(c.telegram_enabled);
      if ($id("hhd-adv-tg-token")) $id("hhd-adv-tg-token").value = c.telegram_bot_token || "";
      if ($id("hhd-adv-tg-chat")) $id("hhd-adv-tg-chat").value = c.telegram_chat_id || "";
      if ($id("hhd-adv-webhook")) $id("hhd-adv-webhook").value = c.webhook_url || "";
      const savedSecrets = c.secrets_saved || {};
      if ($id("hhd-adv-gemini-keys") && savedSecrets.gemini_key_pool) {
        $id("hhd-adv-gemini-keys").placeholder = `Da luu an toan ${savedSecrets.gemini_key_pool} Gemini key. De trong de giu nguyen.`;
      }
      if ($id("hhd-adv-custom-keys") && savedSecrets.custom_api_keys) {
        $id("hhd-adv-custom-keys").placeholder = `Da luu an toan ${savedSecrets.custom_api_keys} custom key. De trong de giu nguyen.`;
      }
      if ($id("hhd-adv-tg-token") && savedSecrets.telegram_bot_token) {
        $id("hhd-adv-tg-token").placeholder = "Token da duoc ma hoa. De trong de giu nguyen.";
      }
      if ($id("hhd-adv-webhook") && savedSecrets.webhook_url) {
        $id("hhd-adv-webhook").placeholder = "Webhook da duoc ma hoa. De trong de giu nguyen.";
      }
      if ($id("hhd-adv-notify-done")) $id("hhd-adv-notify-done").checked = c.notify_on_batch_done !== false;
      if ($id("hhd-adv-notify-err")) $id("hhd-adv-notify-err").checked = c.notify_on_account_error !== false;

      const statBox = $id("hhd-failover-live-stat");
      if (statBox) {
        const cdList = rt.cooldown_accounts || [];
        statBox.textContent =
          `Đã tự động cứu/đảo nick: ${rt.failover_total_count || 0} lần · Nick đang tạm nghỉ bảo vệ: ${cdList.length} nick`;
      }

      toggleGatewayFields();
      updatePoolKeyCounter();
    } catch (e) {
      console.warn("[HHD Pro] Load adv config warning:", e);
    }
  }

  function bindAdvancedSettingsEvents() {
    const modeSel = $id("hhd-adv-gw-mode");
    if (modeSel) modeSel.onchange = toggleGatewayFields;

    const keyTa = $id("hhd-adv-gemini-keys");
    if (keyTa) keyTa.oninput = updatePoolKeyCounter;

    document.querySelectorAll(".hhd-gw-preset").forEach((btn) => {
      btn.onclick = () => {
        if ($id("hhd-adv-custom-url")) $id("hhd-adv-custom-url").value = btn.dataset.url;
        if ($id("hhd-adv-custom-model") && btn.dataset.model) $id("hhd-adv-custom-model").value = btn.dataset.model;
      };
    });

    const btnSavePool = $id("hhd-btn-save-pool");
    if (btnSavePool) {
      btnSavePool.onclick = async () => {
        try {
          const res = await reqJson("/api/hhd/advanced-config", "POST", collectAdvConfigFromDom());
          toast(`Đã lưu cấu hình AI Pool & Gateway (${res.gemini_pool_count} Gemini Keys)!`);
          loadAdvancedConfig();
        } catch (e) {
          toast(e.message, true);
        }
      };
    }

    const btnTestPool = $id("hhd-btn-test-pool");
    if (btnTestPool) {
      btnTestPool.onclick = async () => {
        const stEl = $id("hhd-pool-test-status");
        try {
          btnTestPool.disabled = true;
          if (stEl) stEl.textContent = "⏳ Đang kiểm tra kết nối...";
          const res = await reqJson("/api/hhd/ai-pool/test", "POST", collectAdvConfigFromDom());
          if (stEl) stEl.textContent = `✅ ${res.message}`;
          toast(res.message, !res.ok);
        } catch (e) {
          if (stEl) stEl.textContent = `❌ ${e.message}`;
          toast(e.message, true);
        } finally {
          btnTestPool.disabled = false;
        }
      };
    }

    const btnSaveProtect = $id("hhd-btn-save-protect");
    if (btnSaveProtect) {
      btnSaveProtect.onclick = async () => {
        try {
          await reqJson("/api/hhd/advanced-config", "POST", collectAdvConfigFromDom());
          toast("Đã lưu cấu hình Bảo Vệ Anti-Ban, Auto-Failover & Thông Báo!");
          loadAdvancedConfig();
        } catch (e) {
          toast(e.message, true);
        }
      };
    }

    const btnClearCd = $id("hhd-btn-clear-cooldowns");
    if (btnClearCd) {
      btnClearCd.onclick = async () => {
        try {
          const res = await reqJson("/api/hhd/protection/clear-cooldowns", "POST");
          toast(res.message);
          loadAdvancedConfig();
        } catch (e) {
          toast(e.message, true);
        }
      };
    }

    const btnTestNotify = $id("hhd-btn-test-notify");
    if (btnTestNotify) {
      btnTestNotify.onclick = async () => {
        try {
          btnTestNotify.disabled = true;
          const res = await reqJson("/api/hhd/notify/test", "POST", collectAdvConfigFromDom());
          const tg = res.results?.telegram;
          const wh = res.results?.webhook;
          toast(`Đã gửi thử thông báo! Telegram: ${tg === true ? "OK" : tg || "Chưa bật"} · Webhook: ${wh === true ? "OK" : wh || "Chưa nhập"}`);
        } catch (e) {
          toast(e.message, true);
        } finally {
          btnTestNotify.disabled = false;
        }
      };
    }
  }

  // ===========================================================================
  // MỤC 2: AUTO-MOVIE 1-CLICK (Ý TƯỞNG -> NHÂN VẬT -> QUAY CẢNH -> PHIM DÀI)
  // ===========================================================================

  async function refreshAutoMovieCharBank() {
    try {
      const ch = await reqJson("/api/hhd/character-bank");
      bankChars = ch.characters || [];
      renderAmBankPickers();
    } catch (_) {}
  }

  function renderAmBankPickers() {
    const wrap = $id("hhd-am-bank-chars");
    if (!wrap) return;
    const mode = $id("hhd-am-char-mode")?.value || "auto_generate";
    wrap.classList.toggle("hidden", mode !== "from_bank");
    if (!bankChars.length) {
      wrap.innerHTML = `<div class="hint" style="padding:8px;">Ngân hàng Nhân vật đang trống. Hãy chọn chế độ "Tự động thiết kế & vẽ ảnh nhân vật gốc" ở trên!</div>`;
      return;
    }
    wrap.innerHTML = bankChars
      .map(
        (c) => `
      <label class="check" style="display:inline-flex;align-items:center;gap:6px;padding:5px 10px;border:1px solid rgba(212,175,55,0.4);border-radius:8px;margin:4px 6px 0 0;background:rgba(15,23,42,0.8);">
        <input type="checkbox" class="hhd-am-char-chk" value="${esc(c.id)}" checked>
        <span style="font-size:12px;color:#fbbf24;font-weight:700;">${esc(c.name)} (${esc(c.tag)})</span>
      </label>`
      )
      .join("");
  }

  let lastServerTs = Date.now() / 1000;

  function fmtDurationClock(totalSec) {
    const s = Math.max(0, Math.floor(Number(totalSec || 0)));
    const h = Math.floor(s / 3600);
    const m = Math.floor((s % 3600) / 60);
    const rem = s % 60;
    if (h > 0) {
      return `${h}:${String(m).padStart(2, "0")}:${String(rem).padStart(2, "0")}`;
    }
    return `${String(m).padStart(2, "0")}:${String(rem).padStart(2, "0")}`;
  }

  function buildLiveProgressWidget(p, pct, isRunningState) {
    const st = String(p.status || "");
    const nowSec = lastServerTs || Date.now() / 1000;
    const hbSec = Number(p.heartbeat_ts || 0);
    const startSec = Number(p.started_ts || 0);
    const hbAge = hbSec > 0 ? Math.max(0, Math.round(nowSec - hbSec)) : 0;
    const elapsed = startSec > 0 ? Math.max(0, Math.round(nowSec - startSec)) : 0;

    let displayPct = Number(pct || 0);
    if (st === "done") displayPct = 100;
    displayPct = Math.max(0, Math.min(100, displayPct));
    const pctStr = displayPct >= 100 ? "100%" : `${displayPct.toFixed(1)}%`;

    let pillCls = "is-idle";
    let pillText = "Đang chờ thao tác";
    let fillCls = "";
    let numCls = "";

    if (st === "done") {
      pillCls = "is-done";
      pillText = "HOÀN TẤT 100% — Đã xuất thành phẩm";
      fillCls = "is-done";
      numCls = "done";
    } else if (st === "failed") {
      pillCls = "is-failed";
      pillText = "ĐÃ DỪNG DO LỖI — Bấm Chạy lại bên dưới";
      fillCls = "is-failed";
      numCls = "failed";
    } else if (isRunningState) {
      const isStepPaused = String(p.step_label || "").includes("Tạm dừng");
      if (p.queue_running === false || isStepPaused) {
        pillCls = "is-paused";
        pillText = isStepPaused
          ? "ĐÃ TẠM DỪNG — Các nick Muse đều báo hết hạn đăng nhập (expired)"
          : "HÀNG ĐỢI TẠM DỪNG — Chưa chạy tiếp (không phải treo)";
      } else if (hbAge <= 18) {
        pillCls = "is-alive";
        pillText = `ĐANG THỰC HIỆN MƯỢT · Phản hồi ${hbAge}s trước`;
        fillCls = "is-running";
      } else if (hbAge <= 90) {
        pillCls = "is-heavy";
        pillText = `ĐANG XỬ LÝ TÁC VỤ NẶNG (${hbAge}s)...`;
        fillCls = "is-running";
      } else {
        pillCls = "is-paused";
        pillText = `KHÔNG ĐỔI TRONG ${hbAge}s — Kiểm tra tài khoản / mạng`;
      }
    } else {
      pillCls = "is-idle";
      pillText = "Sẵn sàng bước tiếp theo (đang chờ lệnh của bạn)";
    }

    let etaTxt = "";
    if (isRunningState && p.queue_running !== false && elapsed >= 6 && displayPct > 2 && displayPct < 99.5) {
      const estTotal = elapsed / (displayPct / 100.0);
      const remain = Math.max(2, Math.round(estTotal - elapsed));
      etaTxt = `⏳ Ước tính còn: ~${fmtDurationClock(remain)}`;
    } else if (st === "done") {
      etaTxt = "🎉 Đã hoàn thành toàn bộ";
    }

    return `
      <div class="hhd-live-progress" data-started="${startSec}" data-hb="${hbSec}" data-running="${isRunningState && p.queue_running !== false ? "1" : "0"}" data-pct="${displayPct}">
        <div class="hhd-live-progress-head">
          <span class="hhd-hb-pill ${pillCls}">
            <span class="hhd-hb-dot"></span>
            <span class="hhd-hb-label">${pillText}</span>
          </span>
          <span class="hhd-live-pct-num ${numCls}">${pctStr}</span>
        </div>
        <div class="hhd-pct-track">
          <div class="hhd-pct-fill ${fillCls}" style="width:${Math.max(st === "failed" ? 100 : 1.5, displayPct)}%"></div>
          <div class="hhd-pct-track-label">${st === "failed" ? `Dừng tại ${pctStr}` : `Tiến độ hoàn thành: ${pctStr}`}</div>
        </div>
        <div class="hhd-live-meta-row">
          <span class="hhd-elapsed-clock">${startSec > 0 && st !== "done" ? `⏱ Thời gian đã chạy: ${fmtDurationClock(elapsed)}` : ""}</span>
          <span>${etaTxt}</span>
        </div>
      </div>
    `;
  }

  function tickLiveProgressClocks() {
    lastServerTs += 1;
    document.querySelectorAll(".hhd-live-progress").forEach((box) => {
      if (box.dataset.running !== "1") return;
      const startSec = Number(box.dataset.started || 0);
      const hbSec = Number(box.dataset.hb || 0);
      const elapsedEl = box.querySelector(".hhd-elapsed-clock");
      if (startSec > 0 && elapsedEl) {
        const el = Math.max(0, Math.round(lastServerTs - startSec));
        elapsedEl.textContent = `⏱ Thời gian đã chạy: ${fmtDurationClock(el)}`;
      }
      const pill = box.querySelector(".hhd-hb-pill");
      const hbLbl = box.querySelector(".hhd-hb-label");
      if (hbSec > 0 && pill && hbLbl) {
        const age = Math.max(0, Math.round(lastServerTs - hbSec));
        if (age <= 18) {
          pill.className = "hhd-hb-pill is-alive";
          hbLbl.textContent = `ĐANG THỰC HIỆN MƯỢT · Phản hồi ${age}s trước`;
        } else if (age <= 90) {
          pill.className = "hhd-hb-pill is-heavy";
          hbLbl.textContent = `ĐANG XỬ LÝ TÁC VỤ NẶNG (${age}s)...`;
        } else {
          pill.className = "hhd-hb-pill is-paused";
          hbLbl.textContent = `KHÔNG ĐỔI TRONG ${age}s — Kiểm tra tài khoản / mạng`;
        }
      }
    });
  }

  function computeStepStates(st) {
    // 4 steps: 1. Kịch bản, 2. Nhân vật, 3. Quay cảnh, 4. Xuất MP4
    if (st === "done") return ["done", "done", "done", "done"];
    if (st === "merging") return ["done", "done", "done", "active"];
    if (st === "rendering_videos") return ["done", "done", "active", ""];
    if (st === "generating_char") return ["done", "active", "", ""];
    if (st === "planning" || st === "starting") return ["active", "", "", ""];
    return ["", "", "", ""];
  }

  async function loadAutoMovies() {
    try {
      const res = await reqJson("/api/hhd/automovie");
      if (res.server_ts) lastServerTs = Number(res.server_ts);
      amProjects = res.projects || [];
      renderAutoMovies();
    } catch (e) {
      console.warn("[HHD AutoMovie] Poll error:", e);
    }
  }

  function renderAutoMovies() {
    const list = $id("hhd-am-list");
    const badge = $id("hhd-am-count");
    if (badge) badge.textContent = `${amProjects.length} bộ phim`;
    if (!list) return;

    if (!amProjects.length) {
      list.dataset.amSig = "empty";
      list.innerHTML = `<div class="hint" style="padding:28px;text-align:center;line-height:1.6;">
        Chưa có dự án Auto-Movie nào.<br>
        Hãy nhập <b>1 ý tưởng ngắn</b> (hoặc dán link YouTube/TikTok đối thủ) ở cột trái rồi bấm <b>"⚡ Bắt đầu Sản Xuất Phim Trọn Gói"</b>!
      </div>`;
      return;
    }

    const amSig = amProjects
      .map((p) => `${p.id}|${p.status}|${p.step_label || ""}|${p.progress_pct || 0}|${p.done_scenes || 0}|${p.final_video || ""}|${p.generated_char_ref || ""}`)
      .join(";;");
    if (list.dataset.amSig === amSig) {
      return;
    }
    list.dataset.amSig = amSig;

    list.innerHTML = amProjects
      .map((p) => {
        const steps = computeStepStates(p.status);
        const total = Math.max(1, Number(p.total_scenes || p.scene_count || 1));
        const done = Number(p.done_scenes || 0);
        let pct = Number(p.progress_pct || 0);
        if (!pct) {
          if (p.status === "starting" || p.status === "planning") pct = 10;
          else if (p.status === "generating_char") pct = 26;
          else if (p.status === "rendering_videos") pct = 30 + Math.round((done / total) * 58);
          else if (p.status === "merging") pct = 93;
          else if (p.status === "done") pct = 100;
        }
        const isRunningAm = ["starting", "planning", "generating_char", "rendering_videos", "merging"].includes(p.status);

        const charThumb = p.generated_char_ref
          ? `<img src="/api/refs/${encodeURIComponent(p.generated_char_ref)}" style="width:46px;height:46px;border-radius:8px;object-fit:cover;border:1.5px solid #d4af37;" title="Ảnh nhân vật gốc do Muse Image tạo">`
          : "";

        const videoUrl = p.final_video ? `/api/hhd/postprod/stream?path=${encodeURIComponent(p.final_video)}` : "";
        const promptsPreview = (p.final_prompts && p.final_prompts.length ? p.final_prompts : p.raw_scenes || [])
          .map((s, idx) => `Cảnh ${idx + 1}: ${esc(s)}`)
          .join("\n\n");

        return `
        <div class="hhd-am-card ${p.status === "done" ? "done" : p.status === "failed" ? "failed" : ""}">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:10px;">
            <div style="display:flex;align-items:center;gap:10px;min-width:0;">
              ${charThumb}
              <div style="min-width:0;">
                <strong style="font-size:14.5px;color:#f8fafc;display:block;">🎬 ${esc(p.title)}</strong>
                <small style="color:${p.status === "failed" ? "#fca5a5" : "#38bdf8"};font-weight:600;">${esc(p.step_label || p.status)}</small>
              </div>
            </div>
            <div style="display:flex;align-items:center;gap:6px;flex-shrink:0;">
              <span class="hhd-tag">${esc(p.ratio)} · ${total * 10}s</span>
              <button type="button" class="icon-btn am-del" data-id="${esc(p.id)}" title="Xóa dự án">✕</button>
            </div>
          </div>

          <div class="hhd-am-steps">
            <div class="hhd-am-step ${steps[0]}">1. Kịch bản AI</div>
            <div class="hhd-am-step ${steps[1]}">2. Nhân vật gốc</div>
            <div class="hhd-am-step ${steps[2]}">3. Quay cảnh (${done}/${total})</div>
            <div class="hhd-am-step ${steps[3]}">4. Ghép MP4</div>
          </div>

          ${buildLiveProgressWidget(p, pct, isRunningAm)}

          ${
            promptsPreview
              ? `<details style="margin:8px 0;font-size:12px;color:#94a3b8;">
                  <summary style="cursor:pointer;color:#cbd5e1;font-weight:600;">📜 Xem chi tiết kịch bản phân cảnh (${(p.raw_scenes || []).length} cảnh)</summary>
                  <pre style="white-space:pre-wrap;background:rgba(9,14,23,0.8);padding:8px;border-radius:6px;max-height:160px;overflow-y:auto;margin-top:6px;font-size:11.5px;color:#cbd5e1;">${promptsPreview}</pre>
                </details>`
              : ""
          }

          ${
            videoUrl
              ? `<video controls preload="metadata" src="${videoUrl}" style="width:100%;max-height:240px;border-radius:8px;background:#000;margin-top:8px;"></video>
                 <div style="display:flex;gap:8px;margin-top:8px;">
                   <button type="button" class="btn secondary am-open" data-path="${esc(p.final_video)}" style="flex:1;padding:6px;font-size:12px;">📂 Mở thư mục</button>
                   <button type="button" class="btn primary am-save-mp4" data-path="${esc(p.final_video)}" data-name="${esc(p.title)}.mp4" style="flex:1;padding:6px;font-size:12px;">⬇ Tải Phim MP4 (${p.final_duration || 0}s)</button>
                 </div>`
              : done > 0 && p.status !== "merging"
              ? `<div style="margin-top:8px;">
                   <button type="button" class="btn secondary wide am-merge-now" data-id="${esc(p.id)}" style="font-size:12px;padding:6px;">🎞 Ghép ngay ${done} cảnh đã xong thành MP4</button>
                 </div>`
              : ""
          }
        </div>`;
      })
      .join("");

    list.querySelectorAll(".am-del").forEach((b) => {
      b.onclick = async () => {
        try {
          const res = await reqJson(`/api/hhd/automovie/${encodeURIComponent(b.dataset.id)}`, "DELETE");
          amProjects = res.projects || [];
          renderAutoMovies();
        } catch (e) {
          toast(e.message, true);
        }
      };
    });

    list.querySelectorAll(".am-open").forEach((b) => {
      b.onclick = () => reqJson("/api/open-path", "POST", { path: b.dataset.path }).catch(() => {});
    });

    list.querySelectorAll(".am-save-mp4").forEach((b) => {
      b.onclick = () => triggerSaveFileAs(b.dataset.path, b.dataset.name, b);
    });

    list.querySelectorAll(".am-merge-now").forEach((b) => {
      b.onclick = async () => {
        try {
          b.disabled = true;
          b.textContent = "⏳ Đang ghép nối FFmpeg...";
          const res = await reqJson(`/api/hhd/automovie/${encodeURIComponent(b.dataset.id)}/merge-now`, "POST");
          amProjects = res.projects || [];
          renderAutoMovies();
          toast("🎉 Đã ghép phim MP4 thành công!");
        } catch (e) {
          toast(e.message, true);
          b.disabled = false;
        }
      };
    });
  }

  function bindAutoMovieEvents() {
    const scenesInp = $id("hhd-am-scenes");
    const durHint = $id("hhd-am-dur-hint");
    if (scenesInp && durHint) {
      scenesInp.oninput = () => {
        const n = Math.max(2, Math.min(30, parseInt(scenesInp.value || "5", 10)));
        durHint.textContent = `Tổng thời lượng dự kiến: ~${n * 10} giây (${(n * 10 / 60).toFixed(1)} phút)`;
      };
    }

    const charModeSel = $id("hhd-am-char-mode");
    if (charModeSel) {
      charModeSel.onchange = () => {
        refreshAutoMovieCharBank();
      };
    }

    const btnStart = $id("hhd-am-start-btn");
    if (btnStart) {
      btnStart.onclick = async () => {
        const idea = ($id("hhd-am-idea")?.value || "").trim();
        if (!idea) return toast("Hãy nhập ý tưởng câu chuyện hoặc dán link video đối thủ!", true);
        const charMode = $id("hhd-am-char-mode")?.value || "auto_generate";
        const selectedIds = Array.from(document.querySelectorAll(".hhd-am-char-chk:checked")).map((el) => el.value);

        try {
          btnStart.disabled = true;
          btnStart.textContent = "⏳ Đang khởi động dây chuyền Auto-Movie...";
          await reqJson("/api/hhd/automovie", "POST", {
            title: ($id("hhd-am-title")?.value || "").trim(),
            idea,
            scene_count: parseInt($id("hhd-am-scenes")?.value || "5", 10),
            ratio: $id("hhd-am-ratio")?.value || "9:16",
            template_id: $id("hhd-am-style")?.value || "",
            character_mode: charMode,
            selected_char_ids: selectedIds,
          });
          toast("🚀 Đã kích hoạt dây chuyền Auto-Movie 1-Click! Theo dõi tiến trình ở cột bên phải.");
          if ($id("hhd-am-idea")) $id("hhd-am-idea").value = "";
          await loadAutoMovies();
        } catch (e) {
          toast(e.message, true);
        } finally {
          btnStart.disabled = false;
          btnStart.textContent = "⚡ BẮT ĐẦU SẢN XUẤT PHIM TRỌN GÓI 1-CLICK";
        }
      };
    }
  }

  // ===========================================================================
  // MỤC 5: TẠO VIDEO SLIDE ẢNH TỪ VOICE CÓ SẴN (PHƯƠNG ÁN B: 1-CLICK + DUYỆT & ĐỔI ẢNH)
  // ===========================================================================

  function makeNewVsDraftSessionId() {
    return `draft_${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 7)}`;
  }

  let vsProjects = [];
  let activeVsId = "";
  let vsProjSearchQuery = "";
  let vsProjFilterMode = "all";
  let vsProjGridCollapsed = false;
  let vsDraftSessionId = makeNewVsDraftSessionId();
  let vsShowSavedBank = false;
  let vsDraftHadAutocast = false;
  let selectedVoiceFile = null;
  let selectedBgmFile = null;
  let pendingReplaceTarget = null; // { vsId, slideIdx }

  function getVisibleVsDraftChars() {
    if (vsShowSavedBank) return bankChars;
    return bankChars.filter((c) => c.draft_session_id === vsDraftSessionId || vsSelectedCharIds.has(c.id));
  }

  function resetNewVsProjectDraft(options = {}) {
    const { keepVoice = false } = options;
    vsDraftSessionId = makeNewVsDraftSessionId();
    vsShowSavedBank = false;
    vsDraftHadAutocast = false;
    vsSelectedCharIds.clear();
    activeAutocastJobId = "";

    const stBox = $id("hhd-vs-autocast-status");
    if (stBox) {
      stBox.innerHTML = "";
      stBox.classList.add("hidden");
    }
    const cntSel = $id("hhd-vs-autocast-count");
    if (cntSel) cntSel.value = "0";

    if (!keepVoice) {
      selectedVoiceFile = null;
      const voiceLbl = $id("hhd-vs-voice-label");
      if (voiceLbl) {
        voiceLbl.textContent = "Chưa chọn file";
        voiceLbl.style.color = "";
      }
      const titleInp = $id("hhd-vs-title");
      if (titleInp) {
        titleInp.value = "";
        titleInp.dataset.autoFilled = "1";
      }
      updateVoiceSlideEstimate();
    }

    const hintInp = $id("hhd-vs-hint");
    if (hintInp) hintInp.value = "";
    const scriptInp = $id("hhd-vs-script");
    if (scriptInp) scriptInp.value = "";

    selectedBgmFile = null;
    const bgmLbl = $id("hhd-vs-bgm-label");
    if (bgmLbl) bgmLbl.textContent = "Không dùng nhạc nền";
    const clearBgmBtn = $id("hhd-vs-clear-bgm");
    if (clearBgmBtn) clearBgmBtn.classList.add("hidden");

    renderVsCharBankPickers(true);
  }

  function prepareDraftOnPickingNewVoice(nextVoicePath) {
    // Nếu cột trái đang chứa dữ liệu của lần chọn Voice trước / đã chạy Auto-Cast trước đó -> tự làm sạch 100% để không dính dữ liệu cũ!
    const prevPath = selectedVoiceFile ? String(selectedVoiceFile.path || "") : "";
    if ((prevPath && prevPath !== String(nextVoicePath || "")) || vsDraftHadAutocast) {
      resetNewVsProjectDraft({ keepVoice: true });
    }
  }

  async function promptRenameVsProject(projItem) {
    if (!projItem) return;
    const nextName = prompt("Nhập tên mới cho dự án Voice → Video này:", projItem.title || "");
    if (nextName === null) return;
    const clean = nextName.trim();
    if (!clean || clean === projItem.title) return;
    try {
      const r = await reqJson(`/api/hhd/voice-slide/${encodeURIComponent(projItem.id)}`, "PATCH", { title: clean });
      vsProjects = r.projects || vsProjects;
      renderVoiceSlideWorkspace();
      toast(`✅ Đã đổi tên dự án thành: "${clean}"`);
    } catch (e) {
      toast(e.message, true);
    }
  }

  async function deleteVsProjectById(projId) {
    const target = vsProjects.find((x) => x.id === projId);
    const label = target ? `"${target.title}"` : "này";
    if (!confirm(`Xóa dự án ${label} khỏi danh sách Quản lý dự án?`)) return;
    try {
      const r = await reqJson(`/api/hhd/voice-slide/${encodeURIComponent(projId)}`, "DELETE");
      vsProjects = r.projects || [];
      if (activeVsId === projId) activeVsId = vsProjects[0]?.id || "";
      renderVoiceSlideWorkspace();
      toast("🗑 Đã xóa dự án khỏi danh sách.");
    } catch (e) {
      toast(e.message, true);
    }
  }

  function focusNewVsProjectComposer() {
    const composerCard = document.querySelector("#view-voice-slide .card.composer");
    resetNewVsProjectDraft({ keepVoice: false });
    if (composerCard) {
      composerCard.scrollTop = 0;
      composerCard.classList.remove("hhd-composer-highlight");
      void composerCard.offsetWidth;
      composerCard.classList.add("hhd-composer-highlight");
    }
    const titleInp = $id("hhd-vs-title");
    if (titleInp) titleInp.focus();
    toast("➕ Đã làm mới hoàn toàn khung Dự án mới (không còn dính dữ liệu cũ)! Hãy chọn File Voice ở Cột 01.");
  }

  function fmtMmSs(sec) {
    const s = Math.max(0, Number(sec || 0));
    const m = Math.floor(s / 60);
    const rem = (s - m * 60).toFixed(1).padStart(4, "0");
    return `${String(m).padStart(2, "0")}:${rem}`;
  }

  function estimateSmartSlidesCount(dur, secPer, prodMode = "slide", clipDur = 10, hookSec = 30) {
    if (!dur || dur <= 0) return { total: 1, videos: prodMode === "full_video" ? 1 : 0, images: prodMode === "full_video" ? 0 : 1 };
    const pMode = String(prodMode || "slide").toLowerCase();
    const cDur = Number(clipDur || 10) <= 5 ? 5 : 10;
    const effHook = Math.min(Math.max(10, Number(hookSec || 30)), Math.max(12, dur * 0.45));

    let pos = 0;
    let total = 0;
    let hookCnt = 0;
    while (pos < dur - 1.0) {
      let step = 6.5;
      if (pMode === "full_video") {
        step = secPer && secPer > 0.5 ? Math.max(3.5, Math.min(13.5, secPer)) : cDur <= 5 ? 4.8 : 8.8;
      } else if (pMode === "hybrid" && pos < effHook) {
        step = cDur <= 5 ? 4.8 : 8.0;
        hookCnt += 1;
      } else if (secPer && secPer > 0.5) {
        step = Math.max(3.0, Math.min(45.0, secPer));
      } else if (dur > 900) {
        step = pos < 180 ? 6.5 : pos < 600 ? 14.0 : 20.0;
      } else if (dur > 360) {
        step = pos < 120 ? 6.5 : 12.0;
      }
      pos += step;
      total += 1;
    }
    total = Math.max(1, total);
    if (pMode === "full_video") {
      return { total, videos: total, images: 0 };
    }
    if (pMode === "hybrid") {
      const bodyCnt = Math.max(0, total - Math.max(1, hookCnt));
      const climaxCnt = bodyCnt > 0 ? Math.max(1, Math.round(bodyCnt * 0.22)) : 0;
      const vidCnt = Math.min(total, Math.max(1, hookCnt) + climaxCnt);
      return { total, videos: vidCnt, images: Math.max(0, total - vidCnt) };
    }
    return { total, videos: 0, images: total };
  }

  function syncVsProdModeUi() {
    const pMode = $id("hhd-vs-prod-mode")?.value || "hybrid";
    const vBox = $id("hhd-vs-video-cfg-box");
    const hookWrap = $id("hhd-vs-hybrid-hook-wrap");
    const genWrap = $id("hhd-vs-gen-mode-wrap");
    const vWf = $id("hhd-vs-video-workflow")?.value || "direct_t2v";
    const chainHint = $id("hhd-vs-chain-hint");

    document.querySelectorAll("#hhd-vs-prod-mode-cards .vs-mode-card").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.pmode === pMode);
    });
    document.querySelectorAll("#hhd-vs-wf-cards .hhd-wf-card").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.wf === vWf);
    });
    if (chainHint) {
      chainHint.classList.toggle("hidden", vWf !== "frame_chain");
    }

    if (vBox) vBox.classList.toggle("hidden", pMode === "slide");
    if (hookWrap) hookWrap.classList.toggle("hidden", pMode !== "hybrid");
    if (genWrap) genWrap.classList.toggle("hidden", pMode === "full_video" && vWf !== "storyboard_i2v");
  }

  function updateVoiceSlideEstimate() {
    syncVsProdModeUi();
    const badge = $id("hhd-vs-voice-dur-badge");
    const estEl = $id("hhd-vs-est-slides");
    const infoEl = $id("hhd-vs-voice-info");
    const audioEl = $id("hhd-vs-voice-preview");
    const rawSecVal = $id("hhd-vs-sec-per-slide")?.value ?? "0";
    const secPer = parseFloat(rawSecVal);
    const genMode = $id("hhd-vs-gen-mode")?.value || "grid_2x2";
    const prodMode = $id("hhd-vs-prod-mode")?.value || "hybrid";
    const clipDur = parseInt($id("hhd-vs-video-clip-dur")?.value || "10", 10);
    const hookSec = parseFloat($id("hhd-vs-hybrid-hook-sec")?.value || "30");

    if (!selectedVoiceFile) {
      if (badge) badge.textContent = "Chưa chọn file";
      if (estEl) estEl.textContent = "Ước tính số cảnh Video & Ảnh: tự tính ngay khi chọn Voice";
      if (audioEl) audioEl.classList.add("hidden");
      return;
    }

    const dur = Number(selectedVoiceFile.duration || 0);
    const est = estimateSmartSlidesCount(dur, secPer, prodMode, clipDur, hookSec);
    if (badge) badge.textContent = `⏱ ${dur}s (${(dur / 60).toFixed(1)} phút)`;
    if (infoEl) infoEl.textContent = `🎙 Đã chọn: ${selectedVoiceFile.name}`;
    if (estEl) {
      const wfVal = $id("hhd-vs-video-workflow")?.value || "direct_t2v";
      const wfTag = wfVal === "frame_chain" ? " · 🔗 Nối Chuỗi Frame Cuối" : wfVal === "storyboard_i2v" ? " · 🎯 Khóa Mặt I2V" : "";
      if (prodMode === "full_video") {
        estEl.textContent = `🎬 Full Video: Dự kiến ~${est.videos} cảnh quay Video Muse (${clipDur}s/clip${wfTag}) khớp khít 100% Voice!`;
      } else if (prodMode === "hybrid") {
        const imgTurns = genMode === "grid_2x2" && est.images >= 2 ? Math.ceil(est.images / 4) : est.images;
        estEl.textContent = `⚡ Hybrid: ~${est.videos} cảnh Video thật (${wfTag ? wfTag.slice(3) : "Hook + Cao trào"}) + ~${est.images} Ảnh Slide (~${imgTurns} lượt 2x2)!`;
      } else {
        const museTurns = genMode === "grid_2x2" && est.images >= 2 ? Math.ceil(est.images / 4) : est.images;
        estEl.textContent =
          genMode === "grid_2x2"
            ? `🖼 Slide Turbo: ~${est.images} ảnh · Chỉ tốn ~${museTurns} lượt gửi Muse (vẫn bấm I2V / Nối chuỗi từng cảnh được!)`
            : `🖼 Dự kiến tách khoảng ~${est.images} bức ảnh minh họa`;
      }
    }
    if (audioEl && selectedVoiceFile.path) {
      const streamUrl = `/api/hhd/postprod/stream?path=${encodeURIComponent(selectedVoiceFile.path)}`;
      if (audioEl.getAttribute("data-src") !== streamUrl) {
        audioEl.src = streamUrl;
        audioEl.setAttribute("data-src", streamUrl);
      }
      audioEl.classList.remove("hidden");
    }
  }

  let vsSelectedCharIds = new Set();
  let vsSelectedSlideIndices = new Set();
  let vsSelectedSlideProjId = "";
  let vsLastClickedSlideIdx = null;
  let activeAutocastJobId = "";
  let pendingReplaceCharId = "";

  // ===========================================================================
  // XƯỞNG PHỤ ĐỀ ĐỘNG, CHỮ CHẠY & ĐÓNG DẤU KÊNH PRO (6 PRESETS + LIVE PREVIEW)
  // ===========================================================================
  const VS_SUB_PRESETS = {
    tiktok_gold: {
      label: "🔥 TikTok Vàng",
      font_family: "Be Vietnam Pro",
      primary_color: "#FFFFFF",
      highlight_color: "#FFD700",
      outline_color: "#000000",
      outline_width: 4.5,
      bg_box: false,
      bg_opacity: 0.55,
      anim_mode: "karaoke_sweep",
      position: "tiktok_safe",
    },
    capcut_pop: {
      label: "💥 CapCut Pop",
      font_family: "Montserrat",
      primary_color: "#FFFFFF",
      highlight_color: "#34D399",
      outline_color: "#000000",
      outline_width: 4.8,
      bg_box: false,
      bg_opacity: 0.55,
      anim_mode: "capcut_pop",
      position: "tiktok_safe",
    },
    cinema_warm: {
      label: "💎 Điện Ảnh",
      font_family: "Playfair Display",
      primary_color: "#FEF3C7",
      highlight_color: "#F59E0B",
      outline_color: "#1C1917",
      outline_width: 3.6,
      bg_box: false,
      bg_opacity: 0.50,
      anim_mode: "typewriter",
      position: "bottom",
    },
    neon_drama: {
      label: "⚡ Neon Drama",
      font_family: "Oswald",
      primary_color: "#FFFFFF",
      highlight_color: "#FF2E63",
      outline_color: "#450A0A",
      outline_width: 4.0,
      bg_box: false,
      bg_opacity: 0.60,
      anim_mode: "neon_glow",
      position: "tiktok_safe",
    },
    healing_box: {
      label: "🌿 Chữa Lành",
      font_family: "Be Vietnam Pro",
      primary_color: "#FEF9C3",
      highlight_color: "#38BDF8",
      outline_color: "#0F172A",
      outline_width: 3.2,
      bg_box: true,
      bg_opacity: 0.64,
      anim_mode: "static_fade",
      position: "tiktok_safe",
    },
    news_k94: {
      label: "📺 Bản Tin K94",
      font_family: "Oswald",
      primary_color: "#FFFFFF",
      highlight_color: "#FACC15",
      outline_color: "#082F49",
      outline_width: 3.8,
      bg_box: true,
      bg_opacity: 0.72,
      anim_mode: "news_ticker",
      position: "bottom",
    },
  };

  const VS_ANIM_SHORT = {
    karaoke_sweep: "Karaoke",
    capcut_pop: "Pop Nảy",
    typewriter: "Đánh Máy",
    neon_glow: "Neon Glow",
    news_ticker: "Chạy Ngang",
    static_fade: "Mờ Êm",
  };

  let vsDraftSubStyle = {
    preset: "tiktok_gold",
    font_family: "Be Vietnam Pro",
    font_scale: 1.0,
    position: "tiktok_safe",
    anim_mode: "karaoke_sweep",
    primary_color: "#FFFFFF",
    highlight_color: "#FFD700",
    outline_color: "#000000",
    outline_width: 4.5,
    bg_box: false,
    bg_opacity: 0.55,
    smart_chunking: true,
    auto_keyword: true,
    speaker_colors: false,
    tiktok_safe_zone: true,
    intro_hook_enabled: true,
    intro_hook_text: "",
    watermark_text: "",
    watermark_pos: "top_right",
    outro_cta_enabled: false,
    outro_cta_text: "🔔 Nhấn Like & Đăng Ký kênh để đón xem phần tiếp theo!",
  };

  let subStudioTargetProjId = "";
  let subPreviewRatio = "9:16";
  let subPreviewTick = 0;
  let subPreviewTimer = null;

  function formatSubStyleSummary(st) {
    const s = st || vsDraftSubStyle;
    const pInfo = VS_SUB_PRESETS[s.preset];
    const pLbl = pInfo ? pInfo.label : "🎨 Tùy chỉnh";
    const aLbl = VS_ANIM_SHORT[s.anim_mode] || "Karaoke";
    return `${pLbl} · ${aLbl}`;
  }

  function syncLeftSubSummaryUi() {
    const badge = $id("hhd-vs-sub-summary-badge");
    if (badge) badge.textContent = formatSubStyleSummary(vsDraftSubStyle);
    const quickSel = $id("hhd-vs-quick-sub-preset");
    if (quickSel && quickSel.value !== (vsDraftSubStyle.preset || "tiktok_gold")) {
      quickSel.value = VS_SUB_PRESETS[vsDraftSubStyle.preset] ? vsDraftSubStyle.preset : "custom";
    }
  }

  async function loadSavedSubtitleDefaults() {
    try {
      const r = await reqJson("/api/hhd/voice-slide/subtitle-defaults");
      if (r && r.defaults && typeof r.defaults === "object") {
        vsDraftSubStyle = { ...vsDraftSubStyle, ...r.defaults };
        syncLeftSubSummaryUi();
      }
    } catch (_) {}
  }

  function hexToRgbaCss(hex, alpha) {
    const clean = String(hex || "#000000").replace("#", "");
    const r = parseInt(clean.slice(0, 2) || "00", 16) || 0;
    const g = parseInt(clean.slice(2, 4) || "00", 16) || 0;
    const b = parseInt(clean.slice(4, 6) || "00", 16) || 0;
    return `rgba(${r},${g},${b},${alpha})`;
  }

  function collectSubStyleFromModal(currentPreset) {
    return {
      preset: currentPreset || "custom",
      font_family: $id("hhd-sub-font-family")?.value || "Be Vietnam Pro",
      font_scale: parseFloat($id("hhd-sub-font-scale")?.value || "1"),
      position: $id("hhd-sub-position")?.value || "tiktok_safe",
      anim_mode: $id("hhd-sub-anim-mode")?.value || "karaoke_sweep",
      primary_color: ($id("hhd-sub-primary-color")?.value || "#FFFFFF").toUpperCase(),
      highlight_color: ($id("hhd-sub-highlight-color")?.value || "#FFD700").toUpperCase(),
      outline_color: ($id("hhd-sub-outline-color")?.value || "#000000").toUpperCase(),
      outline_width: parseFloat($id("hhd-sub-outline-width")?.value || "4.5"),
      bg_box: Boolean($id("hhd-sub-bg-box")?.checked),
      bg_opacity: parseInt($id("hhd-sub-bg-opacity")?.value || "55", 10) / 100.0,
      smart_chunking: Boolean($id("hhd-sub-smart-chunking")?.checked),
      auto_keyword: Boolean($id("hhd-sub-auto-keyword")?.checked),
      tiktok_safe_zone: Boolean($id("hhd-sub-tiktok-safe")?.checked),
      speaker_colors: Boolean($id("hhd-sub-speaker-colors")?.checked),
      intro_hook_enabled: Boolean($id("hhd-sub-intro-hook")?.checked),
      intro_hook_text: ($id("hhd-sub-intro-text")?.value || "").trim(),
      watermark_text: ($id("hhd-sub-watermark-text")?.value || "").trim(),
      watermark_pos: $id("hhd-sub-watermark-pos")?.value || "top_right",
      outro_cta_enabled: Boolean($id("hhd-sub-outro-cta")?.checked),
      outro_cta_text: ($id("hhd-sub-outro-text")?.value || "").trim(),
    };
  }

  function populateSubModalFromStyle(st) {
    const s = { ...vsDraftSubStyle, ...(st || {}) };
    const activePreset = VS_SUB_PRESETS[s.preset] ? s.preset : "custom";
    document.querySelectorAll("#hhd-sub-preset-cards .vs-sub-preset-card").forEach((b) => {
      b.classList.toggle("active", b.dataset.preset === activePreset);
    });
    const modalEl = $id("hhd-vs-subtitle-dialog");
    if (modalEl) modalEl.dataset.activePreset = activePreset;

    if ($id("hhd-sub-font-family")) $id("hhd-sub-font-family").value = s.font_family || "Be Vietnam Pro";
    if ($id("hhd-sub-font-scale")) {
      const sc = Number(s.font_scale || 1);
      $id("hhd-sub-font-scale").value = sc <= 0.88 ? "0.82" : sc >= 1.25 ? "1.32" : sc >= 1.1 ? "1.16" : "1";
    }
    if ($id("hhd-sub-position")) $id("hhd-sub-position").value = s.position || "tiktok_safe";
    if ($id("hhd-sub-anim-mode")) $id("hhd-sub-anim-mode").value = s.anim_mode || "karaoke_sweep";
    if ($id("hhd-sub-outline-width")) $id("hhd-sub-outline-width").value = String(s.outline_width ?? 4.5);
    if ($id("hhd-sub-outline-val")) $id("hhd-sub-outline-val").textContent = String(s.outline_width ?? 4.5);

    if ($id("hhd-sub-primary-color")) $id("hhd-sub-primary-color").value = s.primary_color || "#FFFFFF";
    if ($id("hhd-sub-primary-hex")) $id("hhd-sub-primary-hex").textContent = (s.primary_color || "#FFFFFF").toUpperCase();
    if ($id("hhd-sub-highlight-color")) $id("hhd-sub-highlight-color").value = s.highlight_color || "#FFD700";
    if ($id("hhd-sub-highlight-hex")) $id("hhd-sub-highlight-hex").textContent = (s.highlight_color || "#FFD700").toUpperCase();
    if ($id("hhd-sub-outline-color")) $id("hhd-sub-outline-color").value = s.outline_color || "#000000";
    if ($id("hhd-sub-outline-hex")) $id("hhd-sub-outline-hex").textContent = (s.outline_color || "#000000").toUpperCase();

    if ($id("hhd-sub-bg-box")) $id("hhd-sub-bg-box").checked = Boolean(s.bg_box);
    if ($id("hhd-sub-bg-opacity")) $id("hhd-sub-bg-opacity").value = String(Math.round(Number(s.bg_opacity ?? 0.55) * 100));
    if ($id("hhd-sub-smart-chunking")) $id("hhd-sub-smart-chunking").checked = s.smart_chunking !== false;
    if ($id("hhd-sub-auto-keyword")) $id("hhd-sub-auto-keyword").checked = s.auto_keyword !== false;
    if ($id("hhd-sub-tiktok-safe")) $id("hhd-sub-tiktok-safe").checked = s.tiktok_safe_zone !== false;
    if ($id("hhd-sub-speaker-colors")) $id("hhd-sub-speaker-colors").checked = Boolean(s.speaker_colors);

    if ($id("hhd-sub-intro-hook")) $id("hhd-sub-intro-hook").checked = s.intro_hook_enabled !== false;
    if ($id("hhd-sub-intro-text")) $id("hhd-sub-intro-text").value = s.intro_hook_text || "";
    if ($id("hhd-sub-watermark-text")) $id("hhd-sub-watermark-text").value = s.watermark_text || "";
    if ($id("hhd-sub-watermark-pos")) $id("hhd-sub-watermark-pos").value = s.watermark_pos || "top_right";
    if ($id("hhd-sub-outro-cta")) $id("hhd-sub-outro-cta").checked = Boolean(s.outro_cta_enabled);
    if ($id("hhd-sub-outro-text") && s.outro_cta_text) $id("hhd-sub-outro-text").value = s.outro_cta_text;

    renderSubLivePreview();
  }

  function renderSubLivePreview() {
    const modalEl = $id("hhd-vs-subtitle-dialog");
    const stage = $id("hhd-sub-preview-stage");
    const capWrap = $id("hhd-sub-prev-caption-wrap");
    const capTxt = $id("hhd-sub-prev-caption-text");
    const hookEl = $id("hhd-sub-prev-hook");
    const wmEl = $id("hhd-sub-prev-watermark");
    const safeEl = $id("hhd-sub-prev-safezone");
    if (!stage || !capWrap || !capTxt) return;

    const st = collectSubStyleFromModal(modalEl?.dataset.activePreset || "custom");
    if ($id("hhd-sub-outline-val")) $id("hhd-sub-outline-val").textContent = String(st.outline_width);
    if ($id("hhd-sub-primary-hex")) $id("hhd-sub-primary-hex").textContent = st.primary_color;
    if ($id("hhd-sub-highlight-hex")) $id("hhd-sub-highlight-hex").textContent = st.highlight_color;
    if ($id("hhd-sub-outline-hex")) $id("hhd-sub-outline-hex").textContent = st.outline_color;

    const isVert = subPreviewRatio === "9:16";
    stage.classList.toggle("is-landscape", !isVert);
    $id("hhd-sub-prev-916")?.classList.toggle("on-img", isVert);
    $id("hhd-sub-prev-169")?.classList.toggle("on-img", !isVert);

    if (safeEl) {
      safeEl.classList.toggle("hidden", !(isVert && st.tiktok_safe_zone));
    }

    // Watermark preview
    if (wmEl) {
      wmEl.textContent = st.watermark_text || "";
      wmEl.style.display = st.watermark_text ? "block" : "none";
      wmEl.style.fontFamily = `"${st.font_family}", sans-serif`;
      wmEl.style.top = st.watermark_pos === "bottom_left" ? "auto" : "10px";
      wmEl.style.bottom = st.watermark_pos === "bottom_left" ? (isVert && st.tiktok_safe_zone ? "68px" : "12px") : "auto";
      wmEl.style.right = st.watermark_pos === "top_right" ? "12px" : "auto";
      wmEl.style.left = st.watermark_pos === "top_right" ? "auto" : "12px";
    }

    // Intro Hook preview
    if (hookEl) {
      const targetProj = subStudioTargetProjId ? vsProjects.find((x) => x.id === subStudioTargetProjId) : null;
      const sampleTitle = st.intro_hook_text || targetProj?.title || ($id("hhd-vs-title")?.value || "").trim() || "TẬP 01: BÍ MẬT 3 TỶ ĐỒNG";
      hookEl.textContent = sampleTitle;
      hookEl.style.display = st.intro_hook_enabled ? "block" : "none";
      hookEl.style.fontFamily = `"${st.font_family}", sans-serif`;
    }

    // Vị trí phụ đề
    const padRight = isVert && st.tiktok_safe_zone ? "42px" : "12px";
    capWrap.style.left = "12px";
    capWrap.style.right = padRight;
    capWrap.style.top = "auto";
    capWrap.style.bottom = "auto";
    if (st.position === "center") {
      capWrap.style.top = "46%";
    } else if (st.position === "top_lower") {
      capWrap.style.top = "24%";
    } else if (st.position === "tiktok_safe") {
      capWrap.style.bottom = isVert ? (st.tiktok_safe_zone ? "82px" : "56px") : "24px";
    } else {
      capWrap.style.bottom = isVert ? (st.tiktok_safe_zone ? "56px" : "22px") : "14px";
    }

    const basePx = (isVert ? 15.5 : 14.5) * st.font_scale;
    const strokePx = Math.max(1, Math.round(st.outline_width * 0.48));
    const outlineCss = st.bg_box
      ? "0 1px 2px rgba(0,0,0,0.65)"
      : `-${strokePx}px -${strokePx}px 0 ${st.outline_color}, ${strokePx}px -${strokePx}px 0 ${st.outline_color}, -${strokePx}px ${strokePx}px 0 ${st.outline_color}, ${strokePx}px ${strokePx}px 0 ${st.outline_color}, 0 2px 5px rgba(0,0,0,0.75)`;
    const glowCss =
      st.anim_mode === "neon_glow"
        ? `, 0 0 9px ${st.highlight_color}, 0 0 18px ${st.highlight_color}`
        : "";

    capTxt.className = `vs-preview-anim-${st.anim_mode}`;
    capTxt.style.fontFamily = `"${st.font_family}", sans-serif`;
    capTxt.style.fontSize = `${basePx.toFixed(1)}px`;
    capTxt.style.fontWeight = "800";
    capTxt.style.lineHeight = "1.35";
    capTxt.style.padding = st.bg_box ? "5px 10px" : "2px 4px";
    capTxt.style.borderRadius = st.bg_box ? "7px" : "0";
    capTxt.style.background = st.bg_box ? hexToRgbaCss(st.outline_color, st.bg_opacity) : "transparent";
    capTxt.style.textShadow = outlineCss + glowCss;

    const sampleWords = ["Đêm", "đó", "ai", "đã", "lấy", "3 tỷ", "trong", "bí mật?"];
    const activeIdx = subPreviewTick % sampleWords.length;

    capTxt.innerHTML = sampleWords
      .map((w, idx) => {
        const isKw = st.auto_keyword && (w === "3 tỷ" || w === "bí mật?");
        let col = st.primary_color;
        let op = "1";
        let scale = isKw ? "display:inline-block;transform:scale(1.11);" : "";

        if (st.anim_mode === "karaoke_sweep") {
          if (idx <= activeIdx) col = st.highlight_color;
        } else if (st.anim_mode === "typewriter") {
          if (idx > activeIdx) op = "0.22";
          if (isKw && idx <= activeIdx) col = st.highlight_color;
        } else if (isKw) {
          col = st.highlight_color;
        }
        return `<span style="color:${col};opacity:${op};transition:color 0.18s,opacity 0.18s;${scale}">${esc(w)}</span>`;
      })
      .join(" ");
  }

  function openSubtitleStudioModal(targetProjId = "") {
    const dlg = $id("hhd-vs-subtitle-dialog");
    if (!dlg) return;
    subStudioTargetProjId = targetProjId || "";
    const targetProj = subStudioTargetProjId ? vsProjects.find((x) => x.id === subStudioTargetProjId) : null;
    subPreviewRatio = targetProj?.ratio || $id("hhd-vs-ratio")?.value || "9:16";

    const lbl = $id("hhd-sub-studio-target-label");
    if (lbl) {
      lbl.textContent = targetProj
        ? `Đang thiết kế phụ đề cho dự án: "${targetProj.title}"`
        : "Đang thiết kế phụ đề cho dự án mới & mặc định kênh";
    }
    const btnApplyRender = $id("hhd-sub-btn-apply-render");
    if (btnApplyRender) {
      btnApplyRender.classList.toggle("hidden", !targetProj);
    }

    populateSubModalFromStyle(targetProj?.subtitle_style || vsDraftSubStyle);
    if (typeof dlg.showModal === "function") {
      dlg.showModal();
    } else {
      dlg.setAttribute("open", "open");
    }

    if (subPreviewTimer) clearInterval(subPreviewTimer);
    subPreviewTick = 0;
    subPreviewTimer = setInterval(() => {
      if (!dlg.open) {
        clearInterval(subPreviewTimer);
        subPreviewTimer = null;
        return;
      }
      subPreviewTick++;
      renderSubLivePreview();
    }, 420);
  }

  function closeSubtitleStudioModal() {
    const dlg = $id("hhd-vs-subtitle-dialog");
    if (subPreviewTimer) {
      clearInterval(subPreviewTimer);
      subPreviewTimer = null;
    }
    if (dlg && dlg.open) dlg.close();
  }

  function updateVsCharSelBadge() {
    const visibleChars = getVisibleVsDraftChars();
    const olderCount = bankChars.filter((c) => c.draft_session_id !== vsDraftSessionId && !vsSelectedCharIds.has(c.id)).length;
    const cnt = vsSelectedCharIds.size;
    const total = visibleChars.length;
    const b = $id("hhd-vs-char-sel-badge");
    if (b) {
      b.textContent = cnt > 0 ? `Đã chọn ${cnt} nhân vật` : total > 0 ? `${total} nhân vật dự án này` : "0 nhân vật";
      b.style.background = cnt > 0 ? "rgba(16,185,129,0.28)" : "rgba(139,92,246,0.25)";
      b.style.color = cnt > 0 ? "#6ee7b7" : "#d8b4fe";
    }
    const btnSaved = $id("hhd-vs-toggle-saved-chars");
    if (btnSaved) {
      btnSaved.classList.toggle("hidden", olderCount === 0 && !vsShowSavedBank);
      btnSaved.textContent = vsShowSavedBank ? "🙈 Ẩn kho cũ" : `📚 Kho cũ (${olderCount})`;
      btnSaved.style.borderColor = vsShowSavedBank ? "#38bdf8" : "rgba(148,163,184,0.35)";
      btnSaved.style.color = vsShowSavedBank ? "#7dd3fc" : "#cbd5e1";
    }
    const bar = $id("hhd-vs-char-bulk-bar");
    if (bar) bar.classList.toggle("hidden", total === 0);
    const btnAll = $id("hhd-vs-char-sel-all");
    if (btnAll) {
      const allVisSelected = total > 0 && visibleChars.every((c) => vsSelectedCharIds.has(c.id));
      btnAll.textContent = allVisSelected ? "☐ Bỏ chọn tất cả" : `☑ Chọn tất cả (${total})`;
    }
    const btnDel = $id("hhd-vs-char-del-selected");
    if (btnDel) {
      btnDel.disabled = cnt === 0;
      btnDel.textContent = `🗑 Xóa tất cả ảnh đã chọn (${cnt})`;
      btnDel.style.background = cnt > 0 ? "linear-gradient(135deg,#e11d48,#be123c)" : "";
      btnDel.style.color = cnt > 0 ? "#fff" : "#fda4af";
      btnDel.style.fontWeight = cnt > 0 ? "700" : "500";
    }
  }

  function renderVsCharBankPickers(forceRebuild = false) {
    const wrap = $id("hhd-vs-char-list");
    if (!wrap) return;

    // Dọn các ID không còn tồn tại
    const validIds = new Set(bankChars.map((c) => c.id));
    Array.from(vsSelectedCharIds).forEach((id) => {
      if (!validIds.has(id)) vsSelectedCharIds.delete(id);
    });
    updateVsCharSelBadge();

    // Không ghi đè DOM nếu người dùng đang gõ sửa Tên / Trang phục nhân vật bên trong
    if (!forceRebuild && document.activeElement && wrap.contains(document.activeElement) && ["INPUT", "TEXTAREA"].includes(document.activeElement.tagName)) {
      return;
    }

    const visibleChars = getVisibleVsDraftChars();
    if (!visibleChars.length) {
      wrap.innerHTML = `<div class="hint" style="margin:0;padding:8px;text-align:center;background:rgba(9,13,22,0.5);border-radius:8px;">
        Dự án mới hoàn toàn sạch — chưa có ảnh nhân vật nào.<br>Chọn Voice rồi bấm <b>✨ AI Phân Tích &amp; Tạo Nhân Vật</b> để AI tự tính đúng số nhân vật phù hợp, hoặc bấm <b>📂 Chọn ảnh có sẵn</b>!
      </div>`;
      return;
    }

    wrap.innerHTML = visibleChars
      .map((c) => {
        const isChk = vsSelectedCharIds.has(c.id);
        const isGen = c.gen_status === "generating" || (c.gen_task_id && !c.ref);
        const thumbHtml = c.ref
          ? `<a href="/api/refs/${encodeURIComponent(c.ref)}" target="_blank" title="Nhấp xem ảnh nhân vật cỡ lớn">
               <img src="/api/refs/${encodeURIComponent(c.ref)}" style="width:48px;height:48px;border-radius:8px;object-fit:cover;border:1.5px solid ${isChk ? "#34d399" : "rgba(148,163,184,0.4)"};background:#090d16;">
             </a>`
          : `<div style="width:48px;height:48px;border-radius:8px;border:1px dashed #a78bfa;display:flex;align-items:center;justify-content:center;font-size:10px;text-align:center;color:${c.gen_status === "failed" ? "#f87171" : "#fbbf24"};background:#090d16;padding:2px;">
               ${c.gen_status === "failed" ? "⚠ Lỗi" : "⏳ Đang vẽ..."}
             </div>`;

        return `
        <div class="vs-cast-card" data-cid="${esc(c.id)}" style="display:grid;grid-template-columns:22px 48px 1fr auto;gap:8px;align-items:center;padding:6px 8px;border-radius:9px;background:${isChk ? "rgba(6,78,59,0.28)" : "rgba(15,23,42,0.82)"};border:1px solid ${isChk ? "rgba(52,211,153,0.55)" : "rgba(148,163,184,0.22)"};">
          <input type="checkbox" class="hhd-vs-char-chk" value="${esc(c.id)}" ${isChk ? "checked" : ""} style="width:16px;height:16px;margin:0;cursor:pointer;" title="Tích chọn để đồng bộ nhân vật này vào dự án">
          ${thumbHtml}
          <div style="display:flex;flex-direction:column;gap:3px;min-width:0;">
            <input type="text" class="vs-char-name-inp" data-cid="${esc(c.id)}" value="${esc(c.name)}" placeholder="Tên / Vai trò (VD: Mamá, Người mẹ)" style="font-size:11.5px;font-weight:700;padding:3px 6px;color:#f8fafc;">
            <input type="text" class="vs-char-cloth-inp" data-cid="${esc(c.id)}" value="${esc(c.clothing || "")}" placeholder="Ngoại hình & trang phục cố định (VD: 60 tuổi, tóc bạc, áo len xanh)" style="font-size:10.5px;padding:2px 6px;color:#cbd5e1;">
          </div>
          <div style="display:flex;flex-direction:column;gap:3px;">
            <div style="display:flex;gap:3px;">
              <button type="button" class="btn secondary vs-char-regen" data-cid="${esc(c.id)}" ${isGen ? "disabled" : ""} style="padding:2px 6px;font-size:10.5px;border-color:#a78bfa;color:#ddd6fe;" title="Nhờ Muse vẽ lại gương mặt/chân dung mẫu khác cho nhân vật này">🔄</button>
              <button type="button" class="btn secondary vs-char-repimg" data-cid="${esc(c.id)}" style="padding:2px 6px;font-size:10.5px;border-color:#fbbf24;color:#fde68a;" title="Thay bằng ảnh có sẵn từ máy tính">📁</button>
              <button type="button" class="btn secondary vs-char-del" data-cid="${esc(c.id)}" style="padding:2px 6px;font-size:10.5px;border-color:rgba(239,68,68,0.4);color:#fca5a5;" title="Xóa nhân vật">✕</button>
            </div>
          </div>
        </div>`;
      })
      .join("");

    wrap.querySelectorAll(".hhd-vs-char-chk").forEach((chk) => {
      chk.onchange = () => {
        if (chk.checked) vsSelectedCharIds.add(chk.value);
        else vsSelectedCharIds.delete(chk.value);
        renderVsCharBankPickers(true);
      };
    });

    const saveCharMeta = async (cid) => {
      const card = wrap.querySelector(`.vs-cast-card[data-cid="${cid}"]`);
      if (!card) return;
      const nm = card.querySelector(".vs-char-name-inp")?.value || "";
      const cl = card.querySelector(".vs-char-cloth-inp")?.value || "";
      try {
        const r = await reqJson(`/api/hhd/voice-slide/cast/${encodeURIComponent(cid)}`, "PATCH", { name: nm, clothing: cl });
        bankChars = r.characters || bankChars;
        renderAmBankPickers();
      } catch (e) {
        toast(e.message, true);
      }
    };

    wrap.querySelectorAll(".vs-char-name-inp, .vs-char-cloth-inp").forEach((inp) => {
      inp.onchange = () => saveCharMeta(inp.dataset.cid);
    });

    wrap.querySelectorAll(".vs-char-regen").forEach((b) => {
      b.onclick = async () => {
        const cid = b.dataset.cid;
        const card = wrap.querySelector(`.vs-cast-card[data-cid="${cid}"]`);
        const nm = card?.querySelector(".vs-char-name-inp")?.value || "";
        const cl = card?.querySelector(".vs-char-cloth-inp")?.value || "";
        try {
          b.disabled = true;
          const r = await reqJson(`/api/hhd/voice-slide/cast/${encodeURIComponent(cid)}/regen`, "POST", {
            name: nm,
            clothing: cl,
            template_id: $id("hhd-vs-style")?.value || "",
            ratio: $id("hhd-vs-ratio")?.value || "9:16",
          });
          bankChars = r.characters || [];
          vsSelectedCharIds.add(cid);
          toast("🎨 Đang vẽ lại chân dung mẫu trên Muse Image!");
          renderVsCharBankPickers(true);
        } catch (e) {
          toast(e.message, true);
          b.disabled = false;
        }
      };
    });

    wrap.querySelectorAll(".vs-char-repimg").forEach((b) => {
      b.onclick = () => {
        pendingReplaceCharId = b.dataset.cid;
        $id("hhd-vs-replace-char-img-input")?.click();
      };
    });

    wrap.querySelectorAll(".vs-char-del").forEach((b) => {
      b.onclick = async () => {
        const cid = b.dataset.cid;
        try {
          const r = await reqJson(`/api/hhd/voice-slide/cast/${encodeURIComponent(cid)}`, "DELETE");
          bankChars = r.characters || [];
          vsSelectedCharIds.delete(cid);
          renderAmBankPickers();
          renderVsCharBankPickers(true);
        } catch (e) {
          toast(e.message, true);
        }
      };
    });
  }

  async function pollVsCastStatus() {
    try {
      const q = activeAutocastJobId ? `?job_id=${encodeURIComponent(activeAutocastJobId)}` : "";
      const res = await reqJson(`/api/hhd/voice-slide/cast/status${q}`);
      if (res.server_ts) lastServerTs = Number(res.server_ts);
      bankChars = res.characters || [];
      renderAmBankPickers();

      const stBox = $id("hhd-vs-autocast-status");
      const job = res.job;
      if (job && activeAutocastJobId && job.id === activeAutocastJobId) {
        (job.char_ids || []).forEach((cid) => vsSelectedCharIds.add(cid));
        if (stBox) {
          stBox.classList.remove("hidden");
          const pct = Math.round(Number(job.progress_pct || 10));
          const col = job.status === "failed" ? "#ef4444" : job.status === "done" ? "#10b981" : "#a855f7";
          stBox.innerHTML = `
            <div style="padding:7px 9px;border-radius:8px;background:rgba(9,13,22,0.8);border:1px solid rgba(168,85,247,0.35);">
              <div style="display:flex;justify-content:space-between;font-size:11px;font-weight:700;color:#e9d5ff;margin-bottom:4px;">
                <span>${esc(job.step_label || job.status)}</span>
                <span>${pct}%</span>
              </div>
              <div style="height:6px;background:rgba(148,163,184,0.2);border-radius:999px;overflow:hidden;">
                <div style="height:100%;width:${pct}%;background:${col};transition:width 0.35s;"></div>
              </div>
            </div>
          `;
        }
        if (job.status === "done" || job.status === "failed") {
          if (job.status === "done") {
            toast("🎉 Đã vẽ xong bộ chân dung nhân vật chuẩn! Các nhân vật đã được tự động tích chọn.");
          }
          activeAutocastJobId = "";
        }
      }
      renderVsCharBankPickers(false);
    } catch (_) {}
  }

  async function loadVoiceSlideProjects() {
    try {
      const res = await reqJson("/api/hhd/voice-slide");
      if (res.server_ts) lastServerTs = Number(res.server_ts);
      vsProjects = res.projects || [];
      if (!activeVsId && vsProjects.length > 0) {
        activeVsId = vsProjects[0].id;
      } else if (activeVsId && !vsProjects.some((x) => x.id === activeVsId)) {
        activeVsId = vsProjects.length ? vsProjects[0].id : "";
      }
      renderVoiceSlideWorkspace();
    } catch (e) {
      console.warn("[HHD VoiceSlide] Load warning:", e);
    }
  }

  function computeVsSteps(st) {
    if (st === "done") return ["done", "done", "done"];
    if (st === "rendering_video") return ["done", "done", "active"];
    if (["generating_images", "generating_videos", "ready_to_render"].includes(st)) return ["done", "active", ""];
    if (st === "storyboard_ready") return ["done", "", ""];
    if (st === "analyzing") return ["active", "", ""];
    return ["", "", ""];
  }

  function computeVsPct(p) {
    const slides = p.slides || [];
    const total = Math.max(1, Number(p.total_slides || slides.length || 1));
    const done = Number(p.done_slides || 0);
    let pct = Number(p.progress_pct ?? 0);
    if (!pct && p.status !== "failed") {
      if (p.status === "analyzing") pct = 5;
      else if (p.status === "storyboard_ready") pct = 25;
      else if (["generating_images", "generating_videos", "ready_to_render"].includes(p.status)) {
        pct = 25 + Math.round((done / total) * 57);
      } else if (p.status === "rendering_video") pct = 90;
      else if (p.status === "done") pct = 100;
    }
    return pct;
  }

  function isSceneEffectiveReady(s) {
    const mType = String(s.media_type || "image").toLowerCase();
    if (mType === "video") return Boolean(s.video_path);
    return Boolean(s.image_path);
  }

  function buildSlideThumbSig(s, ratio, queueRunning) {
    return [
      s.media_type || "image",
      s.video_path || "",
      s.video_status || "",
      s.video_mode || "",
      s.chain_from_idx || 0,
      s.video_error || "",
      s.image_path || "",
      s.image_status || "",
      s.error || "",
      ratio || "",
      queueRunning === false ? "paused" : "live",
    ].join("|");
  }

  function buildSlideThumbHtml(s, ratio, queueRunning) {
    const mType = String(s.media_type || "image").toLowerCase();
    const vidStream = s.video_path ? `/api/hhd/postprod/stream?path=${encodeURIComponent(s.video_path)}` : "";
    const imgStream = s.image_path ? `/api/hhd/postprod/stream?path=${encodeURIComponent(s.image_path)}` : "";
    const liveWorkerStates = ["running", "connecting_account", "opening_chat", "sending", "generating", "downloading"];
    const vLive = liveWorkerStates.includes(s.video_status);
    const vQueued = s.video_status === "queued" || s.video_status === "waiting_image";
    const iLive = liveWorkerStates.includes(s.image_status);
    const iQueued = s.image_status === "queued";
    const isPaused = queueRunning === false;
    const isChainMode = String(s.video_mode || "").toLowerCase() === "chain";
    const chainFrom = Number(s.chain_from_idx || 0);
    const boxH = ratio === "9:16" ? "160px" : "80px";

    if (mType === "video" && vidStream) {
      return `
        <div style="position:relative;width:118px;margin:0 auto;">
          <video src="${vidStream}" muted loop playsinline preload="metadata"
            onmouseenter="this.play().catch(()=>{})" onmouseleave="this.pause()" onclick="this.paused?this.play():this.pause()"
            title="Di chuột hoặc nhấp để xem thử chuyển động Video của cảnh này"
            style="width:118px;height:${boxH};object-fit:cover;border-radius:8px;border:1.5px solid ${isChainMode ? "#10b981" : "#ec4899"};background:#090d16;cursor:pointer;display:block;"></video>
          <div style="display:flex;justify-content:space-between;align-items:center;margin-top:3px;gap:3px;">
            <span style="background:${isChainMode ? "rgba(6,78,59,0.38)" : "rgba(236,72,153,0.22)"};color:${isChainMode ? "#6ee7b7" : "#f9a8d4"};border:1px solid ${isChainMode ? "rgba(52,211,153,0.5)" : "rgba(236,72,153,0.45)"};border-radius:4px;font-size:9.3px;font-weight:800;padding:1px 5px;">${isChainMode && chainFrom > 0 ? `🔗 NỐI #${chainFrom}` : "🎬 VIDEO XONG"}</span>
            <a href="${vidStream}" target="_blank" style="font-size:10px;color:#38bdf8;text-decoration:none;" title="Mở clip gốc trong tab mới">↗ Mở</a>
          </div>
        </div>
      `;
    }

    if (imgStream) {
      let subBadge = "";
      if (mType === "video") {
        if (vLive) {
          subBadge = `<div style="margin-top:3px;padding:2px 4px;border-radius:5px;background:rgba(236,72,153,0.25);color:#fbcfe8;font-size:9.5px;font-weight:700;">🎬 Đang quay I2V...</div>`;
        } else if (vQueued) {
          const lbl = isPaused ? "⏸ Tạm dừng chờ chạy" : s.video_status === "waiting_image" ? "⏳ Chuẩn bị I2V..." : "🕒 Chờ tới lượt quay...";
          subBadge = `<div style="margin-top:3px;padding:2px 4px;border-radius:5px;background:rgba(245,158,11,0.18);color:#fde68a;font-size:9.5px;font-weight:700;">${lbl}</div>`;
        } else if (s.video_status === "failed") {
          subBadge = `<div style="margin-top:3px;color:#fca5a5;font-size:9.5px;font-weight:700;" title="${esc(s.video_error)}">⚠ Lỗi Video - bấm I2V</div>`;
        } else {
          subBadge = `<div style="margin-top:3px;color:#f9a8d4;font-size:9.5px;font-weight:700;">📌 Đã có ảnh khóa mặt</div>`;
        }
      } else if (vidStream) {
        subBadge = `<div style="margin-top:3px;color:#34d399;font-size:9.5px;">(Đã có sẵn clip Video)</div>`;
      }
      return `
        <div style="width:118px;margin:0 auto;">
          <a href="${imgStream}" target="_blank" title="Nhấp xem ảnh gốc cỡ lớn">
            <img src="${imgStream}" loading="lazy" style="width:118px;height:${boxH};object-fit:cover;border-radius:8px;border:1px solid ${mType === "video" ? "rgba(236,72,153,0.55)" : "rgba(52,211,153,0.5)"};background:#090d16;display:block;">
          </a>
          ${subBadge}
        </div>
      `;
    }

    let stLabel = "";
    if (mType === "video") {
      if (iLive) {
        stLabel = `<span style="color:#c084fc;font-size:10.5px;font-weight:700;">🎨 Đang vẽ ảnh khóa mặt → I2V...</span>`;
      } else if (vLive) {
        stLabel = isChainMode && chainFrom > 0
          ? `<span style="color:#6ee7b7;font-size:10.5px;font-weight:700;">🔗 Đang quay nối từ Frame cuối Cảnh #${chainFrom}...</span>`
          : `<span style="color:#f472b6;font-size:10.5px;font-weight:700;">🎬 Đang quay Video trên Muse...</span>`;
      } else if (s.video_status === "waiting_image" || iQueued || vQueued) {
        stLabel = isPaused
          ? `<span style="color:#fbbf24;font-size:10.5px;font-weight:700;">⏸ Đang tạm dừng<br><small style="color:#fde68a;font-weight:600;">Bấm ▶ Chạy tiếp</small></span>`
          : isChainMode && chainFrom > 0
          ? `<span style="color:#6ee7b7;font-size:10.2px;font-weight:700;">🔗 Chờ Cảnh #${chainFrom} xong để lấy Frame cuối...</span>`
          : `<span style="color:#7dd3fc;font-size:10.5px;font-weight:700;">🕒 Đang xếp hàng chờ tới lượt quay...</span>`;
      } else if (s.video_status === "failed") {
        stLabel = `<span style="color:#f87171;font-size:10.5px;font-weight:700;" title="${esc(s.video_error)}">⚠ Lỗi quay Video</span>`;
      } else {
        stLabel = `<span style="color:#f9a8d4;font-size:10.5px;font-weight:600;">🎬 Chờ quay Video</span>`;
      }
    } else {
      if (iLive) {
        stLabel = `<span style="color:#34d399;font-size:10.5px;font-weight:700;">🎨 Đang vẽ trên Muse...</span>`;
      } else if (iQueued) {
        stLabel = isPaused
          ? `<span style="color:#fbbf24;font-size:10.5px;font-weight:700;">⏸ Đang tạm dừng<br><small style="color:#fde68a;font-weight:600;">Bấm ▶ Chạy tiếp</small></span>`
          : `<span style="color:#7dd3fc;font-size:10.5px;font-weight:700;">🕒 Đang xếp hàng chờ tới lượt vẽ...</span>`;
      } else if (s.image_status === "failed") {
        stLabel = `<span style="color:#f87171;font-size:10.5px;font-weight:700;" title="${esc(s.error)}">⚠ Lỗi - bấm Vẽ lại</span>`;
      } else {
        stLabel = `<span style="color:#94a3b8;font-size:10.5px;">🖼 Chờ vẽ ảnh</span>`;
      }
    }

    return `<div style="width:118px;height:${ratio === "9:16" ? "144px" : "76px"};border-radius:8px;border:1px dashed ${mType === "video" ? "rgba(236,72,153,0.45)" : "rgba(148,163,184,0.35)"};display:flex;align-items:center;justify-content:center;padding:6px;background:rgba(9,13,22,0.72);margin:0 auto;text-align:center;">
      ${stLabel}
    </div>`;
  }

  function buildVsHeaderCardHtml(p) {
    const steps = computeVsSteps(p.status);
    const slides = p.slides || [];
    const total = Math.max(1, Number(p.total_slides || slides.length || 1));
    const vidScenes = slides.filter((s) => String(s.media_type || "image").toLowerCase() === "video");
    const imgScenes = slides.filter((s) => String(s.media_type || "image").toLowerCase() !== "video");
    const doneVid = vidScenes.filter((s) => Boolean(s.video_path)).length;
    const doneImg = imgScenes.filter((s) => Boolean(s.image_path)).length;
    const anyReadyMediaCnt = slides.filter((s) => Boolean(s.video_path || s.image_path)).length;
    const doneEffective = slides.length ? doneVid + doneImg : Number(p.done_slides || 0);
    const missingEffectiveCnt = Math.max(0, slides.length - doneEffective);
    const missingImgOnlyCnt = slides.filter((s) => String(s.media_type || "image").toLowerCase() !== "video" && !s.image_path).length;
    const i2vCandidatesCnt = slides.filter((s) => Boolean(s.image_path) && !s.video_path).length;
    const activeVidStates = ["queued", "waiting_image", "running", "connecting_account", "opening_chat", "sending", "generating", "downloading"];
    const missingVidScenes = vidScenes.filter((s) => !s.video_path && !activeVidStates.includes(String(s.video_status || "")));
    const chainBtnCnt = missingVidScenes.length > 0 ? missingVidScenes.length : vidScenes.length > 0 ? vidScenes.length : slides.length;
    const curProjWf = String(p.video_workflow || "direct_t2v").toLowerCase();

    const runningNow = Number(p.running_slides || 0);
    const pct = computeVsPct(p);
    const isRunningVs = ["analyzing", "generating_images", "generating_videos", "rendering_video"].includes(p.status);

    const pMode = String(p.production_mode || "slide").toLowerCase();
    const modeBadgeHtml =
      (pMode === "full_video"
        ? `<span class="badge" style="background:linear-gradient(135deg,#db2777,#7c3aed);color:#fff;font-size:10.5px;">🎬 FULL VIDEO MUSE</span>`
        : pMode === "hybrid"
        ? `<span class="badge" style="background:linear-gradient(135deg,#d97706,#db2777);color:#fff;font-size:10.5px;">⚡ HYBRID PRO</span>`
        : `<span class="badge" style="background:rgba(2,132,199,0.28);color:#7dd3fc;font-size:10.5px;">🖼 ẢNH SLIDE + I2V</span>`) +
      (curProjWf === "frame_chain"
        ? ` <span class="hhd-chain-pill" title="Chế độ Nối Chuỗi Frame Cuối: Tự lấy Frame cuối cảnh trước làm tham chiếu mở đầu cho cảnh tiếp theo">🔗 NỐI CHUỖI FRAME CUỐI</span>`
        : curProjWf === "storyboard_i2v"
        ? ` <span class="badge" style="background:rgba(168,85,247,0.25);color:#e9d5ff;font-size:10px;">🎯 KHÓA MẶT I2V</span>`
        : "");

    const curMotion = $id("hhd-vs-rerender-motion")?.value || p.motion_mode || "ken_burns";
    const curSubsEl = $id("hhd-vs-rerender-subs");
    const curSubs = curSubsEl ? curSubsEl.checked : p.burn_subtitles !== false;

    const projCharIds = new Set(p.selected_char_ids || []);
    const projChars = bankChars.filter((c) => projCharIds.has(c.id));
    const castBarHtml = `
      <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;margin-top:8px;padding:6px 10px;border-radius:8px;background:rgba(139,92,246,0.12);border:1px solid rgba(139,92,246,0.28);">
        <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
          <span style="font-size:11.5px;font-weight:700;color:#e9d5ff;">👥 Nhân vật đồng bộ:</span>
          ${
            projChars.length > 0
              ? projChars
                  .map(
                    (c) => `
                  <span style="display:inline-flex;align-items:center;gap:5px;padding:2px 8px 2px 3px;border-radius:999px;background:rgba(15,23,42,0.85);border:1px solid rgba(52,211,153,0.45);font-size:11px;color:#6ee7b7;font-weight:700;">
                    ${c.ref ? `<img src="/api/refs/${encodeURIComponent(c.ref)}" style="width:20px;height:20px;border-radius:50%;object-fit:cover;">` : "👤"}
                    ${esc(c.name)}
                  </span>`
                  )
                  .join("")
              : `<span class="hint" style="margin:0;font-size:11px;">Chưa gắn ảnh nhân vật (Tích chọn nhân vật ở cột trái rồi bấm nút bên phải để gắn!)</span>`
          }
        </div>
        <button type="button" class="btn secondary" id="hhd-vs-sync-cast-btn" style="padding:4px 9px;font-size:11px;border-color:#a78bfa;color:#ddd6fe;">
          🔗 Gắn ${vsSelectedCharIds.size || ""} nhân vật đang chọn ở cột trái
        </button>
      </div>
    `;

    const step2Summary =
      vidScenes.length > 0 && imgScenes.length > 0
        ? `2. Muse (🎬${doneVid}/${vidScenes.length} · 🖼${doneImg}/${imgScenes.length})`
        : vidScenes.length > 0
        ? `2. Quay Video Muse (${doneVid}/${vidScenes.length}${runningNow > 0 ? ` · ${runningNow} luồng` : ""})`
        : `2. Vẽ ảnh Muse (${doneImg}/${slides.length || total}${runningNow > 0 ? ` · ${runningNow} luồng` : ""})`;

    return `
      <div class="hhd-am-card ${p.status === "done" ? "done" : p.status === "failed" ? "failed" : ""}" style="margin-bottom:12px;">
        <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:10px;flex-wrap:wrap;">
          <div style="flex:1;min-width:220px;">
            <div style="display:flex;align-items:center;gap:8px;flex-wrap:wrap;">
              <strong style="font-size:15px;color:#f8fafc;">🎙 ${esc(p.title)}</strong>
              <button type="button" class="vs-proj-icon-btn vs-rename-proj" data-id="${esc(p.id)}" title="Đổi tên dự án cho dễ nhớ">✏️ Đổi tên</button>
              ${modeBadgeHtml}
            </div>
            <div style="font-size:12.5px;color:${p.status === "failed" ? "#fca5a5" : "#38bdf8"};font-weight:700;margin-top:3px;">${esc(p.step_label || p.status)}</div>
            <small class="hint">Voice gốc: ${esc(p.voice_name || "")} (${p.voice_duration || 0}s · ${((p.voice_duration || 0) / 60).toFixed(1)} phút) · Tỷ lệ ${esc(p.ratio)} · 🎬 ${doneVid}/${vidScenes.length} Video · 🖼 ${doneImg}/${imgScenes.length} Ảnh</small>
          </div>
          <div style="display:flex;gap:6px;align-items:center;flex-wrap:wrap;">
            ${
              p.status === "failed" || (p.status === "analyzing" && slides.length === 0)
                ? `<button type="button" class="btn primary vs-retry-analyze" data-id="${esc(p.id)}" style="padding:5px 11px;font-size:11.5px;background:#0284c7;color:#fff;">🔄 Chạy lại phân tích Voice</button>`
                : ""
            }
            ${
              ["generating_images", "generating_videos"].includes(p.status) && p.queue_running === false
                ? `<button type="button" class="btn primary vs-resume-queue" data-id="${esc(p.id)}" style="padding:5px 11px;font-size:11.5px;background:#10b981;color:#fff;">▶ Tiếp tục chạy hàng đợi</button>`
                : ""
            }
            ${
              p.final_video || p.project_dir
                ? `<button type="button" class="btn secondary vs-open-proj-dir" data-path="${esc(p.final_video || p.project_dir)}" style="padding:5px 10px;font-size:11.5px;border-color:rgba(56,189,248,0.45);color:#7dd3fc;" title="Mở thư mục chứa toàn bộ file Ảnh, Video & MP4 của dự án này">📂 Thư mục dự án</button>`
                : ""
            }
            <button type="button" class="btn secondary vs-del-proj" data-id="${esc(p.id)}" style="padding:5px 10px;font-size:11.5px;border-color:rgba(239,68,68,0.4);color:#fca5a5;">🗑 Xóa dự án</button>
          </div>
        </div>

        ${castBarHtml}

        <div class="hhd-am-steps steps-3" style="margin-top:10px;">
          <div class="hhd-am-step ${steps[0]}">1. Nghe &amp; Tách nhịp (${slides.length || total} cảnh)</div>
          <div class="hhd-am-step ${steps[1]}">${step2Summary}</div>
          <div class="hhd-am-step ${steps[2]}">3. Dựng Phim MP4</div>
        </div>

        ${buildLiveProgressWidget(p, pct, isRunningVs)}

        <div id="hhd-vs-video-player-slot"></div>

        ${
          slides.length > 0
            ? `
          <div style="display:flex;flex-wrap:wrap;gap:8px;align-items:center;justify-content:space-between;margin-top:12px;padding-top:10px;border-top:1px solid rgba(148,163,184,0.16);">
            <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
              <select id="hhd-vs-rerender-motion" style="font-size:12px;padding:5px 8px;width:auto;" title="Hiệu ứng cho các cảnh dùng Ảnh Slide">
                <option value="ken_burns" ${curMotion === "ken_burns" ? "selected" : ""}>🎥 Ảnh: Ken Burns 4 hướng</option>
                <option value="gentle_zoom" ${curMotion === "gentle_zoom" ? "selected" : ""}>🔍 Ảnh: Zoom In nhẹ</option>
                <option value="static" ${curMotion === "static" ? "selected" : ""}>🖼 Ảnh: Khung tĩnh</option>
              </select>
              <label class="check" style="font-size:12px;">
                <input type="checkbox" id="hhd-vs-rerender-subs" ${curSubs ? "checked" : ""}>
                <span>Đốt phụ đề</span>
              </label>
              <button type="button" class="btn secondary" id="hhd-vs-proj-sub-btn" style="padding:5px 10px;font-size:11.5px;border-color:rgba(251,191,36,0.55);color:#fde047;font-weight:700;" title="Chọn màu chữ, font Việt hóa, hiệu ứng Karaoke/CapCut Pop, Tiêu đề Hook & Đóng dấu kênh">
                🎨 Phụ đề Pro (${esc(formatSubStyleSummary(p.subtitle_style))})
              </button>
              <button type="button" class="btn secondary vs-export-sub-btn" data-fmt="srt" style="padding:5px 8px;font-size:11px;border-color:rgba(56,189,248,0.4);color:#7dd3fc;" title="Lưu file phụ đề rời .SRT chuẩn quốc tế về máy tính để đăng kèm lên YouTube/Facebook tăng SEO">⬇ .SRT</button>
              <button type="button" class="btn secondary vs-export-sub-btn" data-fmt="ass" style="padding:5px 8px;font-size:11px;border-color:rgba(168,85,247,0.4);color:#d8b4fe;" title="Lưu file phụ đề .ASS giữ nguyên màu sắc, font chữ & hiệu ứng chữ chạy về máy tính">⬇ .ASS</button>
            </div>
            <div style="display:flex;gap:7px;flex-wrap:wrap;align-items:center;">
              <select id="hhd-vs-proj-wf-sel" style="font-size:11.5px;padding:6px 8px;width:auto;border-color:${curProjWf === "frame_chain" ? "rgba(52,211,153,0.65)" : "rgba(236,72,153,0.45)"};color:${curProjWf === "frame_chain" ? "#6ee7b7" : "#fbcfe8"};font-weight:700;" title="Đổi phương thức quay Video của dự án hiện tại (Áp dụng ngay khi bấm Chạy Tự Động hoặc Quay Nối Chuỗi)">
                <option value="direct_t2v" ${curProjWf === "direct_t2v" ? "selected" : ""}>⚡ Video: Đa Luồng Tốc Độ</option>
                <option value="frame_chain" ${curProjWf === "frame_chain" ? "selected" : ""}>🔗 Video: Nối Chuỗi Frame Cuối</option>
                <option value="storyboard_i2v" ${curProjWf === "storyboard_i2v" ? "selected" : ""}>🎯 Video: Khóa Mặt I2V</option>
              </select>
              ${
                missingEffectiveCnt > 0
                  ? `<button type="button" class="btn primary" id="hhd-vs-run-auto-media" style="padding:7px 12px;font-size:12px;background:linear-gradient(135deg,#db2777,#6366f1);color:#fff;font-weight:700;" title="Tự động vẽ bù các cảnh Ảnh thiếu và quay bù các cảnh Video thiếu theo đúng thiết lập từng cảnh!">
                      ⚡ Chạy Tự Động ${missingEffectiveCnt} Cảnh Thiếu
                     </button>`
                  : ""
              }
              <button type="button" class="btn secondary" id="hhd-vs-bulk-chain" style="padding:7px 11px;font-size:11.5px;background:rgba(6,78,59,0.38);border-color:#10b981;color:#6ee7b7;font-weight:800;" title="Quay Video dạng Nối Chuỗi tuần tự: Tự động chụp Frame cuối của video trước gắn làm Ảnh tham chiếu #1 + Ảnh chân dung Nhân vật cho video kế tiếp!">
                🔗 Quay Nối Chuỗi (${chainBtnCnt} cảnh)
              </button>
              ${
                missingImgOnlyCnt > 0 && vidScenes.length === 0
                  ? `<button type="button" class="btn secondary" id="hhd-vs-gen-turbo" style="padding:7px 10px;font-size:11.5px;border-color:#38bdf8;color:#7dd3fc;">
                      🚀 Vẽ 2x2 Turbo (${missingImgOnlyCnt})
                     </button>`
                  : ""
              }
              ${
                i2vCandidatesCnt > 0
                  ? `<button type="button" class="btn secondary" id="hhd-vs-bulk-i2v" style="padding:7px 11px;font-size:11.5px;border-color:#f472b6;color:#fbcfe8;font-weight:700;" title="Lấy toàn bộ các bức ảnh đã vẽ xong làm First-Frame để quay thành Video chuyển động thật (I2V)!">
                      🎥 Quay Video I2V Từ ${i2vCandidatesCnt} Ảnh Đã Có
                     </button>`
                  : ""
              }
              <button type="button" class="btn primary" id="hhd-vs-render-mp4" ${anyReadyMediaCnt === 0 || p.status === "rendering_video" ? "disabled" : ""}
                style="padding:7px 14px;font-size:12px;background:linear-gradient(135deg,#10b981,#059669);color:#fff;font-weight:700;">
                🎬 ${p.final_video ? "Xuất Lại MP4 (GPU Siêu Tốc)" : `Dựng & Xuất Phim MP4 Ngay (${doneEffective}/${slides.length} cảnh)`}
              </button>
            </div>
          </div>`
            : ""
        }
      </div>
    `;
  }

  function bindVsHeaderEvents(headerSlot, p) {
    headerSlot.querySelectorAll(".vs-retry-analyze").forEach((b) => {
      b.onclick = async () => {
        try {
          b.disabled = true;
          b.textContent = "⏳ Đang khởi động lại...";
          const secVal = parseFloat($id("hhd-vs-sec-per-slide")?.value || p.sec_per_slide || 0);
          const pModeVal = $id("hhd-vs-prod-mode")?.value || p.production_mode || "slide";
          await reqJson(`/api/hhd/voice-slide/${encodeURIComponent(b.dataset.id)}/retry-analyze`, "POST", {
            auto_run: p.auto_run !== false,
            sec_per_slide: secVal,
            production_mode: pModeVal,
            video_workflow: $id("hhd-vs-video-workflow")?.value || p.video_workflow || "direct_t2v",
            video_clip_dur: parseInt($id("hhd-vs-video-clip-dur")?.value || p.video_clip_dur || 10, 10),
            hybrid_hook_sec: parseFloat($id("hhd-vs-hybrid-hook-sec")?.value || p.hybrid_hook_sec || 30),
          });
          toast("🚀 Đã chạy lại phân tích Voice! Theo dõi % tiến trình & nhịp tim trực tiếp bên dưới.");
          await loadVoiceSlideProjects();
        } catch (e) {
          toast(e.message, true);
          b.disabled = false;
        }
      };
    });

    headerSlot.querySelectorAll(".vs-resume-queue").forEach((b) => {
      b.onclick = async () => {
        try {
          b.disabled = true;
          const r = await reqJson(`/api/hhd/voice-slide/${encodeURIComponent(b.dataset.id)}/resume-queue`, "POST");
          toast(`▶ Đã kích hoạt chạy tiếp hàng đợi Muse (${r.scope === "video" ? "Video" : "Ảnh"})!`);
          await loadVoiceSlideProjects();
        } catch (e) {
          toast(e.message, true);
          b.disabled = false;
        }
      };
    });

    headerSlot.querySelectorAll(".vs-rename-proj").forEach((b) => {
      b.onclick = () => {
        const target = vsProjects.find((x) => x.id === b.dataset.id) || p;
        promptRenameVsProject(target);
      };
    });

    headerSlot.querySelectorAll(".vs-open-proj-dir").forEach((b) => {
      b.onclick = () => reqJson("/api/open-path", "POST", { path: b.dataset.path }).catch(() => {});
    });

    headerSlot.querySelectorAll(".vs-del-proj").forEach((b) => {
      b.onclick = () => deleteVsProjectById(b.dataset.id);
    });

    const btnSyncCast = $id("hhd-vs-sync-cast-btn");
    if (btnSyncCast) {
      btnSyncCast.onclick = async () => {
        const ids = Array.from(vsSelectedCharIds);
        if (!ids.length && (p.selected_char_ids || []).length > 0) {
          if (!confirm("Bạn đang không chọn nhân vật nào ở Cột 01. Bạn có muốn gỡ các nhân vật hiện tại khỏi dự án này không? (Nếu muốn gắn thêm nhân vật mới, hãy chọn/tạo nhân vật ở Cột 01 trước!)")) {
            return;
          }
        }
        try {
          btnSyncCast.disabled = true;
          const r = await reqJson(`/api/hhd/voice-slide/${encodeURIComponent(p.id)}/sync-cast`, "POST", {
            selected_char_ids: ids,
          });
          const idxProj = vsProjects.findIndex((x) => x.id === p.id);
          if (idxProj >= 0 && r.project) vsProjects[idxProj] = r.project;
          const ws = $id("hhd-vs-active-workspace");
          if (ws) ws.dataset.renderedProjId = "";
          renderVoiceSlideWorkspace();
          toast(
            ids.length
              ? `✅ Đã gắn ${ids.length} nhân vật đồng bộ cho cả Ảnh & Video của dự án!`
              : "Đã gỡ nhân vật tham chiếu khỏi dự án."
          );
        } catch (e) {
          toast(e.message, true);
        } finally {
          btnSyncCast.disabled = false;
        }
      };
    }

    const projWfSel = $id("hhd-vs-proj-wf-sel");
    if (projWfSel) {
      projWfSel.onchange = async () => {
        try {
          const newWf = projWfSel.value || "direct_t2v";
          const r = await reqJson(`/api/hhd/voice-slide/${encodeURIComponent(p.id)}`, "PATCH", {
            video_workflow: newWf,
          });
          const idxProj = vsProjects.findIndex((x) => x.id === p.id);
          if (idxProj >= 0 && r.project) vsProjects[idxProj] = r.project;
          const lbl =
            newWf === "frame_chain"
              ? "🔗 Nối Chuỗi Frame Cuối (lấy Frame cuối cảnh trước làm tham chiếu cảnh sau)"
              : newWf === "storyboard_i2v"
              ? "🎯 Khóa Mặt 2 Bước (I2V)"
              : "⚡ Quay Đa Luồng Tốc Độ";
          toast(`✅ Đã chuyển phương thức Video của dự án sang: ${lbl}`);
          renderVoiceSlideWorkspace();
        } catch (e) {
          toast(e.message, true);
        }
      };
    }

    const btnBulkChain = $id("hhd-vs-bulk-chain");
    if (btnBulkChain) {
      btnBulkChain.onclick = async () => {
        const slides = p.slides || [];
        const activeVidStates = ["queued", "waiting_image", "running", "connecting_account", "opening_chat", "sending", "generating", "downloading"];
        const vidScenes = slides.filter((s) => String(s.media_type || "image").toLowerCase() === "video");
        const missingVid = vidScenes.filter((s) => !s.video_path && !activeVidStates.includes(String(s.video_status || "")));

        let targetIndices = [];
        let forceFlag = false;
        if (missingVid.length > 0) {
          targetIndices = missingVid.map((s) => Number(s.index)).sort((a, b) => a - b);
        } else if (vidScenes.length > 0) {
          if (
            !confirm(
              `Các cảnh Video hiện đã có clip hoặc đang chạy. Bạn có muốn xếp hàng quay lại toàn bộ ${vidScenes.length} cảnh Video theo chế độ 🔗 Nối Chuỗi Frame Cuối (lấy Frame cuối video trước làm tham chiếu cho video tiếp theo) không?`
            )
          ) {
            return;
          }
          targetIndices = vidScenes.map((s) => Number(s.index)).sort((a, b) => a - b);
          forceFlag = true;
        } else if (slides.length > 0) {
          if (
            !confirm(
              `Dự án này hiện đang để chế độ Ảnh Slide. Bạn có muốn chuyển toàn bộ ${slides.length} phân cảnh sang quay 🔗 Video Nối Chuỗi (lấy Frame cuối video trước làm tham chiếu cho video tiếp theo) không?`
            )
          ) {
            return;
          }
          targetIndices = slides.map((s) => Number(s.index)).sort((a, b) => a - b);
          forceFlag = true;
        }
        if (!targetIndices.length) return;

        try {
          btnBulkChain.disabled = true;
          await reqJson(`/api/hhd/voice-slide/${encodeURIComponent(p.id)}`, "PATCH", {
            video_workflow: "frame_chain",
          }).catch(() => {});
          const r = await reqJson(`/api/hhd/voice-slide/${encodeURIComponent(p.id)}/generate-videos`, "POST", {
            slide_indices: targetIndices,
            chain_frames: true,
            use_i2v: false,
            force: forceFlag,
            auto_render: true,
          });
          const ws = $id("hhd-vs-active-workspace");
          if (ws) ws.dataset.renderedProjId = "";
          toast(
            `🔗 Đã kích hoạt Quay Video Nối Chuỗi cho ${r.video_enqueued || targetIndices.length} cảnh! Hệ thống sẽ tự lấy Frame cuối video trước làm tham chiếu cho video kế tiếp.`
          );
          await loadVoiceSlideProjects();
        } catch (e) {
          toast(e.message, true);
          btnBulkChain.disabled = false;
        }
      };
    }

    const btnRunAuto = $id("hhd-vs-run-auto-media");
    if (btnRunAuto) {
      btnRunAuto.onclick = async () => {
        try {
          btnRunAuto.disabled = true;
          const r = await reqJson(`/api/hhd/voice-slide/${encodeURIComponent(p.id)}/run-auto-media`, "POST", {
            auto_render: true,
          });
          if (r.resumed) {
            toast(`▶ Đã kích hoạt chạy ngay hàng đợi (${r.queued_images || 0} cảnh Ảnh + ${r.queued_videos || 0} cảnh Video) trên ${r.live_accounts || ""} nick Muse đang sống!`);
          } else {
            toast(`⚡ Đã nạp tự động: ${r.images || 0} lệnh Ảnh + ${(r.videos || 0) + (r.waiting_image || 0)} cảnh Video Muse!`);
          }
          await loadVoiceSlideProjects();
        } catch (e) {
          toast(e.message, true);
          btnRunAuto.disabled = false;
        }
      };
    }

    const btnGenTurbo = $id("hhd-vs-gen-turbo");
    if (btnGenTurbo) {
      btnGenTurbo.onclick = async () => {
        try {
          btnGenTurbo.disabled = true;
          const r = await reqJson(`/api/hhd/voice-slide/${encodeURIComponent(p.id)}/generate-images`, "POST", {
            auto_render: true,
            gen_mode: "grid_2x2",
          });
          if (r.resumed) {
            toast(`▶ Đã kích hoạt chạy ngay hàng đợi vẽ ảnh trên ${r.live_accounts || ""} nick Muse đang sống!`);
          } else {
            toast(`🚀 Đã kích hoạt 2x2 Grid Turbo cho ${r.enqueued} ảnh (nhanh gấp 4x)!`);
          }
          await loadVoiceSlideProjects();
        } catch (e) {
          toast(e.message, true);
          btnGenTurbo.disabled = false;
        }
      };
    }

    const btnBulkI2v = $id("hhd-vs-bulk-i2v");
    if (btnBulkI2v) {
      btnBulkI2v.onclick = async () => {
        try {
          btnBulkI2v.disabled = true;
          const r = await reqJson(`/api/hhd/voice-slide/${encodeURIComponent(p.id)}/generate-videos`, "POST", {
            all_ready_images: true,
            use_i2v: true,
            auto_render: true,
          });
          const ws = $id("hhd-vs-active-workspace");
          if (ws) ws.dataset.renderedProjId = "";
          toast(`🎥 Đã đẩy ${r.video_enqueued} bức ảnh sang quay Video chuyển động thật (Image-to-Video)!`);
          await loadVoiceSlideProjects();
        } catch (e) {
          toast(e.message, true);
          btnBulkI2v.disabled = false;
        }
      };
    }

    const btnProjSub = $id("hhd-vs-proj-sub-btn");
    if (btnProjSub) {
      btnProjSub.onclick = () => openSubtitleStudioModal(p.id);
    }

    headerSlot.querySelectorAll(".vs-export-sub-btn").forEach((b) => {
      b.onclick = async () => {
        const fmt = b.dataset.fmt || "srt";
        const oldTxt = b.textContent;
        try {
          b.disabled = true;
          b.textContent = "⏳...";
          const r = await reqJson(`/api/hhd/voice-slide/${encodeURIComponent(p.id)}/save-subtitles-as`, "POST", { fmt });
          if (r && !r.cancelled && r.saved_path) {
            toast(`✅ Đã lưu phụ đề .${fmt.toUpperCase()} về máy: ${r.saved_path}`);
          }
        } catch (e) {
          toast(e.message, true);
        } finally {
          b.disabled = false;
          b.textContent = oldTxt;
        }
      };
    });

    const btnRenderMp4 = $id("hhd-vs-render-mp4");
    if (btnRenderMp4) {
      btnRenderMp4.onclick = async () => {
        try {
          btnRenderMp4.disabled = true;
          btnRenderMp4.textContent = "⏳ Đang đồng bộ Video/Ảnh & ghép Voice siêu tốc...";
          const motionVal = $id("hhd-vs-rerender-motion")?.value || p.motion_mode || "ken_burns";
          const subsVal = Boolean($id("hhd-vs-rerender-subs")?.checked);
          await reqJson(`/api/hhd/voice-slide/${encodeURIComponent(p.id)}/render`, "POST", {
            motion_mode: motionVal,
            burn_subtitles: subsVal,
          });
          toast("🎉 Đã xuất thành công Phim MP4 hoàn chỉnh khớp 100% độ dài Voice!");
          await loadVoiceSlideProjects();
        } catch (e) {
          toast(e.message, true);
          await loadVoiceSlideProjects();
        }
      };
    }
  }

  function buildVsHeaderSig(p) {
    const slides = p.slides || [];
    const mTypesSig = slides.map((s) => `${s.media_type || "i"}:${s.video_path ? 1 : 0}:${s.image_path ? 1 : 0}`).join(",");
    return [
      p.id,
      p.title || "",
      p.video_workflow || "",
      p.status,
      p.step_label || "",
      p.progress_pct || 0,
      p.done_slides || 0,
      p.done_videos || 0,
      p.done_images || 0,
      p.running_slides || 0,
      p.queue_running,
      p.final_video || "",
      (p.selected_char_ids || []).join(","),
      vsSelectedCharIds.size,
      formatSubStyleSummary(p.subtitle_style),
      mTypesSig,
    ].join("|");
  }

  function syncVsVideoSlot(videoContainer, p) {
    if (!videoContainer) return;
    const fVid = String(p.final_video || "");
    if (!fVid) {
      if (videoContainer.dataset.videoKey !== "") {
        videoContainer.innerHTML = "";
        videoContainer.dataset.videoKey = "";
      }
      return;
    }
    if (videoContainer.dataset.videoKey === fVid && videoContainer.querySelector("video")) {
      return;
    }
    videoContainer.dataset.videoKey = fVid;
    const streamUrl = `/api/hhd/postprod/stream?path=${encodeURIComponent(fVid)}`;
    videoContainer.innerHTML = `
      <div style="margin-top:12px;padding:10px;background:rgba(6,78,59,0.22);border:1px solid rgba(16,185,129,0.4);border-radius:10px;">
        <video controls preload="metadata" playsinline src="${streamUrl}" style="width:100%;height:260px;object-fit:contain;border-radius:8px;background:#000;display:block;"></video>
        <div style="display:flex;gap:8px;margin-top:8px;flex-wrap:wrap;">
          <button type="button" class="btn secondary vs-open-folder" data-path="${esc(fVid)}" style="flex:1;padding:7px;font-size:12px;">📂 Mở thư mục chứa MP4</button>
          <button type="button" class="btn primary vs-save-final-mp4" data-path="${esc(fVid)}" data-name="${esc(p.title || "Phim_HHD_K94")}.mp4" style="flex:1;padding:7px;font-size:12px;font-weight:800;">⬇ Tải Phim Hoàn Chỉnh (${p.final_duration || p.voice_duration}s)</button>
        </div>
      </div>
    `;
    videoContainer.querySelectorAll(".vs-open-folder").forEach((b) => {
      b.onclick = () => reqJson("/api/open-path", "POST", { path: b.dataset.path }).catch(() => {});
    });
    videoContainer.querySelectorAll(".vs-save-final-mp4").forEach((b) => {
      b.onclick = () => triggerSaveFileAs(b.dataset.path, b.dataset.name, b);
    });
  }

  function buildSlideCharChipsHtml(s, projChars) {
    if (!projChars || !projChars.length) return "";
    const activeTags = new Set((s.char_tags || []).map((t) => String(t || "").toUpperCase()));
    return `
      <div class="vs-slide-char-bar" data-idx="${s.index}" style="display:flex;align-items:center;gap:5px;flex-wrap:wrap;margin-top:2px;">
        <span style="font-size:10.5px;color:#94a3b8;">👥 Gắn mặt:</span>
        ${projChars
          .map((c) => {
            const tg = String(c.tag || "").toUpperCase();
            const on = activeTags.has(tg);
            return `<button type="button" class="vs-slide-char-chip" data-idx="${s.index}" data-tag="${esc(tg)}" data-on="${on ? "1" : "0"}"
              style="padding:2px 7px;border-radius:999px;font-size:10.5px;cursor:pointer;border:1px solid ${on ? "#34d399" : "rgba(148,163,184,0.3)"};background:${on ? "rgba(16,185,129,0.22)" : "rgba(15,23,42,0.6)"};color:${on ? "#6ee7b7" : "#94a3b8"};font-weight:${on ? "700" : "500"};">
              ${on ? "☑" : "☐"} ${esc(c.name)}
            </button>`;
          })
          .join("")}
      </div>
    `;
  }

  function buildKeyReasonBadgeHtml(s) {
    const r = String(s.key_reason || "").toLowerCase();
    if (r === "hook") {
      return `<span style="padding:1px 6px;border-radius:999px;font-size:9.5px;font-weight:800;background:rgba(245,158,11,0.22);color:#fcd34d;border:1px solid rgba(245,158,11,0.45);">🔥 HOOK ĐẦU</span>`;
    }
    if (r === "climax") {
      return `<span style="padding:1px 6px;border-radius:999px;font-size:9.5px;font-weight:800;background:rgba(236,72,153,0.22);color:#f9a8d4;border:1px solid rgba(236,72,153,0.45);">⚡ CAO TRÀO</span>`;
    }
    if (r === "finale") {
      return `<span style="padding:1px 6px;border-radius:999px;font-size:9.5px;font-weight:800;background:rgba(168,85,247,0.22);color:#d8b4fe;border:1px solid rgba(168,85,247,0.45);">🏁 KẾT BÀI</span>`;
    }
    return "";
  }

  function syncVsSlidesBulkBar(projId, slides) {
    if (vsSelectedSlideProjId !== projId) {
      vsSelectedSlideProjId = projId;
      vsSelectedSlideIndices.clear();
      vsLastClickedSlideIdx = null;
    }
    const validSet = new Set((slides || []).map((s) => Number(s.index)));
    Array.from(vsSelectedSlideIndices).forEach((idx) => {
      if (!validSet.has(idx)) vsSelectedSlideIndices.delete(idx);
    });

    const total = (slides || []).length;
    const cnt = vsSelectedSlideIndices.size;
    const withMediaCnt = (slides || []).filter((s) => Boolean(s.image_path || s.video_path)).length;

    const btnAll = $id("hhd-vs-slides-sel-all");
    if (btnAll) {
      btnAll.textContent = cnt === total && total > 0 ? "☐ Bỏ chọn tất cả" : `☑ Chọn tất cả (${total} cảnh)`;
    }
    const btnMedia = $id("hhd-vs-slides-sel-hasmedia");
    if (btnMedia) {
      btnMedia.textContent = `🖼 Chọn cảnh đã có ảnh/video (${withMediaCnt})`;
      btnMedia.disabled = withMediaCnt === 0;
    }
    const btnChainSel = $id("hhd-vs-slides-chain-selected");
    if (btnChainSel) {
      btnChainSel.disabled = cnt === 0;
      btnChainSel.textContent = `🔗 Quay Nối Chuỗi Đã Chọn (${cnt})`;
      btnChainSel.style.background = cnt > 0 ? "linear-gradient(135deg,#059669,#0284c7)" : "rgba(6,78,59,0.22)";
      btnChainSel.style.color = cnt > 0 ? "#fff" : "#6ee7b7";
      btnChainSel.style.fontWeight = cnt > 0 ? "800" : "600";
    }
    const btnClear = $id("hhd-vs-slides-clear-media");
    if (btnClear) {
      btnClear.disabled = cnt === 0;
      btnClear.textContent = `🗑 Xóa tất cả ảnh đã chọn (${cnt})`;
      btnClear.style.background = cnt > 0 ? "linear-gradient(135deg,#e11d48,#be123c)" : "";
      btnClear.style.color = cnt > 0 ? "#fff" : "#fda4af";
      btnClear.style.fontWeight = cnt > 0 ? "700" : "500";
    }

    const slidesContainer = $id("hhd-vs-slides-scroll");
    if (slidesContainer) {
      slidesContainer.querySelectorAll(".vs-slide-chk").forEach((chk) => {
        const idx = Number(chk.dataset.idx);
        const want = vsSelectedSlideIndices.has(idx);
        if (chk.checked !== want) chk.checked = want;
        const rowEl = chk.closest(".vs-slide-row");
        if (rowEl) {
          rowEl.style.boxShadow = want ? "inset 0 0 0 1.5px rgba(244,63,94,0.65)" : "";
        }
      });
    }
  }

  function bindVsSlideListEvents(listEl, projId) {
    // 0. Tích chọn cảnh & Thanh xóa hàng loạt ảnh/video cảnh đã chọn
    listEl.querySelectorAll(".vs-slide-chk").forEach((chk) => {
      chk.onclick = (ev) => {
        const idx = Number(chk.dataset.idx);
        const proj = vsProjects.find((x) => x.id === projId);
        const slides = proj?.slides || [];
        if (ev.shiftKey && vsLastClickedSlideIdx !== null && vsLastClickedSlideIdx !== idx) {
          const lo = Math.min(vsLastClickedSlideIdx, idx);
          const hi = Math.max(vsLastClickedSlideIdx, idx);
          slides.forEach((s) => {
            const si = Number(s.index);
            if (si >= lo && si <= hi) {
              if (chk.checked) vsSelectedSlideIndices.add(si);
              else vsSelectedSlideIndices.delete(si);
            }
          });
        } else {
          if (chk.checked) vsSelectedSlideIndices.add(idx);
          else vsSelectedSlideIndices.delete(idx);
        }
        vsLastClickedSlideIdx = idx;
        syncVsSlidesBulkBar(projId, slides);
      };
    });

    const btnSelAll = $id("hhd-vs-slides-sel-all");
    if (btnSelAll) {
      btnSelAll.onclick = () => {
        const proj = vsProjects.find((x) => x.id === projId);
        const slides = proj?.slides || [];
        if (vsSelectedSlideIndices.size === slides.length && slides.length > 0) {
          vsSelectedSlideIndices.clear();
        } else {
          slides.forEach((s) => vsSelectedSlideIndices.add(Number(s.index)));
        }
        syncVsSlidesBulkBar(projId, slides);
      };
    }

    const btnSelMedia = $id("hhd-vs-slides-sel-hasmedia");
    if (btnSelMedia) {
      btnSelMedia.onclick = () => {
        const proj = vsProjects.find((x) => x.id === projId);
        const slides = proj?.slides || [];
        vsSelectedSlideIndices.clear();
        slides.forEach((s) => {
          if (s.image_path || s.video_path) vsSelectedSlideIndices.add(Number(s.index));
        });
        syncVsSlidesBulkBar(projId, slides);
      };
    }

    const btnChainSel = $id("hhd-vs-slides-chain-selected");
    if (btnChainSel) {
      btnChainSel.onclick = async () => {
        const indices = Array.from(vsSelectedSlideIndices).sort((a, b) => a - b);
        if (!indices.length) return;
        try {
          btnChainSel.disabled = true;
          const r = await reqJson(`/api/hhd/voice-slide/${encodeURIComponent(projId)}/generate-videos`, "POST", {
            slide_indices: indices,
            chain_frames: true,
            use_i2v: false,
            force: true,
            auto_render: false,
          });
          listEl.querySelectorAll(".vs-slide-row").forEach((rowEl) => {
            if (indices.includes(Number(rowEl.dataset.slideIdx))) {
              rowEl.classList.add("is-video-scene");
              rowEl.dataset.thumbSig = "";
            }
          });
          toast(
            `🔗 Đã xếp hàng quay Video Nối Chuỗi tuần tự cho ${r.video_enqueued || indices.length} cảnh đã chọn (lấy Frame cuối cảnh trước nối sang cảnh sau)!`
          );
          await loadVoiceSlideProjects();
        } catch (e) {
          toast(e.message, true);
        } finally {
          btnChainSel.disabled = false;
        }
      };
    }

    const btnClearMedia = $id("hhd-vs-slides-clear-media");
    if (btnClearMedia) {
      btnClearMedia.onclick = async () => {
        const indices = Array.from(vsSelectedSlideIndices).sort((a, b) => a - b);
        if (!indices.length) return;
        if (
          !confirm(
            `Xóa toàn bộ Ảnh & Video đã tạo của ${indices.length} cảnh đang chọn (gồm cả file trên ổ đĩa) để vẽ/quay lại từ đầu?`
          )
        ) {
          return;
        }
        try {
          btnClearMedia.disabled = true;
          const r = await reqJson(`/api/hhd/voice-slide/${encodeURIComponent(projId)}/clear-selected-media`, "POST", {
            slide_indices: indices,
            kind: "all",
            delete_files: true,
          });
          vsSelectedSlideIndices.clear();
          const pIdx = vsProjects.findIndex((x) => x.id === projId);
          if (pIdx >= 0 && r.project) vsProjects[pIdx] = r.project;
          listEl.querySelectorAll(".vs-slide-row").forEach((rowEl) => {
            if (indices.includes(Number(rowEl.dataset.slideIdx))) {
              rowEl.dataset.thumbSig = "";
            }
          });
          renderVoiceSlideWorkspace();
          toast(`🗑 Đã xóa ảnh/video của ${r.cleared || indices.length} cảnh (${r.deleted_files || 0} file trên ổ đĩa)!`);
        } catch (e) {
          toast(e.message, true);
        } finally {
          btnClearMedia.disabled = false;
        }
      };
    }

    // 1. Công tắc chuyển đổi [🖼 Ảnh] <-> [🎬 Video] trên từng cảnh
    listEl.querySelectorAll(".vs-toggle-mtype").forEach((btn) => {
      btn.onclick = async () => {
        const idx = Number(btn.dataset.idx);
        const wantType = btn.dataset.mtype;
        try {
          const r = await reqJson(`/api/hhd/voice-slide/${encodeURIComponent(projId)}/slides/${idx}`, "PATCH", {
            media_type: wantType,
          });
          const pIdx = vsProjects.findIndex((x) => x.id === projId);
          if (pIdx >= 0 && r.project) vsProjects[pIdx] = r.project;
          const rowEl = listEl.querySelector(`.vs-slide-row[data-slide-idx="${idx}"]`);
          if (rowEl) {
            rowEl.classList.toggle("is-video-scene", wantType === "video");
            rowEl.querySelectorAll(".vs-toggle-mtype").forEach((b) => {
              const isImgBtn = b.dataset.mtype === "image";
              b.className = `vs-toggle-mtype ${wantType === "image" && isImgBtn ? "on-img" : wantType === "video" && !isImgBtn ? "on-vid" : ""}`;
            });
            const motionDet = rowEl.querySelector(".vs-motion-details");
            if (motionDet && wantType === "video") motionDet.open = true;
            rowEl.dataset.thumbSig = "";
          }
          renderVoiceSlideWorkspace();
        } catch (e) {
          toast(e.message, true);
        }
      };
    });

    // 2. Gắn nhân vật trên từng cảnh
    listEl.querySelectorAll(".vs-slide-char-chip").forEach((chip) => {
      chip.onclick = async () => {
        const idx = Number(chip.dataset.idx);
        const bar = chip.closest(".vs-slide-char-bar");
        if (!bar) return;
        const wasOn = chip.dataset.on === "1";
        chip.dataset.on = wasOn ? "0" : "1";
        const newTags = Array.from(bar.querySelectorAll('.vs-slide-char-chip[data-on="1"]')).map((el) => el.dataset.tag);
        try {
          const r = await reqJson(`/api/hhd/voice-slide/${encodeURIComponent(projId)}/slides/${idx}`, "PATCH", {
            char_tags: newTags,
          });
          const pIdx = vsProjects.findIndex((x) => x.id === projId);
          if (pIdx >= 0 && r.project) vsProjects[pIdx] = r.project;
          const proj = vsProjects[pIdx];
          const pChars = bankChars.filter((c) => (proj?.selected_char_ids || []).includes(c.id));
          const slObj = (proj?.slides || []).find((x) => Number(x.index) === idx);
          if (slObj) {
            const tmp = document.createElement("div");
            tmp.innerHTML = buildSlideCharChipsHtml(slObj, pChars);
            if (tmp.firstElementChild) {
              bar.replaceWith(tmp.firstElementChild);
              bindVsSlideListEvents(listEl, projId);
            }
          }
        } catch (e) {
          toast(e.message, true);
        }
      };
    });

    const saveSlideInputsHelper = async (idx) => {
      const subInp = listEl.querySelector(`.vs-sub-inp[data-idx="${idx}"]`);
      const prmInp = listEl.querySelector(`.vs-prompt-inp[data-idx="${idx}"]`);
      const vprmInp = listEl.querySelector(`.vs-vprompt-inp[data-idx="${idx}"]`);
      const payload = {
        subtitle: subInp ? subInp.value : "",
        prompt: prmInp ? prmInp.value : "",
      };
      if (vprmInp) payload.video_prompt = vprmInp.value;
      await reqJson(`/api/hhd/voice-slide/${encodeURIComponent(projId)}/slides/${idx}`, "PATCH", payload);
    };

    // 3. Lưu nội dung chữ / prompt / motion prompt
    listEl.querySelectorAll(".vs-save-slide").forEach((b) => {
      b.onclick = async () => {
        const idx = Number(b.dataset.idx);
        try {
          b.disabled = true;
          await saveSlideInputsHelper(idx);
          toast(`✅ Đã lưu nội dung Cảnh #${idx}!`);
          await loadVoiceSlideProjects();
        } catch (e) {
          toast(e.message, true);
        } finally {
          b.disabled = false;
        }
      };
    });

    // 4. Nút NGÔI SAO: 🎥 Biến ảnh cảnh này thành Video (I2V)
    listEl.querySelectorAll(".vs-i2v-slide").forEach((b) => {
      b.onclick = async () => {
        const idx = Number(b.dataset.idx);
        try {
          b.disabled = true;
          await saveSlideInputsHelper(idx);
          const r = await reqJson(`/api/hhd/voice-slide/${encodeURIComponent(projId)}/generate-videos`, "POST", {
            slide_indices: [idx],
            use_i2v: true,
            force: true,
            auto_render: false,
          });
          const rowEl = listEl.querySelector(`.vs-slide-row[data-slide-idx="${idx}"]`);
          if (rowEl) {
            rowEl.classList.add("is-video-scene");
            rowEl.dataset.thumbSig = "";
            rowEl.querySelectorAll(".vs-toggle-mtype").forEach((sw) => {
              sw.className = `vs-toggle-mtype ${sw.dataset.mtype === "video" ? "on-vid" : ""}`;
            });
          }
          toast(
            r.waiting_image > 0
              ? `🎨 Cảnh #${idx} chưa có ảnh gốc: Hệ thống đang vẽ ảnh khóa mặt trước rồi tự động quay tiếp Video I2V!`
              : `🎥 Đã gửi ảnh Cảnh #${idx} làm First-Frame sang Muse Video để quay chuyển động thật (I2V)!`
          );
          await loadVoiceSlideProjects();
        } catch (e) {
          toast(e.message, true);
        } finally {
          b.disabled = false;
        }
      };
    });

    // 5. Nút 🎬 Quay Video trực tiếp (Direct T2V từ nhân vật mẫu + prompt)
    listEl.querySelectorAll(".vs-t2v-slide").forEach((b) => {
      b.onclick = async () => {
        const idx = Number(b.dataset.idx);
        try {
          b.disabled = true;
          await saveSlideInputsHelper(idx);
          await reqJson(`/api/hhd/voice-slide/${encodeURIComponent(projId)}/generate-videos`, "POST", {
            slide_indices: [idx],
            use_i2v: false,
            force: true,
            auto_render: false,
          });
          const rowEl = listEl.querySelector(`.vs-slide-row[data-slide-idx="${idx}"]`);
          if (rowEl) {
            rowEl.classList.add("is-video-scene");
            rowEl.dataset.thumbSig = "";
            rowEl.querySelectorAll(".vs-toggle-mtype").forEach((sw) => {
              sw.className = `vs-toggle-mtype ${sw.dataset.mtype === "video" ? "on-vid" : ""}`;
            });
          }
          toast(`🎬 Đã gửi quay trực tiếp Video cho Cảnh #${idx} trên Muse Video!`);
          await loadVoiceSlideProjects();
        } catch (e) {
          toast(e.message, true);
        } finally {
          b.disabled = false;
        }
      };
    });

    // 5b. Nút 🔗 Nối Cảnh trước (Lấy Frame cuối của Cảnh #(idx-1) làm tham chiếu mở đầu + Ảnh nhân vật mẫu)
    listEl.querySelectorAll(".vs-chain-slide").forEach((b) => {
      b.onclick = async () => {
        const idx = Number(b.dataset.idx);
        try {
          b.disabled = true;
          await saveSlideInputsHelper(idx);
          await reqJson(`/api/hhd/voice-slide/${encodeURIComponent(projId)}/generate-videos`, "POST", {
            slide_indices: [idx],
            chain_frames: true,
            use_i2v: false,
            force: true,
            auto_render: false,
          });
          const rowEl = listEl.querySelector(`.vs-slide-row[data-slide-idx="${idx}"]`);
          if (rowEl) {
            rowEl.classList.add("is-video-scene");
            rowEl.dataset.thumbSig = "";
            rowEl.querySelectorAll(".vs-toggle-mtype").forEach((sw) => {
              sw.className = `vs-toggle-mtype ${sw.dataset.mtype === "video" ? "on-vid" : ""}`;
            });
          }
          toast(
            `🔗 Đã gửi quay Cảnh #${idx} nối tiếp từ Frame cuối của Cảnh #${idx - 1} (giữ đồng bộ nhân vật & bối cảnh)!`
          );
          await loadVoiceSlideProjects();
        } catch (e) {
          toast(e.message, true);
        } finally {
          b.disabled = false;
        }
      };
    });

    // 6. Vẽ lại ảnh tĩnh đơn lẻ
    listEl.querySelectorAll(".vs-regen-slide").forEach((b) => {
      b.onclick = async () => {
        const idx = Number(b.dataset.idx);
        try {
          b.disabled = true;
          await saveSlideInputsHelper(idx);
          await reqJson(`/api/hhd/voice-slide/${encodeURIComponent(projId)}/generate-images`, "POST", {
            slide_indices: [idx],
            auto_render: false,
          });
          toast(`🎨 Đã gửi vẽ lại ảnh Cảnh #${idx} trên Muse Image!`);
          await loadVoiceSlideProjects();
        } catch (e) {
          toast(e.message, true);
        } finally {
          b.disabled = false;
        }
      };
    });

    // 7. Thay bằng Ảnh hoặc Video từ máy tính
    listEl.querySelectorAll(".vs-upload-slide").forEach((b) => {
      b.onclick = () => {
        pendingReplaceTarget = { vsId: projId, slideIdx: Number(b.dataset.idx) };
        const inp = $id("hhd-vs-replace-img-input");
        if (inp) inp.click();
      };
    });
  }

  const vsSelectedIds = new Set();

  function syncVsProjSelectionUi() {
    const validIds = new Set(vsProjects.map((x) => x.id));
    Array.from(vsSelectedIds).forEach((id) => {
      if (!validIds.has(id)) vsSelectedIds.delete(id);
    });
    const cnt = vsSelectedIds.size;
    const delBtn = $id("hhd-vs-proj-delete-selected");
    if (delBtn) {
      delBtn.classList.remove("hidden");
      delBtn.disabled = cnt === 0;
      delBtn.style.opacity = cnt === 0 ? "0.55" : "1";
      delBtn.textContent = `🗑 Xóa đã chọn (${cnt})`;
    }
    const selAllBtn = $id("hhd-vs-proj-select-all");
    if (selAllBtn) {
      const visibleChks = Array.from(document.querySelectorAll("#hhd-vs-project-tabs .vs-proj-sel-chk"));
      const allChecked = visibleChks.length > 0 && visibleChks.every((c) => c.checked);
      selAllBtn.textContent = allChecked ? "☐ Bỏ chọn hết" : "☑ Chọn tất cả";
    }
  }

  function buildVsProjCardInnerHtml(projItem, idxNum, isAct) {
    const runningStates = ["analyzing", "generating_images", "generating_videos", "rendering_video"];
    const isPausedQueue = ["generating_images", "generating_videos"].includes(projItem.status) && projItem.queue_running === false;
    const isRunning = runningStates.includes(projItem.status) && !isPausedQueue;
    const isDone = projItem.status === "done";
    const isFailed = projItem.status === "failed";
    const icon = isDone ? "✅" : isFailed ? "⚠️" : isPausedQueue ? "⏸" : isRunning ? "⏳" : "📝";
    const pPct = isDone ? 100 : Math.max(0, Math.min(99, Math.round(Number(computeVsPct(projItem) || 0))));
    const barColor = isDone ? "#10b981" : isFailed ? "#f43f5e" : isPausedQueue ? "#f59e0b" : isRunning ? "#38bdf8" : "#f59e0b";
    const stText = isDone
      ? "✅ Đã xuất MP4"
      : isFailed
      ? "⚠️ Dừng / Lỗi"
      : isPausedQueue
      ? `⏸ Tạm dừng (${pPct}%)`
      : isRunning
      ? `⏳ Đang chạy (${pPct}%)`
      : `📝 Chờ dựng (${projItem.done_slides || 0}/${projItem.total_slides || 0})`;
    const stColor = isDone ? "#34d399" : isFailed ? "#fda4af" : isPausedQueue ? "#fbbf24" : isRunning ? "#7dd3fc" : "#fcd34d";
    const pMode = String(projItem.production_mode || "slide").toLowerCase();
    const modeTxt = pMode === "full_video" ? "🎬 Full Video" : pMode === "hybrid" ? "⚡ Hybrid" : "🖼 Slide";
    const durMin = ((Number(projItem.voice_duration || 0)) / 60).toFixed(1);
    const openPath = projItem.final_video || projItem.project_dir || "";

    const isSel = vsSelectedIds.has(projItem.id);
    return `
      <div class="vs-proj-card-head">
        <div style="display:flex;align-items:center;min-width:0;flex:1;">
          <input type="checkbox" class="vs-proj-sel-chk" data-id="${esc(projItem.id)}" ${isSel ? "checked" : ""} style="width:14px;height:14px;margin-right:6px;cursor:pointer;flex-shrink:0;" title="Chọn để xóa hàng loạt">
          <div class="vs-proj-card-title" title="${esc(projItem.title || "")}">${icon} #${idxNum} · ${esc(projItem.title || "Dự án chưa đặt tên")}</div>
        </div>
        ${isAct ? `<span class="vs-proj-open-pill">● ĐANG MỞ</span>` : ""}
      </div>
      <div class="vs-proj-card-meta">
        <span>${modeTxt} · ${esc(projItem.ratio || "9:16")} · ${durMin}p</span>
        <span><b>${projItem.done_slides || 0}/${projItem.total_slides || 0}</b> cảnh</span>
      </div>
      <div class="vs-proj-mini-bar">
        <div class="vs-proj-mini-fill" style="width:${pPct}%;background:${barColor};"></div>
      </div>
      <div class="vs-proj-card-foot">
        <span class="vs-proj-status-tag" style="color:${stColor};">${stText}</span>
        <div class="vs-proj-card-actions">
          ${
            isPausedQueue
              ? `<button type="button" class="vs-proj-icon-btn vs-card-resume" data-id="${esc(projItem.id)}" style="border-color:#10b981;color:#6ee7b7;font-weight:800;" title="Kích hoạt chạy tiếp hàng đợi ngay">▶</button>`
              : ""
          }
          <button type="button" class="vs-proj-icon-btn vs-card-rename" data-id="${esc(projItem.id)}" title="Đổi tên dự án">✏️</button>
          ${
            openPath
              ? `<button type="button" class="vs-proj-icon-btn vs-card-folder" data-path="${esc(openPath)}" title="Mở thư mục dự án trên máy tính">📂</button>`
              : ""
          }
          <button type="button" class="vs-proj-icon-btn danger vs-card-del" data-id="${esc(projItem.id)}" title="Xóa dự án này">🗑</button>
        </div>
      </div>
    `;
  }

  function bindVsProjCardEvents(cardEl) {
    cardEl.onclick = (ev) => {
      if (ev.target.closest(".vs-proj-card-actions, .vs-proj-sel-chk")) return;
      activeVsId = cardEl.dataset.id;
      renderVoiceSlideWorkspace();
    };
    const selChk = cardEl.querySelector(".vs-proj-sel-chk");
    if (selChk) {
      selChk.onclick = (ev) => ev.stopPropagation();
      selChk.onchange = () => {
        if (selChk.checked) vsSelectedIds.add(selChk.dataset.id);
        else vsSelectedIds.delete(selChk.dataset.id);
        syncVsProjSelectionUi();
      };
    }
    const btnRes = cardEl.querySelector(".vs-card-resume");
    if (btnRes) {
      btnRes.onclick = async (ev) => {
        ev.stopPropagation();
        try {
          btnRes.disabled = true;
          activeVsId = btnRes.dataset.id;
          const r = await reqJson(`/api/hhd/voice-slide/${encodeURIComponent(btnRes.dataset.id)}/resume-queue`, "POST");
          toast(`▶ Đã kích hoạt chạy tiếp hàng đợi (${r.scope === "video" ? "Video" : "Ảnh"})!`);
          await loadVoiceSlideProjects();
        } catch (e) {
          toast(e.message, true);
          btnRes.disabled = false;
        }
      };
    }
    const btnRen = cardEl.querySelector(".vs-card-rename");
    if (btnRen) {
      btnRen.onclick = (ev) => {
        ev.stopPropagation();
        const target = vsProjects.find((x) => x.id === btnRen.dataset.id);
        promptRenameVsProject(target);
      };
    }
    const btnDir = cardEl.querySelector(".vs-card-folder");
    if (btnDir) {
      btnDir.onclick = (ev) => {
        ev.stopPropagation();
        reqJson("/api/open-path", "POST", { path: btnDir.dataset.path }).catch(() => {});
      };
    }
    const btnDel = cardEl.querySelector(".vs-card-del");
    if (btnDel) {
      btnDel.onclick = (ev) => {
        ev.stopPropagation();
        deleteVsProjectById(btnDel.dataset.id);
      };
    }
  }

  function renderVoiceSlideWorkspace() {
    const cntBadge = $id("hhd-vs-proj-count");
    const managerEl = $id("hhd-vs-project-manager");
    const quickSel = $id("hhd-vs-proj-quick-select");
    const summaryEl = $id("hhd-vs-proj-summary");
    const cleanFailedBtn = $id("hhd-vs-proj-clean-failed");
    const toggleGridBtn = $id("hhd-vs-proj-toggle-grid");
    const tabsEl = $id("hhd-vs-project-tabs");
    const ws = $id("hhd-vs-active-workspace");
    if (cntBadge) cntBadge.textContent = `${vsProjects.length} dự án`;
    if (!tabsEl || !ws) return;

    if (!vsProjects.length) {
      if (managerEl) managerEl.classList.add("hidden");
      tabsEl.innerHTML = "";
      tabsEl.dataset.tabIdsKey = "";
      ws.dataset.renderedProjId = "";
      ws.dataset.renderedSlideCount = "";
      ws.innerHTML = `
        <div class="hint" style="padding:36px 20px;text-align:center;line-height:1.75;">
          <strong style="color:#e2e8f0;font-size:14px;display:block;margin-bottom:6px;">🎙🎬 Chưa có dự án Voice → Video &amp; Slide nào</strong>
          1. Chọn 1 file Voice (<code>.mp3</code> / <code>.wav</code> / <code>.m4a</code>) ở cột bên trái.<br>
          2. Chọn <b>🖼 Ảnh Slide</b>, <b>⚡ Hybrid Pro</b> (Hook đầu + Cao trào quay Video) hoặc <b>🎬 Full Video Muse</b>.<br>
          3. Bấm <b>⚡ Chạy thẳng 1-Click</b> hoặc phân tích trước để chủ động bấm <b>🎥 Tạo Video I2V</b> trên bất kỳ cảnh nào bạn muốn!
        </div>
      `;
      return;
    }

    if (managerEl) managerEl.classList.remove("hidden");

    if (!activeVsId || !vsProjects.some((x) => x.id === activeVsId)) {
      activeVsId = vsProjects[0].id;
    }

    const runningStates = ["analyzing", "generating_images", "generating_videos", "rendering_video"];
    const pausedCnt = vsProjects.filter((x) => ["generating_images", "generating_videos"].includes(x.status) && x.queue_running === false).length;
    const runCnt = vsProjects.filter((x) => runningStates.includes(x.status) && x.queue_running !== false).length;
    const doneCnt = vsProjects.filter((x) => x.status === "done").length;
    const failedCnt = vsProjects.filter((x) => x.status === "failed").length;

    if (summaryEl) {
      const parts = [];
      if (runCnt > 0) parts.push(`⏳ ${runCnt} đang chạy`);
      if (pausedCnt > 0) parts.push(`⏸ ${pausedCnt} tạm dừng`);
      if (doneCnt > 0) parts.push(`✅ ${doneCnt} hoàn tất`);
      if (failedCnt > 0) parts.push(`⚠️ ${failedCnt} lỗi`);
      summaryEl.textContent = parts.length ? parts.join(" · ") : `${vsProjects.length} dự án sẵn sàng`;
    }

    if (cleanFailedBtn) {
      cleanFailedBtn.classList.toggle("hidden", failedCnt === 0);
      if (failedCnt > 0) cleanFailedBtn.textContent = `🧹 Xóa ${failedCnt} dự án lỗi`;
    }

    const toolbarEl = managerEl ? managerEl.querySelector(".hhd-vs-proj-toolbar") : null;
    if (toolbarEl) toolbarEl.classList.toggle("is-collapsed", vsProjGridCollapsed);
    tabsEl.classList.toggle("hidden", vsProjGridCollapsed);
    if (toggleGridBtn) {
      toggleGridBtn.textContent = vsProjGridCollapsed ? `▸ Mở thẻ (${vsProjects.length})` : "▾ Thu gọn thẻ";
    }

    if (quickSel && document.activeElement !== quickSel) {
      const selSig = vsProjects
        .map((x, idx) => `${x.id}:${x.title}:${x.status}:${x.done_slides || 0}/${x.total_slides || 0}:${idx}`)
        .join("|");
      if (quickSel.dataset.selSig !== selSig) {
        quickSel.dataset.selSig = selSig;
        quickSel.innerHTML = vsProjects
          .map((x, idx) => {
            const ic = x.status === "done" ? "✅" : x.status === "failed" ? "⚠️" : runningStates.includes(x.status) ? "⏳" : "📝";
            const pct = x.status === "done" ? 100 : Math.round(Number(computeVsPct(x) || 0));
            return `<option value="${esc(x.id)}">${ic} #${idx + 1} · ${esc((x.title || "").slice(0, 42))} — ${pct}% (${x.done_slides || 0}/${x.total_slides || 0} cảnh)</option>`;
          })
          .join("");
      }
      if (quickSel.value !== activeVsId) quickSel.value = activeVsId;
    }

    const qLower = (vsProjSearchQuery || "").trim().toLowerCase();
    const filteredProjects = vsProjects.filter((x) => {
      if (qLower && !String(x.title || "").toLowerCase().includes(qLower) && !String(x.voice_name || "").toLowerCase().includes(qLower)) {
        return false;
      }
      if (vsProjFilterMode === "running") return runningStates.includes(x.status);
      if (vsProjFilterMode === "done") return x.status === "done";
      if (vsProjFilterMode === "failed") return x.status === "failed";
      if (vsProjFilterMode === "ready") return !runningStates.includes(x.status) && x.status !== "done" && x.status !== "failed";
      return true;
    });

    const tabIdsKey = filteredProjects.map((x) => x.id).join(",") + `|len:${filteredProjects.length}`;
    if (tabsEl.dataset.tabIdsKey !== tabIdsKey) {
      tabsEl.dataset.tabIdsKey = tabIdsKey;
      if (!filteredProjects.length) {
        tabsEl.innerHTML = `<div class="hint" style="grid-column:1/-1;padding:10px;text-align:center;">Không có dự án nào khớp bộ lọc hiện tại.</div>`;
      } else {
        tabsEl.innerHTML = filteredProjects
          .map((projItem) => {
            const idxNum = vsProjects.findIndex((x) => x.id === projItem.id) + 1;
            const isAct = projItem.id === activeVsId;
            return `<div class="vs-proj-card ${isAct ? "is-active" : ""} ${projItem.status === "failed" ? "is-failed" : ""}" data-id="${esc(projItem.id)}" data-card-sig="">
              ${buildVsProjCardInnerHtml(projItem, idxNum, isAct)}
            </div>`;
          })
          .join("");
        tabsEl.querySelectorAll(".vs-proj-card").forEach((cardEl) => bindVsProjCardEvents(cardEl));
      }
    } else {
      tabsEl.querySelectorAll(".vs-proj-card").forEach((cardEl) => {
        const projItem = vsProjects.find((x) => x.id === cardEl.dataset.id);
        if (!projItem) return;
        const idxNum = vsProjects.findIndex((x) => x.id === projItem.id) + 1;
        const isAct = projItem.id === activeVsId;
        const pPct = projItem.status === "done" ? 100 : Math.round(Number(computeVsPct(projItem) || 0));
        const cardSig = [
          projItem.title || "",
          projItem.status || "",
          projItem.queue_running === false ? "paused" : "live",
          pPct,
          projItem.done_slides || 0,
          projItem.total_slides || 0,
          projItem.production_mode || "",
          projItem.final_video || "",
          isAct ? 1 : 0,
          vsSelectedIds.has(projItem.id) ? 1 : 0,
          idxNum,
        ].join("|");
        if (cardEl.dataset.cardSig !== cardSig) {
          cardEl.dataset.cardSig = cardSig;
          cardEl.className = `vs-proj-card ${isAct ? "is-active" : ""} ${projItem.status === "failed" ? "is-failed" : ""}`;
          cardEl.innerHTML = buildVsProjCardInnerHtml(projItem, idxNum, isAct);
          bindVsProjCardEvents(cardEl);
        }
      });
    }

    const p = vsProjects.find((x) => x.id === activeVsId) || vsProjects[0];
    const slides = p.slides || [];
    const curHeaderSig = buildVsHeaderSig(p);
    const sameProjectAndSlides =
      ws.dataset.renderedProjId === p.id &&
      ws.dataset.renderedSlideCount === String(slides.length) &&
      Boolean($id("hhd-vs-header-slot"));

    if (sameProjectAndSlides) {
      // CẬP NHẬT TẠI CHỖ (ZERO SCROLL JUMP & ZERO VIDEO RELOAD):
      // 1. Chỉ cập nhật Header khi trạng thái/tiến độ thực sự thay đổi
      // 2. Bảo toàn nguyên vẹn node DOM <video> đang sống bằng replaceWith() (TUYỆT ĐỐI không gán lại innerHTML làm quay vòng tải lại video!)
      const headerSlot = $id("hhd-vs-header-slot");
      const activeInHeader =
        document.activeElement && headerSlot.contains(document.activeElement) && ["SELECT", "INPUT"].includes(document.activeElement.tagName);

      if (!activeInHeader && headerSlot.dataset.headerSig !== curHeaderSig) {
        const liveVideoSlot = $id("hhd-vs-video-player-slot");
        const canKeepLiveVideo =
          liveVideoSlot &&
          liveVideoSlot.dataset.videoKey &&
          liveVideoSlot.dataset.videoKey === String(p.final_video || "") &&
          Boolean(liveVideoSlot.querySelector("video"));

        headerSlot.dataset.headerSig = curHeaderSig;
        headerSlot.innerHTML = buildVsHeaderCardHtml(p);

        const placeholderVideoSlot = $id("hhd-vs-video-player-slot");
        if (placeholderVideoSlot) {
          if (canKeepLiveVideo) {
            placeholderVideoSlot.replaceWith(liveVideoSlot);
          } else {
            syncVsVideoSlot(placeholderVideoSlot, p);
          }
        }
        bindVsHeaderEvents(headerSlot, p);
      }

      const slidesContainer = $id("hhd-vs-slides-scroll");
      if (slidesContainer && slides.length > 0) {
        slides.forEach((s) => {
          const rowEl = slidesContainer.querySelector(`.vs-slide-row[data-slide-idx="${s.index}"]`);
          if (!rowEl) return;
          const isVidScene = String(s.media_type || "image").toLowerCase() === "video";
          rowEl.classList.toggle("is-video-scene", isVidScene);
          const sig = buildSlideThumbSig(s, p.ratio, p.queue_running);
          if (rowEl.dataset.thumbSig !== sig) {
            rowEl.dataset.thumbSig = sig;
            const thumbSlot = rowEl.querySelector(".vs-slide-thumb-slot");
            if (thumbSlot) {
              thumbSlot.innerHTML = buildSlideThumbHtml(s, p.ratio, p.queue_running);
            }
            const chainTagSlot = rowEl.querySelector(".vs-slide-chain-tag-slot");
            if (chainTagSlot) {
              const cFrom = Number(s.chain_from_idx || 0);
              chainTagSlot.innerHTML =
                String(s.video_mode || "").toLowerCase() === "chain" && cFrom > 0
                  ? `<span class="hhd-chain-pill" title="Lấy Frame cuối của Cảnh #${cFrom} làm tham chiếu mở đầu + Ảnh nhân vật đồng bộ">🔗 Nối Frame Cảnh #${cFrom}</span>`
                  : "";
            }
          }
        });
      }
      syncVsSlidesBulkBar(p.id, slides);
      return;
    }

    // Dựng khung lần đầu khi mới mở hoặc khi chuyển sang dự án khác
    ws.dataset.renderedProjId = p.id;
    ws.dataset.renderedSlideCount = String(slides.length);
    if (vsSelectedSlideProjId !== p.id) {
      vsSelectedSlideProjId = p.id;
      vsSelectedSlideIndices.clear();
      vsLastClickedSlideIdx = null;
    }
    const projCharsForSlides = bankChars.filter((c) => (p.selected_char_ids || []).includes(c.id));

    ws.innerHTML = `
      <div id="hhd-vs-header-slot" data-header-sig="${esc(curHeaderSig)}">
        ${buildVsHeaderCardHtml(p)}
      </div>
      ${
        slides.length > 0
          ? `<div id="hhd-vs-slides-bulk-bar" style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;padding:7px 10px;margin-bottom:8px;border-radius:9px;background:rgba(15,23,42,0.88);border:1px solid rgba(148,163,184,0.22);">
               <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                 <button type="button" class="btn secondary" id="hhd-vs-slides-sel-all" style="padding:4px 9px;font-size:11.5px;">☑ Chọn tất cả (${slides.length} cảnh)</button>
                 <button type="button" class="btn secondary" id="hhd-vs-slides-sel-hasmedia" style="padding:4px 9px;font-size:11.5px;border-color:rgba(56,189,248,0.45);color:#7dd3fc;">🖼 Chọn cảnh đã có ảnh/video</button>
                 <button type="button" class="btn secondary" id="hhd-vs-slides-chain-selected" disabled style="padding:4px 10px;font-size:11.5px;border-color:#10b981;color:#6ee7b7;" title="Quay các phân cảnh đang tích chọn theo dạng 🔗 Nối Chuỗi (lấy Frame cuối cảnh trước làm tham chiếu cho cảnh tiếp theo)">🔗 Quay Nối Chuỗi Đã Chọn (0)</button>
                 <span style="font-size:11px;color:#94a3b8;">(Giữ <b>Shift + Click</b> chọn dải cảnh)</span>
               </div>
               <button type="button" class="btn secondary" id="hhd-vs-slides-clear-media" disabled style="padding:4px 11px;font-size:11.5px;border-color:rgba(244,63,94,0.5);color:#fda4af;">🗑 Xóa tất cả ảnh đã chọn (0)</button>
             </div>
             <div id="hhd-vs-slides-scroll" style="max-height:610px;overflow-y:auto;display:flex;flex-direction:column;gap:8px;padding-right:4px;overscroll-behavior:contain;">
              ${slides
                .map((s) => {
                  const sig = buildSlideThumbSig(s, p.ratio, p.queue_running);
                  const isVid = String(s.media_type || "image").toLowerCase() === "video";
                  const hasImg = Boolean(s.image_path);
                  const isSlideChk = vsSelectedSlideIndices.has(Number(s.index));
                  const chainFrom = Number(s.chain_from_idx || 0);
                  const isChainScene = String(s.video_mode || "").toLowerCase() === "chain" && chainFrom > 0;
                  return `
                  <div class="vs-slide-row ${isVid ? "is-video-scene" : ""}" data-slide-idx="${s.index}" data-thumb-sig="${esc(sig)}"
                    style="display:grid;grid-template-columns:126px 1fr;gap:12px;padding:10px;border-radius:10px;background:rgba(15,23,42,0.78);border:1px solid rgba(56,189,248,0.18);align-items:start;">
                    <div style="text-align:center;">
                      <label style="display:inline-flex;align-items:center;justify-content:center;gap:5px;font-size:11.5px;font-weight:800;color:${isVid ? "#f472b6" : "#38bdf8"};margin-bottom:4px;cursor:pointer;" title="Tích chọn cảnh này (Giữ Shift + Click để chọn nhiều cảnh liên tiếp)">
                        <input type="checkbox" class="vs-slide-chk" data-idx="${s.index}" ${isSlideChk ? "checked" : ""} style="width:14px;height:14px;margin:0;cursor:pointer;">
                        <span>Cảnh #${s.index} · ${s.duration}s</span>
                      </label>
                      <div class="vs-slide-thumb-slot">
                        ${buildSlideThumbHtml(s, p.ratio, p.queue_running)}
                      </div>
                      <div style="font-size:10.5px;color:#64748b;margin-top:4px;">${fmtMmSs(s.start)} → ${fmtMmSs(s.end)}</div>
                    </div>

                    <div style="display:flex;flex-direction:column;gap:6px;min-width:0;">
                      <div style="display:flex;justify-content:space-between;align-items:center;gap:6px;flex-wrap:wrap;">
                        <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;">
                          <span style="font-size:11px;color:#cbd5e1;font-weight:700;">Lời thoại (${fmtMmSs(s.start)} - ${fmtMmSs(s.end)}):</span>
                          ${buildKeyReasonBadgeHtml(s)}
                          <span class="vs-slide-chain-tag-slot">${
                            isChainScene
                              ? `<span class="hhd-chain-pill" title="Lấy Frame cuối của Cảnh #${chainFrom} làm tham chiếu mở đầu + Ảnh nhân vật đồng bộ">🔗 Nối Frame Cảnh #${chainFrom}</span>`
                              : ""
                          }</span>
                        </div>
                        <div class="vs-media-switch" title="Chọn dùng Ảnh Slide hay Video chuyển động thật cho câu thoại này">
                          <button type="button" class="vs-toggle-mtype ${!isVid ? "on-img" : ""}" data-idx="${s.index}" data-mtype="image">🖼 Ảnh</button>
                          <button type="button" class="vs-toggle-mtype ${isVid ? "on-vid" : ""}" data-idx="${s.index}" data-mtype="video">🎬 Video</button>
                        </div>
                      </div>
                      <input type="text" class="vs-sub-inp" data-idx="${s.index}" value="${esc(s.subtitle)}" placeholder="(Để trống nếu không hiện phụ đề câu này)" style="font-size:12px;padding:5px 8px;">

                      <label style="font-size:11px;color:#94a3b8;margin:0;">Prompt Bối cảnh / Hình ảnh (Tiếng Anh):
                        <textarea class="vs-prompt-inp" data-idx="${s.index}" rows="2" style="font-size:11.5px;padding:5px 8px;margin-top:2px;">${esc(s.prompt)}</textarea>
                      </label>

                      <details class="vs-motion-details" ${isVid ? "open" : ""} style="background:rgba(9,13,22,0.55);border:1px dashed rgba(236,72,153,0.3);border-radius:7px;padding:5px 8px;">
                        <summary style="cursor:pointer;font-size:11px;color:#f9a8d4;font-weight:700;">🎥 Lệnh chuyển động quay Video Muse (Motion Prompt · ${s.video_clip_dur || 10}s)</summary>
                        <textarea class="vs-vprompt-inp" data-idx="${s.index}" rows="2" placeholder="Mô tả chuyển động camera & diễn xuất theo mốc giây..." style="font-size:11px;padding:5px 8px;margin-top:4px;width:100%;">${esc(s.video_prompt || "")}</textarea>
                      </details>

                      ${buildSlideCharChipsHtml(s, projCharsForSlides)}

                      <div style="display:flex;gap:5px;flex-wrap:wrap;justify-content:flex-end;margin-top:2px;">
                        <button type="button" class="btn secondary vs-save-slide" data-idx="${s.index}" style="padding:4px 8px;font-size:11px;">💾 Lưu</button>
                        ${
                          Number(s.index) > 1
                            ? `<button type="button" class="btn secondary vs-chain-slide" data-idx="${s.index}"
                                style="padding:4px 9px;font-size:11px;background:rgba(6,78,59,0.38);border-color:#10b981;color:#6ee7b7;font-weight:700;"
                                title="Tự trích xuất Frame cuối của Cảnh #${Number(s.index) - 1} làm tham chiếu mở đầu (kèm Ảnh nhân vật mẫu) để quay Cảnh #${s.index} liền mạch bối cảnh & nhân vật!">
                                🔗 Nối Cảnh #${Number(s.index) - 1}
                               </button>`
                            : ""
                        }
                        <button type="button" class="btn primary vs-i2v-slide" data-idx="${s.index}"
                          style="padding:4px 9px;font-size:11px;background:linear-gradient(135deg,#db2777,#7c3aed);color:#fff;font-weight:700;"
                          title="${hasImg ? "Lấy chính bức ảnh của cảnh này làm First-Frame quay thành Video chuyển động thật!" : "Tự vẽ ảnh khóa mặt trước rồi tự động quay tiếp thành Video I2V!"}">
                          🎥 ${hasImg ? "Tạo Video từ ảnh này (I2V)" : "Vẽ Ảnh → Quay I2V"}
                        </button>
                        <button type="button" class="btn secondary vs-t2v-slide" data-idx="${s.index}" style="padding:4px 8px;font-size:11px;border-color:#ec4899;color:#f9a8d4;" title="Quay thẳng Video trên Muse không cần qua bước vẽ ảnh">🎬 Quay T2V</button>
                        <button type="button" class="btn secondary vs-regen-slide" data-idx="${s.index}" style="padding:4px 8px;font-size:11px;border-color:#38bdf8;color:#38bdf8;">🔄 Vẽ ảnh</button>
                        <button type="button" class="btn secondary vs-upload-slide" data-idx="${s.index}" style="padding:4px 8px;font-size:11px;border-color:#fbbf24;color:#fbbf24;" title="Chọn file Ảnh (.png/.jpg) hoặc Video (.mp4/.mov) có sẵn từ máy tính">📁 Thay Ảnh/Video</button>
                      </div>
                    </div>
                  </div>`;
                })
                .join("")}
             </div>`
          : ""
      }
    `;

    const headerSlot = $id("hhd-vs-header-slot");
    syncVsVideoSlot($id("hhd-vs-video-player-slot"), p);
    bindVsHeaderEvents(headerSlot, p);

    const slidesContainer = $id("hhd-vs-slides-scroll");
    if (slidesContainer) {
      bindVsSlideListEvents(slidesContainer, p.id);
      syncVsSlidesBulkBar(p.id, slides);
    }
  }

  async function startNewVoiceSlideProject(autoRun) {
    if (!selectedVoiceFile || !selectedVoiceFile.path) {
      return toast("Vui lòng chọn file Voice (.mp3 / .wav / .m4a) trước!", true);
    }
    const btnAuto = $id("hhd-vs-btn-autorun");
    const btnAnalyze = $id("hhd-vs-btn-analyze-only");
    const selectedCharIds = Array.from(vsSelectedCharIds);
    const prodMode = $id("hhd-vs-prod-mode")?.value || "hybrid";

    try {
      if (btnAuto) btnAuto.disabled = true;
      if (btnAnalyze) btnAnalyze.disabled = true;
      const res = await reqJson("/api/hhd/voice-slide/create", "POST", {
        title: ($id("hhd-vs-title")?.value || "").trim(),
        voice_path: selectedVoiceFile.path,
        bgm_path: selectedBgmFile ? selectedBgmFile.path : "",
        bgm_volume: parseFloat($id("hhd-vs-bgm-vol")?.value || "12") / 100.0,
        production_mode: prodMode,
        video_workflow: $id("hhd-vs-video-workflow")?.value || "direct_t2v",
        video_clip_dur: parseInt($id("hhd-vs-video-clip-dur")?.value || "10", 10),
        hybrid_hook_sec: parseFloat($id("hhd-vs-hybrid-hook-sec")?.value || "30"),
        sec_per_slide: parseFloat($id("hhd-vs-sec-per-slide")?.value ?? "0"),
        gen_mode: $id("hhd-vs-gen-mode")?.value || "grid_2x2",
        ratio: $id("hhd-vs-ratio")?.value || "9:16",
        template_id: $id("hhd-vs-style")?.value || "",
        selected_char_ids: selectedCharIds,
        story_hint: ($id("hhd-vs-hint")?.value || "").trim(),
        script_text: ($id("hhd-vs-script")?.value || "").trim(),
        motion_mode: $id("hhd-vs-motion")?.value || "ken_burns",
        transition_mode: $id("hhd-vs-transition")?.value || "fade",
        burn_subtitles: Boolean($id("hhd-vs-burn-subs")?.checked),
        subtitle_style: vsDraftSubStyle,
        auto_run: autoRun,
        auto_render_on_images_done: autoRun,
      });
      activeVsId = res.project.id;
      // Làm sạch hoàn toàn khung khởi tạo bên Cột 01 để lần mở dự án mới tiếp theo không còn dính bất kỳ dữ liệu dự án cũ nào!
      resetNewVsProjectDraft({ keepVoice: false });
      const modeName =
        prodMode === "full_video" ? "Full Video Muse" : prodMode === "hybrid" ? "Hybrid Pro (Video + Slide)" : "Ảnh Slide Turbo";
      toast(
        autoRun
          ? `🚀 Đã kích hoạt 1-Click [${modeName}]: AI đang nghe Voice → Tạo Media → Xuất MP4!`
          : `🧠 Đang phân tích Voice theo chế độ [${modeName}] để bạn duyệt bảng phân cảnh!`
      );
      await loadVoiceSlideProjects(false);
    } catch (e) {
      toast(e.message, true);
    } finally {
      if (btnAuto) btnAuto.disabled = false;
      if (btnAnalyze) btnAnalyze.disabled = false;
    }
  }

  function bindVoiceSlideEvents() {
    const titleInpEl = $id("hhd-vs-title");
    if (titleInpEl) {
      titleInpEl.dataset.autoFilled = "1";
      titleInpEl.addEventListener("input", () => {
        titleInpEl.dataset.autoFilled = titleInpEl.value.trim() ? "0" : "1";
      });
    }

    const newProjBtn = $id("hhd-vs-new-proj-btn");
    if (newProjBtn) newProjBtn.onclick = focusNewVsProjectComposer;

    const quickSelEl = $id("hhd-vs-proj-quick-select");
    if (quickSelEl) {
      quickSelEl.onchange = () => {
        if (quickSelEl.value) {
          activeVsId = quickSelEl.value;
          renderVoiceSlideWorkspace();
        }
      };
    }

    const searchProjInp = $id("hhd-vs-proj-search");
    if (searchProjInp) {
      searchProjInp.oninput = () => {
        vsProjSearchQuery = searchProjInp.value || "";
        renderVoiceSlideWorkspace();
      };
    }

    const filterProjSel = $id("hhd-vs-proj-filter");
    if (filterProjSel) {
      filterProjSel.onchange = () => {
        vsProjFilterMode = filterProjSel.value || "all";
        renderVoiceSlideWorkspace();
      };
    }

    const cleanFailedBtn = $id("hhd-vs-proj-clean-failed");
    if (cleanFailedBtn) {
      cleanFailedBtn.onclick = async () => {
        const failedCnt = vsProjects.filter((x) => x.status === "failed").length;
        if (!failedCnt) return;
        if (!confirm(`Xóa toàn bộ ${failedCnt} dự án đang bị lỗi khỏi danh sách Quản lý dự án?`)) return;
        try {
          cleanFailedBtn.disabled = true;
          const r = await reqJson("/api/hhd/voice-slide/bulk-delete", "POST", { mode: "failed", delete_files: false });
          vsProjects = r.projects || [];
          if (!vsProjects.some((x) => x.id === activeVsId)) activeVsId = vsProjects[0]?.id || "";
          renderVoiceSlideWorkspace();
          toast(`🧹 Đã dọn sạch ${r.deleted || failedCnt} dự án lỗi!`);
        } catch (e) {
          toast(e.message, true);
        } finally {
          cleanFailedBtn.disabled = false;
        }
      };
    }

    const selAllProjBtn = $id("hhd-vs-proj-select-all");
    if (selAllProjBtn) {
      selAllProjBtn.onclick = () => {
        const chks = Array.from(document.querySelectorAll("#hhd-vs-project-tabs .vs-proj-sel-chk"));
        const allChecked = chks.length > 0 && chks.every((c) => c.checked);
        chks.forEach((c) => {
          c.checked = !allChecked;
          if (!allChecked) vsSelectedIds.add(c.dataset.id);
          else vsSelectedIds.delete(c.dataset.id);
        });
        syncVsProjSelectionUi();
      };
    }

    const delSelProjBtn = $id("hhd-vs-proj-delete-selected");
    if (delSelProjBtn) {
      delSelProjBtn.onclick = async () => {
        const ids = Array.from(vsSelectedIds);
        if (!ids.length) return;
        if (!confirm(`Xóa ${ids.length} dự án đã chọn khỏi danh sách Quản lý dự án?`)) return;
        try {
          delSelProjBtn.disabled = true;
          const r = await reqJson("/api/hhd/voice-slide/bulk-delete", "POST", { mode: "ids", ids, delete_files: false });
          vsSelectedIds.clear();
          vsProjects = r.projects || [];
          if (!vsProjects.some((x) => x.id === activeVsId)) activeVsId = vsProjects[0]?.id || "";
          renderVoiceSlideWorkspace();
          syncVsProjSelectionUi();
          toast(`🗑 Đã xóa ${r.deleted || ids.length} dự án khỏi danh sách!`);
        } catch (e) {
          toast(e.message, true);
        } finally {
          delSelProjBtn.disabled = false;
        }
      };
    }

    const toggleGridBtn = $id("hhd-vs-proj-toggle-grid");
    if (toggleGridBtn) {
      toggleGridBtn.onclick = () => {
        vsProjGridCollapsed = !vsProjGridCollapsed;
        renderVoiceSlideWorkspace();
      };
    }

    document.querySelectorAll("#hhd-vs-prod-mode-cards .vs-mode-card").forEach((cardBtn) => {
      cardBtn.onclick = () => {
        const inp = $id("hhd-vs-prod-mode");
        if (inp) inp.value = cardBtn.dataset.pmode || "hybrid";
        updateVoiceSlideEstimate();
      };
    });

    document.querySelectorAll("#hhd-vs-wf-cards .hhd-wf-card").forEach((wfBtn) => {
      wfBtn.onclick = () => {
        const sel = $id("hhd-vs-video-workflow");
        if (sel) sel.value = wfBtn.dataset.wf || "direct_t2v";
        updateVoiceSlideEstimate();
      };
    });

    const vRunModeSel = $id("video-run-mode");
    const syncMainVideoModeCards = () => {
      const curMode = vRunModeSel?.value || "normal";
      document.querySelectorAll("#hhd-video-mode-cards .hhd-wf-card").forEach((b) => {
        b.classList.toggle("active", b.dataset.vmode === curMode);
      });
      const hintBox = $id("video-chain-hint");
      if (hintBox) hintBox.style.display = curMode === "chain" ? "block" : "none";
    };
    document.querySelectorAll("#hhd-video-mode-cards .hhd-wf-card").forEach((b) => {
      b.onclick = () => {
        if (vRunModeSel) {
          vRunModeSel.value = b.dataset.vmode || "normal";
          vRunModeSel.dispatchEvent(new Event("change", { bubbles: true }));
        }
        syncMainVideoModeCards();
      };
    });
    if (vRunModeSel) {
      vRunModeSel.addEventListener("change", syncMainVideoModeCards);
      syncMainVideoModeCards();
    }

    ["hhd-vs-video-workflow", "hhd-vs-video-clip-dur", "hhd-vs-hybrid-hook-sec"].forEach((idStr) => {
      const el = $id(idStr);
      if (el) el.onchange = updateVoiceSlideEstimate;
    });
    syncVsProdModeUi();

    const btnPickVoice = $id("hhd-vs-pick-voice");
    if (btnPickVoice) {
      btnPickVoice.onclick = async () => {
        try {
          const res = await reqJson("/api/hhd/postprod/pick-files", "POST", { kind: "audio", multiple: false });
          if (res.files && res.files[0]) {
            prepareDraftOnPickingNewVoice(res.files[0].path);
            selectedVoiceFile = res.files[0];
            const tInp = $id("hhd-vs-title");
            if (tInp && (!tInp.value.trim() || tInp.dataset.autoFilled === "1")) {
              tInp.value = selectedVoiceFile.name.replace(/\.[^.]+$/, "");
              tInp.dataset.autoFilled = "1";
            }
            updateVoiceSlideEstimate();
          }
        } catch (e) {
          toast(e.message, true);
        }
      };
    }

    const upVoice = $id("hhd-vs-upload-voice");
    if (upVoice) {
      upVoice.onchange = async () => {
        if (!upVoice.files || !upVoice.files[0]) return;
        try {
          const origName = upVoice.files[0].name || "";
          const fd = new FormData();
          fd.append("file", upVoice.files[0]);
          const r = await fetch("/api/hhd/voice-slide/upload-media", { method: "POST", body: fd });
          const d = await r.json();
          if (!r.ok || !d.ok) throw new Error(d.detail || "Lỗi tải file Voice");
          prepareDraftOnPickingNewVoice(d.file?.path);
          selectedVoiceFile = d.file;
          const tInp = $id("hhd-vs-title");
          if (tInp && (!tInp.value.trim() || tInp.dataset.autoFilled === "1")) {
            const cleanBase = (origName || selectedVoiceFile.name || "").replace(/\.[^.]+$/, "");
            if (cleanBase) {
              tInp.value = cleanBase;
              tInp.dataset.autoFilled = "1";
            }
          }
          updateVoiceSlideEstimate();
        } catch (e) {
          toast(e.message, true);
        } finally {
          upVoice.value = "";
        }
      };
    }

    const secSel = $id("hhd-vs-sec-per-slide");
    if (secSel) secSel.onchange = updateVoiceSlideEstimate;

    const genModeSel = $id("hhd-vs-gen-mode");
    if (genModeSel) genModeSel.onchange = updateVoiceSlideEstimate;

    const btnPickBgm = $id("hhd-vs-pick-bgm");
    const btnClearBgm = $id("hhd-vs-clear-bgm");
    if (btnPickBgm) {
      btnPickBgm.onclick = async () => {
        try {
          const res = await reqJson("/api/hhd/postprod/pick-files", "POST", { kind: "audio", multiple: false });
          if (res.files && res.files[0]) {
            selectedBgmFile = res.files[0];
            if ($id("hhd-vs-bgm-label")) $id("hhd-vs-bgm-label").textContent = `🎶 ${selectedBgmFile.name}`;
            if (btnClearBgm) btnClearBgm.classList.remove("hidden");
          }
        } catch (e) {
          toast(e.message, true);
        }
      };
    }
    if (btnClearBgm) {
      btnClearBgm.onclick = () => {
        selectedBgmFile = null;
        if ($id("hhd-vs-bgm-label")) $id("hhd-vs-bgm-label").textContent = "Không dùng nhạc nền";
        btnClearBgm.classList.add("hidden");
      };
    }

    const bgmRange = $id("hhd-vs-bgm-vol");
    if (bgmRange) {
      bgmRange.oninput = () => {
        if ($id("hhd-vs-bgm-vol-val")) $id("hhd-vs-bgm-vol-val").textContent = `${bgmRange.value}%`;
      };
    }

    const repInp = $id("hhd-vs-replace-img-input");
    if (repInp) {
      repInp.onchange = async () => {
        if (!repInp.files || !repInp.files[0] || !pendingReplaceTarget) return;
        const { vsId, slideIdx } = pendingReplaceTarget;
        try {
          const fd = new FormData();
          fd.append("file", repInp.files[0]);
          const r = await fetch(
            `/api/hhd/voice-slide/${encodeURIComponent(vsId)}/slides/${slideIdx}/upload-image`,
            { method: "POST", body: fd }
          );
          const d = await r.json();
          if (!r.ok || !d.ok) throw new Error(d.detail || "Lỗi thay media");
          toast(
            d.kind === "video"
              ? `🎬 Đã gắn Video mới từ máy tính cho Cảnh #${slideIdx}! Bấm "Xuất Lại MP4" để cập nhật phim.`
              : `✅ Đã thay Ảnh mới cho Cảnh #${slideIdx}! Bấm "Xuất Lại MP4" hoặc "🎥 Tạo Video I2V" từ ảnh này!`
          );
          await loadVoiceSlideProjects(false);
        } catch (e) {
          toast(e.message, true);
        } finally {
          repInp.value = "";
          pendingReplaceTarget = null;
        }
      };
    }

    const btnToggleSavedChars = $id("hhd-vs-toggle-saved-chars");
    if (btnToggleSavedChars) {
      btnToggleSavedChars.onclick = () => {
        vsShowSavedBank = !vsShowSavedBank;
        renderVsCharBankPickers(true);
      };
    }

    const btnCharSelAll = $id("hhd-vs-char-sel-all");
    if (btnCharSelAll) {
      btnCharSelAll.onclick = () => {
        const vis = getVisibleVsDraftChars();
        const allVisSelected = vis.length > 0 && vis.every((c) => vsSelectedCharIds.has(c.id));
        if (allVisSelected) {
          vis.forEach((c) => vsSelectedCharIds.delete(c.id));
        } else {
          vis.forEach((c) => vsSelectedCharIds.add(c.id));
        }
        renderVsCharBankPickers(true);
      };
    }

    const btnCharDelSel = $id("hhd-vs-char-del-selected");
    if (btnCharDelSel) {
      btnCharDelSel.onclick = async () => {
        const ids = Array.from(vsSelectedCharIds);
        if (!ids.length) return;
        if (!confirm(`Xóa vĩnh viễn ${ids.length} ảnh nhân vật đang chọn khỏi danh sách tham chiếu?`)) return;
        try {
          btnCharDelSel.disabled = true;
          const r = await reqJson("/api/hhd/voice-slide/cast/delete-selected", "POST", { ids });
          bankChars = r.characters || [];
          vsSelectedCharIds.clear();
          renderAmBankPickers();
          renderVsCharBankPickers(true);
          toast(`🗑 Đã xóa ${r.deleted || ids.length} ảnh nhân vật đã chọn!`);
        } catch (e) {
          toast(e.message, true);
          updateVsCharSelBadge();
        }
      };
    }

    const btnPickCharImgs = $id("hhd-vs-pick-char-imgs");
    if (btnPickCharImgs) {
      btnPickCharImgs.onclick = async () => {
        try {
          const res = await reqJson("/api/hhd/postprod/pick-files", "POST", { kind: "image", multiple: true });
          if (res.files && res.files.length) {
            const imp = await reqJson("/api/hhd/voice-slide/cast/import-paths", "POST", {
              files: res.files,
              draft_session_id: vsDraftSessionId,
            });
            bankChars = imp.characters || [];
            (imp.added_ids || []).forEach((id) => vsSelectedCharIds.add(id));
            renderAmBankPickers();
            renderVsCharBankPickers(true);
            toast(`✅ Đã thêm & chọn ${imp.added_ids?.length || res.files.length} ảnh nhân vật cho dự án mới!`);
          }
        } catch (e) {
          toast(e.message, true);
        }
      };
    }

    const upCharImgs = $id("hhd-vs-upload-char-imgs");
    if (upCharImgs) {
      upCharImgs.onchange = async () => {
        if (!upCharImgs.files || !upCharImgs.files.length) return;
        try {
          const fd = new FormData();
          Array.from(upCharImgs.files).forEach((f) => fd.append("files", f));
          const r = await fetch(`/api/hhd/voice-slide/cast/upload?draft_session_id=${encodeURIComponent(vsDraftSessionId)}`, {
            method: "POST",
            body: fd,
          });
          const d = await r.json();
          if (!r.ok || !d.ok) throw new Error(d.detail || "Lỗi tải ảnh nhân vật");
          bankChars = d.characters || [];
          (d.added_ids || []).forEach((id) => vsSelectedCharIds.add(id));
          renderAmBankPickers();
          renderVsCharBankPickers(true);
          toast(`✅ Đã tải lên & chọn ${d.added_ids?.length || 1} ảnh nhân vật cho dự án mới!`);
        } catch (e) {
          toast(e.message, true);
        } finally {
          upCharImgs.value = "";
        }
      };
    }

    const repCharInp = $id("hhd-vs-replace-char-img-input");
    if (repCharInp) {
      repCharInp.onchange = async () => {
        if (!repCharInp.files || !repCharInp.files[0] || !pendingReplaceCharId) return;
        const cid = pendingReplaceCharId;
        try {
          const fd = new FormData();
          fd.append("file", repCharInp.files[0]);
          const r = await fetch(`/api/hhd/voice-slide/cast/${encodeURIComponent(cid)}/replace-image`, {
            method: "POST",
            body: fd,
          });
          const d = await r.json();
          if (!r.ok || !d.ok) throw new Error(d.detail || "Lỗi đổi ảnh nhân vật");
          bankChars = d.characters || [];
          vsSelectedCharIds.add(cid);
          renderAmBankPickers();
          renderVsCharBankPickers(true);
          toast("✅ Đã cập nhật ảnh tham chiếu mới cho nhân vật!");
        } catch (e) {
          toast(e.message, true);
        } finally {
          repCharInp.value = "";
          pendingReplaceCharId = "";
        }
      };
    }

    const btnAutocast = $id("hhd-vs-btn-autocast");
    if (btnAutocast) {
      btnAutocast.onclick = async () => {
        try {
          btnAutocast.disabled = true;
          const reqCount = parseInt($id("hhd-vs-autocast-count")?.value ?? "0", 10);
          // Làm sạch các nhân vật nháp trước đó của cùng phiên (nếu bấm phân tích lại) để không bị cộng dồn nhân vật thừa
          if (vsDraftHadAutocast) vsDraftSessionId = makeNewVsDraftSessionId();
          vsSelectedCharIds.clear();
          const res = await reqJson("/api/hhd/voice-slide/cast/auto-from-voice", "POST", {
            voice_path: selectedVoiceFile ? selectedVoiceFile.path : "",
            title: ($id("hhd-vs-title")?.value || "").trim(),
            story_hint: ($id("hhd-vs-hint")?.value || "").trim(),
            script_text: ($id("hhd-vs-script")?.value || "").trim(),
            template_id: $id("hhd-vs-style")?.value || "",
            ratio: $id("hhd-vs-ratio")?.value || "9:16",
            max_chars: Number.isNaN(reqCount) ? 0 : reqCount,
            draft_session_id: vsDraftSessionId,
          });
          vsDraftHadAutocast = true;
          activeAutocastJobId = res.job?.id || "";
          toast(
            reqCount <= 0
              ? "🤖 AI đang nghe phân tích toàn bộ Voice để tự quyết định số nhân vật phù hợp nhất & vẽ chân dung mẫu!"
              : `✨ AI đang nghe Voice trích xuất ${reqCount} nhân vật chính & vẽ chân dung mẫu!`
          );
          await pollVsCastStatus();
        } catch (e) {
          toast(e.message, true);
        } finally {
          btnAutocast.disabled = false;
        }
      };
    }

    const btnAuto = $id("hhd-vs-btn-autorun");
    if (btnAuto) btnAuto.onclick = () => startNewVoiceSlideProject(true);

    const btnAnalyze = $id("hhd-vs-btn-analyze-only");
    if (btnAnalyze) btnAnalyze.onclick = () => startNewVoiceSlideProject(false);

    // Sự kiện Xưởng Phụ Đề Động & Đóng Dấu Kênh Pro
    const quickSubSel = $id("hhd-vs-quick-sub-preset");
    if (quickSubSel) {
      quickSubSel.onchange = () => {
        const pv = quickSubSel.value;
        if (VS_SUB_PRESETS[pv]) {
          const { label, ...presetFields } = VS_SUB_PRESETS[pv];
          vsDraftSubStyle = { ...vsDraftSubStyle, preset: pv, ...presetFields };
          syncLeftSubSummaryUi();
          toast(`🎨 Đã chọn mẫu phụ đề: ${label}`);
        } else {
          openSubtitleStudioModal("");
        }
      };
    }

    const btnOpenSubStudio = $id("hhd-vs-open-sub-studio");
    if (btnOpenSubStudio) {
      btnOpenSubStudio.onclick = () => openSubtitleStudioModal("");
    }

    document.querySelectorAll("#hhd-sub-preset-cards .vs-sub-preset-card").forEach((card) => {
      card.onclick = () => {
        const pv = card.dataset.preset;
        const pObj = VS_SUB_PRESETS[pv];
        if (!pObj) return;
        const current = collectSubStyleFromModal(pv);
        const { label, ...presetFields } = pObj;
        populateSubModalFromStyle({ ...current, preset: pv, ...presetFields });
      };
    });

    [
      "hhd-sub-font-family",
      "hhd-sub-font-scale",
      "hhd-sub-position",
      "hhd-sub-anim-mode",
      "hhd-sub-outline-width",
      "hhd-sub-primary-color",
      "hhd-sub-highlight-color",
      "hhd-sub-outline-color",
      "hhd-sub-bg-box",
      "hhd-sub-bg-opacity",
      "hhd-sub-smart-chunking",
      "hhd-sub-auto-keyword",
      "hhd-sub-tiktok-safe",
      "hhd-sub-speaker-colors",
      "hhd-sub-intro-hook",
      "hhd-sub-intro-text",
      "hhd-sub-watermark-text",
      "hhd-sub-watermark-pos",
      "hhd-sub-outro-cta",
      "hhd-sub-outro-text",
    ].forEach((cid) => {
      const el = $id(cid);
      if (!el) return;
      const handler = () => {
        if (
          [
            "hhd-sub-primary-color",
            "hhd-sub-highlight-color",
            "hhd-sub-outline-color",
            "hhd-sub-font-family",
            "hhd-sub-anim-mode",
            "hhd-sub-bg-box",
          ].includes(cid)
        ) {
          const modalEl = $id("hhd-vs-subtitle-dialog");
          if (modalEl) modalEl.dataset.activePreset = "custom";
          document.querySelectorAll("#hhd-sub-preset-cards .vs-sub-preset-card").forEach((b) => b.classList.remove("active"));
        }
        renderSubLivePreview();
      };
      el.addEventListener("input", handler);
      el.addEventListener("change", handler);
    });

    const btnPrev916 = $id("hhd-sub-prev-916");
    const btnPrev169 = $id("hhd-sub-prev-169");
    if (btnPrev916) {
      btnPrev916.onclick = () => {
        subPreviewRatio = "9:16";
        renderSubLivePreview();
      };
    }
    if (btnPrev169) {
      btnPrev169.onclick = () => {
        subPreviewRatio = "16:9";
        renderSubLivePreview();
      };
    }

    const btnSubClose = $id("hhd-sub-studio-close");
    const btnSubCancel = $id("hhd-sub-btn-cancel");
    if (btnSubClose) btnSubClose.onclick = closeSubtitleStudioModal;
    if (btnSubCancel) btnSubCancel.onclick = closeSubtitleStudioModal;

    const saveSubtitleConfigAction = async (alsoRenderNow) => {
      const modalEl = $id("hhd-vs-subtitle-dialog");
      const newStyle = collectSubStyleFromModal(modalEl?.dataset.activePreset || "custom");
      const saveDef = Boolean($id("hhd-sub-save-default")?.checked);
      vsDraftSubStyle = { ...newStyle };
      syncLeftSubSummaryUi();

      const btnApply = $id("hhd-sub-btn-apply");
      const btnApplyRender = $id("hhd-sub-btn-apply-render");
      try {
        if (btnApply) btnApply.disabled = true;
        if (btnApplyRender) btnApplyRender.disabled = true;

        if (subStudioTargetProjId) {
          const r = await reqJson(`/api/hhd/voice-slide/${encodeURIComponent(subStudioTargetProjId)}/subtitle-style`, "PATCH", {
            subtitle_style: newStyle,
            burn_subtitles: true,
            save_as_default: saveDef,
          });
          const pIdx = vsProjects.findIndex((x) => x.id === subStudioTargetProjId);
          if (pIdx >= 0 && r.project) vsProjects[pIdx] = r.project;
          renderVoiceSlideWorkspace();

          if (alsoRenderNow) {
            closeSubtitleStudioModal();
            toast("🎬 Đang áp dụng bộ phụ đề mới & xuất lại MP4 siêu tốc bằng GPU...");
            await reqJson(`/api/hhd/voice-slide/${encodeURIComponent(subStudioTargetProjId)}/render`, "POST", {
              burn_subtitles: true,
              subtitle_style: newStyle,
            });
            toast("🎉 Đã xuất xong MP4 với bộ phụ đề chữ chạy & đóng dấu mới!");
            await loadVoiceSlideProjects();
            return;
          }
          toast("✅ Đã lưu kiểu phụ đề cho dự án! Bấm 'Xuất Lại MP4' bất cứ lúc nào để áp dụng.");
        } else if (saveDef) {
          await reqJson("/api/hhd/voice-slide/subtitle-defaults", "POST", { subtitle_style: newStyle });
          toast("✅ Đã lưu cấu hình Phụ Đề Động & Đóng Dấu làm mặc định!");
        } else {
          toast("✅ Đã áp dụng kiểu phụ đề cho dự án tiếp theo!");
        }
        closeSubtitleStudioModal();
      } catch (e) {
        toast(e.message, true);
      } finally {
        if (btnApply) btnApply.disabled = false;
        if (btnApplyRender) btnApplyRender.disabled = false;
      }
    };

    const btnSubApply = $id("hhd-sub-btn-apply");
    if (btnSubApply) btnSubApply.onclick = () => saveSubtitleConfigAction(false);

    const btnSubApplyRender = $id("hhd-sub-btn-apply-render");
    if (btnSubApplyRender) btnSubApplyRender.onclick = () => saveSubtitleConfigAction(true);

    loadSavedSubtitleDefaults();
  }

  // ===========================================================================
  // KHỞI CHẠY
  // ===========================================================================

  function initProUpgrades() {
    // Cho phép nhấn F5 hoặc Ctrl+R trong cửa sổ Desktop (WebView2) để làm mới giao diện mà không ngắt tiến trình ngầm Python
    window.addEventListener("keydown", (ev) => {
      if (ev.key === "F5" || ((ev.ctrlKey || ev.metaKey) && (ev.key === "r" || ev.key === "R"))) {
        ev.preventDefault();
        window.location.reload();
      }
    });

    bindAdvancedSettingsEvents();
    bindAutoMovieEvents();
    bindVoiceSlideEvents();
    loadAdvancedConfig();
    loadAutoMovies();
    loadVoiceSlideProjects(false);
    refreshAutoMovieCharBank().then(() => renderVsCharBankPickers(true));

    // Đồng hồ đếm giây & nhịp tim trực tiếp mỗi 1s giúp nhận biết ngay hệ thống đang chạy mượt hay bị dừng
    setInterval(tickLiveProgressClocks, 1000);

    // Tự động cập nhật % tiến trình từ Server mỗi 2.2s khi có tác vụ đang chạy
    setInterval(() => {
      const amPage = $id("view-automovie");
      const hasActiveAm = amProjects.some((p) => !["done", "failed"].includes(p.status));
      if ((amPage && !amPage.classList.contains("hidden")) || hasActiveAm) {
        loadAutoMovies();
      }

      const vsPage = $id("view-voice-slide");
      const hasActiveVs = vsProjects.some((p) =>
        ["analyzing", "generating_images", "generating_videos", "rendering_video"].includes(p.status)
      );
      const hasPendingCast =
        Boolean(activeAutocastJobId) || bankChars.some((c) => c.gen_status === "generating" || (c.gen_task_id && !c.ref));
      if ((vsPage && !vsPage.classList.contains("hidden")) || hasActiveVs) {
        loadVoiceSlideProjects(true);
      }
      if (hasPendingCast) {
        pollVsCastStatus();
      }

      const stPage = $id("view-settings");
      if (stPage && !stPage.classList.contains("hidden")) {
        reqJson("/api/hhd/advanced-config")
          .then((res) => {
            const rt = res.runtime || {};
            const statBox = $id("hhd-failover-live-stat");
            if (statBox) {
              statBox.textContent = `Đã tự động cứu/đảo nick: ${rt.failover_total_count || 0} lần · Nick đang tạm nghỉ bảo vệ: ${(rt.cooldown_accounts || []).length} nick`;
            }
          })
          .catch(() => {});
      }
    }, 2200);

    const navAm = document.querySelector('.nav[data-view="automovie"]');
    if (navAm) {
      navAm.addEventListener("click", () => {
        refreshAutoMovieCharBank();
        loadAutoMovies();
      });
    }

    const navVs = document.querySelector('.nav[data-view="voice-slide"]');
    if (navVs) {
      navVs.addEventListener("click", () => {
        refreshAutoMovieCharBank().then(() => renderVsCharBankPickers(true));
        loadVoiceSlideProjects(false);
      });
    }

    // =========================================================================
    // K94 v3.9.0: PRO ENGINE LAZY-START, TTS STUDIO 1-CLICK & STORAGE/BACKUP
    // =========================================================================
    async function ensureProEngineIframeLoaded(forceReload = false) {
      const frame = $id("pro-engine-iframe");
      const hint = $id("pro-engine-lazy-hint");
      if (!frame) return;
      const targetSrc = frame.getAttribute("data-src") || "http://127.0.0.1:5178";
      const alreadyLoaded = frame.src && frame.src.startsWith("http://127.0.0.1:5178");
      if (alreadyLoaded && !forceReload) return;
      if (hint) hint.textContent = "⏳ Đang khởi động động cơ Pro Engine (Port 5178)...";
      try {
        await reqJson("/api/hhd/pro-engine/ensure", "POST", {});
      } catch (_) {}
      frame.src = `${targetSrc}?t=${Date.now()}`;
      if (hint) hint.textContent = "✅ Đã kích hoạt Pro Engine & REST API (Port 5178 / 8765)";
    }

    const navProEngine = $id("btn-switch-pro-engine");
    if (navProEngine) {
      navProEngine.addEventListener("click", () => ensureProEngineIframeLoaded(false));
    }
    const btnReloadPro = $id("btn-reload-pro-engine");
    if (btnReloadPro) {
      btnReloadPro.onclick = () => ensureProEngineIframeLoaded(true);
    }

    // --- TTS Studio 1-Click (Kịch bản -> Giọng đọc AI -> Gắn thẳng vào Voice-Slide + Nghe thử giọng) ---
    let vsTtsSampleAudio = null;
    async function initTtsStudioUi() {
      const selVoice = $id("hhd-tts-voice");
      if (selVoice) {
        try {
          const r = await reqJson("/api/hhd/tts/voices");
          if (r && Array.isArray(r.voices) && r.voices.length > 0) {
            const groups = new Map();
            for (const v of r.voices) {
              const g = v.group || "🎙 Danh sách Giọng Đọc AI";
              if (!groups.has(g)) groups.set(g, []);
              groups.get(g).push(v);
            }
            let html = "";
            for (const [gLbl, arr] of groups.entries()) {
              html += `<optgroup label="${esc(gLbl)}">${arr
                .map((v) => `<option value="${esc(v.id)}">${esc(v.label)}</option>`)
                .join("")}</optgroup>`;
            }
            selVoice.innerHTML = html;
          }
        } catch (_) {}
      }

      const btnPrev = $id("hhd-tts-btn-preview");
      if (btnPrev) {
        btnPrev.onclick = async () => {
          const pl = $id("hhd-tts-sample-player");
          if (vsTtsSampleAudio && !vsTtsSampleAudio.paused) {
            vsTtsSampleAudio.pause();
            vsTtsSampleAudio = null;
            btnPrev.textContent = "🔊 Nghe Thử Giọng";
            return;
          }
          const voice = $id("hhd-tts-voice")?.value || "edge:vi-VN-HoaiMyNeural";
          const speed = parseFloat($id("hhd-tts-speed")?.value || "1.0") || 1.0;
          const rawTxt = ($id("hhd-tts-text")?.value || "").trim().slice(0, 260);
          btnPrev.disabled = true;
          btnPrev.textContent = "⏳ Đang tạo mẫu...";
          try {
            const res = await reqJson("/api/hhd/shop/tts/preview", "POST", {
              voice,
              speed,
              text: rawTxt,
            });
            if (pl) {
              pl.src = res.stream_url;
              pl.classList.remove("hidden");
              vsTtsSampleAudio = pl;
              pl.onended = () => {
                btnPrev.textContent = "🔊 Nghe Thử Giọng";
              };
              await pl.play();
            } else {
              vsTtsSampleAudio = new Audio(res.stream_url);
              vsTtsSampleAudio.onended = () => {
                btnPrev.textContent = "🔊 Nghe Thử Giọng";
              };
              await vsTtsSampleAudio.play();
            }
            btnPrev.textContent = "⏹ Dừng nghe";
          } catch (e) {
            toast(e.message || "Không phát được mẫu giọng", true);
            btnPrev.textContent = "🔊 Nghe Thử Giọng";
          } finally {
            btnPrev.disabled = false;
          }
        };
      }

      const btnGen = $id("hhd-tts-btn-gen");
      if (btnGen) {
        btnGen.onclick = async () => {
          const txt = ($id("hhd-tts-text")?.value || "").trim();
          if (txt.length < 4) {
            return toast("Vui lòng nhập nội dung kịch bản / lời thoại cần tạo giọng đọc!", true);
          }
          const voice = $id("hhd-tts-voice")?.value || "edge:vi-VN-HoaiMyNeural";
          const speed = parseFloat($id("hhd-tts-speed")?.value || "1.0") || 1.0;
          const titleHint = ($id("hhd-vs-title")?.value || "").trim() || "Voice_AI_K94";
          const stEl = $id("hhd-tts-status");

          btnGen.disabled = true;
          const origLabel = btnGen.textContent;
          btnGen.textContent = "⏳ Đang tổng hợp giọng đọc AI tự nhiên...";
          if (stEl) {
            stEl.classList.remove("hidden");
            stEl.textContent = "🎙 Đang kết nối Engine giọng đọc AI và ghép luồng âm thanh...";
          }
          try {
            const d = await reqJson("/api/hhd/tts/generate", "POST", {
              text: txt,
              voice,
              speed,
              title: titleHint,
            });
            prepareDraftOnPickingNewVoice(d.path);
            selectedVoiceFile = {
              path: d.path,
              name: d.filename || "Voice_AI.mp3",
              duration: d.duration || 0,
            };
            const tInp = $id("hhd-vs-title");
            if (tInp && !tInp.value.trim()) {
              tInp.value = txt.split(/[\n.!?]/)[0].trim().slice(0, 55) || "Dự Án Phim AI K94";
              tInp.dataset.autoFilled = "1";
            }
            const scriptInp = $id("hhd-vs-script");
            if (scriptInp && !scriptInp.value.trim()) {
              scriptInp.value = txt;
            }
            const audioEl = $id("hhd-vs-voice-preview");
            if (audioEl && d.path) {
              audioEl.src = `/api/hhd/postprod/stream?path=${encodeURIComponent(d.path)}&t=${Date.now()}`;
              audioEl.classList.remove("hidden");
            }
            updateVoiceSlideEstimate();
            if (stEl) {
              stEl.textContent = `✅ Đã tạo xong Voice AI (${d.duration}s) và gắn thẳng vào dự án + đồng bộ lời thoại!`;
            }
            toast(`🎉 Đã tạo giọng đọc AI thành công (${d.duration}s)! Bấm Chạy 1-Click để xuất phim ngay!`);
          } catch (e) {
            if (stEl) stEl.textContent = "❌ " + e.message;
            toast(e.message, true);
          } finally {
            btnGen.disabled = false;
            btnGen.textContent = origLabel;
          }
        };
      }
    }

    // --- Storage Manager, Auto-Backup & Hot Selector Sync ---
    function renderBackupsList(backups) {
      const wrap = $id("hhd-backup-list");
      if (!wrap) return;
      if (!Array.isArray(backups) || backups.length === 0) {
        wrap.innerHTML = `<div class="hint">Chưa có bản sao lưu nào.</div>`;
        return;
      }
      wrap.innerHTML = backups
        .map(
          (b) => `
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;padding:6px 9px;border-radius:7px;background:rgba(15,23,42,0.85);border:1px solid rgba(148,163,184,0.18);">
            <div>
              <strong style="color:#e2e8f0;font-size:11.5px;">${esc(b.name)}</strong>
              <div style="font-size:10.5px;color:#94a3b8;">🕒 ${esc(b.created_at)} · ${b.size_kb} KB · ${b.files_count} tệp</div>
            </div>
            <button type="button" class="btn secondary hhd-btn-restore-bkp" data-bname="${esc(b.name)}" style="padding:4px 9px;font-size:11px;border-color:rgba(52,211,153,0.45);color:#6ee7b7;">
              ♻️ Khôi phục
            </button>
          </div>`
        )
        .join("");
      wrap.querySelectorAll(".hhd-btn-restore-bkp").forEach((btn) => {
        btn.onclick = async () => {
          const bname = btn.dataset.bname;
          if (!confirm(`Khôi phục các tệp cấu hình & danh sách dự án từ bản sao lưu "${bname}"?`)) return;
          try {
            const r = await reqJson("/api/hhd/backups/restore", "POST", { name: bname, restore_db: false });
            toast(`✅ Đã khôi phục ${r.restored_count} tệp dữ liệu thành công!`);
            renderBackupsList(r.backups || []);
          } catch (e) {
            toast(e.message, true);
          }
        };
      });
    }

    async function refreshStorageAndBackups() {
      try {
        const st = await reqJson("/api/hhd/storage/stats");
        const badge = $id("hhd-storage-free-badge");
        if (badge) badge.textContent = `Ổ đĩa trống: ${st.disk_free_gb} GB / ${st.disk_total_gb} GB`;
        const box = $id("hhd-storage-summary-box");
        if (box) {
          box.innerHTML =
            `📂 <b>Thành phẩm Outputs:</b> <span style="color:#38bdf8;font-weight:700;">${st.outputs_mb} MB</span> (${st.outputs_files} tệp) · ` +
            `👤 <b>Profiles:</b> ${st.profiles_mb} MB · ` +
            `🧹 <b>Bộ đệm tạm có thể dọn ngay:</b> <span style="color:${st.reclaimable_mb > 50 ? "#fbbf24" : "#34d399"};font-weight:800;">${st.reclaimable_mb} MB</span> (${st.reclaimable_files} tệp) · ` +
            `🛡 <b>Bản sao lưu:</b> ${st.backups_count} gói (${st.backups_mb} MB)`;
        }
        if (st.policy) {
          const c1 = $id("hhd-pol-autoclean");
          const c2 = $id("hhd-pol-autobackup");
          if (c1) c1.checked = Boolean(st.policy.auto_clean_temp_after_render);
          if (c2) c2.checked = Boolean(st.policy.auto_backup_on_startup);
        }
      } catch (_) {}
      try {
        const bk = await reqJson("/api/hhd/backups");
        renderBackupsList(bk.backups || []);
      } catch (_) {}
    }

    async function saveStoragePolicyFromUi() {
      try {
        await reqJson("/api/hhd/storage/policy", "POST", {
          auto_clean_temp_after_render: Boolean($id("hhd-pol-autoclean")?.checked),
          auto_backup_on_startup: Boolean($id("hhd-pol-autobackup")?.checked),
        });
        toast("💾 Đã lưu chính sách tự động dọn rác & sao lưu!");
      } catch (e) {
        toast(e.message, true);
      }
    }

    ["hhd-pol-autoclean", "hhd-pol-autobackup"].forEach((cid) => {
      const el = $id(cid);
      if (el) el.onchange = saveStoragePolicyFromUi;
    });

    const btnCleanTemp = $id("hhd-btn-clean-temp");
    if (btnCleanTemp) {
      btnCleanTemp.onclick = async () => {
        btnCleanTemp.disabled = true;
        const oldTxt = btnCleanTemp.textContent;
        btnCleanTemp.textContent = "⏳ Đang quét & dọn sạch file tạm...";
        try {
          const r = await reqJson("/api/hhd/storage/clean", "POST", {});
          await refreshStorageAndBackups();
          toast(`🧹 Đã giải phóng ${r.freed_mb} MB (${r.removed_files} tệp đệm)! Giữ nguyên 100% phim MP4!`);
        } catch (e) {
          toast(e.message, true);
        } finally {
          btnCleanTemp.disabled = false;
          btnCleanTemp.textContent = oldTxt;
        }
      };
    }

    const btnCreateBkp = $id("hhd-btn-create-backup");
    if (btnCreateBkp) {
      btnCreateBkp.onclick = async () => {
        btnCreateBkp.disabled = true;
        try {
          const r = await reqJson("/api/hhd/backups/create", "POST", {});
          renderBackupsList(r.backups || []);
          await refreshStorageAndBackups();
          toast(`🛡 Đã tạo bản sao lưu ${r.backup_file} (${r.size_kb} KB)!`);
        } catch (e) {
          toast(e.message, true);
        } finally {
          btnCreateBkp.disabled = false;
        }
      };
    }

    const btnSyncSel = $id("hhd-btn-sync-selectors");
    if (btnSyncSel) {
      btnSyncSel.onclick = async () => {
        btnSyncSel.disabled = true;
        try {
          const r = await reqJson("/api/hhd/selectors/sync", "POST", {});
          if (r.ok) {
            toast("✅ Đã đồng bộ nóng bộ Selector Muse AI mới nhất từ máy chủ K94!");
          } else {
            toast(r.detail || "Đang dùng bộ Selector chuẩn ổn định nhất.");
          }
        } catch (e) {
          toast(e.message, true);
        } finally {
          btnSyncSel.disabled = false;
        }
      };
    }

    const navSettings = document.querySelector('.nav[data-view="settings"]');
    if (navSettings) {
      navSettings.addEventListener("click", refreshStorageAndBackups);
    }

    initTtsStudioUi();
    setTimeout(refreshStorageAndBackups, 1200);
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", initProUpgrades);
  } else {
    initProUpgrades();
  }
})();
