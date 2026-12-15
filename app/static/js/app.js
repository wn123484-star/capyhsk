function escapeHtml(str) {
    return String(str === null || str === undefined ? "" : str)
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#39;");
}

function jsAttr(val) {
    return escapeHtml(JSON.stringify(val === null || val === undefined ? "" : val));
}

function lcsDiffHtml(userStr, targetStr) {
    const a = Array.from(userStr || "");
    const b = Array.from(targetStr || "");
    const m = a.length;
    const n = b.length;
    const dp = Array.from({ length: m + 1 }, () => new Array(n + 1).fill(0));
    for (let i = m - 1; i >= 0; i--) {
        for (let j = n - 1; j >= 0; j--) {
            dp[i][j] = a[i] === b[j] ? dp[i + 1][j + 1] + 1 : Math.max(dp[i + 1][j], dp[i][j + 1]);
        }
    }
    const matched = new Array(n).fill(false);
    let i = 0;
    let j = 0;
    while (i < m && j < n) {
        if (a[i] === b[j]) {
            matched[j] = true;
            i += 1;
            j += 1;
        } else if (dp[i + 1][j] >= dp[i][j + 1]) {
            i += 1;
        } else {
            j += 1;
        }
    }
    return b.map((ch, idx) => `<span class="${matched[idx] ? "char-ok" : "char-miss"}">${escapeHtml(ch)}</span>`).join("");
}

function getCsrfToken() {
    const meta = document.querySelector('meta[name="csrf-token"]');
    return meta ? meta.getAttribute("content") : "";
}

async function apiFetchJson(url, options) {
    const opts = Object.assign({ headers: {} }, options || {});
    const isFormData = typeof FormData !== "undefined" && opts.body instanceof FormData;
    const headers = Object.assign({ Accept: "application/json" }, opts.headers || {});
    const token = getCsrfToken();
    if (token && !headers["X-CSRF-Token"]) {
        headers["X-CSRF-Token"] = token;
    }
    if (!isFormData && opts.body && typeof opts.body === "string" && !headers["Content-Type"]) {
        headers["Content-Type"] = "application/json";
    }
    opts.headers = headers;

    const res = await fetch(url, opts);
    const contentType = (res.headers.get("content-type") || "").toLowerCase();
    if (contentType.includes("application/json")) {
        const data = await res.json();
        return { res, data };
    }
    const rawText = await res.text();
    const errMsg = res.status === 400
        ? "Phiên làm việc hoặc mã bảo mật đã hết hạn (400). Vui lòng tải lại trang (F5) rồi thử lại."
        : (res.status === 401
            ? "Vui lòng đăng nhập lại để tiếp tục."
            : (res.status === 403
                ? "Bạn không có quyền thực hiện thao tác này (403)."
                : `Máy chủ trả phản hồi không hợp lệ (HTTP ${res.status}).`));
    return { res, data: { ok: false, error: errMsg, message: errMsg, raw: rawText.slice(0, 120) } };
}

