/* دخول المنسوب بالبريد الرسمي أو رمز التفعيل — بلا تخزين محلي للبيانات. */
(function () {
  "use strict";

  var activateToken = "";
  var form = document.getElementById("account-login-form");
  if (!form) {
    return;
  }

  function messageNode() {
    return document.getElementById("account-login-message");
  }

  function show(text, ok) {
    var node = messageNode();
    if (!node) {
      return;
    }
    node.textContent = text || "";
    node.style.color = ok ? "#0b5e56" : "#8a1f1f";
  }

  function enter(user) {
    var person = {
      id: user.id,
      name: user.name || "",
      roles: user.roles && user.roles.length ? user.roles : [user.role || "منسوب"],
      token: user.token || ""
    };
    if (typeof window.enterSession === "function") {
      window.enterSession(person, person.roles[0] || "منسوب");
      return;
    }
    sessionStorage.setItem(
      "sessionUser",
      JSON.stringify({
        id: person.id,
        name: person.name,
        role: person.roles[0] || "منسوب",
        roles: person.roles,
        token: person.token
      })
    );
    window.location.href = "app-journey.html#view-desk";
  }

  function post(url, payload, token) {
    var headers = { "Content-Type": "application/json; charset=utf-8", Accept: "application/json" };
    if (token) {
      headers["X-Session-Token"] = token;
    }
    return fetch(url, {
      method: "POST",
      headers: headers,
      credentials: "same-origin",
      body: JSON.stringify(payload)
    }).then(function (response) {
      return response.json().then(function (body) {
        if (!response.ok) {
          var detail = body && typeof body.detail === "string" ? body.detail : "تعذر الدخول";
          throw new Error(detail);
        }
        return body;
      });
    });
  }

  var registerForm = document.getElementById("account-register-form");
  if (registerForm) {
    registerForm.addEventListener("submit", function (event) {
      event.preventDefault();
      var email = String(document.getElementById("account-register-email").value || "").trim();
      var consent = document.getElementById("account-register-consent");
      var box = document.getElementById("account-register-message");
      var receipt = document.getElementById("account-register-receipt");
      function note(text, ok) {
        if (!box) {
          return;
        }
        box.textContent = text || "";
        box.style.color = ok ? "#0b5e56" : "#8a1f1f";
      }
      show("", true);
      post("/api/accounts/register", {
        official_email: email,
        consent: !!(consent && consent.checked)
      })
        .then(function (body) {
          note(body.status_ar || "أُرسل الطلب وهو معلّق حتى اعتماد المدير.", true);
          if (receipt) {
            var code = body.follow_code || body.receipt || "";
            receipt.hidden = !code;
            receipt.textContent = code ? "رمز المتابعة: " + code : "";
          }
        })
        .catch(function (error) {
          note(error.message || "تعذر إرسال الطلب", false);
        });
    });
  }

  form.addEventListener("submit", function (event) {
    event.preventDefault();
    var loginId = String(document.getElementById("account-login-id").value || "").trim();
    var secret = String(document.getElementById("account-login-secret").value || "");
    var pwdBox = document.getElementById("account-login-password-fields");
    var next = document.getElementById("account-login-new");
    var again = document.getElementById("account-login-new-again");
    if (!loginId || !secret) {
      show("البريد أو الوسم ورمز الدخول مطلوبان.", false);
      return;
    }
    if (activateToken && pwdBox && !pwdBox.hidden) {
      var chosen = next ? next.value : "";
      if (chosen && chosen.trim().toLowerCase() === loginId.trim().toLowerCase()) {
        show("كلمة المرور لا تكون البريد.", false);
        return;
      }
      post(
        "/api/accounts/password",
        {
          password: chosen,
          confirm: again ? again.value : "",
          activation_code: secret
        },
        activateToken
      )
        .then(function (user) {
          activateToken = "";
          enter(user);
        })
        .catch(function (error) {
          show(error.message || "تعذر تعيين كلمة المرور", false);
        });
      return;
    }
    var looksLikeCode = /^[A-Z0-9]{8}$/i.test(secret.trim());
    var url = looksLikeCode ? "/api/accounts/activate" : "/api/accounts/login";
    var payload = looksLikeCode
      ? { login_id: loginId, activation_code: secret.trim().toUpperCase() }
      : { login_id: loginId, password: secret };
    post(url, payload)
      .then(function (user) {
        if (user.must_set_password || user.must_change_password) {
          activateToken = user.token || "";
          if (pwdBox) {
            pwdBox.hidden = false;
          }
          show("عيّن كلمة مرور خاصة بك. لا تطابق البريد.", true);
          return;
        }
        enter(user);
      })
      .catch(function (error) {
        show(error.message || "تعذر الدخول", false);
      });
  });
})();
