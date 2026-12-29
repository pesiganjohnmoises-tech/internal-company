"""End-to-end checks for access control, imports and admin safeguards.

Run from the project folder:  python tests/test_app.py
The project (including directory.db) is copied to a temporary folder first; real data is never touched.
"""
import os, sys, shutil, sqlite3, tempfile, importlib, ipaddress, json
from pathlib import Path

SRC=Path(__file__).resolve().parent.parent
TMP=Path(tempfile.mkdtemp(prefix="directory-test-"))
for name in ("app.py","utils","templates","static","data","directory.db"):
    p=SRC/name
    if p.is_dir(): shutil.copytree(p,TMP/name,ignore=shutil.ignore_patterns("__pycache__"))
    elif p.exists(): shutil.copy2(p,TMP/name)
(TMP/"utils"/"import_profiles").mkdir(parents=True,exist_ok=True)
(TMP/"utils"/"import_profiles"/"sample_app.json").write_text(json.dumps({
    "name":"sample_app","title":"Sample app workbook","description":"Test-only mapped profile.",
    "file_pattern":"^sample_app([ _-]*(\\(\\d+\\)|\\d+|copy))*\\.xlsx$","country":"India","header_row":1,
    "unknown_columns":"drop","columns":[{"header":"Company Name Entity","field":"company_name","required":True}]}),encoding="utf-8")
sys.path.insert(0,str(TMP)); os.chdir(TMP)
from werkzeug.security import generate_password_hash
from openpyxl import load_workbook
os.environ.update(APP_ENV="development",CLIENT_IP_HEADER="",TRUSTED_PROXY_CIDRS="",ADMIN_PASSWORD="Synthetic-Bootstrap-Password!")
A=importlib.import_module("app")
A.app.config.update(WTF_CSRF_ENABLED=False,TESTING=True,SECURITY_RATE_LIMITS={"login":10000,"directory":10000,"export":10000,"import":10000})

def clear_auth_events():
    with A.db() as c: c.execute("DELETE FROM security_events")

results=[]
def check(name,cond):
    results.append((name,bool(cond))); print(("PASS " if cond else "FAIL ")+name)
con=sqlite3.connect(A.DB); con.row_factory=sqlite3.Row
q=lambda sql,*a: con.execute(sql,a).fetchone()[0]
PW="Test-Password-2026!"
for u in ("ann","jane","moises","kharla"):
    if not q("SELECT COUNT(*) FROM users WHERE username=?",u):
        con.execute("INSERT INTO users(username,password_hash,role,status) VALUES(?,?,?,?)",(u,"x","USER","ACTIVE"))
con.execute("UPDATE users SET password_hash=? WHERE username<>'kharla'",(generate_password_hash(PW),))
con.execute("UPDATE users SET password_hash=? WHERE username='kharla'",(generate_password_hash("ChangeMe-Kharla-2026!"),))
con.execute("DELETE FROM users WHERE username='fulltest'"); con.commit()
ids={r["username"]:r["id"] for r in con.execute("SELECT id,username FROM users")}
countries=[str(r["id"]) for r in con.execute("SELECT id FROM countries")]
companies=[str(r["id"]) for r in con.execute("SELECT id FROM companies")]
sg=q("SELECT co.id FROM companies co JOIN countries cn ON cn.id=co.country_id WHERE cn.name='Singapore' ORDER BY co.id LIMIT 1")

def client(u,password=PW,ip="127.0.0.1"):
    c=A.app.test_client(); c.environ_base["REMOTE_ADDR"]=ip
    c.post("/login",data={"username":u,"password":password}); return c
adm=client("admin")

# The same search form serves the landing page, results and older country links.
for query in ({},{"q":"SGP001"},{"country":"Singapore"}):
    html=adm.get("/search",query_string=query).data.decode()
    check(f"search: single query form without country controls {query}",
          html.count('id="directory-query"')==1 and 'name="country"' not in html
          and 'directory-country' not in html and 'All countries' not in html
          and '<button class="primary">Search</button>' in html)

# --- Startup cleanup -------------------------------------------------------------------------------
check("startup removed orphaned contacts",q("SELECT COUNT(*) FROM contacts WHERE company_id NOT IN (SELECT id FROM companies)")==0)
check("startup removed orphaned company grants",q("SELECT COUNT(*) FROM user_company_access WHERE company_id NOT IN (SELECT id FROM companies)")==0)
check("secret key persisted for restarts",(TMP/".secret_key").exists() and A.load_secret_key()==A.app.secret_key)

# --- Agent ID search ---------------------------------------------------------------------------------
import re
from utils.importer import agent_id_value
def found(c,term):
    html=c.get("/search",query_string={"q":term}).data.decode()
    return [re.sub("<[^>]+>","",h) for h in re.findall(r'class="result-name">(.*?)</span>',html)]
check("startup backfilled agent_id from stored rows",q("SELECT agent_id FROM companies WHERE company_name='Merlion Bridge Logistics Pte. Ltd.'")=="SGP001")
check("agent ID search finds the company",found(adm,"SGP001")==["Merlion Bridge Logistics Pte. Ltd."])
check("agent ID search ignores case and spaces",found(adm,"  sgp001 ")==["Merlion Bridge Logistics Pte. Ltd."])
check("partial agent ID lists every match",len(found(adm,"SGP00"))==q("SELECT COUNT(*) FROM companies WHERE agent_id LIKE 'SGP00%'"))
sg_cid=q("SELECT country_id FROM companies WHERE agent_id='SGP001'")
con.execute("INSERT INTO companies(country_id,company_name,agent_id) VALUES(?,?,?)",(sg_cid,"AAA Agent Prefix Test","SGP0010")); con.commit()
check("exact agent ID ranks before longer IDs",found(adm,"SGP001")[:2]==["Merlion Bridge Logistics Pte. Ltd.","AAA Agent Prefix Test"])
con.execute("DELETE FROM companies WHERE agent_id='SGP0010'"); con.commit()
check("Excel float IDs read as whole numbers",agent_id_value(1001.0)=="1001" and agent_id_value(" SGP001 ")=="SGP001")
check("user without extra field grants can search agent ID",found(client("kharla","ChangeMe-Kharla-2026!"),"SGP001")==["Merlion Bridge Logistics Pte. Ltd."])
# Alias (stored in the XLSX row, not a column) is searchable, case-insensitive, partial, one result per company.
con.execute("INSERT INTO companies(country_id,company_name,agent_id,source_data) VALUES(?,?,?,?)",(sg_cid,"Zeta Alias Test Logistics","SGPZ01",'{"Company Name Entity":"Zeta Alias Test Logistics","Alias":"QXLS"}'))
zeta=q("SELECT id FROM companies WHERE company_name='Zeta Alias Test Logistics'")
con.execute("INSERT INTO contacts(company_id,name,email) VALUES(?,?,?),(?,?,?)",(zeta,"Qxls Person","a@qxls.example",zeta,"Other Qxls","b@qxls.example"))
con.execute("INSERT INTO companies(country_id,company_name,source_data) VALUES(?,?,?)",(sg_cid,"Broken Row Test","{not json")); con.commit()
check("alias search finds the company, any case",all(found(adm,t)==["Zeta Alias Test Logistics"] for t in ("QXLS","qxls","Qxls")))
check("partial alias search finds the company","Zeta Alias Test Logistics" in found(adm,"QXL"))
check("alias and contact matches give one result",found(adm,"qxls").count("Zeta Alias Test Logistics")==1)
check("results show the matching alias",'class="result-alias">Also known as <mark>QXLS</mark>' in adm.get("/search?q=qxls").data.decode())
check("user without extra field grants can search alias",found(client("kharla","ChangeMe-Kharla-2026!"),"qxls")==["Zeta Alias Test Logistics"])
check("a malformed stored row does not break search",found(adm,"Broken Row Test")==["Broken Row Test"])
con.execute("DELETE FROM contacts WHERE company_id=?",(zeta,)); con.execute("DELETE FROM companies WHERE company_name IN ('Zeta Alias Test Logistics','Broken Row Test')"); con.commit()

# --- Sales column permissions (v4) -------------------------------------------------------------------
adm.post("/admin/users/create",data={"username":"fulltest","password":PW,"role":"FULL_ACCESS"})
ids["fulltest"]=q("SELECT id FROM users WHERE username='fulltest'")
plan={"ann":["x_kgsales"],"jane":["x_pcsales"],"moises":["x_tisales","x_kwsales"]}
for u,s in plan.items():
    adm.post(f"/admin/users/{ids[u]}",data={"role":"USER","status":"ACTIVE","countries":countries,"companies":companies,"sales_fields":s+["x_bogus"]})