(function () {
    function attachCsrfToForm(form) {
        if (!form || (form.method || "GET").toUpperCase() !== "POST") return;
        const token = getCsrfToken();
        if (!token) return;
        let inp = form.querySelector('input[name="csrf_token"]');
        if (!inp) {
            inp = document.createElement("input");
            inp.type = "hidden";
            inp.name = "csrf_token";
            form.appendChild(inp);
        }
        inp.value = token;
    }

    document.querySelectorAll("form").forEach(attachCsrfToForm);
    document.addEventListener("submit", (e) => {
        const form = e.target;
        attachCsrfToForm(form);
    }, true);

    document.addEventListener("submit", (e) => {
        if (e.defaultPrevented) return;
        const form = e.target;
        if ((form.method || "GET").toUpperCase() === "POST") {
            const btn = form.querySelector('button[type="submit"]');
            if (btn && !btn.disabled) {
                setTimeout(() => { btn.disabled = true; }, 20);
                setTimeout(() => { btn.disabled = false; }, 3500);
            }
        }
    }, false);

    const origFetch = window.fetch.bind(window);
    window.fetch = function (input, init) {
        const opts = Object.assign({}, init || {});
        const method = (opts.method || "GET").toUpperCase();
        const urlStr = typeof input === "string" ? input : (input && input.url) || "";
        const isSameOrigin = urlStr.startsWith("/") || urlStr.startsWith(window.location.origin);
        if (isSameOrigin && ["POST", "PUT", "PATCH", "DELETE"].includes(method)) {
            const token = getCsrfToken();
            if (token) {
                if (opts.headers instanceof Headers) {
                    if (!opts.headers.has("X-CSRF-Token")) opts.headers.set("X-CSRF-Token", token);
                } else {
                    opts.headers = Object.assign({}, opts.headers || {}, { "X-CSRF-Token": token });
                }
            }
        }
        return origFetch(input, opts);
    };

    const html = document.documentElement;
    const savedTheme = localStorage.getItem("vocapy_theme") || "light";
    html.setAttribute("data-theme", savedTheme);

    function syncThemeUI(theme) {
        const icon = document.getElementById("themeIcon");
        const text = document.getElementById("themeText");
        if (icon) icon.className = theme === "dark" ? "bi bi-sun-fill" : "bi bi-moon-stars-fill";
        if (text) text.textContent = theme === "dark" ? "Sáng" : "Tối";
    }
    syncThemeUI(savedTheme);

    const themeBtn = document.getElementById("themeToggleBtn");
    if (themeBtn) {
        themeBtn.addEventListener("click", () => {
            const next = html.getAttribute("data-theme") === "dark" ? "light" : "dark";
            html.setAttribute("data-theme", next);
            localStorage.setItem("vocapy_theme", next);
            syncThemeUI(next);
            window.dispatchEvent(new CustomEvent("vocapy:themechange", { detail: { theme: next } }));
        });
    }

    const sidebar = document.getElementById("appSidebar");
    const toggleBtn = document.getElementById("sidebarToggleBtn");
    if (sidebar && toggleBtn) {
        toggleBtn.addEventListener("click", () => {
            const collapsed = sidebar.classList.toggle("collapsed");
            toggleBtn.innerHTML = collapsed ? '<i class="bi bi-chevron-double-right"></i>' : '<i class="bi bi-chevron-double-left"></i>';
        });
    }

    const mobileBtn = document.getElementById("mobileMenuBtn");
    const backdrop = document.getElementById("mobileBackdrop");
    if (sidebar && mobileBtn) {
        mobileBtn.addEventListener("click", () => {
            const isOpen = sidebar.classList.toggle("mobile-open");
            if (backdrop) backdrop.classList.toggle("open", isOpen);
        });
    }
    if (backdrop) {
        backdrop.addEventListener("click", () => {
            if (sidebar) sidebar.classList.remove("mobile-open");
            backdrop.classList.remove("open");
        });
    }

    const filterBar = document.getElementById("categoryFilterBar");
    if (filterBar) {
        filterBar.addEventListener("click", (e) => {
            const btn = e.target.closest(".pill-btn");
            if (!btn) return;
            const cat = btn.getAttribute("data-category");
            filterBar.querySelectorAll(".pill-btn").forEach(b => b.classList.remove("active"));
            btn.classList.add("active");
            document.querySelectorAll(".roadmap-group").forEach(group => {
                group.style.display = (cat === "Tất cả" || group.getAttribute("data-group-category") === cat) ? "block" : "none";
            });
        });
    }

    const savedLayout = localStorage.getItem("capyhsk_roadmap_layout") || "waterfall";
    setRoadmapLayout(savedLayout, true);
    initSpeechControls();

    document.querySelectorAll(".flash-toast").forEach(el => {
        const delay = el.classList.contains("flash-danger") ? 8500 : 5500;
        setTimeout(() => { if (el && el.parentElement) el.remove(); }, delay);
    });

    document.addEventListener("keydown", (e) => {
        if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
            e.preventDefault();
            openQuickSearch();
        } else if (e.key === "Escape") {
            document.querySelectorAll(".modal-backdrop.open").forEach(m => m.classList.remove("open"));
        }
    });

    const qsInp = document.getElementById("quickSearchInput");
    if (qsInp) {
        let qsTimer = null;
        qsInp.addEventListener("input", () => {
            clearTimeout(qsTimer);
            qsTimer = setTimeout(() => runQuickSearch(qsInp.value), 220);
        });
    }

    document.addEventListener("click", (e) => {
        if (e.target.classList && e.target.classList.contains("modal-backdrop")) {
            e.target.classList.remove("open");
        }
        const pop = document.getElementById("notifPopover");
        const bell = document.getElementById("notifBellBtn");
        if (pop && pop.classList.contains("open") && !pop.contains(e.target) && (!bell || !bell.contains(e.target))) {
            pop.classList.remove("open");
        }
    });
})();

