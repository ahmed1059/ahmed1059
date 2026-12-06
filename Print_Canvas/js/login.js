var pendingPerson = null;

function armMaskedSecret(input) {
    if (!input) {
        return;
    }
    input.setAttribute("type", "text");
    input.setAttribute("name", "access-key");
    input.setAttribute("autocomplete", "off");
    input.setAttribute("autocorrect", "off");
    input.setAttribute("autocapitalize", "off");
    input.setAttribute("spellcheck", "false");
    input.style.setProperty("-webkit-text-security", "disc");
    input.style.setProperty("text-security", "disc");
    function unlock() {
        input.readOnly = false;
    }
    input.addEventListener("focus", unlock);
    input.addEventListener("pointerdown", unlock);
    if (window.MutationObserver) {
        var guard = new MutationObserver(function () {
            if (input.getAttribute("type") !== "text") {
                input.setAttribute("type", "text");
            }
        });
        guard.observe(input, { attributes: true, attributeFilter: ["type"] });
    }
}

document.querySelectorAll(".password-masked").forEach(armMaskedSecret);

if (window.NationalIdMask && document.getElementById("national-id")) {
    window.NationalIdMask.arm(document.getElementById("national-id"), {
        realName: "national_id_real",
        tail: 3
    });
}

function readNationalId() {
    var input = document.getElementById("national-id");
    if (input && typeof input._nidGet === "function") {
        return input._nidGet();
    }
    return cleanId(input && input.value);
}

(function () {
    var params = new URLSearchParams(window.location.search);
    if (params.get("reason") === "expired") {
        var node = document.getElementById("login-message");
        if (node) {
            node.textContent = "انتهت الجلسة، يرجى تسجيل الدخول";
        }
    }
})();

function cleanId(value) {
    if (window.NationalIdMask && typeof window.NationalIdMask.digitsOnly === "function") {
        return window.NationalIdMask.digitsOnly(value);
    }
    var EASTERN = "٠١٢٣٤٥٦٧٨٩";
    var EASTERN_EXT = "۰۱۲۳۴۵۶۷۸۹";
    var text = String(value || "");
    var out = "";
    for (var i = 0; i < text.length; i += 1) {
        var ch = text.charAt(i);
        var east = EASTERN.indexOf(ch);
        var ext = EASTERN_EXT.indexOf(ch);
        if (east >= 0) {
            out += String(east);
        } else if (ext >= 0) {
            out += String(ext);
        } else if (ch >= "0" && ch <= "9") {
            out += ch;
        }
    }
    return out;
}

var LOGIN_TECH_PATTERN = /[A-Z][A-Z0-9]*_[A-Z0-9_]+|Publish|Secrets|HMAC/;

function friendlyLoginMessage(text, fallback) {
    var value = String(text || "");
    if (!value) {
        return fallback || "";
    }
    if (LOGIN_TECH_PATTERN.test(value)) {
        console.warn("[login]", value);
        return fallback || "الدخول غير متاح حالياً. تواصل مع مدير النظام.";
    }
    return value;
}
window.friendlyLoginMessage = friendlyLoginMessage;

function ownerIdentityDigits() {
    if (pendingPerson && pendingPerson.id) {
        return cleanId(pendingPerson.id);
    }
    return cleanId(readNationalId());
}

function setPasswordSaveEnabled(enabled) {
    var button = document.getElementById("password-change-save");
    if (!button) {
        return;
    }
    button.disabled = !enabled;
    button.setAttribute("aria-disabled", enabled ? "false" : "true");
}

function passwordChangeIsReady(next, again, current) {
    var identity = ownerIdentityDigits();
    var nextDigits = cleanId(next);
    if (!next || next.length < 8) {
        return false;
    }
    if (!again || next !== again) {
        return false;
    }
    if (current && next === current) {
        return false;
    }
    if (identity && (next === identity || nextDigits === identity)) {
        return false;
    }
    return true;
}

