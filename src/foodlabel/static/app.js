"use strict";

const ROWS = [
  ["energy_kcal", "Energy", "kcal", "main"],
  ["fat_g", "Total fat", "g", "main"],
  ["saturated_fat_g", "Saturated fat", "g", "part"],
  ["trans_fat_g", "Trans fat", "g", "part"],
  ["carbohydrate_g", "Carbohydrate", "g", "main"],
  ["sugars_g", "Total sugars", "g", "part"],
  ["added_sugars_g", "Added sugars", "g", "part"],
  ["fibre_g", "Fibre", "g", "part"],
  ["protein_g", "Protein", "g", "main"],
  ["sodium_mg", "Sodium", "mg", "main"],
];
const NAMES = Object.fromEntries(ROWS.map(([key, name]) => [key, name]));
const TAGS = { bad: "High.", caution: "Watch.", good: "Good.", info: "Note." };
const VERDICTS = {
  good_fit: "good fit", sometimes: "now and then", limit: "keep small or rare", not_enough_information: "not enough information",
};
const $ = (id) => document.getElementById(id);
let photoCount = 0;

function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
}

for (const [key, name, unit, kind] of ROWS) {
  const input = el("input", { id: key, type: "number", min: 0, step: "any", inputMode: "decimal" });
  const row = el("div", { className: `row ${kind}`, id: `row-${key}` },
    el("label", { htmlFor: key, textContent: name }), input, el("span", { className: "u", textContent: unit }));
  input.addEventListener("input", () => row.classList.remove("review"));
  $("rows").append(row);
}

async function call(path, options) {
  let response;
  try {
    response = await fetch(path, options);
  } catch {
    throw new Error("The server did not answer. Check that it is running and try again.");
  }
  const body = response.status === 204 ? null : await response.json().catch(() => null);
  if (!response.ok) {
    const detail = body?.detail;
    throw new Error(typeof detail === "string" ? detail
      : Array.isArray(detail) ? detail.map((d) => `${d.loc?.at(-1) ?? "input"}: ${d.msg}`).join(". ")
      : "Something went wrong on the server. Try again.", { cause: response.status });
  }
  return body;
}

function showWarnings(warnings) {
  $("warnings").replaceChildren(...warnings.map((text) => el("li", { textContent: text })));
}

async function readPhoto(file) {
  const mine = ++photoCount; // a newer photo makes this answer stale
  const preview = $("preview");
  if (preview.src) URL.revokeObjectURL(preview.src);
  preview.src = URL.createObjectURL(file);
  preview.hidden = false;
  $("drop-text").hidden = true;
  $("status").textContent = "Reading the label. This takes a few seconds.";
  $("result").replaceChildren();
  $("error").textContent = "";
  $("go").disabled = true;
  const form = new FormData();
  form.append("photo", file);
  try {
    const label = await call("/api/labels", { method: "POST", body: form });
    if (mine !== photoCount) return;
    for (const [key] of ROWS) {
      $(key).value = label.values[key] ?? "";
      $(`row-${key}`).classList.toggle("review", label.review.includes(key));
    }
    $("unit").value = label.is_liquid ? "ml" : "g";
    updateUnit();
    if (label.serving_size) $("portion").value = label.serving_size;
    showWarnings(label.warnings);
    const count = Object.keys(label.values).length;
    $("status").textContent = `Read ${count} values. Compare them with the pack` +
      (label.review.length ? ", starting with the highlighted ones." : " before you rely on them.");
  } catch (error) {
    if (mine === photoCount) $("status").textContent = error.message;
  } finally {
    if (mine === photoCount) $("go").disabled = false;
  }
}

$("photo").addEventListener("change", (event) => {
  if (event.target.files[0]) readPhoto(event.target.files[0]);
  event.target.value = "";
});
for (const name of ["dragover", "dragleave", "drop"]) {
  $("drop").addEventListener(name, (event) => {
    event.preventDefault();
    $("drop").classList.toggle("over", name === "dragover");
    if (name === "drop" && event.dataTransfer.files[0]) readPhoto(event.dataTransfer.files[0]);
  });
}
$("sample").addEventListener("click", async () => {
  const response = await fetch("/static/sample.jpg");
  readPhoto(new File([await response.blob()], "sample.jpg", { type: "image/jpeg" }));
});

function updateUnit() {
  document.querySelectorAll(".unit").forEach((node) => { node.textContent = $("unit").value; });
}
$("unit").addEventListener("change", updateUnit);

function percent(share) {
  return `${Math.round(share * 100)}%`;
}

