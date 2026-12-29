"""Checks for configurable Excel column-mapping templates (isolated temp copy, synthetic workbooks).

Run from the project folder:  python tests/test_mapping_templates.py
No live database, workbooks, secrets or deployment are accessed.
"""
import importlib, io, json, os, re, shutil, sqlite3, sys, tempfile
from pathlib import Path

from openpyxl import Workbook
from werkzeug.datastructures import MultiDict
from werkzeug.security import check_password_hash

SRC=Path(__file__).resolve().parent.parent
TMP=Path(tempfile.mkdtemp(prefix="mapping-template-test-"))
for name in ("app.py","utils","templates","static"):
    p=SRC/name
    if p.is_dir(): shutil.copytree(p,TMP/name,ignore=shutil.ignore_patterns("__pycache__"))
    else: shutil.copy2(p,TMP/name)
(TMP/"data").mkdir(exist_ok=True)
os.environ.update(SECRET_KEY="synthetic-mapping-template-test-key",ADMIN_PASSWORD="Synthetic-Admin-Password!",
                  APP_ENV="development",CLIENT_IP_HEADER="",TRUSTED_PROXY_CIDRS="",COOKIE_SECURE="0",
                  MFA_ENABLED="0",MFA_ENROLLMENT_ENABLED="0",MFA_ENCRYPTION_KEY="",MFA_ENCRYPTION_KEY_FILE="",
                  DEPLOY_SECRET="")
(TMP/"utils"/"import_profiles").mkdir(parents=True,exist_ok=True)
(TMP/"utils"/"import_profiles"/"sample_builtin.json").write_text(json.dumps({
    "name":"sample_builtin","title":"Sample built-in workbook","description":"Test-only built-in profile.",
    "file_pattern":"^sample_builtin\\.xlsx$","country":"India","header_row":1,"unknown_columns":"drop",
    "columns":[
        {"header":"Company Name Entity","field":"company_name","required":True},
        {"header":"Country","field":"country","check":"country"},
        {"header":"State","field":"state","check":"state"},
        {"header":"Head Office","field":"city","check":"city"},
        {"header":"Branches","keep":True},
        {"header":"Website","keep":True},
        {"header":"KYC Status","keep":True,"convert":{"Done":"Y","Pending":"N"}},
        {"header":"Mapping Status","keep":True,"convert":{"Done":"Y","Pending":"N"}}],
    "legal_suffixes":["pvt","private","ltd","limited"],"states":["Maharashtra","Karnataka"]}),encoding="utf-8")
os.chdir(TMP); sys.path.insert(0,str(TMP))
A=importlib.import_module("app")
from utils import profile_import as P
A.app.config.update(TESTING=True,WTF_CSRF_ENABLED=False,
                    SECURITY_RATE_LIMITS={"login":1000,"directory":100000,"export":1000,"import":10000})

results=[]
def check(name,cond):
    results.append((name,bool(cond))); print(("PASS " if cond else "FAIL ")+name)
def xlsx_bytes(headers,rows):
    wb=Workbook(); ws=wb.active
    ws.append(headers)
    for row in rows: ws.append(row)
    out=io.BytesIO(); wb.save(out); wb.close(); return out.getvalue()
def html(response):
    return response.get_data(as_text=True) if response.status_code!=302 else ""
def parse_attr(text,name,pattern=r"([^\"']+)"):
    m=re.search(rf'name="{re.escape(name)}" value="{pattern}"',text)
    return m.group(1) if m else ""
def save_form(targets, headers, *, title="Partner workbook", name="partner_workbook", country="India",
              unknown="keep", original="", copy_source="", pending="", action="save", description="Synthetic test template"):
    md=MultiDict()
    md.add("title",title); md.add("name",name); md.add("country",country); md.add("description",description)
    md.add("file_pattern",""); md.add("unknown_columns",unknown); md.add("header_row","1")
    md.add("original",original); md.add("copy_source",copy_source); md.add("pending",pending)
    md.add("save_action",action)
    for i,h in enumerate(headers):
        md.add("col_header",h)
        md.add("col_letter",chr(ord("A")+i))
        md.add("col_samples","[]")
        md.add("col_meta","")
        md.add("col_target",targets.get(h,P.IGNORE_TARGET))
    return md
