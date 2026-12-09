import { byId as $, count, number, choices, get, error, chemicalLabel } from "./ui.js";
import { trend, histogram, solvents, correlation, coordinationBins } from "./charts.js";
export async function explore(s) {
  const form = $("filters"),
    params = new URLSearchParams(location.search),
    limit = 20;
  const select = form.elements,
    chart = $("explore-chart");
  for (const [key, label] of [
    ["cation", "All cations"],
    ["anion", "All anions"],
    ["solvent", "All solvents"],
  ]) {
    choices(select[key], s.choices[key], label, (v) =>
      key === "solvent" ? s.solvent_names[v] + " (" + v + ")" : chemicalLabel(key,v),
    );
  }
  for (const k of ["q", "cation", "anion", "solvent", "availability"])
    if (params.has(k)) select[k].value = params.get(k);
  let offset = 0,
    active = "distribution",
    figure = null,
    request = 0,
    timer,
    abort;
  function filters() {
    return new URLSearchParams(
      [...new FormData(form)].filter(([, v]) => v !== ""),
    );
  }
  function renderPlot() {
    if (!figure) return;
    const kind = $("kind").value, prop=$("property").value, name=$("kind").selectedOptions[0].text,
      pname=$("property").selectedOptions[0].text, coord=figure.coordination[kind];
    $("kind-control").hidden=!(active==="coordination"||active==="cncond");
    $("property-control").hidden=active!=="solvents";
    const titles={distribution:"Conductivity distribution",trend:"Conductivity versus molality",solvents:pname+" by solvent",
      coordination:name+" coordination versus molality",cncond:"Conductivity versus "+name.toLowerCase()+" coordination",correlations:"Pairwise property correlations"};
    const captions={distribution:"Counts by decade of simulated conductivity. ",trend:"Each point is the median for a cation at a sampled molality. ",
      solvents:"Solvents are ordered by their median within the current filters. ",coordination:"Medians across all matching coordination-labelled records, including rows without conductivity. ",
      cncond:"Median simulated conductivity per coordination interval of width 0.5. Empty bins are omitted. ",correlations:"Pearson correlations use raw values and pairwise complete records. Undefined means too few pairs or no variation; the diagonal is omitted. Associations do not establish causation. "};
    const usesConductivity=["distribution","trend","cncond"].includes(active)||(active==="solvents"&&prop==="conductivity");
    $("plot-title").textContent=titles[active];
    $("plot-caption").textContent=captions[active]+(usesConductivity?count(figure.n)+" reported values; "+count(figure.missing)+" missing excluded.":count(figure.total)+" source records in filter.");
    if(active==="trend")trend(chart,figure.trend);
    else if(active==="distribution")histogram(chart,figure.histogram);
    else if(active==="coordination")trend(chart,coord.trend,false,true);
    else if(active==="cncond")coordinationBins(chart,coord.conductivity,name+" coordination");
    else if(active==="correlations")correlation(chart,figure.correlations);
    else solvents(chart,prop==="conductivity"?figure.solvents:figure.solvent_properties[prop],prop==="conductivity"?"mS/cm":prop==="viscosity_mpa_s"?"mPa·s":"");
  }
  async function refresh(replot = true) {
    const id = ++request;
    if (abort) abort.abort();
    abort = new AbortController();
    const opts = { signal: abort.signal },
      p = filters();
    $("error").hidden = true;
    $("prev").disabled = $("next").disabled = true;
    const url = p.toString();
    history.replaceState(null, "", location.pathname + (url ? "?" + url : ""));
    $("export").href = "/api/dataset/export.csv?" + url;
    try {
      const [data, newFig] = await Promise.all([
        get(
          "/api/dataset/records?" + p + "&offset=" + offset + "&limit=" + limit,
          opts,
        ),
        replot || !figure ? get("/api/dataset/figures?" + p, opts) : null,
      ]);
      if (id !== request) return;
      if (newFig) {
        figure = newFig;
        renderPlot();
      }
      $("count").textContent = count(data.total) + " records";
      const body = $("rows");
      body.replaceChildren();
      for (const r of data.records) {
        const tr = body.insertRow();
        for (const v of [
          r.id,
          chemicalLabel("cation",r.cation),
          chemicalLabel("anion",r.anion),
          r.solvent_name + " (" + r.solvent + ")",
          number(r.concentration_mol_kg),
          number(r.ionic_conductivity_ms_cm),
          number(r.viscosity_mpa_s),
          number(r.coordination_cation_anion),
          number(r.coordination_cation_solvent),
          r.experimental_reference || "—",
        ]) {
          const td = tr.insertCell();
          td.textContent = String(v);
          if (v === "Missing") td.className = "missing";
        }
      }
      if (!data.total) {
        const td = body.insertRow().insertCell();
        td.colSpan = 10;
        td.textContent = "No matching records. Change or reset the filters.";
      }
      $("page-info").textContent = data.total
        ? count(offset + 1) +
          "–" +
          count(offset + data.records.length) +
          " of " +
          count(data.total) +
          " records"
        : "0 records";
      $("prev").disabled = offset === 0;
      $("next").disabled = offset + limit >= data.total;
    } catch (e) {
      if (id === request && e.name !== "AbortError") {
        figure = null;
        chart.textContent = "Figure unavailable.";
        $("rows").replaceChildren();
        $("count").textContent = "Unavailable";
        $("page-info").textContent = "";
        error(e);
      }
    }
  }
  function changed() {
    offset = 0;
    clearTimeout(timer);
    refresh();
  }
  select.q.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(changed, 180);
  });
  form.addEventListener("submit", (e) => {
    e.preventDefault();
    changed();
  });
  form.addEventListener("change", (e) => {
    if (e.target !== select.q) changed();
  });
  form.addEventListener("reset", () => setTimeout(changed, 0));
  $("prev").onclick = () => {
    offset = Math.max(0, offset - limit);
    refresh(false);
  };
  $("next").onclick = () => {
    offset += limit;
    refresh(false);
  };
  document.querySelectorAll("[data-plot]").forEach(
    (b) =>
      (b.onclick = () => {
        active = b.dataset.plot;
        document
          .querySelectorAll("[data-plot]")
          .forEach((t) => t.setAttribute("aria-pressed", String(t === b)));
        renderPlot();
      }),
  );
  $("kind").onchange=renderPlot; $("property").onchange=renderPlot;
  let width = 0;
  new ResizeObserver((entries) => {
    const w = Math.round(entries[0].contentRect.width);
    if (w !== width) {
      width = w;
      renderPlot();
    }
  }).observe(chart);
  await refresh();
}