let _ttsAudio = null;
function stopChineseAudio() {
    if (_ttsAudio) {
        try {
            _ttsAudio.pause();
            _ttsAudio.currentTime = 0;
        } catch (_) {}
    }
    if ("speechSynthesis" in window) {
        window.speechSynthesis.cancel();
    }
}

function _fallbackBrowserSpeak(text, rate, onDone) {
    if (!("speechSynthesis" in window) || !text) {
        if (onDone) onDone();
        return;
    }
    window.speechSynthesis.cancel();
    const utter = new SpeechSynthesisUtterance(text);
    utter.lang = "zh-CN";
    utter.rate = rate;
    utter.onend = () => { if (onDone) onDone(); };
    utter.onerror = () => { if (onDone) onDone(); };
    window.speechSynthesis.speak(utter);
}

function preloadChineseAudio(text) {
    const clean = (text || "").trim();
    if (!clean) return;
    const url = `/api/tts?text=${encodeURIComponent(clean.slice(0, 200))}`;
    const a = new Audio();
    a.preload = "auto";
    a.src = url;
}

function speakChineseAsync(text, customRate) {
    return new Promise((resolve) => {
        const clean = (text || "").trim();
        if (!clean) { resolve(); return; }
        stopChineseAudio();
        const rate = customRate !== undefined ? parseFloat(customRate) : parseFloat(document.body.getAttribute("data-speech-rate") || "0.9");
        const url = `/api/tts?text=${encodeURIComponent(clean.slice(0, 200))}`;

        const audio = new Audio(url);
        audio.playbackRate = rate;
        _ttsAudio = audio;
        let settled = false;
        const done = () => { if (!settled) { settled = true; resolve(); } };

        audio.onended = done;
        audio.onerror = () => {
            _fallbackBrowserSpeak(clean, rate, done);
        };
        const playPromise = audio.play();
        if (playPromise && typeof playPromise.catch === "function") {
            playPromise.catch(() => {
                _fallbackBrowserSpeak(clean, rate, done);
            });
        }
    });
}

function speakChinese(text) {
    speakChineseAsync(text);
}

function openQuickSearch() {
    openModal("quickSearchModal");
    const inp = document.getElementById("quickSearchInput");
    if (inp) {
        inp.focus();
        inp.select();
    }
}

async function runQuickSearch(q) {
    const box = document.getElementById("quickSearchResults");
    if (!box) return;
    const kw = (q || "").trim();
    if (!kw) {
        box.innerHTML = '<p class="muted-small">Nhập từ khóa để tra cứu nhanh.</p>';
        return;
    }
    box.innerHTML = '<p class="muted-small">Đang tìm kiếm...</p>';
    try {
        const { data } = await apiFetchJson(`/api/search?q=${encodeURIComponent(kw)}`);
        const parts = [];
        if (data.lessons && data.lessons.length) {
            parts.push('<div class="qs-group-title">Bài học</div>' + data.lessons.map(l =>
                `<a class="qs-row" href="${escapeHtml(l.url)}"><span class="lesson-num-chip">Bài ${escapeHtml(l.lesson_number)}</span> <strong class="manage-zh">${escapeHtml(l.title_zh)}</strong> <span class="muted-small">${escapeHtml(l.title_vi)}</span></a>`
            ).join(""));
        }
        if (data.words && data.words.length) {
            parts.push('<div class="qs-group-title">Từ vựng</div>' + data.words.map(w =>
                `<a class="qs-row" href="${escapeHtml(w.url)}"><strong class="manage-zh">${escapeHtml(w.hanzi)}</strong> <span style="color:var(--orange);font-weight:700;">${escapeHtml(w.pinyin)}</span> <span>${escapeHtml(w.meaning_vi)}</span> <span class="cat-mini-tag" style="margin-left:auto;">Bài ${escapeHtml(w.lesson_number)}</span></a>`
            ).join(""));
        }
        if (data.grammars && data.grammars.length) {
            parts.push('<div class="qs-group-title">Ngữ pháp</div>' + data.grammars.map(g =>
                `<a class="qs-row" href="${escapeHtml(g.url)}"><strong>${escapeHtml(g.title)}</strong> <span class="cat-mini-tag" style="margin-left:auto;">Bài ${escapeHtml(g.lesson_number)}</span></a>`
            ).join(""));
        }
        box.innerHTML = parts.length ? parts.join("") : '<p class="muted-small">Không tìm thấy kết quả phù hợp.</p>';
    } catch (_) {
        box.innerHTML = '<p class="muted-small">Lỗi kết nối khi tìm kiếm.</p>';
    }
}

