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
const ALLERGIES = {
  gluten: "Wheat or gluten", milk: "Milk", egg: "Egg", peanut: "Peanut", tree_nuts: "Tree nuts", soy: "Soya",
  sesame: "Sesame", mustard: "Mustard", fish: "Fish", crustaceans: "Shrimp and crab", molluscs: "Squid and shellfish",
  sulphites: "Sulphites", celery: "Celery", lupin: "Lupin",
};
const PRESENCE = { contains: "contains", may_contain: "may contain", possible: "possibly" };
const VERDICTS = {
  good_fit: "good fit", sometimes: "now and then", limit: "keep small or rare", not_enough_information: "not enough information",
};
const $ = (id) => document.getElementById(id);
let photoCount = 0;
let ingredientCount = 0;
let ingredientsAreOld = false; // true once the text belongs to a food that was already checked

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

$("allergies").append(...Object.entries(ALLERGIES).map(([value, name]) =>
  el("label", {}, el("input", { type: "checkbox", name: "allergies", value }), ` ${name}`)));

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
  $("ingredient-status").textContent = "";
  ingredientCount += 1;
  if (ingredientsAreOld) $("ingredients").value = "";
  ingredientsAreOld = false;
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
    $("serving").value = label.serving_size ?? "";
    $("basis").value = label.basis === "unknown_basis" ? "" : "100";
    updateBasis();
    showWarnings(label.basis === "unknown_basis"
      ? ["The photo does not show clearly if these numbers are per 100 or per serving. Look at the pack and choose at the top of this table.", ...label.warnings]
      : label.warnings);
    const count = Object.keys(label.values).length;
    $("status").textContent = `Read ${count} values. Compare them with the pack` +
      (label.review.length ? ", starting with the highlighted ones." : " before you rely on them.");
  } catch (error) {
    if (mine === photoCount) $("status").textContent = error.message;
  } finally {
    if (mine === photoCount) $("go").disabled = false;
  }
  // The ingredients are often on the same photo.
  if (mine === photoCount && !$("ingredients").value) await readIngredients(file, true);
}

async function readIngredients(file, fromLabel) {
  const mine = ++ingredientCount;
  $("ingredient-status").textContent = fromLabel ? "Looking for ingredients on this photo too." : "Reading the ingredients. This can take 20 seconds.";
  if (!fromLabel) $("ingredients").value = "";
  $("go").disabled = true;
  const form = new FormData();
  form.append("photo", file);
  try {
    const found = await call("/api/ingredients", { method: "POST", body: form });
    if (mine !== ingredientCount) return;
    if (fromLabel && !found.list_found) {
      $("ingredient-status").textContent = "No ingredient list was found on the label photo. Add a photo of the list.";
      return;
    }
    $("ingredients").value = found.text;
    ingredientsAreOld = false;
    $("ingredient-status").textContent = "Compare this text with the pack and correct it before you rely on it.";
  } catch (error) {
    if (mine === ingredientCount) $("ingredient-status").textContent = error.message;
  } finally {
    if (mine === ingredientCount) $("go").disabled = false;
  }
}

$("ingredient-photo").addEventListener("change", (event) => {
  if (event.target.files[0]) readIngredients(event.target.files[0], false);
  event.target.value = "";
});
$("ingredients").addEventListener("input", () => { ingredientsAreOld = false; });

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

function updateBasis() {
  $("serving-field").hidden = $("basis").value !== "serving";
  $("basis").classList.toggle("ask", $("basis").value === "");
}
$("basis").addEventListener("change", updateBasis);

function percent(share) {
  return `${Math.round(share * 100)}%`;
}

function list(names) {
  return names.length < 2 ? names.join("") : `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`;
}

function reasonItems(reasons) {
  return reasons.map((reason) => {
    const item = el("li", { className: reason.tone },
      el("span", { className: "tag", textContent: TAGS[reason.tone] }), ` ${reason.text} `);
    if (reason.source_url) {
      item.append(el("a", { href: reason.source_url, target: "_blank", rel: "noreferrer", textContent: "Source", title: reason.source_name }));
    }
    return item;
  });
}

