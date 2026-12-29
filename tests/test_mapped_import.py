"""Checks for mapped imports with a test-only profile and synthetic workbook.

Run from the project folder:  python tests/test_mapped_import.py
The project is copied to a temporary folder and bootstrapped with a fresh database.
"""
import os, sys, re, json, shutil, sqlite3, tempfile, importlib
from pathlib import Path
from openpyxl import Workbook
from werkzeug.security import generate_password_hash

SRC=Path(__file__).resolve().parent.parent
TMP=Path(tempfile.mkdtemp(prefix="mapped-import-test-"))
for name in ("app.py","utils","templates","static"):
    p=SRC/name
    if p.is_dir(): shutil.copytree(p,TMP/name,ignore=shutil.ignore_patterns("__pycache__"))
    else: shutil.copy2(p,TMP/name)
(TMP/"data").mkdir(exist_ok=True)
(TMP/"utils"/"import_profiles").mkdir(parents=True,exist_ok=True)
os.environ.update(APP_ENV="development",CLIENT_IP_HEADER="",TRUSTED_PROXY_CIDRS="",
                  ADMIN_PASSWORD="Synthetic-Bootstrap-Password!",SECRET_KEY="synthetic-mapped-import-test-key",
                  COOKIE_SECURE="0",MFA_ENABLED="0",MFA_ENROLLMENT_ENABLED="0",DEPLOY_SECRET="")

HEADERS=["Company Name Entity","Country","State","City","Agent Status","KYC Status","Mapping Status",
         "Payment Terms","Network","Network Expiry","Source of Agent","Contact Type","Name","Job Position",
         "Email","Phone","Landline No","Street","Notes"]
profile={"name":"sample_partner","title":"Sample partner workbook","description":"Test-only mapped profile.",
         "file_pattern":"^sample_partner([ _-]*(\\(\\d+\\)|\\d+|copy))*\\.xlsx$","country":"Testland",
         "header_row":1,"unknown_columns":"drop","columns":[
             {"header":"Company Name Entity","field":"company_name","required":True},
             {"header":"Country","field":"country","check":"country"},
             {"header":"State","field":"state","check":"state"},
             {"header":"City","field":"city","check":"city"},
             {"header":"Agent Status","keep":True,"check":"status"},
             {"header":"KYC Status","keep":True,"check":"status"},
             {"header":"Mapping Status","keep":True,"check":"status"},
             {"header":"Payment Terms","keep":True},
             {"header":"Network","field":"network"},
             {"header":"Network Expiry","keep":True,"check":"date"},
             {"header":"Source of Agent","keep":True},
             {"header":"Contact Type","field":"contact_type"},
             {"header":"Name","field":"name"},
             {"header":"Job Position","field":"job_position"},
             {"header":"Email","field":"email","check":"email"},
             {"header":"Phone","field":"phone","check":"phone"},
             {"header":"Landline No","field":"landline_no","check":"phone"},
             {"header":"Street","field":"address"},
             {"header":"Notes","keep":True}],
         "legal_suffixes":["pvt","private","ltd","limited","llp","plc","inc","pte","co"],
         "states":["North","South"]}
(TMP/"utils"/"import_profiles"/"sample_partner.json").write_text(json.dumps(profile),encoding="utf-8")

rows=[
    ["Acme Forwarders","Testland","North","Alpha","Active","Done","Pending","Credit","WCA","2027-05-01","Partner","Management","Asha Rao","Director","asha@example.com","+1 555 0100","+1 555 0199","1 First St",None],
    ["Acme Forwarders","Testland","North","Alpha","Active","Pending","Pending","Credit","WCA","see contract","Partner","Branch","Ravi Kumar","Manager","ravi@example.com","+1 555 0101",None,"2 Second St","Call before noon"],
    ["Beta Logistics","Testland","South","Beta City","Active","Done","Done","Credit","JC Trans","2027-07-01","Network","Management","Mei Chen","Director","mei@example.com","+1 555 0102",None,"3 Third St",None],
    [None,"Testland","South","Gamma Town","Active","Pending","Pending","Credit","WCA","2027-08-01","Network","Branch","Sara Ali","Manager","sara@example.com","+1 555 0103",None,"4 Fourth St",None],
    ["Gamma Cargo","Testland","South","Gamma Town","Active","Pending","Pending","Credit","WCA","2027-09-01","Network","Management","Omar Hassan","Director","omar@example.com","+1 555 0104",None,"5 Fifth St","Priority account"]]