function setRoadmapLayout(mode, silent) {
    const containers = document.querySelectorAll(".roadmap-cards-container");
    if (!containers.length) return;
    const isWaterfall = mode !== "grid";
    containers.forEach(c => {
        c.classList.toggle("waterfall-grid", isWaterfall);
        c.classList.toggle("lesson-grid-view", !isWaterfall);
    });
    const bw = document.getElementById("btnLayoutWaterfall");
    const bg = document.getElementById("btnLayoutGrid");
    if (bw) bw.classList.toggle("active", isWaterfall);
    if (bg) bg.classList.toggle("active", !isWaterfall);
    if (!silent) localStorage.setItem("capyhsk_roadmap_layout", isWaterfall ? "waterfall" : "grid");
}

async function performDailyCheckin() {
    const btn = document.getElementById("dailyCheckinBtn");
    if (btn) btn.disabled = true;
    try {
        const { res, data } = await apiFetchJson("/api/checkin", { method: "POST" });
        if (!res.ok || !data.ok) {
            showXpToast(data.error || "Vui lòng đăng nhập để điểm danh.");
            if (btn) btn.disabled = false;
            return;
        }
        if (btn) {
            btn.classList.add("checked");
            btn.innerHTML = '<i class="bi bi-check-circle-fill"></i> Đã điểm danh';
        }
        const dot = document.getElementById("todayCheckinDot");
        if (dot) {
            dot.className = "day-circle state-done";
            dot.innerHTML = '<i class="bi bi-fire"></i>';
        }
        const streakBig = document.getElementById("streakBigNum");
        const streakTop = document.getElementById("globalStreak");
        const coinEl = document.getElementById("globalCoins");
        const xpEl = document.getElementById("sidebarXpMeta");
        if (streakBig && data.streak !== undefined) streakBig.textContent = data.streak;
        if (streakTop && data.streak !== undefined) streakTop.textContent = data.streak;
        if (coinEl && data.coins !== undefined) coinEl.textContent = data.coins;
        if (xpEl && data.level !== undefined) xpEl.textContent = `Lv.${data.level} • ${data.xp} XP`;

        if (data.already) {
            showXpToast("Hôm nay bạn đã điểm danh rồi!");
        } else {
            playTone("complete");
            const bonusTxt = data.milestone_bonus ? ` (Thưởng mốc 7 ngày +${data.milestone_bonus} Xu!)` : "";
            showXpToast(`Điểm danh thành công! +${data.coins_delta} Xu • +${data.xp_delta} XP${bonusTxt}`);
        }
    } catch (_) {
        if (btn) btn.disabled = false;
        showXpToast("Lỗi kết nối khi điểm danh.");
    }
}

function openModal(id) { const el = document.getElementById(id); if (el) el.classList.add("open"); }
function closeModal(id) { const el = document.getElementById(id); if (el) el.classList.remove("open"); }
function openAddWordModal() { openModal("addWordModal"); }
function closeAddWordModal() { closeModal("addWordModal"); }

function openResetPwModal(userId, email) {
    const form = document.getElementById("resetPwForm");
    const lbl = document.getElementById("resetPwTargetLabel");
    if (form) form.action = `/admin/users/${userId}/reset-password`;
    if (lbl) lbl.textContent = `Tài khoản mục tiêu: ${email}`;
    openModal("resetPwModal");
}

function openEditCourseModal(data) {
    const form = document.getElementById("editCourseForm");
    if (!form) return;
    form.action = `/manage/courses/${data.id}/edit`;
    document.getElementById("ecTitle").value = data.title || "";
    document.getElementById("ecLanguage").value = data.language || "";
    document.getElementById("ecLevel").value = data.level_label || "";
    document.getElementById("ecDesc").value = data.description || "";
    const ecPub = document.getElementById("ecPublished");
    if (ecPub) ecPub.checked = data.is_published !== false;
    openModal("editCourseModal");
}

