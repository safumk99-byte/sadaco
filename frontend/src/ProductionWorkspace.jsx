import { useCallback, useEffect, useMemo, useState } from "react";
import { api } from "./api.js";

const rows = (v) => Array.isArray(v) ? v : v?.results || [];
const label = (v) => ({pending:"Pending",assigned:"Assigned",in_progress:"In progress",on_hold:"On hold",completed:"Completed",rework_required:"Rework required"}[v]||v||"—");
const when = (v) => v ? new Date(v).toLocaleString() : "—";

export default function ProductionWorkspace({user,options,onError}) {
 const [jobs,setJobs]=useState([]),[orders,setOrders]=useState([]),[revisions,setRevisions]=useState([]),[designRecords,setDesignRecords]=useState([]),[timers,setTimers]=useState([]);
 const [loading,setLoading]=useState(false),[saving,setSaving]=useState(false),[showCreate,setShowCreate]=useState(false),[search,setSearch]=useState("");
 const [selected,setSelected]=useState(null),[stageForm,setStageForm]=useState({assigned_to:"",expected_completion:"",remarks:""});
 const [progress,setProgress]=useState({status:"in_progress",note:"",evidence_file:""}),[progressFile,setProgressFile]=useState(null);
 const [materialForm,setMaterialForm]=useState({line_number:"1",material_name:"",brand:"",specification:"",colour_or_variant:"",inventory_material:"",source_issue:"",unit:"pcs",planned_quantity:"",estimated_area_sq_ft:"",layout_notes:"",notes:""});
 const [jobForm,setJobForm]=useState({job_number:"",sales_order:"",approved_design_revision:"",division:"",department:"",planned_start:"",planned_completion:"",requirements:"",notes:""});
 const [timerForm,setTimerForm]=useState({production_stage:"",work_description:""});
 const [materials,setMaterials]=useState([]);
 const [inventoryMaterials,setInventoryMaterials]=useState([]);
 const [jobIssues,setJobIssues]=useState([]);
 const [costing,setCosting]=useState(null);
 const [costForm,setCostForm]=useState({record_type:"estimate",cost_type:"material",description:"",amount:"",source_reference:"",revision:1,planned_quantity:"",planned_unit:"",planned_minutes:"",planned_area_sq_ft:"",planned_hours:"",planned_rate:"",planned_layout_notes:""});
 const [machineRates,setMachineRates]=useState([]);
 const [labourRates,setLabourRates]=useState([]);
 const [costingTemplates,setCostingTemplates]=useState([]);
 const [templateForm,setTemplateForm]=useState({division:"",name:"",product_type:"",description:"",template_lines:'[{"cost_type":"material","description":"Material usage","planned_unit":"sq_ft"},{"cost_type":"laser_cutting","description":"Laser cutting time","planned_unit":"minute"},{"cost_type":"labour","description":"Production labour","planned_unit":"hour"}]'});
 const [selectedTemplate,setSelectedTemplate]=useState("");
 const [templateAmounts,setTemplateAmounts]=useState([]);
 const [pricingForm,setPricingForm]=useState({division:"",total_cost:"",quantity:"1",pricing_mode:"percentage_markup",fixed_profit_per_unit:"",markup_percentage:"",target_margin_percentage:"",entered_unit_price:"",discount_percentage:"0"});
 const [pricingResult,setPricingResult]=useState(null);
 const [labourRateForm,setLabourRateForm]=useState({division:"",staff:"",hourly_rate:"",effective_from:new Date().toISOString().slice(0,10),productive_hours_month:"214.5",notes:""});
 const [machineOperations,setMachineOperations]=useState([]);
 const [machineForm,setMachineForm]=useState({job_card:"",operation_type:"laser_cutting",duration_minutes:"",area_sq_ft:"",material_name:"",thickness_specification:"",description:""});
 const [machineDivision,setMachineDivision]=useState("");
 const [machineAssets,setMachineAssets]=useState([]),[machineSchedules,setMachineSchedules]=useState([]);
 const [assetForm,setAssetForm]=useState({division:"",asset_code:"",name:"",machine_type:"cnc",location:""});
 const [scheduleForm,setScheduleForm]=useState({machine:"",job_card:"",production_stage:"",cutting_file:"",assigned_to:"",scheduled_start:"",scheduled_end:"",notes:""});
 const [scheduleCloseForms,setScheduleCloseForms]=useState({});
 const canRecordMachine=user.is_founder||(user.permissions||[]).includes("production.machine.record");
 async function calculatePricing(e) {
  e.preventDefault();
  try {
   const result=await api.post("/finance/pricing-calculator/",pricingForm);
   setPricingResult(result);
  } catch(error) { onError(error.message); }
 }
 async function saveCostingTemplate(e) {
  e.preventDefault();
  let template_lines;
  try { template_lines = JSON.parse(templateForm.template_lines); }
  catch { onError("Template lines must be valid JSON."); return; }
  setSaving(true);
  try {
   await api.post("/finance/job-costing-templates/", {...templateForm, template_lines});
   setTemplateForm(v=>({...v,name:"",product_type:"",description:""}));
   setCostingTemplates(rows(await api.get("/finance/job-costing-templates/?include_inactive=true")));
  } catch(error) { onError(error.message); }
  finally { setSaving(false); }
 }
 function loadTemplateLine(line) {
  setCostForm(v=>({...v,record_type:"estimate",cost_type:line.cost_type,description:line.description,
   amount:"",planned_quantity:line.planned_quantity??"",planned_unit:line.planned_unit??"",
   planned_minutes:line.planned_minutes??"",planned_area_sq_ft:line.planned_area_sq_ft??"",
   planned_hours:line.planned_hours??"",planned_rate:line.planned_rate??"",
   planned_layout_notes:line.planned_layout_notes??""}));
 }
 async function applyCostingTemplate() {
  if(!selected||!selectedTemplate){onError("Select a job card and an active costing template.");return;}
  const template=costingTemplates.find(row=>row.id===selectedTemplate);
  if(!template)return;
  const line_amounts=template.template_lines.map((line,index)=>({amount:templateAmounts[index]||""}));
  if(line_amounts.some(row=>!row.amount||!Number.isFinite(Number(row.amount))||Number(row.amount)<=0)){onError("Enter a verified positive amount for every template line.");return;}
  setSaving(true);
  try{await api.post(`/job-cards/${selected.id}/costing/apply-template/`,{template_id:template.id,line_amounts});setSelectedTemplate("");setTemplateAmounts([]);await loadCosting();}
  catch(error){onError(error.message);}finally{setSaving(false);}
 }
 async function deactivateTemplate(template) {
  try {
   await api.patch("/finance/job-costing-templates/",{id:template.id,is_active:false});
   setCostingTemplates(rows(await api.get("/finance/job-costing-templates/?include_inactive=true")));
  } catch(error) { onError(error.message); }
 }
 async function exportJobCosts(format) {
  try { await api.download(`/reports/exports/job-costing/?export_format=${format}`, `sadaco-job-costing.${format}`); }
  catch(e) { onError(e.message); }
 }
 const canConfigureLabour=user.is_founder;
 const load=useCallback(async()=>{
  setLoading(true);onError("");
  try{
   const canCreate = user.is_founder || (user.permissions||[]).includes("production.jobcard.create");
   const requests = [api.get("/job-cards/"),api.get("/work-time/")];
   if(canCreate) requests.push(api.get("/sales-orders/"),api.get("/design-revisions/"),api.get("/design-records/"));
   const result = await Promise.allSettled(requests);
   if(result[0].status!=="fulfilled") throw result[0].reason;
   if(result[1].status!=="fulfilled") throw result[1].reason;
   setJobs(rows(result[0].value));setTimers(rows(result[1].value));
   setOrders(canCreate&&result[2]?.status==="fulfilled"?rows(result[2].value):[]);
   setRevisions(canCreate&&result[3]?.status==="fulfilled"?rows(result[3].value):[]);
   setDesignRecords(canCreate&&result[4]?.status==="fulfilled"?rows(result[4].value):[]);
  }catch(e){onError(e.message);setJobs([]);setOrders([]);setRevisions([]);setTimers([]);}
  finally{setLoading(false);}
 },[onError,user]);
 useEffect(()=>{load();},[load]);
 const loadMachineData=useCallback(async()=>{
  if(!canRecordMachine)return;
  const [ratesResult,opsResult,assetsResult,schedulesResult]=await Promise.allSettled([
   api.get("/production/machine-rates/"),api.get("/production/machine-operations/"),
   api.get("/production/machines/"),api.get("/production/machine-schedules/")
  ]);
  setMachineRates(ratesResult.status==="fulfilled"?rows(ratesResult.value):[]);
  setMachineOperations(opsResult.status==="fulfilled"?rows(opsResult.value):[]);
  setMachineAssets(assetsResult.status==="fulfilled"?rows(assetsResult.value):[]);
  setMachineSchedules(schedulesResult.status==="fulfilled"?rows(schedulesResult.value):[]);
 },[canRecordMachine]);
 useEffect(()=>{loadMachineData();},[loadMachineData]);
 useEffect(()=>{if(canConfigureLabour)api.get("/finance/job-labour-rates/").then(data=>setLabourRates(rows(data))).catch(e=>onError(e.message));},[canConfigureLabour,onError]);
 useEffect(()=>{if(canConfigureLabour)api.get("/finance/job-costing-templates/?include_inactive=true").then(data=>setCostingTemplates(rows(data))).catch(e=>onError(e.message));},[canConfigureLabour,onError]);
 useEffect(()=>{if(!machineDivision&&options.divisions?.length)setMachineDivision(options.divisions[0].id);},[machineDivision,options.divisions]);
 const visible=useMemo(()=>jobs.filter(j=>!search||[j.job_number,j.status,j.department_name].some(v=>String(v||"").toLowerCase().includes(search.toLowerCase()))),[jobs,search]);
 const approvedRevisions=revisions.filter(r=>r.status==="approved"&&r.locked_at);
 const staff=(division)=> (options.staff||[]).filter(s=>(s.division_ids||[]).includes(division));
 const canAssignStages=user.is_founder||(user.permissions||[]).includes("production.stage.assign");
 const canManageProduction=user.is_founder||(user.permissions||[]).includes("production.stage.manage");
 const canReportStage=stage=>canManageProduction||String(stage.assigned_to)===String(user.id);
 const canWorkOnJob=job=>(job.stages||[]).some(stage=>String(stage.assigned_to)===String(user.id))||canManageProduction;
 async function createJob(e){
  e.preventDefault();setSaving(true);
  try{
   await api.post("/job-cards/",{...jobForm,planned_start:jobForm.planned_start||null,planned_completion:jobForm.planned_completion||null});
   setShowCreate(false);setJobForm({job_number:"",sales_order:"",approved_design_revision:"",division:"",department:"",planned_start:"",planned_completion:"",requirements:"",notes:""});await load();
  }catch(err){onError(err.message);}finally{setSaving(false);}
 }
 async function openJob(job){
  setMaterials([]);setCosting(null);setInventoryMaterials([]);setJobIssues([]);
  const [materialResult,costResult,inventoryResult,issueResult]=await Promise.allSettled([
   api.get(`/job-cards/${job.id}/materials/`),api.get(`/job-cards/${job.id}/costing/`),
   api.get(`/inventory/materials/?division=${job.division}`),
   api.get(`/inventory/stock-movements/?job_card=${job.id}&movement_type=job_issue`)
  ]);
  if(materialResult.status==="fulfilled")setMaterials(rows(materialResult.value));
  else onError(materialResult.reason.message);
  setInventoryMaterials(inventoryResult.status==="fulfilled"?rows(inventoryResult.value).filter(x=>x.is_active):[]);
  setJobIssues(issueResult.status==="fulfilled"?rows(issueResult.value):[]);
  if(costResult.status==="fulfilled"&&costResult.value?.material){
   setCosting(costResult.value);
   setCostForm(v=>({...v,revision:costResult.value.estimate_revision||1}));
  }
  setSelected(job);
 }
 async function loadCosting(){
  if(!selected)return;
  try{const data=await api.get(`/job-cards/${selected.id}/costing/`);setCosting(data);setCostForm(v=>({...v,revision:data.estimate_revision||1}));}
  catch(e){onError(e.message);}
 }
 async function closeJobCosts(){
  if(!selected)return;
  if(!window.confirm("Confirm that all actual costs for this job have been reviewed and recorded?"))return;
  setSaving(true);
  try{await api.post(`/job-cards/${selected.id}/costing/`,{record_type:"close",notes:"Actual job costs reviewed and closed."});await loadCosting();}
  catch(e){onError(e.message);}finally{setSaving(false);}
 }
 async function recordJobCost(e){
  e.preventDefault();if(!selected)return;setSaving(true);
  try{await api.post(`/job-cards/${selected.id}/costing/`,{...costForm,amount:costForm.amount,revision:Number(costForm.revision)});setCostForm(v=>({...v,description:"",amount:"",source_reference:"",planned_quantity:"",planned_unit:"",planned_minutes:"",planned_area_sq_ft:"",planned_hours:"",planned_rate:"",planned_staff:"",planned_layout_notes:""}));await loadCosting();}
  catch(e){onError(e.message);}finally{setSaving(false);}
 }
 async function assign(stage){
  try{await api.post(`/production-stages/${stage.id}/assign/`,{assigned_to:stageForm.assigned_to,expected_completion:stageForm.expected_completion?new Date(stageForm.expected_completion).toISOString():null,remarks:stageForm.remarks});await load();const refreshed=rows(await api.get("/job-cards/"));setJobs(refreshed);const j=refreshed.find(x=>x.id===selected.id);if(j)setSelected(j);}
  catch(e){onError(e.message);}
 }
 async function updateStage(stage){
  try{
   let evidenceId=progress.evidence_file||null;
   if(progressFile){
    const body=new FormData();body.append("file",progressFile);
    body.append("context_type","production_stage");body.append("context_id",stage.id);
    const uploaded=await api.upload("/files/upload/",body);evidenceId=uploaded.id;
   }
   await api.post(`/production-stages/${stage.id}/progress/`,{status:progress.status,note:progress.note,evidence_file:evidenceId});
   setProgress({status:"in_progress",note:"",evidence_file:""});setProgressFile(null);
   await load();const refreshed=rows(await api.get("/job-cards/"));setJobs(refreshed);const j=refreshed.find(x=>x.id===selected.id);if(j)setSelected(j);
  }catch(e){onError(e.message);}
 }
 async function addMaterial(e){
  e.preventDefault();
  try{
   await api.post(`/job-cards/${selected.id}/materials/`,{...materialForm,line_number:Number(materialForm.line_number),inventory_material:materialForm.inventory_material||null,source_issue:materialForm.source_issue||null,planned_quantity:materialForm.planned_quantity,estimated_area_sq_ft:materialForm.estimated_area_sq_ft||null});
   setMaterialForm(v=>({...v,line_number:String(Number(v.line_number)+1),material_name:"",brand:"",specification:"",colour_or_variant:"",inventory_material:"",source_issue:"",planned_quantity:"",estimated_area_sq_ft:"",layout_notes:"",notes:""}));
   setMaterials(rows(await api.get(`/job-cards/${selected.id}/materials/`)));
  }catch(e){onError(e.message);}
 }
 async function updateUsage(item){
  const actual=window.prompt("Actual quantity consumed",item.actual_quantity??"");
  if(actual===null)return;
  const sheets=window.prompt("Actual sheets used (optional)",item.sheets_used??"");
  if(sheets===null)return;
  const area=window.prompt("Actual consumed area in sq ft (optional)",item.actual_area_sq_ft??"");
  if(area===null)return;
  const layout=window.prompt("Nesting / cutting layout notes",item.layout_notes??"");
  if(layout===null)return;
  try{
   await api.patch(`/job-cards/${selected.id}/materials/${item.id}/`,{
    actual_quantity:actual,sheets_used:sheets||null,actual_area_sq_ft:area||null,layout_notes:layout
   });
   setMaterials(rows(await api.get(`/job-cards/${selected.id}/materials/`)));
  }catch(e){onError(e.message);}
 }
 async function startTimer(){
  try{await api.post("/work-time/start/",{job_card:selected.id,production_stage:timerForm.production_stage||null,work_description:timerForm.work_description});await load();}
  catch(e){onError(e.message);}
 }
 async function saveLabourRate(e){
  e.preventDefault();
  try{await api.post("/finance/job-labour-rates/",{...labourRateForm,staff:labourRateForm.staff||null});const data=await api.get("/finance/job-labour-rates/");setLabourRates(rows(data));setLabourRateForm(v=>({...v,staff:"",hourly_rate:"",notes:""}));}
  catch(e){onError(e.message);}
 }
 async function seedSuppliedLabourRates(){
  if(!labourRateForm.division){onError("Select a division before loading supplied salary rates.");return;}
  try{
   const result=await api.post("/finance/job-labour-rates/",{
    action:"seed_supplied",division:labourRateForm.division,effective_from:labourRateForm.effective_from,productive_hours_month:labourRateForm.productive_hours_month
   });
   const data=await api.get("/finance/job-labour-rates/");setLabourRates(rows(data));
   const skipped=result.skipped||[];
   window.alert(`Supplied labour rates: ${result.created.length} added, ${result.existing.length} already present, ${skipped.length} skipped. Review skipped staff assignments if any.`);
  }catch(e){onError(e.message);}
 }
 async function seedMachineRates(){
  if(!machineDivision)return;
  try{const result=await api.post("/production/machine-rates/seed-supplied/",{division:machineDivision});onError("");await loadMachineData();window.alert(`Machine rates loaded: ${result.created_rates} new, ${result.existing_rates} already present.`);}
  catch(e){onError(e.message);}
 }
 async function recordMachine(e){
  e.preventDefault();
  try{
   const payload={job_card:machineForm.job_card,operation_type:machineForm.operation_type,description:machineForm.description};
   if(machineForm.operation_type==="cnc"){payload.area_sq_ft=machineForm.area_sq_ft;payload.material_name=machineForm.material_name;payload.thickness_specification=machineForm.thickness_specification;}
   else payload.duration_minutes=machineForm.duration_minutes;
   await api.post("/production/machine-operations/",payload);
   setMachineForm(v=>({...v,duration_minutes:"",area_sq_ft:"",material_name:"",thickness_specification:"",description:""}));
   await loadMachineData();
  }catch(e){onError(e.message);}
 }
 async function registerMachine(e){
  e.preventDefault();
  try{await api.post("/production/machines/",assetForm);setAssetForm({division:"",asset_code:"",name:"",machine_type:"cnc",location:""});await loadMachineData();}
  catch(e){onError(e.message);}
 }
 async function createMachineSchedule(e){
  e.preventDefault();
  try{
   await api.post("/production/machine-schedules/",{
    ...scheduleForm,scheduled_start:new Date(scheduleForm.scheduled_start).toISOString(),
    scheduled_end:new Date(scheduleForm.scheduled_end).toISOString()
   });
   setScheduleForm(v=>({...v,job_card:"",production_stage:"",cutting_file:"",assigned_to:"",notes:""}));
   await loadMachineData();
  }catch(e){onError(e.message);}
 }
 async function transitionMachineSchedule(item,action){
  try{
   const closeForm=scheduleCloseForms[item.id]||{};
   await api.post(`/production/machine-schedules/${item.id}/transition/`,{
    action,
    ...(action==="complete"?{
     downtime_minutes:Number(closeForm.downtime_minutes||0),
     downtime_reason:closeForm.downtime_reason||"",
     waste_quantity:closeForm.waste_quantity||null,
     waste_unit:closeForm.waste_unit||"",
     waste_reason:closeForm.waste_reason||""
    }:{})
   });
   if(action==="complete")setScheduleCloseForms(v=>{const next={...v};delete next[item.id];return next;});
   await loadMachineData();
  }catch(e){onError(e.message);}
 }
 function updateScheduleCloseForm(scheduleId,field,value){
  setScheduleCloseForms(v=>({...v,[scheduleId]:{...(v[scheduleId]||{}),[field]:value}}));
 }
 async function setMachineStatus(asset,status){
  try{await api.post(`/production/machines/${asset.id}/set-status/`,{status});await loadMachineData();}
  catch(e){onError(e.message);}
 }
 async function stopTimer(entry){
  try{await api.post(`/work-time/${entry.id}/stop/`,{});await load();}
  catch(e){onError(e.message);}
 }
 const activeTimer=timers.find(t=>!t.ended_at);
 return <div className="operations-workspace">
  <div className="toolbar"><div className="search-wrap"><span>⌕</span><input placeholder="Search job cards" value={search} onChange={e=>setSearch(e.target.value)}/></div>{(user.is_founder||(user.permissions||[]).includes("finance.cashbook.view"))&&<><button className="secondary" onClick={()=>exportJobCosts("xlsx")}>Export costing XLSX</button><button className="secondary" onClick={()=>exportJobCosts("pdf")}>Export costing PDF</button></>}{(user.is_founder||(user.permissions||[]).includes("production.jobcard.create"))&&<button className="primary" onClick={()=>setShowCreate(v=>!v)}>＋ Create job card</button>}<button className="secondary" onClick={load}>↻ Refresh</button></div>
  {(user.is_founder||(user.permissions||[]).includes("finance.cashbook.view"))&&<div className="panel create-form">
   <div className="panel-head"><div><h3>Job pricing calculator</h3><p className="muted">Calculate fixed-profit, markup, target-margin or manually entered wholesale/retail/bulk prices. This calculator does not save quotations or assume tax.</p></div></div>
   <form className="form-grid" onSubmit={calculatePricing}>
    <label>Division<select required value={pricingForm.division} onChange={e=>setPricingForm(v=>({...v,division:e.target.value}))}><option value="">Select division</option>{(options.divisions||[]).map(d=><option key={d.id} value={d.id}>{d.name}</option>)}</select></label>
    <label>Total job cost (INR)<input required type="number" min="0" step="0.01" value={pricingForm.total_cost} onChange={e=>setPricingForm(v=>({...v,total_cost:e.target.value}))}/></label>
    <label>Quantity<input required type="number" min="0.0001" step="0.0001" value={pricingForm.quantity} onChange={e=>setPricingForm(v=>({...v,quantity:e.target.value}))}/></label>
    <label>Pricing mode<select value={pricingForm.pricing_mode} onChange={e=>setPricingForm(v=>({...v,pricing_mode:e.target.value}))}><option value="fixed_profit">Fixed profit</option><option value="percentage_markup">Percentage markup</option><option value="target_margin">Target margin</option><option value="manual">Manual price</option><option value="wholesale">Wholesale</option><option value="retail">Retail</option><option value="bulk">Bulk</option></select></label>
    {pricingForm.pricing_mode==="fixed_profit"&&<label>Fixed profit per unit (INR)<input required type="number" min="0" step="0.01" value={pricingForm.fixed_profit_per_unit} onChange={e=>setPricingForm(v=>({...v,fixed_profit_per_unit:e.target.value}))}/></label>}
    {pricingForm.pricing_mode==="percentage_markup"&&<label>Markup (%)<input required type="number" min="0" step="0.01" value={pricingForm.markup_percentage} onChange={e=>setPricingForm(v=>({...v,markup_percentage:e.target.value}))}/></label>}
    {pricingForm.pricing_mode==="target_margin"&&<label>Target margin (%)<input required type="number" min="0" max="99.99" step="0.01" value={pricingForm.target_margin_percentage} onChange={e=>setPricingForm(v=>({...v,target_margin_percentage:e.target.value}))}/></label>}
    {["manual","wholesale","retail","bulk"].includes(pricingForm.pricing_mode)&&<label>Entered unit price (INR)<input required type="number" min="0" step="0.01" value={pricingForm.entered_unit_price} onChange={e=>setPricingForm(v=>({...v,entered_unit_price:e.target.value}))}/></label>}
    <label>Discount (%)<input type="number" min="0" max="100" step="0.01" value={pricingForm.discount_percentage} onChange={e=>setPricingForm(v=>({...v,discount_percentage:e.target.value}))}/></label>
    <button className="primary">Calculate price</button>
   </form>
   {pricingResult&&<div className="panel"><div className="metric-grid"><div><small>Unit cost</small><strong>₹{Number(pricingResult.unit_cost).toLocaleString("en-IN",{maximumFractionDigits:2})}</strong></div><div><small>Final unit price</small><strong>₹{Number(pricingResult.final_unit_price).toLocaleString("en-IN",{maximumFractionDigits:2})}</strong></div><div><small>Total revenue</small><strong>₹{Number(pricingResult.total_revenue).toLocaleString("en-IN",{maximumFractionDigits:2})}</strong></div><div><small>Expected profit</small><strong>₹{Number(pricingResult.expected_profit).toLocaleString("en-IN",{maximumFractionDigits:2})}</strong></div></div><p className="muted">Margin: {pricingResult.margin_percentage??"—"}% · Markup: {pricingResult.markup_percentage??"—"}%. {pricingResult.note}</p></div>}
  </div>}
  {canConfigureLabour&&<div className="panel create-form">
   <div className="panel-head"><div><h3>Reusable costing templates</h3><p className="muted">Templates store cost categories and planning dimensions only. No material prices, labour rates or assumed amounts are stored.</p></div></div>
   <form className="form-grid" onSubmit={saveCostingTemplate}>
    <label>Division<select required value={templateForm.division} onChange={e=>setTemplateForm(v=>({...v,division:e.target.value}))}><option value="">Select division</option>{(options.divisions||[]).map(d=><option key={d.id} value={d.id}>{d.name}</option>)}</select></label>
    <label>Template name<input required value={templateForm.name} onChange={e=>setTemplateForm(v=>({...v,name:e.target.value}))}/></label>
    <label>Product type<input value={templateForm.product_type} onChange={e=>setTemplateForm(v=>({...v,product_type:e.target.value}))}/></label>
    <label>Description<input value={templateForm.description} onChange={e=>setTemplateForm(v=>({...v,description:e.target.value}))}/></label>
    <label className="wide">Template lines (JSON; no amount/rate)<textarea required rows="5" value={templateForm.template_lines} onChange={e=>setTemplateForm(v=>({...v,template_lines:e.target.value}))}/></label>
    <button className="primary" disabled={saving}>{saving?"Saving…":"Save costing template"}</button>
   </form>
   <div className="table-scroll"><table><thead><tr><th>Division</th><th>Template</th><th>Product type</th><th>Lines</th><th>Status</th><th>Action</th></tr></thead><tbody>{costingTemplates.map(t=><tr key={t.id}><td>{t.division_name}</td><td>{t.name}</td><td>{t.product_type||"—"}</td><td>{t.template_lines.length}</td><td>{t.is_active?"Active":"Inactive"}</td><td>{t.is_active&&<button className="secondary" onClick={()=>deactivateTemplate(t)}>Deactivate</button>}</td></tr>)}</tbody></table></div>
   <label>Apply template to selected job card<select value={selectedTemplate} disabled={!selected} onChange={e=>{const id=e.target.value;setSelectedTemplate(id);const template=costingTemplates.find(row=>row.id===id);setTemplateAmounts(template?template.template_lines.map(()=> ""):[]);}}><option value="">Select template</option>{costingTemplates.filter(t=>t.is_active&&selected&&String(t.division)===String(selected.division)).map(t=><option key={t.id} value={t.id}>{t.division_name} — {t.name}</option>)}</select></label>
   {!selected&&<p className="muted">Open a job card first to apply a costing template.</p>}
   {costingTemplates.find(t=>t.id===selectedTemplate)?.template_lines.map((line,index)=><div className="form-grid" key={index}><label>{line.description} · {line.cost_type.replaceAll("_"," ")} — verified amount (INR)<input type="number" min="0.0001" step="0.0001" required value={templateAmounts[index]||""} onChange={e=>setTemplateAmounts(values=>values.map((value,i)=>i===index?e.target.value:value))}/></label></div>)}
   {selectedTemplate&&<button type="button" className="primary" disabled={saving||!selected} onClick={applyCostingTemplate}>{saving?"Applying…":"Apply template to job estimate"}</button>}
  </div>}
  {canConfigureLabour&&<div className="panel create-form">
   <div className="panel-head"><div><h3>Labour rate configuration</h3><p className="muted">Founder-managed effective-dated hourly cost rates. Employee-specific rates override the division default.</p></div><button type="button" className="secondary" disabled={!labourRateForm.division} onClick={seedSuppliedLabourRates}>Load supplied salary rates</button></div>
   <form className="form-grid" onSubmit={saveLabourRate}>
    <label>Division<select required value={labourRateForm.division} onChange={e=>setLabourRateForm(v=>({...v,division:e.target.value,staff:""}))}><option value="">Select division</option>{(options.divisions||[]).map(d=><option key={d.id} value={d.id}>{d.name}</option>)}</select></label>
    <label>Employee (optional)<select value={labourRateForm.staff} onChange={e=>setLabourRateForm(v=>({...v,staff:e.target.value}))}><option value="">Division default</option>{staff(labourRateForm.division).map(s=><option key={s.id} value={s.id}>{s.name}</option>)}</select></label>
    <label>Hourly rate (INR)<input required type="number" min="0" step="0.0001" value={labourRateForm.hourly_rate} onChange={e=>setLabourRateForm(v=>({...v,hourly_rate:e.target.value}))}/></label>
    <label>Effective from<input required type="date" value={labourRateForm.effective_from} onChange={e=>setLabourRateForm(v=>({...v,effective_from:e.target.value}))}/></label>
    <label>Monthly productive hours (SRS default: 214.5)<input type="number" min="0.01" step="0.01" value={labourRateForm.productive_hours_month} onChange={e=>setLabourRateForm(v=>({...v,productive_hours_month:e.target.value}))}/></label>
    <label>Notes<input value={labourRateForm.notes} onChange={e=>setLabourRateForm(v=>({...v,notes:e.target.value}))}/></label>
    <button className="primary">Add labour rate</button>
   </form>
   <div className="table-scroll"><table><thead><tr><th>Division</th><th>Employee</th><th>Hourly rate</th><th>Effective from</th></tr></thead><tbody>{labourRates.map(r=><tr key={r.id}><td>{r.division_name}</td><td>{r.staff_name||"Division default"}</td><td>₹{r.hourly_rate}</td><td>{r.effective_from}</td></tr>)}</tbody></table></div>
  </div>}
  {canRecordMachine&&<div className="panel create-form">
   <div className="panel-head"><div><h3>Machine scheduling & status</h3><p className="muted">Assign approved production files to registered machines, prevent overlapping bookings, and record downtime and waste.</p></div></div>
   {user.is_founder&&<form className="form-grid" onSubmit={registerMachine}>
    <label>Division<select required value={assetForm.division} onChange={e=>setAssetForm(v=>({...v,division:e.target.value}))}><option value="">Select division</option>{(options.divisions||[]).map(d=><option key={d.id} value={d.id}>{d.name}</option>)}</select></label>
    <label>Machine code<input required value={assetForm.asset_code} onChange={e=>setAssetForm(v=>({...v,asset_code:e.target.value}))}/></label>
    <label>Machine name<input required value={assetForm.name} onChange={e=>setAssetForm(v=>({...v,name:e.target.value}))}/></label>
    <label>Type<select value={assetForm.machine_type} onChange={e=>setAssetForm(v=>({...v,machine_type:e.target.value}))}><option value="cnc">CNC</option><option value="laser">Laser</option><option value="other">Other</option></select></label>
    <label>Location<input value={assetForm.location} onChange={e=>setAssetForm(v=>({...v,location:e.target.value}))}/></label>
    <button className="secondary">Register machine</button>
   </form>}
   <div className="table-scroll"><table><thead><tr><th>Machine</th><th>Division</th><th>Type</th><th>Status</th>{user.is_founder&&<th>Availability</th>}</tr></thead><tbody>
    {machineAssets.map(asset=><tr key={asset.id}><td><strong>{asset.asset_code}</strong><small className="muted block">{asset.name}</small></td><td>{asset.division_name}</td><td>{asset.machine_type}</td><td>{asset.status.replaceAll("_"," ")}</td>{user.is_founder&&<td><select value={asset.status} onChange={e=>setMachineStatus(asset,e.target.value)}><option value="active">Active</option><option value="maintenance">Under maintenance</option><option value="out_of_service">Out of service</option></select></td>}</tr>)}
   </tbody></table>{!machineAssets.length&&<div className="empty">No registered machines.</div>}</div>
   <h4>Schedule a machine job</h4>
   <form className="form-grid" onSubmit={createMachineSchedule}>
    <label>Machine<select required value={scheduleForm.machine} onChange={e=>setScheduleForm(v=>({...v,machine:e.target.value}))}><option value="">Select machine</option>{machineAssets.filter(a=>a.status==="active"&&a.is_active).map(a=><option key={a.id} value={a.id}>{a.asset_code} — {a.name}</option>)}</select></label>
    <label>Job card<select required value={scheduleForm.job_card} onChange={e=>{const job=jobs.find(j=>j.id===e.target.value);const stage=(job?.stages||[]).find(s=>s.stage_code==="wood-cnc-cutting")||(job?.stages||[]).find(s=>s.stage_code==="acrylic-laser-cutting");setScheduleForm(v=>({...v,job_card:e.target.value,production_stage:stage?.id||"",cutting_file:job?.approved_design_files?.[0]?.id||"",assigned_to:""}));}}><option value="">Select job</option>{jobs.map(j=><option key={j.id} value={j.id}>{j.job_number}</option>)}</select></label>
    <label>Production stage<select required value={scheduleForm.production_stage} onChange={e=>setScheduleForm(v=>({...v,production_stage:e.target.value}))}><option value="">Select stage</option>{(jobs.find(j=>j.id===scheduleForm.job_card)?.stages||[]).filter(s=>["acrylic-laser-cutting","wood-cnc-cutting"].includes(s.stage_code)).map(s=><option key={s.id} value={s.id}>{s.stage_name}</option>)}</select></label>
    <label>Approved cutting file<select required value={scheduleForm.cutting_file} onChange={e=>setScheduleForm(v=>({...v,cutting_file:e.target.value}))}><option value="">Select approved file</option>{(jobs.find(j=>j.id===scheduleForm.job_card)?.approved_design_files||[]).map(file=><option key={file.id} value={file.id}>{file.original_name}</option>)}</select></label>
    <label>Operator<select required value={scheduleForm.assigned_to} onChange={e=>setScheduleForm(v=>({...v,assigned_to:e.target.value}))}><option value="">Select operator</option>{staff(jobs.find(j=>j.id===scheduleForm.job_card)?.division).map(person=><option key={person.id} value={person.id}>{person.name}</option>)}</select></label>
    <label>Scheduled start<input type="datetime-local" required value={scheduleForm.scheduled_start} onChange={e=>setScheduleForm(v=>({...v,scheduled_start:e.target.value}))}/></label>
    <label>Scheduled end<input type="datetime-local" required value={scheduleForm.scheduled_end} onChange={e=>setScheduleForm(v=>({...v,scheduled_end:e.target.value}))}/></label>
    <label>Notes<input value={scheduleForm.notes} onChange={e=>setScheduleForm(v=>({...v,notes:e.target.value}))}/></label>
    <button className="primary" disabled={!machineAssets.length}>Create machine schedule</button>
   </form>
   <div className="table-scroll"><table><thead><tr><th>Machine / Job</th><th>Schedule</th><th>Operator</th><th>Status</th><th>Downtime</th><th>Waste</th><th>Actions</th></tr></thead><tbody>
    {machineSchedules.map(item=><tr key={item.id}><td><strong>{item.machine_code} — {item.job_number}</strong><small className="muted block">{item.stage_name} · {item.cutting_file_name}</small></td><td>{when(item.scheduled_start)} – {when(item.scheduled_end)}</td><td>{item.operator_name}</td><td>{item.status.replaceAll("_"," ")}</td><td>{item.downtime_minutes} min</td><td>{item.waste_quantity??"—"} {item.waste_unit}</td><td>{item.status==="scheduled"&&<><button type="button" className="secondary" onClick={()=>transitionMachineSchedule(item,"start")}>Start</button><button type="button" className="text-button" onClick={()=>transitionMachineSchedule(item,"cancel")}>Cancel</button></>}{item.status==="in_progress"&&<button type="button" className="secondary" onClick={()=>transitionMachineSchedule(item,"hold")}>Hold</button>}{item.status==="on_hold"&&<button type="button" className="secondary" onClick={()=>transitionMachineSchedule(item,"resume")}>Resume</button>}{["in_progress","on_hold"].includes(item.status)&&<div className="form-grid"><label>Downtime minutes<input aria-label={`Downtime minutes for ${item.job_number}`} type="number" min="0" value={scheduleCloseForms[item.id]?.downtime_minutes??"0"} onChange={e=>updateScheduleCloseForm(item.id,"downtime_minutes",e.target.value)}/></label><label>Downtime reason<input aria-label={`Downtime reason for ${item.job_number}`} value={scheduleCloseForms[item.id]?.downtime_reason??""} onChange={e=>updateScheduleCloseForm(item.id,"downtime_reason",e.target.value)}/></label><label>Waste quantity<input aria-label={`Waste quantity for ${item.job_number}`} type="number" min="0" step="0.001" value={scheduleCloseForms[item.id]?.waste_quantity??""} onChange={e=>updateScheduleCloseForm(item.id,"waste_quantity",e.target.value)}/></label><label>Waste unit<input aria-label={`Waste unit for ${item.job_number}`} value={scheduleCloseForms[item.id]?.waste_unit??""} onChange={e=>updateScheduleCloseForm(item.id,"waste_unit",e.target.value)}/></label><label>Waste reason<input aria-label={`Waste reason for ${item.job_number}`} value={scheduleCloseForms[item.id]?.waste_reason??""} onChange={e=>updateScheduleCloseForm(item.id,"waste_reason",e.target.value)}/></label><button type="button" className="primary" onClick={()=>transitionMachineSchedule(item,"complete")}>Complete this job</button></div>}</td></tr>)}</tbody></table>{!machineOperations.length&&<div className="empty">No machine operations recorded.</div>}</div>
   <div className="muted">Configured rates: {machineRates.length ? machineRates.map(r=>`${r.rate_code}: ₹${r.rate}/${r.unit}`).join(" · ") : "No rates configured yet."}</div>
  </div>}
  {showCreate&&<form className="panel create-form" onSubmit={createJob}><div className="panel-head"><div><h3>Create production job card</h3><p className="muted">Only a locked, approved design revision can be used. Eight standard production stages are generated by the backend.</p></div></div>
   <div className="form-grid">
    <label>Job number<input required value={jobForm.job_number} onChange={e=>setJobForm({...jobForm,job_number:e.target.value})}/></label>
    <label>Sales order<select required value={jobForm.sales_order} onChange={e=>{const o=orders.find(x=>x.id===e.target.value);setJobForm({...jobForm,sales_order:e.target.value,division:o?.division||"",approved_design_revision:""});}}><option value="">Select order</option>{orders.map(o=><option key={o.id} value={o.id}>{o.order_number}</option>)}</select></label>
    <label>Approved design revision<select required value={jobForm.approved_design_revision} onChange={e=>setJobForm({...jobForm,approved_design_revision:e.target.value})}><option value="">Select approved revision</option>{approvedRevisions.filter(r=>{const d=designRecords.find(x=>x.id===r.design_record);return d&&String(d.sales_order)===String(jobForm.sales_order);}).map(r=><option key={r.id} value={r.id}>Revision {r.revision_number} · {r.id.slice(0,8)}</option>)}</select></label>
    <label>Division<select required value={jobForm.division} onChange={e=>setJobForm({...jobForm,division:e.target.value})}><option value="">Select division</option>{(options.divisions||[]).map(d=><option key={d.id} value={d.id}>{d.name}</option>)}</select></label>
    <label>Department<select required value={jobForm.department} onChange={e=>setJobForm({...jobForm,department:e.target.value})}><option value="">Select department</option>{(options.departments||[]).filter(d=>d.division_id===jobForm.division).map(d=><option key={d.id} value={d.id}>{d.name}</option>)}</select></label>
    <label>Planned start<input type="date" value={jobForm.planned_start} onChange={e=>setJobForm({...jobForm,planned_start:e.target.value})}/></label>
    <label>Planned completion<input type="date" value={jobForm.planned_completion} onChange={e=>setJobForm({...jobForm,planned_completion:e.target.value})}/></label>
   </div><label>Requirements<textarea value={jobForm.requirements} onChange={e=>setJobForm({...jobForm,requirements:e.target.value})}/></label><label>Notes<textarea value={jobForm.notes} onChange={e=>setJobForm({...jobForm,notes:e.target.value})}/></label>
   <div className="form-actions"><button type="button" className="secondary" onClick={()=>setShowCreate(false)}>Cancel</button><button className="primary" disabled={saving}>{saving?"Saving…":"Create job card"}</button></div>
  </form>}
  <div className="panel table-panel"><div className="panel-head"><div><h3>Production job cards</h3><p className="muted">{visible.length} records in your permitted scope</p></div><span className="refresh-label">{loading?"Loading…":"Live API data"}</span></div>
   {loading?<div className="empty">Loading job cards…</div>:visible.length===0?<div className="empty"><strong>No production job cards</strong><p>Approved design revisions become available for production handover.</p></div>:
   <div className="table-scroll"><table><thead><tr><th>Job</th><th>Order</th><th>Department</th><th>Stages</th><th>Completed</th><th>Planned completion</th><th>Actual completion</th><th>Action</th></tr></thead><tbody>{visible.map(j=><tr key={j.id}><td><strong>{j.job_number}</strong><small className="muted block">{j.status}</small></td><td>{orders.find(o=>o.id===j.sales_order)?.order_number||j.sales_order}</td><td>{j.department_name||j.department}</td><td>{(j.stages||[]).length}</td><td>{(j.stages||[]).filter(s=>s.status==="completed").length}/{(j.stages||[]).length}</td><td>{j.planned_completion||"—"}</td><td>{when(j.actual_completion)}</td><td><button className="secondary" onClick={()=>openJob(j)}>Manage production</button></td></tr>)}</tbody></table></div>}
  </div>
  {selected&&<div className="panel create-form"><div className="panel-head"><div><h3>{selected.job_number} — Production workflow</h3><p className="muted">Assign each stage and report controlled progress.</p></div><button className="icon-button" onClick={()=>setSelected(null)}>×</button></div>
   <div className="stage-list">{(selected.stages||[]).map(s=><div className="revision-row" key={s.id}><div className="stage-summary"><strong>{s.sequence_number}. {s.stage_name}</strong><span className={"status status-"+s.status}>{label(s.status)}</span><small className="muted block">Assigned: {s.assigned_to_name||"Unassigned"} · Due: {when(s.expected_completion)}</small><small className="muted block">Started: {when(s.actual_start)} · Completed: {when(s.actual_completion)}</small>{s.remarks&&<small className="muted block">Remarks: {s.remarks}</small>}{(s.updates||[]).map(u=><small className="muted block" key={u.id}>{when(u.recorded_at)} · {u.staff_name}: {u.note||label(u.status)} {u.evidence_file&&<button className="text-button" onClick={()=>downloadPrivateFile(u.evidence_file)}>Download evidence</button>}</small>)}</div>
    <div className="stage-controls">{canAssignStages&&<><select value={stageForm.assigned_to} onChange={e=>setStageForm({...stageForm,assigned_to:e.target.value})}><option value="">Select assignee</option>{staff(selected.division).map(x=><option key={x.id} value={x.id}>{x.name}</option>)}</select><input type="datetime-local" value={stageForm.expected_completion} onChange={e=>setStageForm({...stageForm,expected_completion:e.target.value})}/><input placeholder="Assignment remarks" value={stageForm.remarks} onChange={e=>setStageForm({...stageForm,remarks:e.target.value})}/><button className="secondary" disabled={!stageForm.assigned_to} onClick={()=>assign(s)}>Assign</button></>}
    {canReportStage(s)&&<><select value={progress.status} onChange={e=>setProgress({...progress,status:e.target.value})}><option value="in_progress">In progress</option><option value="on_hold">On hold</option><option value="completed">Completed</option><option value="rework_required">Rework required</option></select><input placeholder="Progress note" value={progress.note} onChange={e=>setProgress({...progress,note:e.target.value})}/><input type="file" aria-label="Attach production evidence" onChange={e=>setProgressFile(e.target.files?.[0]||null)}/><button className="secondary" onClick={()=>updateStage(s)}>Report progress</button></>}</div>
   </div>)}</div>
   <div className="panel-head"><div><h3>Materials used</h3><p className="muted">Capture material plan, actual sheet usage, measured area and nesting notes. Stock issues, reusable offcuts and wastage remain traceable in the inventory ledger.</p></div></div>
   <div className="table-scroll"><table><thead><tr><th>Material / brand</th><th>Thickness / variant</th><th>Stock issue</th><th>Issued qty</th><th>Wastage</th><th>Reusable offcut</th><th>Unallocated</th><th>Reconciliation</th><th>Actual cost</th><th>Wastage cost</th><th>Offcut credit</th><th>Unallocated value</th><th>Planned qty / area</th><th>Actual qty</th><th>Sheets</th><th>Actual area (sq ft)</th><th>Layout</th><th>Notes</th><th></th></tr></thead><tbody>{materials.map(m=><tr key={m.id}><td>{m.material_name}<small className="muted block">{m.brand||"Brand not set"}</small></td><td>{m.specification||"—"} · {m.colour_or_variant||"—"}</td><td>{m.source_issue?String(m.source_issue).slice(0,8):"Not linked"}</td><td>{m.issued_quantity??"—"}</td><td>{m.recorded_wastage_quantity??"—"}</td><td>{m.reusable_offcut_quantity??"—"}</td><td>{m.unallocated_issue_quantity??"—"}</td><td>{m.issue_reconciliation_status==="balanced"?"Balanced":m.issue_reconciliation_status==="remaining"?"Remaining":m.issue_reconciliation_status==="awaiting_actual"?"Awaiting actual":m.issue_reconciliation_status==="not_linked"?"Not linked":m.issue_reconciliation_status||"—"}</td><td>{m.actual_consumption_cost!=null?`₹${m.actual_consumption_cost}`:"—"}</td><td>{m.recorded_wastage_cost!=null?`₹${m.recorded_wastage_cost}`:"—"}</td><td>{m.reusable_offcut_credit!=null?`₹${m.reusable_offcut_credit}`:"—"}</td><td>{m.unallocated_issue_value!=null?`₹${m.unallocated_issue_value}`:"—"}</td><td>{m.planned_quantity} {m.unit}<small className="muted block">{m.estimated_area_sq_ft?m.estimated_area_sq_ft+" sq ft planned":"Area not entered"}</small></td><td>{m.actual_quantity??"—"}</td><td>{m.sheets_used??"—"}</td><td>{m.actual_area_sq_ft??"—"}</td><td>{m.layout_notes||"—"}</td><td>{m.notes}</td><td>{(canManageProduction||canWorkOnJob(selected))&&<button className="secondary" onClick={()=>updateUsage(m)}>Update usage</button>}</td></tr>)}</tbody></table></div>
   {(user.is_founder||(user.permissions||[]).includes("production.stage.manage"))&&<form className="form-grid" onSubmit={addMaterial}><label>Material<input required value={materialForm.material_name} onChange={e=>setMaterialForm({...materialForm,material_name:e.target.value})}/></label><label>Brand<input value={materialForm.brand} onChange={e=>setMaterialForm({...materialForm,brand:e.target.value})}/></label><label>Thickness / specification<input value={materialForm.specification} onChange={e=>setMaterialForm({...materialForm,specification:e.target.value})}/></label><label>Colour / variant<input value={materialForm.colour_or_variant} onChange={e=>setMaterialForm({...materialForm,colour_or_variant:e.target.value})}/></label><label>Inventory material (optional)<select value={materialForm.inventory_material} onChange={e=>{const m=inventoryMaterials.find(x=>x.id===e.target.value);setMaterialForm(v=>({...v,inventory_material:e.target.value,source_issue:"",material_name:m?.name||v.material_name,brand:m?.brand||v.brand,specification:m?.thickness_specification||v.specification,colour_or_variant:m?.variant_colour||v.colour_or_variant,unit:m?.unit||v.unit}));}}><option value="">Not linked to inventory master</option>{inventoryMaterials.map(m=><option key={m.id} value={m.id}>{m.material_code} · {m.name} · {m.brand||"No brand"} · {m.thickness_specification||"No spec"}</option>)}</select></label><label>Exact job issue (optional)<select value={materialForm.source_issue} onChange={e=>setMaterialForm({...materialForm,source_issue:e.target.value})} disabled={!materialForm.inventory_material}><option value="">Not issued yet</option>{jobIssues.filter(x=>String(x.material)===String(materialForm.inventory_material)).map(x=><option key={x.id} value={x.id}>{x.movement_date} · {x.material_code} · {x.quantity} {x.direction} · {x.id.slice(0,8)}</option>)}</select></label><label>Unit<input required value={materialForm.unit} onChange={e=>setMaterialForm({...materialForm,unit:e.target.value})}/></label><label>Planned quantity<input required type="number" min="0.001" step="0.001" value={materialForm.planned_quantity} onChange={e=>setMaterialForm({...materialForm,planned_quantity:e.target.value})}/></label><label>Estimated area (sq ft)<input type="number" min="0" step="0.0001" value={materialForm.estimated_area_sq_ft} onChange={e=>setMaterialForm({...materialForm,estimated_area_sq_ft:e.target.value})}/></label><label>Layout / nesting notes<input value={materialForm.layout_notes} onChange={e=>setMaterialForm({...materialForm,layout_notes:e.target.value})}/></label><label>Notes<input value={materialForm.notes} onChange={e=>setMaterialForm({...materialForm,notes:e.target.value})}/></label><button className="primary">Add material line</button></form>}
   <div className="panel-head"><div><h3>Job costing</h3><p className="muted">Compare the latest estimate revision with actual material, machine, labour, consumables and explicit overhead allocations. Overhead is entered as a configured amount; no fixed percentage is assumed.</p></div><button type="button" className="secondary" onClick={loadCosting}>↻ Refresh costs</button></div>
   {costing&&<>
    <div className="grid-cards">
     <div className="panel metric-card"><span>Estimated cost · Rev {costing.estimate_revision||"—"}</span><strong>{costing.estimated_cost!==null?`₹${Number(costing.estimated_cost).toLocaleString("en-IN",{minimumFractionDigits:2})}`:"Not entered"}</strong><small>Latest estimate revision</small></div>
     <div className="panel metric-card"><span>Actual cost</span><strong>{costing.actual_cost!==null?`₹${Number(costing.actual_cost).toLocaleString("en-IN",{minimumFractionDigits:2})}`:"Incomplete"}</strong><small>{costing.cost_status==="complete"?"All captured cost rates available":"Some rates or timers are unresolved"}</small></div>
     <div className="panel metric-card"><span>Variance · Actual − Estimate</span><strong>{costing.cost_variance!==null?`₹${Number(costing.cost_variance).toLocaleString("en-IN",{minimumFractionDigits:2})}`:"Not available"}</strong><small>{costing.cost_variance_status==="available"?(Number(costing.cost_variance)>0?"Over estimate":Number(costing.cost_variance)<0?"Under estimate":"On estimate"):costing.cost_variance_status==="estimate_missing"?"Estimate not entered":"Actual cost incomplete"}</small></div>
    </div>
    {costing.over_estimate&&<div className="notice warning" role="alert"><strong>Over estimate:</strong> Actual job cost is higher than the latest estimate by ₹{Number(costing.cost_variance).toLocaleString("en-IN",{minimumFractionDigits:2})}.</div>}
    <div className="table-scroll"><table><thead><tr><th>Cost category</th><th>Estimated</th><th>Actual</th><th>Variance</th></tr></thead><tbody>
     {["material","wastage","labour","laser_cutting","laser_engraving","cnc","machine","consumables","finishing","overhead","packing","delivery","installation","other"].map(k=><tr key={k}><td>{k.replaceAll("_"," ").replace(/\\b\\w/g,ch=>ch.toUpperCase())}</td><td>{costing.estimated_cost_by_type?.[k]!==undefined?`₹${costing.estimated_cost_by_type[k]}`:"—"}</td><td>{costing.actual_cost_by_type?.[k]!==undefined?`₹${costing.actual_cost_by_type[k]}`:"—"}</td><td>{costing.cost_variance_by_type?.[k]!==undefined?`₹${costing.cost_variance_by_type[k]}`:"—"}</td></tr>)}
    </tbody></table></div>
    <div className="panel-head"><div><h3>Physical usage — Estimate vs actual</h3><p className="muted">Quantities and rates are compared from the planned estimate and recorded stock, machine and work-time entries.</p></div></div>
    <div className="table-scroll"><table><thead><tr><th>Dimension</th><th>Planned</th><th>Actual</th><th>Planned rate</th><th>Actual rate</th></tr></thead><tbody>
     {[
      ["Material quantity","material","planned_quantity","actual_quantity","planned_unit"],
      ["Material area (sq ft)","material","planned_area_sq_ft","actual_area_sq_ft",""],
      ["Laser cutting (minutes)","laser_cutting","planned_minutes","actual_minutes",""],
      ["Laser engraving (minutes)","laser_engraving","planned_minutes","actual_minutes",""],
      ["CNC area (sq ft)","cnc","planned_area_sq_ft","actual_area_sq_ft",""],
      ["Labour (hours)","labour","planned_hours","actual_hours",""],
      ["Unusable wastage quantity","wastage","planned_quantity","actual_unusable_waste_quantity",""],
      ["Reusable offcut quantity","wastage","","actual_reusable_offcut_quantity",""]
     ].map(([label,category,planned,actual,unit])=>{const d=costing.dimension_comparison?.[category]||{};const p=d[planned];const a=d[actual];return <tr key={label}><td>{label}</td><td>{!planned||p==null?"—":String(p)+(unit&&d[unit]?" "+d[unit]:"")}</td><td>{a==null?"—":String(a)+(unit&&d[unit]?" "+d[unit]:"")}</td><td>{d.planned_rate==null?"—":"₹"+d.planned_rate}</td><td>{d.actual_rate==null?"—":"₹"+d.actual_rate}</td></tr>;})}
    </tbody></table></div>
    <div className="revision-row"><span>Material: ₹{costing.material.cost} · {costing.material.movement_count} movements · Missing rates: {costing.material.missing_rate_count}</span><span>Wastage: ₹{costing.wastage?.cost??"0.0000"} · {costing.wastage?.movement_count??0} movements</span></div>
    <div className="revision-row"><span>Machine: ₹{costing.machine.cost} · {costing.machine.operation_count} operations</span><span>Reusable offcuts are tracked through material movements and are not counted as a second wastage charge.</span></div>
    <div className="revision-row"><span>Labour: {costing.labour.cost===null?"Incomplete":`₹${costing.labour.cost}`} · {costing.labour.hours} hours</span><span>Open timers: {costing.labour.open_timers} · Missing rates: {costing.labour.missing_rate_count}</span></div>
    {costing.closure?.closed?<p className="muted">Cost review closed by {costing.closure.closed_by} · {when(costing.closure.closed_at)}{costing.closure.notes?` · ${costing.closure.notes}`:""}</p>:<div className="form-actions"><span className="muted">After verifying all actual costs, close the costing review to finalize this job.</span><button type="button" className="primary" onClick={closeJobCosts} disabled={saving||costing.material.missing_rate_count>0||costing.labour.missing_rate_count>0||costing.labour.open_timers>0}>Confirm actual costs reviewed</button></div>}
    {costing.incomplete_reasons?.map(reason=><p className="muted" key={reason}>{reason}</p>)}
   </>}
   {(user.is_founder||(user.permissions||[]).includes("finance.expense.record"))&&<form className="form-grid" onSubmit={recordJobCost}>
    <label>Record type<select value={costForm.record_type} onChange={e=>setCostForm(v=>({...v,record_type:e.target.value,cost_type:e.target.value==="estimate"?"material":"finishing",revision:costing?.estimate_revision||1}))}><option value="estimate">Estimated cost</option><option value="actual">Additional actual cost</option></select></label>
    {costForm.record_type==="estimate"&&<label>Estimate revision<input type="number" min="1" value={costForm.revision} onChange={e=>setCostForm(v=>({...v,revision:e.target.value}))}/></label>}
    <label>Category<select required value={costForm.cost_type} onChange={e=>setCostForm(v=>({...v,cost_type:e.target.value,planned_quantity:"",planned_unit:"",planned_minutes:"",planned_area_sq_ft:"",planned_hours:"",planned_rate:"",planned_staff:"",planned_layout_notes:""}))}>{(costForm.record_type==="estimate"?["material","wastage","labour","laser_cutting","laser_engraving","cnc","machine","consumables","finishing","overhead","packing","delivery","installation","other"]:["consumables","finishing","overhead","packing","delivery","installation","other"]).map(k=><option key={k} value={k}>{k.replaceAll("_"," ").replace(/\\b\\w/g,ch=>ch.toUpperCase())}</option>)}</select></label>
    <label>Description<input required maxLength="240" value={costForm.description} onChange={e=>setCostForm(v=>({...v,description:e.target.value}))}/></label>
    <label>Amount (INR)<input required type="number" min="0.01" step="0.0001" value={costForm.amount} onChange={e=>setCostForm(v=>({...v,amount:e.target.value}))}/></label>
    {costForm.record_type==="estimate"&&<>
     {costForm.cost_type==="wastage"&&<><label>Planned quantity<input type="number" min="0" step="0.0001" value={costForm.planned_quantity} onChange={e=>setCostForm(v=>({...v,planned_quantity:e.target.value}))}/></label><label>Unit<input value={costForm.planned_unit} onChange={e=>setCostForm(v=>({...v,planned_unit:e.target.value}))}/></label></>}
     {["laser_cutting","laser_engraving"].includes(costForm.cost_type)&&<label>Planned minutes<input type="number" min="0" step="0.001" value={costForm.planned_minutes} onChange={e=>setCostForm(v=>({...v,planned_minutes:e.target.value}))}/></label>}
     {costForm.cost_type==="cnc"&&<label>Planned area (sq ft)<input type="number" min="0" step="0.0001" value={costForm.planned_area_sq_ft} onChange={e=>setCostForm(v=>({...v,planned_area_sq_ft:e.target.value}))}/></label>}
     {costForm.cost_type==="labour"&&<><label>Planned hours<input type="number" min="0" step="0.0001" value={costForm.planned_hours} onChange={e=>setCostForm(v=>({...v,planned_hours:e.target.value}))}/></label><label>Planned employee<select value={costForm.planned_staff||""} onChange={e=>setCostForm(v=>({...v,planned_staff:e.target.value}))}><option value="">Division-wide / unassigned</option>{staff(selected.division).map(person=><option key={person.id} value={person.id}>{person.name}</option>)}</select></label></>}
     {["material","wastage","labour","laser_cutting","laser_engraving","cnc"].includes(costForm.cost_type)&&<label>Planned unit rate<input type="number" min="0" step="0.0001" value={costForm.planned_rate} onChange={e=>setCostForm(v=>({...v,planned_rate:e.target.value}))}/></label>}
     {costForm.cost_type==="wastage"&&<label>Planned layout / allowance notes<input value={costForm.planned_layout_notes} onChange={e=>setCostForm(v=>({...v,planned_layout_notes:e.target.value}))}/></label>}
    </>}
    <label>Source reference<input value={costForm.source_reference} onChange={e=>setCostForm(v=>({...v,source_reference:e.target.value}))}/></label>
    <button className="primary" disabled={saving}>{saving?"Saving…":costForm.record_type==="estimate"?"Add estimate line":"Record actual cost"}</button>
   </form>}
   <div className="panel-head"><div><h3>Estimate history</h3><p className="muted">Prior revisions are retained; variance uses only the latest revision.</p></div></div>
   {(costing?.estimates||[]).map(row=><div className="revision-row" key={row.id}><span>Rev {row.revision} · {row.cost_type} · {row.description}</span><strong>₹{row.amount}</strong></div>)}
   <div className="panel-head"><div><h3>Work timer</h3><p className="muted">Track staff time against this job or stage.</p></div></div>
    {activeTimer&&activeTimer.job_card===selected.id?<div className="revision-row"><div><strong>Timer running</strong><small className="muted block">{activeTimer.work_description||"Work in progress"} · Started {when(activeTimer.started_at)}</small></div><button className="secondary" onClick={()=>stopTimer(activeTimer)}>Stop timer</button></div>:canWorkOnJob(selected)?<div className="form-grid"><label>Stage<select value={timerForm.production_stage} onChange={e=>setTimerForm({...timerForm,production_stage:e.target.value})}><option value="">Whole job</option>{(selected.stages||[]).map(s=><option key={s.id} value={s.id}>{s.stage_name}</option>)}</select></label><label>Work description<input value={timerForm.work_description} onChange={e=>setTimerForm({...timerForm,work_description:e.target.value})}/></label><button className="primary" onClick={startTimer}>Start timer</button></div>:<p className="muted">Timer controls are available to assigned production staff and authorized managers.</p>}
   <div className="panel-head"><div><h3>Work time history</h3></div></div>{timers.filter(t=>t.job_card===selected.id).map(t=><div className="revision-row" key={t.id}><span>{t.staff_name} · {t.work_description||"Work"}</span><span>{when(t.started_at)} — {t.ended_at?when(t.ended_at):"Running"} · {t.duration_seconds??"—"} sec</span></div>)}
  </div>}
 </div>;
}
