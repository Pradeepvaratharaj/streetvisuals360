import time, json, re
from services.area_batch_analysis_service import *
from services.street_batch_analysis_service import load_configured_google_authorization, StreetBatchModel
auth=load_configured_google_authorization(); model=StreetBatchModel.building_from_environment()
done=fail=0; t0=time.time(); n=50
while True:
    try:
        plan=plan_building_failed_refetch(n,auth)
    except AreaBatchError as e:
        m=re.search(r'Only (\d+) eligible',str(e))
        if m and int(m.group(1))>0: n=int(m.group(1)); continue
        print('no more eligible:',e,flush=True); break
    r=schedule_building_failed_refetch(auth,model,'local-cli-pilot',plan['plan_id'],n)
    execute_area_batch(r['run_id'],intelligence_type='building',concurrency=4,continue_on_inference_failure=True)
    pr=area_batch_progress(r['run_id'],intelligence_type='building')
    done+=pr['completed_viewpoints']; fail+=pr['failed_viewpoints']
    print(f"run {r['run_id']} n={n} ok={pr['completed_viewpoints']} fail={pr['failed_viewpoints']} status={pr['status']} cum_ok={done} cum_fail={fail} elapsed={time.time()-t0:.0f}s",flush=True)
    if pr['pending_viewpoints'] or pr['status'] not in ('completed','partial'): print('stopping',pr['status'],flush=True); break
print('FINISHED',done,fail,round(time.time()-t0),flush=True)
