"use strict";

const form = document.querySelector("#stock-form");
const button = form.querySelector("button");
const statusLine = document.querySelector("#status");
const output = document.querySelector("#output");
const table = output.querySelector("table");

const results = {
  S1: {
    labels: ["Trading date", "Closing price"],
    rows: data => data.observations.map(row => [row.date, row.close.toFixed(4)])
  },
  S2: {
    labels: ["Trading date", "Daily return (%)"],
    rows: data => data.returns.map(row => [row.date, row.return_percent.toFixed(4)])
  },
  S3: {
    labels: ["Daily volatility (%)", "Annualized volatility (%)", "Trading sessions"],
    rows: data => [[data.daily_volatility_percent.toFixed(4),
                    data.annualized_volatility_percent.toFixed(4), data.data_points]]
  },
  S4: {
    labels: ["Trading date", "20-day SMA", "50-day SMA"],
    rows: data => data.moving_averages.map(row => [
      row.date, row.sma_20?.toFixed(4) ?? row.sma_20_reason?.message,
      row.sma_50?.toFixed(4) ?? row.sma_50_reason?.message
    ])
  },
  S5: {
    labels: ["Rank", "Symbol", "Price change (%)"],
    rows: data => data.ranking.map((row, index) => [index + 1, row.symbol, row.percentage_change.toFixed(4)])
  }
};

function renderTable(data) {
  const view = results[form.dataset.service];
  table.tHead.replaceChildren();
  const header = table.tHead.insertRow();
  for (const label of view.labels) {
    const cell = document.createElement("th");
    cell.scope = "col";
    cell.textContent = label;
    header.append(cell);
  }
  const body = table.tBodies[0];
  body.replaceChildren();
  for (const values of view.rows(data)) {
    const row = body.insertRow();
    for (const value of values) row.insertCell().textContent = value;
  }
}

form.addEventListener("submit", async event => {
  event.preventDefault();
  output.hidden = true;
  button.disabled = true;
  statusLine.textContent = "Loading…";
  const url = new URL(form.action);
  url.search = new URLSearchParams(new FormData(form));
  try {
    const response = await fetch(url, {signal: AbortSignal.timeout(15000)});
    let data;
    try {
      data = await response.json();
    } catch (error) {
      if (error instanceof SyntaxError) throw new Error(`The request failed (HTTP ${response.status}).`);
      throw error;
    }
    if (!response.ok) throw new Error(data.error?.message ?? "The request failed.");
    renderTable(data);
    const start = data.effective_start_date ?? data.start_date;
    const end = data.effective_end_date ?? data.end_date;
    statusLine.textContent = [data.symbol, `${start} to ${end}`].filter(Boolean).join(" · ");
    document.querySelector("#raw-result").href = url;
    output.hidden = false;
  } catch (error) {
    statusLine.textContent = error.name === "TimeoutError" ? "Request timed out. Try again." : error.message;
  } finally {
    button.disabled = false;
  }
});
