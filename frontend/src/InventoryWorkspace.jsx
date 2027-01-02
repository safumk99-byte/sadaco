import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "./api.js";

const rows = value => Array.isArray(value) ? value : value?.results || [];
const today = () => new Date().toISOString().slice(0, 10);
const money = value => value == null ? "Not configured" : `₹${Number(value).toLocaleString("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 4 })}`;
const qty = value => value == null ? "—" : Number(value).toLocaleString("en-IN", { maximumFractionDigits: 3 });

export default function InventoryWorkspace({ user, options, onError }) {
  const permissions = new Set(user.permissions || []);
  const can = code => user.is_founder || permissions.has(code);
  const canMaterialManage = can("inventory.material.manage");
  const canStockPost = can("inventory.stock.post");
  const canStockReverse = can("inventory.stock.reverse");
  const canRateManage = can("inventory.rate.manage");
  async function exportInventory(format, dataset) {
    try { await api.download(`/reports/exports/${dataset}/?export_format=${format}`, `sadaco-${dataset}.${format}`); }
    catch (error) { onError(error.message); }
  }
  const canOffcutManage = can("inventory.offcut.manage");
  const [tab, setTab] = useState("materials");
  const [materials, setMaterials] = useState([]);
  const [movements, setMovements] = useState([]);
  const [rates, setRates] = useState([]);
  const [offcuts, setOffcuts] = useState([]);
  const [stocktakes, setStocktakes] = useState([]);
  const [jobs, setJobs] = useState([]);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [search, setSearch] = useState("");
  const [lowStockOnly, setLowStockOnly] = useState(false);
  const [seedDivision, setSeedDivision] = useState("");
  const [notice, setNotice] = useState("");
  const [showForm, setShowForm] = useState(false);
  const [materialForm, setMaterialForm] = useState({
    division: "", material_code: "", name: "", category: "", brand: "",
    thickness_specification: "", variant_colour: "", unit: "sheet",
    sheet_width_mm: "", sheet_height_mm: "", minimum_stock: "",
    storage_location: "", notes: ""
  });
  const [movementForm, setMovementForm] = useState({
    material: "", movement_type: "opening", quantity: "",
    movement_date: today(), job_card: "", source_issue: "", employee: "", unit_rate: "",
    reference: "", reason: ""
  });
  const [rateForm, setRateForm] = useState({
    material: "", rate_type: "purchase", rate: "", effective_from: today(),
    source_reference: "", notes: ""
  });
  const [stocktakeForm, setStocktakeForm] = useState({ material: "", counted_on: today(), counted_quantity: "", reason: "" });
  const [offcutForm, setOffcutForm] = useState({
    material: "", offcut_code: "", width_mm: "", height_mm: "",
    usable_area_sq_mm: "", quantity: "1", source_job_card: "", source_issue: "",
    storage_location: "", notes: ""
  });

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [m, s, r, o, j, st] = await Promise.allSettled([
        api.get("/inventory/materials/"),
        api.get("/inventory/stock-movements/"),
        api.get("/inventory/rates/"),
        api.get("/inventory/offcuts/"),
        api.get("/job-cards/"),
        api.get("/inventory/stocktakes/")
      ]);
      if (m.status !== "fulfilled") throw m.reason;
      setMaterials(rows(m.value));
      setMovements(s.status === "fulfilled" ? rows(s.value) : []);
      setRates(r.status === "fulfilled" ? rows(r.value) : []);
      setOffcuts(o.status === "fulfilled" ? rows(o.value) : []);
      setJobs(j.status === "fulfilled" ? rows(j.value) : []);
      setStocktakes(st.status === "fulfilled" ? rows(st.value) : []);
    } catch (error) {
      onError(error.message);
    } finally {
      setLoading(false);
    }
  }, [onError]);

  useEffect(() => { load(); }, [load]);
  useEffect(() => { if (!seedDivision && options.divisions?.length) setSeedDivision(options.divisions[0].id); }, [options.divisions, seedDivision]);

  const visibleMaterials = useMemo(() => materials.filter(item => {
    const term = search.trim().toLowerCase();
    return (!lowStockOnly || item.low_stock) && (!term || [item.material_code, item.name, item.category, item.brand, item.thickness_specification, item.variant_colour]
      .some(value => String(value || "").toLowerCase().includes(term)));
  }), [materials, search, lowStockOnly]);

  const selectedMaterial = materials.find(item => item.id === movementForm.material);
  const needsJob = ["job_issue", "wastage"].includes(movementForm.movement_type);
  const needsSourceIssue = movementForm.movement_type === "wastage";
  const needsRate = movementForm.movement_type === "opening";
  const sourceIssueOptions = movements.filter(item => item.movement_type === "job_issue" && item.material === movementForm.material && item.job_card === movementForm.job_card);

  async function createMaterial(event) {
    event.preventDefault(); setSaving(true); onError("");
    try {
      const payload = {
        ...materialForm,
        sheet_width_mm: materialForm.sheet_width_mm || null,
        sheet_height_mm: materialForm.sheet_height_mm || null,
        minimum_stock: materialForm.minimum_stock || null
      };
      await api.post("/inventory/materials/", payload);
      setShowForm(false); setMaterialForm({
        division: "", material_code: "", name: "", category: "", brand: "",
        thickness_specification: "", variant_colour: "", unit: "sheet",
        sheet_width_mm: "", sheet_height_mm: "", minimum_stock: "",
        storage_location: "", notes: ""
      });
      await load();
    } catch (error) { onError(error.message); }
    finally { setSaving(false); }
  }

  async function postMovement(event) {
    event.preventDefault(); setSaving(true); onError("");
    try {
      const payload = {
        ...movementForm,
        job_card: movementForm.job_card || null,
        employee: movementForm.employee || null,
        source_issue: needsSourceIssue ? movementForm.source_issue || null : null,
        unit_rate: needsRate && movementForm.unit_rate !== "" ? movementForm.unit_rate : null
      };
      await api.post("/inventory/stock-movements/", payload);
      setShowForm(false);
      setMovementForm({ material: "", movement_type: "opening", quantity: "", movement_date: today(), job_card: "", source_issue: "", employee: "", unit_rate: "", reference: "", reason: "" });
      await load();
    } catch (error) { onError(error.message); }
    finally { setSaving(false); }
  }

  async function createRate(event) {
    event.preventDefault(); setSaving(true); onError("");
    try {
      await api.post("/inventory/rates/", rateForm);
      setShowForm(false); setRateForm({ material: "", rate_type: "purchase", rate: "", effective_from: today(), source_reference: "", notes: "" });
      await load();
    } catch (error) { onError(error.message); }
    finally { setSaving(false); }
  }

  async function createStocktake(event) {
    event.preventDefault(); setSaving(true); onError("");
    try { await api.post("/inventory/stocktakes/", stocktakeForm); setShowForm(false); setStocktakeForm({ material: "", counted_on: today(), counted_quantity: "", reason: "" }); await load(); }
    catch (error) { onError(error.message); } finally { setSaving(false); }
  }

  async function approveStocktake(item) {
    if (!window.confirm(`Approve physical count for ${item.material_code}? Variance ${qty(item.variance)} will be posted to the stock ledger.`)) return;
    try { await api.post(`/inventory/stocktakes/${item.id}/approve/`, {}); await load(); } catch (error) { onError(error.message); }
  }

  async function createOffcut(event) {
    event.preventDefault(); setSaving(true); onError("");
    try {
      await api.post("/inventory/offcuts/", { ...offcutForm, source_job_card: offcutForm.source_job_card || null, source_issue: offcutForm.source_issue || null });
      setShowForm(false); setOffcutForm({ material: "", offcut_code: "", width_mm: "", height_mm: "", usable_area_sq_mm: "", quantity: "1", source_job_card: "", source_issue: "", storage_location: "", notes: "" });
      await load();
    } catch (error) { onError(error.message); }
    finally { setSaving(false); }
  }

  async function seedStandardCatalog() {
    if (!seedDivision) return;
    setSaving(true); onError(""); setNotice("");
    try {
      const result = await api.post("/inventory/materials/seed-standard-catalog/", { division: seedDivision });
      setNotice(`Standard catalogue loaded: ${result.created_materials} new materials, ${result.created_rates} rates; ${result.skipped_rates} existing rates preserved.`);
      await load();
    } catch (error) { onError(error.message); }
    finally { setSaving(false); }
  }

  async function reverseMovement(item) {
    const reason = window.prompt(`Why should movement ${item.id.slice(0, 8)} be reversed?`);
    if (!reason?.trim()) return;
    try {
      await api.post(`/inventory/stock-movements/${item.id}/reverse/`, { reason });
      await load();
    } catch (error) { onError(error.message); }
  }

  async function consumeOffcut(item) {
    const jobNumber = window.prompt("Destination job number (leave blank for a stock-only issue):") || "";
    const destinationJob = jobNumber.trim()
      ? jobs.find(job => job.job_number?.toLowerCase() === jobNumber.trim().toLowerCase())
      : null;
    if (jobNumber.trim() && !destinationJob) {
      onError(`Job ${jobNumber.trim()} was not found in your accessible jobs.`);
      return;
    }
    if (destinationJob && destinationJob.division !== item.division) {
      onError("The destination job must belong to the same division as the offcut.");
      return;
    }
    const reason = window.prompt(`Reason for issuing offcut ${item.offcut_code}?`) || "";
    try {
      await api.post(`/inventory/offcuts/${item.id}/consume/`, {
        reason,
        job_card: destinationJob?.id || null
      });
      await load();
    } catch (error) { onError(error.message); }
  }

  function openForm() {
    setShowForm(true);
    if (tab === "movements") setMovementForm(v => ({ ...v, material: materials[0]?.id || "" }));
    if (tab === "rates") setRateForm(v => ({ ...v, material: materials[0]?.id || "" }));
    if (tab === "offcuts") setOffcutForm(v => ({ ...v, material: materials[0]?.id || "" }));
    if (tab === "stocktakes") setStocktakeForm(v => ({ ...v, material: materials[0]?.id || "" }));
    if (tab === "materials") setMaterialForm(v => ({ ...v, division: options.divisions?.[0]?.id || "" }));
  }

  const tabs = [
    ["materials", "Material master"],
    ["movements", "Stock ledger"],
    ["rates", "Material rates"],
    ["offcuts", "Reusable offcuts"],
    ["stocktakes", "Physical stocktake"]
  ];
  const formAllowed = tab === "materials" ? canMaterialManage
    : tab === "movements" ? canStockPost
    : tab === "rates" ? canRateManage : tab === "offcuts" ? canOffcutManage : canStockPost;

  return <div className="operations-workspace">
    <div className="toolbar">
      <div className="search-wrap"><span>⌕</span><input value={search} onChange={event => setSearch(event.target.value)} placeholder="Search materials by code, name, brand or specification" /></div>
      {formAllowed && <button className="primary" onClick={() => showForm ? setShowForm(false) : openForm()}>{showForm ? "Close form" : tab === "materials" ? "＋ Add material" : tab === "movements" ? "＋ Post stock movement" : tab === "rates" ? "＋ Add rate" : tab === "offcuts" ? "＋ Register offcut" : "＋ Record physical count"}</button>}
      {user.is_founder && <><select aria-label="Catalogue division" value={seedDivision} onChange={e => setSeedDivision(e.target.value)}><option value="">Select division</option>{(options.divisions || []).map(x => <option key={x.id} value={x.id}>{x.name}</option>)}</select><button className="secondary" onClick={seedStandardCatalog} disabled={saving || !seedDivision}>Load SADACO catalogue</button></>}
      {tab === "materials" && <button className={lowStockOnly ? "tab active" : "secondary"} onClick={() => setLowStockOnly(value => !value)}>{lowStockOnly ? "Show all materials" : `Low stock only (${materials.filter(item => item.low_stock).length})`}</button>}
      {tab === "materials" && can("inventory.rate.view") && <><button className="secondary" onClick={() => exportInventory("xlsx","material-rates")}>Export rates XLSX</button><button className="secondary" onClick={() => exportInventory("pdf","material-rates")}>Export rates PDF</button></>}
      {tab === "movements" && can("inventory.stock.view") && <><button className="secondary" onClick={() => exportInventory("xlsx","stock")}>Export stock XLSX</button><button className="secondary" onClick={() => exportInventory("pdf","stock")}>Export stock PDF</button></>}
      <button className="secondary" onClick={load} disabled={loading}>↻ Refresh</button>
    </div>
    {notice && <div className="panel"><p>{notice}</p></div>}
    <div className="workspace-tabs">{tabs.map(([id, label]) => <button key={id} className={tab === id ? "tab active" : "tab"} onClick={() => { setTab(id); setShowForm(false); setSearch(""); }}>{label}</button>)}</div>

    {showForm && tab === "stocktakes" && <form className="panel create-form" onSubmit={createStocktake}>
      <div className="panel-head"><div><h3>Record physical stock count</h3><p className="muted">The system captures book stock at count time. Approval posts only the verified variance.</p></div></div>
      <div className="form-grid">
        <label>Material<select required value={stocktakeForm.material} onChange={e => setStocktakeForm({ ...stocktakeForm, material: e.target.value })}><option value="">Select material</option>{materials.filter(m => m.is_active).map(m => <option key={m.id} value={m.id}>{m.material_code} — {m.name}</option>)}</select></label>
        <Field label="Count date" type="date" required value={stocktakeForm.counted_on} onChange={v => setStocktakeForm({ ...stocktakeForm, counted_on: v })} />
        <Field label="Physically counted quantity" type="number" required value={stocktakeForm.counted_quantity} onChange={v => setStocktakeForm({ ...stocktakeForm, counted_quantity: v })} />
      </div>
      <label>Count notes / variance reason<textarea required value={stocktakeForm.reason} onChange={e => setStocktakeForm({ ...stocktakeForm, reason: e.target.value })} /></label>
      <div className="form-actions"><button type="button" className="secondary" onClick={() => setShowForm(false)}>Cancel</button><button className="primary" disabled={saving}>{saving ? "Saving…" : "Save count for approval"}</button></div>
    </form>}

    {showForm && tab === "materials" && <form className="panel create-form" onSubmit={createMaterial}>
      <div className="panel-head"><div><h3>New inventory material</h3><p className="muted">Stock quantities are ledger-derived. Initial quantities must be posted as an opening movement.</p></div></div>
      <div className="form-grid">
        <label>Division<select required value={materialForm.division} onChange={e => setMaterialForm({ ...materialForm, division: e.target.value })}><option value="">Select division</option>{(options.divisions || []).map(item => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>
        <Field label="Material code" required value={materialForm.material_code} onChange={v => setMaterialForm({ ...materialForm, material_code: v })} />
        <Field label="Material name" required value={materialForm.name} onChange={v => setMaterialForm({ ...materialForm, name: v })} />
        <Field label="Category" required value={materialForm.category} onChange={v => setMaterialForm({ ...materialForm, category: v })} />
        <Field label="Brand" value={materialForm.brand} onChange={v => setMaterialForm({ ...materialForm, brand: v })} />
        <Field label="Thickness / specification" value={materialForm.thickness_specification} onChange={v => setMaterialForm({ ...materialForm, thickness_specification: v })} />
        <Field label="Variant / colour" value={materialForm.variant_colour} onChange={v => setMaterialForm({ ...materialForm, variant_colour: v })} />
        <label>Stock unit<select value={materialForm.unit} onChange={e => setMaterialForm({ ...materialForm, unit: e.target.value })}>{["sheet","sq_ft","sq_m","piece","pcs","meter","kg","litre","pack","roll","set"].map(value => <option key={value}>{value}</option>)}</select></label>
        <Field label="Sheet width (mm)" type="number" value={materialForm.sheet_width_mm} onChange={v => setMaterialForm({ ...materialForm, sheet_width_mm: v })} />
        <Field label="Sheet height (mm)" type="number" value={materialForm.sheet_height_mm} onChange={v => setMaterialForm({ ...materialForm, sheet_height_mm: v })} />
        <Field label="Minimum stock" type="number" value={materialForm.minimum_stock} onChange={v => setMaterialForm({ ...materialForm, minimum_stock: v })} />
        <Field label="Storage location" value={materialForm.storage_location} onChange={v => setMaterialForm({ ...materialForm, storage_location: v })} />
      </div>
      <label>Notes<textarea value={materialForm.notes} onChange={e => setMaterialForm({ ...materialForm, notes: e.target.value })} /></label>
      <div className="form-actions"><button type="button" className="secondary" onClick={() => setShowForm(false)}>Cancel</button><button className="primary" disabled={saving}>{saving ? "Saving…" : "Save material"}</button></div>
    </form>}

    {showForm && tab === "movements" && <form className="panel create-form" onSubmit={postMovement}>
      <div className="panel-head"><div><h3>Post stock movement</h3><p className="muted">Posted movements are immutable. Corrections require a reversal with a reason.</p></div></div>
      <div className="form-grid">
        <label>Material<select required value={movementForm.material} onChange={e => setMovementForm({ ...movementForm, material: e.target.value })}><option value="">Select material</option>{materials.filter(m => m.is_active).map(m => <option key={m.id} value={m.id}>{m.material_code} — {m.name}</option>)}</select></label>
        <label>Movement type<select value={movementForm.movement_type} onChange={e => setMovementForm({ ...movementForm, movement_type: e.target.value, job_card: "", source_issue: "", unit_rate: "" })}>{[["opening","Opening"],["job_issue","Job issue"],["return","Return"],["wastage","Wastage"],["adjustment_in","Adjustment in"],["adjustment_out","Adjustment out"],["closing_in","Closing in"],["closing_out","Closing out"]].map(([value,label]) => <option key={value} value={value}>{label}</option>)}</select></label>
        <Field label={`Quantity${selectedMaterial ? ` (${selectedMaterial.unit})` : ""}`} required type="number" value={movementForm.quantity} onChange={v => setMovementForm({ ...movementForm, quantity: v })} />
        <Field label="Movement date" type="date" required value={movementForm.movement_date} onChange={v => setMovementForm({ ...movementForm, movement_date: v })} />
        {needsJob && <label>Job card<select required value={movementForm.job_card} onChange={e => setMovementForm({ ...movementForm, job_card: e.target.value, source_issue: "" })}><option value="">Select job card</option>{jobs.filter(j => !selectedMaterial || j.division === selectedMaterial.division).map(j => <option key={j.id} value={j.id}>{j.job_number}</option>)}</select></label>}
        {needsSourceIssue && <label>Source material issue<select required value={movementForm.source_issue} onChange={e => setMovementForm({ ...movementForm, source_issue: e.target.value })}><option value="">Select exact job issue</option>{sourceIssueOptions.map(item => <option key={item.id} value={item.id}>{item.movement_date} · {qty(item.quantity)} · {money(item.unit_rate)}</option>)}</select></label>}
        {needsSourceIssue && <p className="muted">Wastage is allocated against the selected issue and does not deduct stock a second time.</p>}
        {needsRate && <Field label="Unit rate (optional)" type="number" value={movementForm.unit_rate} onChange={v => setMovementForm({ ...movementForm, unit_rate: v })} />}
        <Field label="Reference / invoice" value={movementForm.reference} onChange={v => setMovementForm({ ...movementForm, reference: v })} />
      </div>
      <label>Reason / notes<textarea value={movementForm.reason} onChange={e => setMovementForm({ ...movementForm, reason: e.target.value })} /></label>
      <div className="form-actions"><button type="button" className="secondary" onClick={() => setShowForm(false)}>Cancel</button><button className="primary" disabled={saving}>{saving ? "Posting…" : "Post movement"}</button></div>
    </form>}

    {showForm && tab === "rates" && <form className="panel create-form" onSubmit={createRate}>
      <div className="panel-head"><div><h3>Add effective-dated material rate</h3><p className="muted">Old rates remain unchanged and existing stock issues retain their historical rate snapshot.</p></div></div>
      <div className="form-grid">
        <label>Material<select required value={rateForm.material} onChange={e => setRateForm({ ...rateForm, material: e.target.value })}><option value="">Select material</option>{materials.map(m => <option key={m.id} value={m.id}>{m.material_code} — {m.name}</option>)}</select></label>
        <label>Rate type<select value={rateForm.rate_type} onChange={e => setRateForm({ ...rateForm, rate_type: e.target.value })}><option value="purchase">Purchase</option><option value="retail">Retail</option></select></label>
        <Field label="Rate (INR)" type="number" required value={rateForm.rate} onChange={v => setRateForm({ ...rateForm, rate: v })} />
        <Field label="Effective from" type="date" required value={rateForm.effective_from} onChange={v => setRateForm({ ...rateForm, effective_from: v })} />
        <Field label="Source reference" value={rateForm.source_reference} onChange={v => setRateForm({ ...rateForm, source_reference: v })} />
      </div>
      <label>Notes<textarea value={rateForm.notes} onChange={e => setRateForm({ ...rateForm, notes: e.target.value })} /></label>
      <div className="form-actions"><button type="button" className="secondary" onClick={() => setShowForm(false)}>Cancel</button><button className="primary" disabled={saving}>{saving ? "Saving…" : "Save rate"}</button></div>
    </form>}

    {showForm && tab === "offcuts" && <form className="panel create-form" onSubmit={createOffcut}>
      <div className="panel-head"><div><h3>Register reusable offcut</h3><p className="muted">The return is posted to the stock ledger and the source job's cost snapshot is retained when available.</p></div></div>
      <div className="form-grid">
        <label>Material<select required value={offcutForm.material} onChange={e => setOffcutForm({ ...offcutForm, material: e.target.value })}><option value="">Select material</option>{materials.map(m => <option key={m.id} value={m.id}>{m.material_code} — {m.name}</option>)}</select></label>
        <Field label="Offcut ID" required value={offcutForm.offcut_code} onChange={v => setOffcutForm({ ...offcutForm, offcut_code: v })} />
        <Field label="Width (mm)" type="number" required value={offcutForm.width_mm} onChange={v => setOffcutForm({ ...offcutForm, width_mm: v })} />
        <Field label="Height (mm)" type="number" required value={offcutForm.height_mm} onChange={v => setOffcutForm({ ...offcutForm, height_mm: v })} />
        <Field label="Usable area (sq mm)" type="number" required value={offcutForm.usable_area_sq_mm} onChange={v => setOffcutForm({ ...offcutForm, usable_area_sq_mm: v })} />
        <Field label="Stock quantity" type="number" required value={offcutForm.quantity} onChange={v => setOffcutForm({ ...offcutForm, quantity: v })} />
        <label>Source job card<select value={offcutForm.source_job_card} onChange={e => setOffcutForm({ ...offcutForm, source_job_card: e.target.value, source_issue: "" })}><option value="">Not linked</option>{jobs.filter(j => !offcutForm.material || j.division === materials.find(m => m.id === offcutForm.material)?.division).map(j => <option key={j.id} value={j.id}>{j.job_number}</option>)}</select></label>
        {offcutForm.source_job_card && <label>Source material issue<select required value={offcutForm.source_issue} onChange={e => setOffcutForm({ ...offcutForm, source_issue: e.target.value })}><option value="">Select exact job issue</option>{movements.filter(item => item.movement_type === "job_issue" && item.material === offcutForm.material && item.job_card === offcutForm.source_job_card).map(item => <option key={item.id} value={item.id}>{item.movement_date} · {qty(item.quantity)} · {money(item.unit_rate)}</option>)}</select></label>}
        <Field label="Storage location" value={offcutForm.storage_location} onChange={v => setOffcutForm({ ...offcutForm, storage_location: v })} />
      </div>
      <label>Notes<textarea value={offcutForm.notes} onChange={e => setOffcutForm({ ...offcutForm, notes: e.target.value })} /></label>
      <div className="form-actions"><button type="button" className="secondary" onClick={() => setShowForm(false)}>Cancel</button><button className="primary" disabled={saving}>{saving ? "Saving…" : "Register offcut"}</button></div>
    </form>}

    <div className="panel table-panel">
      <div className="panel-head"><div><h3>{tabs.find(item => item[0] === tab)?.[1]}</h3><p className="muted">{loading ? "Loading records…" : "Division-scoped live inventory data"}</p></div><span className="refresh-label">{loading ? "Loading…" : "Live API data"}</span></div>
      {tab === "stocktakes" && <div className="table-scroll"><table><thead><tr><th>Count date</th><th>Material</th><th>Book stock</th><th>Physical count</th><th>Variance</th><th>Reason</th><th>Status</th><th>Counted by</th><th>Action</th></tr></thead><tbody>{stocktakes.map(item => <tr key={item.id}><td>{item.counted_on}</td><td><strong>{item.material_code}</strong><small className="muted block">{item.material_name}</small></td><td>{qty(item.book_quantity)}</td><td>{qty(item.counted_quantity)}</td><td><strong>{qty(item.variance)}</strong></td><td>{item.reason}</td><td><span className={`status status-${item.status === "approved" ? "completed" : "pending"}`}>{item.status}</span></td><td>{item.counted_by_name}</td><td>{canStockPost && item.status === "draft" && <button className="secondary" onClick={() => approveStocktake(item)}>Approve & post variance</button>}</td></tr>)}</tbody></table>{!stocktakes.length && <div className="empty">No physical stock counts recorded.</div>}</div>}
      {tab === "materials" && <div className="table-scroll"><table><thead><tr><th>Material</th><th>Category / brand</th><th>Specification</th><th>Stock</th><th>Minimum</th><th>Purchase rate</th><th>Retail rate</th><th>Sheet size / area</th><th>Valuation</th><th>Location</th></tr></thead><tbody>{visibleMaterials.map(item => <tr key={item.id}><td><strong>{item.material_code}</strong><small className="muted block">{item.name}</small><small className="muted block">{item.division_name || options.divisions?.find(d => d.id === item.division)?.name}</small></td><td>{item.category}<small className="muted block">{item.brand || "—"}</small></td><td>{item.thickness_specification || "—"}<small className="muted block">{item.variant_colour || "—"}</small></td><td><strong>{qty(item.current_stock)} {item.unit}</strong>{item.low_stock && <small className="status status-rework_required block">Low stock</small>}</td><td>{item.minimum_stock == null ? "Not set" : qty(item.minimum_stock)}</td><td>{money(item.purchase_rate)}<small className="muted block">{money(item.purchase_rate_per_sq_ft)} / sq ft</small></td><td>{money(item.retail_rate)}<small className="muted block">{money(item.retail_rate_per_sq_ft)} / sq ft</small></td><td>{item.sheet_width_mm && item.sheet_height_mm ? `${qty(item.sheet_width_mm)} × ${qty(item.sheet_height_mm)} mm (${qty(item.sheet_area_sq_ft)} sq ft)` : "—"}</td><td>{item.valuation_complete ? money(item.stock_value) : "Incomplete rate history"}</td><td>{item.storage_location || "—"}</td></tr>)}</tbody></table>{!visibleMaterials.length && <div className="empty">No materials found in your permitted divisions.</div>}</div>}
      {tab === "movements" && <div className="table-scroll"><table><thead><tr><th>Date</th><th>Material</th><th>Movement</th><th>Direction</th><th>Quantity</th><th>Unit rate</th><th>Job / order</th><th>Reference / reason</th><th>Action</th></tr></thead><tbody>{movements.map(item => <tr key={item.id}><td>{item.movement_date}</td><td><strong>{item.material_code}</strong><small className="muted block">{item.material_name}</small></td><td>{item.movement_type}</td><td><span className={item.direction === "in" ? "status status-completed" : "status status-pending"}>{item.direction.toUpperCase()}</span></td><td>{qty(item.quantity)}</td><td>{money(item.unit_rate)}</td><td>{item.job_number || "—"}<small className="muted block">{item.order_number || ""}</small></td><td>{item.reference || "—"}<small className="muted block">{item.reason}</small></td><td>{canStockReverse && item.movement_type !== "reversal" && <button className="secondary" onClick={() => reverseMovement(item)}>Reverse</button>}</td></tr>)}</tbody></table>{!movements.length && <div className="empty">No stock movements available.</div>}</div>}
      {tab === "rates" && <div className="table-scroll"><table><thead><tr><th>Effective from</th><th>Material</th><th>Rate type</th><th>Rate</th><th>Source</th><th>Created by</th></tr></thead><tbody>{rates.map(item => <tr key={item.id}><td>{item.effective_from}</td><td><strong>{item.material_code}</strong><small className="muted block">{item.material_name}</small></td><td>{item.rate_type}</td><td>{money(item.rate)}</td><td>{item.source_reference || "—"}</td><td>{item.created_by_name}</td></tr>)}</tbody></table>{!rates.length && <div className="empty">No rate history configured.</div>}</div>}
      {tab === "offcuts" && <div className="table-scroll"><table><thead><tr><th>Offcut ID</th><th>Material</th><th>Dimensions</th><th>Usable area</th><th>Quantity</th><th>Location</th><th>Source job</th><th>Status</th><th>Action</th></tr></thead><tbody>{offcuts.map(item => <tr key={item.id}><td><strong>{item.offcut_code}</strong></td><td>{item.material_code}<small className="muted block">{item.material_name}</small></td><td>{qty(item.width_mm)} × {qty(item.height_mm)} mm</td><td>{qty(item.usable_area_sq_mm)} sq mm</td><td>{qty(item.quantity)}</td><td>{item.storage_location || "—"}</td><td>{item.source_job_number || "—"}</td><td><span className={`status status-${item.status === "available" ? "completed" : "pending"}`}>{item.status}</span></td><td>{canOffcutManage && item.status === "available" && <button className="secondary" onClick={() => consumeOffcut(item)}>Issue for reuse</button>}</td></tr>)}</tbody></table>{!offcuts.length && <div className="empty">No reusable offcuts registered.</div>}</div>}
    </div>
  </div>;
}

function Field({ label, value, onChange, type = "text", required = false }) {
  return <label>{label}<input type={type} value={value} onChange={event => onChange(event.target.value)} required={required} /></label>;
}