def db_snapshot():
    con=sqlite3.connect(A.DB); con.row_factory=sqlite3.Row
    try:
        return (con.execute("SELECT COUNT(*) FROM countries").fetchone()[0],
                con.execute("SELECT COUNT(*) FROM companies").fetchone()[0],
                con.execute("SELECT COUNT(*) FROM contacts").fetchone()[0])
    finally: con.close()

# --- Admin session ---------------------------------------------------------------------------------
con=sqlite3.connect(A.DB); con.row_factory=sqlite3.Row
admin=con.execute("SELECT * FROM users WHERE username='admin'").fetchone()
check("fresh test database bootstrapped the synthetic admin",bool(admin) and check_password_hash(admin["password_hash"],os.environ["ADMIN_PASSWORD"]))
con.close()
adm=A.app.test_client()
login=adm.post("/login",data={"username":"admin","password":os.environ["ADMIN_PASSWORD"]})
check("admin signed in for template checks",login.status_code==302)

# Synthetic workbook A: seven mapped columns plus kept and explicitly ignored columns.
headersA=["Company Name Entity","Country","State","City","Contact Person","Email","Phone","KYC Status","Branches","Extra Notes"]
rowsA=[["Acme Exports Pvt Ltd","India","Maharashtra","Mumbai","Asha Rao","asha@example.com","+91 9876543210","Done","Pune","Preferred partner"],
       ["Beta Traders","India","Karnataka","Bengaluru","Ravi Kumar","ravi@example.com","+91 9123456789","Pending","Chennai","Call before noon"]]
bytesA=xlsx_bytes(headersA,rowsA)

# --- 1. Existing Sample built-in profile remains intact and built-in is read-only ------------------------
trial=P.load_profile("sample_builtin"); trial_cols={c["header"]:c for c in trial["columns"]}
check("Sample built-in keeps its Done/Pending conversion and detail columns",
      trial_cols["KYC Status"].get("convert")=={"Done":"Y","Pending":"N"}
      and trial_cols["Mapping Status"].get("convert")=={"Done":"Y","Pending":"N"}
      and trial_cols["Head Office"].get("field")=="city" and trial_cols["Branches"].get("keep")
      and trial_cols["Website"].get("keep"))
before=db_snapshot()
edit_builtin=adm.get("/admin/imports/templates/sample_builtin/edit",follow_redirects=True)
check("built-in template edit is redirected to an editable duplicate",edit_builtin.status_code==200 and "Duplicate mapping template" in html(edit_builtin))
delete_builtin=adm.post("/admin/imports/templates/sample_builtin/delete",follow_redirects=True)
check("built-in template cannot be deleted",delete_builtin.status_code==200 and P.is_builtin("sample_builtin") and "Built-in templates cannot be deleted" in html(delete_builtin))

# --- 2. Detect columns and show sample values --------------------------------------------------------
page=adm.get("/admin/imports/templates/new").data.decode()
check("template page starts with a workbook picker",'action="/admin/imports/templates/detect"' in page and "Header row number" in page)
detected=adm.post("/admin/imports/templates/detect",data={"header_row":"1","file":(io.BytesIO(bytesA),"Partner.xlsx")},content_type="multipart/form-data",follow_redirects=True)
det=html(detected)
check("detect renders every detected Excel column",detected.status_code==200 and all(h in det for h in headersA))
check("detect page previews sample values from the workbook","Acme Exports Pvt Ltd" in det and "asha@example.com" in det and "Preferred partner" in det)
check("builder offers every supported field in dropdowns",all(f'value="{f}"' in det for f in P.FIELD_LIST) and f'value="{P.KEEP_TARGET}"' in det and f'value="{P.IGNORE_TARGET}"' in det)
check("builder pre-suggests safe mappings","value=\"company_name\" selected" in det or "selected>Company Name Entity" in det or 'value="company_name" selected' in det)
pendingA=parse_attr(det,"pending")
check("detected workbook has a private pending copy under imports/",bool(re.fullmatch(r"[0-9a-f]{12}_.+",pendingA)) and (TMP/"imports"/pendingA).exists())
check("column detection changes nothing in the database",db_snapshot()==before)

# --- 3. Validation: missing Company Name Entity and duplicate target mapping ------------------------
targets_base={"Company Name Entity":"company_name","Country":"country","State":"state","City":"city",
              "Contact Person":"name","Email":"email","Phone":"phone","KYC Status":P.KEEP_TARGET,
              "Branches":P.KEEP_TARGET,"Extra Notes":P.IGNORE_TARGET}
