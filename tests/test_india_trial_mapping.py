"""Focused checks for the India Trial layout (data/India_Trial.xlsx) and its mapping profile.

Run from the project folder:  python tests/test_india_trial_mapping.py
The whole project is copied to a temporary folder first; real data is never touched.
"""
import importlib, json, os, shutil, sqlite3, sys, tempfile
from pathlib import Path
from openpyxl import Workbook

SRC=Path(__file__).resolve().parent.parent
TMP=Path(tempfile.mkdtemp(prefix="india-trial-mapping-test-"))
for name in ("app.py","utils","templates","static","data","directory.db"):
    p=SRC/name
    if p.is_dir(): shutil.copytree(p,TMP/name,ignore=shutil.ignore_patterns("__pycache__"))
    elif p.exists(): shutil.copy2(p,TMP/name)
sys.path.insert(0,str(TMP)); os.chdir(TMP)
os.environ.update(APP_ENV="development",CLIENT_IP_HEADER="",TRUSTED_PROXY_CIDRS="",ADMIN_PASSWORD="Synthetic-Bootstrap-Password!")
A=importlib.import_module("app")
from werkzeug.security import generate_password_hash
from utils import profile_import as P
from utils.importer import column_map, import_workbook
from utils.fields import build_company_detail, present
from utils.status import agent_status, search_status
A.app.config.update(TESTING=True,WTF_CSRF_ENABLED=False)
con=sqlite3.connect(A.DB); con.execute("UPDATE users SET password_hash=? WHERE username='admin'",(generate_password_hash("pw"),)); con.commit(); con.close()

results=[]
def check(name,cond):
    results.append((name,bool(cond))); print(("PASS " if cond else "FAIL ")+name)

prof=P.load_profile("india_trial")
trial=TMP/"data"/"India_Trial.xlsx"

# --- Profile and column recognition ----------------------------------------------------------------
check("India Trial profile loads for India",prof["name"]=="india_trial" and prof["country"]=="India")
check("profile is found for India_Trial.xlsx and browser copies, while indiav2 keeps its own profile",
      P.profile_for("India_Trial.xlsx")["name"]=="india_trial"
      and P.profile_for("India_Trial (1).xlsx")["name"]=="india_trial"
      and P.profile_for("india_trial copy.xlsx")["name"]=="india_trial"
      and P.profile_for("indiav2.xlsx")["name"]=="indiav2"
      and P.profile_for("singapore.xlsx") is None)
check("Head Office is read back as the city field",column_map(["Head Office"]).get("city")==0)
by_header={c["header"]:c for c in prof["columns"]}
check("Agent ID Final is not part of the India Trial mapping","Agent ID Final" not in by_header)
check("Head Office maps to City, Branches and Website are kept",
      by_header["Head Office"].get("field")=="city" and by_header["Branches"].get("keep")
      and by_header["Website"].get("keep"))
check("both status columns convert Done/Pending",
      by_header["KYC Status"]["convert"]=={"Done":"Y","Pending":"N"}
      and by_header["Mapping Status"]["convert"]=={"Done":"Y","Pending":"N"})

# --- Real workbook loads and is mapped -------------------------------------------------------------
if trial.exists():
    before=sqlite3.connect(A.DB).execute("SELECT COUNT(*) FROM companies").fetchone()[0]
    a=P.analyze(trial,A.DB,prof,fill_down=True)
    check("India_Trial.xlsx loads and reports no mapping-level critical issue",a["sheet"] and not a["critical"])
    check("all columns are recognized and every mapped column is present",
          not any(m.get("unknown") for m in a["mapping"]) and all(m["found"] for m in a["mapping"]))
    ho=next(m for m in a["mapping"] if m["header"]=="Head Office")
    check("Head Office is found in column E and imports as city",ho["letter"]=="E" and ho["field"]=="city")
    check("Branches and Website are found and stored",
          all(next(m for m in a["mapping"] if m["header"]==h)["stored"] for h in ("Branches","Website")))
    ok=P.analyze(trial,A.DB,prof,fill_down=True,skip_invalid=True)
    check("the file can be previewed when its two bad-email rows are skipped",not ok["blocked"] and ok["summary"]["valid"]>0)
    check("preview writes nothing",sqlite3.connect(A.DB).execute("SELECT COUNT(*) FROM companies").fetchone()[0]==before)
    h=A.app.test_client()
    h.post("/login",data={"username":"admin","password":"pw"})
    page=h.get("/admin/imports").data.decode()
    check("imports page offers the mapped India Trial review",'value="India_Trial.xlsx">Review data/India_Trial.xlsx' in page)
    refused=h.post("/admin/imports/preview",data={"filename":"India_Trial.xlsx"},follow_redirects=True).data.decode()
    check("standard import refuses the mapped India Trial workbook","has its own mapped import" in refused)

