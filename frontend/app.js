(function () {
  "use strict";

  var D = window.WAIVER_DATA;
  var $ = function (id) { return document.getElementById(id); };
  if (!D) { $("missing").hidden = false; document.querySelector("main").hidden = true; return; }

  var POSITIONS = ["QB", "RB", "WR", "TE", "K", "D/ST"];
  var POS_WORD = { QB: "quarterback", RB: "running back", WR: "wide receiver", TE: "tight end", K: "kicker", "D/ST": "defense" };
  var PAGE = 60;
  var WEEK = D.league.week;
  var SERVER = window.WAIVER_SERVER;               // null when the page is opened as a file
  var KEY = D.key || D.inventory.folder;          // which league on the server this page shows
  var RAG = !!(SERVER && SERVER.rag && SERVER.rag.connected);
  // Which number the page calls "model points": the saved network's when it scored this league,
  // otherwise the single-week notebook model re-run on the export.
  var MODEL = D.players.some(function (p) { return p.nn != null; }) ? "nn" : "model";
  var state = { pos: "ALL", q: "", onlyProj: true, hideInjured: false, sort: "weekProj", dir: -1, shown: PAGE };
  var byId = {};
  D.players.forEach(function (p) { byId[p.id] = p; p.opp = p.next && p.next.length ? p.next[0][1] : undefined; });

  // ---------------------------------------------------------------- helpers

  function esc(v) {
    return String(v == null ? "" : v).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function fmt(v, digits) {
    return v == null ? "–" : Number(v).toFixed(digits == null ? 1 : digits);
  }
  function words(key) {
    return key.replace(/([a-z])([A-Z0-9])/g, "$1 $2").replace(/([0-9])([A-Za-z])/g, "$1 $2")
      .replace(/^./, function (c) { return c.toUpperCase(); }).replace(/ To /g, " to ");
  }
  function day(ms) {
    if (!ms) return "–";
    return new Date(ms).toLocaleDateString(undefined, { month: "short", day: "numeric" });
  }
  function injuryLabel(v) {
    if (!v || v === "ACTIVE") return "";
    return { INJURY_RESERVE: "IR", QUESTIONABLE: "Q", DOUBTFUL: "D", OUT: "Out" }[v] || v;
  }
  // The injury RAG's latest status per player name, from reports before this week:
  // { status: "Out", level: 0 healthy .. 0.4 questionable .. 0.75 doubtful .. 0.9 out .. 1 IR, week }.
  // Empty unless the server has the RAG connected.
  var RAG_STATUS = (RAG && window.WAIVER_RAG_STATUS) || {};
  var RAG_COUNTS = Object.keys(RAG_STATUS).length > 0;
  function ragSays(p) { return RAG_STATUS[p.name] || null; }
  function ragOut(p) { var r = ragSays(p); return !!r && r.level >= 0.75; }
  // A player counts as healthy unless ESPN's designation or the RAG's latest report says
  // out, doubtful or injured reserve. Either one is enough to keep him out of a recommendation.
  function healthy(p) {
    return ["OUT", "INJURY_RESERVE", "DOUBTFUL"].indexOf(p.injury) < 0 && !ragOut(p);
  }
  // The short tag beside a name: ESPN's designation, else the RAG's.
  function injuryTag(p) {
    var espn = injuryLabel(p.injury), r = ragSays(p);
    if (espn && espn !== "NORMAL") return espn;
    if (!r || r.level < 0.25) return "";
    return (r.level >= 1 ? "IR" : r.level >= 0.9 ? "Out" : r.level >= 0.75 ? "D" : r.level >= 0.4 ? "Q" : "Ltd") + " · RAG";
  }
  // Why a player is flagged, in words, or "" when nothing flags him.
  function hurtWord(p) {
    var espn = !p.injury || p.injury === "ACTIVE" || p.injury === "NORMAL" ? ""
      : { QUESTIONABLE: "questionable", DOUBTFUL: "doubtful", OUT: "out", INJURY_RESERVE: "on injured reserve",
          SUSPENSION: "suspended", DAY_TO_DAY: "day to day" }[p.injury] || p.injury.replace(/_/g, " ").toLowerCase();
    var r = ragSays(p), rag = r && r.level >= 0.25 ? r.status.toLowerCase() + " in the week " + r.week + " injury report" : "";
    return espn && rag ? espn + " in the export, " + rag : espn || rag;
  }
  function tile(value, label) {
    return '<div class="tile"><b>' + esc(value) + "</b><span>" + esc(label) + "</span></div>";
  }
  function change(v) {
    if (v == null || Math.abs(v) < 0.05) return "";
    return ' <small class="' + (v > 0 ? "up" : "down") + '">' + (v > 0 ? "+" : "") + fmt(v) + "</small>";
  }

  // Faces and logos come from ESPN's image host, keyed by the same player id
  // and team abbreviation the export uses. Initials show if an image is missing.
  function logoUrl(team) {
    if (!team || team === "None" || team === "FA") return "";
    return "https://a.espncdn.com/i/teamlogos/nfl/500/" + encodeURIComponent(team.toLowerCase()) + ".png";
  }
  function face(p, size) {
    var initials = p.name.split(/\s+/).map(function (w) { return w.charAt(0); }).join("").slice(0, 2).toUpperCase();
    var logo = logoUrl(p.team), isTeam = p.pos === "D/ST";
    var src = isTeam ? logo : "https://a.espncdn.com/i/headshots/nfl/players/full/" + encodeURIComponent(p.id) + ".png";
    return '<span class="face"' + (size ? ' style="--s:' + size + 'px"' : "") + "><i>" + esc(initials) + "</i>" +
      (src ? '<img class="head' + (isTeam ? " crest" : "") + '" loading="lazy" alt="" src="' + src + '" onerror="this.remove()">' : "") +
      (!isTeam && logo ? '<img class="logo" loading="lazy" alt="" src="' + logo + '" onerror="this.remove()">' : "") + "</span>";
  }
  function oppText(p) {
    if (p.opp === undefined) return "";
    return p.opp ? "vs " + p.opp : "bye";
  }
  function who(p, extra) {
    var inj = injuryTag(p);
    return '<div class="who">' + face(p) + '<div class="who-text"><b>' + esc(p.name) +
      (inj ? '<span class="tag injury">' + esc(inj) + "</span>" : "") + "</b><span>" + esc(p.pos) +
      (p.posRank ? " #" + p.posRank : "") + " · " + esc(p.team) + (extra ? " · " + esc(extra) : "") + "</span></div></div>";
  }
  function spark(trend) {
    // expert rank by week; a lower rank is better, so the line rises as the rank improves
    if (!trend || trend.length < 2) return "";
    var w = 64, h = 22, ys = trend.map(function (t) { return t[1]; });
    var lo = Math.min.apply(null, ys), hi = Math.max.apply(null, ys), span = hi - lo || 1;
    var pts = trend.map(function (t, i) {
      return (2 + (i * (w - 4)) / (trend.length - 1)).toFixed(1) + "," + (2 + ((t[1] - lo) / span) * (h - 4)).toFixed(1);
    });
    var first = trend[0], last = trend[trend.length - 1];
    return '<svg class="spark" width="' + w + '" height="' + h + '" role="img" aria-label="Expert rank week ' +
      first[0] + " " + first[1] + ", week " + last[0] + " " + last[1] + '"><polyline class="trend" points="' +
      pts.join(" ") + '"/></svg>';
  }

  // ---------------------------------------------------------------- board

  var COLUMNS = [
    { key: "name", label: "Player", text: true },
    { key: "weekProj", label: "Wk " + WEEK + " proj", title: "ESPN projected points this week" },
    { key: MODEL, label: "Model", title: MODEL === "nn" ? "Points predicted by the saved neural network (score_model.pkl) from this week's projection"
      : "Single-week notebook model, scored from this week's projection" },
    { key: "avg", label: "Avg", title: "Average points per game this season" },
    { key: "owned", label: "Rostered", title: "Percent of ESPN leagues that roster the player, with the latest change" },
    { key: "trend", label: "Rank trend", nosort: true, cls: "hide-sm", title: "Average expert rank by week" }
  ];

  function filtered() {
    var q = state.q.trim().toLowerCase();
    var rows = D.players.filter(function (p) {
      if (state.pos !== "ALL" && p.pos !== state.pos) return false;
      if (state.onlyProj && p.weekProj == null) return false;
      if (state.hideInjured && injuryTag(p)) return false;
      if (q && (p.name + " " + p.team).toLowerCase().indexOf(q) < 0) return false;
      return true;
    });
    var k = state.sort, dir = state.dir;
    rows.sort(function (a, b) {
      var x = a[k], y = b[k];
      if (x == null && y == null) return 0;
      if (x == null) return 1;
      if (y == null) return -1;
      if (typeof x === "string") return dir * x.localeCompare(y);
      return dir * (x - y) || b.owned - a.owned;
    });
    return rows;
  }

  function renderChips() {
    var base = D.players.filter(function (p) { return !state.onlyProj || p.weekProj != null; });
    $("pos-chips").innerHTML = ["ALL"].concat(POSITIONS).map(function (pos) {
      var n = pos === "ALL" ? base.length : base.filter(function (p) { return p.pos === pos; }).length;
      return '<button class="chip" data-pos="' + pos + '" aria-pressed="' + (state.pos === pos) + '">' +
        (pos === "ALL" ? "All" : pos) + "<small>" + n + "</small></button>";
    }).join("");
  }

  function renderBoard() {
    document.querySelector("#board thead").innerHTML = "<tr>" + COLUMNS.map(function (c) {
      var cls = (c.text ? "" : "num") + (state.sort === c.key ? " sorted" : "") + (c.cls ? " " + c.cls : "");
      var arrow = state.sort === c.key ? (state.dir < 0 ? " ↓" : " ↑") : "";
      return '<th class="' + cls + '"' + (c.nosort ? "" : ' data-sort="' + c.key + '"') +
        (c.title ? ' title="' + esc(c.title) + '"' : "") + ">" + esc(c.label) + arrow + "</th>";
    }).join("") + "</tr>";

    var rows = filtered();
    document.querySelector("#board tbody").innerHTML = rows.slice(0, state.shown).map(function (p) {
      return '<tr tabindex="0" data-id="' + esc(p.id) + '"><td>' + who(p, oppText(p)) + "</td>" +
        '<td class="num big">' + fmt(p.weekProj) + "</td>" +
        '<td class="num">' + fmt(p[MODEL]) + "</td>" +
        '<td class="num">' + fmt(p.avg) + "</td>" +
        '<td class="num">' + fmt(p.owned) + "%" + change(p.ownedChange) +
        '<span class="bar"><i style="width:' + Math.max(0, Math.min(100, p.owned || 0)) + '%"></i></span></td>' +
        '<td class="num hide-sm">' + spark(p.rankTrend) + "</td></tr>";
    }).join("") || '<tr><td colspan="' + COLUMNS.length + '" class="muted">No players match these filters.</td></tr>';

    $("board-count").textContent = rows.length + " of " + D.players.length + " available players";
    $("board-foot").innerHTML = rows.length > state.shown
      ? "Showing " + state.shown + ' of ' + rows.length + '. <button id="more">Show ' + PAGE + " more</button>" : "";
  }

  // ---------------------------------------------------------------- drawer

  function statList(obj) {
    var keys = Object.keys(obj || {});
    if (!keys.length) return '<p class="muted">Nothing in the export.</p>';
    return '<div class="stat-list">' + keys.map(function (k) {
      return "<div><span>" + esc(words(k)) + "</span><b>" + fmt(obj[k], obj[k] % 1 ? 2 : 0) + "</b></div>";
    }).join("") + "</div>";
  }

  function openPlayer(id) {
    var p = byId[id];
    if (!p) return;
    var html = '<div class="drawer-hero">' + face(p, 84) + "<div><h2>" + esc(p.name) + "</h2><p>" +
      esc(p.pos) + (p.posRank ? " #" + p.posRank : "") + " · " + esc(p.team) +
      (hurtWord(p) ? " · " + esc(hurtWord(p)) : "") +
      (p.claimDate ? " · on waivers until " + day(p.claimDate) : "") + "</p></div></div>" +
      '<div class="drawer-pad"><div class="tiles">' +
      tile(fmt(p.weekProj), "week " + WEEK + " projection") +
      tile(fmt(p[MODEL]), "model points") +
      tile(fmt(p.avg), "average this season") +
      tile(fmt(p.total), "season total") +
      tile(fmt(p.owned) + "%", "rostered") +
      tile(fmt(p.started) + "%", "started") +
      tile("+" + p.leagueAdds + " / −" + p.leagueDrops, "adds / drops in league") +
      tile(p.adp ? fmt(p.adp) : "–", "average draft pick") +
      tile(p.lastSeasonTotal != null ? fmt(p.lastSeasonTotal) : "–", "last season total") +
      "</div>";

    if (p.next && p.next.length) {
      html += '<h3>Upcoming games</h3><div class="next">' + p.next.map(function (g) {
        return "<span>" + (g[1] ? '<img alt="" src="' + logoUrl(g[1]) + '" onerror="this.remove()">' : "") +
          "Wk " + g[0] + " · " + (g[1] ? esc(g[1]) : "bye") + "</span>";
      }).join("") + "</div>";
    }
    html += '<h3>Injury report</h3><div id="injury-box" class="injury-box">' + injuryText(p) + "</div>";
    if (p.outlook) html += "<h3>Week " + p.outlookWeek + " outlook</h3><p>" + esc(p.outlook) + "</p>";
    if (p.rankTrend.length > 1) {
      html += "<h3>Expert rank by week</h3><p>" + p.rankTrend.map(function (t) {
        return "Wk " + t[0] + ": <b>" + t[1] + "</b>";
      }).join(" · ") + "</p>";
    }
    if (p.history.length) {
      html += '<h3>Weeks on a roster in this league</h3><div class="table-scroll"><table class="grid"><thead><tr>' +
        '<th>Week</th><th>Team</th><th>Slot</th><th>Opp</th><th class="num">Proj</th><th class="num">Points</th></tr></thead><tbody>' +
        p.history.map(function (h) {
          return "<tr><td>" + h.week + "</td><td>" + esc(h.team) + "</td><td>" + esc(h.slot) + "</td><td>" + esc(h.opp || "–") +
            '</td><td class="num">' + fmt(h.proj) + '</td><td class="num">' + fmt(h.pts) + "</td></tr>";
        }).join("") + "</tbody></table></div>";
    }
    html += "<h3>Week " + WEEK + " projected stats</h3>" + statList(p.weekProjStats);
    html += "<h3>Season stats</h3>" + statList(p.seasonStats);
    if (p.seasonOutlook) html += "<h3>Preseason outlook</h3><p>" + esc(p.seasonOutlook) + "</p>";
    html += "</div>";

    $("drawer-body").innerHTML = html;
    $("drawer").hidden = false;
    $("scrim").hidden = false;
    $("drawer").scrollTop = 0;
    $("drawer-close").focus();
    loadInjury(p);
  }

  // ---------------------------------------------------------------- injuries
  //
  // Two sources. The export always has ESPN's injury designation. When the server has the
  // injury RAG connected, its report replaces that line and says where it came from.

  var INJURY_WORDS = { QUESTIONABLE: "questionable", DOUBTFUL: "doubtful", OUT: "out", INJURY_RESERVE: "on injured reserve",
    SUSPENSION: "suspended", DAY_TO_DAY: "day to day" };
  function injuryLine(p) {
    if (!p.injury || p.injury === "ACTIVE" || p.injury === "NORMAL") return "No injury designation in this export.";
    return "Listed <b>" + esc(INJURY_WORDS[p.injury] || p.injury.replace(/_/g, " ").toLowerCase()) + "</b> in this export.";
  }
  var RAG_OFF = SERVER ? "The injury RAG is not connected to the server, so this is ESPN's designation from the export."
    : "From the league export. Run the local server with the injury RAG connected for a fuller report.";
  function injuryText(p) {
    return "<p>" + injuryLine(p) + '</p><p class="source">' + (RAG && SERVER.rag.injuryReports ? "Asking the injury RAG…" : RAG_OFF) + "</p>";
  }
  function sourcesHtml(sources) {
    if (!sources || !sources.length) return "";
    return '<ul class="sources">' + sources.map(function (s) {
      if (typeof s === "string") return "<li>" + esc(s) + "</li>";
      var safe = /^https?:\/\//.test(s.url || "");
      return "<li>" + (safe ? '<a href="' + esc(s.url) + '" target="_blank" rel="noopener">' + esc(s.title || s.url) + "</a>" : esc(s.title || "")) + "</li>";
    }).join("") + "</ul>";
  }
  function paragraphs(text) { return "<p>" + esc(text).replace(/\n+/g, "</p><p>") + "</p>"; }
  var injuryFor = null;
  function loadInjury(p) {
    injuryFor = p.id;
    if (!(RAG && SERVER.rag.injuryReports)) return;
    fetch("/api/injury?key=" + encodeURIComponent(KEY) + "&player=" + encodeURIComponent(p.id)).then(function (r) {
      return r.json().then(function (body) { if (!r.ok) throw new Error(body.error); return body; });
    }).then(function (body) {
      if (injuryFor !== p.id || !$("injury-box")) return;
      $("injury-box").innerHTML = paragraphs(body.text) + sourcesHtml(body.sources) +
        '<p class="source">From the injury RAG. ESPN designation in the export: ' + injuryLine(p).replace(/<\/?b>/g, "") + "</p>";
    }).catch(function () {
      if (injuryFor !== p.id || !$("injury-box")) return;
      $("injury-box").innerHTML = "<p>" + injuryLine(p) + '</p><p class="source">The injury RAG did not answer, so this is ESPN\'s designation from the export.</p>';
    });
  }
  function closeDrawer() { $("drawer").hidden = true; $("scrim").hidden = true; }

  // ---------------------------------------------------------------- ask the decider
  //
  // Answers come from the export alone: the available pool, the chosen team's
  // roster, ESPN's projection and the season average. To put an LLM in front of
  // it later, define window.WAIVER_ASK(question, context) returning text (or a
  // promise of text); the page calls it and falls back to the answer below.

  var TEAM_KEY = "waiverDecider.myTeam";
  var myTeam = null;
  var rostered = [];
  D.league.teams.forEach(function (t) {
    (t.roster || []).forEach(function (r) { r.fantasyTeam = t.name; rostered.push(r); });
  });

  function norm(s) { return String(s).toLowerCase().replace(/[^a-z0-9 ]/g, "").replace(/\s+/g, " ").trim(); }
  var nameIndex = D.players.map(function (p) { return { p: p, avail: true }; })
    .concat(rostered.map(function (p) { return { p: p, avail: false }; }))
    .map(function (e) {
      e.n = norm(e.p.name);
      var parts = e.n.split(" ").filter(function (w) { return ["jr", "sr", "ii", "iii", "iv", "dst"].indexOf(w) < 0; });
      e.last = parts[parts.length - 1] || "";
      return e;
    });

  // How many single-key slips apart two words are (a swapped pair counts as one).
  function slips(a, b) {
    if (Math.abs(a.length - b.length) > 2) return 9;
    var prev2 = null, prev = [], cur, i, j;
    for (j = 0; j <= b.length; j++) prev[j] = j;
    for (i = 1; i <= a.length; i++) {
      cur = [i];
      for (j = 1; j <= b.length; j++) {
        cur[j] = Math.min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
        if (prev2 && i > 1 && j > 1 && a[i - 1] === b[j - 2] && a[i - 2] === b[j - 1]) cur[j] = Math.min(cur[j], prev2[j - 2] + 1);
      }
      prev2 = prev; prev = cur;
    }
    return prev[b.length];
  }

  function mentioned(text) {
    var t = " " + norm(text) + " ";
    var hits = nameIndex.filter(function (e) { return t.indexOf(" " + e.n + " ") >= 0; });
    if (!hits.length) {
      hits = nameIndex.filter(function (e) { return e.last.length >= 4 && t.indexOf(" " + e.last + " ") >= 0; });
      hits.sort(function (a, b) { return value(b.p) - value(a.p); });
      var seenLast = {};
      hits = hits.filter(function (e) { if (seenLast[e.last]) return false; seenLast[e.last] = 1; return true; });
    }
    if (!hits.length) {
      // A first and last name one slip away from a real one ("Tyjae Spers") is read as that player.
      var w = norm(text).split(" "), pairs = [];
      for (var i = 0; i + 1 < w.length; i++) pairs.push(w[i] + " " + w[i + 1]);
      hits = nameIndex.filter(function (e) {
        return e.n.length >= 8 && e.n.indexOf(" ") > 0 && pairs.some(function (pair) { return slips(pair, e.n) === 1; });
      });
      hits.forEach(function (e) { e.guessed = true; });
    }
    var seen = {};
    return hits.filter(function (e) { if (seen[e.p.id]) return false; seen[e.p.id] = 1; return true; }).slice(0, 2);
  }

  // Drop what the manager says they do NOT want ("I don't need a running back,
  // show me tight ends") so the position that is left is the one being asked for.
  function withoutNegated(text) {
    return text.toLowerCase().replace(/\b(?:don'?t|do not|not|no|without)\b[^,.;!?]*?(?=,|\.|;|!|\?|\bbut\b|\bshow\b|\bgive\b|$)/g, " ");
  }

  // Position words with one slip in them ("quaterback", "tihgt end") are put right before
  // the position is read. Real words that sit one letter from a position word are left alone.
  var POS_WORDS = ["quarterback", "quarterbacks", "running", "receiver", "receivers", "wideout", "wideouts", "kicker", "kickers", "defense", "halfback", "tailback"];
  var NOT_TYPOS = ["received", "receive", "receives", "kicked", "ticker", "cunning", "gunning", "might", "right", "night", "light", "sight", "fight", "eight"];
  function spelled(text) {
    var w = text.replace(/-/g, " ").split(/\s+/);
    return w.map(function (word, i) {
      var bare = word.replace(/[^a-z]/g, "");
      if (NOT_TYPOS.indexOf(bare) >= 0 || POS_WORDS.indexOf(bare) >= 0) return word;
      if (/^ends?\b/.test(w[i + 1] || "") && bare !== "tight" && (bare === "tite" || slips(bare, "tight") === 1)) return "tight";
      if (bare.length < 6) return word;
      var fix = POS_WORDS.filter(function (p) { return slips(bare, p) === 1; })[0];
      return fix || word;
    }).join(" ");
  }

  function posFrom(text) {
    var t = spelled(withoutNegated(text));
    if (/\bqbs?\b|quarterback/.test(t)) return "QB";
    if (/\brbs?\b|running ?back|halfback|tailback/.test(t)) return "RB";
    if (/\bwrs?\b|receiver|wideout/.test(t)) return "WR";
    if (/\btes?\b|tight ?end/.test(t)) return "TE";
    if (/kicker|\bk\b/.test(t)) return "K";
    if (/d\/?st\b|defen[cs]e/.test(t)) return "D/ST";
    return null;
  }

  // One number per available player: this week's projection weighted with what
  // the player has averaged. The average counts for at most 1.5x the projection,
  // so one big game does not carry a player ESPN expects little from.
  function value(p) {
    if (p.weekProj == null) return p.avg || 0;
    return 0.6 * p.weekProj + 0.4 * Math.min(p.avg || 0, 1.5 * p.weekProj);
  }
  // What a rostered player is worth keeping for: the better of the season
  // average and this week's projection, so a bye or a knock does not make a
  // starter look droppable.
  function keep(r) {
    return Math.max(r.avg || 0, r.weekProj || 0);
  }
  function pool(pos) {
    return D.players.filter(function (p) { return p.pos === pos && p.weekProj != null && healthy(p); })
      .sort(function (a, b) { return value(b) - value(a); });
  }
  function mine(pos) {
    if (!myTeam) return [];
    return myTeam.roster.filter(function (r) { return r.pos === pos; })
      .sort(function (a, b) { return keep(b) - keep(a); });
  }
  function droppable(pos) {
    var list = mine(pos).filter(function (r) { return r.slot !== "IR"; });
    return list[list.length - 1] || null;
  }
  function usage(p) {
    var s = p.weekProjStats || {}, bits = [];
    if (p.pos === "QB" && s.passingAttempts) bits.push(fmt(s.passingAttempts) + " pass attempts");
    if (s.rushingAttempts >= 1 && p.pos !== "QB") bits.push(fmt(s.rushingAttempts) + " carries");
    if (s.receivingTargets >= 1) bits.push(fmt(s.receivingTargets) + " targets");
    return bits.join(", ");
  }

  var picked = [];   // names of the players the current answer shows, for the injury RAG
  function pick(p, opts) {
    opts = opts || {};
    if (picked.indexOf(p.name) < 0) picked.push(p.name);
    var avail = !!byId[p.id];
    var sub = [p.pos + " · " + p.team];
    if (avail && oppText(p)) sub.push(oppText(p));
    if (opts.sub) sub.push(opts.sub); else if (avail && usage(p)) sub.push(usage(p) + " projected");
    var inj = injuryTag(p);
    return '<button class="pick" type="button"' + (avail ? ' data-id="' + esc(p.id) + '"' : " disabled") + ">" +
      (opts.rank ? '<span class="rank">' + opts.rank + "</span>" : "") + face(p, 36) +
      '<span class="who-text"><b>' + esc(p.name) + (inj ? '<span class="tag injury">' + esc(inj) + "</span>" : "") +
      "</b><span>" + esc(sub.join(" · ")) + "</span></span>" +
      '<span class="pts">' + fmt(p.weekProj) + "<small>avg " + fmt(p.avg) + "</small></span></button>";
  }

  var METHOD = '<p class="note">Ranked on 60% this week\'s ESPN projection and 40% season average. A pickup has to beat ' +
    "the better of a rostered player\'s average and projection. Players listed out, doubtful or on IR are left off" +
    (RAG_COUNTS ? ", by ESPN or by the injury RAG's latest report from before week " + WEEK : "") +
    ". Numbers are from the " + esc(D.inventory.exportedAt || "latest") + " export.</p>";
  var NEED_TEAM = "<p>Pick your team at the top and I can weigh this against your roster.</p>";

  function topAt(pos) {
    var list = pool(pos).slice(0, 5);
    if (!list.length) return "<p>No healthy " + POS_WORD[pos] + " with a projection is available this week.</p>";
    var html = "<p>Top available " + POS_WORD[pos] + "s for week " + WEEK + ":</p>" +
      list.map(function (p, i) { return pick(p, { rank: i + 1 }); }).join("");
    if (myTeam) {
      var have = mine(pos), hurt = have.filter(function (r) { return !healthy(r); });
      var out = droppable(pos), best = list[0];
      if (hurt.length) {
        html += "<p>On your roster, " + hurt.map(function (r) {
          return "<b>" + esc(r.name) + "</b> is " + esc(hurtWord(r));
        }).join(" and ") + ".</p>";
      }
      if (out) {
        var gain = value(best) - keep(out);
        html += gain > 0.5
          ? '<p><b class="call">Add ' + esc(best.name) + "</b> and drop " + esc(out.name) + " (" + fmt(out.weekProj) +
            " projected, " + fmt(out.avg) + " average). That rates about " + fmt(gain) + " points better.</p>"
          : "<p>None of these rates above " + esc(out.name) + ", your lowest-rated " + POS_WORD[pos] +
            ", so <b class=\"call\">hold</b> unless you need the depth.</p>";
      } else {
        html += '<p>You have no ' + POS_WORD[pos] + ' on your roster, so <b class="call">add ' + esc(best.name) + "</b>.</p>";
      }
    }
    return html + METHOD;
  }

  function upgrades() {
    if (!myTeam) {
      var all = D.players.filter(function (p) { return p.weekProj != null && healthy(p) && p.pos !== "K" && p.pos !== "D/ST"; })
        .sort(function (a, b) { return value(b) - value(a); }).slice(0, 5);
      return "<p>The best available players this week, any position:</p>" +
        all.map(function (p, i) { return pick(p, { rank: i + 1 }); }).join("") + NEED_TEAM + METHOD;
    }
    var swaps = [];
    POSITIONS.forEach(function (pos) {
      var best = pool(pos)[0], out = droppable(pos);
      if (!best) return;
      var gain = out ? value(best) - keep(out) : value(best);
      if (gain > 0.5) swaps.push({ add: best, drop: out, gain: gain });
    });
    swaps.sort(function (a, b) { return b.gain - a.gain; });
    if (!swaps.length) {
      return "<p>Nobody available rates above the lowest-rated player at the same position on <b>" + esc(myTeam.name) +
        '</b>. <b class="call">Stand pat</b> this week.</p>' + METHOD;
    }
    return "<p>Best swaps for <b>" + esc(myTeam.name) + "</b>, biggest gain first. Each one beats a player you already have at that position:</p>" +
      swaps.slice(0, 4).map(function (s, i) {
        return pick(s.add, { rank: i + 1, sub: s.drop ? "drop " + s.drop.name + " · +" + fmt(s.gain) : "open spot · +" + fmt(s.gain) });
      }).join("") + METHOD;
  }

  function verdict(entry) {
    var p = entry.p;
    if (!entry.avail) {
      return pick(p) + "<p><b>" + esc(p.name) + "</b> is on " + esc(p.fantasyTeam) + "'s roster, so not available." +
        (myTeam && p.fantasyTeam === myTeam.name ? " Ask “who should I drop?” to see how your roster rates." : "") + "</p>";
    }
    var list = pool(p.pos), rank = list.indexOf(p) + 1;
    var html = pick(p) + "<p>" + (entry.guessed ? "Reading that as " + esc(p.name) + ". " : "") + (rank ? "Rates #" + rank + " of " + list.length + " available " + POS_WORD[p.pos] + "s this week. " : "") +
      "Rostered in " + fmt(p.owned) + "% of ESPN leagues" +
      (p.ownedChange ? ", " + (p.ownedChange > 0 ? "up " : "down ") + fmt(Math.abs(p.ownedChange)) + " points" : "") + "." +
      (p[MODEL] != null ? " Our model has " + fmt(p[MODEL]) + " points." : "") + "</p>";
    if (!healthy(p)) {
      return html + '<p><b class="call">Pass for now.</b> Listed ' + esc(hurtWord(p)) + ", so a stash at best.</p>";
    }
    if (p.weekProj == null) return html + '<p><b class="call">Pass.</b> ESPN has no projection for this week.</p>';
    if (myTeam) {
      var out = droppable(p.pos), gain = out ? value(p) - keep(out) : value(p);
      html += gain > 0.5
        ? '<p><b class="call">Add.</b> ' + (out ? "Drop " + esc(out.name) + " (" + fmt(out.weekProj) + " projected, " + fmt(out.avg) +
          " average); this rates about " + fmt(gain) + " points better." : "You have no " + POS_WORD[p.pos] + " rostered.") + "</p>"
        : '<p><b class="call">Pass.</b> Every ' + POS_WORD[p.pos] + " on your roster rates higher; the closest is " + esc(out.name) + ".</p>";
    } else {
      html += rank && rank <= 5 ? '<p><b class="call">Worth a claim</b> if you need a ' + POS_WORD[p.pos] + ".</p>"
        : rank && rank <= 15 ? '<p><b class="call">Depth option.</b> Fine as a bench add, not a starter.</p>'
        : '<p><b class="call">Leave on the wire.</b> Better options are available.</p>';
      html += NEED_TEAM;
    }
    return html + METHOD;
  }

  function injuryNote(entry) {
    var p = entry.p;
    return pick(p) + "<p>" + injuryLine(p) + "</p>" +
      (p.outlook ? "<p>ESPN's week " + p.outlookWeek + " note: " + esc(p.outlook) + "</p>" : "") +
      (RAG ? "" : '<p class="note">' + RAG_OFF + "</p>");
  }

  function compare(a, b) {
    var hi = value(a.p) >= value(b.p) ? a : b, lo = hi === a ? b : a;
    var html = pick(a.p) + pick(b.p) + '<p><b class="call">' + esc(hi.p.name) + "</b> rates higher: " + fmt(hi.p.weekProj) +
      " projected and " + fmt(hi.p.avg) + " average, against " + fmt(lo.p.weekProj) + " and " + fmt(lo.p.avg) + " for " + esc(lo.p.name) + ".</p>";
    [a, b].forEach(function (e) {
      if (!e.avail) html += "<p>" + esc(e.p.name) + " is on " + esc(e.p.fantasyTeam) + "'s roster.</p>";
      else if (!healthy(e.p)) html += "<p>" + esc(e.p.name) + " is listed " + esc(hurtWord(e.p)) + ".</p>";
    });
    return html + METHOD;
  }

  function trending() {
    var list = D.players.filter(function (p) { return p.weekProj != null && p.ownedChange > 0; })
      .sort(function (a, b) { return b.ownedChange - a.ownedChange; }).slice(0, 5);
    if (!list.length) return "<p>No available player gained roster share in this export.</p>";
    return "<p>Available players being added fastest across ESPN leagues:</p>" + list.map(function (p, i) {
      return pick(p, { rank: i + 1, sub: "rostered " + fmt(p.owned) + "%, up " + fmt(p.ownedChange) });
    }).join("");
  }

  function dropAdvice() {
    if (!myTeam) return NEED_TEAM;
    var list = myTeam.roster.filter(function (r) { return r.slot !== "IR"; })
      .sort(function (a, b) { return keep(a) - keep(b); }).slice(0, 4);
    return "<p>The lowest-rated players on <b>" + esc(myTeam.name) + "</b> this week:</p>" +
      list.map(function (r, i) { return pick(r, { rank: i + 1, sub: r.slot === "BE" ? "bench" : "starting at " + r.slot }); }).join("") +
      "<p>Ask “who should I add?” to see who would replace them.</p>" + METHOD;
  }

  // "Who is injured on my team, and who should I swap in?" Everyone on the roster (outside the IR
  // slot) who is not expected to play gets the best healthy available player at his position;
  // questionable players are listed to check, not swapped.
  function injuredSwaps() {
    if (!myTeam) return "<p>Pick your team at the top and I can check your roster for injuries and who to swap in.</p>";
    var active = myTeam.roster.filter(function (r) { return r.slot !== "IR"; });
    var out = active.filter(function (r) { return !healthy(r); }).sort(function (a, b) { return keep(b) - keep(a); });
    var shaky = active.filter(function (r) { return healthy(r) && hurtWord(r); }).sort(function (a, b) { return keep(b) - keep(a); });
    var stashed = myTeam.roster.filter(function (r) { return r.slot === "IR"; });
    var html = "", used = {};
    if (!out.length) {
      html += "<p>Nobody in <b>" + esc(myTeam.name) + "</b>'s lineup or bench is listed out, doubtful or on injured reserve" +
        (shaky.length ? "." : ', so there is <b class="call">no swap to make</b> for injuries.') + "</p>";
    } else {
      html += "<p>Not expected to play for <b>" + esc(myTeam.name) + "</b> in week " + WEEK + ", with the best healthy replacement available:</p>";
      out.slice(0, 5).forEach(function (r) {
        var sub = pool(r.pos).filter(function (p) { return !used[p.id]; })[0];
        html += pick(r, { sub: hurtWord(r) + (r.slot === "BE" ? " · bench" : " · starting at " + r.slot) });
        if (sub) {
          used[sub.id] = 1;
          html += '<p><b class="call">Swap in ' + esc(sub.name) + "</b> for " + esc(r.name) + ":</p>" + pick(sub, { sub: "replaces " + r.name });
        } else {
          html += "<p>No healthy " + POS_WORD[r.pos] + " with a projection is available to replace him.</p>";
        }
      });
      html += "<p>A player listed out or on injured reserve can go in your IR slot if it is open, so you may not have to drop him.</p>";
    }
    if (shaky.length) {
      html += "<p>Questionable or limited, so keep them and check before kickoff:</p>" +
        shaky.slice(0, 5).map(function (r) { return pick(r, { sub: hurtWord(r) }); }).join("");
    }
    if (stashed.length) {
      html += "<p>Already in your IR slot: " + stashed.map(function (r) { return esc(r.name); }).join(", ") + ".</p>";
    }
    return html + METHOD;
  }

  var EXAMPLES = [
    "My tight end got injured. Who should I pick up?",
    "Who is injured on my team, and who should I swap in?",
    "Who should I add for my team?",
    "Best running back available",
    "Who should I drop?",
    "Who's trending?"
  ];

  function answer(q) {
    var names = mentioned(q), pos = posFrom(q), t = q.toLowerCase();
    if (names.length >= 2) return compare(names[0], names[1]);
    if (names.length === 1 && /\binjur|\bhurt\b|health|\bstatus\b|\bplaying\b|\bsuit up|\bgame[- ]time/.test(t)) return injuryNote(names[0]);
    if (names.length === 1) return verdict(names[0]);
    if (/trend|rising|hot\b|popular|everyone/.test(t)) return trending();
    if (pos) return topAt(pos);
    // A name we cannot match gets a plain "not found", never an answer about someone else.
    var unknown = /\b(?:add|pick up|claim|grab|drop|about|is|on)\s+([A-Z][\w'.-]+(?:\s+[A-Z][\w'.-]+)+)/.exec(q);
    if (unknown) {
      return "<p>I can't find <b>" + esc(unknown[1]) + "</b> among the available players or on a roster in this export. " +
        "Check the spelling, or search the board on the left.</p>";
    }
    if (/\binjur|\bhurt\b|banged up|\bhealth/.test(t)) return injuredSwaps();
    if (/\bdrop|\bcut\b|swap out|worst/.test(t)) return dropAdvice();
    // Only a waiver question gets picks; anything else gets the help text, not a guess.
    if (/\badd|pick ?ups?\b|waiver|\bclaim|upgrade|\bswap|replace|improve my|my (team|roster|lineup)/.test(t)) return upgrades();
    return "<p>I can answer from this week's export. Try a position (“best tight end”), a player (“should I add " +
      esc((pool("WR")[0] || D.players[0]).name) + "?”), two players to compare, “who is injured on my team?”, “who should I drop?”, or “who's trending?”.</p>";
  }

  function say(cls, html, stay) {
    var el = document.createElement("div");
    el.className = "msg " + cls;
    el.innerHTML = html;
    $("chat").appendChild(el);
    if (!stay) $("chat").scrollTop = cls === "bot" ? el.offsetTop - 8 : $("chat").scrollHeight;
  }

  // The rules above make every call. A custom window.WAIVER_ASK can replace the answer. With the
  // injury RAG connected, the reports on the players an answer names are added under it; an answer
  // that names nobody (a declined question, the help text) gets nothing added.
  function ragNews(q, names) {
    fetch("/api/ask", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ key: KEY, question: q, team: myTeam ? myTeam.id : null, players: names }) })
      .then(function (r) { return r.ok ? r.json() : null; })
      .then(function (reply) {
        if (!reply || !reply.text) return;
        say("bot", '<p class="note">Injury news on these players, from the RAG (reports from before week ' + WEEK + "):</p>" +
          paragraphs(reply.text) + sourcesHtml(reply.sources), true);
      }).catch(function () { /* the answer above stands on its own */ });
  }
  function ask(q) {
    q = q.trim();
    if (!q) return;
    say("user", esc(q));
    picked = [];
    var local = answer(q), names = picked.slice(0, 8);
    if (typeof window.WAIVER_ASK === "function") {
      var context = { week: WEEK, team: myTeam, available: D.players, league: D.league };
      Promise.resolve().then(function () { return window.WAIVER_ASK(q, context); }).then(function (reply) {
        var text = reply && typeof reply === "object" ? reply.text : reply;
        say("bot", text ? paragraphs(text) + sourcesHtml(reply.sources) : local);
      }).catch(function () { say("bot", local); });
      return;
    }
    say("bot", local);
    if (RAG && names.length) ragNews(q, names);
  }

  function setTeam(id) {
    myTeam = D.league.teams.filter(function (t) { return t.id === id; })[0] || null;
    try { localStorage.setItem(TEAM_KEY, id || ""); } catch (e) { /* private window: keep it for this visit only */ }
  }
  // The evaluation harness (frontend/eval/ask_eval.js) asks questions through this.
  window.WAIVER_ENGINE = { answer: answer, setTeam: setTeam };

  function renderAsk() {
    var saved = "";
    try { saved = localStorage.getItem(TEAM_KEY) || ""; } catch (e) { saved = ""; }
    var teams = D.league.teams.slice().sort(function (a, b) { return a.name.localeCompare(b.name, undefined, { numeric: true }); });
    $("my-team").innerHTML = '<option value="">Not set</option>' + teams.map(function (t) {
      return '<option value="' + esc(t.id) + '"' + (t.id === saved ? " selected" : "") + ">" + esc(t.name) + "</option>";
    }).join("");
    setTeam(saved);
    $("suggest").innerHTML = EXAMPLES.map(function (e) { return '<button type="button">' + esc(e) + "</button>"; }).join("");
    $("ask-source").textContent = RAG ? "Injury RAG connected" : "Rules only · RAG not connected";
    $("ask-source").title = SERVER && SERVER.rag && SERVER.rag.note ? "Injury RAG: " + SERVER.rag.note : "";
    $("ask-source").className = "ask-source" + (RAG ? " on" : "");
    say("bot", "<p>Ask who to pick up or drop in week " + WEEK + ". I rank the " + D.players.length +
      " available players from the league export" + (myTeam ? " against <b>" + esc(myTeam.name) + "</b>'s roster." : ". Pick your team above for add and drop calls.") + "</p>");
  }

  // ---------------------------------------------------------------- league tab

  function renderLeague() {
    var L = D.league, c = D.claims;
    var failed = Object.keys(c).filter(function (k) { return k.indexOf("FAILED") === 0; })
      .reduce(function (n, k) { return n + c[k]; }, 0);
    var teams = L.teams.slice().sort(function (a, b) { return a.waiverRank - b.waiverRank; });
    var claim = D.players.map(function (p) { return p.claimDate; }).filter(Boolean).sort()[0];
    $("tab-league").innerHTML = '<div class="tiles">' +
      tile(claim ? day(claim) : "–", "next waiver run") +
      tile(L.waiverDays.length + "×", "waiver runs a week, at " + L.waiverHour + ":00") +
      tile(c.EXECUTED || 0, "claims that went through") +
      tile(failed, "claims that failed") +
      tile(c.PENDING || 0, "claims pending") +
      "</div>" +
      '<div class="cols"><div><h2>Waiver order</h2><div class="table-scroll"><table class="grid"><thead><tr>' +
      '<th class="num">Order</th><th>Team</th><th class="num">Record</th><th class="num">Adds</th><th class="num">Drops</th></tr></thead><tbody>' +
      teams.map(function (t) {
        return '<tr><td class="num">' + t.waiverRank + "</td><td>" + esc(t.name) + '</td><td class="num">' + t.wins + "–" + t.losses +
          '</td><td class="num">' + t.adds + '</td><td class="num">' + t.drops + "</td></tr>";
      }).join("") + "</tbody></table></div></div>" +
      '<div><h2>Recent moves</h2><div class="controls"><select id="move-filter" aria-label="Filter moves">' +
      '<option value="">All moves</option><option value="ADDED">Adds</option><option value="DROPPED">Drops</option>' +
      '<option value="TRADE">Trades</option><option value="AVAILABLE">Dropped and still available</option></select></div>' +
      '<div class="table-scroll tall"><table class="grid"><thead><tr><th>Player</th><th>Move</th><th>Team</th><th>Date</th></tr></thead>' +
      '<tbody id="moves"></tbody></table></div></div></div>';
    renderMoves("");
    $("move-filter").addEventListener("change", function (e) { renderMoves(e.target.value); });
  }

  function renderMoves(filter) {
    var label = { DROPPED: "Dropped", "WAIVER ADDED": "Waiver add", "FA ADDED": "Free agent add", TRADE_SENT: "Traded away", TRADE_RECEIVED: "Traded for" };
    var rows = D.activity.filter(function (m) {
      if (filter === "AVAILABLE") return m.action === "DROPPED" && m.available;
      return !filter || m.action.indexOf(filter) >= 0;
    });
    $("moves").innerHTML = rows.map(function (m) {
      var p = { id: m.id, name: m.player || "?", pos: m.pos || "", team: m.proTeam || "" };
      var name = m.available ? '<button class="link" data-id="' + esc(m.id) + '">' + esc(m.player) + "</button>" : "<b>" + esc(m.player) + "</b>";
      return '<tr><td><div class="who">' + face(p, 32) + '<div class="who-text">' + name + "<span> " + esc(p.pos) + " · " + esc(p.team) +
        "</span></div></div></td><td>" + esc(label[m.action] || m.action) + "</td><td>" + esc(m.team) + "</td><td>" + day(m.date) + "</td></tr>";
    }).join("") || '<tr><td colspan="4" class="muted">No moves.</td></tr>';
  }

  // ---------------------------------------------------------------- model tab

  function scatter(rows) {
    var S = 300, pad = 34, vals = [];
    rows.forEach(function (r) { vals.push(r.y, r.pred); });
    var lo = Math.min(0, Math.min.apply(null, vals)), hi = Math.max.apply(null, vals) * 1.05 || 1;
    var at = function (v) { return pad + ((v - lo) / (hi - lo)) * (S - pad - 8); };
    var dots = rows.map(function (r) {
      return '<circle class="pt-' + r.split + '" r="3.5" cx="' + at(r.y).toFixed(1) + '" cy="' + (S - at(r.pred)).toFixed(1) +
        '"><title>' + esc(r.name) + ": actual " + fmt(r.y) + ", predicted " + fmt(r.pred) + " (" + r.split + ")</title></circle>";
    });
    return '<svg viewBox="0 0 ' + S + " " + S + '" width="100%" style="max-width:340px" role="img" aria-label="Predicted against actual points">' +
      '<line class="axis" x1="' + pad + '" y1="' + (S - pad) + '" x2="' + (S - 8) + '" y2="' + (S - pad) + '"/>' +
      '<line class="axis" x1="' + pad + '" y1="8" x2="' + pad + '" y2="' + (S - pad) + '"/>' +
      '<line class="ideal" x1="' + at(lo) + '" y1="' + (S - at(lo)) + '" x2="' + at(hi) + '" y2="' + (S - at(hi)) + '"/>' +
      dots.join("") +
      '<text x="' + (S / 2) + '" y="' + (S - 8) + '" text-anchor="middle">Actual points</text>' +
      '<text x="12" y="' + (S / 2) + '" text-anchor="middle" transform="rotate(-90 12 ' + (S / 2) + ')">Predicted points</text>' +
      '<text x="' + pad + '" y="' + (S - pad + 13) + '" text-anchor="middle">' + Math.round(lo) + "</text>" +
      '<text x="' + (S - 8) + '" y="' + (S - pad + 13) + '" text-anchor="end">' + Math.round(hi) + "</text></svg>";
  }

  function checkHtml(c) {
    if (!c) return "<p class=\"muted\">This export has too few finished weeks to check the model against.</p>";
    var better = c.missModel < c.missEspn - 0.1, worse = c.missModel > c.missEspn + 0.1;
    return "<h3>Checked on this league, weeks " + c.weeks[0] + " to " + c.weeks[1] + '</h3><div class="cols"><div><div class="tiles">' +
      tile(c.missModel, "average miss, model (points)") + tile(c.missEspn, "average miss, ESPN projection") +
      tile(c.r2Model.toFixed(3), "score (R²), model") + tile(c.r2Espn.toFixed(3), "score (R²), ESPN projection") + "</div>" +
      "<p>" + c.rows.toLocaleString() + " rostered player-weeks with a result. The model is " +
      (better ? "closer than ESPN's projection." : worse ? "further off than ESPN's projection." : "level with ESPN's projection (within 0.1 points).") + "</p>" +
      '<div class="table-scroll"><table class="grid"><thead><tr><th>Position</th><th class="num">Player-weeks</th><th class="num">Model miss</th><th class="num">ESPN miss</th></tr></thead><tbody>' +
      c.byPos.map(function (r) {
        return "<tr><td>" + esc(r.pos) + '</td><td class="num">' + r.rows + '</td><td class="num">' + fmt(r.missModel, 2) + '</td><td class="num">' + fmt(r.missEspn, 2) + "</td></tr>";
      }).join("") + "</tbody></table></div></div><div>" + scatter(c.sample.map(function (r) { return { y: r.y, pred: r.pred, split: "test", name: r.name }; })) +
      '<div class="legend"><span><i style="background:var(--accent-bright)"></i>One player-week</span><span>Dashed line: perfect prediction</span></div></div></div>';
  }

  function savedModels() {
    var list = D.trained && D.trained.length ? D.trained : (SERVER ? SERVER.models : []);
    if (!list.length) {
      return '<div class="card" style="margin-bottom:24px"><h2>Saved neural networks</h2><p>No saved model (<code>.pkl</code>) was found in the repo root when this page was built.</p></div>';
    }
    function card(m) {
      return '<div class="card" style="margin-bottom:24px"><h2>' + esc(m.label) + ' <span class="tag ' + (m.ready ? "test" : "train") + '">' + (m.ready ? "in use" : "not in use yet") + "</span></h2>" +
        '<p class="muted"><code>' + esc(m.file) + "</code>" + (m.kind ? " · scikit-learn " + esc(m.kind) + (m.trainedWith ? " " + esc(m.trainedWith) : "") : "") + "</p>" +
        (m.expects ? '<div class="tiles small">' + tile(m.expects, "inputs") + tile(m.hidden.join(" × "), "hidden units") +
          tile(m.passes, "training passes") + (m.ready ? tile(m.scored + " / " + m.pool, "players scored") : "") + "</div>" : "") +
        "<p>" + esc(m.status) + "</p>" + (m.bundle ? checkHtml(m.check) : "") +
        (m.inputs.length ? "<details><summary>Input list: " + (m.bundle ? m.inputs.length + " inputs" : m.weeks + " week" + (m.weeks > 1 ? "s" : "") + " × " + m.inputs.length + " stats" +
          (m.pastPoints && m.weeks > 1 ? " + " + (m.weeks - 1) + " past scores" : "")) + "</summary><p>" + esc(m.inputs.join(", ").replace(/projected_breakdown_/g, "")) + "</p></details>" : "") +
        (m.note ? '<p class="muted" style="font-size:13px">' + esc(m.note) + "</p>" : "") + "</div>";
    }
    var live = list.filter(function (m) { return m.ready; }), idle = list.filter(function (m) { return !m.ready; });
    return '<h2 class="section">Saved neural networks</h2><p class="muted">Trained once and saved in the repo. ' +
      "They are loaded as they are, not retrained, and score whichever league the page is showing.</p>" +
      live.map(card).join("") + (idle.length ? '<div class="cols">' + idle.map(card).join("") + "</div>" : "");
  }

  function renderModel() {
    var html = savedModels() + '<h2 class="section">Notebook models, re-run on this export</h2>' +
      '<p class="muted">Both are scikit-learn <code>MLPRegressor(random_state=1, max_iter=10000, tol=0.0001)</code> ' +
      "with a 75/25 train/test split, as written in the notebooks, trained again on the export shown in the Export data tab.</p>";
    D.models.forEach(function (m) {
      var k = m.metrics;
      html += '<div class="card" style="margin-bottom:24px"><h2>' + esc(m.title) + "</h2>" +
        '<p class="muted">From <code>' + esc(m.notebook) + "</code>. Reads <code>" + esc(m.source) + "</code>, predicts " + esc(m.target) +
        ", from " + m.columns.length + " inputs." +
        (m.waiverScored && MODEL === "model" ? " Scores " + m.waiverScored + " available players in the Model column." : "") + "</p>";
      if (!m.rows.length) { html += "<p>No usable rows in this export.</p></div>"; return; }
      if (k) {
        html += '<div class="cols"><div><div class="tiles">' +
          tile(k.r2Test.toFixed(3), "score (R²) on held-out rows") +
          tile(k.r2Train.toFixed(3), "score (R²) on training rows") +
          tile(k.maeTest, "average miss, points") +
          tile(k.nTrain + " / " + k.nTest, "training / held-out rows") + "</div></div><div>" + scatter(m.rows) +
          '<div class="legend"><span><i style="background:var(--blue)"></i>Training</span>' +
          '<span><i style="background:var(--accent-bright)"></i>Held out</span><span>Dashed line: perfect prediction</span></div></div></div>';
      } else {
        html += "<p>Model numbers were not built. Re-run the build with scikit-learn to add them.</p>";
      }
      html += "<h3>Training data, " + m.rows.length + ' rows</h3><div class="table-scroll tall"><table class="grid"><thead><tr>' +
        '<th>Player</th><th>Pos</th><th title="Stat period each row was read from">Period</th>' +
        m.columns.map(function (c) { return '<th class="num">' + esc(c) + "</th>"; }).join("") +
        '<th class="num">Actual</th>' + (k ? '<th class="num">Predicted</th><th class="num">Miss</th><th>Set</th>' : "") +
        "</tr></thead><tbody>" +
        m.rows.map(function (r) {
          return "<tr><td><b>" + esc(r.name) + "</b></td><td>" + esc(r.pos) + "</td><td>" + esc(r.period) + "</td>" +
            r.x.map(function (v) { return '<td class="num">' + fmt(v, 2) + "</td>"; }).join("") +
            '<td class="num"><b>' + fmt(r.y) + "</b></td>" +
            (k ? '<td class="num">' + fmt(r.pred) + '</td><td class="num">' + fmt(r.pred - r.y) +
              '</td><td><span class="tag ' + r.split + '">' + (r.split === "test" ? "held out" : "train") + "</span></td>" : "") + "</tr>";
        }).join("") + "</tbody></table></div></div>";
    });
    $("tab-model").innerHTML = html;
  }

  // ---------------------------------------------------------------- data tab

  function renderData() {
    var I = D.inventory, L = D.league;
    $("tab-data").innerHTML = '<div class="tiles">' + tile(I.exportedAt || "–", "export taken") + tile(I.files.length, "CSV files") +
      tile(I.files.reduce(function (n, f) { return n + f.rows; }, 0).toLocaleString(), "rows in total") +
      tile(I.allExports.length, "exports on disk") + "</div>" +
      '<div class="cols"><div class="card"><h2>Files in this export</h2><p class="muted"><code>' + esc(I.folder) + "</code></p>" +
      I.files.map(function (f) {
        return "<details><summary><b>" + esc(f.file) + '</b> <span class="muted">' + f.rows.toLocaleString() + " rows · " +
          f.columns.length + " columns · " + (f.bytes / 1e6).toFixed(1) + " MB</span></summary><p>" + esc(f.columns.join(", ")) + "</p></details>";
      }).join("") + '<h3>Export notes</h3><ul class="plain">' +
      I.notes.map(function (n) { return "<li>" + esc(n) + "</li>"; }).join("") + "</ul>" +
      (I.seasons && I.seasons.length > 1 ? '<p class="muted" style="margin-top:14px">This export holds seasons ' + esc(I.seasons[0]) + " to " +
        esc(I.seasons[I.seasons.length - 1]) + "; the page shows " + esc(L.season) + ".</p>" : "") +
      '<p class="muted" style="margin-top:14px">Page data built ' + esc(D.builtAt) + ".</p></div>" +
      '<div class="card"><h2>League settings</h2><p class="muted">' + esc(L.teamCount) + " teams · " + esc(L.scoringType) +
      " · " + (L.faab ? "FAAB bidding" : "waiver order, no bidding") + "</p><h3>Roster slots</h3><p>" +
      Object.keys(L.slots).map(function (s) { return esc(s) + " × " + L.slots[s]; }).join(" · ") + "</p>" +
      '<h3>Scoring rules</h3><div class="table-scroll tall"><table class="grid"><thead><tr><th>Rule</th><th class="num">Points</th></tr></thead><tbody>' +
      L.scoring.map(function (s) { return "<tr><td>" + esc(s.label) + '</td><td class="num">' + s.points + "</td></tr>"; }).join("") +
      "</tbody></table></div></div></div>";
  }

  // ---------------------------------------------------------------- leagues
  //
  // With the server running: switch between the leagues it has, or send in your own, either
  // as the export's CSV files or as a league ID the server fetches from ESPN.

  var ACCEPTED = ["league.csv", "settings.csv", "team.csv", "roster.csv", "waiver.csv", "lineup.csv", "weekly_roster.csv",
    "activity.csv", "transaction.csv", "export_notes.txt"];
  var NEEDED = ACCEPTED.slice(0, 5);
  var chosen = [];

  function goTo(key) { location.href = location.pathname + "?league=" + encodeURIComponent(key); }
  function leagueStatus(text, bad) { $("league-status").textContent = text; $("league-status").className = "status" + (bad ? " bad" : ""); }

  function showChosen(files) {
    chosen = Array.prototype.filter.call(files, function (f) { return ACCEPTED.indexOf(f.name) >= 0; });
    var have = chosen.map(function (f) { return f.name; });
    var missing = NEEDED.filter(function (n) { return have.indexOf(n) < 0; });
    $("league-file-list").innerHTML = chosen.map(function (f) {
      return "<li>" + esc(f.name) + " · " + (f.size / 1e6).toFixed(1) + " MB</li>";
    }).join("") + (missing.length ? '<li class="bad">Still needed: ' + esc(missing.join(", ")) + "</li>" : "");
    $("league-upload").disabled = !chosen.length || missing.length > 0;
    leagueStatus(files.length && !chosen.length ? "None of those are export files. Look for league.csv, team.csv, roster.csv and waiver.csv." : "", true);
  }

  function upload() {
    var token = Math.random().toString(36).slice(2, 12) + Date.now().toString(36);
    $("league-upload").disabled = true;
    var step = Promise.resolve();
    chosen.forEach(function (f, i) {
      step = step.then(function () {
        leagueStatus("Uploading " + f.name + " (" + (i + 1) + " of " + chosen.length + ")…");
        return fetch("/api/upload/" + token + "/" + f.name, { method: "PUT", body: f }).then(function (r) {
          if (!r.ok) return r.json().then(function (b) { throw new Error(b.error || "Upload failed."); });
        });
      });
    });
    step.then(function () {
      leagueStatus("Building the page and scoring players. A multi-season export can take a minute…");
      return fetch("/api/upload/" + token + "/finish", { method: "POST" });
    }).then(function (r) {
      return r.json().then(function (b) { if (!r.ok) throw new Error(b.error || "Build failed."); goTo(b.key); });
    }).catch(function (err) { leagueStatus(err.message, true); $("league-upload").disabled = false; });
  }

  function wireLeagues() {
    if (window.WAIVER_LOAD_ERROR) { $("league-line").textContent += " · " + window.WAIVER_LOAD_ERROR + " Showing the default league."; }
    if (SERVER) {
      $("league-pick").hidden = false;
      $("league-pick").innerHTML = SERVER.leagues.map(function (l) {
        return '<option value="' + esc(l.key) + '"' + (l.key === KEY ? " selected" : "") + ">" + esc(l.name) + " · " + esc(l.season) +
          " week " + esc(l.week) + " · " + esc(l.source) + " " + esc((l.exportedAt || "").slice(0, 10)) + "</option>";
      }).join("");
      $("league-pick").addEventListener("change", function (e) { goTo(e.target.value); });
      $("league-fetch-box").hidden = !SERVER.canFetch;
      $("league-fetch").elements.season.value = D.league.season || new Date().getFullYear();
    }
    $("league-online").hidden = !SERVER;
    $("league-offline").hidden = !!SERVER;
    $("league-add").addEventListener("click", function () { $("league-dialog").showModal(); });
    $("league-folder").addEventListener("change", function (e) { showChosen(e.target.files); });
    $("league-files").addEventListener("change", function (e) { showChosen(e.target.files); });
    $("league-upload").addEventListener("click", upload);
    $("league-fetch").addEventListener("submit", function (e) {
      e.preventDefault();
      var f = e.target.elements, button = e.target.querySelector("button");
      button.disabled = true;
      leagueStatus("Asking ESPN for the league, then building the page. This can take a minute…");
      fetch("/api/fetch", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ leagueId: f.leagueId.value, season: f.season.value, swid: f.swid.value, espnS2: f.espnS2.value }) })
        .then(function (r) { return r.json().then(function (b) { if (!r.ok) throw new Error(b.error || "Fetch failed."); goTo(b.key); }); })
        .catch(function (err) { leagueStatus(err.message, true); button.disabled = false; });
    });
  }

  // ---------------------------------------------------------------- wiring

  function showTab(name) {
    document.querySelectorAll(".tabs button").forEach(function (b) {
      b.setAttribute("aria-selected", String(b.dataset.tab === name));
    });
    document.querySelectorAll(".tab").forEach(function (s) { s.hidden = s.id !== "tab-" + name; });
    if (location.hash.slice(1) !== name) history.replaceState(null, "", "#" + name);
    window.scrollTo(0, 0);
  }

  document.querySelector(".tabs").addEventListener("click", function (e) {
    if (e.target.dataset.tab) showTab(e.target.dataset.tab);
  });
  $("pos-chips").addEventListener("click", function (e) {
    var b = e.target.closest("[data-pos]");
    if (!b) return;
    state.pos = b.dataset.pos; state.shown = PAGE; renderChips(); renderBoard();
  });
  $("search").addEventListener("input", function (e) { state.q = e.target.value; state.shown = PAGE; renderBoard(); });
  $("only-proj").addEventListener("change", function (e) { state.onlyProj = e.target.checked; state.shown = PAGE; renderChips(); renderBoard(); });
  $("hide-injured").addEventListener("change", function (e) { state.hideInjured = e.target.checked; state.shown = PAGE; renderBoard(); });
  $("board").addEventListener("click", function (e) {
    var th = e.target.closest("th[data-sort]");
    if (th) {
      var k = th.dataset.sort;
      if (state.sort === k) state.dir = -state.dir; else { state.sort = k; state.dir = k === "name" ? 1 : -1; }
      renderBoard();
      return;
    }
    var tr = e.target.closest("tr[data-id]");
    if (tr) openPlayer(tr.dataset.id);
  });
  $("board").addEventListener("keydown", function (e) {
    var tr = e.target.closest("tr[data-id]");
    if (tr && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); openPlayer(tr.dataset.id); }
  });
  $("board-foot").addEventListener("click", function (e) {
    if (e.target.id === "more") { state.shown += PAGE; renderBoard(); }
  });
  $("tab-league").addEventListener("click", function (e) {
    if (e.target.dataset.id) openPlayer(e.target.dataset.id);
  });
  $("chat").addEventListener("click", function (e) {
    var b = e.target.closest(".pick[data-id]");
    if (b) openPlayer(b.dataset.id);
  });
  $("suggest").addEventListener("click", function (e) {
    if (e.target.tagName === "BUTTON") ask(e.target.textContent);
  });
  $("ask-form").addEventListener("submit", function (e) {
    e.preventDefault();
    ask($("ask-input").value);
    $("ask-input").value = "";
  });
  $("my-team").addEventListener("change", function (e) {
    setTeam(e.target.value);
    say("bot", myTeam ? "<p>Got it. Answers now compare against <b>" + esc(myTeam.name) + "</b>'s roster.</p>"
      : "<p>Team cleared. Answers rank the available pool only.</p>");
  });
  $("drawer-close").addEventListener("click", closeDrawer);
  $("scrim").addEventListener("click", closeDrawer);
  document.addEventListener("keydown", function (e) { if (e.key === "Escape") closeDrawer(); });

  $("league-line").textContent = "CSCI 4150 · " + D.league.name + " · " + D.league.season + " week " + WEEK + " · export " + (D.inventory.exportedAt || "");
  wireLeagues();
  renderChips();
  renderBoard();
  renderAsk();
  renderLeague();
  renderModel();
  renderData();

  // Deep links: #model opens a tab, #my-league the league dialog, #player-<id> a player, #ask=<question> asks it (#team=<id>&ask=... sets the team first).
  var hash = decodeURIComponent(location.hash.slice(1));
  if (hash === "my-league") $("league-dialog").showModal();
  else if ($("tab-" + hash)) showTab(hash);
  else if (hash.indexOf("player-") === 0) openPlayer(hash.slice(7));
  else if (hash.indexOf("ask=") >= 0) {
    var team = /team=([^&]+)/.exec(hash);
    if (team) { setTeam(team[1]); $("my-team").value = team[1]; }
    ask(hash.slice(hash.indexOf("ask=") + 4));
  }
})();