function updatePasswordMatchHint() {
    var hint = document.getElementById("password-match-hint");
    var nextEl = document.getElementById("new-key");
    var againEl = document.getElementById("new-key-again");
    var currentEl = document.getElementById("current-key");
    if (!nextEl || !againEl) {
        return;
    }
    var next = String(nextEl.value || "");
    var again = String(againEl.value || "");
    var current = currentEl ? String(currentEl.value || "") : "";
    var identity = ownerIdentityDigits();
    var nextDigits = cleanId(next);
    var ready = passwordChangeIsReady(next, again, current);
    setPasswordSaveEnabled(ready);
    if (!hint) {
        return;
    }
    if (!next && !again) {
        hint.textContent = "";
        return;
    }
    if (next.length > 0 && next.length < 8) {
        hint.textContent = "كلمة المرور الجديدة أقصر من ٨ أحرف.";
        hint.style.color = "#8a1f1f";
        return;
    }
    if (identity && (next === identity || nextDigits === identity)) {
        hint.textContent = "الكلمة الجديدة لا يجوز أن تساوي رقم الهوية.";
        hint.style.color = "#8a1f1f";
        return;
    }
    if (current && next === current) {
        hint.textContent = "الكلمة الجديدة يجب أن تختلف عن الحالية.";
        hint.style.color = "#8a1f1f";
        return;
    }
    if (!again) {
        hint.textContent = "أعد كتابة الكلمة الجديدة للتأكيد.";
        hint.style.color = "#5c675f";
        return;
    }
    if (next === again) {
        hint.textContent = "الكلمتان متطابقتان.";
        hint.style.color = "#0b5e56";
        return;
    }
    hint.textContent = "الكلمتان غير متطابقتين.";
    hint.style.color = "#8a1f1f";
}

function showPasswordChange(person) {
    pendingPerson = person;
    var panel = document.getElementById("password-change");
    var gate = document.querySelector(".portal-gate");
    var name = document.getElementById("password-change-name");
    var message = document.getElementById("password-change-message");
    if (name) {
        name.textContent = person.name || "";
    }
    if (message) {
        message.textContent = "";
    }
    ["current-key", "new-key", "new-key-again"].forEach(function (id) {
        var node = document.getElementById(id);
        if (node) {
            node.value = "";
        }
    });
    if (gate) {
        gate.hidden = true;
    }
    document.body.classList.add("is-password-change");
    if (panel) {
        panel.hidden = false;
        try {
            panel.scrollIntoView({ block: "center", behavior: "smooth" });
        } catch (ignore) {
            /* ignore */
        }
    }
    updatePasswordMatchHint();
    window.setTimeout(function () {
        var currentEl = document.getElementById("current-key");
        if (currentEl) {
            currentEl.focus();
        }
    }, 80);
}

function saveOwnPassword() {
    var message = document.getElementById("password-change-message");
    var currentEl = document.getElementById("current-key");
    var current = currentEl ? currentEl.value : "";
    var next = document.getElementById("new-key").value;
    var again = document.getElementById("new-key-again").value;
    if (!pendingPerson || !pendingPerson.token) {
        message.textContent = "أعد الدخول ثم عيّن كلمة المرور.";
        message.style.color = "#8a1f1f";
        return;
    }
    if (!current) {
        message.textContent = "أدخل كلمة المرور الحالية للتأكيد.";
        message.style.color = "#8a1f1f";
        return;
    }
    if (next.length < 8) {
        message.textContent = "كلمة المرور لا تقل عن ٨ أحرف.";
        message.style.color = "#8a1f1f";
        updatePasswordMatchHint();
        return;
    }
    if (next !== again) {
        message.textContent = "كلمتا المرور غير متطابقتين — صحّح التأكيد قبل الحفظ.";
        message.style.color = "#8a1f1f";
        updatePasswordMatchHint();
        return;
    }
    if (!passwordChangeIsReady(next, again, current)) {
        message.textContent = "أكمل التأكيد: الكلمتان متطابقتان، ≥٨ أحرف، ومختلفتان عن الهوية والحالية.";
        message.style.color = "#8a1f1f";
        updatePasswordMatchHint();
        return;
    }
    message.textContent = "جارٍ حفظ كلمة المرور...";
    message.style.color = "#0b5e56";
    setPasswordSaveEnabled(false);
    fetch("/api/session/password", {
        method: "POST",
        headers: {
            "Content-Type": "application/json",
            "X-Session-Token": pendingPerson.token
        },
        body: JSON.stringify({
            current_password: current,
            password: next,
            confirm: again
        })
    }).then(function (response) {
        return response.json().then(function (payload) {
            if (!response.ok) {
                var detail = payload && payload.detail;
                throw new Error(friendlyLoginMessage(typeof detail === "string" ? detail : "", "تعذر حفظ كلمة المرور"));
            }
            return payload;
        });
    }).then(function (payload) {
        var person = pendingPerson;
        if (payload && payload.token) {
            person.token = payload.token;
            pendingPerson.token = payload.token;
        }
        message.style.color = "#0b5e56";
        message.textContent =
            "تم حفظ الكلمة الجديدة. أي دخول لاحق يكون بالكلمة الجديدة فقط — وليس برقم الهوية.";
        window.setTimeout(function () {
            if (person.roles && person.roles.length > 1) {
                var pwdPanel = document.getElementById("password-change");
                if (pwdPanel) {
                    pwdPanel.hidden = true;
                }
                document.body.classList.remove("is-password-change");
                var gate = document.querySelector(".portal-gate");
                if (gate) {
                    gate.hidden = false;
                }
                var form = document.getElementById("login-form");
                if (form) {
                    form.hidden = false;
                }
                showRoles(person);
                return;
            }
            enterSession(person, (person.roles && person.roles[0]) || person.role || "منسوب");
        }, 1400);
    }).catch(function (error) {
        message.style.color = "#8a1f1f";
        message.textContent = error.message || "تعذر حفظ كلمة المرور";
        updatePasswordMatchHint();
    });
}

