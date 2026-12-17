/* Embeddable widget bundle v1. Loaded by /widget.js?id=<widget id>. Vanilla JS, no dependencies.
   Never uses innerHTML: all owner-supplied text goes through textContent. */
(function () {
  "use strict";
  var me = document.currentScript;
  var id = me && me.getAttribute("data-widget-id");
  var api = me && me.getAttribute("data-api");
  if (!id || !api) return;

  function h(tag, attrs, kids) {
    var n = document.createElement(tag);
    Object.keys(attrs || {}).forEach(function (k) {
      if (k === "style") n.style.cssText = attrs[k];
      else if (k === "text") n.textContent = attrs[k];
      else n.setAttribute(k, attrs[k]);
    });
    (kids || []).forEach(function (c) { n.appendChild(c); });
    return n;
  }
  function uuid() {
    if (window.crypto && crypto.randomUUID) return crypto.randomUUID();
    return "k" + Date.now().toString(36) + Math.random().toString(36).slice(2, 12);
  }

  function render(cfg) {
    var d = cfg.display || {};
    var color = d.theme_color || "#2563eb";
    var pos = d.position || "inline";
    var host = document.getElementById("flywidget-" + cfg.id);
    if (!host) { host = h("div", { id: "flywidget-" + cfg.id }); document.body.appendChild(host); }

    var css = "font:14px/1.4 system-ui,sans-serif;border:1px solid #ddd;border-radius:8px;padding:16px;background:#fff;color:#111;max-width:360px;box-sizing:border-box;position:relative;";
    if (pos === "bottom-right") css += "position:fixed;right:16px;bottom:16px;box-shadow:0 4px 20px rgba(0,0,0,.2);z-index:2147483000;";
    if (pos === "center") css += "position:fixed;left:50%;top:50%;transform:translate(-50%,-50%);box-shadow:0 4px 30px rgba(0,0,0,.3);z-index:2147483000;width:90%;";
    var box = h("div", { style: css + (d.delay_seconds ? "display:none;" : "") });

    if (pos !== "inline") {
      var close = h("button", { type: "button", "aria-label": "Close", text: "\u00d7", style: "position:absolute;top:4px;right:8px;border:0;background:none;font-size:20px;cursor:pointer;" });
      close.addEventListener("click", function () { box.style.display = "none"; });
      box.appendChild(close);
    }
    box.appendChild(h("h3", { text: cfg.title, style: "margin:0 0 6px;font-size:16px;" }));
    if (cfg.description) box.appendChild(h("p", { text: cfg.description, style: "margin:0 0 10px;" }));

    var form = h("form", { novalidate: "novalidate" });
    var inputs = {};
    (cfg.fields || []).forEach(function (f) {
      var input = f.type === "textarea" ? h("textarea", { rows: "3" }) : h("input", { type: f.type === "email" ? "email" : f.type === "tel" ? "tel" : "text" });
      input.name = f.name;
      input.maxLength = f.max_length;
      input.style.cssText = "width:100%;box-sizing:border-box;padding:8px;margin:4px 0 10px;border:1px solid #ccc;border-radius:4px;font:inherit;";
      inputs[f.name] = input;
      form.appendChild(h("label", { text: f.label + (f.required ? " *" : ""), style: "display:block;font-weight:600;" }));
      form.appendChild(input);
    });
    // Honeypot: invisible to humans, tempting to bots.
    var hp = h("input", { type: "text", name: "hp_website", tabindex: "-1", autocomplete: "off", "aria-hidden": "true" });
    form.appendChild(h("div", { "aria-hidden": "true", style: "position:absolute;left:-9999px;width:1px;height:1px;overflow:hidden;" }, [hp]));

    var btn = h("button", { type: "submit", text: cfg.button_text, style: "background:" + color + ";color:#fff;border:0;border-radius:6px;padding:9px 16px;font:inherit;cursor:pointer;" });
    var msg = h("p", { role: "status", style: "margin:10px 0 0;" });
    form.appendChild(btn);
    box.appendChild(form);
    box.appendChild(msg);

    var key = uuid(); // same key for retries of the same attempt -> the server stores it once
    form.addEventListener("submit", function (e) {
      e.preventDefault();
      btn.disabled = true; msg.textContent = "";
      var data = {};
      Object.keys(inputs).forEach(function (k) { data[k] = inputs[k].value; });
      fetch(api + "/submissions", {
        method: "POST",
        headers: { "Content-Type": "application/json", "Idempotency-Key": key },
        body: JSON.stringify({ widget_id: cfg.id, data: data, hp_website: hp.value, page_url: location.href })
      }).then(function (r) {
        return r.json().catch(function () { return {}; }).then(function (j) { return { ok: r.ok, status: r.status, j: j }; });
      }).then(function (res) {
        if (res.ok) { form.style.display = "none"; msg.textContent = cfg.success_message; key = uuid(); return; }
        var e = res.j.error || {};
        var first = e.details && e.details[0];
        msg.textContent = first ? (first.field + ": " + first.message) : (e.message || ("Error " + res.status));
        btn.disabled = false;
      }).catch(function () { msg.textContent = "Network error, please try again."; btn.disabled = false; });
    });

    host.appendChild(box);
    if (d.delay_seconds) setTimeout(function () { box.style.display = ""; }, d.delay_seconds * 1000);
  }

  fetch(api + "/widgets/" + encodeURIComponent(id) + "/config")
    .then(function (r) { if (!r.ok) throw new Error("config " + r.status); return r.json(); })
    .then(render)
    .catch(function (e) { if (window.console) console.warn("[widget]", e.message); });
})();
