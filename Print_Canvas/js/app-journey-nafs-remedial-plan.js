/* خطة علاجية لمفهوم مغلوط — تعترض زر المرصد وتطبع عبر PrintEngine. */
(function () {
  "use strict";

  var SESSION_KEY = "sessionUser";

  function sessionToken() {
    try {
      var user = JSON.parse(sessionStorage.getItem(SESSION_KEY) || "null");
      return user && user.token ? String(user.token) : "";
    } catch (error) {
      return "";
    }
  }

  function authHeaders() {
    var headers = { Accept: "application/json" };
    var token = sessionToken();
    if (token) {
      headers["X-Session-Token"] = token;
    }
    return headers;
  }

  function setStatus(message, isError) {
    var el = document.getElementById("aj-nafes-status");
    if (!el) {
      return;
    }
    el.textContent = message || "";
    el.classList.toggle("is-error", !!isError);
  }

  function setToast(message, kind) {
    var toast = document.getElementById("aj-toast");
    if (!toast) {
      return;
    }
    toast.hidden = false;
    toast.className = "aj-toast is-" + (kind || "info");
    toast.textContent = String(message || "");
  }

  function openPlan(plan) {
    if (!window.PrintEngine || typeof window.PrintEngine.open !== "function") {
      setStatus("محرك الطباعة الموحد غير محمّل.", true);
      return;
    }
    var school = plan.school || {};
    var indicator = plan.indicator || {};
    var link = "<link rel=\"stylesheet\" href=\"css/app-journey-nafs-remedial-plan.css?v=rp4\">";
    window.PrintEngine.open("master-sheet", {
      docTitle: "خطة علاجية لمفهوم مغلوط",
      title: "خطة علاجية لمفهوم مغلوط",
      kind: "document",
      fileName: "خطة_علاجية_" + (indicator.skill || ""),
      orientation: "portrait",
      multiPage: true,
      pageMargin: "0",
      strictIdentity: true,
      school: school.name || "",
      bodyHtml: link + (plan.body_html || ""),
      signoff: true
    });
    setStatus("معاينة الخطة العلاجية جاهزة.");
  }

  function load(domain, skill) {
    setStatus("جارٍ تجهيز الخطة العلاجية…");
    var url =
      "/api/session/nafs/remedial-plan?domain=" +
      encodeURIComponent(domain || "") +
      "&skill=" +
      encodeURIComponent(skill || "");
    fetch(url, { headers: authHeaders(), cache: "no-store" })
      .then(function (response) {
        return response.json().then(function (body) {
          if (!response.ok) {
            var detail = body && body.detail;
            throw new Error(typeof detail === "string" ? detail : "تعذر تجهيز الخطة.");
          }
          return body;
        });
      })
      .then(openPlan)
      .catch(function (error) {
        setStatus((error && error.message) || "تعذر تجهيز الخطة.", true);
      });
  }

  function exportAttachments(node) {
    var raw = node && node.getAttribute ? node.getAttribute("data-images") || "" : "";
    var names = raw.split(",").map(function (part) {
      return part.trim();
    }).filter(Boolean);
    if (!names.length) {
      setToast("هذه الخطة بلا مرفقات صور.", "info");
      return;
    }
    setStatus("جارٍ تجهيز مرفقات الخطة…");
    fetch("/api/session/nafs/remedial-plan/attachments?names=" + encodeURIComponent(names.join(",")), {
      headers: authHeaders(),
      cache: "no-store"
    })
      .then(function (response) {
        if (!response.ok) {
          return response.json().then(function (body) {
            var detail = body && body.detail;
            throw new Error(typeof detail === "string" ? detail : "تعذر تصدير المرفقات.");
          });
        }
        return response.blob();
      })
      .then(function (blob) {
        if (!blob || !blob.size) {
          throw new Error("هذه الخطة بلا مرفقات صور.");
        }
        var link = document.createElement("a");
        link.href = URL.createObjectURL(blob);
        link.download = "خطة_علاجية_مرفقات.zip";
        document.body.appendChild(link);
        link.click();
        link.remove();
        setToast("تم تنزيل مرفقات الخطة.", "success");
        setStatus("تم تنزيل مرفقات الخطة.");
      })
      .catch(function (error) {
        setToast((error && error.message) || "تعذر تصدير المرفقات.", "error");
        setStatus((error && error.message) || "تعذر تصدير المرفقات.", true);
      });
  }

  document.addEventListener("click", function (event) {
    var target = event.target;
    if (!target || !target.closest) {
      return;
    }
    var button = target.closest("[data-aj-nafs-trap-sheet]");
    if (!button) {
      return;
    }
    event.preventDefault();
    event.stopPropagation();
    event.stopImmediatePropagation();
    var raw = button.getAttribute("data-aj-nafs-trap-sheet") || "";
    var bar = raw.indexOf("|");
    var domain = bar >= 0 ? raw.slice(0, bar) : raw;
    var skill = bar >= 0 ? raw.slice(bar + 1) : "";
    load(domain, skill);
  }, true);

  window.NafsRemedialPlan = {
    exportAttachments: exportAttachments
  };
}());