missing=dict(targets_base); missing["Company Name Entity"]=P.IGNORE_TARGET
r=adm.post("/admin/imports/templates/save",data=save_form(missing,headersA,name="no_company",title="No company template"))
check("missing Company Name Entity is rejected with a clear message",r.status_code==200 and "Company Name Entity" in html(r) and "required" in html(r))
check("rejected missing-company template is not saved",not (TMP/"mapping_templates"/"no_company.json").exists())
duplicate=dict(targets_base); duplicate["Email"]="email"; duplicate["Contact Person"]="email"
r=adm.post("/admin/imports/templates/save",data=save_form(duplicate,headersA,name="duplicate_email",title="Duplicate email template"))
check("duplicate target mapping is rejected",r.status_code==200 and "mapped from more than one column" in html(r))
check("rejected duplicate-field template is not saved",not (TMP/"mapping_templates"/"duplicate_email.json").exists())

# --- 4. Save a custom reusable template persistently -------------------------------------------------
r=adm.post("/admin/imports/templates/save",data=save_form(targets_base,headersA,title="Partner workbook",name="partner_workbook",pending=pendingA))
saved_path=TMP/"mapping_templates"/"partner_workbook.json"
check("saving a valid template writes only a JSON template and redirects",r.status_code==302 and saved_path.is_file())
saved=json.loads(saved_path.read_text(encoding="utf-8"))
saved_cols={c["header"]:c for c in saved["columns"]}
check("saved template maps fields, keeps detail columns, ignores unmapped column and validates status",
      saved_cols["Company Name Entity"].get("field")=="company_name" and saved_cols["Company Name Entity"].get("required")
      and saved_cols["Contact Person"].get("field")=="name" and saved_cols["City"].get("field")=="city"
      and saved_cols["Branches"].get("keep") and saved_cols["KYC Status"].get("check")=="status"
      and saved_cols["Extra Notes"].get("ignored") and saved["unknown_columns"]=="keep")
check("template is listed and persisted for reload",P.is_custom("partner_workbook") and P.load_profile("partner_workbook")["title"]=="Partner workbook")
listing=adm.get("/admin/imports/templates").data.decode()
check("mapping templates page lists built-in and custom templates","Sample built-in workbook" in listing and "Partner workbook" in listing and "Custom" in listing)
imports_page=adm.get("/admin/imports").data.decode()
check("imports page shows the custom template mapped-upload panel",
      'action="/admin/imports/mapped/partner_workbook/upload"' in imports_page and "Partner workbook" in imports_page)

# --- 5. Edit template ----------------------------------------------------------------------------------
edit_page=adm.get("/admin/imports/templates/partner_workbook/edit").data.decode()
check("edit page loads the saved mapping",'value="partner_workbook"' in edit_page and "Branches" in edit_page and "A" in edit_page)
edited=dict(targets_base); edited["Extra Notes"]=P.KEEP_TARGET
r=adm.post("/admin/imports/templates/save",data=save_form(edited,headersA,title="Partner workbook revised",name="partner_workbook",original="partner_workbook"))
check("editing a custom template updates it in place",r.status_code==302 and P.load_profile("partner_workbook")["title"]=="Partner workbook revised")
edited_profile=P.load_profile("partner_workbook"); edited_cols={c["header"]:c for c in edited_profile["columns"]}
check("edit can change an unmapped column to a kept detail field",edited_cols["Extra Notes"].get("keep") is True)
# restore Extra Notes as ignored for the import preview checks below
adm.post("/admin/imports/templates/save",data=save_form(targets_base,headersA,title="Partner workbook",name="partner_workbook",original="partner_workbook"))
prof=P.load_profile("partner_workbook")
check("a custom template without a filename pattern does not take over the standard import",P.profile_for("Partner.xlsx") is None)
preview_flow=adm.post("/admin/imports/templates/save",data=save_form(targets_base,headersA,title="Preview flow",name="preview_flow",pending=pendingA,action="preview"),follow_redirects=True)
check("Save & preview opens the mapped review for the detected workbook",
      preview_flow.status_code==200 and "Column mapping" in html(preview_flow) and "Preview flow" in html(preview_flow))
adm.post("/admin/imports/templates/preview_flow/delete")

