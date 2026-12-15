(function () {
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

    initSpeechControls();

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
    document.addEventListener("keydown", (e) => {
        if (e.key === "Escape") {
            document.querySelectorAll(".modal-backdrop.open").forEach(m => m.classList.remove("open"));
        }
    });
})();

function openModal(id) {
    const el = document.getElementById(id);
    if (el) el.classList.add("open");
}

function closeModal(id) {
    const el = document.getElementById(id);
    if (el) el.classList.remove("open");
}

function openAddWordModal() { openModal("addWordModal"); }
function closeAddWordModal() { closeModal("addWordModal"); }

function openResetPwModal(userId, email) {
    const form = document.getElementById("resetPwForm");
    const lbl = document.getElementById("resetPwTargetLabel");
    if (form) form.action = `/admin/users/${userId}/reset-password`;
    if (lbl) lbl.textContent = `Tài khoản mục tiêu: ${email}`;
    openModal("resetPwModal");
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

function toggleNavGroup(groupId) {
    const el = document.getElementById(groupId);
    if (el) el.classList.toggle("open");
}

function scrollCarousel(elId, delta) {
    const el = document.getElementById(elId);
    if (el) el.scrollBy({ left: delta, behavior: "smooth" });
}

function isAutoSpeakEnabled() {
    return document.body.getAttribute("data-autospeak") !== "0";
}

function initSpeechControls() {
    const loggedIn = document.body.getAttribute("data-logged-in") === "1";
    let autoSpeak = document.body.getAttribute("data-autospeak") !== "0";
    let rate = document.body.getAttribute("data-speech-rate") || "0.9";
    let hSize = document.documentElement.getAttribute("data-hanzi-size") || "normal";

    if (!loggedIn) {
        if (localStorage.getItem("vocapy_autospeak") !== null) autoSpeak = localStorage.getItem("vocapy_autospeak") === "1";
        if (localStorage.getItem("vocapy_speech_rate")) rate = localStorage.getItem("vocapy_speech_rate");
        if (localStorage.getItem("vocapy_hanzi_size")) hSize = localStorage.getItem("vocapy_hanzi_size");
    }

    document.body.setAttribute("data-autospeak", autoSpeak ? "1" : "0");
    document.body.setAttribute("data-speech-rate", rate);
    document.documentElement.setAttribute("data-hanzi-size", hSize);

    const btn = document.getElementById("globalAutoSpeakBtn");
    const lbl = document.getElementById("autoSpeakLabel");
    const sel = document.getElementById("globalSpeechRate");
    if (btn) btn.classList.toggle("active", autoSpeak);
    if (lbl) lbl.textContent = autoSpeak ? "Tự đọc: Bật" : "Tự đọc: Tắt";
    if (sel) sel.value = String(rate);
}

async function syncAudioPref(payload) {
    try {
        await fetch("/api/preferences/audio", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload)
        });
    } catch (_) {}
}

function toggleAutoSpeak() {
    const next = !isAutoSpeakEnabled();
    document.body.setAttribute("data-autospeak", next ? "1" : "0");
    localStorage.setItem("vocapy_autospeak", next ? "1" : "0");
    const btn = document.getElementById("globalAutoSpeakBtn");
    const lbl = document.getElementById("autoSpeakLabel");
    if (btn) btn.classList.toggle("active", next);
    if (lbl) lbl.textContent = next ? "Tự đọc: Bật" : "Tự đọc: Tắt";
    syncAudioPref({ auto_speak: next });
}

function changeSpeechRate(val) {
    document.body.setAttribute("data-speech-rate", val);
    localStorage.setItem("vocapy_speech_rate", val);
    syncAudioPref({ speech_rate: parseFloat(val) });
}

function toggleHanziSize() {
    const cur = document.documentElement.getAttribute("data-hanzi-size") || "normal";
    const next = cur === "large" ? "normal" : "large";
    document.documentElement.setAttribute("data-hanzi-size", next);
    localStorage.setItem("vocapy_hanzi_size", next);
    syncAudioPref({ hanzi_size: next });
}