function chooseRole(person, role) {
    fetch("/api/session/role", {
        method: "POST",
        headers: {
            "Content-Type": "application/json",
            "X-Session-Token": person.token || ""
        },
        body: JSON.stringify({ role: role })
    }).then(function (response) {
        return response.json().then(function (payload) {
            if (!response.ok) {
                var detail = payload && payload.detail;
                throw new Error(friendlyLoginMessage(typeof detail === "string" ? detail : "", "تعذر تثبيت الدور"));
            }
            enterSession(person, role);
        });
    }).catch(function (error) {
        var message = document.getElementById("login-message");
        if (message) {
            message.textContent = error.message || "تعذر تثبيت الدور";
        }
    });
}

function enterSession(person, role) {
    sessionStorage.setItem("sessionUser", JSON.stringify({
        id: person.id,
        name: person.name,
        role: role,
        roles: person.roles,
        token: person.token || ""
    }));
    window.location.href = "app-journey.html#view-desk";
}

function showRoles(person) {
    pendingPerson = person;
    var panel = document.getElementById("role-choice");
    var actions = document.getElementById("role-choice-actions");
    document.getElementById("role-choice-name").textContent = person.name;
    actions.innerHTML = "";
    person.roles.forEach(function (role) {
        var button = document.createElement("button");
        button.type = "button";
        button.className = "btn-unified-primary";
        button.textContent = "دخول كـ: " + role;
        button.addEventListener("click", function () {
            chooseRole(person, role);
        });
        actions.appendChild(button);
    });
    panel.hidden = false;
}

document.getElementById("login-form").addEventListener("submit", function (event) {
    event.preventDefault();
    var message = document.getElementById("login-message");
    var identity = readNationalId();
    var password = document.getElementById("access-key").value;
    document.getElementById("role-choice").hidden = true;
    if (!identity || !password) {
        message.textContent = "رقم السجل المدني وكلمة المرور مطلوبان.";
        return;
    }
    message.textContent = "";
    fetch("/api/login", {
        method: "POST",
        headers: { "Content-Type": "application/json; charset=utf-8" },
        credentials: "same-origin",
        body: JSON.stringify({
            national_id: identity,
            password: password
        })
    }).then(function (response) {
        return response.json().then(function (payload) {
            if (!response.ok) {
                throw new Error(friendlyLoginMessage(typeof payload.detail === "string" ? payload.detail : "", "تعذر الدخول"));
            }
            return payload;
        });
    }).then(function (user) {
        var person = {
            id: user.id,
            name: user.name,
            roles: user.roles && user.roles.length ? user.roles : [user.role || "منسوب"],
            token: user.token
        };
        if (user.must_change_password) {
            showPasswordChange(person);
            return;
        }
        if (person.roles.length <= 1) {
            enterSession(person, person.roles[0] || "منسوب");
            return;
        }
        showRoles(person);
    }).catch(function (error) {
        message.textContent = error.message || "تعذر الدخول";
    });
});