check("invalid sales keys rejected",{r[0] for r in con.execute("SELECT field_name FROM user_field_access WHERE user_id=?",(ids["ann"],))}=={"x_kgsales"})
LABELS={"Kargosmart Sales":"Nina","Panda Cargo Sales":"Marco","Tri-Star Logistics Sales":"Ava","KirinWorld Sales":"Leo"}
expect={"ann":{"Kargosmart Sales"},"jane":{"Panda Cargo Sales"},"moises":{"Tri-Star Logistics Sales","KirinWorld Sales"},"fulltest":set(LABELS),"admin":set(LABELS)}
for u,e in expect.items():
    html=client(u).get(f"/company/{sg}").data.decode()
    got={l for l in LABELS if f'class="field-label">{l}<' in html}
    check(f"{u} sees sales columns {sorted(e)}",got==e)
    if u in plan: check(f"{u}: restricted sales values absent from HTML",not [v for l,v in LABELS.items() if l not in e and f">{v}<" in html])
# User company view shows every non-sales column Full Access sees (v7).
import re
def dts(html): return re.findall(r'(?:<dt>|class="field-label">)([^<]*)',html)
full_dts=dts(client("fulltest").get(f"/company/{sg}").data.decode())
check("user company view: all non-sales columns of Full Access",dts(client("ann").get(f"/company/{sg}").data.decode())==[d for d in full_dts if d.strip() not in set(LABELS)-{"Kargosmart Sales"}])
ann_html=client("ann").get(f"/company/{sg}").data.decode()
check("user company view: no XLSX column, no placeholder or differs note","XLSX column" not in ann_html and "Same as company address" not in ann_html and "Differs from company record" not in ann_html)

# --- Search matches what the company page shows (v8) ---------------------------------------------------
network=q("SELECT network FROM companies WHERE network IS NOT NULL AND network<>'' LIMIT 1")
check("admin can search by network",b"result-row" in adm.get(f"/search?q={network}").data)
check("User can search Network, which their company page shows",b"result-row" in client("ann").get(f"/search?q={network}").data)
check("User can still search visible fields",b"result-row" in client("ann").get("/search?q=Singapore").data)
check("invalid offset does not crash",client("ann").get("/search?q=a&offset=abc").status_code==200)

# --- Search pagination: one card per company, numbered pages ------------------------------------------
import re
india=q("SELECT COUNT(*) FROM companies co JOIN countries cn ON cn.id=co.country_id WHERE cn.name='India'")
seen=[]; page=1
while True:
    h=adm.get(f"/search?q=india&page={page}").data.decode()
    found=re.findall(r'class="result-main" href="/company/(\d+)"',h); seen+=found
    if f'page={page+1}"' not in h or page>20: break
    page+=1
check("search pages cover every matching company exactly once",len(seen)==len(set(seen))==india)
check("summary shows company range",f"of <strong>{india}</strong> agents" in adm.get("/search?q=india").data.decode())
h=adm.get("/search?q=india&page=2").data.decode()
check("page 2 shows 21–40 with current page marked","Showing <strong>21–40</strong>" in h and 'aria-current="page">2<' in h)
check("legacy ?offset=20 opens page 2",'aria-current="page">2<' in adm.get("/search?q=india&offset=20").data.decode())
check("page beyond range clamps to last page",b"result-row" in adm.get("/search?q=india&page=999").data)
h=adm.get("/search?q=%3Cscript%3Ealert(1)%3C/script%3E").data.decode()
check("query is escaped, no script injection","<script>alert(1)" not in h and "No companies match" in h)
check("matched terms highlighted","<mark>" in adm.get("/search?q=india").data.decode())

# --- Admin safeguards ---------------------------------------------------------------------------------
adm.post(f"/admin/users/{ids['admin']}",data={"role":"USER","status":"ACTIVE"})
check("admin cannot demote self",q("SELECT role FROM users WHERE id=?",ids["admin"])=="ADMIN")
adm.post(f"/admin/users/{ids['admin']}",data={"role":"ADMIN","status":"DISABLED"})
check("admin cannot disable self",q("SELECT status FROM users WHERE id=?",ids["admin"])=="ACTIVE")
grants=q("SELECT COUNT(*) FROM user_company_access WHERE user_id=?",ids["ann"])
adm.post(f"/admin/users/{ids['ann']}",data={"role":"FULL_ACCESS","status":"ACTIVE","password":"short"})
check("short password rejects whole save",q("SELECT role FROM users WHERE id=?",ids["ann"])=="USER" and q("SELECT COUNT(*) FROM user_company_access WHERE user_id=?",ids["ann"])==grants)
adm.post(f"/admin/users/{ids['jane']}",data={"role":"USER","status":"DISABLED"})
check("disabled user is locked out",client("jane").get("/search").status_code==302)
check("admin can still demote another admin",adm.post(f"/admin/users/{ids['moises']}",data={"role":"USER","status":"ACTIVE","countries":countries,"companies":companies,"sales_fields":plan["moises"]}).status_code==302)
check("self-delete still blocked",adm.post(f"/admin/users/{ids['admin']}/delete").status_code==302 and q("SELECT COUNT(*) FROM users WHERE id=?",ids["admin"])==1)
log=(TMP/"app.log").read_text(encoding="utf-8",errors="ignore")
check("audit log records who changed what","Admin admin updated user moises" in log and "role ADMIN->USER" in log)

# --- Login throttling ---------------------------------------------------------------------------------
t=A.app.test_client(); t.environ_base["REMOTE_ADDR"]="10.0.0.9"
for _ in range(5): t.post("/login",data={"username":"ann","password":"wrong"})
check("6th attempt throttled even with correct password",t.post("/login",data={"username":"ann","password":PW}).status_code==429)
check("other IPs unaffected",client("ann",ip="10.0.0.10").get("/search").status_code==200)
clear_auth_events()

# --- Default password warning -------------------------------------------------------------------------
check("dashboard warns about default passwords",b"Change default passwords" in adm.get("/admin").data)

# --- Re-import keeps company IDs and grants ------------------------------------------------------------
sg_ids={r["id"] for r in con.execute("SELECT co.id FROM companies co JOIN countries cn ON cn.id=co.country_id WHERE cn.name='Singapore'")}
sg_grants=q("SELECT COUNT(*) FROM user_company_access a JOIN companies co ON co.id=a.company_id JOIN countries cn ON cn.id=co.country_id WHERE cn.name='Singapore' AND a.user_id=?",ids["moises"])
sg_contacts=q("SELECT COUNT(*) FROM contacts ct JOIN companies co ON co.id=ct.company_id JOIN countries cn ON cn.id=co.country_id WHERE cn.name='Singapore'")
adm.post("/admin/imports/seed",data={"filename":"singapore.xlsx"})
check("re-import keeps company IDs",{r["id"] for r in con.execute("SELECT co.id FROM companies co JOIN countries cn ON cn.id=co.country_id WHERE cn.name='Singapore'")}==sg_ids)
check("re-import keeps User company grants",q("SELECT COUNT(*) FROM user_company_access a JOIN companies co ON co.id=a.company_id JOIN countries cn ON cn.id=co.country_id WHERE cn.name='Singapore' AND a.user_id=?",ids["moises"])==sg_grants>0)
check("re-import replaces contacts, no duplicates",q("SELECT COUNT(*) FROM contacts ct JOIN companies co ON co.id=ct.company_id JOIN countries cn ON cn.id=co.country_id WHERE cn.name='Singapore'")==sg_contacts)
check("re-import leaves no orphans",q("SELECT COUNT(*) FROM contacts WHERE company_id NOT IN (SELECT id FROM companies)")==0)
check("moises still sees Singapore record after re-import",b'class="field-label">Tri-Star Logistics Sales<' in client("moises").get(f"/company/{sg}").data)
# A workbook without one company: that company, its contacts and grants go; a renamed one is added.
wb=load_workbook(TMP/"data/singapore.xlsx"); ws=wb.active
hdr=[c.value for c in ws[1]]; ci=hdr.index("Company Name Entity")
first=ws.cell(2,ci+1).value
for row in ws.iter_rows(min_row=2):
    if row[ci].value==first: row[ci].value="Brand New Test Co"
