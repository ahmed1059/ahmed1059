/* أس مرفوع واحد: dir=ltr ورقم هندي داخل <sup> فوق الأساس. */
(function (root) {
  "use strict";

  var EASTERN = "٠١٢٣٤٥٦٧٨٩";
  var SUP_MAP = {
    "¹": "1",
    "²": "2",
    "³": "3",
    "⁴": "4",
    "⁵": "5",
    "⁶": "6",
    "⁷": "7",
    "⁸": "8",
    "⁹": "9",
    "⁰": "0"
  };

  function eastern(text) {
    return String(text == null ? "" : text).replace(/[0-9]/g, function (digit) {
      return EASTERN.charAt(Number(digit));
    });
  }

  function atom(base, exp) {
    return (
      '<span class="math-atom" dir="ltr">' +
      eastern(base) +
      "<sup>" +
      eastern(exp) +
      "</sup></span>"
    );
  }

  function apply(text, keep) {
    function put(base, exp) {
      var html = atom(base, exp);
      return keep ? keep(html) : html;
    }
    var out = String(text == null ? "" : text);
    out = out.replace(
      /([0-9٠-٩۰-۹]*[أ-يA-Za-zπΩµα])\^([0-9٠-٩۰-۹]+)/g,
      function (_m, base, exp) {
        return put(base, exp);
      }
    );
    out = out.replace(
      /([0-9٠-٩۰-۹]*[أ-يA-Za-zπΩµα])([²³⁴⁵⁶⁷⁸⁹⁰¹]+)/g,
      function (_m, base, exp) {
        var digits = String(exp)
          .split("")
          .map(function (ch) {
            return SUP_MAP[ch] || ch;
          })
          .join("");
        return put(base, digits);
      }
    );
    out = out.replace(
      /((?:[0-9٠-٩۰-۹]+\s*[×xX*]\s*)?[0-9٠-٩۰-۹]+)\^([0-9٠-٩۰-۹]+)/g,
      function (_m, base, exp) {
        return put(base, exp);
      }
    );
    out = out.replace(
      /((?:[0-9٠-٩۰-۹]+\s*[×xX*]\s*)?[0-9٠-٩۰-۹]+)([²³⁴⁵⁶⁷⁸⁹⁰¹]+)/g,
      function (_m, base, exp) {
        var digits = String(exp)
          .split("")
          .map(function (ch) {
            return SUP_MAP[ch] || ch;
          })
          .join("");
        return put(base, digits);
      }
    );
    return out;
  }

  root.MathSup = { eastern: eastern, atom: atom, apply: apply };
})(typeof window !== "undefined" ? window : this);
