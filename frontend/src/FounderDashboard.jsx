import { useCallback, useEffect, useState } from "react";
import { api } from "./api.js";

const today = () => new Date().toISOString().slice(0, 10);
const monthStart = () => { const d = new Date(); return new Date(d.getFullYear(), d.getMonth(), 1).toISOString().slice(0, 10); };
const money = (value) => new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 }).format(Number(value || 0));
const title = (value) => String(value || "").replaceAll("_", " ").replace(/\b\w/g, (x) => x.toUpperCase());

function Metric({ label, value, note }) {
  return <article className="metric-card"><span>{label}</span><strong>{value ?? "—"}</strong><small>{note}</small></article>;
}
function StatusList({ heading, rows }) {
  return <section className="panel dashboard-status"><div className="panel-head"><div><h3>{heading}</h3></div></div>
    {rows?.length ? <div className="dashboard-status-list">{rows.map((row) => <div key={row.status}><span>{title(row.status)}</span><strong>{row.count}</strong></div>)}</div> : <p className="muted">No records for this period.</p>}
  </section>;
}

export default function FounderDashboard({ divisions = [], onError }) {
  const [startDate, setStartDate] = useState(monthStart);
  const [endDate, setEndDate] = useState(today);
  const [division, setDivision] = useState("");
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(false);

  const load = useCallback(async () => {
    setLoading(true); onError("");
    try {
      const params = new URLSearchParams({ start_date: startDate, end_date: endDate });
      if (division) params.set("division", division);
      setData(await api.get("/founder-dashboard/?" + params.toString()));
    } catch (error) { onError(error.message); setData(null); }
    finally { setLoading(false); }
  }, [startDate, endDate, division, onError]);

  useEffect(() => { load(); }, [load]);
  const overview = data?.overview || {};
  return <div className="founder-dashboard">
    <div className="welcome-panel"><div><p className="eyebrow light">FOUNDER / GROUP OVERVIEW</p><h2>Business at a glance</h2><p>Operational visibility across the divisions and active Phase 1 workflows.</p></div><div className="welcome-symbol">S</div></div>
    <div className="panel dashboard-filters">
      <label>From<input type="date" value={startDate} max={endDate} onChange={e=>setStartDate(e.target.value)}/></label>
      <label>To<input type="date" value={endDate} min={startDate} onChange={e=>setEndDate(e.target.value)}/></label>
      <label>Division<select value={division} onChange={e=>setDivision(e.target.value)}><option value="">All divisions</option>{divisions.map(d=><option key={d.id} value={d.id}>{d.name}</option>)}</select></label>
      <button className="secondary" onClick={load} disabled={loading}>{loading ? "Refreshing…" : "↻ Refresh"}</button>
    </div>
    {loading && !data ? <div className="panel empty">Loading Founder dashboard…</div> : data && <>
      <div className="metric-grid dashboard-metrics">
        <Metric label="Sales today" value={money(overview.sales_today)} note="Order value created today"/>
        <Metric label="Sales this month" value={money(overview.sales_month)} note="Month-to-date order value"/>
        <Metric label="Sales this year" value={money(overview.sales_year)} note="Year-to-date order value"/>
        <Metric label="Enquiries" value={overview.enquiries} note="Created in selected period"/>
        <Metric label="Quotations" value={overview.quotations_created} note={`${overview.quotations_pending_approval || 0} pending approval`}/>
        <Metric label="Orders created" value={overview.orders_created} note={money(overview.order_value) + " selected-period value"}/>
        <Metric label="Confirmed orders" value={overview.orders_confirmed} note="Confirmed in selected period"/>
        <Metric label="Completed orders" value={overview.orders_completed} note="Closed in selected period"/>
        <Metric label="Delivery due" value={overview.orders_delivery_due} note="Due within selected date range"/>
        <Metric label="Open orders" value={overview.orders_open} note={`${overview.orders_delayed || 0} delayed`}/>
        <Metric label="Orders due today" value={overview.orders_due_today} note="Active orders"/>
        <Metric label="Pending approvals" value={overview.pending_approval_requests} note="Approval requests"/>
        <Metric label="Design reviews" value={overview.design_revisions_awaiting_review} note="Awaiting review"/>
        <Metric label="Overdue follow-ups" value={overview.overdue_follow_ups} note="Open follow-ups past due"/>
        <Metric label="Overdue tasks" value={overview.overdue_tasks} note="Incomplete tasks past deadline"/>
      </div>
      <div className="dashboard-status-grid">
        <StatusList heading="Orders by status" rows={data.orders_by_status}/>
        <StatusList heading="Designs by status" rows={data.designs_by_status}/>
        <StatusList heading="Production stages" rows={data.production_stages_by_status}/>
        <StatusList heading="Staff tasks" rows={data.tasks_by_status}/>
      </div>
      <section className="panel table-panel dashboard-division"><div className="panel-head"><div><h3>Division performance</h3><p className="muted">Operational totals for the selected period</p></div></div>
        <div className="table-scroll"><table><thead><tr><th>Division</th><th>Enquiries</th><th>Quotations</th><th>Orders</th><th>Open orders</th><th>Delayed</th><th>Order value</th></tr></thead><tbody>
          {data.divisions.map(d=><tr key={d.id}><td><strong>{d.name}</strong></td><td>{d.enquiries}</td><td>{d.quotations}</td><td>{d.orders}</td><td>{d.open_orders}</td><td>{d.delayed_orders}</td><td>{money(d.order_value)}</td></tr>)}
          {!data.divisions.length && <tr><td colSpan="7">No division data available.</td></tr>}
        </tbody></table></div>
      </section>
      <p className="dashboard-scope">{data.scope}</p>
    </>}
  </div>;
}