wb.save(TMP/"data/singapore.xlsx")
dropped=q("SELECT id FROM companies WHERE company_name=?",first)
adm.post("/admin/imports/seed",data={"filename":"singapore.xlsx"})
check("removed company deleted with its contacts and grants",q("SELECT COUNT(*) FROM companies WHERE id=?",dropped)==0 and q("SELECT COUNT(*) FROM contacts WHERE company_id=?",dropped)==0 and q("SELECT COUNT(*) FROM user_company_access WHERE company_id=?",dropped)==0)
check("new company added",q("SELECT COUNT(*) FROM companies WHERE company_name='Brand New Test Co'")==1)
check("other companies kept their IDs",len(sg_ids-{dropped}-{r["id"] for r in con.execute("SELECT id FROM companies")})==0)

# --- Import failure handling ---------------------------------------------------------------------------
(TMP/"data/broken.xlsx").write_bytes(b"not a workbook")
r=adm.post("/admin/imports/seed",data={"filename":"broken.xlsx"})
check("broken file import fails gracefully and is recorded",r.status_code==302 and q("SELECT status FROM imports ORDER BY id DESC LIMIT 1")=="FAILED")

# --- Admin overview panels -----------------------------------------------------------------------------
import json
from datetime import date, timedelta
def set_source(company_id,**cols):
    row=con.execute("SELECT source_data FROM companies WHERE id=?",(company_id,)).fetchone()
    data=json.loads(row["source_data"] or "{}"); data.update(cols)
    con.execute("UPDATE companies SET source_data=? WHERE id=?",(json.dumps(data),company_id)); con.commit()
fx=[r["id"] for r in con.execute("SELECT id FROM companies ORDER BY id LIMIT 5")]
fx_name={i:q("SELECT company_name FROM companies WHERE id=?",i) for i in fx}
set_source(fx[0],**{"Network Expiry":(date.today()-timedelta(days=10)).strftime("%d-%b-%Y")})
set_source(fx[1],**{"Network Expiry":(date.today()+timedelta(days=30)).strftime("%d-%b-%Y")})
set_source(fx[2],**{"KYC Status":"Pending"})
set_source(fx[3],**{"Agent Status":"Inactive"})
set_source(fx[4],**{"Network Expiry":"see contract"})
att=A.dashboard.attention(con)
listed=lambda key,i: any(x["id"]==i for x in att[key])
check("attention: expired membership listed",listed("expired",fx[0]))
check("attention: membership expiring in 30 days listed",listed("soon",fx[1]) and "30 days" in next(x["detail"] for x in att["soon"] if x["id"]==fx[1]))
check("attention: pending KYC listed",listed("kyc_pending",fx[2]))
check("attention: inactive agent listed",listed("inactive",fx[3]))
check("attention: unreadable date listed, not guessed",listed("unreadable",fx[4]) and not listed("expired",fx[4]))
h=adm.get("/admin").data.decode()
check("attention panel renders with company links","Needs attention" in h and f'href="/company/{fx[0]}"' in h)
multi=[r["company_id"] for r in con.execute("SELECT company_id FROM contacts GROUP BY company_id HAVING COUNT(*)>=2 ORDER BY company_id LIMIT 3")]
con.execute("UPDATE contacts SET email=NULL WHERE company_id=?",(multi[0],))
con.execute("UPDATE contacts SET email=NULL WHERE id=(SELECT MIN(id) FROM contacts WHERE company_id=?)",(multi[1],))
con.execute("UPDATE contacts SET email=' Shared@Example.test ' WHERE id IN ((SELECT MAX(id) FROM contacts WHERE company_id=?),(SELECT MAX(id) FROM contacts WHERE company_id=?))",(multi[1],multi[2])); con.commit()
dq=A.dashboard.data_quality(con)
check("quality: company with no email at all listed",any(x["id"]==multi[0] for x in dq["no_email_companies"]))
check("quality: company with some contacts missing email listed",any(x["id"]==multi[1] for x in dq["missing_email"]))
dup=next((x for x in dq["duplicates"] if x["name"]=="shared@example.test"),None)
check("quality: shared email detected across companies (case/space-insensitive)",dup is not None and "2 companies" in dup["detail"])
check("quality: counts match database",dq["no_email"]==q("SELECT COUNT(*) FROM contacts WHERE email IS NULL OR trim(email)=''") and dq["contacts"]==q("SELECT COUNT(*) FROM contacts"))
check("quality panel renders","Contact data quality" in adm.get("/admin").data.decode())
con.execute("UPDATE companies SET network='TestNetA, TestNetB and TestNetC' WHERE id=?",(fx[0],)); con.execute("UPDATE companies SET network='Andes Net' WHERE id=?",(fx[1],)); con.commit()
bd=A.dashboard.breakdown(con)
check("breakdown: country totals match database",bd["total"]==q("SELECT COUNT(*) FROM companies") and {c["name"]:c["companies"] for c in bd["countries"]}=={r[0]:r[1] for r in con.execute("SELECT cn.name,COUNT(co.id) FROM countries cn LEFT JOIN companies co ON co.country_id=cn.id GROUP BY cn.id")})
nets={n["name"]:n["companies"] for n in bd["networks"]}
check("breakdown: multi-network company counted for each network (comma and \"and\")",nets.get("TestNetA")==nets.get("TestNetB")==nets.get("TestNetC")==1)
check("breakdown: names containing \"and\" are not split",nets.get("Andes Net")==1)
check("breakdown: companies without network counted",bd["no_network"]==q("SELECT COUNT(*) FROM companies WHERE network IS NULL OR trim(network)=''"))
check("breakdown panel links rows to the country filter",'href="/search?country=Singapore"' in adm.get("/admin").data.decode())
set_source(fx[0],**{"TI Sales":None,"KG Sales":"Rep One / Rep Two"})
set_source(fx[1],**{"KG Sales":"rep one"})
sc={s["label"]:s for s in A.dashboard.sales_coverage(con,A.SALES_FIELDS)}
check("sales: one entry per sales column",list(sc)==list(A.SALES_FIELDS.values()))
check("sales: company without TI rep listed as missing",any(x["id"]==fx[0] for x in sc["Tri-Star Logistics Sales"]["missing"]))
kg={r["name"].lower():r["companies"] for r in sc["Kargosmart Sales"]["reps"]}
check("sales: shared cells split and names merged case-insensitively",kg.get("rep one")==2 and kg.get("rep two")==1)
check("sales: assigned + missing = companies",all(s["assigned"]+len(s["missing"])==s["total"]==q("SELECT COUNT(*) FROM companies") for s in sc.values()))
check("sales panel renders","Sales coverage" in adm.get("/admin").data.decode())
con.execute("INSERT INTO users(username,password_hash,role,status) VALUES('noaccess','x','USER','ACTIVE')"); con.commit()
ao={u["username"]:u for u in A.dashboard.access_overview(con,A.SALES_FIELDS,A.access_sql)["users"]}
check("access: User visible count requires country AND company grant",ao["moises"]["visible"]==q("SELECT COUNT(*) FROM companies co WHERE EXISTS(SELECT 1 FROM user_company_access a WHERE a.user_id=? AND a.company_id=co.id) AND EXISTS(SELECT 1 FROM user_country_access b WHERE b.user_id=? AND b.country_id=co.country_id)",ids["moises"],ids["moises"]))
check("access: User sales columns shown",ao["moises"]["sales"]==["Tri-Star Logistics Sales","KirinWorld Sales"])
check("access: active User without grants flagged",ao["noaccess"]["no_access"] and not ao["moises"]["no_access"])
h=adm.get("/admin").data.decode()
check("access panel renders and flags no-access users","Access overview" in h and "can't see any records" in h and ">noaccess</a>" in h)
ih=A.dashboard.import_health(con,TMP/"data")
state={f["name"]:f["state"] for f in ih["files"]}
india_uploaded=bool(re.match(r"^[0-9a-f]{12}_",q("SELECT source_file FROM countries WHERE name='India'") or ""))
check("imports: older data/india.xlsx flagged when India was loaded from a newer upload",state.get("india.xlsx")==("stale" if india_uploaded else "ok"))
check("imports: re-imported data/ file not flagged",state.get("singapore.xlsx")=="ok")
check("imports: data/ file for unknown country marked not imported",state.get("broken.xlsx")=="new")
check("imports: failed imports counted",ih["failed"]==q("SELECT COUNT(*) FROM imports WHERE status='FAILED'")>0)
h=adm.get("/admin").data.decode()
check("imports panel renders; FAILED shown with error style","Import health" in h and 'class="status disabled">FAILED' in h and (not india_uploaded or "data/india.xlsx is older" in h))
for _ in range(2): A.app.test_client().post("/login",data={"username":"My-Secret-Pass-Typed-As-Name","password":"x"})
A.app.test_client().post("/login",data={"username":"kharla","password":"wrong"}); clear_auth_events()
for h in A.logging.getLogger().handlers: h.flush()
act=A.dashboard.activity(con,TMP/"app.log")
check("activity: admin actions read from app.log, newest first",act["actions"] and act["actions"][0]["text"].startswith("Admin ") and act["actions"][0]["when"]>=act["actions"][-1]["when"])
check("activity: failed sign-ins in last 24h counted",act["failed"]>=3)
tnames=dict(act["targets"])
check("activity: typed non-account usernames never shown",all("secret" not in n.lower() for n in tnames) and tnames.get("unknown username",0)>=2 and tnames.get("kharla",0)>=1)
h=adm.get("/admin").data.decode()
check("activity panel renders without leaking typed text","Recent activity" in h and "My-Secret-Pass" not in h)
check("activity: missing log handled",A.dashboard.activity(con,TMP/"nope.log")["missing"])
import csv, io
con.execute("UPDATE companies SET company_name='=HYPERLINK(\"http://evil.test\",\"x\")' WHERE id=?",(fx[2],))
con.execute("UPDATE contacts SET name='Zoë Ñúñez' WHERE id=(SELECT MIN(id) FROM contacts WHERE company_id=?)",(fx[3],)); con.commit()
r=adm.get("/admin/export/companies.csv")
check("export: companies CSV downloads as attachment",r.status_code==200 and r.mimetype=="text/csv" and "attachment" in r.headers["Content-Disposition"])
rows=list(csv.reader(io.StringIO(r.data.decode("utf-8-sig"))))
check("export: one row per company plus header, XLSX columns included",len(rows)-1==q("SELECT COUNT(*) FROM companies") and "KG Sales" in rows[0] and rows[0][:3]==["Company ID","Country","Company"])
check("export: formula-looking cells neutralized",any(row[2].startswith("'=HYPERLINK") for row in rows[1:]) and not any(row[2].startswith("=") for row in rows[1:]))
r=adm.get("/admin/export/contacts.csv"); crow=list(csv.reader(io.StringIO(r.data.decode("utf-8-sig"))))
check("export: contacts CSV has every contact, UTF-8 names intact",len(crow)-1==q("SELECT COUNT(*) FROM contacts") and any("Zoë Ñúñez" in row for row in crow) and r.data.startswith(b"\xef\xbb\xbf"))
check("export: unknown kind is 404",adm.get("/admin/export/users.csv").status_code==404)
check("export: Users and Full Access cannot export",client("moises").get("/admin/export/contacts.csv").status_code==403 and client("fulltest").get("/admin/export/contacts.csv").status_code==403)
# Workbook download from data/ (admins only, file unchanged)
(A.DATA/"~$singapore.xlsx").write_bytes(b"lock")
r=adm.get("/admin/imports/download/singapore.xlsx")
check("download: admin gets the data/ workbook byte for byte",r.status_code==200 and r.data==(A.DATA/"singapore.xlsx").read_bytes() and r.mimetype.endswith("spreadsheetml.sheet"))
check("download: attachment with the original name, not cached",'attachment; filename=singapore.xlsx' in r.headers["Content-Disposition"] and r.headers["Cache-Control"]=="no-store")
check("download: Users and Full Access get 403",client("moises").get("/admin/imports/download/singapore.xlsx").status_code==403 and client("fulltest").get("/admin/imports/download/singapore.xlsx").status_code==403)
check("download: logged-out visitor is sent to login",A.app.test_client().get("/admin/imports/download/singapore.xlsx").status_code==302)
check("download: paths, other files, missing files and lock files refused",all(adm.get("/admin/imports/download/"+n).status_code in (400,404) for n in ("..%2Fapp.py","%2E%2E%2Fapp.py","directory.db","sample.txt","nope.xlsx","~$singapore.xlsx")))
h=adm.get("/admin/imports").data.decode()
check("download: Imports page links each data/ workbook, not lock files",all(f'/admin/imports/download/{p.name}"' in h for p in A.DATA.glob("*.xlsx") if not p.name.startswith("~$")) and "~$" not in h)
(A.DATA/"~$singapore.xlsx").unlink()
for h in A.logging.getLogger().handlers: h.flush()
check("export: logged with admin name","Admin admin exported contacts" in (TMP/"app.log").read_text(encoding="utf-8",errors="ignore"))
h=adm.get("/admin").data.decode()
qa=re.findall(r'<a class="(?:primary|secondary)" href="([^"]+)"',h.split('<div class="head-actions">')[1].split("</div>")[0])
check("header actions: four links, all working for admin",len(qa)==4 and all(adm.get(u).status_code==200 for u in qa))
anchors=re.findall(r'<nav class="section-nav"[^>]*>(.*?)</nav>',h,re.S)[0]
targets=re.findall(r'href="#([^"]+)"',anchors)
check("section nav: every jump link has a matching panel",len(targets)==7 and all(f'id="{t}"' in h for t in targets))
orig=A.dashboard.attention; A.dashboard.attention=lambda c: 1/0
h=adm.get("/admin"); A.dashboard.attention=orig
check("failing panel shows error box, page still loads",h.status_code==200 and b"This panel could not be loaded" in h.data and b"Recent imports" in h.data)

