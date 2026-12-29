"""Table alignment, header/data class parity and horizontal-scroll affordances."""
import json, re, sys, unittest
from html.parser import HTMLParser
from pathlib import Path
from jinja2 import Environment, ChoiceLoader, DictLoader, FileSystemLoader
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from utils.fields import build_company_detail

class TableParser(HTMLParser):
    def __init__(self):
        super().__init__(); self.tables={}; self.table=None; self.row=None
    def handle_starttag(self,tag,attrs):
        attrs=dict(attrs); classes=(attrs.get('class') or '').split()
        if tag=='table' and (attrs.get('id')=='contact-cards' or 'xl-payment' in classes):
            self.table='contact' if attrs.get('id')=='contact-cards' else 'payment'
            self.tables[self.table]=[]
        elif self.table and tag=='tr': self.row=[]
        elif self.table and tag in ('th','td') and self.row is not None:
            self.row.append({'tag':tag,'class':classes,'label':attrs.get('data-label')})
    def handle_endtag(self,tag):
        if self.table and tag=='tr' and self.row is not None:
            self.tables[self.table].append(self.row); self.row=None
        elif tag=='table': self.table=None

def render():
    source={'Contact Type':'Accounts','Name':'Synthetic','Job Position':'Pricing Specialist',
            'Email':'person@example.test','Phone':'+91 123456789','Landline No':'+91 22 1234',
            'Street':'12 Test Street','City':'Mumbai','State':'Maharashtra','Payment Terms':'Credit',
            'Network':'WCA','Network Expiry':'08 Apr 2027','KYC Status':'Yes','Mapping Status':'Yes',
            'Source of Agent':'WCA','Notes':'Synthetic note'}
    company=dict(source_data=json.dumps(source),address='12 Test Street',network='WCA',id=845,
                 company_name='Synthetic Co',country='India',city='Mumbai',state='Maharashtra')
    contact=dict(id=1,source_data=json.dumps(source),name='Synthetic Person',contact_type='Accounts',
                 job_position='Pricing Specialist',email='person@example.test',phone='+91 123456789',
                 landline_no='+91 22 1234',address='12 Test Street',source_row=2)
    detail=build_company_detail(company,[contact],lambda key:True)
    env=Environment(autoescape=True,loader=ChoiceLoader([
        DictLoader({'base.html':'{% block content %}{% endblock %}'}),
        FileSystemLoader(str(ROOT/'templates'))]))
    return env.get_template('company.html').render(company=company,detail=detail,fields=['company_name'],
        user={'role':'ADMIN'},sales_labels={},back_url='/search',status={'flags':[]})

class TableAlignmentTest(unittest.TestCase):
    def render(self):
        html=render(); parser=TableParser(); parser.feed(html); return html,parser.tables

    def assert_headers_mirror_cells(self,rows):
        header=rows[0]; body=rows[1]
        self.assertEqual(len(header),len(body))
        for h,c in zip(header,body):
            self.assertEqual(h['tag'],'th'); self.assertEqual(c['tag'],'td')
            hc={x for x in h['class'] if re.fullmatch(r'xl-c-[a-z0-9_]+',x)}
            cc={x for x in c['class'] if re.fullmatch(r'xl-c-[a-z0-9_]+',x)}
            self.assertTrue(hc, f"header {h['label']} has no column class")
            self.assertEqual(hc,cc, f"alignment classes differ for {h['label']}")

    def test_contact_and_payment_headers_share_column_classes(self):
        _,tables=self.render()
        self.assertEqual(set(tables),{'contact','payment'})
        self.assert_headers_mirror_cells(tables['contact'])
        self.assert_headers_mirror_cells(tables['payment'])

    def test_tables_have_scroll_regions_inside_affordance_frames(self):
        html,_=self.render()
        self.assertEqual(html.count('class="xl-table-frame"'),2)
        self.assertEqual(html.count('class="xl-scroll" role="region" tabindex="0"'),2)
        self.assertIn('aria-label="Contacts table"',html)
        self.assertIn('aria-label="Payment term table"',html)

    def test_alignment_and_scroll_rules_are_defined(self):
        css=(ROOT/'static/css/style.css').read_text(encoding='utf-8')
        js=(ROOT/'static/js/app.js').read_text(encoding='utf-8')
        self.assertNotRegex(css,r'\.xl-grid\.xl-payment th,\.xl-grid\.xl-payment td\{[^}]*text-align:center')
        center=re.search(r'([^{}]*\.xl-c-x_paymentterms[^{}]*)\{([^}]*text-align:center[^}]*)\}',css)
        self.assertIsNotNone(center)
        for key in ('x_paymentterms','network','x_networkexpiry','x_kycstatus','x_mappingstatus'):
            self.assertIn(f'.xl-c-{key}',center.group(1))
        self.assertRegex(css,r'\.xl-c-city\{[^}]*min-width:110px')
        self.assertRegex(css,r'\.xl-c-state\{[^}]*min-width:130px')
        self.assertIn('font-variant-numeric:tabular-nums',css)
        self.assertIn('can-scroll-left',css); self.assertIn('can-scroll-right',css)
        self.assertIn('.xl-contacts td.xl-c-email>.xl-v{overflow-x:visible;white-space:normal;overflow-wrap:anywhere}',css)
        self.assertIn('.xl-scroll[role="region"]:focus-visible',css)
        self.assertIn('xl-table-frame',js)
        self.assertIn('can-scroll-right',js)

if __name__=='__main__': unittest.main()