# --- Status conversion, blanks and unexpected values -----------------------------------------------
synthetic=TMP/"data"/"synthetic_india_trial.xlsx"
wb=Workbook(); ws=wb.active
ws.append(["Company Name Entity","Country","State","Head Office","Branches","Website","KYC Status","Mapping Status","Name"])
ws.append(["Synthetic Trial Co","India","Maharashtra","Mumbai","Pune, Nashik","https://example.com","Done","Pending","A"])
ws.append(["Synthetic Trial Co","India","Maharashtra","Mumbai","Pune, Nashik","https://example.com","Pending","Done","B"])
ws.append(["Synthetic Trial Co","India","Maharashtra","Mumbai","Pune, Nashik","https://example.com",None,"Under review","C"])
wb.save(synthetic); wb.close()
a=P.analyze(synthetic,A.DB,prof)
src=[json.loads(r["source"]) for r in a["rows"]]
check("Done becomes Y in both status columns",src[0]["KYC Status"]=="Y" and src[1]["Mapping Status"]=="Y")
check("Pending becomes N in both status columns",src[1]["KYC Status"]=="N" and src[0]["Mapping Status"]=="N")
check("blank status stays blank and unexpected values are preserved",src[2].get("KYC Status") is None and src[2]["Mapping Status"]=="Under review")
check("Head Office is stored as the city",all(r["vals"].get("city")=="Mumbai" for r in a["rows"]))
check("Branches and Website are stored per row",all(s.get("Branches")=="Pune, Nashik" and s.get("Website")=="https://example.com" for s in src))

# End-to-end apply into the temporary database.
plan=P.analyze(synthetic,A.DB,prof)
done=P.apply(synthetic,A.DB,prof,plan["hash"],synthetic.name)
con=sqlite3.connect(A.DB); con.row_factory=sqlite3.Row
row=con.execute("SELECT co.*,cn.name country FROM companies co JOIN countries cn ON cn.id=co.country_id WHERE co.company_name='Synthetic Trial Co'").fetchone()
stored=[json.loads(r["source_data"]) for r in con.execute("SELECT source_data FROM contacts WHERE company_id=? ORDER BY id",(row["id"],))]
check("apply stores the converted statuses",stored[0]["KYC Status"]=="Y" and stored[1]["KYC Status"]=="N")
check("apply stores Head Office, Branches and Website",row["city"]=="Mumbai" and stored[0]["Branches"]=="Pune, Nashik" and stored[0]["Website"]=="https://example.com")
check("apply created no Agent ID for the new layout",row["agent_id"] is None)
detail=build_company_detail(row,con.execute("SELECT * FROM contacts WHERE company_id=?",(row["id"],)).fetchall(),lambda k: True)
fields={f["key"]:f for s_ in detail["sections"] for f in s_["fields"]}
check("company page shows Head Office and the new detail fields",
      fields["city"]["label"]=="Head Office" and fields["city"]["value"].get("text")=="Mumbai"
      and fields["x_branches"]["value"].get("text")=="Pune, Nashik"
      and fields["x_website"]["value"].get("links",[("",None)])[0][0]=="https://example.com")
general=next(s_ for s_ in detail["sections"] if s_["id"]=="general")
general_labels=[f["label"] for f in general["fields"]]
check("General information has Head Office, Branches and Website right after State",
      general_labels[general_labels.index("State")+1:general_labels.index("State")+4]==["Head Office","Branches","Website"])
check("Additional information tab is removed",
      not any(s_["id"]=="additional" or s_["title"]=="Additional information" for s_ in detail["sections"]))
# Y/N keep the meaning of Done/Pending in status labels and attention flags.
check("Y is a completed status and N is flagged like Pending",
      present("Y","status")["tone"]=="good" and present("N","status")["tone"]=="warn"
      and not agent_status(json.dumps({"KYC Status":"Y"}))["flags"]
      and agent_status(json.dumps({"KYC Status":"N"}))["flags"][0]["tone"]=="warn"
      and any(f["kind"]=="kyc" for f in search_status(json.dumps({"KYC Status":"N"}),[],lambda k: True)["flags"]))

# --- Existing India profile and standard import are unchanged --------------------------------------
old=P.load_profile("indiav2")
old_kyc=next(c for c in old["columns"] if c["header"]=="KYC Status")
check("the older India profile keeps its own status behaviour",not old_kyc.get("convert") and P.profile_for("indiav2.xlsx")["name"]=="indiav2")
standard=TMP/"data"/"standard_city.xlsx"
wb=Workbook(); ws=wb.active
ws.append(["Company Name Entity","Country","State","City","Name"])
ws.append(["Standard City Co","India","Maharashtra","Mumbai","A"])
wb.save(standard); wb.close()
r=import_workbook(standard,A.DB,"India",dry_run=True)
check("the standard importer still maps City in other workflows",r["country"]=="India" and r["imported"]==1)

passed=sum(ok for _,ok in results)
print(f"\n{passed}/{len(results)} passed  (temp copy: {TMP})")
sys.exit(0 if passed==len(results) else 1)
