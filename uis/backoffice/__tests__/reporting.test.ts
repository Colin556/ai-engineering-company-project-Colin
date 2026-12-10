import { act, createElement } from "react";
import { createRoot, Root } from "react-dom/client";
import WeeklyLocationReportPage from "../app/(protected)/reporting/page";
import { ApiError, getWeeklyLocationPerformance } from "../lib/api";

jest.mock("../lib/api", () => {
  class ApiError extends Error {
    constructor(message: string, readonly status: number) {
      super(message);
    }
  }
  return { ApiError, getWeeklyLocationPerformance: jest.fn() };
});

const getReport = jest.mocked(getWeeklyLocationPerformance);
let container: HTMLDivElement;
let root: Root;

beforeEach(() => {
  Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
  getReport.mockReset();
});

afterEach(async () => {
  await act(async () => root.unmount());
  container.remove();
});

test("shows the reporting week and all five KPIs in local currencies", async () => {
  getReport.mockResolvedValue({
    week_start: "2026-11-09",
    locations: [
      { location_id: "1", country: "CO", currency: "COP", total_purchase_cost: 1000, total_waste_cost: 250, waste_ratio: 0.25, stockout_events_count: 2, price_alert_events_count: 1 },
      { location_id: "12", country: "US", currency: "USD", total_purchase_cost: 80, total_waste_cost: 0, waste_ratio: 0, stockout_events_count: 0, price_alert_events_count: 0 },
    ],
    computed_at: null,
    last_run_status: null,
    data_quality: "warning",
  });

  await act(async () => root.render(createElement(WeeklyLocationReportPage)));

  const text = container.textContent ?? "";
  expect(text).toContain("2026-11-09");
  expect(text).toContain("2026-11-15");
  for (const label of ["Purchase Cost per Location", "Waste Cost per Location", "Waste Ratio", "Stockout Frequency", "Price Alert Frequency"]) {
    expect(text).toContain(label);
  }
  expect(text).toContain("COP 1,000");
  expect(text).toContain("USD 80");
  expect(text).toContain("25.0%");
  expect(text).toContain("data quality warnings");
});

test("explains when no computed report is available", async () => {
  getReport.mockRejectedValue(new ApiError("Not found", 404));
  await act(async () => root.render(createElement(WeeklyLocationReportPage)));
  expect(container.querySelector('[role="alert"]')?.textContent).toContain("No report is available");
});
