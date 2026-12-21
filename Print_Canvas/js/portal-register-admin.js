/* اعتماد التسجيل للمدير — رمز الجلسة في الذاكرة فقط. */
(function () {
  "use strict";

  var EASTERN = "٠١٢٣٤٥٦٧٨٩";
  var sessionToken = "";

  function toEastern(value) {
    return String(value == null ? "" : value).replace(/\d/g, function (ch) {
      return EASTERN.charAt(Number(ch));
    });
  }

  function showMessage(text, ok) {
    var node = document.getElementById("admin-message");
    if (!node) {
      return;
    }
    node.textContent = toEastern(text || "");
    node.style.color = ok ? "#0b5e56" : "#9f1239";
  }

  function headers() {
    return {
      "Content-Type": "application/json",
      Accept: "application/json",
      "X-Session-Token": sessionToken
    };
  }

  function detail(body) {
    if (body && typeof body.detail === "string") {
      return body.detail;
    }
    return "تعذر إتمام الإجراء.";
  }

  function loadRequests() {
    return fetch("/api/portal/register/admin/requests", {
      headers: headers(),
      cache: "no-store"
    }).then(function (response) {
      return response.json().then(function (body) {
        if (!response.ok) {
          throw new Error(detail(body));
        }
        return body;
      });
    }).then(function (body) {
      var count = document.getElementById("requests-count");
      var tbody = document.getElementById("requests-body");
      if (count) {
        count.textContent = "عدد الطلبات: " + (body.count_ar || toEastern(body.count || 0));
      }
      if (!tbody) {
        return;
      }
      tbody.textContent = "";
      (body.items || []).forEach(function (item) {
        var tr = document.createElement("tr");
        function cell(text) {
          var td = document.createElement("td");
          td.textContent = toEastern(text || "");
          tr.appendChild(td);
        }
        cell(item.kind_ar || item.kind);
        cell(item.status_ar || item.status);
        cell(item.handle);
        cell(item.created_at_ar || item.created_at);
        var td = document.createElement("td");
        var wrap = document.createElement("div");
        wrap.className = "reg-actions";
        [
          ["approve", "اعتماد"],
          ["reject", "رفض"],
          ["revoke", "إبطال"]
        ].forEach(function (pair) {
          var btn = document.createElement("button");
          btn.type = "button";
          btn.setAttribute("data-act", pair[0]);
          btn.setAttribute("data-receipt", item.receipt || "");
          btn.textContent = pair[1];
          wrap.appendChild(btn);
        });
        td.appendChild(wrap);
        tr.appendChild(td);
        tbody.appendChild(tr);
      });
    });
  }

  var sessionForm = document.getElementById("admin-session");
  if (sessionForm) {
    sessionForm.addEventListener("submit", function (event) {
      event.preventDefault();
      var input = document.getElementById("admin-token");
      sessionToken = String((input && input.value) || "").trim();
      loadRequests()
        .then(function () {
          showMessage("تم التحميل.", true);
        })
        .catch(function (error) {
          showMessage(error.message || "لا صلاحية.", false);
        });
    });
  }

  var codeForm = document.getElementById("code-form");
  if (codeForm) {
    codeForm.addEventListener("submit", function (event) {
      event.preventDefault();
      var role = document.getElementById("code-role").value;
      fetch("/api/portal/register/admin/codes", {
        method: "POST",
        headers: headers(),
        body: JSON.stringify({ role: role })
      })
        .then(function (response) {
          return response.json().then(function (body) {
            if (!response.ok) {
              throw new Error(detail(body));
            }
            return body;
          });
        })
        .then(function (body) {
          var badge = document.getElementById("issued-code");
          if (badge) {
            badge.hidden = false;
            badge.textContent =
              "الرمز لمرة واحدة: " +
              body.code +
              " — ينتهي بعد " +
              (body.ttl_minutes_ar || toEastern(body.ttl_minutes)) +
              " دقيقة";
          }
          showMessage("صُدر الرمز.", true);
        })
        .catch(function (error) {
          showMessage(error.message || "تعذر الإصدار.", false);
        });
    });
  }

  var tbody = document.getElementById("requests-body");
  if (tbody) {
    tbody.addEventListener("click", function (event) {
      var btn = event.target.closest("button[data-act]");
      if (!btn) {
        return;
      }
      var act = btn.getAttribute("data-act");
      var receipt = btn.getAttribute("data-receipt") || "";
      fetch("/api/portal/register/admin/" + act, {
        method: "POST",
        headers: headers(),
        body: JSON.stringify({ receipt: receipt })
      })
        .then(function (response) {
          return response.json().then(function (body) {
            if (!response.ok) {
              throw new Error(detail(body));
            }
            return body;
          });
        })
        .then(function () {
          return loadRequests();
        })
        .then(function () {
          showMessage("تم الإجراء.", true);
        })
        .catch(function (error) {
          showMessage(error.message || "تعذر الإجراء.", false);
        });
    });
  }
})();
