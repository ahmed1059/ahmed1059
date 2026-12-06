/* ملف الطالب وكلمة مروره من جلسته فقط. */
(function () {
  "use strict";

  var TOKEN_KEY = "portalSession";
  var EASTERN = "٠١٢٣٤٥٦٧٨٩";

  function toEastern(value) {
    return String(value == null ? "" : value).replace(/[0-9]/g, function (ch) {
      return EASTERN.charAt(Number(ch));
    });
  }

  function session() {
    try {
      var raw = sessionStorage.getItem(TOKEN_KEY);
      var parsed = raw ? JSON.parse(raw) : null;
      if (!parsed || parsed.actor_type !== "student" || !parsed.token) {
        return null;
      }
      return parsed;
    } catch (error) {
      return null;
    }
  }

  function line(label, value, ltr) {
    var text = value == null ? "" : String(value);
    if (!text) {
      return "";
    }
    var shown = toEastern(text);
    var dir = ltr ? ' dir="ltr"' : "";
    return "<p><span>" + label + "</span> <b" + dir + ">" + shown + "</b></p>";
  }

  function paint(payload) {
    var host = document.getElementById("portal-role-file");
    if (!host) {
      return;
    }
    var remedial = payload.remedial || [];
    var enrichment = payload.enrichment || [];
    var support = payload.support || [];
    var html = "<h2>ملفي</h2>";
    html += "<p>المهام العلاجية: <b>" + toEastern(payload.remedial_count_ar || payload.remedial_count || 0) + "</b></p>";
    if (!remedial.length && !enrichment.length && !support.length) {
      html += "<p>لا بنود محفوظة في هذا الملف.</p>";
    }
    remedial.forEach(function (item) {
      html += "<article>";
      html += line("المادة", item.subject, false);
      html += line("المهارة", item.skill, false);
      html += line("الحالة", item.status, false);
      html += line("المتابعة", item.follow_up_date_ar || item.follow_up_date, true);
      html += "</article>";
    });
    enrichment.forEach(function (item) {
      html += "<article>";
      html += line("المادة", item.subject, false);
      html += line("البرنامج", item.program, false);
      html += line("النشاط", item.activity, false);
      html += line("الحالة", item.status, false);
      html += "</article>";
    });
    support.forEach(function (item) {
      html += "<article>";
      html += line("التصنيف", item.category, false);
      html += line("العام", item.academic_year_ar || item.academic_year, true);
      html += line("الحالة", item.status, false);
      html += line("نوع الدعم", item.support_type, false);
      html += "</article>";
    });
    if (payload.algebra && payload.algebra.skill) {
      html += "<p>الجبر: <b>" + toEastern(payload.algebra.skill) + "</b></p>";
    }
    host.innerHTML = html;
    host.hidden = false;
  }

  function showStatus(text) {
    var node = document.getElementById("own-password-status");
    if (node) {
      node.textContent = text || "";
    }
  }

  var current = session();
  if (!current) {
    return;
  }

  fetch("/api/portal/student/file", {
    headers: { Accept: "application/json", "X-Portal-Token": current.token }
  })
    .then(function (response) {
      return response.json().then(function (payload) {
        return { response: response, payload: payload };
      });
    })
    .then(function (result) {
      if (result.response.status === 401) {
        sessionStorage.removeItem(TOKEN_KEY);
        window.location.href = "login.html";
        return;
      }
      if (result.response.status === 403) {
        var host = document.getElementById("portal-role-file");
        if (host) {
          var detail =
            result.payload && typeof result.payload.detail === "string"
              ? result.payload.detail
              : "صلاحية غير كافية";
          host.innerHTML = "<h2>ملفي</h2><p>" + detail + "</p>";
          host.hidden = false;
        }
        return;
      }
      if (!result.response.ok) {
        return;
      }
      paint(result.payload || {});
    })
    .catch(function () {
      showStatus("تعذر تحميل الملف.");
    });

  var save = document.getElementById("own-password-save");
  if (!save) {
    return;
  }
  save.addEventListener("click", function () {
    var live = session();
    if (!live) {
      return;
    }
    showStatus("جارٍ الحفظ…");
    fetch("/api/portal/account/password", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Accept: "application/json",
        "X-Portal-Token": live.token
      },
      body: JSON.stringify({
        current_password: (document.getElementById("own-current-password").value || ""),
        password: (document.getElementById("own-new-password").value || ""),
        confirm: (document.getElementById("own-new-password-confirm").value || "")
      })
    })
      .then(function (response) {
        return response.json().then(function (payload) {
          return { response: response, payload: payload };
        });
      })
      .then(function (result) {
        if (result.response.status === 401) {
          showStatus("بيانات الدخول غير صحيحة.");
          return;
        }
        if (!result.response.ok) {
          var detail =
            result.payload && typeof result.payload.detail === "string"
              ? result.payload.detail
              : "تعذر حفظ كلمة المرور.";
          showStatus(detail);
          return;
        }
        document.getElementById("own-current-password").value = "";
        document.getElementById("own-new-password").value = "";
        document.getElementById("own-new-password-confirm").value = "";
        showStatus("حُفظت كلمة المرور.");
      })
      .catch(function () {
        showStatus("تعذر حفظ كلمة المرور.");
      });
  });
})();