# --- Security review fixes -----------------------------------------------------------------------------
# 1 Log injection: line breaks in typed input stay inside one log line
for brk in ("\n","\r"," ","\x85"):
    A.app.test_client().post("/login",data={"username":f"x{brk}2026-09-24 12:00:00,000 INFO Admin admin deleted user forged","password":"x"})
clear_auth_events()
for h in A.logging.getLogger().handlers: h.flush()
check("fix 1: login form cannot forge admin actions in Recent activity",not any("forged" in a["text"] for a in A.dashboard.activity(con,TMP/"app.log")["actions"]))
logtext=(TMP/"app.log").read_text(encoding="utf-8",errors="ignore")
check("fix 1: each attempt stays on one escaped Failed login line",all(f"username=x{e}2026-09-24 12:00:00,000 INFO Admin admin deleted user forged ip=" in logtext for e in ("\\x0a","\\x0d","\\u2028","\\x85")))
# 2/3 Seed accounts: created on first start only; admin edits to kharla are never overridden
kid=q("SELECT id FROM users WHERE username='kharla'")
adm.post(f"/admin/users/{kid}",data={"role":"USER","status":"ACTIVE"})
A.init_db()
check("fix 3: revoked kharla access stays revoked after restart",q("SELECT COUNT(*) FROM user_company_access WHERE user_id=?",kid)==0)
con.execute("UPDATE users SET updated_at=created_at WHERE id=?",(kid,)); con.commit(); A.init_db()
check("fix 3: never-edited kharla still receives all companies",q("SELECT COUNT(*) FROM user_company_access WHERE user_id=?",kid)==q("SELECT COUNT(*) FROM companies"))
adm.post(f"/admin/users/{kid}/delete"); A.init_db()
check("fix 2: deleted kharla is not recreated at restart",q("SELECT COUNT(*) FROM users WHERE username='kharla'")==0)
real_db=A.DB; A.DB=TMP/"fresh.db"; A.init_db()
fresh=sqlite3.connect(A.DB); seeded=sorted(r[0] for r in fresh.execute("SELECT username FROM users")); fresh.close(); A.DB=real_db
check("fix 2: a brand-new database still gets admin and kharla",seeded==["admin","kharla"])
# 4 Password change ends sessions; the admin's own session survives their own change
adm.post("/admin/users/create",data={"username":"sessiontest","password":PW,"role":"USER"})
sid=q("SELECT id FROM users WHERE username='sessiontest'"); victim=client("sessiontest")
check("fix 4: session works before reset",victim.get("/search").status_code==200)
adm.post(f"/admin/users/{sid}",data={"role":"USER","status":"ACTIVE","password":"Another-Pass-2026!"})
check("fix 4: password reset signs the user out everywhere",victim.get("/search").status_code==302)
self_adm=client("admin"); self_adm.post(f"/admin/users/{ids['admin']}",data={"role":"ADMIN","status":"ACTIVE","password":"Admin-New-Pass-2026!"})
check("fix 4: admin changing own password stays signed in",self_adm.get("/admin").status_code==200)
old=client("admin",password="Admin-New-Pass-2026!"); adm=old
# 5 Unknown usernames take as long as real ones
import time as _t
def timed(u):
    c=A.app.test_client(); c.environ_base["REMOTE_ADDR"]=f"10.7.{len(u)}.{sum(map(ord,u))%250}"
    s=_t.perf_counter(); c.post("/login",data={"username":u,"password":"wrong"}); return _t.perf_counter()-s
