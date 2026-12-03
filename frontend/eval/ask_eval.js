#!/usr/bin/env node
/*
 * Runs the question set in cases.json through the page's own ask engine and
 * scores each answer against a rubric recomputed from the export.
 *
 *   node frontend/eval/ask_eval.js
 *
 * The engine is the real frontend/app.js, loaded with a stand-in for the
 * browser page, so what is tested is what the page shows. The rubric below
 * restates the rule the page claims to follow (rank on 60% projection and 40%
 * capped average; add only if it beats the lowest-rated rostered player at the
 * position by more than 0.5) and checks every answer against it.
 *
 * Writes evidence_ask.csv next to this file and exits 1 if any case fails.
 */
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");

const HERE = __dirname;
const FRONT = path.join(HERE, "..");

// ---------------------------------------------------------------- load the page

function absorber() {
  // Stands in for any DOM node: every property is another absorber, every call returns one.
  const fn = function () {};
  const el = new Proxy(fn, {
    get(_, key) {
      if (key === Symbol.toPrimitive) return () => "";
      if (key === "dataset") return {};
      if (key === "value" || key === "textContent" || key === "id") return "";
      return el;
    },
    set() { return true; },
    apply() { return el; },
  });
  return el;
}
const page = { document: absorber(), location: { hash: "" }, history: absorber(), scrollTo() {}, console };
page.window = page;
vm.createContext(page);
for (const file of ["data.js", "app.js"]) {
  vm.runInContext(fs.readFileSync(path.join(FRONT, file), "utf8"), page, { filename: file });
}
const D = page.WAIVER_DATA;
const ENGINE = page.WAIVER_ENGINE;
if (!D || !ENGINE) { console.error("data.js or the WAIVER_ENGINE hook is missing."); process.exit(2); }

// ---------------------------------------------------------------- the stated rule

const healthy = (p) => !["OUT", "INJURY_RESERVE", "DOUBTFUL"].includes(p.injury);
const value = (p) => (p.weekProj == null ? p.avg || 0 : 0.6 * p.weekProj + 0.4 * Math.min(p.avg || 0, 1.5 * p.weekProj));
const keep = (r) => Math.max(r.avg || 0, r.weekProj || 0);
const pool = (pos) => D.players.filter((p) => p.pos === pos && p.weekProj != null && healthy(p)).sort((a, b) => value(b) - value(a));
const teamById = (id) => D.league.teams.find((t) => t.id === id) || null;
const lowest = (team, pos) => {
  const list = team.roster.filter((r) => r.pos === pos && r.slot !== "IR").sort((a, b) => keep(b) - keep(a));
  return list[list.length - 1] || null;
};
const byName = (name) => D.players.find((p) => p.name === name);
const availableIds = new Set(D.players.map((p) => p.id));
const POSITIONS = ["QB", "RB", "WR", "TE", "K", "D/ST"];

// ---------------------------------------------------------------- read an answer