function openEditLessonModal(data) {
    const form = document.getElementById("editLessonForm");
    if (!form) return;
    form.action = `/manage/lessons/${data.id}/edit`;
    document.getElementById("elCourseId").value = data.course_id || "";
    document.getElementById("elDifficulty").value = data.difficulty || 3;
    document.getElementById("elTitleZh").value = data.title_zh || "";
    document.getElementById("elTitlePy").value = data.title_pinyin || "";
    document.getElementById("elTitleVi").value = data.title_vi || "";
    document.getElementById("elCategory").value = data.category || "";
    document.getElementById("elGrammar").value = data.grammar_focus || "";
    const elPub = document.getElementById("elPublished");
    if (elPub) elPub.checked = data.is_published !== false;
    openModal("editLessonModal");
}

function openEditWordModal(data) {
    const form = document.getElementById("editWordForm");
    if (!form) return;
    form.action = `/words/${data.id}/edit`;
    document.getElementById("ewHanzi").value = data.hanzi || "";
    document.getElementById("ewPinyin").value = data.pinyin || "";
    document.getElementById("ewMeaning").value = data.meaning_vi || "";
    document.getElementById("ewPos").value = data.pos || "";
    const compEl = document.getElementById("ewComponents");
    const useEl = document.getElementById("ewUsage");
    if (compEl) compEl.value = data.components || "";
    if (useEl) useEl.value = data.usage_note || "";
    document.getElementById("ewExZh").value = data.example_zh || "";
    document.getElementById("ewExPy").value = data.example_pinyin || "";
    document.getElementById("ewExVi").value = data.example_vi || "";
    document.getElementById("ewTip").value = data.writing_tip || "";
    openModal("editWordModal");
}

function openEditGrammarModal(data) {
    const form = document.getElementById("editGrammarForm");
    if (!form) return;
    form.action = `/manage/grammar/${data.id}/edit`;
    document.getElementById("egTitle").value = data.title || "";
    document.getElementById("egOrder").value = data.sort_order || 1;
    document.getElementById("egPattern").value = data.pattern || "";
    document.getElementById("egExplain").value = data.explanation || "";
    document.getElementById("egEx1Zh").value = data.ex1_zh || "";
    document.getElementById("egEx1Py").value = data.ex1_py || "";
    document.getElementById("egEx1Vi").value = data.ex1_vi || "";
    document.getElementById("egEx2Zh").value = data.ex2_zh || "";
    document.getElementById("egEx2Py").value = data.ex2_py || "";
    document.getElementById("egEx2Vi").value = data.ex2_vi || "";
    document.getElementById("egMistake").value = data.common_mistakes || "";
    document.getElementById("egNote").value = data.note || "";
    openModal("editGrammarModal");
}

function openEditDialogueModal(data) {
    const form = document.getElementById("editDialogueForm");
    if (!form) return;
    form.action = `/manage/dialogue/${data.id}/edit`;
    document.getElementById("edSection").value = data.section_title || "";
    document.getElementById("edContext").value = data.context_note || "";
    document.getElementById("edSpeaker").value = data.speaker || "";
    document.getElementById("edOrder").value = data.sort_order || 1;
    document.getElementById("edZh").value = data.line_zh || "";
    document.getElementById("edPy").value = data.line_pinyin || "";
    document.getElementById("edVi").value = data.line_vi || "";
    openModal("editDialogueModal");
}

function toggleNavGroup(groupId) { const el = document.getElementById(groupId); if (el) el.classList.toggle("open"); }
function scrollCarousel(elId, delta) { const el = document.getElementById(elId); if (el) el.scrollBy({ left: delta, behavior: "smooth" }); }
function isAutoSpeakEnabled() { return document.body.getAttribute("data-autospeak") === "1"; }

function _syncSpeechLabels(autoSpeak, rate) {
    const btn = document.getElementById("globalAutoSpeakBtn");
    const ic = document.getElementById("autoSpeakIcon");
    const mBtn = document.getElementById("mobileAutoSpeakBtn");
    const sel = document.getElementById("globalSpeechRate");
    const mSel = document.getElementById("mobileSpeechRate");
    if (btn) {
        btn.classList.toggle("active", autoSpeak);
        btn.title = autoSpeak ? "Tự phát âm: Đang bật" : "Tự phát âm: Đang tắt";
    }
    if (ic) ic.className = autoSpeak ? "bi bi-volume-up-fill" : "bi bi-volume-mute-fill";
    if (mBtn) mBtn.textContent = autoSpeak ? "Tự phát âm: Đang bật" : "Tự phát âm: Đang tắt";
    if (sel) sel.value = String(rate);
    if (mSel) mSel.value = String(rate);
}

