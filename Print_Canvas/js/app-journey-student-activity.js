/* الوحدة الأولى والثانية — تذكرة مبهمة وسجل بالإضافة فقط، ثم مواضع المواد الأربع. الجلسة من sessionStorage فقط. */
(function () {
  "use strict";

  var EASTERN = "٠١٢٣٤٥٦٧٨٩";
  var STAFF_API = "/api/session/student-activity/ledger";
  var STAFF_POSITIONS = "/api/session/student-activity/positions";
  var PORTAL_TICKET = "/api/portal/student-activity/ticket";
  var PORTAL_LEDGER = "/api/portal/student-activity/ledger";
  var PORTAL_POSITIONS = "/api/portal/student-activity/positions";
  var PORTAL_SCORED = "/api/portal/student-activity/positions/round";
  var POSITION_KEYS = ["القوة", "الفجوة", "الاتجاه", "الفعل الواحد"];
  var SUBJECTS = ["الرياضيات", "العلوم", "اللغة العربية"];
  var PROGRAMS = ["قارئ الحصيف", "تحدي الأرقام", "محاكاة نافس"];
  var CLASSES = ["١/١", "١/٢", "٢/١", "٢/٢", "٣/١", "٣/٢"];
  var PERIODS = [
    "الحصة الأولى",
    "الحصة الثانية",
    "الحصة الثالثة",
    "الحصة الرابعة",
    "الحصة الخامسة",
    "الحصة السادسة",
    "الحصة السابعة"
  ];

  function toEastern(text) {
    return String(text == null ? "" : text).replace(/[0-9]/g, function (digit) {
      return EASTERN.charAt(Number(digit));
    });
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
    var headers = { Accept: "application/json", "Content-Type": "application/json" };
    if (session.token) {
      headers["X-Portal-Token"] = String(session.token);
    }
    return headers;
  }

  function fetchJson(url, options) {
    return fetch(url, options).then(function (response) {
      return response
        .json()
        .catch(function () {
          return {};
        })
        .then(function (body) {
          if (!response.ok) {
            var detail = body && body.detail;
            if (Array.isArray(detail)) {
              detail = detail
                .map(function (item) {
                  return item && item.msg ? item.msg : String(item);
                })
                .join(" ");
            }
            var error = new Error(detail || "تعذر تنفيذ الطلب.");
            error.status = response.status;
            throw error;
          }
          return body;
        });
    });
  }

  function optionsHtml(values, selected) {
    return values
      .map(function (value) {
        var current = value === selected ? " selected" : "";
        return "<option value=\"" + escapeHtml(value) + "\"" + current + ">" + escapeHtml(value) + "</option>";
      })
      .join("");
  }

  function rowsHtml(rows) {
    if (!rows || !rows.length) {
      return "<p class=\"aj-activity-empty\">لا جولات محفوظة بعد.</p>";
    }
    return (
      "<ol class=\"aj-activity-rows\">" +
      rows
        .map(function (row) {
          return (
            "<li><span class=\"aj-activity-key\" dir=\"rtl\">" +
            escapeHtml(row.activity_key_ar || toEastern(row.activity_key || "")) +
            "</span></li>"
          );
        })
        .join("") +
      "</ol>"
    );
  }

  function paintPortal(host, pack) {
    if (!host) {
      return;
    }
    var subject = (host.querySelector("[name='activity-subject']") || {}).value || SUBJECTS[0];
    var program = (host.querySelector("[name='activity-program']") || {}).value || PROGRAMS[1];
    var classLabel = (host.querySelector("[name='activity-class']") || {}).value || CLASSES[4];
    var period = (host.querySelector("[name='activity-time']") || {}).value || PERIODS[1];
    host.innerHTML =
      "<p class=\"aj-activity-ticket-label\">التذكرة المبهمة</p>" +
      "<p class=\"aj-activity-ticket\" dir=\"ltr\">" +
      escapeHtml(pack.ticket || "") +
      "</p>" +
      "<p class=\"aj-activity-meta\">جولات محفوظة " +
      escapeHtml(pack.count_ar || toEastern(pack.count || 0)) +
      (pack.has_password_hash ? " · كلمة الجلسة محفوظة كخلاصة فقط" : "") +
      "</p>" +
      "<form id=\"student-activity-form\" class=\"aj-activity-form\" dir=\"rtl\">" +
      "<label><span>المادة</span><select name=\"activity-subject\">" +
      optionsHtml(SUBJECTS, subject) +
      "</select></label>" +
      "<label><span>البرنامج</span><select name=\"activity-program\">" +
      optionsHtml(PROGRAMS, program) +
      "</select></label>" +
      "<label><span>الصف</span><select name=\"activity-class\">" +
      optionsHtml(CLASSES, classLabel) +
      "</select></label>" +
      "<label><span>الوقت</span><select name=\"activity-time\">" +
      optionsHtml(PERIODS, period) +
      "</select></label>" +
      "<label><span>عدد الصحيح</span><input name=\"activity-correct\" type=\"text\" inputmode=\"numeric\" dir=\"rtl\" autocomplete=\"off\"></label>" +
      "<label><span>عدد الأسئلة</span><input name=\"activity-total\" type=\"text\" inputmode=\"numeric\" dir=\"rtl\" autocomplete=\"off\"></label>" +
      "<div class=\"aj-activity-actions\">" +
      "<button type=\"submit\" class=\"aj-detail-btn portal-btn\">حفظ الجولة</button>" +
      "<button type=\"button\" class=\"aj-detail-btn aj-detail-btn-secondary portal-btn secondary\" id=\"student-activity-cancel\">إلغاء</button>" +
      "<button type=\"button\" class=\"aj-detail-btn aj-detail-btn-secondary portal-btn secondary\" id=\"student-activity-back\">العودة</button>" +
      "</div></form>" +
      "<h2 class=\"aj-group-title\">سجل الجولات</h2>" +
      rowsHtml(pack.rows) +
      "<p class=\"aj-activity-status\" id=\"student-activity-status\" role=\"status\"></p>";
    bindPortalForm(host);
    loadPortalPositions();
  }

  function setStatus(host, text) {
    var node = host ? host.querySelector("#student-activity-status") : null;
    if (node) {
      node.textContent = text || "";
    }
  }

  function bindPortalForm(host) {
    var form = host.querySelector("#student-activity-form");
    if (form) {
      form.addEventListener("submit", function (event) {
        event.preventDefault();
        var payload = {
          subject: String(form["activity-subject"].value || ""),
          program: String(form["activity-program"].value || ""),
          class: String(form["activity-class"].value || ""),
          time: String(form["activity-time"].value || ""),
          correct: String(form["activity-correct"].value || "").trim(),
          total: String(form["activity-total"].value || "").trim()
        };
        var url = payload.correct || payload.total ? PORTAL_SCORED : PORTAL_LEDGER;
        fetchJson(url, {
          method: "POST",
          headers: portalHeaders(),
          cache: "no-store",
          body: JSON.stringify(payload)
        })
          .then(function (pack) {
            if (pack && pack.subjects && !pack.rows) {
              return fetchJson(PORTAL_TICKET, { headers: portalHeaders(), cache: "no-store" }).then(function (ticketPack) {
                paintPortal(host, ticketPack);
                setStatus(host, "حُفظت الجولة دون استبدال ما سبق.");
              });
            }
            paintPortal(host, pack);
            setStatus(host, "حُفظت الجولة دون استبدال ما سبق.");
          })
          .catch(function (error) {
            setStatus(host, (error && error.message) || "تعذر حفظ الجولة.");
          });
      });
    }
    var cancel = host.querySelector("#student-activity-cancel");
    if (cancel) {
      cancel.addEventListener("click", function () {
        if (form) {
          form.reset();
        }
        setStatus(host, "");
      });
    }
    var back = host.querySelector("#student-activity-back");
    if (back) {
      back.addEventListener("click", function () {
        var tab = document.querySelector('[data-main-tab="play"]');
        if (tab) {
          tab.click();
          return;
        }
        window.location.hash = "#view-home";
      });
    }
  }

  function loadPortal() {
    var host = document.getElementById("student-activity-board");
    if (!host) {
      return;
    }
    host.hidden = false;
    host.innerHTML = "<p>جارٍ تحميل التذكرة…</p>";
    return fetchJson(PORTAL_TICKET, { headers: portalHeaders(), cache: "no-store" })
      .then(function (pack) {
        paintPortal(host, pack);
      })
      .catch(function (error) {
        host.innerHTML =
          "<p>" + escapeHtml((error && error.message) || "تعذر تحميل التذكرة.") + "</p>";
      });
  }

  function positionValue(row, key) {
    var positions = (row && row.positions) || {};
    var value = positions[key];
    return value == null ? "" : String(value);
  }

  function positionHtml(row, key) {
    var value = positionValue(row, key);
    if (key === "الفجوة" && value && value.indexOf("نقطة") !== -1) {
      if (hasMeasure(row.gap_width) && Number(row.gap_width.value) === 0) {
        return measureHtml(row.gap_width, "points");
      }
      return measureHtml({ value: 0, value_ar: value }, "points");
    }
    return escapeHtml(value);
  }

  function hasMeasure(pack) {
    return !!(pack && pack.value != null && pack.value !== "");
  }

  function measureHtml(pack, kind) {
    if (!hasMeasure(pack)) {
      return "";
    }
    var raw = toEastern(String(pack.value_ar || ""))
      .replace(/%/g, "٪")
      .replace(/\./g, "٫");
    var number;
    var unit;
    if (kind === "percent") {
      number = raw.replace(/[٪%]/g, "").trim();
      if (!number) {
        number = "٠";
      }
      return (
        "<span class=\"aj-pos-rate\" dir=\"ltr\">" +
        "<span class=\"aj-pos-qty\" dir=\"ltr\">" +
        escapeHtml(number) +
        "</span><span class=\"aj-pos-sign\">٪</span></span>"
      );
    }
    if (kind === "points") {
      number = raw.replace(/نقطة/g, "").trim();
      if (!number) {
        number = "٠";
      }
      return (
        "<span class=\"aj-pos-qty\" dir=\"ltr\">" +
        escapeHtml(number) +
        "</span><span class=\"aj-pos-unit\"> نقطة</span>"
      );
    }
    number = raw.trim();
    if (!number && Number(pack.value) === 0) {
      number = "٠";
    }
    return "<span class=\"aj-pos-qty\" dir=\"ltr\">" + escapeHtml(number) + "</span>";
  }

  function subjectGraphic(row) {
    var graphic = (row && row.graphic) || {};
    var bar = Number(graphic.bar);
    if (!isFinite(bar) || bar < 0) {
      bar = 0;
    }
    var trend = graphic.trend || "";
    var action = graphic.action || "";
    var width = bar > 0 ? String(bar) + "%" : "0";
    return (
      "<div class=\"aj-pos-graphic\" dir=\"rtl\">" +
      "<div class=\"aj-pos-bar-row\">" +
      "<div class=\"aj-pos-bar-track\" aria-label=\"نسبة الصحيح\">" +
      "<span class=\"aj-pos-bar\" style=\"width:" +
      escapeHtml(width) +
      "\"></span></div>" +
      (trend
        ? "<span class=\"aj-pos-trend-mark\" data-trend=\"" +
          escapeHtml(trend) +
          "\" title=\"" +
          escapeHtml(trend) +
          "\">" +
          escapeHtml(trend) +
          "</span>"
        : "") +
      "</div>" +
      "<p class=\"aj-pos-action-line\">" +
      escapeHtml(action) +
      "</p></div>"
    );
  }

  function subjectsHtml(pack) {
    var subjects = (pack && pack.subjects) || [];
    if (!subjects.length) {
      return "<p class=\"aj-activity-empty\">لا مواضع معروضة لهذه الجلسة.</p>";
    }
    return (
      "<div class=\"aj-positions-grid\">" +
      subjects
        .map(function (row) {
          var four = POSITION_KEYS.map(function (key) {
            return (
              "<div><dt>" +
              escapeHtml(key) +
              "</dt><dd" +
              (key === "الفجوة" ? " class=\"aj-pos-measure\" dir=\"rtl\"" : "") +
              ">" +
              positionHtml(row, key) +
              "</dd></div>"
            );
          }).join("");
          return (
            "<article class=\"aj-pos-subject\" data-subject=\"" +
            escapeHtml(row.label || "") +
            "\"><h3>" +
            escapeHtml(row.label || "") +
            "</h3><dl class=\"aj-pos-numbers\">" +
            "<div><dt>نسبة الصحيح</dt><dd class=\"aj-pos-measure\" dir=\"rtl\">" +
            measureHtml(row.correct_rate, "percent") +
            "</dd></div>" +
            "<div><dt>اتساع الفجوة</dt><dd class=\"aj-pos-measure\" dir=\"rtl\">" +
            measureHtml(row.gap_width, "points") +
            "</dd></div>" +
            "<div><dt>عدد الجولات</dt><dd class=\"aj-pos-measure\" dir=\"rtl\">" +
            measureHtml(row.round_count, "count") +
            "</dd></div></dl><dl class=\"aj-pos-four\">" +
            four +
            "</dl>" +
            subjectGraphic(row) +
            "</article>"
          );
        })
        .join("") +
      "</div>"
    );
  }

  function paintPositions(host, pack) {
    if (!host) {
      return;
    }
    host.innerHTML = subjectsHtml(pack);
  }

  function loadPortalPositions(host) {
    var target = host || document.getElementById("student-positions-board");
    if (!target) {
      return;
    }
    return fetchJson(PORTAL_POSITIONS, { headers: portalHeaders(), cache: "no-store" })
      .then(function (pack) {
        paintPositions(target, pack);
      })
      .catch(function (error) {
        target.innerHTML =
          "<p>" + escapeHtml((error && error.message) || "تعذر تحميل المواضع.") + "</p>";
      });
  }

  function paintStaff(host, pack) {
    if (!host) {
      return;
    }
    host.innerHTML =
      "<p class=\"aj-activity-meta\">جولات محفوظة " +
      escapeHtml(pack.count_ar || toEastern(pack.count || 0)) +
      " — بلا أسماء ولا بريد ولا جوال.</p>" +
      rowsHtml(pack.rows);
  }

  function loadJourney() {
    var host = document.getElementById("aj-activity-root");
    var loading = document.getElementById("aj-activity-loading");
    var status = document.getElementById("aj-activity-status");
    if (loading) {
      loading.hidden = false;
    }
    if (status) {
      status.textContent = "";
    }
    return fetchJson(STAFF_API, { headers: staffHeaders(), cache: "no-store" })
      .then(function (pack) {
        if (loading) {
          loading.hidden = true;
        }
        paintStaff(host, pack);
        if (status) {
          status.textContent = "السجل بالإضافة فقط.";
        }
      })
      .catch(function (error) {
        if (loading) {
          loading.hidden = true;
        }
        if (status) {
          status.textContent = (error && error.message) || "تعذر تحميل السجل.";
        }
      });
  }

  function loadPositions() {
    var host = document.getElementById("aj-positions-root");
    var loading = document.getElementById("aj-positions-loading");
    var status = document.getElementById("aj-positions-status");
    if (loading) {
      loading.hidden = false;
    }
    if (status) {
      status.textContent = "";
    }
    return fetchJson(STAFF_POSITIONS, { headers: staffHeaders(), cache: "no-store" })
      .then(function (pack) {
        if (loading) {
          loading.hidden = true;
        }
        paintPositions(host, pack);
        if (status) {
          status.textContent = pack && pack.scope === "aggregate" ? "جمع السجل بلا أسماء." : "من السجل الإلحاقي فقط.";
        }
      })
      .catch(function (error) {
        if (loading) {
          loading.hidden = true;
        }
        if (status) {
          status.textContent = (error && error.message) || "تعذر تحميل المواضع.";
        }
      });
  }

  if (document.getElementById("student-activity-board")) {
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", loadPortal);
    } else {
      loadPortal();
    }
  }

  window.AjStudentActivity = {
    load: loadJourney,
    loadPortal: loadPortal,
    loadPositions: loadPositions,
    loadPortalPositions: loadPortalPositions
  };

  if (String(window.location.hash || "").indexOf("view-subject-positions") !== -1) {
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", loadPositions);
    } else {
      loadPositions();
    }
  }
})();
