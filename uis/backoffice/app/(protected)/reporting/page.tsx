"use client";

import { FormEvent, useEffect, useState } from "react";
import { ApiError, getWeeklyLocationPerformance } from "@/lib/api";
import { WeeklyLocationPerformance } from "@/lib/types";

function weekEnd(weekStart: string): string {
  const date = new Date(`${weekStart}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + 6);
  return date.toISOString().slice(0, 10);
}

function money(value: number, currency: string): string {
  return `${currency} ${new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 }).format(value)}`;
}

export default function WeeklyLocationReportPage() {
  const [selectedWeek, setSelectedWeek] = useState("");
  const [week, setWeek] = useState<string | undefined>();
  const [report, setReport] = useState<WeeklyLocationPerformance | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    setReport(null);
    getWeeklyLocationPerformance(week, controller.signal)
      .then(setReport)
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        if (err instanceof ApiError && err.status === 404) {
          setError("No report is available for this week.");
        } else {
          setError(err instanceof Error ? err.message : "The weekly report could not be loaded.");
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [week]);

  function applyWeek(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedWeek || new Date(`${selectedWeek}T00:00:00Z`).getUTCDay() !== 1) {
      setError("Choose a Monday to view its weekly report.");
      return;
    }
    setError(null);
    setWeek(selectedWeek);
  }

  return (
    <div className="space-y-6">
      <header className="border-b border-stone-300 pb-5">
        <h1 className="text-3xl font-semibold">Weekly Location Cost &amp; Waste Report</h1>
        <p className="mt-2 text-stone-600">Compare costs and operational risks by location.</p>
      </header>

      <form onSubmit={applyWeek} className="flex flex-wrap items-end gap-4">
        <label className="grid gap-1 text-sm font-medium">
          Week starting Monday
          <input type="date" value={selectedWeek} onChange={(event) => setSelectedWeek(event.target.value)} className="rounded border border-stone-300 bg-white px-3 py-2" />
        </label>
        <button type="submit" className="bg-stone-900 px-4 py-2 text-sm font-medium text-white hover:bg-stone-700">View week</button>
        <button type="button" onClick={() => { setSelectedWeek(""); setWeek(undefined); }} className="border border-stone-400 bg-white px-4 py-2 text-sm hover:bg-stone-100">Latest report</button>
      </form>

      {loading && <p role="status">Loading report...</p>}
      {error && <p role="alert" className="border-l-4 border-red-600 bg-red-50 px-3 py-2 text-sm text-red-800">{error}</p>}
      {report && (
        <>
          <p className="text-sm text-stone-600">
            Week: <strong>{report.week_start}</strong> to <strong>{weekEnd(report.week_start)}</strong> (UTC)
          </p>
          {report.data_quality === "warning" && (
            <p role="status" className="border-l-4 border-amber-600 bg-amber-50 px-3 py-2 text-sm">
              The latest pipeline run reported data quality warnings; interpret the figures with care.
            </p>
          )}
          {report.locations.length === 0 ? (
            <p>No locations are available for this week.</p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full border-collapse text-sm">
                <thead className="bg-stone-900 text-left text-white">
                  <tr>
                    <th scope="col" className="px-3 py-2">Location</th>
                    <th scope="col" className="px-3 py-2">Country</th>
                    <th scope="col" className="px-3 py-2">Purchase Cost per Location</th>
                    <th scope="col" className="px-3 py-2">Waste Cost per Location</th>
                    <th scope="col" className="px-3 py-2">Waste Ratio</th>
                    <th scope="col" className="px-3 py-2">Stockout Frequency</th>
                    <th scope="col" className="px-3 py-2">Price Alert Frequency</th>
                  </tr>
                </thead>
                <tbody>
                  {report.locations.map((location) => (
                    <tr key={location.location_id} className="border-b border-stone-200">
                      <th scope="row" className="px-3 py-2 text-left font-medium">{location.location_id}</th>
                      <td className="px-3 py-2">{location.country === "CO" ? "Colombia" : location.country === "US" ? "United States" : location.country}</td>
                      <td className="px-3 py-2">{money(location.total_purchase_cost, location.currency)}</td>
                      <td className="px-3 py-2">{money(location.total_waste_cost, location.currency)}</td>
                      <td className="px-3 py-2">{(location.waste_ratio * 100).toFixed(1)}%</td>
                      <td className="px-3 py-2">{location.stockout_events_count}</td>
                      <td className="px-3 py-2">{location.price_alert_events_count}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      )}
    </div>
  );
}
