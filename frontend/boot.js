// Decides what the page shows, then starts app.js.
//
// Opened as a file, or served by anything other than frontend/server.py: the league baked
// into data.js. Served by server.py: any league on the server (?league=<key>), plus the saved
// models and the RAG if one is connected. window.WAIVER_SERVER holds the server's status, or null.
(function () {
  "use strict";
  window.WAIVER_SERVER = null;
  function start() {
    var s = document.createElement("script");
    s.src = "app.js";
    document.body.appendChild(s);
  }
  if (!/^http/.test(location.protocol)) { start(); return; }
  var wanted = new URLSearchParams(location.search).get("league");
  fetch("/api/status").then(function (r) { return r.ok ? r.json() : null; }).then(function (status) {
    if (!status || !status.server) return;
    window.WAIVER_SERVER = status;
    if (!wanted) return;
    return fetch("/api/league?key=" + encodeURIComponent(wanted)).then(function (r) {
      return r.json().then(function (body) {
        if (!r.ok) throw new Error(body.error || "That league could not be loaded.");
        window.WAIVER_DATA = body;
      });
    });
  }).catch(function (err) {
    window.WAIVER_LOAD_ERROR = err && err.message ? err.message : "The server did not answer.";
  }).then(start);
})();
