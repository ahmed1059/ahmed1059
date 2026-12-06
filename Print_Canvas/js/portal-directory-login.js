/* دخول الطالب بالبريد الوزاري. يسبق معالج الجوال على مرحلة الالتقاط. */
(function () {
  "use strict";

  var TOKEN_KEY = "portalSession";
  var EASTERN = "٠١٢٣٤٥٦٧٨٩";
  var WESTERN = "0123456789";
  var CLAIM_LEAD =
    "البريد الوزاري وكلمة المرور. رقم الجوال هو الرقم المحفوظ مع هذا البريد، ويُستخدم عند تعيين كلمة المرور أول مرة فقط.";
  var LOGIN_LEAD = "البريد الوزاري وكلمة المرور.";
  var mode = "claim";
  var lookupTimer = 0;

  function mobileDigits(value) {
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

  function applyMode(next) {
    mode = next === "login" ? "login" : "claim";
    Array.prototype.forEach.call(document.querySelectorAll("[data-claim-only]"), function (node) {
      node.hidden = mode === "login";
    });
    var lead = document.getElementById("student-gate-lead");
    if (lead) {
      lead.textContent = mode === "login" ? LOGIN_LEAD : CLAIM_LEAD;
    }
    if (mode === "login") {
      var mobile = document.getElementById("student-mobile");
      var confirm = document.getElementById("student-password-confirm");
      if (mobile) {
        mobile.value = "";
      }
      if (confirm) {
        confirm.value = "";
      }
    }
  }

  function readMode(mailbox) {
    return fetch("/api/portal/account/mode", {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
      body: JSON.stringify({ email: mailbox })
    })
      .then(function (response) {
        return response.json().then(function (payload) {
          if (!response.ok) {
            throw new Error("mode");
          }
          return payload && payload.mode === "login" ? "login" : "claim";
        });
      })
      .then(function (next) {
        applyMode(next);
        return next;
      })
      .catch(function () {
        return mode;
      });
  }

  var form = document.getElementById("student-login-form");
  if (!form) {
    return;
  }

  var mailboxInput = document.getElementById("student-mailbox");
  if (mailboxInput) {
    mailboxInput.addEventListener("input", function () {
      window.clearTimeout(lookupTimer);
      var mailbox = (mailboxInput.value || "").trim();
      if (!mailbox) {
        applyMode("claim");
        return;
      }
      lookupTimer = window.setTimeout(function () {
        readMode(mailbox);
      }, 250);
    });
    mailboxInput.addEventListener("blur", function () {
      var mailbox = (mailboxInput.value || "").trim();
      if (mailbox) {
        readMode(mailbox);
      }
    });
  }

  form.addEventListener(
    "submit",
    function (event) {
      event.preventDefault();
      event.stopPropagation();
      event.stopImmediatePropagation();
      var message = document.getElementById("student-login-message");
      var mailbox = (document.getElementById("student-mailbox").value || "").trim();
      var password = document.getElementById("student-password").value || "";
      if (message) {
        message.textContent = "جارٍ التحقق…";
      }
      readMode(mailbox).then(function (next) {
        var url;
        var body;
        if (next === "login") {
          url = "/api/portal/login/password";
          body = { email: mailbox, password: password };
        } else {
          url = "/api/portal/account/claim";
          body = {
            email: mailbox,
            mobile: mobileDigits(document.getElementById("student-mobile").value || ""),
            password: password,
            confirm: document.getElementById("student-password-confirm").value || ""
          };
        }
        return fetch(url, {
          method: "POST",
          headers: { "Content-Type": "application/json", Accept: "application/json" },
          body: JSON.stringify(body)
        });
      })
        .then(function (response) {
          return response.json().then(function (payload) {
            if (!response.ok) {
              var detail =
                payload && typeof payload.detail === "string"
                  ? payload.detail
                  : "بيانات الدخول غير صحيحة.";
              throw new Error(detail);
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
              expires_at: payload.expires_at
            })
          );
          window.location.href = payload.redirect || "portal-student.html";
        })
        .catch(function (error) {
          if (message) {
            message.textContent = error.message || "بيانات الدخول غير صحيحة.";
          }
        });
    },
    true
  );
})();