function initSpeechControls() {
    const loggedIn = document.body.getAttribute("data-logged-in") === "1";
    let autoSpeak = document.body.getAttribute("data-autospeak") === "1";
    let rate = document.body.getAttribute("data-speech-rate") || "0.9";
    let hSize = document.documentElement.getAttribute("data-hanzi-size") || "normal";
    if (!loggedIn) {
        autoSpeak = localStorage.getItem("vocapy_autospeak") === "1";
        if (localStorage.getItem("vocapy_speech_rate")) rate = localStorage.getItem("vocapy_speech_rate");
        if (localStorage.getItem("vocapy_hanzi_size")) hSize = localStorage.getItem("vocapy_hanzi_size");
    }
    document.body.setAttribute("data-autospeak", autoSpeak ? "1" : "0");
    document.body.setAttribute("data-speech-rate", rate);
    document.documentElement.setAttribute("data-hanzi-size", hSize);
    _syncSpeechLabels(autoSpeak, rate);
}

async function syncAudioPref(payload) {
    try { await apiFetchJson("/api/preferences/audio", { method: "POST", body: JSON.stringify(payload) }); } catch (_) {}
}

function toggleAutoSpeak() {
    const next = !isAutoSpeakEnabled();
    document.body.setAttribute("data-autospeak", next ? "1" : "0");
    localStorage.setItem("vocapy_autospeak", next ? "1" : "0");
    _syncSpeechLabels(next, document.body.getAttribute("data-speech-rate") || "0.9");
    syncAudioPref({ auto_speak: next });
}

function changeSpeechRate(val) {
    document.body.setAttribute("data-speech-rate", val);
    localStorage.setItem("vocapy_speech_rate", val);
    _syncSpeechLabels(isAutoSpeakEnabled(), val);
    syncAudioPref({ speech_rate: parseFloat(val) });
}

function toggleHanziSize() {
    const next = (document.documentElement.getAttribute("data-hanzi-size") || "normal") === "large" ? "normal" : "large";
    document.documentElement.setAttribute("data-hanzi-size", next);
    localStorage.setItem("vocapy_hanzi_size", next);
    syncAudioPref({ hanzi_size: next });
    showXpToast(next === "large" ? "Đã chuyển cỡ chữ Hán Lớn" : "Đã chuyển cỡ chữ Hán Vừa");
}

function toggleNotifPopup(e) {
    if (e) e.stopPropagation();
    const pop = document.getElementById("notifPopover");
    if (pop) pop.classList.toggle("open");
}

async function openNotifDetail(item) {
    const pop = document.getElementById("notifPopover");
    if (pop) pop.classList.remove("open");
    document.getElementById("ndTitle").textContent = item.title || "Thông báo";
    document.getElementById("ndTime").textContent = item.created_at || "";
    document.getElementById("ndContent").textContent = item.content || "";
    const imgWrap = document.getElementById("ndImageWrap");
    if (item.image_url) { document.getElementById("ndImage").src = item.image_url; imgWrap.style.display = "block"; } else { imgWrap.style.display = "none"; }
    const actWrap = document.getElementById("ndActionWrap");
    if (item.link_url) { document.getElementById("ndActionLink").href = item.link_url; actWrap.style.display = "block"; } else { actWrap.style.display = "none"; }
    openModal("notifDetailModal");
    try {
        const { data } = await apiFetchJson(`/api/notifications/${item.id}/read`, { method: "POST" });
        const row = document.getElementById(`notif-row-${item.id}`);
        if (row) row.classList.remove("unread");
        const badge = document.getElementById("notifUnreadBadge");
        if (badge && data.unread_count !== undefined) {
            badge.textContent = data.unread_count;
            badge.style.display = data.unread_count > 0 ? "inline-flex" : "none";
        }
    } catch (_) {}
}

async function markAllNotifsRead() {
    try {
        await apiFetchJson("/api/notifications/read-all", { method: "POST" });
        document.querySelectorAll(".notif-item.unread").forEach(el => el.classList.remove("unread"));
        const badge = document.getElementById("notifUnreadBadge");
        if (badge) badge.style.display = "none";
    } catch (_) {}
}