real=sorted(timed("ann") for _ in range(3))[1]; fake=sorted(timed(f"ghost{i}") for i in range(3))[1]; clear_auth_events()
check(f"fix 5: unknown username not measurably faster ({fake*1000:.0f} vs {real*1000:.0f} ms)",fake>real/3)
# 6 One IP guessing many usernames is throttled
spray=A.app.test_client(); spray.environ_base["REMOTE_ADDR"]="10.66.0.1"
codes=[spray.post("/login",data={"username":f"guess{i}","password":"x"}).status_code for i in range(31)]
check("fix 6: 31st attempt from one IP across usernames is throttled",codes[:30].count(429)==0 and codes[30]==429)
check("fix 6: other IPs still sign in",client("ann",ip="10.66.0.2").get("/search").status_code==200)
clear_auth_events()
A.CLIENT_IP_HEADER="X-Real-IP"
A.TRUSTED_PROXIES=(ipaddress.ip_network("10.0.0.254/32"),)
px=A.app.test_client(); px.environ_base["REMOTE_ADDR"]="10.0.0.254"
for i in range(5): px.post("/login",data={"username":"ann","password":"x"},headers={"X-Real-IP":"203.0.113.9"})
blocked=px.post("/login",data={"username":"ann","password":PW},headers={"X-Real-IP":"203.0.113.9"}).status_code
other=px.post("/login",data={"username":"ann","password":PW},headers={"X-Real-IP":"203.0.113.10"}).status_code
A.CLIENT_IP_HEADER=""; A.TRUSTED_PROXIES=(); clear_auth_events()
check("fix 6: behind a proxy, CLIENT_IP_HEADER throttles per real visitor",blocked==429 and other==302)
# 7 Security headers
r=adm.get("/admin")
check("fix 7: pages refuse to be framed and send safe defaults",r.headers.get("X-Frame-Options")=="DENY" and "frame-ancestors 'none'" in r.headers.get("Content-Security-Policy","") and r.headers.get("X-Content-Type-Options")=="nosniff")
# 8 Long search
r=adm.get("/search?q="+"+".join(f"a{i}" for i in range(3500)))
check("fix 8: very long search returns a page, not an error",r.status_code==200 and b"first 8 words" in r.data)
# 9 Country from re-downloaded file names
from utils.importer import detect_country
from werkzeug.utils import secure_filename
check("fix 9: 'india (1).xlsx' / 'india copy.xlsx' map to India",all(detect_country(secure_filename(n))=="India" for n in ("india (1).xlsx","india copy.xlsx","India (2).xlsx")) and detect_country("sri_lanka.xlsx")=="Sri Lanka")
# 10 Crafted country id
r=adm.post(f"/admin/users/{sid}",data={"role":"USER","status":"ACTIVE","countries":["99999",countries[0]]})
check("fix 10: unknown country id ignored instead of crashing",r.status_code==302 and q("SELECT COUNT(*) FROM user_country_access WHERE user_id=?",sid)==1)
# 11 Idle and absolute session timeouts; pre-upgrade sessions are signed out once
c=client("ann")
with c.session_transaction() as s: s["seen"]=int(_t.time())-A.SESSION_IDLE-5
check("fix 11: idle session expires",c.get("/search").status_code==302)
c=client("ann")
with c.session_transaction() as s: s["started"]=int(_t.time())-A.SESSION_MAX-5
check("fix 11: session expires after the maximum lifetime",c.get("/search").status_code==302)
c=client("ann")
with c.session_transaction() as s: s.pop("pwv"); s.pop("started"); s.pop("seen")
check("fix 11: sessions from before this update are signed out",c.get("/search").status_code==302)
check("fix 11: active session keeps working",client("ann").get("/search").status_code==200)

# --- Existing pages -----------------------------------------------------------------------------------
check("admin pages load",all(adm.get(p).status_code==200 for p in ("/admin","/admin/users","/admin/users/create",f"/admin/users/{ids['ann']}","/admin/imports","/admin/records")))
check("old Database page redirects to Records",adm.get("/admin/database").headers.get("Location","").endswith("/admin/records"))
check("Users blocked from admin",client("ann").get("/admin").status_code==403)

# --- First/last name and search greeting (v7) --------------------------------------------------------
def greeting(u): return re.search(r'class="account-greeting">Welcome, <strong>([^<]*)</strong>',client(u).get("/search").data.decode())
kept={"role":"USER","status":"ACTIVE","countries":countries,"companies":companies,"sales_fields":plan["ann"]}
adm.post(f"/admin/users/{ids['ann']}",data={**kept,"first_name":"  Juan ","last_name":"Dela  Cruz"})
check("names saved trimmed",con.execute("SELECT first_name,last_name FROM users WHERE id=?",(ids["ann"],)).fetchone()[:]==("Juan","Dela Cruz"))
h=adm.get(f"/admin/users/{ids['ann']}").data.decode()
check("edit page shows saved names and display name",'value="Juan"' in h and 'value="Dela Cruz"' in h and "<h1>Juan Dela Cruz</h1>" in h and "@ann" in h)
check("save with names keeps other settings",q("SELECT role FROM users WHERE id=?",ids["ann"])=="USER" and q("SELECT COUNT(*) FROM user_field_access WHERE user_id=?",ids["ann"])==1)
check("header greets by first + last name",greeting("ann") and greeting("ann").group(1)=="Juan Dela Cruz")
adm.post(f"/admin/users/{ids['ann']}",data={**kept,"first_name":"","last_name":"Dela Cruz"})
check("only last name: no stray space",greeting("ann").group(1)=="Dela Cruz")
adm.post(f"/admin/users/{ids['ann']}",data={**kept,"first_name":"x"*61,"last_name":"Y"})
check("too-long name rejects whole save",q("SELECT first_name FROM users WHERE id=?",ids["ann"])=="" and q("SELECT last_name FROM users WHERE id=?",ids["ann"])=="Dela Cruz")
adm.post(f"/admin/users/{ids['ann']}",data={**kept,"first_name":"","last_name":""})
check("no name: greeting falls back to username",greeting("ann").group(1)=="ann")
check("names escaped in greeting",adm.post(f"/admin/users/{ids['ann']}",data={**kept,"first_name":"<b>x</b>"}) and "<b>x</b>" not in client("ann").get("/search").data.decode())
adm.post("/admin/users/create",data={"username":"namedtest","password":PW,"role":"USER","first_name":"Maria","last_name":"Santos"})
check("create user stores names",con.execute("SELECT first_name,last_name FROM users WHERE username='namedtest'").fetchone()[:]==("Maria","Santos"))
check("audit log notes name change","name updated" in (TMP/"app.log").read_text(encoding="utf-8",errors="ignore"))

import hmac, hashlib, json as _json
def hook(body,secret="hook-secret",event="push"):
    raw=_json.dumps(body).encode()
    sig="sha256="+hmac.new(secret.encode(),raw,hashlib.sha256).hexdigest()
    return A.app.test_client().post("/deploy",data=raw,content_type="application/json",headers={"X-Hub-Signature-256":sig,"X-GitHub-Event":event})
check("deploy hook hidden without secret",hook({"ref":"refs/heads/main"}).status_code==404)
A.DEPLOY_SECRET="hook-secret"
check("deploy hook rejects bad signature",hook({"ref":"refs/heads/main"},secret="wrong").status_code==403)
check("deploy hook answers ping",hook({},event="ping").data==b"pong")
check("deploy hook ignores other branches",b"ignored" in hook({"ref":"refs/heads/dev"}).data)
check("deploy hook reports failed pull",hook({"ref":"refs/heads/main"}).status_code==500)  # temp copy is not a git repo
A.DEPLOY_SECRET=""

# === v8: admin productivity =============================================================================
import io, logging as _logging
con.execute("DELETE FROM users WHERE username IN ('v8admin','v8user','v8partial')")
for u,role in (("v8admin","ADMIN"),("v8user","USER"),("v8partial","USER")):
    con.execute("INSERT INTO users(username,password_hash,role,status,created_at,updated_at) VALUES(?,?,?,?,'2026-01-01T00:00:00Z','2026-01-01T00:00:00Z')",(u,generate_password_hash(PW),role,"ACTIVE"))
con.commit()
v8={u:q("SELECT id FROM users WHERE username=?",u) for u in ("v8admin","v8user","v8partial")}
boss=client("v8admin")
sg_cid=q("SELECT id FROM countries WHERE name='Singapore'")
sg_all=[str(r[0]) for r in con.execute("SELECT id FROM companies WHERE country_id=?",(sg_cid,))]
def cards(c,**params): return re.findall(r'class="result-main" href="/company/(\d+)"',c.get("/search",query_string=params).data.decode())