wb=Workbook(); ws=wb.active; ws.title="Agents"; ws.append(HEADERS)
for row in rows: ws.append(row)
wb.save(TMP/"data"/"sample_partner.xlsx"); wb.close()

os.chdir(TMP); sys.path.insert(0,str(TMP))
A=importlib.import_module("app")
from utils import profile_import as P
from utils.importer import import_workbook
from utils.fields import build_company_detail
A.app.config.update(WTF_CSRF_ENABLED=False,TESTING=True,
                    SECURITY_RATE_LIMITS={"login":10000,"directory":10000,"export":10000,"import":10000})

results=[]
def check(name,cond):
    results.append((name,bool(cond))); print(("PASS " if cond else "FAIL ")+name)
con=sqlite3.connect(A.DB); con.row_factory=sqlite3.Row
q=lambda sql,*a: con.execute(sql,a).fetchone()[0]
con.execute("UPDATE users SET password_hash=? WHERE username='admin'",(generate_password_hash("pw"),))
now=A.now()
cid=con.execute("INSERT INTO countries(name,source_file,created_at,updated_at) VALUES('Testland','seed.xlsx',?,?)",(now,now)).lastrowid
existing=con.execute("INSERT INTO companies(country_id,company_name,network,city,state,source_data,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)",
                     (cid,"Acme Forwarders","OldNet","Alpha","North",json.dumps({"Company Name Entity":"Acme Forwarders"}),now,now)).lastrowid