let audioCtx = null;
function playTone(kind) {
    if (document.body.getAttribute("data-sound") === "0") return;
    try {
        const AudioCtor = window.AudioContext || window.webkitAudioContext;
        if (!AudioCtor) return;
        if (!audioCtx) audioCtx = new AudioCtor();
        const osc = audioCtx.createOscillator(), gain = audioCtx.createGain();
        osc.connect(gain); gain.connect(audioCtx.destination);
        const now = audioCtx.currentTime;
        if (kind === "complete") {
            osc.type = "triangle"; osc.frequency.setValueAtTime(523.25, now); osc.frequency.exponentialRampToValueAtTime(783.99, now + 0.14);
            gain.gain.setValueAtTime(0.08, now); gain.gain.exponentialRampToValueAtTime(0.001, now + 0.24);
            osc.start(now); osc.stop(now + 0.25);
        } else if (kind === "stroke") {
            osc.type = "sine"; osc.frequency.setValueAtTime(620, now);
            gain.gain.setValueAtTime(0.04, now); gain.gain.exponentialRampToValueAtTime(0.001, now + 0.08);
            osc.start(now); osc.stop(now + 0.09);
        } else {
            osc.type = "sawtooth"; osc.frequency.setValueAtTime(210, now);
            gain.gain.setValueAtTime(0.05, now); gain.gain.exponentialRampToValueAtTime(0.001, now + 0.16);
            osc.start(now); osc.stop(now + 0.17);
        }
    } catch (_) {}
}

function showXpToast(msg) {
    const area = document.getElementById("floatingToastArea");
    if (!area) return;
    const div = document.createElement("div");
    div.className = "xp-toast";
    div.textContent = msg;
    area.appendChild(div);
    setTimeout(() => div.remove(), 2800);
}

async function toggleWordBookmark(wordId, btnEl) {
    try {
        const { res, data } = await apiFetchJson(`/api/words/${wordId}/bookmark`, { method: "POST" });
        if (!res.ok || !data.ok) { showXpToast(data.error || "Đăng nhập để đánh dấu từ khó."); return null; }
        if (btnEl) {
            btnEl.innerHTML = `<i class="bi ${data.is_bookmarked ? 'bi-star-fill' : 'bi-star'}"></i>`;
            btnEl.classList.toggle("bookmarked", !!data.is_bookmarked);
        }
        showXpToast(data.is_bookmarked ? "Đã ghim vào danh sách từ khó" : "Đã bỏ ghim từ khó");
        return !!data.is_bookmarked;
    } catch (_) { return null; }
}

async function recordPracticeProgress(wordId, mode, score, quality, extra) {
    try {
        const payload = { word_id: wordId || 0, mode: mode, score: score };
        if (quality !== undefined && quality !== null) payload.quality = quality;
        if (extra && extra.lesson_id) payload.lesson_id = extra.lesson_id;
        if (extra && extra.item_label) payload.item_label = extra.item_label;
        const { data } = await apiFetchJson("/api/progress/record", {
            method: "POST",
            body: JSON.stringify(payload)
        });
        if (data && data.ok && !data.guest) {
            const coinEl = document.getElementById("globalCoins");
            const streakEl = document.getElementById("globalStreak");
            const streakBig = document.getElementById("streakBigNum");
            const xpEl = document.getElementById("sidebarXpMeta");
            const goalText = document.getElementById("dailyGoalText");
            const goalFill = document.getElementById("dailyGoalFill");
            if (coinEl && data.coins !== undefined) coinEl.textContent = data.coins;
            if (streakEl && data.streak !== undefined) streakEl.textContent = data.streak;
            if (streakBig && data.streak !== undefined) streakBig.textContent = data.streak;
            if (xpEl && data.level !== undefined) xpEl.textContent = `Lv.${data.level} • ${data.xp} XP`;
            if (goalText && data.today_practiced !== undefined) goalText.textContent = `${data.today_practiced} / ${data.daily_goal} lượt`;
            if (goalFill && data.goal_pct !== undefined) goalFill.style.width = `${data.goal_pct}%`;
            showXpToast(`+${data.xp_delta} XP • +${data.coins_delta} Xu`);
        }
    } catch (err) { console.warn("Progress sync skipped:", err); }
}