Promise.all([
    fetch("/api/trial-launch", { cache: "no-store" }).then(function (response) {
        return response.ok ? response.json() : null;
    }).catch(function () { return null; }),
    fetch("/health", { cache: "no-store" }).then(function (response) {
        return response.ok ? response.json() : null;
    }).catch(function () { return null; })
]).then(function (pair) {
    var trial = pair[0];
    var health = pair[1] || {};
    var banner = document.getElementById("trial-banner");
    if (!banner) {
        return;
    }
    if (health.owner_env_ready === false) {
        console.warn("[login] كلمة المالك المخصّصة غير مربوطة بعد. للإقلاع المؤقت: ادخل برقم الهوية ككلمة مرور ثم غيّرها فوراً. للتثبيت: اربط OWNER_ADMIN_PASSWORD (≥٨) مع OWNER_NATIONAL_ID ثم Publish. المنسوبون: SAAD_TRIAL_PASSWORD.");
    }
    if (health.session_hmac_configured === false) {
        console.warn("[login] توقيع الجلسة غير جاهز. عيّن PORTAL_HMAC_SECRET (≥٨) في Apps → Secrets أو تأكد من أسرار المالك ثم Publish.");
    }
    if (!trial || !trial.enabled) {
        return;
    }
    console.warn("[login] وضع التجربة: المالك يدخل بكلمة INITIAL_ADMIN_PASSWORD لا كلمة التجربة.");
    banner.hidden = false;
    banner.textContent = "وضع التجربة: بعد أول دخول تُعيَّن كلمة مرور خاصة بك.";
});

(function () {
    var splash = document.getElementById("opening-splash");
    var slides = Array.prototype.slice.call(document.querySelectorAll(".opening-slide"));
    var dots = Array.prototype.slice.call(document.querySelectorAll(".opening-dot"));
    var index = 0;
    var timer = 0;

    function show(next) {
        if (!slides.length) {
            return;
        }
        index = (next + slides.length) % slides.length;
        slides.forEach(function (slide, item) {
            slide.classList.toggle("is-active", item === index);
        });
        dots.forEach(function (dot, item) {
            dot.classList.toggle("is-active", item === index);
        });
    }

    function arm() {
        window.clearInterval(timer);
        if (slides.length < 2 || window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
            return;
        }
        timer = window.setInterval(function () {
            show(index + 1);
        }, 7000);
    }

    if (splash) {
        var closeSplash = function () {
            splash.classList.add("is-gone");
            window.setTimeout(function () {
                splash.hidden = true;
            }, 480);
        };
        splash.addEventListener("click", closeSplash);
        var delay = window.matchMedia("(prefers-reduced-motion: reduce)").matches ? 200 : 1700;
        window.setTimeout(closeSplash, delay);
    }

    Array.prototype.forEach.call(document.querySelectorAll("[data-slide]"), function (button) {
        button.addEventListener("click", function () {
            show(index + Number(button.getAttribute("data-slide")));
            arm();
        });
    });
    dots.forEach(function (dot, item) {
        dot.addEventListener("click", function () {
            show(item);
            arm();
        });
    });
    show(0);
    arm();
})();

document.getElementById("password-change-save").addEventListener("click", saveOwnPassword);
document.getElementById("password-change-back").addEventListener("click", function () {
    var panel = document.getElementById("password-change");
    var gate = document.querySelector(".portal-gate");
    pendingPerson = null;
    ["current-key", "new-key", "new-key-again"].forEach(function (id) {
        var node = document.getElementById(id);
        if (node) {
            node.value = "";
        }
    });
    if (panel) {
        panel.hidden = true;
    }
    document.body.classList.remove("is-password-change");
    if (gate) {
        gate.hidden = false;
    }
    var key = document.getElementById("access-key");
    if (key) {
        key.value = "";
        key.focus();
    }
});
["current-key", "new-key", "new-key-again"].forEach(function (id) {
    var node = document.getElementById(id);
    if (!node) {
        return;
    }
    node.addEventListener("input", updatePasswordMatchHint);
    node.addEventListener("keyup", updatePasswordMatchHint);
});
setPasswordSaveEnabled(false);

(function () {
    var params = new URLSearchParams(window.location.search);
    if (params.get("change") !== "1") {
        return;
    }
    var stored = null;
    try {
        stored = JSON.parse(sessionStorage.getItem("sessionUser") || "null");
    } catch (error) {
        stored = null;
    }
    if (!stored || !stored.token) {
        return;
    }
    fetch("/api/session", {
        headers: { "X-Session-Token": stored.token },
        cache: "no-store"
    }).then(function (response) {
        return response.ok ? response.json() : null;
    }).then(function (user) {
        if (!user || !user.must_change_password) {
            return;
        }
        showPasswordChange({
            id: user.id,
            name: user.name,
            role: user.role,
            roles: [user.role || "منسوب"],
            token: stored.token
        });
    }).catch(function () {});
})();