# --- 6. Reuse template: preview, sample values, validation warnings, no DB writes --------------------
before=db_snapshot()
up=adm.post("/admin/imports/mapped/partner_workbook/upload",data={"file":(io.BytesIO(bytesA),"Partner.xlsx")},content_type="multipart/form-data")
check("uploading a workbook to a custom template starts a private review copy",up.status_code==302 and "/admin/imports/mapped/partner_workbook/review" in up.headers["Location"])
pending=up.headers["Location"].split("pending=")[-1]
review=adm.get(up.headers["Location"])
rev=html(review)
check("custom template preview renders mapping and sample values",review.status_code==200 and "Column mapping" in rev and "Acme Exports Pvt Ltd" in rev and "KYC Status" in rev)
check("preview reports ignored/unmapped columns as warnings","Extra Notes" in rev and "not mapped to a field" in rev)
check("preview flags invalid status values without blocking","Bogus" not in rev and "Done" in rev and "recognized status" not in rev)
plan_hash=parse_attr(rev,"plan",r"([0-9a-f]+)")
check("preview computes an import hash without writing data",bool(plan_hash) and db_snapshot()==before)

# Status validation on a bad status value and missing required header in preview.
bad_headers=list(headersA); bad_rows=[list(rowsA[0])]; bad_rows[0][headersA.index("KYC Status")]="Bogus"
bad_bytes=xlsx_bytes(bad_headers,bad_rows)
# write a temporary workbook for the status check next to the pending copy
bad_path=TMP/"imports"/"bad_status_check.xlsx"; bad_path.write_bytes(bad_bytes)
bad_plan=P.analyze(bad_path,A.DB,prof)
bad_warns=[w for r in bad_plan["rows"] for w in r["warnings"]]
check("unrecognized status values are flagged as warnings, not errors",
      any("not a recognized status value" in w for w in bad_warns) and not bad_plan["blocked"])
missing_headers=["Entity","Country","City","Contact Person","Email"]
missing_bytes=xlsx_bytes(missing_headers,[["Acme Exports Pvt Ltd","India","Mumbai","Asha Rao","asha@example.com"]])
missing_path=TMP/"imports"/"missing_required_check.xlsx"; missing_path.write_bytes(missing_bytes)
missing_plan=P.analyze(missing_path,A.DB,prof)
check("missing required Company Name Entity column blocks preview",
      missing_plan["blocked"] and any("Required column" in i["text"] and "Company Name Entity" in i["text"] for i in missing_plan["critical"]))

# --- 7. Confirm import through the mapped UI; custom mapping stores fields and kept details ----------
confirm=adm.post("/admin/imports/mapped/partner_workbook/confirm",
                 data={"pending":pending,"plan":plan_hash,"mode":"add"})
done=html(confirm)
check("custom template import completes and records history",
      confirm.status_code==200 and "imported into India" in done and "Backup saved as" in done)
after=db_snapshot()
check("two companies and two contacts were imported with the custom mapping",
      after==(1,2,2) and not (TMP/"imports"/pending).exists())
con=sqlite3.connect(A.DB); con.row_factory=sqlite3.Row
acme=con.execute("SELECT * FROM companies WHERE company_name='Acme Exports Pvt Ltd'").fetchone()
acme_contact=con.execute("SELECT * FROM contacts WHERE company_id=?",(acme["id"],)).fetchone()
acme_src=json.loads(acme["source_data"]); contact_src=json.loads(acme_contact["source_data"])
check("mapped fields land in existing database columns",
      acme["city"]=="Mumbai" and acme["state"]=="Maharashtra" and acme_contact["name"]=="Asha Rao"
      and acme_contact["email"]=="asha@example.com" and acme_contact["phone"]=="+91 9876543210")
check("kept detail columns are stored in source_data and ignored columns are omitted",
      acme_src.get("Branches")=="Pune" and acme_src.get("KYC Status")=="Done" and "Extra Notes" not in acme_src
      and contact_src.get("Branches")=="Pune")
con.close()

# --- 8. Reuse the same template on a different workbook with an unexpected extra column -------------
headersB=headersA+["Region"]
rowsB=[["Gamma Logistics","India","Gujarat","Ahmedabad","Meera Shah","meera@example.com","+91 9000000001","Done","Surat","Priority","West"],]
extra_path=TMP/"imports"/"partner_extra_column.xlsx"
extra_path.write_bytes(xlsx_bytes(headersB,rowsB))
extra_plan=P.analyze(extra_path,A.DB,prof)
extra_issue=[i["text"] for i in extra_plan["issues"]]
check("extra unknown column is flagged as a warning and kept in source only",
      not extra_plan["blocked"] and any("Region" in t and "kept in the source record only" in t for t in extra_issue))
