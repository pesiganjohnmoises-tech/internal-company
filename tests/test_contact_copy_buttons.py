"""Copy buttons for Name, City and State, and Address on the Contact Information sheet."""
import json, sys, unittest
from pathlib import Path
from jinja2 import Environment, ChoiceLoader, DictLoader, FileSystemLoader
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from utils.fields import build_company_detail

class ContactCopyButtonTest(unittest.TestCase):
    def render(self,contacts):
        source={'Contact Type':'Accounts','Name':'Synthetic','Job Position':'Pricing Specialist',
                'Email':'person@example.test','Phone':'+91 123456789','Street':'12 Test Street',
                'City':'Mumbai','State':'Maharashtra','Notes':'Synthetic note'}
        company=dict(source_data=json.dumps(source),address='12 Test Street',network=None,id=845,
                     company_name='Synthetic Co',country='India',city='Mumbai',state='Maharashtra')
        detail=build_company_detail(company,contacts,lambda key: True)
        env=Environment(autoescape=True,loader=ChoiceLoader([
            DictLoader({'base.html':'{% block content %}{% endblock %}'}),
            FileSystemLoader(str(ROOT/'templates'))]))
        html=env.get_template('company.html').render(company=company,detail=detail,fields=['company_name'],
                                                       user={'role':'ADMIN'},sales_labels={},back_url='/search')
        return html,html[html.index('id="sec-general"'):html.index('id="sec-contact"')],\
               html[html.index('id="sec-contact"'):html.index('id="sec-payment"')]

    def contact(self,index,name):
        source={'Contact Type':'Accounts','Name':name or '','Job Position':'Pricing Specialist',
                'Email':'person%d@example.test'%index,'Phone':'+91 12345678%d'%index,'Street':'12 Test Street',
                'City':'Mumbai','State':'Maharashtra'}
        return dict(id=index,source_data=json.dumps(source),name=name,contact_type='Accounts',
                    job_position='Pricing Specialist',email='person%d@example.test'%index,
                    phone='+91 12345678%d'%index,landline_no=None,address='12 Test Street',source_row=index+1)

    def test_contact_copy_buttons_are_limited_to_requested_fields(self):
        html,general,contact=self.render([self.contact(1,'Long Synthetic Name')])
        self.assertIn('data-copy="Long Synthetic Name"',contact)
        self.assertIn('aria-label="Copy name of Long Synthetic Name"',contact)
        self.assertIn('data-copy="Mumbai"',contact)
        self.assertIn('aria-label="Copy city of Long Synthetic Name"',contact)
        self.assertIn('data-copy="Maharashtra"',contact)
        self.assertIn('aria-label="Copy state of Long Synthetic Name"',contact)
        self.assertIn('data-copy="12 Test Street"',contact)
        self.assertIn('aria-label="Copy street address of Long Synthetic Name"',contact)
        # Existing behaviour: email and phone keep their copy buttons.
        self.assertIn('data-copy="person1@example.test"',contact)
        self.assertIn('data-copy="+91 123456781"',contact)
        # Other fields do not gain a copy button, and other sheets are untouched.
        self.assertNotIn('data-copy=',general)
        self.assertNotIn('data-copy="Pricing Specialist"',contact)
        self.assertIn('id="contacts-copy"',contact)

    def test_unnamed_contact_does_not_offer_a_placeholder_name_copy(self):
        html,general,contact=self.render([self.contact(2,None)])
        self.assertIn('class="unnamed">Contact 1</strong>',contact)
        self.assertNotIn('data-copy="Contact 1"',contact)
        # City, State and Address still copy for the unnamed row.
        self.assertIn('data-copy="Mumbai"',contact)
        self.assertIn('data-copy="Maharashtra"',contact)
        self.assertIn('data-copy="12 Test Street"',contact)

if __name__=='__main__': unittest.main()