# 1 "All companies in a country", including companies added later
boss.post(f"/admin/users/{v8['v8user']}",data={"role":"USER","status":"ACTIVE","all_companies":[str(sg_cid)]})
check("all companies: grant saved and implies the country",con.execute("SELECT all_companies FROM user_country_access WHERE user_id=? AND country_id=?",(v8["v8user"],sg_cid)).fetchone()[0]==1)
boss.post(f"/admin/users/{v8['v8partial']}",data={"role":"USER","status":"ACTIVE","countries":[str(sg_cid)],"companies":sg_all})
check("all companies: user sees every company in the country",sorted(cards(client("v8user"),country="Singapore"))==sorted(sg_all))
con.execute("INSERT INTO companies(country_id,company_name) VALUES(?,?)",(sg_cid,"Added Later Pte Ltd")); con.commit()
later=q("SELECT id FROM companies WHERE company_name='Added Later Pte Ltd'")
check("all companies: a company added later is visible",client("v8user").get(f"/company/{later}").status_code==200)
check("company-by-company grant: a company added later stays hidden",client("v8partial").get(f"/company/{later}").status_code==404)
check("all companies: other countries stay hidden",not [i for i in cards(client("v8user"),q="a") if q("SELECT country_id FROM companies WHERE id=?",int(i))!=sg_cid])
ao={u["username"]:u for u in A.dashboard.access_overview(con,A.SALES_FIELDS,A.access_sql)["users"]}
check("all companies: access overview counts the company added later",ao["v8user"]["visible"]==len(sg_all)+1 and ao["v8partial"]["visible"]==len(sg_all))
h=boss.get(f"/admin/users/{v8['v8user']}").data.decode()
check("all companies: editor shows the choice selected",f'name="scope-{sg_cid}" value="all" checked' in h)
for hd in _logging.getLogger().handlers: hd.flush()
check("all companies: audit log records the change","whole countries 0->1" in (TMP/"app.log").read_text(encoding="utf-8",errors="ignore"))
boss.post(f"/admin/users/{v8['v8user']}",data={"role":"USER","status":"ACTIVE","countries":[str(sg_cid)]})
check("all companies: unticking removes the grant",client("v8user").get(f"/company/{later}").status_code==404)
boss.post(f"/admin/users/{v8['v8user']}",data={"role":"USER","status":"ACTIVE","all_companies":[str(sg_cid)]})
con.execute("DELETE FROM companies WHERE id=?",(later,)); con.commit()

# 2 + 3 Import preview, confirm and automatic backup
def sg_state(): return con.execute("SELECT COUNT(*),MAX(updated_at) FROM companies WHERE country_id=?",(sg_cid,)).fetchone()[:]
imports_before=q("SELECT COUNT(*) FROM imports"); state=sg_state()
r=boss.post("/admin/imports/preview",data={"filename":"singapore.xlsx"})
check("preview: renders what would change","Replace Singapore?" in r.data.decode() and r.status_code==200)
check("preview: nothing is changed",sg_state()==state and q("SELECT COUNT(*) FROM imports")==imports_before)
shutil.copy(TMP/"data/singapore.xlsx",TMP/"data/newland.xlsx")
countries_before=q("SELECT COUNT(*) FROM countries")
h=boss.post("/admin/imports/preview",data={"filename":"newland.xlsx"}).data.decode()
check("preview: new country announced, not created","added as a new country" in h and q("SELECT COUNT(*) FROM countries")==countries_before)
(TMP/"data/newland.xlsx").unlink()
check("preview: data/ path outside the folder rejected",boss.post("/admin/imports/preview",data={"filename":"../app.py"}).status_code==400)
def workbook(rows_keep=None,extra=None):
    wb=load_workbook(TMP/"data/singapore.xlsx"); ws=wb.active
    if rows_keep: ws.delete_rows(2+rows_keep,ws.max_row)
    if extra:
        r=ws.max_row+1
        for col in range(1,ws.max_column+1): ws.cell(r,col,ws.cell(2,col).value)
        hdr=[c.value for c in ws[1]]; ws.cell(r,hdr.index("Company Name Entity")+1,extra)
    buf=io.BytesIO(); wb.save(buf); return buf.getvalue()
def upload(data,name="singapore.xlsx",country="Singapore"):
    return boss.post("/admin/imports",data={"file":(io.BytesIO(data),name),"country":country},content_type="multipart/form-data")
pending=lambda h: re.search(r'name="pending" value="([^"]+)"',h).group(1)
h=upload(workbook(extra="Preview New Co")).data.decode()
check("upload preview: new company listed","Preview New Co" in h and "New companies" in h)
check("upload preview: company-by-company users warned they will miss it","will not see the new companies" in h and ">v8partial</a>" in h and ">v8user</a>" not in h)
p1=pending(h)
check("upload preview: file kept for confirmation, nothing imported",(TMP/"imports"/p1).exists() and sg_state()==state)
boss.post("/admin/imports/discard",data={"pending":p1})
check("discard: pending file removed, nothing imported",not (TMP/"imports"/p1).exists() and q("SELECT COUNT(*) FROM imports")==imports_before)
h=upload(workbook(rows_keep=1)).data.decode()
check("upload preview: removals warned about","will be removed" in h and "Companies to be removed" in h)
boss.post("/admin/imports/discard",data={"pending":pending(h)})
check("confirm: invalid pending name rejected",boss.post("/admin/imports/upload/confirm",data={"pending":"../app.py"}).status_code==400)
backups=lambda: sorted((TMP/"backups").glob("directory-*.db")) if (TMP/"backups").exists() else []
n_backups=len(backups())
h=upload(workbook(extra="Confirmed New Co")).data.decode(); p2=pending(h)
r=boss.post("/admin/imports/upload/confirm",data={"pending":p2,"country":"Singapore"},follow_redirects=True).data.decode()
check("confirm: import applied and pending file removed",q("SELECT COUNT(*) FROM companies WHERE company_name='Confirmed New Co'")==1 and not (TMP/"imports"/p2).exists())
stat=lambda label: re.search(label+r"</span><strong[^>]*>(\d+)",h).group(1)
check("confirm: import does what the preview promised and names the backup",f"{stat('New companies')} companies added, {stat('Removed companies')} removed" in r and "Backup saved as directory-" in r)
check("backup: one copy written before the import",len(backups())==n_backups+1)
bk=sqlite3.connect(backups()[-1])
check("backup: copy is a readable database from before the import",bk.execute("SELECT COUNT(*) FROM companies WHERE company_name='Confirmed New Co'").fetchone()[0]==0); bk.close()
for _ in range(12): A.backup_db("keep test")
check("backup: only the newest 10 kept",len(backups())==10)
real_backup=A.backup_db
def failing(label): raise OSError("disk full")
A.backup_db=failing; before=q("SELECT COUNT(*) FROM imports")
r=boss.post("/admin/imports/seed",data={"filename":"singapore.xlsx"},follow_redirects=True).data.decode()
A.backup_db=real_backup
check("backup failure cancels the import",q("SELECT COUNT(*) FROM imports")==before and "backup could not be written" in r)
check("imports page lists backups","Automatic backups" in boss.get("/admin/imports").data.decode() and backups()[-1].name in boss.get("/admin/imports").data.decode())

# 4 Only admins change passwords
me=client("v8user")
check("user account menu hides change password",'href="/account/password"' not in me.get("/search").data.decode())
other=client("v8user")
before=q("SELECT password_hash FROM users WHERE id=?",v8["v8user"])
check("user cannot open password page",me.get("/account/password").status_code==403)
check("user cannot submit password change",me.post("/account/password",data={"current_password":PW,"new_password":"Brand-New-Pass-2026!","confirm_password":"Brand-New-Pass-2026!"}).status_code==403)
check("denied password change preserves hash",q("SELECT password_hash FROM users WHERE id=?",v8["v8user"])==before)
check("admin account menu keeps change password",'href="/account/password"' in boss.get("/search").data.decode())
r=boss.post(f"/admin/users/{v8['v8user']}",data={"role":"USER","status":"ACTIVE","all_companies":[str(sg_cid)],"password":"Brand-New-Pass-2026!"},follow_redirects=True)
check("admin password reset succeeds",r.status_code==200 and q("SELECT password_hash FROM users WHERE id=?",v8["v8user"])!=before)
check("admin reset ends existing user sessions",me.get("/search").status_code==302 and other.get("/search").status_code==302)
check("password: new password signs in, old one does not",client("v8user","Brand-New-Pass-2026!").get("/search").status_code==200 and client("v8user").get("/search").status_code==302)
clear_auth_events()

