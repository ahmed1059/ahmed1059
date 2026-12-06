/* تبويبات دخول البوابة: طالب / ولي أمر — مستقل عن دخول المنسوبين */
(function () {
  "use strict";

  var TOKEN_KEY = "portalSession";
  var EASTERN = "٠١٢٣٤٥٦٧٨٩";
  var WESTERN = "0123456789";

  function westernDigits(value) {
    var text = String(value || "");
    var out = "";
    for (var i = 0; i < text.length; i += 1) {
      var ch = text.charAt(i);
      var idx = EASTERN.indexOf(ch);
      if (idx >= 0) {
        out += WESTERN.charAt(idx);
      } else if (WESTERN.indexOf(ch) >= 0) {
        out += ch;
      }
    }
    return out;
  }

  function friendly(text, fallback) {
    return typeof window.friendlyLoginMessage === "function"
      ? window.friendlyLoginMessage(text, fallback)
      : (text || fallback);
  }

  var tabs = Array.prototype.slice.call(document.querySelectorAll(".portal-gate-tab"));

  function switchGate(gate) {
    tabs.forEach(function (btn) {
      var on = btn.getAttribute("data-gate") === gate;
      btn.classList.toggle("is-active", on);
      btn.setAttribute("aria-selected", on ? "true" : "false");
      btn.setAttribute("tabindex", on ? "0" : "-1");
    });
    Array.prototype.forEach.call(document.querySelectorAll("[data-gate-panel]"), function (panel) {
      panel.classList.toggle("is-active", panel.getAttribute("data-gate-panel") === gate);
    });
  }

  tabs.forEach(function (btn, index) {
    btn.addEventListener("click", function () {
      switchGate(btn.getAttribute("data-gate"));
    });
    // RTL: السهم الأيسر يتقدم إلى التبويب التالي
    btn.addEventListener("keydown", function (event) {
      var step = event.key === "ArrowLeft" ? 1 : event.key === "ArrowRight" ? -1 : 0;
      if (!step) {
        return;
      }
      event.preventDefault();
      var next = tabs[(index + step + tabs.length) % tabs.length];
      switchGate(next.getAttribute("data-gate"));
      next.focus();
    });
  });

  if (window.NationalIdMask && document.getElementById("student-nid")) {
    window.NationalIdMask.arm(document.getElementById("student-nid"), {
      realName: "student_nid_real",
      tail: 3
    });
  }
  if (window.NationalIdMask && document.getElementById("parent-child-nid")) {
    window.NationalIdMask.arm(document.getElementById("parent-child-nid"), {
      realName: "parent_child_nid_real",
      tail: 3
    });
  }

  var studentForm = document.getElementById("student-login-form");
  if (studentForm) {
    studentForm.addEventListener("submit", function (event) {
      event.preventDefault();
      var message = document.getElementById("student-login-message");
      var nidInput = document.getElementById("student-nid");
      var nid =
        nidInput && typeof nidInput._nidGet === "function"
          ? nidInput._nidGet()
          : westernDigits(nidInput && nidInput.value);
      var phone = (document.getElementById("student-guardian-phone").value || "").trim();
      var qr = (document.getElementById("student-qr").value || "").trim();
      if (!nid || !phone) {
        message.textContent = "أدخل الهوية الوطنية وجوال ولي الأمر بالكامل.";
        return;
      }
      message.textContent = "جارٍ التحقق…";
      fetch("/api/portal/login/student", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({
          national_id: nid,
          guardian_phone: phone,
          qr_code: qr
        })
      })
        .then(function (response) {
          return response.json().then(function (payload) {
            if (!response.ok) {
              throw new Error(friendly(typeof payload.detail === "string" ? payload.detail : "", "تعذر دخول الطالب"));
            }
            return payload;
          });
        })
        .then(function (payload) {
          sessionStorage.setItem(
            TOKEN_KEY,
            JSON.stringify({
              token: payload.token,
              actor_type: "student",
              student: payload.student,
              expires_at: payload.expires_at
            })
          );
          window.location.href = payload.redirect || "portal-student.html";
        })
        .catch(function (error) {
          message.textContent = error.message || "تعذر دخول الطالب";
        });
    });
  }

  var parentForm = document.getElementById("parent-login-form");
  if (parentForm) {
    parentForm.addEventListener("submit", function (event) {
      event.preventDefault();
      var message = document.getElementById("parent-login-message");
      var phone = (document.getElementById("parent-phone").value || "").trim();
      var childInput = document.getElementById("parent-child-nid");
      var childNid =
        childInput && typeof childInput._nidGet === "function"
          ? childInput._nidGet()
          : westernDigits(childInput && childInput.value);
      var tail = westernDigits(document.getElementById("parent-child-nid-tail").value).slice(-4);
      if (!phone || !childNid || tail.length !== 4) {
        message.textContent = "أدخل الجوال وهوية الابن وآخر ٤ من هويته.";
        return;
      }
      message.textContent = "جارٍ التحقق…";
      fetch("/api/portal/login/parent", {
        method: "POST",
        headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({
          phone: phone,
          student_national_id: childNid,
          student_nid_tail: tail
        })
      })
        .then(function (response) {
          return response.json().then(function (payload) {
            if (!response.ok) {
              throw new Error(friendly(typeof payload.detail === "string" ? payload.detail : "", "تعذر دخول ولي الأمر"));
            }
            return payload;
          });
        })
        .then(function (payload) {
          sessionStorage.setItem(
            TOKEN_KEY,
            JSON.stringify({
              token: payload.token,
              actor_type: "parent",
              children: payload.children,
              expires_at: payload.expires_at
            })
          );
          window.location.href = payload.redirect || "portal-parent.html";
        })
        .catch(function (error) {
          message.textContent = error.message || "تعذر دخول ولي الأمر";
        });
    });
  }
})();