con.execute("INSERT INTO contacts(company_id,name,job_position,email,phone,address,source_data,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (existing,"Asha Rao","Director","asha@example.com","+1 555 0100","1 First St",json.dumps({"Name":"Asha Rao","Email":"asha@example.com"}),now,now))
con.commit()
adm=A.app.test_client(); adm.post("/login",data={"username":"admin","password":"pw"})
def snapshot():
    """Every stored Testland company and contact, column by column."""
    return ([tuple(r) for r in con.execute("SELECT * FROM companies WHERE country_id=? ORDER BY id",(cid,))],
            [tuple(r) for r in con.execute("SELECT ct.* FROM contacts ct JOIN companies co ON co.id=ct.company_id WHERE co.country_id=? ORDER BY ct.id",(cid,))])
def counts(): return (q("SELECT COUNT(*) FROM companies"),q("SELECT COUNT(*) FROM contacts"),q("SELECT COUNT(*) FROM countries"))
def pending(): return sorted(p.name for p in (TMP/"imports").glob("*_sample_partner.xlsx"))

# --- Profile --------------------------------------------------------------------------------------------
prof=P.load_profile("sample_partner")
check("profile loads and maps onto the existing fields",prof["country"]=="Testland")
check("profile is found for the workbook and browser copies, not for India.xlsx",
      P.profile_for("sample_partner.xlsx") and P.profile_for("sample_partner (1).xlsx") and not P.profile_for("India.xlsx"))
bad=json.loads(json.dumps(prof)); city=next(c for c in bad["columns"] if c.get("field")=="city"); city.pop("field"); city["keep"]=True
try: P.check_profile(bad); ok=False
except ValueError: ok=True
check("profile check rejects a kept column the app would read as a database field",ok)
bad=json.loads(json.dumps(prof)); next(c for c in bad["columns"] if c.get("field")=="company_name")["required"]=False
try: P.check_profile(bad); ok=False
except ValueError: ok=True
check("profile check requires company_name",ok)
try: P.load_profile("../app"); ok=False
except KeyError: ok=True
check("profile names cannot reach outside import_profiles",ok)

# --- Analysis (read-only) --------------------------------------------------------------------------------
before=snapshot(); c0=counts()
a=P.analyze(TMP/"data/sample_partner.xlsx",A.DB,prof)
s=a["summary"]
check("all 19 columns detected, none unknown",len(a["mapping"])==19 and not any(m.get("unknown") for m in a["mapping"]))
check("Notes is kept per contact",next(m for m in a["mapping"] if m["header"]=="Notes")["stored"])
check("rows without a company name are errors that block the import",s["total"]==5 and s["errors"]==1 and a["blocked"])
check("error row is row 5",[r["row"] for r in a["rows"] if r["errors"]]==[5])
a=P.analyze(TMP/"data/sample_partner.xlsx",A.DB,prof,fill_down=True)
s=a["summary"]
check("fill-down assigns the blank company to Beta Logistics",not a["blocked"] and next(r for r in a["rows"] if r["row"]==5)["vals"]["company_name"]=="Beta Logistics")
check("existing contacts are detected as duplicates",s["duplicates"]==1 and s["existing_companies"]==1)
check("summary adds up",s["new_contacts"]+s["skipped"]==s["total"] and s["new_companies"]==2)
check("unreadable expiry dates are warnings, not errors",any("not a readable date" in w for r in a["rows"] for w in r["warnings"]))
check("analysis writes nothing",snapshot()==before and counts()==c0)
xl=P.analyze(TMP/"data/sample_partner.xlsx",A.DB,prof,fill_down=True,mode="skip_existing")["summary"]
check("skip-existing mode leaves existing companies out",xl["new_contacts"]==3 and xl["skipped"]==2)

# --- Pages -----------------------------------------------------------------------------------------------
h=adm.get("/admin/imports").data.decode()
check("imports page offers the mapped review for data/sample_partner.xlsx",'value="sample_partner.xlsx">Review data/sample_partner.xlsx' in h)
check("imports page marks mapped source rows","Has its own mapped import below" in h)
h=adm.post("/admin/imports/preview",data={"filename":"sample_partner.xlsx"},follow_redirects=True).data.decode()
check("standard preview of the mapped workbook is refused","has its own mapped import" in h and "<h1>Replace " not in h)
r=adm.post("/admin/imports/mapped/sample_partner/upload",data={"filename":"sample_partner.xlsx"})
check("review starts from a private copy",r.status_code==302 and len(pending())==1)
pend=pending()[0]
h=adm.get(f"/admin/imports/mapped/sample_partner/review?pending={pend}").data.decode()
check("review page renders, import disabled while errors remain","Cannot import" not in h and re.search(r'<button class="primary" disabled>Import',h))
h=adm.get(f"/admin/imports/mapped/sample_partner/review?pending={pend}&fill_down=1").data.decode()
m=re.search(r'name="plan" value="([0-9a-f]+)"',h); plan=m.group(1) if m else ""
check("review with fill-down enables the import","Import 4 rows into Testland" in h and plan)
check("review shows mapping and rows","Column mapping" in h and "Beta Logistics" in h)
check("review rejects a bad pending name",adm.get("/admin/imports/mapped/sample_partner/review?pending=../directory.db").status_code==400)
check("unknown profile is 404",adm.get(f"/admin/imports/mapped/nope/review?pending={pend}").status_code==404)
check("non-admin cannot open the review",A.app.test_client().get(f"/admin/imports/mapped/sample_partner/review?pending={pend}").status_code in (302,403))

# --- Safety: stale plan, blocked plan, rollback ----------------------------------------------------------
adm.post("/admin/imports/mapped/sample_partner/confirm",data={"pending":pend,"plan":"0"*20,"fill_down":"1"})
check("stale preview hash imports nothing",snapshot()==before and counts()==c0 and pending()==[pend])
adm.post("/admin/imports/mapped/sample_partner/confirm",data={"pending":pend,"plan":P.analyze(TMP/"imports"/pend,A.DB,prof)["hash"]})
check("blocked plan imports nothing",snapshot()==before and counts()==c0)
con.execute("CREATE TRIGGER boom AFTER INSERT ON contacts WHEN (SELECT COUNT(*) FROM contacts WHERE source_file LIKE '%sample_partner.xlsx')>2 BEGIN SELECT RAISE(ABORT,'simulated failure'); END"); con.commit()
try: P.apply(TMP/"imports"/pend,A.DB,prof,plan,pend,fill_down=True); ok=False
except sqlite3.DatabaseError: ok=True
check("a failure halfway rolls the whole import back",ok and snapshot()==before and counts()==c0)
con.execute("DROP TRIGGER boom"); con.commit()

# --- Import ----------------------------------------------------------------------------------------------
history=q("SELECT COUNT(*) FROM imports")
h=adm.post("/admin/imports/mapped/sample_partner/confirm",data={"pending":pend,"plan":plan,"fill_down":"1","mode":"add"}).data.decode()
after=snapshot()
check("summary page shows the counts","imported into Testland" in h and "Backup saved as" in h)
check("2 companies and 4 contacts added",counts()==(c0[0]+2,c0[1]+4,c0[2]))
check("no existing company or contact changed",after[0][:len(before[0])]==before[0] and after[1][:len(before[1])]==before[1])
check("pending copy removed after import",pending()==[])
row=con.execute("SELECT * FROM imports ORDER BY id DESC LIMIT 1").fetchone()
check("import logged in history",q("SELECT COUNT(*) FROM imports")==history+1 and row["status"]=="COMPLETED" and row["records_processed"]==5 and row["records_imported"]==4 and row["duplicates_found"]==1)
check("import logged in app.log","mapped import profile=sample_partner" in (TMP/"app.log").read_text(encoding="utf-8",errors="ignore"))
beta=con.execute("SELECT * FROM companies WHERE company_name='Beta Logistics' AND country_id=?",(cid,)).fetchone()
check("filled-down row went to the new company",q("SELECT COUNT(*) FROM contacts WHERE company_id=? AND source_file LIKE '%sample_partner.xlsx'",beta["id"])==2)
check("kept Notes are stored per contact",q("SELECT COUNT(*) FROM contacts WHERE source_file LIKE '%sample_partner.xlsx' AND source_data LIKE '%Call before noon%'")==1)
gamma=con.execute("SELECT * FROM companies WHERE company_name='Gamma Cargo' AND country_id=?",(cid,)).fetchone()
src=json.loads(gamma["source_data"])
check("new company stored like the standard import",gamma["city"]=="Gamma Town" and gamma["network"]=="WCA" and "State" in src and "Notes" in src)
h=adm.get(f"/company/{gamma['id']}").data.decode()
check("company page renders the imported record",">Notes<" in h and "Priority account" in h)
check("search finds an imported company",b"Gamma Cargo" in adm.get("/search?q=Gamma Cargo").data)
noted=con.execute("SELECT * FROM contacts WHERE source_file LIKE '%sample_partner.xlsx' AND source_data LIKE '%Priority account%'").fetchone()
d=build_company_detail(con.execute("SELECT co.*,cn.name country FROM companies co JOIN countries cn ON cn.id=co.country_id WHERE co.id=?",(noted["company_id"],)).fetchone(),
                       con.execute("SELECT * FROM contacts WHERE company_id=?",(noted["company_id"],)).fetchall(),lambda k: True)
cols=[k for k,l in d["contact_columns"]]
check("contacts: Source of Agent then Notes right after Street address",cols[cols.index("address")+1:cols.index("address")+3]==["x_sourceofagent","x_notes"])
check("contacts: each row shows its own Notes",next(c for c in d["contacts"] if c["id"]==noted["id"])["by_key"]["x_notes"]["value"].get("text")=="Priority account")
check("contacts: Notes not repeated on the company sheets",not any(f["key"]=="x_notes" for s_ in d["sections"] for f in s_["fields"]))
again=P.analyze(TMP/"data/sample_partner.xlsx",A.DB,prof,fill_down=True)["summary"]
check("importing the same file again adds nothing",again["new_contacts"]==0 and again["new_companies"]==0 and again["duplicates"]==5)

# --- Update mode -----------------------------------------------------------------------------------------
ace=con.execute("SELECT * FROM companies WHERE company_name='Acme Forwarders' AND country_id=?",(cid,)).fetchone()
con.execute("UPDATE companies SET network=NULL,state='Keep me' WHERE id=?",(ace["id"],)); con.commit()
adm.post("/admin/imports/mapped/sample_partner/upload",data={"filename":"sample_partner.xlsx"}); pend=pending()[0]
up=P.analyze(TMP/"imports"/pend,A.DB,prof,fill_down=True,mode="update")
c1=counts()
done=P.apply(TMP/"imports"/pend,A.DB,prof,up["hash"],pend,fill_down=True,mode="update")
ace2=con.execute("SELECT * FROM companies WHERE id=?",(ace["id"],)).fetchone()
check("update mode fills and overwrites from the file",ace2["network"]=="WCA" and ace2["state"]=="North")
check("update mode adds and deletes nothing",counts()==c1 and done["result"]["new_contacts"]==0)
check("update keeps stored columns the file leaves blank",json.loads(ace2["source_data"]).get("Company Name Entity")=="Acme Forwarders")

# --- The standard import is unchanged ----------------------------------------------------------------------
wb=Workbook(); ws=wb.active; ws.append(["Company Name Entity","Country","State","City","Name","Email"])
ws.append(["Standard City Co","Testland","North","Alpha","Standard Person","standard@example.com"])
wb.save(TMP/"data"/"sample_standard.xlsx"); wb.close()
r=import_workbook(TMP/"data"/"sample_standard.xlsx",A.DB,"Testland",replace_country=True,dry_run=True)
check("standard import still previews as before",r["country"]=="Testland" and r["imported"]>0)
check("standard import still derives the country from the file name",A.detect_country("singapore.xlsx")=="Singapore")

passed=sum(ok for _,ok in results)
print(f"\n{passed}/{len(results)} passed  (temp copy: {TMP})")
sys.exit(0 if passed==len(results) else 1)
