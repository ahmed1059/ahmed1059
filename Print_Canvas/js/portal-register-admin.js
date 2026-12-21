/* اعتماد التسجيل للمدير — رمز الجلسة في الذاكرة فقط. */
(function () {
  "use strict";

  var EASTERN = "٠١٢٣٤٥٦٧٨٩";
  var sessionToken = "";
  var catalog = { grades: [], classes: [], subjects: [], committees: [] };
  var current = null;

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

  function fillSelect(select, items, selected) {
    if (!select) {
      return;
    }
    select.textContent = "";
    items.forEach(function (item) {
      var option = document.createElement("option");
      option.value = item;
      option.textContent = item;
      if (item === selected) {
        option.selected = true;
      }
      select.appendChild(option);
    });
  }

  function fillChecks(host, items, name, selected, valueKey, labelKey) {
    host.textContent = "";
    var chosen = selected || [];
    items.forEach(function (item) {
      var value = valueKey ? item[valueKey] : item;
      var labelText = labelKey ? item[labelKey] || item.label || value : item;
      var label = document.createElement("label");
      label.className = "reg-check";
      var input = document.createElement("input");
      input.type = "checkbox";
      input.name = name;
      input.value = value;
      input.checked = chosen.indexOf(value) !== -1;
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

  function paintPreview(item) {
    current = item;
    var panel = document.getElementById("preview-panel");
    var summary = document.getElementById("preview-summary");
    var fields = document.getElementById("preview-fields");
    if (!panel || !fields) {
      return;
    }
    panel.hidden = !item;
    if (!item) {
      return;
    }
    var payload = item.payload || {};
    var assignment = item.assignment || {};
    var extra = "";
    if (item.kind === "student" && payload.guardian_consent) {
      extra = " — إقرار ولي الأمر";
    }
    if (item.kind === "teacher" && payload.contact_label) {
      extra = " — " + payload.contact_label;
    }
    summary.textContent =
      (item.kind_ar || item.kind) +
      " — " +
      (item.status_ar || item.status) +
      " — " +
      (item.handle || "") +
      extra;
    fields.textContent = "";
    function addSelect(id, labelText, items, selected) {
      var wrap = document.createElement("div");
      var lab = document.createElement("label");
      lab.setAttribute("for", id);
      lab.textContent = labelText;
      var select = document.createElement("select");
      select.id = id;
      fillSelect(select, items, selected);
      wrap.appendChild(lab);
      wrap.appendChild(select);
      fields.appendChild(wrap);
    }
    if (item.kind === "student") {
      addSelect("assign-grade", "الصف", catalog.grades, assignment.grade || payload.grade || item.grade);
      addSelect("assign-class", "الفصل", catalog.classes, assignment.class_label || payload.class_label || item.class_label);
    } else {
      addSelect("assign-specialty", "التخصص", catalog.subjects, assignment.specialty || payload.specialty);
      var subjectsHost = document.createElement("div");
      subjectsHost.id = "assign-subjects";
      subjectsHost.className = "reg-checks";
      fields.appendChild(subjectsHost);
      fillChecks(subjectsHost, catalog.subjects, "assign-subjects", assignment.subjects || payload.subjects || []);
      var gradesHost = document.createElement("div");
      gradesHost.id = "assign-grades";
      gradesHost.className = "reg-checks";
      fields.appendChild(gradesHost);
      fillChecks(gradesHost, catalog.grades, "assign-grades", assignment.grades || payload.grades || []);
      var classesHost = document.createElement("div");
      classesHost.id = "assign-classes";
      classesHost.className = "reg-checks";
      fields.appendChild(classesHost);
      fillChecks(classesHost, catalog.classes, "assign-classes", assignment.classes || payload.classes || []);
      var committeesHost = document.createElement("div");
      committeesHost.id = "assign-committees";
      committeesHost.className = "reg-checks";
      fields.appendChild(committeesHost);
      fillChecks(
        committeesHost,
        catalog.committees,
        "assign-committees",
        assignment.committees || payload.committees || [],
        "key",
        "preview_label"
      );
      var mapNote = document.createElement("p");
      mapNote.className = "reg-map-note";
      mapNote.textContent =
        "لا لجنة جودة مستقلة في البنك. اختيار جودة يعني لجنة التحصيل الدراسي، بلا صف لجنة جديد.";
      fields.appendChild(mapNote);
    }
  }

  function readAssignment() {
    if (!current) {
      return {};
    }
    if (current.kind === "student") {
      return {
        grade: document.getElementById("assign-grade").value,
        class_label: document.getElementById("assign-class").value
      };
    }
    var fields = document.getElementById("preview-fields");
    return {
      specialty: document.getElementById("assign-specialty").value,
      subjects: checkedValues(fields, "assign-subjects"),
      grades: checkedValues(fields, "assign-grades"),
      classes: checkedValues(fields, "assign-classes"),
      committees: checkedValues(fields, "assign-committees"),
      contact_label: (current.payload && current.payload.contact_label) || ""
    };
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
        var handleTd = document.createElement("td");
        handleTd.className = "reg-handle-cell";
        handleTd.textContent = toEastern(item.handle || "");
        tr.appendChild(handleTd);
        var dateTd = document.createElement("td");
        dateTd.className = "reg-date-cell";
        var dateWrap = document.createElement("span");
        dateWrap.className = "reg-date";
        dateWrap.setAttribute("dir", "rtl");
        var raw = item.created_at_ar || "";
        var mark = "هـ";
        var at = raw.indexOf(mark);
        function datePart(chunk) {
          var node = document.createElement("bdi");
          node.className = "reg-date-part";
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
        tr.appendChild(dateTd);
        var td = document.createElement("td");
        td.className = "reg-actions-cell";
        var wrap = document.createElement("div");
        wrap.className = "reg-actions";
        var preview = document.createElement("button");
        preview.type = "button";
        preview.setAttribute("data-act", "preview");
        preview.textContent = "معاينة";
        preview._item = item;
        wrap.appendChild(preview);
        td.appendChild(wrap);
        tr.appendChild(td);
        tbody.appendChild(tr);
      });
    });
  }

  fetch("/api/portal/register/options", { headers: { Accept: "application/json" }, cache: "no-store" })
    .then(function (response) {
      return response.json();
    })
    .then(function (body) {
      catalog = body || catalog;
    })
    .catch(function () {
      showMessage("تعذر تحميل الخيارات.", false);
    });

  var sessionForm = document.getElementById("admin-session");
  if (sessionForm) {
    sessionForm.addEventListener("submit", function (event) {
      event.preventDefault();
      var input = document.getElementById("admin-token");
      sessionToken = String((input && input.value) || "").trim();
      loadRequests()
        .then(function () {
          return loadSharedCodes();
        })
        .then(function () {
          showMessage("تم التحميل.", true);
        })
        .catch(function (error) {
          showMessage(error.message || "لا صلاحية.", false);
        });
    });
  }

  function loadSharedCodes() {
    return fetch("/api/portal/register/admin/codes", {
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
      (body.items || []).forEach(function (item) {
        var input = document.getElementById(item.role === "teacher" ? "shared-teacher" : "shared-student");
        if (input) {
          input.value = item.code || "";
        }
      });
    });
  }

  function saveSharedRole(role, code) {
    var text = String(code || "").trim();
    if (!text) {
      return Promise.resolve(null);
    }
    return fetch("/api/portal/register/admin/codes", {
      method: "POST",
      headers: headers(),
      body: JSON.stringify({ role: role, code: text })
    }).then(function (response) {
      return response.json().then(function (body) {
        if (!response.ok) {
          throw new Error(detail(body));
        }
        return body;
      });
    });
  }

  function issue(rotate) {
    var roleNode = document.getElementById("code-role");
    var role = roleNode ? roleNode.value : "guardian";
    var url = rotate ? "/api/portal/register/admin/codes/rotate" : "/api/portal/register/admin/codes";
    return fetch(url, {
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
            "رمز ولي الأمر لمرة واحدة: " +
            body.code +
            " — ينتهي بعد " +
            (body.ttl_minutes_ar || toEastern(body.ttl_minutes)) +
            " دقيقة";
        }
        showMessage(rotate ? "دُوِّرت الرموز." : "صُدر الرمز.", true);
      });
  }

  var codeForm = document.getElementById("code-form");
  if (codeForm) {
    codeForm.addEventListener("submit", function (event) {
      event.preventDefault();
      issue(false).catch(function (error) {
        showMessage(error.message || "تعذر الإصدار.", false);
      });
    });
  }

  var rotateBtn = document.getElementById("rotate-code");
  if (rotateBtn) {
    rotateBtn.addEventListener("click", function () {
      issue(true).catch(function (error) {
        showMessage(error.message || "تعذر التدوير.", false);
      });
    });
  }

  var sharedForm = document.getElementById("shared-code-form");
  if (sharedForm) {
    sharedForm.addEventListener("submit", function (event) {
      event.preventDefault();
      var teacher = document.getElementById("shared-teacher");
      var student = document.getElementById("shared-student");
      Promise.all([
        saveSharedRole("teacher", teacher && teacher.value),
        saveSharedRole("student", student && student.value)
      ])
        .then(function () {
          var badge = document.getElementById("shared-code-status");
          if (badge) {
            badge.hidden = false;
            badge.textContent = "حُفظت رموز الانضمام المشتركة.";
          }
          showMessage("حُفظت رموز الانضمام.", true);
        })
        .catch(function (error) {
          showMessage(error.message || "تعذر حفظ الرموز.", false);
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
      paintPreview(btn._item);
    });
  }

  var approveBtn = document.getElementById("preview-approve");
  if (approveBtn) {
    approveBtn.addEventListener("click", function () {
      if (!current) {
        return;
      }
      fetch("/api/portal/register/admin/approve", {
        method: "POST",
        headers: headers(),
        body: JSON.stringify({ receipt: current.receipt, assignment: readAssignment() })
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
          showMessage("تم الاعتماد.", true);
        })
        .catch(function (error) {
          showMessage(error.message || "تعذر الاعتماد.", false);
        });
    });
  }

  var rejectBtn = document.getElementById("preview-reject");
  if (rejectBtn) {
    rejectBtn.addEventListener("click", function () {
      if (!current) {
        return;
      }
      var reason = String((document.getElementById("reject-reason") || {}).value || "").trim();
      fetch("/api/portal/register/admin/reject", {
        method: "POST",
        headers: headers(),
        body: JSON.stringify({ receipt: current.receipt, reason: reason })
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
          showMessage("تم الرفض.", true);
        })
        .catch(function (error) {
          showMessage(error.message || "تعذر الرفض.", false);
        });
    });
  }
})();