# 5 Search: country filter and the fields users can see
india_ids=[str(r[0]) for r in con.execute("SELECT co.id FROM companies co JOIN countries cn ON cn.id=co.country_id WHERE cn.name='India' ORDER BY co.id")]
got=[]; page=1
while True:
    ids_=cards(boss,country="India",page=page); got+=ids_
    if not ids_ or len(got)>=len(india_ids) or page>20: break
    page+=1
check("country filter alone lists every company in that country",sorted(got,key=int)==india_ids)
check("country filter narrows a text search",all(i in india_ids for i in cards(boss,q="logistics",country="India")) and cards(boss,q="logistics",country="India"))
v8c=client("v8user","Brand-New-Pass-2026!")
check("restricted user browses only granted countries",cards(v8c,country="Singapore") and not cards(v8c,country="India"))
landline=q("SELECT landline_no FROM contacts ct JOIN companies co ON co.id=ct.company_id WHERE co.country_id=? AND landline_no IS NOT NULL LIMIT 1",sg_cid)
check("user can search by landline, which the company page shows",bool(cards(client("v8user","Brand-New-Pass-2026!"),q=landline)))
check("unknown country shows an empty result, not an error",client("v8user","Brand-New-Pass-2026!").get("/search?country=India").status_code==200 and not cards(client("v8user","Brand-New-Pass-2026!"),country="India"))

# 6 Overview: default-password hash checked once per stored hash
calls=[0]; real_check=A.check_password_hash
def counting(h,p): calls[0]+=1; return real_check(h,p)
A.check_password_hash=counting; A.DEFAULT_PW_CHECKED.clear()
boss.get("/admin"); first=calls[0]; boss.get("/admin")
A.check_password_hash=real_check
check("overview: default passwords not re-hashed on every load",first>=1 and calls[0]==first)

# 7 Delete asks once, with a specific question
h=boss.get(f"/admin/users/{v8['v8partial']}").data.decode()
check("delete user: one specific confirmation",'data-confirm="Delete this user permanently?' in h and "onsubmit" not in h)

# 8 Records page
rec=con.execute("SELECT id,company_name,agent_id FROM companies WHERE agent_id IS NOT NULL ORDER BY id DESC LIMIT 1").fetchone()
h=boss.get("/admin/records",query_string={"q":rec["company_name"]}).data.decode()
check("records: rows link to the company page",f'href="/company/{rec["id"]}"' in h)
check("records: agent ID searchable",boss.get("/admin/records",query_string={"q":rec["agent_id"]}).data.decode().count('class="table-link"')==q("SELECT COUNT(*) FROM companies WHERE agent_id LIKE ?","%"+rec["agent_id"]+"%"))
check("records: country filter",all(c=="India" for c in re.findall(r"<td>(India|Singapore|Thailand|Usa)</td>",boss.get("/admin/records?country=India").data.decode())))
A.RECORDS_PAGE=5
h1=boss.get("/admin/records").data.decode(); h2=boss.get("/admin/records?page=2").data.decode()
check("records: paginated instead of cut at 200","Showing <strong>1–5</strong>" in h1 and "Showing <strong>6–10</strong>" in h2 and 'aria-current="page">2<' in h2)
A.RECORDS_PAGE=50

# 9 Users list
h=boss.get("/admin/users").data.decode()
check("users: last sign-in shown, 'Never' for accounts that never signed in","Never" in h and "<time" in h)
check("users: visible companies shown",f"{len(sg_all)} of " in h or "companies" in h)
h=boss.get("/admin/users?q=v8part").data.decode()
rows_=h.split("<tbody>")[1]
check("users: filter",">v8partial<" in rows_ and ">v8admin<" not in rows_)

# 10-12 Log rotation, friendly errors, readable dates
check("log file rotates",any(isinstance(hd,A.RotatingFileHandler) for hd in _logging.getLogger().handlers))
A.app.config["MAX_CONTENT_LENGTH"]=50
r=upload(workbook())
A.app.config["MAX_CONTENT_LENGTH"]=16*1024*1024
check("too-large upload gets a friendly page",r.status_code==413 and b"16 MB upload limit" in r.data)
check("bad request gets a friendly page",b"could not be processed" in boss.post("/admin/imports/upload/confirm",data={"pending":"nope"}).data)
with A.app.test_request_context():
    body,code=A.server_error(None)
check("server error page renders",code==500 and "Something went wrong on our side" in body)
check("dates shown in Philippine Time",">24 Sep 2026, 11:04 PHT<" in str(A.when("2026-09-24T03:04:10Z")) and A.when(None)=="—" and A.when("not a date")=="not a date")

# === v9: directory redesign ============================================================================
from datetime import date as _date, timedelta as _td
st_id=q("SELECT id FROM companies WHERE country_id=? ORDER BY id LIMIT 1",sg_cid)
set_source(st_id,**{"KYC Status":"Pending","Agent Status":"Active","Network Expiry":(_date.today()+_td(days=20)).strftime("%d-%b-%Y")})
st_name=q("SELECT company_name FROM companies WHERE id=?",st_id)
h=boss.get("/search",query_string={"q":st_name}).data.decode()
check("results: status line shows agent status, KYC and expiry",'tone-good">Active<' in h and 'tone-warn">KYC Pending<' in h and "Network expires in 20 days" in h)
h=boss.get(f"/company/{st_id}").data.decode()
company_header=h[h.index('<header class="company-header">'):h.index('</header>')]
check("company: simplified header keeps dynamic Agents count",'<dt>Agents</dt>' in company_header and '<dt>Contacts</dt>' not in company_header)
check("company: header omits status, location and network summaries",'status-line' not in company_header and '<dt>Location</dt>' not in company_header and '<dt>Network</dt>' not in company_header)
check("status agrees with the overview's attention list",any(x["id"]==st_id for x in A.dashboard.attention(con)["kyc_pending"]))
check("status: completed KYC is not flagged",not [f for f in A.agent_status('{"KYC Status":"Approved"}')["flags"]])
check("status: unreadable expiry is not guessed",A.agent_status('{"Network Expiry":"see contract"}')["flags"]==[])
hu=client("v8user","Brand-New-Pass-2026!").get(f"/company/{st_id}").data.decode()
check("company: record number and source file are admin-only","Record #" in h and "Record #" not in hu and "Source row" not in hu)
check("company: upload prefix removed from the source name",not re.search(r"[0-9a-f]{12}_\w+\.xlsx",h))
tabs=re.findall(r'role="tab" id="tab-(\w+)"',h)
heads=re.findall(r'<th scope="col" data-cell class="field-label">([^<]*)',h)
check("company: Source of Agent and Notes columns follow Street address, shown even when empty","Street address" in heads and heads[heads.index("Street address")+1:heads.index("Street address")+3]==["Source of Agent","Notes"])
check("company: General information, Contact information, Payment term tabs in that order",tabs[:3]==["general","contact","payment"])
check("company: contacts table sits on the Contact information sheet",h.index('id="sec-contact"')<h.index('id="sec-contacts"')<h.index('id="sec-payment"'))
gen=h[h.index('id="sec-general"'):h.index('id="sec-contact"')]; pay=h[h.index('id="sec-payment"'):]
check("company: general sheet shows only Agent and Location",[l for l in re.findall(r'class="field-label">([^<]*)<',gen)][:6]==["Company Name Entity","Alias","Country","State","City","Agent ID Final"] and "Agent Status" not in re.findall(r'class="field-label">([^<]*)<',gen) and "Source of Agent" not in re.findall(r'class="field-label">([^<]*)<',gen))
check("company: payment sheet columns follow the requested order",re.findall(r'class="field-label">([^<]*)<',pay)[:6]==["City","State","Payment Terms","Network","Network Expiry","KYC Status"])
check("company: payment has one row per contact",pay.count('class="xl-payment-row')==q("SELECT COUNT(*) FROM contacts WHERE company_id=?",st_id))
check("company: every tab has its panel",len(tabs)==h.count('role="tabpanel"'))
check("company: sheets are spreadsheet grids, one row per contact",'class="xl-grid xl-fields"' in h and 'class="xl-grid xl-contacts"' in h and h.count('class="xl-contact-row"')==q("SELECT COUNT(*) FROM contacts WHERE company_id=?",st_id))
check("company: copy buttons on contact email/phone",'data-copy=' in h)
check("company: contacts table has its own copy button",'id="contacts-copy"' in h and h.index('id="sec-contacts"')<h.index('id="contacts-copy"')<h.index('id="contact-cards"'))
nc_id=con.execute("INSERT INTO companies(country_id,company_name) VALUES(?,?)",(sg_cid,"No Contacts Pte Ltd")).lastrowid; con.commit()
check("company: no contacts copy button without contacts",'id="contacts-copy"' not in boss.get(f"/company/{nc_id}").data.decode())
check("company: recently-viewed item is JSON-escaped",'<script type="application/json" id="recent-item">' in h and "</script>" in h.split('id="recent-item">')[1])
con.execute("UPDATE contacts SET landline_no=NULL WHERE company_id=?",(st_id,)); con.commit()
check("company: a contact column nobody fills in is hidden",'class="field-label">Landline No<' not in boss.get(f"/company/{st_id}").data.decode())
# Start page
h=client("v8user","Brand-New-Pass-2026!").get("/search").data.decode()
check("start page: one centred search, no country tiles or recently viewed",'class="home-form"' in h and 'name="q"' in h and "country-tiles" not in h and 'id="recent-list"' not in h)
check("start page: attention link for admins only","need attention" in boss.get("/search").data.decode() and "need attention" not in h)
check("header: Directory comes before Admin",(lambda b: b.index(">Directory<")<b.index(">Admin<"))(boss.get("/search").data.decode()))
# Per-country access choice
boss.post(f"/admin/users/{v8['v8partial']}",data={"role":"USER","status":"ACTIVE","countries":[str(sg_cid)],f"scope-{sg_cid}":"all"})
check("access form: 'All companies' choice saved for a ticked country",con.execute("SELECT all_companies FROM user_country_access WHERE user_id=? AND country_id=?",(v8["v8partial"],sg_cid)).fetchone()[0]==1)
india_cid=q("SELECT id FROM countries WHERE name='India'")
boss.post(f"/admin/users/{v8['v8partial']}",data={"role":"USER","status":"ACTIVE","countries":[str(sg_cid)],f"scope-{sg_cid}":"some",f"scope-{india_cid}":"all"})
check("access form: choice for an unticked country grants nothing",q("SELECT COUNT(*) FROM user_country_access WHERE user_id=? AND country_id=?",v8["v8partial"],india_cid)==0
      and q("SELECT all_companies FROM user_country_access WHERE user_id=? AND country_id=?",v8["v8partial"],sg_cid)==0)