function showIngredients(found, allergies) {
  if (!found) {
    return allergies.length ? el("div", { className: "allergy unknown", role: "alert" },
      el("h3", { textContent: "Your allergies were not checked." }),
      el("p", { textContent: "Add the ingredient list first, or read it on the pack." })) : "";
  }
  const box = el("div", { className: "ingredient-result" });
  if (found.headline) {
    box.append(el("div", { className: `allergy ${found.tone}`, role: "alert" },
      el("h3", { textContent: found.headline }), el("p", { textContent: found.caution })));
  }
  box.append(el("h4", { textContent: "In the ingredients" }));
  if (!found.list_found) box.append(el("p", { textContent: "No complete ingredient list was found in this text, so this part is likely to miss things." }));
  const facts = el("dl", {});
  const add = (name, text) => facts.append(el("dt", { textContent: name }), el("dd", { textContent: text }));
  for (const [presence, words] of Object.entries(PRESENCE)) {
    const names = found.allergens.filter((item) => item.presence === presence)
      .map((item) => `${item.name} (“${item.seen_as}”)`);
    if (names.length) add(`Allergens: ${words}`, list(names));
  }
  if (!found.allergens.length) add("Allergens", "none seen in this text, which does not prove there are none");
  if (found.sugars.length) add("Kinds of sugar", list(found.sugars));
  if (found.additives.length) add("Additives", found.additives.map((item) => `${item.code} ${item.name}`).join(", "));
  box.append(facts, el("ul", { className: "reasons" }, ...reasonItems(found.notes)));
  if (!found.headline) box.append(el("small", { textContent: found.caution }));
  return box;
}

function adviceBox(advice, portion, unit, hasAllergies) {
  // A good verdict must not read as if the allergies were fine too.
  const title = hasAllergies ? `Nutrition only: ${advice.headline[0].toLowerCase()}${advice.headline.slice(1)}` : advice.headline;
  const box = el("div", { className: `verdict ${advice.verdict}` }, el("h3", { textContent: title }));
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
  box.append(el("ul", { className: "reasons" }, ...reasonItems(advice.reasons)));
  if (advice.alternatives.length) {
    box.append(el("div", { className: "better" },
      el("h4", { textContent: "Similar products that suit you better" }),
      el("ul", {}, ...advice.alternatives.map((item) => el("li", {},
        el("strong", { textContent: item.name }), ` ${item.brand}`, el("br"),
        el("small", { textContent: item.better.join(", ") + (item.verdict === "limit" ? ". Still one to keep small or rare." : "") })))),
      el("small", { textContent: "From Open Food Facts, entered by volunteers. Check the pack." })));
  }
  return box;
}

function showResult(...parts) {
  $("result").replaceChildren(...parts);
  $("result").focus({ preventScroll: true });
  $("result").scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth", block: "nearest" });
}

function readProfile() {
  const data = new FormData($("profile"));
  const number = (name) => Number(data.get(name));
  return {
    age: number("age"), sex: data.get("sex"), height_cm: number("height_cm"), weight_kg: number("weight_kg"),
    activity: data.get("activity"), goal: data.get("goal"), conditions: data.getAll("conditions"), allergies: data.getAll("allergies"),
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
  const text = $("ingredients").value.trim();
  const hasValues = Object.keys(values).length > 0;
  if (!hasValues && !text) {
    $("error").textContent = "Add a label photo, or type in a value or the ingredients first.";
    return;
  }
  if (hasValues && !$("basis").value) {
    $("error").textContent = "Choose if the numbers in the table are per 100 or per serving. The pack says which.";
    $("basis").focus();
    return;
  }
  if (hasValues && $("basis").value === "serving") {
    const serving = Number($("serving").value);
    if (!(serving > 0)) {
      $("error").textContent = "Fill in how much one serving is. The pack says it near the table.";
      $("serving").focus();
      return;
    }
    for (const key of Object.keys(values)) values[key] = Number((values[key] * 100 / serving).toFixed(3));
  }
  const portion = Number($("portion").value);
  const unit = $("unit").value;
  const profile = readProfile();
  const body = { values, portion_g: portion, is_liquid: unit === "ml", category: $("category").value || null };
  $("go").disabled = true;
  try {
    const id = $("save").checked ? await saveProfile(profile) : null;
    const who = id ? { profile_id: id, name: $("food-name").value } : { profile };
    const { allergies, conditions, goal } = profile;
    const found = text ? await sendJson("POST", "/api/ingredients/check", { text, allergies, conditions, goal }) : null;
    // Show allergies even if the second request fails.
    showResult(showIngredients(found, allergies));
    ingredientsAreOld = true;
    if (hasValues) {
      const advice = await sendJson("POST", "/api/advice", { ...body, ...who });
      showWarnings(advice.warnings);
      showResult(showIngredients(found, allergies), adviceBox(advice, portion, unit, allergies.length > 0));
    }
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
      if (key === "conditions" || key === "allergies") {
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