function showResult(advice, portion, unit) {
  const box = el("div", { className: `verdict ${advice.verdict}` }, el("h3", { textContent: advice.headline }));
  if (advice.max_portion_g) {
    box.append(el("p", { textContent: `To stay under a fifth of every daily limit, keep it to about ${advice.max_portion_g} ${unit}.` }));
  }
  const bars = el("div", { className: "bars" },
    el("p", { textContent: `Share of your daily limits in ${portion} ${unit}:` }));
  for (const [key, share] of Object.entries(advice.shares).sort((a, b) => b[1] - a[1])) {
    if (key === "trans_fat_g" && share === 0) continue;
    const level = share >= 0.3 ? "high" : share >= 0.15 ? "mid" : "";
    const fill = el("div", { className: `fill ${level}` });
    fill.style.width = `${Math.min(100, share * 100)}%`;
    const name = key === "sugars_g" && $("added_sugars_g").value !== "" ? "Added sugars" : NAMES[key];
    bars.append(el("div", { className: "bar" }, el("span", { textContent: name }),
      el("div", { className: "track" }, fill), el("b", { textContent: percent(share) })));
  }
  box.append(bars);
  box.append(el("ul", { className: "reasons" }, ...advice.reasons.map((reason) => {
    const item = el("li", { className: reason.tone },
      el("span", { className: "tag", textContent: TAGS[reason.tone] }), ` ${reason.text} `);
    if (reason.source_url) {
      item.append(el("a", { href: reason.source_url, target: "_blank", rel: "noreferrer", textContent: "Source", title: reason.source_name }));
    }
    return item;
  })));
  if (advice.alternatives.length) {
    box.append(el("div", { className: "better" },
      el("h4", { textContent: "Similar products that suit you better" }),
      el("ul", {}, ...advice.alternatives.map((item) => el("li", {},
        el("strong", { textContent: item.name }), ` ${item.brand}`, el("br"),
        el("small", { textContent: item.better.join(", ") + (item.verdict === "limit" ? ". Still one to keep small or rare." : "") })))),
      el("small", { textContent: "From Open Food Facts, entered by volunteers. Check the pack." })));
  }
  $("result").replaceChildren(box);
  $("result").focus({ preventScroll: true });
  box.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "nearest" });
}

function readProfile() {
  const data = new FormData($("profile"));
  const number = (name) => Number(data.get(name));
  return {
    age: number("age"), sex: data.get("sex"), height_cm: number("height_cm"), weight_kg: number("weight_kg"),
    activity: data.get("activity"), goal: data.get("goal"), conditions: data.getAll("conditions"),
  };
}

function sendJson(method, path, body) {
  return call(path, { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
}

// The profile id is the only key to the saved data, and it lives in this browser.
async function saveProfile(profile) {
  const id = localStorage.getItem("profile");
  if (id) {
    try {
      return (await sendJson("PUT", `/api/profiles/${id}`, profile)).id;
    } catch (error) {
      if (error.cause !== 404) throw error; // deleted on the server: make a new one below
    }
  }
  const created = await sendJson("POST", "/api/profiles", profile);
  localStorage.setItem("profile", created.id);
  return created.id;
}

async function showHistory(id) {
  const scans = await call(`/api/profiles/${id}/scans`);
  $("scans").replaceChildren(...scans.map((scan) => el("li", {},
    el("strong", { textContent: scan.name || "Unnamed food" }), ` ${VERDICTS[scan.verdict]}`, el("br"),
    el("small", { textContent: `${scan.portion_g} g or ml, ${new Date(scan.created_at).toLocaleString()}` }))));
  $("history").hidden = false;
}

$("save").addEventListener("change", () => { $("name-field").hidden = !$("save").checked; });

$("forget").addEventListener("click", async () => {
  try {
    await call(`/api/profiles/${localStorage.getItem("profile")}`, { method: "DELETE" });
  } catch (error) {
    if (error.cause !== 404) { $("error").textContent = error.message; return; }
  }
  localStorage.removeItem("profile");
  $("history").hidden = true;
  $("save").checked = false;
  $("name-field").hidden = true;
});

$("profile").addEventListener("submit", async (event) => {
  event.preventDefault();
  $("error").textContent = "";
  const values = {};
  for (const [key] of ROWS) if ($(key).value !== "") values[key] = Number($(key).value);
  if (!Object.keys(values).length) {
    $("error").textContent = "Add a label photo or type in at least one value first.";
    return;
  }
  const portion = Number($("portion").value);
  const unit = $("unit").value;
  const profile = readProfile();
  const body = { values, portion_g: portion, is_liquid: unit === "ml", category: $("category").value || null };
  $("go").disabled = true;
  try {
    const id = $("save").checked ? await saveProfile(profile) : null;
    const who = id ? { profile_id: id, name: $("food-name").value } : { profile };
    const advice = await sendJson("POST", "/api/advice", { ...body, ...who });
    showWarnings(advice.warnings);
    showResult(advice, portion, unit);
    if (id) await showHistory(id);
  } catch (error) {
    $("error").textContent = error.message;
  } finally {
    $("go").disabled = false;
  }
});

async function restore() {
  const id = localStorage.getItem("profile");
  if (!id) return;
  try {
    const profile = await call(`/api/profiles/${id}`);
    for (const [key, value] of Object.entries(profile)) {
      const field = $("profile").elements[key];
      if (key === "conditions") {
        for (const box of field) box.checked = value.includes(box.value);
      } else if (field) field.value = value;
    }
    $("save").checked = true;
    $("name-field").hidden = false;
    await showHistory(id);
  } catch (error) {
    if (error.cause === 404) localStorage.removeItem("profile");
  }
}

restore();
call("/api/categories").then((names) => {
  $("category").append(...names.map((name) => el("option", { value: name, textContent: name })));
}).catch(() => {});