function speakChinese(text) {
    if (!("speechSynthesis" in window) || !text) return;
    window.speechSynthesis.cancel();
    const utter = new SpeechSynthesisUtterance(text);
    utter.lang = "zh-CN";
    utter.rate = parseFloat(document.body.getAttribute("data-speech-rate") || "0.9");
    window.speechSynthesis.speak(utter);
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
    const imgEl = document.getElementById("ndImage");
    if (item.image_url) {
        imgEl.src = item.image_url;
        imgWrap.style.display = "block";
    } else {
        imgWrap.style.display = "none";
    }

    const actWrap = document.getElementById("ndActionWrap");
    const actLink = document.getElementById("ndActionLink");
    if (item.link_url) {
        actLink.href = item.link_url;
        actWrap.style.display = "block";
    } else {
        actWrap.style.display = "none";
    }

    openModal("notifDetailModal");

    try {
        const res = await fetch(`/api/notifications/${item.id}/read`, { method: "POST" });
        const data = await res.json();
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
        await fetch("/api/notifications/read-all", { method: "POST" });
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
        const osc = audioCtx.createOscillator();
        const gain = audioCtx.createGain();
        osc.connect(gain);
        gain.connect(audioCtx.destination);
        const now = audioCtx.currentTime;
        if (kind === "complete") {
            osc.type = "triangle";
            osc.frequency.setValueAtTime(523.25, now);
            osc.frequency.exponentialRampToValueAtTime(783.99, now + 0.14);
            gain.gain.setValueAtTime(0.08, now);
            gain.gain.exponentialRampToValueAtTime(0.001, now + 0.24);
            osc.start(now);
            osc.stop(now + 0.25);
        } else if (kind === "stroke") {
            osc.type = "sine";
            osc.frequency.setValueAtTime(620, now);
            gain.gain.setValueAtTime(0.04, now);
            gain.gain.exponentialRampToValueAtTime(0.001, now + 0.08);
            osc.start(now);
            osc.stop(now + 0.09);
        } else {
            osc.type = "sawtooth";
            osc.frequency.setValueAtTime(210, now);
            gain.gain.setValueAtTime(0.05, now);
            gain.gain.exponentialRampToValueAtTime(0.001, now + 0.16);
            osc.start(now);
            osc.stop(now + 0.17);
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
    setTimeout(() => div.remove(), 2600);
}

async function toggleWordBookmark(wordId, btnEl) {
    try {
        const res = await fetch(`/api/words/${wordId}/bookmark`, { method: "POST" });
        const data = await res.json();
        if (!res.ok || !data.ok) {
            showXpToast(data.error || "Đăng nhập để đánh dấu từ khó.");
            return null;
        }
        if (btnEl) {
            btnEl.innerHTML = `<i class="bi ${data.is_bookmarked ? 'bi-star-fill' : 'bi-star'}"></i>`;
            btnEl.classList.toggle("bookmarked", !!data.is_bookmarked);
        }
        showXpToast(data.is_bookmarked ? "Đã ghim vào danh sách từ khó" : "Đã bỏ ghim từ khó");
        return !!data.is_bookmarked;
    } catch (_) {
        return null;
    }
}

async function recordPracticeProgress(wordId, mode, score, quality) {
    try {
        const payload = { word_id: wordId, mode: mode, score: score };
        if (quality !== undefined && quality !== null) payload.quality = quality;
        const res = await fetch("/api/progress/record", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload)
        });
        const data = await res.json();
        if (data && data.ok && !data.guest) {
            const coinEl = document.getElementById("globalCoins");
            const streakEl = document.getElementById("globalStreak");
            const xpEl = document.getElementById("sidebarXpMeta");
            const goalText = document.getElementById("dailyGoalText");
            const goalFill = document.getElementById("dailyGoalFill");
            if (coinEl && data.coins !== undefined) coinEl.textContent = data.coins;
            if (streakEl && data.streak !== undefined) streakEl.textContent = data.streak;
            if (xpEl && data.level !== undefined) xpEl.textContent = `Cấp ${data.level} • ${data.xp} XP`;
            if (goalText && data.today_practiced !== undefined) goalText.textContent = `${data.today_practiced} / ${data.daily_goal} lượt`;
            if (goalFill && data.goal_pct !== undefined) goalFill.style.width = `${data.goal_pct}%`;
            showXpToast(`+${data.xp_delta} XP • +${data.coins_delta} Xu`);
        }
    } catch (err) {
        console.warn("Progress sync skipped:", err);
    }
}
