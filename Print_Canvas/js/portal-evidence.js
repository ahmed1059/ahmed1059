/* بوابة شواهد — بلا تخزين محلي في المتصفح وبلا هوية وطنية. */
(function () {
  "use strict";

  var EASTERN = "٠١٢٣٤٥٦٧٨٩";
  var sessionToken = "";
  var catalog = {
    years: [],
    committees: [],
    standards: [],
    classes: [],
    activities: [],
    statuses: []
  };

  function toEastern(value) {
    return String(value == null ? "" : value).replace(/\d/g, function (ch) {
      return EASTERN.charAt(Number(ch));
    });
  }

  function showMessage(text, ok) {
    var node = document.getElementById("evidence-message");
    if (!node) {
      return;
    }
    node.textContent = toEastern(text || "");
    node.style.color = ok ? "#0b5e56" : "#9f1239";
  }

  function headers(json) {
    var out = { Accept: "application/json", "X-Session-Token": sessionToken };
    if (json) {
      out["Content-Type"] = "application/json";
    }
    return out;
  }

  function detail(body) {
    if (body && typeof body.detail === "string") {
      return body.detail;
    }
    return "تعذر إتمام الإجراء.";
  }

  function fillSelect(select, items, blank, valueKey, labelKey) {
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
      if (typeof item === "string") {
        option.value = item;
        option.textContent = toEastern(item);
      } else {
        option.value = item[valueKey] || "";
        option.textContent = toEastern(item[labelKey] || item.title || item.key || "");
      }
      select.appendChild(option);
    });
  }

  function applyCatalog() {
    var slots = (catalog.classes || []).concat(catalog.activities || []);
    fillSelect(document.getElementById("search-year"), catalog.years || [], "اختر العام");
    fillSelect(document.getElementById("save-year"), catalog.years || [], "اختر العام");
    fillSelect(document.getElementById("search-committee"), catalog.committees || [], "بدون لجنة", "key", "label");
    fillSelect(document.getElementById("save-committee"), catalog.committees || [], "بدون لجنة", "key", "label");
    fillSelect(document.getElementById("search-standard"), catalog.standards || [], "بدون معيار", "key", "title");
    fillSelect(document.getElementById("save-standard"), catalog.standards || [], "بدون معيار", "key", "title");
    fillSelect(document.getElementById("search-slot"), slots, "بدون صف أو نشاط");
    fillSelect(document.getElementById("save-slot"), slots, "بدون صف أو نشاط");
    fillSelect(document.getElementById("save-status"), catalog.statuses || [], "", "key", "label");
  }

  function dateCell(raw) {
    var dateTd = document.createElement("td");
    dateTd.className = "pev-date-cell";
    var dateWrap = document.createElement("span");
    dateWrap.className = "pev-date";
    dateWrap.setAttribute("dir", "rtl");
    var mark = "هـ";
    var at = String(raw || "").indexOf(mark);
    function datePart(chunk) {
      var node = document.createElement("bdi");
      node.className = "pev-date-part";
      node.setAttribute("dir", "rtl");
      node.textContent = chunk;
      return node;
    }
    if (raw && at >= 0) {
      dateWrap.appendChild(datePart(raw.slice(0, at + mark.length)));
      var rest = raw.slice(at + mark.length).replace(/^\s+/, "");
      if (rest) {
        dateWrap.appendChild(document.createTextNode(" "));
        dateWrap.appendChild(datePart(rest));
      }
    } else if (raw) {
      dateWrap.appendChild(datePart(raw));
    }
    dateTd.appendChild(dateWrap);
    return dateTd;
  }

  function readJson(response) {
    return response.text().then(function (text) {
      var body = {};
      if (text) {
        try {
          body = JSON.parse(text);
        } catch (error) {
          body = { detail: text };
        }
      }
      body._status = response.status;
      return body;
    });
  }

  function loadOptions() {
    return fetch("/api/portal/evidence/options", {
      headers: headers(false),
      cache: "no-store"
    }).then(readJson).then(function (body) {
      if (body._status === 401 || body._status === 403) {
        throw new Error(detail(body));
      }
      if (body._status === 503) {
        throw new Error(body.detail || "بوابة الشواهد معطّلة.");
      }
      if (!body.ok) {
        throw new Error(detail(body));
      }
      catalog = body;
      applyCatalog();
      showMessage("الخيارات جاهزة.", true);
    });
  }

  function renderRows(items) {
    var tbody = document.getElementById("results-body");
    var count = document.getElementById("results-count");
    if (count) {
      count.textContent = "عدد الشواهد: " + toEastern((items || []).length);
    }
    if (!tbody) {
      return;
    }
    tbody.textContent = "";
    (items || []).forEach(function (item) {
      var tr = document.createElement("tr");
      var idTd = document.createElement("td");
      idTd.className = "pev-id-cell";
      idTd.textContent = item.evidence_id || "";
      tr.appendChild(idTd);
      function cell(text) {
        var td = document.createElement("td");
        td.textContent = toEastern(text || "");
        tr.appendChild(td);
      }
      cell(item.committee_label || item.committee_title || item.committee);
      cell(item.standard_or_indicator);
      cell(item.class_or_activity);
      cell(item.status_ar || item.status);
      tr.appendChild(dateCell(item.created_at_ar || ""));
      var td = document.createElement("td");
      td.className = "pev-actions-cell";
      var button = document.createElement("button");
      button.type = "button";
      button.textContent = "تنزيل";
      button.setAttribute("data-id", item.evidence_id || "");
      td.appendChild(button);
      tr.appendChild(td);
      tbody.appendChild(tr);
    });
  }

  var sessionForm = document.getElementById("session-form");
  if (sessionForm) {
    sessionForm.addEventListener("submit", function (event) {
      event.preventDefault();
      var input = document.getElementById("session-token");
      sessionToken = String((input && input.value) || "").trim();
      loadOptions().catch(function (error) {
        showMessage(error.message || "تعذر تحميل الخيارات.", false);
      });
    });
  }

  var searchForm = document.getElementById("search-form");
  if (searchForm) {
    searchForm.addEventListener("submit", function (event) {
      event.preventDefault();
      var params = new URLSearchParams();
      params.set("academic_year", document.getElementById("search-year").value);
      params.set("committee", document.getElementById("search-committee").value);
      params.set("standard_or_indicator", document.getElementById("search-standard").value);
      params.set("class_or_activity", document.getElementById("search-slot").value);
      params.set("evidence_id", document.getElementById("search-id").value.trim());
      fetch("/api/portal/evidence?" + params.toString(), {
        headers: headers(false),
        cache: "no-store"
      }).then(readJson).then(function (body) {
        if (body._status >= 400) {
          showMessage(detail(body), false);
          return;
        }
        renderRows(body.items || []);
        showMessage("تم العرض.", true);
      }).catch(function () {
        showMessage("تعذر الاسترجاع.", false);
      });
    });
  }

  var saveForm = document.getElementById("save-form");
  if (saveForm) {
    saveForm.addEventListener("submit", function (event) {
      event.preventDefault();
      var fileInput = document.getElementById("save-file");
      var file = fileInput && fileInput.files && fileInput.files[0];
      var payload = new FormData();
      payload.append("academic_year", document.getElementById("save-year").value);
      payload.append("committee", document.getElementById("save-committee").value);
      payload.append("standard_or_indicator", document.getElementById("save-standard").value);
      payload.append("class_or_activity", document.getElementById("save-slot").value);
      payload.append("status", document.getElementById("save-status").value);
      if (file) {
        payload.append("file", file, file.name);
      }
      fetch("/api/portal/evidence", {
        method: "POST",
        headers: { Accept: "application/json", "X-Session-Token": sessionToken },
        body: payload
      }).then(readJson).then(function (body) {
        if (body._status >= 400) {
          showMessage(detail(body), false);
          return;
        }
        showMessage("حُفظ الشاهد: " + (body.evidence_id || ""), true);
        saveForm.reset();
        applyCatalog();
      }).catch(function () {
        showMessage("تعذر الحفظ.", false);
      });
    });
  }

  var cancel = document.getElementById("save-cancel");
  if (cancel) {
    cancel.addEventListener("click", function () {
      if (saveForm) {
        saveForm.reset();
        applyCatalog();
      }
      showMessage("أُلغي النموذج.", true);
    });
  }

  var results = document.getElementById("results-body");
  if (results) {
    results.addEventListener("click", function (event) {
      var target = event.target;
      if (!target || target.tagName !== "BUTTON") {
        return;
      }
      var evidenceId = target.getAttribute("data-id") || "";
      fetch("/api/portal/evidence/item?evidence_id=" + encodeURIComponent(evidenceId), {
        headers: headers(false),
        cache: "no-store"
      }).then(readJson).then(function (body) {
        if (body._status >= 400) {
          showMessage(detail(body), false);
          return;
        }
        var ticket = body.access && body.access.ticket;
        if (!ticket) {
          showMessage("رابط الوصول غير متاح.", false);
          return;
        }
        return fetch("/api/portal/evidence/file?ticket=" + encodeURIComponent(ticket), {
          headers: { "X-Session-Token": sessionToken },
          cache: "no-store"
        }).then(function (response) {
          if (!response.ok) {
            showMessage("رُفض التنزيل.", false);
            return null;
          }
          return response.blob().then(function (blob) {
            var url = URL.createObjectURL(blob);
            var link = document.createElement("a");
            link.href = url;
            link.download = evidenceId;
            link.click();
            URL.revokeObjectURL(url);
            showMessage("تم التنزيل.", true);
          });
        });
      }).catch(function () {
        showMessage("تعذر التنزيل.", false);
      });
    });
  }
})();