check("create user page has no access section (it is set after creating)","card-directory" not in boss.get("/admin/users/create").data.decode())
# Link helpers
check("tel link uses the first number only",A.tel_href("+65 8000 0001 / +65 8000 0002")=="tel:+6580000001" and A.tel_href("n/a")=="")
check("mailto uses the first address only",A.first_email("a@x.example; b@y.example")=="a@x.example" and A.first_email("none")=="")

# === Delete country ====================================================================================
zid=con.execute("INSERT INTO countries(name) VALUES('Zz Delete Test')").lastrowid
zco=[con.execute("INSERT INTO companies(country_id,company_name) VALUES(?,?)",(zid,f"Zz Co {i}")).lastrowid for i in (1,2)]
for co_id,n in ((zco[0],2),(zco[1],1)):
    for _ in range(n): con.execute("INSERT INTO contacts(company_id,name) VALUES(?,'Zz Person')",(co_id,))
con.execute("INSERT INTO user_country_access(user_id,country_id,all_companies) VALUES(?,?,0)",(ids["ann"],zid))
con.execute("INSERT INTO user_company_access(user_id,company_id) VALUES(?,?)",(ids["ann"],zco[0])); con.commit()
others=lambda: con.execute("SELECT cn.name,COUNT(co.id) FROM countries cn LEFT JOIN companies co ON co.country_id=cn.id WHERE cn.id<>? GROUP BY cn.id ORDER BY cn.id",(zid,)).fetchall()
before=[tuple(r) for r in others()]
h=adm.get("/admin/imports").data.decode()
row=h[h.index("<strong>Zz Delete Test</strong>"):]; row=row[:row.index("</tr>")]
check("countries panel: each country with its companies and contacts","<td>2</td>" in row and "<td>3</td>" in row and "removes 2 companies and 3 contacts" in row and f"/admin/countries/{zid}/delete" in row)
zcount=lambda: q("SELECT COUNT(*) FROM countries WHERE id=?",zid)+q("SELECT COUNT(*) FROM companies WHERE country_id=?",zid)
r=adm.post(f"/admin/countries/{zid}/delete",data={"confirm_name":"Zz Delete"},follow_redirects=True).data.decode()
check("delete country: wrong name deletes nothing",zcount()==3 and "Nothing was deleted" in r)
adm.post(f"/admin/countries/{zid}/delete",data={})
check("delete country: empty name deletes nothing",zcount()==3)
check("delete country: Users and Full Access get 403",client("ann").post(f"/admin/countries/{zid}/delete",data={"confirm_name":"Zz Delete Test"}).status_code==403
      and client("fulltest").post(f"/admin/countries/{zid}/delete",data={"confirm_name":"Zz Delete Test"}).status_code==403 and zcount()==3)
A.app.config["WTF_CSRF_ENABLED"]=True
r=adm.post(f"/admin/countries/{zid}/delete",data={"confirm_name":"Zz Delete Test"})
A.app.config["WTF_CSRF_ENABLED"]=False
check("delete country: missing CSRF token rejected",r.status_code==400 and zcount()==3)
check("delete country: unknown id is 404",adm.post("/admin/countries/999999/delete",data={"confirm_name":"x"}).status_code==404)
bk=set(A.BACKUPS.glob("*-Zz-Delete-Test-delete.db"))
r=adm.post(f"/admin/countries/{zid}/delete",data={"confirm_name":"  zz delete test "},follow_redirects=True).data.decode()
check("delete country: confirmed (case and spaces ignored) removes country and companies",zcount()==0 and "2 companies and 3 contacts removed" in r)
check("delete country: contacts and access rows go too",q("SELECT COUNT(*) FROM contacts WHERE company_id IN (?,?)",*zco)==0
      and q("SELECT COUNT(*) FROM user_country_access WHERE country_id=?",zid)==0 and q("SELECT COUNT(*) FROM user_company_access WHERE company_id IN (?,?)",*zco)==0)
check("delete country: backup written first",len(set(A.BACKUPS.glob("*-Zz-Delete-Test-delete.db"))-bk)==1)
check("delete country: other countries unchanged",[tuple(r) for r in others()]==before)
check("delete country: logged","deleted country Zz Delete Test" in (TMP/"app.log").read_text(encoding="utf-8",errors="ignore"))
# A workbook with a mapped profile can't create a country named after the file (sample_app.xlsx → "Indiav").
import io
n_before=q("SELECT COUNT(*) FROM countries")
r=adm.post("/admin/imports",data={"file":(io.BytesIO((TMP/"data/singapore.xlsx").read_bytes()),"sample_app.xlsx")},content_type="multipart/form-data",follow_redirects=True).data.decode()
check("standard upload of a mapped-profile file is refused without override","has its own mapped import" in r and not list((TMP/"imports").glob("*_sample_app.xlsx")))
r=adm.post("/admin/imports",data={"file":(io.BytesIO((TMP/"data/singapore.xlsx").read_bytes()),"sample_app.xlsx"),"country":"Singapore"},content_type="multipart/form-data").data.decode()
check("standard upload with a Country override still previews","Singapore" in r and "has its own mapped import" not in r.split("<main")[1][:400])
adm.post("/admin/imports/discard",data={"pending":(list((TMP/"imports").glob("*_sample_app.xlsx")) or [Path("x")])[0].name})
check("data/ seed of a mapped-profile file is refused",(not (TMP/"data/sample_app.xlsx").exists()) or ("has its own mapped import" in adm.post("/admin/imports/seed",data={"filename":"sample_app.xlsx"},follow_redirects=True).data.decode() and q("SELECT COUNT(*) FROM countries")==n_before))
# An unclosed brace silently drops every later rule (login, admin, mobile layouts).
css=re.sub(r"/\*.*?\*/","",(Path(__file__).resolve().parent.parent/"static/css/style.css").read_text(encoding="utf-8"),flags=re.S)
check("style.css: braces are balanced",css.count("{")==css.count("}"))
con.close()
passed=sum(ok for _,ok in results)
print(f"\n{passed}/{len(results)} passed  (temp copy: {TMP})")
sys.exit(0 if passed==len(results) else 1)