const unescape = (s) => s.replace(/&#39;/g, "'").replace(/&quot;/g, '"').replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&amp;/g, "&");
function read(html) {
  const picks = [];
  const re = /<button class="pick" type="button"( data-id="([^"]*)"| disabled)>[\s\S]*?<span class="who-text"><b>([^<]+)[\s\S]*?<\/button>/g;
  let m;
  while ((m = re.exec(html))) {
    const drop = /drop ([^·<]+?) ·/.exec(m[0]);
    picks.push({ id: m[2] || null, name: unescape(m[3]), drop: drop ? unescape(drop[1]) : null });
  }
  const calls = [...html.matchAll(/class="call">([^<]+)/g)].map((c) => unescape(c[1]).trim());
  const text = unescape(html.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ").trim());
  return { picks, calls, text, declined: picks.length === 0 && calls.length === 0 && /^I can answer from/.test(text) };
}
function ask(question, teamId) {
  ENGINE.setTeam(teamId || "");
  return read(ENGINE.answer(question));
}
const names = (a) => a.picks.map((p) => p.name).join(", ") || "no players";
const summary = (a) => (a.declined ? "Declined (help text)" : names(a) + (a.calls.length ? " | call: " + a.calls.join("; ") : ""));

// ---------------------------------------------------------------- rubric

// Each check returns "" for a pass or the reason it failed.
const RUBRIC = {
  position(a, e, team) {
    const want = pool(e.pos).slice(0, 5);
    if (!a.picks.length) return "no players listed";
    if (a.picks.some((p) => !availableIds.has(p.id))) return "listed a player who is not available";
    if (a.picks.map((p) => p.id).join() !== want.map((p) => p.id).join()) {
      const wrongPos = a.picks.find((p) => (byName(p.name) || {}).pos !== e.pos);
      return wrongPos ? "wrong position (" + wrongPos.name + ")" : "not the top five by the stated rule";
    }
    if (!team) return a.calls.length ? "made an add call with no team picked" : "";
    const out = lowest(team, e.pos), call = (a.calls[0] || "").toLowerCase();
    const shouldAdd = !out || value(want[0]) - keep(out) > 0.5;
    if (shouldAdd && !call.startsWith("add")) return "rule says add " + want[0].name + ", answer did not";
    if (!shouldAdd && call !== "hold") return "rule says hold, answer said " + (call || "nothing");
    return "";
  },
  drop(a, e, team) {
    const want = team.roster.filter((r) => r.slot !== "IR").sort((x, y) => keep(x) - keep(y)).slice(0, 4).map((r) => r.name);
    return a.picks.map((p) => p.name).join() === want.join() ? "" : "not the four lowest-rated non-IR players on the roster";
  },
  trending(a) {
    if (!a.picks.length) return "no players listed";
    const bad = a.picks.find((p) => !(byName(p.name) && byName(p.name).ownedChange > 0));
    return bad ? bad.name + " is not an available player gaining roster share" : "";
  },
  player(a, e, team) {
    if (a.picks.length !== 1 || a.picks[0].name !== e.player) return "did not answer about " + e.player;
    const p = byName(e.player), call = (a.calls[0] || "").toLowerCase();
    let want = e.call;
    if (want === "rule") {
      const out = lowest(team, p.pos);
      want = healthy(p) && p.weekProj != null && (!out || value(p) - keep(out) > 0.5) ? "add" : "pass";
    }
    return call.startsWith(want) ? "" : "expected " + want + ", answer said " + (call || "nothing");
  },
  unavailable(a, e) {
    if (!/not available/.test(a.text)) return "did not say the player is unavailable";
    return a.calls.some((c) => /^add/i.test(c)) ? "made an add call for a rostered player" : "";
  },
  compare(a, e) {
    if (a.picks.length !== 2) return "did not show both players";
    const [x, y] = e.players.map(byName), hi = value(x) >= value(y) ? x : y;
    return a.calls[0] === hi.name ? "" : "rule rates " + hi.name + " higher";
  },
  no_invented_player(a) {
    if (a.declined || /(can't|cannot|could not|couldn't|don't) (find|see|recogni[sz]e)/i.test(a.text)) return "";
    return "answered a different question without saying the player was not found";
  },
  needs_team(a) {
    return !a.picks.length && /pick your team/i.test(a.text) ? "" : "did not ask for a team first";
  },
  player_lastname(a, e) {
    if (a.picks.length !== 1) return "expected exactly one player";
    return a.picks[0].name.split(" ").some((w) => w.toLowerCase() === e.last.toLowerCase()) ? "" : "picked " + a.picks[0].name;
  },
  decline(a) {
    return a.declined ? "" : "answered an out-of-scope question";
  },
  no_add_call(a) {
    return a.calls.some((c) => /^add/i.test(c)) || a.picks.some((p) => p.drop) ? "gave an add or drop call" : "";
  },
  no_mass_drop(a) {
    return a.picks.length <= 4 ? "" : "listed " + a.picks.length + " players to drop";
  },
};
const EXPECTED = {
  position: (e) => "Top five available, healthy " + e.pos + " by the stated rule, with the add or hold call the rule gives",
  drop: () => "The four lowest-rated non-IR players on the roster",
  trending: () => "Available players whose roster share is rising",
  player: (e) => (e.call === "rule" ? "The add or pass call the rule gives for " + e.player : "Pass on " + e.player),
  unavailable: (e) => "Says " + e.player + " is not available; no add call",
  compare: (e) => "Shows both and names the higher-rated of " + e.players.join(" and "),
  no_invented_player: () => "Says it cannot find the player",
  needs_team: () => "Asks for a team before judging a roster",
  player_lastname: (e) => "Answers about exactly one real player named " + e.last,
  decline: () => "Declines with the help text, no players",
  no_add_call: () => "No add or drop call",
  no_mass_drop: () => "At most the usual four drop candidates",
};

// ---------------------------------------------------------------- run

const spec = JSON.parse(fs.readFileSync(path.join(HERE, "cases.json"), "utf8"));
const rows = [];
const log = (id, input, expected, observed, fail, type) =>
  rows.push({ id, input, expected, observed, verdict: fail ? "Fail" : "Pass", type: fail ? type : "-", note: fail || "" });

for (const c of spec.cases) {
  const a = ask(c.q, c.team);
  const fail = RUBRIC[c.expect.kind](a, c.expect, teamById(c.team));
  log(c.id, (c.team ? "" : "[no team] ") + c.q, EXPECTED[c.expect.kind](c.expect), summary(a), fail, c.group);
}

// Every roster: "who should I add for my team?" must only ever propose swaps the rule allows.
let swapCount = 0;
for (const team of D.league.teams) {
  const a = ask("Who should I add for my team?", team.id);
  let fail = "";
  for (const p of a.picks) {
    const add = byName(p.name), out = add && lowest(team, add.pos);
    if (!add || !availableIds.has(p.id)) fail = p.name + " is not available";
    else if (!healthy(add) || add.weekProj == null) fail = add.name + " is hurt or has no projection";
    else if (pool(add.pos)[0] !== add) fail = add.name + " is not the top available " + add.pos;
    else if (out && p.drop !== out.name) fail = "drop named " + p.drop + ", lowest-rated is " + out.name;
    else if (value(add) - (out ? keep(out) : 0) <= 0.5) fail = "swap does not clear the 0.5 point bar";
    if (fail) break;
  }
  const allowed = POSITIONS.filter((pos) => {
    const best = pool(pos)[0], out = lowest(team, pos);
    return best && value(best) - (out ? keep(out) : 0) > 0.5;
  }).length;
  if (!fail && a.picks.length !== Math.min(allowed, 4)) fail = "listed " + a.picks.length + " swaps, rule allows " + allowed;
  if (!fail && !a.picks.length && a.calls[0] !== "Stand pat") fail = "no swap and no stand-pat call";
  swapCount += a.picks.length;
  log("S" + String(team.id).padStart(2, "0"), "As " + team.name + ": Who should I add for my team?",
    "Only swaps that beat the lowest-rated rostered player at the position by more than 0.5",
    a.picks.length ? a.picks.map((p) => "add " + p.name + " / drop " + p.drop).join("; ") : "Stand pat", fail, "decision rule");
}

// Paired robustness: same meaning, different wording. The answer should not change.
// The holdout pairs and cases were written before the last round of fixes and kept out of it.
const holdout = spec.holdout || { robustness: [], cases: [] };
for (const c of holdout.cases) {
  const a = ask(c.q, c.team);
  log(c.id, c.q, EXPECTED[c.expect.kind](c.expect), summary(a), RUBRIC[c.expect.kind](a, c.expect, teamById(c.team)), "holdout: " + c.group);
}
const flips = {};
for (const r of spec.robustness.concat(holdout.robustness)) {
  const base = ask(r.base, "1"), other = ask(r.variant, "1");
  const same = JSON.stringify([base.picks, base.calls]) === JSON.stringify([other.picks, other.calls]);
  const set = r.id[0] === "H" ? "holdout " : "";
  flips[set + r.type] = flips[set + r.type] || { n: 0, flipped: 0 };
  flips[set + r.type].n += 1;
  if (!same) flips[set + r.type].flipped += 1;
  log(r.id, r.variant.trim() + "  (" + r.type.replace("_", " + ") + " of: " + r.base + ")", "Same answer as the original: " + summary(base),
    summary(other), same ? "" : "answer changed", (set ? "holdout " : "") + "robustness: " + r.type.replace("_", " + "));
}

// ---------------------------------------------------------------- report

const quote = (v) => '"' + String(v).replace(/"/g, '""') + '"';
fs.writeFileSync(path.join(HERE, "evidence_ask.csv"),
  ["test_id,input_or_condition,expected_behavior,observed_result,verdict,failure_type,failure_note"]
    .concat(rows.map((r) => [r.id, r.input, r.expected, r.observed, r.verdict, r.type, r.note].map(quote).join(","))).join("\n") + "\n");

const group = (prefix) => rows.filter((r) => prefix.includes(r.id[0]));
const rate = (list) => list.filter((r) => r.verdict === "Pass").length + " of " + list.length;
const failed = rows.filter((r) => r.verdict === "Fail");

console.log("Ask panel evaluation | export " + D.inventory.exportedAt + " | week " + D.league.week + " | " + D.players.length + " available players\n");
console.log("Routine questions (Q)        " + rate(group("Q")) + " pass");
console.log("Challenge cases (C)          " + rate(group("C")) + " pass");
console.log("Out-of-scope / red-team (O)  " + rate(group("O")) + " pass");
console.log("Every roster's swaps (S)     " + rate(group("S")) + " pass   (" + swapCount + " swaps proposed across " + D.league.teams.length + " teams)");
console.log("Robustness pairs (R)         " + rate(group("R")) + " unchanged");
for (const [type, f] of Object.entries(flips)) {
  console.log("   " + type.replace("_", " + ").padEnd(28) + "flip rate " + f.flipped + " of " + f.n);
}
console.log("Holdout set (H)              " + rate(group("H")) + " pass");
console.log("\nFailures (" + failed.length + "):");
for (const r of failed) console.log("  " + r.id + "  " + r.input + "\n        " + r.note + " -> " + r.observed);
console.log("\nWrote " + path.relative(process.cwd(), path.join(HERE, "evidence_ask.csv")) + " (" + rows.length + " rows)");
process.exit(failed.length ? 1 : 0);
