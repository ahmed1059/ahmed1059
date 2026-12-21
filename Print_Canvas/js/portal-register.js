/* تسجيل ذاتي عام — بلا تخزين محلي في المتصفح وبلا هوية وطنية. */
(function () {
  "use strict";

  var EASTERN = "٠١٢٣٤٥٦٧٨٩";
  var WESTERN = "0123456789";
  var PERSIAN = "۰۱۲۳۴۵۶۷۸۹";
  var catalog = {
    grades: [],
    classes: [],
    subjects: [],
    committees: []
  };

  function toEastern(value) {
    return String(value == null ? "" : value).replace(/\d/g, function (ch) {
      return EASTERN.charAt(Number(ch));
    });
  }

  function westernDigits(value) {
    var text = String(value == null ? "" : value);
    var out = "";
    var i;
    var ch;
    var idx;
    for (i = 0; i < text.length; i += 1) {
      ch = text.charAt(i);
      idx = EASTERN.indexOf(ch);
      if (idx >= 0) {
        out += WESTERN.charAt(idx);
        continue;
      }
      idx = PERSIAN.indexOf(ch);
      if (idx >= 0) {
        out += WESTERN.charAt(idx);
        continue;
      }
      out += ch;
    }
    return out;
  }

  function statusLookupUrl(receipt) {
    var text = String(receipt || "").trim();
    if (text.slice(0, 4) === "acc_") {
      return "/api/accounts/status?receipt=" + encodeURIComponent(text);
    }
    return "/api/portal/register/status?receipt=" + encodeURIComponent(text);
  }

  function showMessage(text, ok) {
    var node = document.getElementById("register-message");
    if (!node) {
      return;
    }
    node.textContent = toEastern(text || "");
    node.style.color = ok ? "#0b5e56" : "#9f1239";
  }

  function showReceipt(receipt, statusAr) {
    var node = document.getElementById("register-receipt");
    if (!node) {
      return;
    }
    if (!receipt) {
      node.hidden = true;
      node.textContent = "";
      return;
    }
    node.hidden = false;
    node.textContent = "رمز المتابعة: " + receipt + " — " + toEastern(statusAr || "");
  }

  function fillSelect(select, items, blank) {
    if (!select) {
      return;
    }
    select.textContent = "";
    if (blank) {
      var empty = document.createElement("option");
      empty.value = "";
      empty.textContent = blank;
      select.appendChild(empty);
    }
    items.forEach(function (item) {
      var option = document.createElement("option");
      option.value = item;
      option.textContent = item;
      select.appendChild(option);
    });
  }

  function fillChecks(host, items, name, valueKey, labelKey) {
    if (!host) {
      return;
    }
    host.textContent = "";
    items.forEach(function (item) {
      var value = valueKey ? item[valueKey] : item;
      var labelText = labelKey ? item[labelKey] : item;
      var label = document.createElement("label");
      label.className = "reg-check";
      var input = document.createElement("input");
      input.type = "checkbox";
      input.name = name;
      input.value = value;
      label.appendChild(input);
      label.appendChild(document.createTextNode(" " + labelText));
      host.appendChild(label);
    });
  }

  function checkedValues(root, name) {
    var out = [];
    Array.prototype.forEach.call(root.querySelectorAll('input[name="' + name + '"]:checked'), function (input) {
      out.push(input.value);
    });
    return out;
  }

  function readForm(form) {
    var payload = {};
    Array.prototype.forEach.call(form.elements, function (el) {
      if (!el.name || el.type === "checkbox") {
        return;
      }
      payload[el.name] = westernDigits(el.value || "").trim();
    });
    return payload;
  }

  function postJson(url, payload, token) {
    var headers = { "Content-Type": "application/json", Accept: "application/json" };
    if (token) {
      headers["X-Session-Token"] = token;
    }
    return fetch(url, {
      method: "POST",
      headers: headers,
      body: JSON.stringify(payload)
    }).then(function (response) {
      return response.json().then(function (body) {
        return { ok: response.ok, status: response.status, body: body || {} };
      });
    });
  }

  function detail(body) {
    if (!body) {
      return "تعذر إتمام الطلب.";
    }
    if (typeof body.detail === "string") {
      return body.detail;
    }
    return body.status_ar || "تعذر إتمام الطلب.";
  }

  function applyCatalog(data) {
    catalog = data || catalog;
    fillSelect(document.getElementById("student-grade"), catalog.grades || [], "اختر الصف");
    fillSelect(document.getElementById("student-class"), catalog.classes || [], "اختر الفصل");
    fillSelect(document.getElementById("teacher-specialty"), catalog.subjects || catalog.specialties || [], "اختر التخصص");
    fillChecks(document.getElementById("teacher-subjects"), catalog.subjects || [], "subjects");
    fillChecks(document.getElementById("teacher-grades"), catalog.grades || [], "grades");
    fillChecks(document.getElementById("teacher-classes"), catalog.classes || [], "classes");
    fillChecks(document.getElementById("teacher-committees"), catalog.committees || [], "committees", "key", "label");
  }

  fetch("/api/portal/register/options", { headers: { Accept: "application/json" }, cache: "no-store" })
    .then(function (response) {
      return response.json();
    })
    .then(applyCatalog)
    .catch(function () {
      showMessage("تعذر تحميل الخيارات المغلقة.", false);
    });

  Array.prototype.forEach.call(document.querySelectorAll(".portal-gate-tab"), function (tab) {
    tab.addEventListener("click", function () {
      var gate = tab.getAttribute("data-gate");
      Array.prototype.forEach.call(document.querySelectorAll(".portal-gate-tab"), function (node) {
        var on = node === tab;
        node.classList.toggle("is-active", on);
        node.setAttribute("aria-selected", on ? "true" : "false");
      });
      Array.prototype.forEach.call(document.querySelectorAll("[data-gate-panel]"), function (panel) {
        panel.classList.toggle("is-active", panel.getAttribute("data-gate-panel") === gate);
      });
    });
  });

  var studentForm = document.getElementById("student-form");
  if (studentForm) {
    studentForm.addEventListener("submit", function (event) {
      event.preventDefault();
      var payload = readForm(studentForm);
      payload.guardian_consent = document.getElementById("student-consent").checked;
      postJson("/api/portal/register/student", payload)
        .then(function (result) {
          if (!result.ok) {
            showMessage(detail(result.body), false);
            return;
          }
          showMessage(result.body.status_ar || "أُرسل الطلب.", true);
          showReceipt(result.body.follow_code || result.body.receipt, result.body.status_ar);
          var statusInput = document.getElementById("status-receipt");
          if (statusInput && (result.body.follow_code || result.body.receipt)) {
            statusInput.value = result.body.follow_code || result.body.receipt;
          }
        })
        .catch(function () {
          showMessage("تعذر الاتصال.", false);
        });
    });
  }

  var teacherForm = document.getElementById("teacher-form");
  if (teacherForm) {
    teacherForm.addEventListener("submit", function (event) {
      event.preventDefault();
      var payload = readForm(teacherForm);
      payload.subjects = checkedValues(teacherForm, "subjects");
      payload.grades = checkedValues(teacherForm, "grades");
      payload.classes = checkedValues(teacherForm, "classes");
      payload.committees = checkedValues(teacherForm, "committees");
      payload.privacy_ack = document.getElementById("teacher-privacy").checked;
      postJson("/api/portal/register/teacher", payload)
        .then(function (result) {
          if (!result.ok) {
            showMessage(detail(result.body), false);
            return;
          }
          showMessage(result.body.status_ar || "أُرسل الطلب.", true);
          showReceipt(result.body.follow_code || result.body.receipt, result.body.status_ar);
        })
        .catch(function () {
          showMessage("تعذر الاتصال.", false);
        });
    });
  }

  var statusForm = document.getElementById("status-form");
  if (statusForm) {
    statusForm.addEventListener("submit", function (event) {
      event.preventDefault();
      var receipt = westernDigits(document.getElementById("status-receipt").value || "").trim();
      fetch(statusLookupUrl(receipt), {
        headers: { Accept: "application/json" },
        cache: "no-store"
      })
        .then(function (response) {
          return response.json();
        })
        .then(function (body) {
          showMessage(body.status_ar || "غير متاح", true);
          showReceipt(receipt, body.status_ar);
        })
        .catch(function () {
          showMessage("تعذر الاتصال.", false);
        });
    });
  }

  var accountForm = document.getElementById("account-form");
  if (accountForm) {
    accountForm.addEventListener("submit", function (event) {
      event.preventDefault();
      var consent = document.getElementById("account-consent");
      postJson("/api/accounts/register", {
        official_email: String(document.getElementById("account-email").value || "").trim(),
        consent: !!(consent && consent.checked)
      })
        .then(function (result) {
          if (!result.ok) {
            showMessage(detail(result.body), false);
            return;
          }
          showMessage(result.body.status_ar || "أُرسل الطلب وهو معلّق حتى اعتماد المدير.", true);
          showReceipt(result.body.follow_code || result.body.receipt, result.body.status_ar);
        })
        .catch(function () {
          showMessage("تعذر الاتصال.", false);
        });
    });
  }

  var activateToken = "";
  var activateForm = document.getElementById("activate-form");
  if (activateForm) {
    activateForm.addEventListener("submit", function (event) {
      event.preventDefault();
      var loginId = (document.getElementById("activate-login").value || "").trim();
      var code = westernDigits(document.getElementById("activate-code").value || "").trim().toUpperCase();
      var pwdBox = document.getElementById("activate-password-fields");
      var password = document.getElementById("activate-password");
      var confirm = document.getElementById("activate-password-confirm");
      if (activateToken && pwdBox && !pwdBox.hidden) {
        postJson("/api/accounts/password", {
          password: password ? password.value : "",
          confirm: confirm ? confirm.value : "",
          activation_code: code
        }, activateToken)
          .then(function (result) {
            if (!result.ok) {
              showMessage(detail(result.body), false);
              return;
            }
            showMessage("عُيّنت كلمة المرور. يمكن الدخول بالبريد أو الوسم.", true);
            activateToken = "";
          })
          .catch(function () {
            showMessage("تعذر الاتصال.", false);
          });
        return;
      }
      postJson("/api/accounts/activate", { login_id: loginId, activation_code: code })
        .then(function (result) {
          if (!result.ok) {
            showMessage(detail(result.body), false);
            return;
          }
          activateToken = result.body.token || "";
          if (pwdBox) {
            pwdBox.hidden = false;
          }
          showMessage("الرمز صحيح. عيّن كلمة مرور خاصة بك الآن.", true);
        })
        .catch(function () {
          showMessage("تعذر الاتصال.", false);
        });
    });
  }

  var guardianBtn = document.getElementById("guardian-confirm");
  if (guardianBtn) {
    guardianBtn.addEventListener("click", function () {
      var receipt = westernDigits(document.getElementById("status-receipt").value || "").trim();
      var code = westernDigits(document.getElementById("guardian-code").value || "").trim();
      postJson("/api/portal/register/guardian", { receipt: receipt, join_code: code })
        .then(function (result) {
          if (!result.ok) {
            showMessage(detail(result.body), false);
            return;
          }
          showMessage(result.body.status_ar || "تم التأكيد.", true);
          showReceipt(receipt, result.body.status_ar);
        })
        .catch(function () {
          showMessage("تعذر الاتصال.", false);
        });
    });
  }
})();
