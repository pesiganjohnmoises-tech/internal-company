"""Checks for data/India.xlsx as the standard full-country India workbook."""
import importlib, json, os, shutil, sqlite3, sys, tempfile
from pathlib import Path

SRC=Path(__file__).resolve().parent.parent
TMP=Path(tempfile.mkdtemp(prefix="india-workbook-test-"))
for name in ("app.py","utils","templates","static","data"):
    p=SRC/name
    if p.is_dir(): shutil.copytree(p,TMP/name,ignore=shutil.ignore_patterns("__pycache__"))
    else: shutil.copy2(p,TMP/name)
os.environ.update(SECRET_KEY="synthetic-india-workbook-test-key",ADMIN_PASSWORD="Synthetic-Admin-Password!",
                  APP_ENV="development",CLIENT_IP_HEADER="",TRUSTED_PROXY_CIDRS="",COOKIE_SECURE="0",
                  MFA_ENABLED="0",MFA_ENROLLMENT_ENABLED="0",DEPLOY_SECRET="")
os.chdir(TMP); sys.path.insert(0,str(TMP))
A=importlib.import_module("app")
A.app.config.update(TESTING=True,WTF_CSRF_ENABLED=False,SECURITY_RATE_LIMITS={"login":10000,"directory":10000,"export":10000,"import":10000})
from utils import profile_import as P
from utils.importer import import_workbook
from utils.fields import build_company_detail
from werkzeug.security import generate_password_hash

results=[]
def check(name,cond):
    results.append((name,bool(cond))); print(("PASS " if cond else "FAIL ")+name)
check("only India.xlsx remains as an India workbook",
      sorted(p.name for p in (TMP/"data").glob("*.xlsx") if "india" in p.name.lower())==["India.xlsx"])
check("no India mapping profile is installed",not any("india" in p["name"].lower() for p in P.profiles()))
check("India.xlsx is handled by the standard import",P.profile_for("India.xlsx") is None)

r=import_workbook(TMP/"data"/"India.xlsx",A.DB,"India",replace_country=True,dry_run=True)
check("standard replacement preview reads all 40 rows and 10 companies",
      r["country"]=="India" and r["imported"]==40 and len(r["changes"]["added"])==10 and not r["errors"])
r=import_workbook(TMP/"data"/"India.xlsx",A.DB,"India",replace_country=True)
check("standard replacement commits the new India dataset",r["imported"]==40 and len(r["changes"]["added"])==10)

con=sqlite3.connect(A.DB); con.row_factory=sqlite3.Row
q=lambda sql,*a: con.execute(sql,a).fetchone()[0]
india=q("SELECT id FROM countries WHERE name='India'")
check("India contains exactly the new workbook rows",q("SELECT COUNT(*) FROM companies WHERE country_id=?",india)==10
      and q("SELECT COUNT(*) FROM contacts ct JOIN companies co ON co.id=ct.company_id WHERE co.country_id=?",india)==40)
emirates=con.execute("SELECT co.*,cn.name country FROM companies co JOIN countries cn ON cn.id=co.country_id WHERE co.country_id=? AND co.company_name='Emirates Logistics India Pvt Ltd'",(india,)).fetchone()
src=json.loads(emirates["source_data"])
check("City drives the company city while Head Office remains its own stored column",
      emirates["city"]=="Mumbai" and emirates["state"]=="Maharashtra" and src.get("Head Office")=="Mumbai" and src.get("City")=="Mumbai")
contact=con.execute("SELECT * FROM contacts WHERE company_id=? AND source_data LIKE '%Coimbatore%'",(emirates["id"],)).fetchone() or con.execute("SELECT * FROM contacts WHERE company_id=?",(emirates["id"],)).fetchone()
csrc=json.loads(contact["source_data"])
check("each contact row keeps its own City and State",csrc.get("City") and csrc.get("State"))
detail=build_company_detail(emirates,con.execute("SELECT * FROM contacts WHERE company_id=? ORDER BY id",(emirates["id"],)).fetchall(),lambda k:True)
general=next(s for s in detail["sections"] if s["id"]=="general")
location=next(g for g in general["groups"] if g["title"]=="Location")
keys=[f["key"] for f in location["fields"]]
check("General Information shows City and Head Office separately",keys[:4]==["country","state","city","x_headoffice"])
payment=next(s for s in detail["sections"] if s["id"]=="payment")
pfields=[f["key"] for f in payment["rows"][0]["fields"]]
check("Payment rows show City and State as separate fields","city" in pfields and "state" in pfields and "city_state" not in pfields)

con.execute("UPDATE users SET password_hash=? WHERE username='admin'",(generate_password_hash("pw"),)); con.commit()
adm=A.app.test_client(); adm.post("/login",data={"username":"admin","password":"pw"})
h=adm.get("/admin/imports").data.decode()
check("imports page treats India.xlsx as a normal source",'name="filename" value="India.xlsx">Preview import' in h and "Has its own mapped import below" not in h)
check("old India mapping panels are gone","India v2" not in h and "India Trial" not in h)
h=adm.get(f"/company/{emirates['id']}").data.decode()
check("company page shows the separate City and State columns and Head Office",
      '>City<' in h and '>State<' in h and '>Head Office<' in h and '>City and state<' not in h)
check("company page puts the Active badge before the company name",h.index('>Active<')<h.index('<h1>Emirates Logistics India Pvt Ltd</h1>'))
h=adm.get("/search",query_string={"q":"Emirates Logistics India"}).data.decode()
check("directory results put the Active badge before the agent name",h.index('>Active<')<h.index('class="result-name"'))
con.close()

passed=sum(ok for _,ok in results)
print(f"\n{passed}/{len(results)} passed  (temp copy: {TMP})")
sys.exit(0 if passed==len(results) else 1)
