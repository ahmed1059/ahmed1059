/* تسجيل ذاتي عام — بلا تخزين محلي في المتصفح وبلا هوية وطنية. */
(function () {
  "use strict";

  var EASTERN = "٠١٢٣٤٥٦٧٨٩";
  var WESTERN = "0123456789";
  var PERSIAN = "۰۱۲۳۴۵۶۷۸۹";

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
    node.textContent = "الإيصال: " + receipt + " — " + toEastern(statusAr || "");
  }

  function readForm(form) {
    var payload = {};
    Array.prototype.forEach.call(form.elements, function (el) {
      if (!el.name) {
        return;
      }
      payload[el.name] = westernDigits(el.value || "").trim();
    });
    return payload;
  }

  function postJson(url, payload) {
    return fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json" },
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

  function bindRegister(formId, url) {
    var form = document.getElementById(formId);
    if (!form) {
      return;
    }
    form.addEventListener("submit", function (event) {
      event.preventDefault();
      var payload = readForm(form);
      postJson(url, payload)
        .then(function (result) {
          if (!result.ok) {
            showMessage(detail(result.body), false);
            return;
          }
          showMessage(result.body.status_ar || "أُرسل الطلب.", true);
          showReceipt(result.body.receipt, result.body.status_ar);
          var statusInput = document.getElementById("status-receipt");
          if (statusInput && result.body.receipt) {
            statusInput.value = result.body.receipt;
          }
        })
        .catch(function () {
          showMessage("تعذر الاتصال.", false);
        });
    });
  }

  bindRegister("student-form", "/api/portal/register/student");
  bindRegister("teacher-form", "/api/portal/register/teacher");

  var statusForm = document.getElementById("status-form");
  if (statusForm) {
    statusForm.addEventListener("submit", function (event) {
      event.preventDefault();
      var receipt = westernDigits(document.getElementById("status-receipt").value || "").trim();
      fetch("/api/portal/register/status?receipt=" + encodeURIComponent(receipt), {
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