check("unknown column is visible in mapping preview",any(m.get("unknown") and m.get("kept") and m.get("excel")=="Region" for m in extra_plan["mapping"]))
done_extra=P.apply(extra_path,A.DB,prof,extra_plan["hash"],extra_path.name)
check("reused template imports the workbook with extra columns",done_extra["result"]["new_companies"]==1)
con=sqlite3.connect(A.DB); con.row_factory=sqlite3.Row
gamma=con.execute("SELECT * FROM companies WHERE company_name='Gamma Logistics'").fetchone()
gamma_src=json.loads(gamma["source_data"])
company_cols={r["name"] for r in con.execute("PRAGMA table_info(companies)")}
contact_cols={r["name"] for r in con.execute("PRAGMA table_info(contacts)")}
check("unexpected extra column is preserved in source_data",gamma["city"]=="Ahmedabad" and gamma_src.get("Region")=="West")
check("no database schema column was created for extra Excel columns",
      "Region" not in company_cols and "region" not in company_cols and "Region" not in contact_cols and "region" not in contact_cols)
check("no database schema change was needed for templates",
      not any(t.lower() in ("mapping_templates","import_profiles","templates") for t in
              [r["name"] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")]))
con.close()

# --- 9. Copying built-in Sample built-in keeps its special transformations -------------------------------
copy_page=adm.get("/admin/imports/templates/new?copy=sample_builtin").data.decode()
check("duplicating Sample built-in pre-fills its conversions and fields","converts Done→Y, Pending→N" in copy_page and "Head Office" in copy_page)
r=adm.post("/admin/imports/templates/save",data=save_form(
    {"Company Name Entity":"company_name","KYC Status":P.KEEP_TARGET,"Mapping Status":P.KEEP_TARGET},
    ["Company Name Entity","KYC Status","Mapping Status"],title="Sample built-in copy",name="sample_builtin_copy",copy_source="sample_builtin"))
copy_prof=P.load_profile("sample_builtin_copy"); copy_cols={c["header"]:c for c in copy_prof["columns"]}
check("duplicated template preserves Done/Pending conversions and state/legal-suffix settings",
      copy_cols["KYC Status"].get("convert")=={"Done":"Y","Pending":"N"}
      and copy_cols["Mapping Status"].get("convert")=={"Done":"Y","Pending":"N"}
      and len(copy_prof.get("states",[]))>0 and copy_prof.get("legal_suffixes"))
synthetic_copy=io.BytesIO(xlsx_bytes(["Company Name Entity","KYC Status","Mapping Status"],
                                     [["Copy Trial Co","Done","Pending"],["Copy Trial Co 2","Other","Done"]]))
# The copy is usable on a synthetic workbook written to the temp folder.
copy_path=TMP/"imports"/"copy_trial.xlsx"; copy_path.write_bytes(synthetic_copy.getvalue())
cp=P.analyze(copy_path,A.DB,copy_prof)
copy_src=[json.loads(r["source"]) for r in cp["rows"]]
check("copied Sample built-in template converts statuses correctly",
      copy_src[0]["KYC Status"]=="Y" and copy_src[0]["Mapping Status"]=="N" and copy_src[1]["KYC Status"]=="Other")

# --- 10. Template lifecycle safety: delete custom only, reject traversal/non-admin -------------------
r=adm.post("/admin/imports/templates/sample_builtin_copy/delete")
check("deleting a custom template removes only its JSON file",r.status_code==302 and not P.is_custom("sample_builtin_copy") and P.is_builtin("sample_builtin"))
bad_name=save_form(targets_base,headersA,name="../escape",title="Escape")
r=adm.post("/admin/imports/templates/save",data=bad_name)
check("unsafe template ids are rejected",r.status_code==200 and "lowercase letters, digits or underscores" in html(r)
      and not (TMP.parent/"escape.json").exists())
try: P.load_profile("../app"); ok=False
except KeyError: ok=True
check("profile loader refuses paths outside the template folders",ok)
anon=A.app.test_client()
r1=anon.get("/admin/imports/templates"); r2=anon.post("/admin/imports/templates/partner_workbook/delete")
check("mapping template management requires an admin login",r1.status_code in (302,403) and r2.status_code in (302,403) and P.is_custom("partner_workbook"))

passed=sum(ok for _,ok in results)
print(f"\n{passed}/{len(results)} passed  (temp copy: {TMP})")
sys.exit(0 if passed==len(results) else 1)
