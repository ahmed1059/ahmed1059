/* لوحة أثر المواد الثلاث — رحلة المدير وشاشة الطالب. الجلسة من sessionStorage فقط. */
(function () {
  "use strict";

  var EASTERN = "٠١٢٣٤٥٦٧٨٩";
  var STAFF_API = "/api/session/student-impact";
  var PORTAL_API = "/api/portal/student-impact";

  function toEastern(text) {
    return String(text == null ? "" : text)
      .replace(/[0-9]/g, function (digit) {
        return EASTERN.charAt(Number(digit));
      })
      .replace(/%/g, "٪");
  }

  function escapeHtml(text) {
    return String(text == null ? "" : text)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function readSession(key) {
    try {
      return JSON.parse(sessionStorage.getItem(key) || "null");
    } catch (_error) {
      return null;
    }
  }

  function staffHeaders() {
    var user = readSession("sessionUser") || {};
    var headers = { Accept: "application/json" };
    if (user.token) {
      headers["X-Session-Token"] = String(user.token);
    }
    return headers;
  }

  function portalHeaders() {
    var session = readSession("portalSession") || {};
    var headers = { Accept: "application/json" };
    if (session.token) {
      headers["X-Portal-Token"] = String(session.token);
    }
    return headers;
  }

  function fetchJson(url, headers) {
    return fetch(url, { headers: headers, cache: "no-store" }).then(function (response) {
      return response.json().catch(function () {
        return {};
      }).then(function (body) {
        if (!response.ok) {
          var detail = body && body.detail;
          if (Array.isArray(detail)) {
            detail = detail.map(function (item) {
              return item && item.msg ? item.msg : String(item);
            }).join(" ");
          }
          var error = new Error(detail || "تعذر تحميل لوحة الأثر.");
          error.status = response.status;
          throw error;
        }
        return body;
      });
    });
  }

  function etec(code) {
    var raw = toEastern(code || "");
    if (!raw) {
      return "";
    }
    return '<span class="etec-code" dir="ltr">' + escapeHtml(raw) + "</span>";
  }

  function paint(host, pack) {
    if (!host) {
      return;
    }
    var summary = pack.summary || {};
    var subjects = pack.subjects || [];
    var blocks = ["content", "result", "impact"]
      .map(function (key) {
        var item = summary[key] || {};
        return (
          '<article class="aj-impact-kpi" data-kpi="' +
          escapeHtml(key) +
          '"><span>' +
          escapeHtml(item.label || "") +
          "</span><strong>" +
          escapeHtml(item.value_ar || toEastern(item.value)) +
          "</strong><p>" +
          escapeHtml(item.detail || "") +
          "</p></article>"
        );
      })
      .join("");
    var cards = subjects
      .map(function (row) {
        var outcome = row.outcome || {};
        var programs = (row.programs || [])
          .map(function (name) {
            return "<li>" + escapeHtml(name) + "</li>";
          })
          .join("");
        return (
          '<article class="aj-impact-subject" data-subject="' +
          escapeHtml(row.key || "") +
          '"><h3>' +
          escapeHtml(row.label || "") +
          " " +
          etec(row.etec_ar || row.etec) +
          "</h3><dl>" +
          "<div><dt>المستوى</dt><dd>" +
          escapeHtml(row.level || "") +
          "</dd></div>" +
          "<div><dt>الاتجاه</dt><dd>" +
          escapeHtml(row.trend_label || "") +
          "</dd></div>" +
          "<div><dt>الفجوة</dt><dd>" +
          escapeHtml(row.gap_ar || toEastern(row.gap)) +
          "</dd></div>" +
          "<div><dt>النتيجة</dt><dd>" +
          escapeHtml(row.score_ar || "") +
          " من أصل " +
          escapeHtml(row.target_ar || "") +
          "</dd></div></dl>" +
          '<p class="aj-impact-label">الناتج</p><h4>' +
          escapeHtml(outcome.title || "") +
          "</h4>" +
          '<p class="aj-impact-hit">ماذا أصاب: ' +
          escapeHtml(outcome.hit || "") +
          "</p>" +
          '<p class="aj-impact-miss">ماذا فاته: ' +
          escapeHtml(outcome.miss || "") +
          "</p>" +
          '<p class="aj-impact-label">البرامج والمنافسات</p><ul>' +
          programs +
          "<li>" +
          escapeHtml(row.competition || "") +
          "</li></ul>" +
          '<p class="aj-impact-rec"><span>توصية للطالب</span> ' +
          escapeHtml(row.student_recommendation || "") +
          "</p>" +
          '<p class="aj-impact-rec"><span>توصية للمعلم</span> ' +
          escapeHtml(row.teacher_recommendation || "") +
          "</p></article>"
        );
      })
      .join("");
    host.innerHTML =
      '<p class="aj-impact-source">' +
      escapeHtml(pack.source_label || "") +
      (pack.answers_saved_ar ? " · إجابات محفوظة " + escapeHtml(pack.answers_saved_ar) : "") +
      (pack.competitions_finished_ar ? " · جولات منافسات " + escapeHtml(pack.competitions_finished_ar) : "") +
      "</p>" +
      '<div class="aj-impact-summary" dir="rtl" aria-label="المحتوى ثم النتيجة ثم الأثر">' +
      blocks +
      "</div>" +
      '<div class="aj-impact-grid">' +
      cards +
      "</div>";
  }

  function setStatus(id, text) {
    var node = document.getElementById(id);
    if (node) {
      node.textContent = text || "";
    }
  }

  function loadJourney() {
    var host = document.getElementById("aj-impact-root");
    var loading = document.getElementById("aj-impact-loading");
    if (loading) {
      loading.hidden = false;
    }
    setStatus("aj-impact-status", "");
    return fetchJson(STAFF_API, staffHeaders())
      .then(function (pack) {
        if (loading) {
          loading.hidden = true;
        }
        paint(host, pack);
        setStatus("aj-impact-status", pack.source_label || "");
      })
      .catch(function (error) {
        if (loading) {
          loading.hidden = true;
        }
        setStatus("aj-impact-status", (error && error.message) || "تعذر تحميل لوحة الأثر.");
      });
  }

  function loadPortal() {
    var host = document.getElementById("student-impact-board");
    if (!host) {
      return;
    }
    host.hidden = false;
    host.innerHTML = "<p>جارٍ تحميل أثر المواد الثلاث…</p>";
    return fetchJson(PORTAL_API, portalHeaders())
      .then(function (pack) {
        paint(host, pack);
      })
      .catch(function (error) {
        host.innerHTML =
          "<p>" + escapeHtml((error && error.message) || "تعذر تحميل لوحة الأثر.") + "</p>";
      });
  }

  function bindPortalLink() {
    document.addEventListener("click", function (event) {
      var link = event.target && event.target.closest ? event.target.closest("[data-student-impact-open]") : null;
      if (!link) {
        return;
      }
      var tab = document.querySelector('[data-main-tab="plan"]');
      if (tab) {
        tab.click();
      }
      var host = document.getElementById("student-impact-board");
      if (host && host.scrollIntoView) {
        host.scrollIntoView({ behavior: "smooth", block: "start" });
      }
    });
  }

  if (document.getElementById("student-impact-board")) {
    bindPortalLink();
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", loadPortal);
    } else {
      loadPortal();
    }
  }

  window.AjStudentImpact = {
    load: loadJourney,
    loadPortal: loadPortal
  };
})();
